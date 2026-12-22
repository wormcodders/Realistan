import logging
import os
from typing import Any, Dict, Optional

from sqlalchemy import select

from app.core.config import mask_database_url, normalize_database_url, settings
from app.core.database import build_engine, init_db, save_persisted_app_settings, utc_now
from app.models.character import Character
from app.models.episode import Episode
from app.models.global_character import GlobalCharacter
from app.models.provider_module import ProviderModule
from app.models.scene import Scene
from app.models.sfx_cache import SFXCacheItem
from app.models.token_state import HFTokenState
from app.services.media_storage import MediaStorageService

logger = logging.getLogger("DBMigration")


async def _migrate_media_ref(
    value: Optional[str],
    upload_media_to_catbox: bool,
    catbox_userhash: Optional[str],
    upload_cache: Dict[str, str],
    stats: Dict[str, int],
) -> Optional[str]:
    if not value:
        return value
    val = value.strip()
    if not val or MediaStorageService.is_remote_url(val):
        return val
    if not upload_media_to_catbox:
        return val
    if val in upload_cache:
        return upload_cache[val]
    if os.path.exists(val):
        uploaded_url = await MediaStorageService.upload_to_catbox(val, userhash=catbox_userhash)
        upload_cache[val] = uploaded_url
        stats["uploaded_media"] += 1
        return uploaded_url
    return val


