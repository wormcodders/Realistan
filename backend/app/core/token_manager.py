import asyncio
import hashlib
from contextlib import asynccontextmanager
from datetime import datetime, timezone, timedelta
from typing import Optional, List, Dict, AsyncGenerator, Any
from collections import defaultdict
import logging
from sqlalchemy import select, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core import database
from app.models.token_state import HFTokenState, utc_now

logger = logging.getLogger("HFTokenManager")

def mask_token(token: str) -> str:
    """Masks a Hugging Face token for safe display: e.g. hf_...9xK."""
    if len(token) <= 8:
        return "hf_***"
    return f"{token[:4]}...{token[-4:]}"

def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode('utf-8')).hexdigest()

class HFTokenManager:
    """
    Manages the pool of Hugging Face tokens stored in Local SQLite / Supabase
    (optionally seeded from .env HF_TOKENS when provided).
    
    Key Features:
    1. Sticky Sequential (Drain-First) Execution:
       In single/sequential tasks, repeatedly reuses the primary token (lowest pool_order)
       until that token hits quota limits. Only advances to subsequent tokens once exhausted.
    2. Concurrent Multi-Token Distribution:
       Tracks in-flight requests. If multiple media generation tasks run concurrently,
       distributes them simultaneously across separate healthy tokens to prevent rate-limit collisions.
    3. Per-Service Exhaustion:
       Image, TTS, and SFX have separate cooldown tracking. Exhausting a heavy image GPU quota
       keeps the token available for lightweight voice (TTS) and sound effects (SFX).
    4. Isolated Transactions:
       All token state updates run in short, isolated DB sessions to eliminate SQLite locking.
    """
    _lock: Optional[asyncio.Lock] = None
    _lock_loop: Optional[Any] = None
    _in_flight: Dict[str, int] = defaultdict(int)

    @classmethod
    def _get_lock(cls) -> asyncio.Lock:
        try:
            current_loop = asyncio.get_running_loop()
        except RuntimeError:
            current_loop = None

        if cls._lock is None or cls._lock_loop != current_loop:
            cls._lock = asyncio.Lock()
            cls._lock_loop = current_loop
        return cls._lock

    @classmethod
    def acquire_lease(cls, token: str) -> None:
        """Increments in-flight lease counter for a token."""
        thash = hash_token(token)
        cls._in_flight[thash] += 1

    @classmethod
    def release_lease(cls, token: str) -> None:
        """Decrements in-flight lease counter for a token."""
        thash = hash_token(token)
        if cls._in_flight[thash] > 0:
            cls._in_flight[thash] -= 1

    @classmethod
    def get_in_flight_count(cls, token_hash: str) -> int:
        return cls._in_flight.get(token_hash, 0)

    @classmethod
    def parse_token_string(cls, raw_tokens_text: str, deduplicate: bool = True) -> List[str]:
        """Parses comma/newline-separated tokens into an ordered list."""
        if not raw_tokens_text:
            return []
        cleaned = raw_tokens_text.replace("\r", "\n").replace("\n", ",")
        seen = set()
        tokens: List[str] = []
        for item in cleaned.split(","):
            tok = item.strip().strip('"').strip("'").strip()
            if not tok or tok.startswith("#"):
                continue
            if deduplicate:
                if tok in seen:
                    continue
                seen.add(tok)
            tokens.append(tok)
        return tokens

    @classmethod
    async def _sync_tokens_impl(
        cls,
        session: AsyncSession,
        token_list: Optional[List[str]] = None
    ) -> List[HFTokenState]:
        now = utc_now()
        token_list = list(token_list) if token_list is not None else []

        # Fetch existing states from DB
        result = await session.execute(select(HFTokenState))
        existing_states = {s.token_hash: s for s in result.scalars().all()}

        seen_hashes = set()
        for order, raw_token in enumerate(token_list):
            thash = hash_token(raw_token)
            if thash in seen_hashes:
                continue
            seen_hashes.add(thash)

            if thash not in existing_states:
                new_state = HFTokenState(
                    token_hash=thash,
                    masked_token=mask_token(raw_token),
                    raw_token=raw_token,
                    pool_order=order,
                    is_exhausted=False,
                    exhausted_until=None,
                    exhausted_image_until=None,
                    exhausted_tts_until=None,
                    exhausted_sfx_until=None,
                    created_at=now
                )
                session.add(new_state)
                existing_states[thash] = new_state
            else:
                s = existing_states[thash]
                # Maintain explicit .env pool order for tokens provided via env
                s.pool_order = order

        # Expire cooldowns across ALL DB-stored and env-synced tokens
        for s in existing_states.values():
            if s.is_exhausted:
                if s.exhausted_until:
                    if s.exhausted_until <= now:
                        s.is_exhausted = False
                        s.exhausted_until = None
                        logger.info(f"Token {s.masked_token} general cooldown expired. Restored.")
                else:
                    s.exhausted_until = now + timedelta(hours=24)

            if s.exhausted_image_until and s.exhausted_image_until <= now:
                s.exhausted_image_until = None
                logger.info(f"Token {s.masked_token} image cooldown expired. Restored for image generation.")

            if s.exhausted_tts_until and s.exhausted_tts_until <= now:
                s.exhausted_tts_until = None
                logger.info(f"Token {s.masked_token} TTS cooldown expired. Restored for speech.")

            if s.exhausted_sfx_until and s.exhausted_sfx_until <= now:
                s.exhausted_sfx_until = None
                logger.info(f"Token {s.masked_token} SFX cooldown expired. Restored for sound effects.")

        try:
            await session.commit()
            states = list(existing_states.values())
        except IntegrityError:
            await session.rollback()
            result = await session.execute(select(HFTokenState))
            states = list(result.scalars().all())
        except Exception as e:
            await session.rollback()
            logger.warning(f"Error during token sync commit: {e}")
            result = await session.execute(select(HFTokenState))
            states = list(result.scalars().all())

        states.sort(key=lambda s: (s.pool_order, s.created_at or now))
        return states

    @classmethod
    async def sync_tokens_with_db(cls, session: Optional[AsyncSession] = None) -> List[HFTokenState]:
        """Syncs any optional .env tokens into DB and returns all DB-stored token states with refreshed cooldowns."""
        token_list = settings.get_hf_token_list()

        async with cls._get_lock():
            if session is not None:
                return await cls._sync_tokens_impl(session, token_list)
            else:
                async with database.AsyncSessionLocal() as db:
                    return await cls._sync_tokens_impl(db, token_list)

    @classmethod
    async def get_pool_size(cls, session: Optional[AsyncSession] = None) -> int:
        """Returns number of tokens currently stored in DB (or configured via .env)."""
        env_count = len(settings.get_hf_token_list())
        try:
            if session is not None:
                res = await session.execute(select(func.count()).select_from(HFTokenState))
                db_count = int(res.scalar() or 0)
            else:
                async with database.AsyncSessionLocal() as db:
                    res = await db.execute(select(func.count()).select_from(HFTokenState))
                    db_count = int(res.scalar() or 0)
            return max(db_count, env_count)
        except Exception:
            return env_count

    @classmethod
    async def add_tokens(
        cls,
        raw_tokens_text: str,
        session: Optional[AsyncSession] = None
    ) -> Dict[str, int]:
        """Parses and inserts new HF tokens directly into the database pool."""
        parsed = cls.parse_token_string(raw_tokens_text, deduplicate=False)
        if not parsed:
            return {"added": 0, "skipped": 0, "total": 0}

        async def _insert(db: AsyncSession) -> Dict[str, int]:
            now = utc_now()
            result = await db.execute(select(HFTokenState))
            existing_states = {s.token_hash: s for s in result.scalars().all()}
            next_order = max((s.pool_order for s in existing_states.values()), default=-1) + 1
            added = 0
            skipped = 0

            for tok in parsed:
                thash = hash_token(tok)
                if thash in existing_states:
                    skipped += 1
                    continue
                new_state = HFTokenState(
                    token_hash=thash,
                    masked_token=mask_token(tok),
                    raw_token=tok,
                    pool_order=next_order,
                    is_exhausted=False,
                    exhausted_until=None,
                    exhausted_image_until=None,
                    exhausted_tts_until=None,
                    exhausted_sfx_until=None,
                    created_at=now,
                )
                db.add(new_state)
                existing_states[thash] = new_state
                next_order += 1
                added += 1

            if added > 0:
                await db.commit()
            return {"added": added, "skipped": skipped, "total": len(existing_states)}

        async with cls._get_lock():
            if session is not None:
                return await _insert(session)
            else:
                async with database.AsyncSessionLocal() as db:
                    return await _insert(db)

    @classmethod
    async def delete_token(cls, token_hash: str, session: Optional[AsyncSession] = None) -> bool:
        """Deletes a token by its hash from DB and compacts remaining pool_order values."""
        async def _remove(db: AsyncSession) -> bool:
            result = await db.execute(select(HFTokenState).where(HFTokenState.token_hash == token_hash))
            state = result.scalar_one_or_none()
            if not state:
                return False
            await db.delete(state)
            await db.flush()

            remaining_res = await db.execute(
                select(HFTokenState).order_by(HFTokenState.pool_order, HFTokenState.created_at)
            )
            for idx, item in enumerate(remaining_res.scalars().all()):
                item.pool_order = idx
            await db.commit()
            return True

        async with cls._get_lock():
            if session is not None:
                return await _remove(session)
            else:
                async with database.AsyncSessionLocal() as db:
                    return await _remove(db)

    @classmethod
    async def get_active_token(
        cls,
        session: Optional[AsyncSession] = None,
        service: str = "general",
        acquire_lease: bool = False
    ) -> Optional[str]:
        """
        Returns the best healthy token for the requested service:
        - In sequential tasks: stays sticky on the lowest pool_order token until exhausted.
        - In concurrent tasks: selects an idle token (in_flight == 0) if available.
        """
        token_list = settings.get_hf_token_list()

        async with cls._get_lock():
            try:
                async with database.AsyncSessionLocal() as db:
                    states = await cls._sync_tokens_impl(db, token_list)
                    if not states:
                        return None
                        
                    now = utc_now()
                    # Filter for tokens that are healthy for the requested service
                    available = [s for s in states if not s.is_service_exhausted(service, now)]
                    
                    if not available:
                        logger.warning(f"All Hugging Face tokens are currently exhausted for service '{service}'!")
                        # Fallback: pick the token whose service cooldown ends soonest
                        def service_cooldown_key(s: HFTokenState):
                            srv = service.lower()
                            if srv in ("image", "viggle", "qwen"):
                                return s.exhausted_image_until or s.exhausted_until or now
                            elif srv in ("tts", "fish", "audio_drama"):
                                return s.exhausted_tts_until or s.exhausted_until or now
                            elif srv in ("sfx", "sound", "stable_audio"):
                                return s.exhausted_sfx_until or s.exhausted_until or now
                            return s.exhausted_until or now

                        states.sort(key=service_cooldown_key)
                        chosen = states[0]
                    else:
                        # Sort by:
                        # 1. in-flight count (0 first for idle tokens)
                        # 2. pool_order (sticky drain-first from primary token 0 onwards)
                        available.sort(key=lambda s: (cls._in_flight.get(s.token_hash, 0), s.pool_order))
                        chosen = available[0]

                    chosen.last_used_at = now
                    await db.commit()

                    if acquire_lease:
                        cls._in_flight[chosen.token_hash] += 1

                    return chosen.raw_token
            except Exception as e:
                logger.warning(f"Error getting active token from DB: {e}. Falling back to env token if configured.")
                return token_list[0] if token_list else None

    @classmethod
    @asynccontextmanager
    async def lease_token(
        cls,
        service: str = "general",
        session: Optional[AsyncSession] = None
    ) -> AsyncGenerator[Optional[str], None]:
        """
        Async context manager that leases a token for the duration of an API operation,
        guaranteeing concurrent separation and automatic lease release upon completion.
        """
        token = await cls.get_active_token(session=session, service=service, acquire_lease=True)
        try:
            yield token
        finally:
            if token:
                cls.release_lease(token)

    @classmethod
    async def mark_exhausted(
        cls,
        token: str,
        service: str = "general",
        session: Optional[AsyncSession] = None,
        hours: int = 24
    ):
        """
        Puts a token on cooldown for a specific service (or general).
        Heavy image GPU quota exhaustion does not block light TTS or SFX.
        """
        try:
            async with database.AsyncSessionLocal() as db:
                thash = hash_token(token)
                result = await db.execute(select(HFTokenState).where(HFTokenState.token_hash == thash))
                state = result.scalar_one_or_none()
                now = utc_now()
                if state:
                    state.failure_count += 1
                    cooldown_until = now + timedelta(hours=hours)
                    srv = service.lower() if service else "general"

                    if srv in ("image", "viggle", "qwen"):
                        state.exhausted_image_until = cooldown_until
                        logger.warning(f"Token {state.masked_token} marked exhausted for IMAGE until {cooldown_until} ({hours}h).")
                    elif srv in ("tts", "fish", "audio_drama"):
                        state.exhausted_tts_until = cooldown_until
                        logger.warning(f"Token {state.masked_token} marked exhausted for TTS until {cooldown_until} ({hours}h).")
                    elif srv in ("sfx", "sound", "stable_audio"):
                        state.exhausted_sfx_until = cooldown_until
                        logger.warning(f"Token {state.masked_token} marked exhausted for SFX until {cooldown_until} ({hours}h).")
                    else:
                        state.is_exhausted = True
                        state.exhausted_until = cooldown_until
                        logger.warning(f"Token {state.masked_token} marked generally exhausted until {cooldown_until} ({hours}h).")

                    # If all 3 individual services are exhausted, mark overall exhausted
                    img_exh = bool(state.exhausted_image_until and state.exhausted_image_until > now)
                    tts_exh = bool(state.exhausted_tts_until and state.exhausted_tts_until > now)
                    sfx_exh = bool(state.exhausted_sfx_until and state.exhausted_sfx_until > now)
                    if img_exh and tts_exh and sfx_exh:
                        state.is_exhausted = True
                        ends = [state.exhausted_image_until, state.exhausted_tts_until, state.exhausted_sfx_until]
                        state.exhausted_until = max(e for e in ends if e is not None)

                    await db.commit()
        except Exception as e:
            logger.error(f"Error marking token exhausted: {e}")

    @classmethod
    async def record_success(
        cls,
        token: str,
        service: str = "general",
        session: Optional[AsyncSession] = None
    ):
        """Records a successful API call for a token, clearing any expired cooldown for that service."""
        try:
            async with database.AsyncSessionLocal() as db:
                thash = hash_token(token)
                result = await db.execute(select(HFTokenState).where(HFTokenState.token_hash == thash))
                state = result.scalar_one_or_none()
                if state:
                    state.success_count += 1
                    state.last_used_at = utc_now()
                    srv = service.lower() if service else "general"
                    if srv in ("image", "viggle", "qwen"):
                        state.exhausted_image_until = None
                    elif srv in ("tts", "fish", "audio_drama"):
                        state.exhausted_tts_until = None
                    elif srv in ("sfx", "sound", "stable_audio"):
                        state.exhausted_sfx_until = None

                    await db.commit()
        except Exception as e:
            logger.warning(f"Error recording token success: {e}")

    @classmethod
    async def _get_status_summary_impl(cls, session: AsyncSession) -> List[Dict]:
        states = await cls.sync_tokens_with_db(session)
        now = utc_now()
        states.sort(key=lambda s: s.pool_order)
        summary = []

        def build_service_info(cooldown_dt: Optional[datetime]) -> Dict:
            if cooldown_dt and cooldown_dt > now:
                return {
                    "is_exhausted": True,
                    "remaining_seconds": int((cooldown_dt - now).total_seconds()),
                    "cooldown_until": cooldown_dt.isoformat()
                }
            return {
                "is_exhausted": False,
                "remaining_seconds": 0,
                "cooldown_until": None
            }

        for s in states:
            img_info = build_service_info(s.exhausted_image_until)
            tts_info = build_service_info(s.exhausted_tts_until)
            sfx_info = build_service_info(s.exhausted_sfx_until)
            gen_info = build_service_info(s.exhausted_until)

            has_any_cooldown = bool(
                s.is_exhausted or
                gen_info["is_exhausted"] or
                img_info["is_exhausted"] or
                tts_info["is_exhausted"] or
                sfx_info["is_exhausted"]
            )

            is_overall_exhausted = bool(
                s.is_exhausted or
                gen_info["is_exhausted"] or
                (img_info["is_exhausted"] and tts_info["is_exhausted"] and sfx_info["is_exhausted"])
            )

            # Max remaining seconds among exhausted services
            remaining_seconds = max(
                gen_info["remaining_seconds"],
                img_info["remaining_seconds"] if img_info["is_exhausted"] else 0,
                tts_info["remaining_seconds"] if tts_info["is_exhausted"] else 0,
                sfx_info["remaining_seconds"] if sfx_info["is_exhausted"] else 0,
            )

            in_flight = cls.get_in_flight_count(s.token_hash)

            summary.append({
                "token_hash": s.token_hash,
                "masked_token": s.masked_token,
                "pool_order": s.pool_order,
                "in_flight": in_flight,
                "is_exhausted": has_any_cooldown,
                "is_fully_exhausted": is_overall_exhausted,
                "has_cooldown": has_any_cooldown,
                "remaining_seconds": remaining_seconds,
                "exhausted_until": s.exhausted_until.isoformat() if s.exhausted_until else None,
                "services": {
                    "image": img_info,
                    "tts": tts_info,
                    "sfx": sfx_info
                },
                "success_count": s.success_count,
                "failure_count": s.failure_count,
                "last_used_at": s.last_used_at.isoformat() if s.last_used_at else None,
            })
        return summary

    @classmethod
    async def get_status_summary(cls, session: Optional[AsyncSession] = None) -> List[Dict]:
        """Returns status for UI display (masked tokens, cooldown time left, counts, per-service health)."""
        if session is not None:
            return await cls._get_status_summary_impl(session)
        else:
            async with database.AsyncSessionLocal() as db:
                return await cls._get_status_summary_impl(db)

    @classmethod
    def is_quota_error(cls, error_msg: str) -> bool:
        """Determines if an error represents quota exhaustion / rate limiting."""
        lower = error_msg.lower()
        patterns = [
            "429", "too many requests", "rate limit", "quota", "exhausted",
            "exceeded your current quota", "gpu limit", "zero credits",
            "queue is full", "concurrency limit", "zerogpu", "gpu quota",
            "out of quota", "quota reached", "402", "payment required",
            "gpu time limit", "duration limit", "insufficient credits",
            "daily quota", "quota exceeded", "limit reached", "time limit",
            "exceeded"
        ]
        return any(p in lower for p in patterns)