async def migrate_database(
    source_url: str,
    target_url: str,
    *,
    upload_media_to_catbox: bool = False,
    catbox_userhash: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Copies Episodes, Characters, Scenes, ProviderModules, SFXCacheItems, and HFTokenStates
    idempotently from source_url (typically local SQLite) to target_url (typically Supabase PostgreSQL),
    optionally uploading local media files to Catbox.moe and rewriting URLs.
    """
    resolved_userhash: Optional[str] = None
    if upload_media_to_catbox:
        resolved_userhash = MediaStorageService.require_catbox_userhash(catbox_userhash)

    norm_src, _ = normalize_database_url(source_url)
    norm_dst, _ = normalize_database_url(target_url)
    if norm_src == norm_dst:
        raise ValueError("Source and target database URLs cannot be identical.")

    source_engine = build_engine(source_url)
    target_engine = build_engine(target_url)

    stats: Dict[str, int] = {
        "episodes": 0,
        "global_characters": 0,
        "characters": 0,
        "scenes": 0,
        "provider_modules": 0,
        "sfx_cache": 0,
        "hf_tokens": 0,
        "uploaded_media": 0,
    }
    upload_cache: Dict[str, str] = {}

    try:
        from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

        await init_db(target_engine)

        SourceSession = async_sessionmaker(bind=source_engine, class_=AsyncSession, expire_on_commit=False)
        TargetSession = async_sessionmaker(bind=target_engine, class_=AsyncSession, expire_on_commit=False)

        async with SourceSession() as src:
            episodes = (await src.execute(select(Episode))).scalars().all()
            global_characters = (await src.execute(select(GlobalCharacter))).scalars().all()
            characters = (await src.execute(select(Character))).scalars().all()
            scenes = (await src.execute(select(Scene))).scalars().all()
            modules = (await src.execute(select(ProviderModule))).scalars().all()
            sfx_items = (await src.execute(select(SFXCacheItem))).scalars().all()
            tokens = (await src.execute(select(HFTokenState))).scalars().all()

        async with TargetSession() as dst:
            # 1. Episodes
            for ep in episodes:
                cover = await _migrate_media_ref(
                    ep.cover_image_url, upload_media_to_catbox, resolved_userhash, upload_cache, stats
                )
                master = await _migrate_media_ref(
                    ep.master_video_url, upload_media_to_catbox, resolved_userhash, upload_cache, stats
                )
                existing = await dst.get(Episode, ep.id)
                if existing:
                    existing.title = ep.title
                    existing.cover_image_url = cover
                    existing.premise = ep.premise
                    existing.narrator_voice = ep.narrator_voice or "Man Voice"
                    existing.narrator_voice_id = getattr(ep, "narrator_voice_id", None) or ""
                    existing.aspect_ratio = ep.aspect_ratio
                    existing.current_step = ep.current_step
                    existing.outline_data = ep.outline_data
                    existing.settings = ep.settings
                    existing.master_video_url = master
                    existing.updated_at = ep.updated_at or utc_now()
                else:
                    dst.add(
                        Episode(
                            id=ep.id,
                            title=ep.title,
                            cover_image_url=cover,
                            premise=ep.premise,
                            narrator_voice=ep.narrator_voice or "Man Voice",
                            narrator_voice_id=getattr(ep, "narrator_voice_id", None) or "",
                            aspect_ratio=ep.aspect_ratio,
                            current_step=ep.current_step,
                            outline_data=ep.outline_data,
                            settings=ep.settings,
                            master_video_url=master,
                            created_at=ep.created_at or utc_now(),
                            updated_at=ep.updated_at or utc_now(),
                        )
                    )
                stats["episodes"] += 1
            await dst.flush()

            # 1b. Global Characters (migrated before episode Characters so foreign keys validate cleanly)
            migrated_global_ids = {gc.id for gc in global_characters}
            for gc in global_characters:
                ref_img = await _migrate_media_ref(
                    gc.reference_image_url, upload_media_to_catbox, resolved_userhash, upload_cache, stats
                )
                existing_gc = await dst.get(GlobalCharacter, gc.id)
                if existing_gc:
                    existing_gc.name = gc.name
                    existing_gc.default_tag = gc.default_tag
                    existing_gc.gender = gc.gender or ""
                    existing_gc.voice_id = getattr(gc, "voice_id", None) or ""
                    existing_gc.description = gc.description
                    existing_gc.reference_image_url = ref_img
                    existing_gc.updated_at = gc.updated_at or utc_now()
                else:
                    dst.add(
                        GlobalCharacter(
                            id=gc.id,
                            name=gc.name,
                            default_tag=gc.default_tag,
                            gender=gc.gender or "",
                            voice_id=getattr(gc, "voice_id", None) or "",
                            description=gc.description,
                            reference_image_url=ref_img,
                            created_at=gc.created_at or utc_now(),
                            updated_at=gc.updated_at or utc_now(),
                        )
                    )
                stats["global_characters"] += 1
            await dst.flush()

            existing_dst_globals = set((await dst.execute(select(GlobalCharacter.id))).scalars().all())
            valid_global_ids = migrated_global_ids | existing_dst_globals

            # 2. Characters
            for ch in characters:
                ref_img = await _migrate_media_ref(
                    ch.reference_image_url, upload_media_to_catbox, resolved_userhash, upload_cache, stats
                )
                voice_sample = await _migrate_media_ref(
                    ch.voice_sample_audio_url, upload_media_to_catbox, resolved_userhash, upload_cache, stats
                )
                linked_global_id = (
                    ch.global_character_id
                    if getattr(ch, "global_character_id", None) in valid_global_ids
                    else None
                )
                existing = await dst.get(Character, ch.id)
                if existing:
                    existing.episode_id = ch.episode_id
                    existing.global_character_id = linked_global_id
                    existing.name = ch.name
                    existing.tag = ch.tag
                    existing.gender = ch.gender or ""
                    existing.voice_id = getattr(ch, "voice_id", None) or ""
                    existing.description = ch.description
                    existing.reference_image_url = ref_img
                    existing.voice_sample_audio_url = voice_sample
                    existing.voice_sample_transcript = ch.voice_sample_transcript
                    existing.speaker_slot = ch.speaker_slot
                    existing.updated_at = ch.updated_at or utc_now()
                else:
                    dst.add(
                        Character(
                            id=ch.id,
                            episode_id=ch.episode_id,
                            global_character_id=linked_global_id,
                            name=ch.name,
                            tag=ch.tag,
                            gender=ch.gender or "",
                            voice_id=getattr(ch, "voice_id", None) or "",
                            description=ch.description,
                            reference_image_url=ref_img,
                            voice_sample_audio_url=voice_sample,
                            voice_sample_transcript=ch.voice_sample_transcript,
                            speaker_slot=ch.speaker_slot,
                            created_at=ch.created_at or utc_now(),
                            updated_at=ch.updated_at or utc_now(),
                        )
                    )
                stats["characters"] += 1
            await dst.flush()

            # 3. Scenes
            for sc in scenes:
                raw_source_path = sc.raw_image_url
                if not raw_source_path and sc.image_url and not MediaStorageService.is_remote_url(sc.image_url):
                    from pathlib import Path
                    img_p = Path(sc.image_url)
                    if "_bubbles" in img_p.stem:
                        raw_cand = img_p.parent / f"{img_p.stem.split('_bubbles')[0]}{img_p.suffix}"
                        if raw_cand.exists():
                            raw_source_path = str(raw_cand)

                raw_img = await _migrate_media_ref(
                    raw_source_path, upload_media_to_catbox, resolved_userhash, upload_cache, stats
                )
                img = await _migrate_media_ref(
                    sc.image_url, upload_media_to_catbox, resolved_userhash, upload_cache, stats
                )
                # Ensure clean raw_image_url is populated when migrating legacy rows
                if not raw_img and img:
                    raw_img = img
                audio = await _migrate_media_ref(
                    sc.audio_url, upload_media_to_catbox, resolved_userhash, upload_cache, stats
                )
                prev_raw_img = await _migrate_media_ref(
                    getattr(sc, "previous_raw_image_url", None),
                    upload_media_to_catbox,
                    resolved_userhash,
                    upload_cache,
                    stats,
                )
                prev_img = await _migrate_media_ref(
                    getattr(sc, "previous_image_url", None),
                    upload_media_to_catbox,
                    resolved_userhash,
                    upload_cache,
                    stats,
                )
                prev_audio = await _migrate_media_ref(
                    getattr(sc, "previous_audio_url", None),
                    upload_media_to_catbox,
                    resolved_userhash,
                    upload_cache,
                    stats,
                )
                sfx = await _migrate_media_ref(
                    sc.sfx_audio_url, upload_media_to_catbox, resolved_userhash, upload_cache, stats
                )
                clip = await _migrate_media_ref(
                    sc.clip_url, upload_media_to_catbox, resolved_userhash, upload_cache, stats
                )

                existing = await dst.get(Scene, sc.id)
                if existing:
                    existing.episode_id = sc.episode_id
                    existing.scene_number = sc.scene_number
                    existing.scene_heading = sc.scene_heading
                    existing.speaker = sc.speaker
                    existing.character_ids = sc.character_ids
                    existing.dialogue = sc.dialogue
                    existing.ai_history = sc.ai_history
                    existing.image_prompt = sc.image_prompt
                    existing.negative_prompt = sc.negative_prompt
                    existing.raw_image_url = raw_img
                    existing.image_url = img
                    existing.previous_raw_image_url = prev_raw_img
                    existing.previous_image_url = prev_img
                    existing.image_approved = sc.image_approved
                    existing.bubble_positions = sc.bubble_positions
                    existing.audio_url = audio
                    existing.audio_duration = sc.audio_duration
                    existing.audio_turn_timings = sc.audio_turn_timings
                    existing.previous_audio_url = prev_audio
                    existing.previous_audio_duration = getattr(sc, "previous_audio_duration", None)
                    existing.previous_audio_turn_timings = getattr(sc, "previous_audio_turn_timings", None)
                    existing.audio_approved = sc.audio_approved
                    existing.sfx_prompt = sc.sfx_prompt
                    existing.sfx_duration = sc.sfx_duration
                    existing.sfx_audio_url = sfx
                    existing.sfx_timing = getattr(sc, "sfx_timing", None)
                    existing.sfx_approved = sc.sfx_approved
                    existing.clip_url = clip
                    existing.clip_approved = sc.clip_approved
                    existing.status = sc.status
                    existing.updated_at = sc.updated_at or utc_now()
                else:
                    dst.add(
                        Scene(
                            id=sc.id,
                            episode_id=sc.episode_id,
                            scene_number=sc.scene_number,
                            scene_heading=sc.scene_heading,
                            speaker=sc.speaker,
                            character_ids=sc.character_ids,
                            dialogue=sc.dialogue,
                            ai_history=sc.ai_history,
                            image_prompt=sc.image_prompt,
                            negative_prompt=sc.negative_prompt,
                            raw_image_url=raw_img,
                            image_url=img,
                            previous_raw_image_url=prev_raw_img,
                            previous_image_url=prev_img,
                            image_approved=sc.image_approved,
                            bubble_positions=sc.bubble_positions,
                            audio_url=audio,
                            audio_duration=sc.audio_duration,
                            audio_turn_timings=sc.audio_turn_timings,
                            previous_audio_url=prev_audio,
                            previous_audio_duration=getattr(sc, "previous_audio_duration", None),
                            previous_audio_turn_timings=getattr(sc, "previous_audio_turn_timings", None),
                            audio_approved=sc.audio_approved,
                            sfx_prompt=sc.sfx_prompt,
                            sfx_duration=sc.sfx_duration,
                            sfx_audio_url=sfx,
                            sfx_timing=getattr(sc, "sfx_timing", None),
                            sfx_approved=sc.sfx_approved,
                            clip_url=clip,
                            clip_approved=sc.clip_approved,
                            status=sc.status,
                            created_at=sc.created_at or utc_now(),
                            updated_at=sc.updated_at or utc_now(),
                        )
                    )
                stats["scenes"] += 1
            await dst.flush()

            # 4. Provider Modules
            for mod in modules:
                existing = await dst.get(ProviderModule, mod.id)
                if not existing:
                    res = await dst.execute(
                        select(ProviderModule).where(
                            ProviderModule.name == mod.name,
                            ProviderModule.category == mod.category,
                        )
                    )
                    existing = res.scalar_one_or_none()
                if existing:
                    existing.provider_type = mod.provider_type
                    existing.endpoint = mod.endpoint
                    existing.model_name = mod.model_name
                    existing.api_key = mod.api_key
                    existing.parameters = mod.parameters
                    existing.description = mod.description
                    existing.is_active = mod.is_active
                    existing.is_builtin = mod.is_builtin
                else:
                    dst.add(
                        ProviderModule(
                            id=mod.id,
                            name=mod.name,
                            category=mod.category,
                            provider_type=mod.provider_type,
                            endpoint=mod.endpoint,
                            model_name=mod.model_name,
                            api_key=mod.api_key,
                            parameters=mod.parameters,
                            description=mod.description,
                            is_active=mod.is_active,
                            is_builtin=mod.is_builtin,
                            created_at=mod.created_at or utc_now(),
                        )
                    )
                stats["provider_modules"] += 1

            # 5. SFX Cache
            for sfx_item in sfx_items:
                sfx_path = await _migrate_media_ref(
                    sfx_item.audio_path, upload_media_to_catbox, resolved_userhash, upload_cache, stats
                )
                res = await dst.execute(
                    select(SFXCacheItem).where(SFXCacheItem.cache_key == sfx_item.cache_key)
                )
                existing = res.scalar_one_or_none()
                if existing:
                    existing.audio_path = sfx_path or existing.audio_path
                    existing.hit_count = max(existing.hit_count or 1, sfx_item.hit_count or 1)
                    existing.last_hit_at = sfx_item.last_hit_at or utc_now()
                else:
                    dst.add(
                        SFXCacheItem(
                            id=sfx_item.id,
                            cache_key=sfx_item.cache_key,
                            prompt_clean=sfx_item.prompt_clean,
                            duration=sfx_item.duration,
                            audio_path=sfx_path or sfx_item.audio_path,
                            hit_count=sfx_item.hit_count,
                            created_at=sfx_item.created_at or utc_now(),
                            last_hit_at=sfx_item.last_hit_at or utc_now(),
                        )
                    )
                stats["sfx_cache"] += 1

            # 6. HF Token States
            for tok in tokens:
                existing = await dst.get(HFTokenState, tok.token_hash)
                if existing:
                    existing.raw_token = tok.raw_token
                    existing.masked_token = tok.masked_token
                    existing.pool_order = tok.pool_order
                    existing.is_exhausted = tok.is_exhausted
                    existing.exhausted_until = tok.exhausted_until
                    existing.exhausted_image_until = tok.exhausted_image_until
                    existing.exhausted_tts_until = tok.exhausted_tts_until
                    existing.exhausted_sfx_until = tok.exhausted_sfx_until
                    existing.success_count = max(existing.success_count or 0, tok.success_count or 0)
                    existing.failure_count = max(existing.failure_count or 0, tok.failure_count or 0)
                    existing.last_used_at = tok.last_used_at
                else:
                    dst.add(
                        HFTokenState(
                            token_hash=tok.token_hash,
                            masked_token=tok.masked_token,
                            raw_token=tok.raw_token,
                            pool_order=tok.pool_order,
                            is_exhausted=tok.is_exhausted,
                            exhausted_until=tok.exhausted_until,
                            exhausted_image_until=tok.exhausted_image_until,
                            exhausted_tts_until=tok.exhausted_tts_until,
                            exhausted_sfx_until=tok.exhausted_sfx_until,
                            success_count=tok.success_count,
                            failure_count=tok.failure_count,
                            last_used_at=tok.last_used_at,
                            created_at=tok.created_at or utc_now(),
                        )
                    )
                stats["hf_tokens"] += 1

            if upload_media_to_catbox and resolved_userhash:
                await save_persisted_app_settings(
                    dst,
                    media_storage_mode="catbox",
                    catbox_userhash=resolved_userhash,
                )

            await dst.commit()

        return {
            "ok": True,
            "source": mask_database_url(source_url),
            "target": mask_database_url(target_url),
            "counts": stats,
        }
    finally:
        await source_engine.dispose()
        await target_engine.dispose()
