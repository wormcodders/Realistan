import logging
from typing import Optional, Dict, Any
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.providers.base import BaseLLMProvider, BaseImageProvider, BaseTTSProvider, BaseSFXProvider
from app.providers.mock_providers import MockLLMProvider, MockImageProvider, MockTTSProvider, MockSFXProvider
from app.providers.llm.openai_compatible import OpenAICompatibleProvider
from app.providers.image.viggle_qwen import ViggleQwenImageProvider
from app.providers.tts.fish_audio_drama import FishAudioDrama3Provider
from app.providers.tts.openrouter_tts import OpenRouterTTSProvider
from app.providers.sfx.stable_audio import StableAudio3Provider
from app.models.provider_module import ProviderModule

logger = logging.getLogger("ProviderRegistry")

class ProviderRegistry:
    _llm_provider: Optional[BaseLLMProvider] = None
    _image_provider: Optional[BaseImageProvider] = None
    _tts_provider: Optional[BaseTTSProvider] = None
    _sfx_provider: Optional[BaseSFXProvider] = None

    _active_configs: Dict[str, Any] = {}

    DEFAULT_MODULE_PARAMS: Dict[str, Dict[str, Any]] = {
        "builtin_image_qwen": {
            "steps": 6,
            "enhance": "Off",
            "custom_width": 1152,
            "custom_height": 2048,
        },
        "builtin_tts_openrouter": {
            "response_format": "mp3",
            "provider_only": "fish-audio",
            "site_url": "",
            "site_name": "Realistan Story Video Studio",
        },
        "builtin_sfx_stable": {
            "steps": 8.0,
            "cfg_scale": 1.0,
            "sampler_type": "pingpong",
            "default_duration": 3.0,
        },
        "builtin_llm_openai": {
            "temperature": 0.7,
            "timeout_seconds": 180.0,
        },
    }

    @classmethod
    def apply_module(cls, module: ProviderModule):
        """Instantiates and registers a provider based on DB module parameters and env API keys."""
        cat = module.category.lower()
        ptype = module.provider_type.lower()
        params = dict(module.parameters or {})
        cls._active_configs[cat] = {
            "id": module.id,
            "name": module.name,
            "endpoint": module.endpoint,
            "model_name": module.model_name,
            "provider_type": ptype,
            "parameters": params,
        }

        if cat == "image":
            if ptype == "mock":
                cls._image_provider = MockImageProvider()
            else:
                cls._image_provider = ViggleQwenImageProvider(
                    space_name=module.endpoint,
                    version=module.model_name or "v0.3",
                    steps=params.get("steps"),
                    enhance=params.get("enhance"),
                    custom_width=params.get("custom_width"),
                    custom_height=params.get("custom_height"),
                )
            logger.info(f"Active Image Provider set to: {module.name} ({ptype})")

        elif cat == "tts":
            if ptype == "mock":
                cls._tts_provider = MockTTSProvider()
            elif ptype == "gradio_space":
                cls._tts_provider = FishAudioDrama3Provider(space_name=module.endpoint)
            else:
                env_or_key = (settings.OPENROUTER_API_KEY or "").strip()
                db_key = (module.api_key or "").strip()
                resolved_tts_key = db_key or env_or_key
                cls._tts_provider = OpenRouterTTSProvider(
                    endpoint=module.endpoint,
                    api_key=resolved_tts_key,
                    model=module.model_name,
                    response_format=params.get("response_format"),
                    provider_only=params.get("provider_only"),
                    site_url=params.get("site_url"),
                    site_name=params.get("site_name"),
                    request_word_timestamps=params.get("request_word_timestamps"),
                )
            logger.info(f"Active TTS Provider set to: {module.name} ({ptype})")

        elif cat == "sfx":
            if ptype == "mock":
                cls._sfx_provider = MockSFXProvider()
            else:
                cls._sfx_provider = StableAudio3Provider(
                    space_name=module.endpoint,
                    variant_key=module.model_name or "small-sfx",
                    steps=params.get("steps"),
                    cfg_scale=params.get("cfg_scale"),
                    sampler_type=params.get("sampler_type"),
                    default_duration=params.get("default_duration"),
                )
            logger.info(f"Active SFX Provider set to: {module.name} ({ptype})")

        elif cat == "llm":
            if ptype == "mock":
                cls._llm_provider = MockLLMProvider()
            else:
                env_llm_key = (settings.OPENAI_API_KEY or "").strip()
                env_or_key = (settings.OPENROUTER_API_KEY or "").strip()
                db_key = (module.api_key or "").strip()
                ep_lower = (module.endpoint or "").lower()
                if db_key:
                    resolved_llm_key = db_key
                elif "openrouter.ai" in ep_lower:
                    resolved_llm_key = env_or_key or env_llm_key
                elif "api.openai.com" in ep_lower or not ep_lower or module.is_builtin:
                    resolved_llm_key = env_llm_key
                else:
                    resolved_llm_key = None
                cls._llm_provider = OpenAICompatibleProvider(
                    base_url=module.endpoint,
                    api_key=resolved_llm_key,
                    model=module.model_name,
                    temperature=params.get("temperature"),
                    timeout_seconds=params.get("timeout_seconds"),
                    max_tokens=params.get("max_tokens"),
                )
            logger.info(f"Active LLM Provider set to: {module.name} ({ptype})")

    @classmethod
    async def seed_builtin_modules(cls, session: AsyncSession):
        """Seeds built-in modules with default DB parameters and applies active modules (API keys & params live in DB)."""
        builtins = [
            # Real Production Image Module
            ProviderModule(
                id="builtin_image_qwen",
                name="Qwen 2.1 Turbo (Viggle)",
                category="image",
                provider_type="gradio_space",
                endpoint=settings.IMAGE_SPACE_NAME,
                model_name="v0.3",
                parameters=dict(cls.DEFAULT_MODULE_PARAMS["builtin_image_qwen"]),
                description="Custom 9:16 portrait (1152x2048) with character reference conditioning (Viggle Gradio Space)",
                is_active=True,
                is_builtin=True
            ),
            # Real Production TTS Module (OpenRouter Fish Audio S3 Pro)
            ProviderModule(
                id="builtin_tts_openrouter",
                name="Fish Audio S3 Pro (OpenRouter)",
                category="tts",
                provider_type="openrouter_tts",
                endpoint=settings.OPENROUTER_TTS_URL,
                model_name=settings.OPENROUTER_TTS_MODEL,
                api_key=None,
                parameters=dict(cls.DEFAULT_MODULE_PARAMS["builtin_tts_openrouter"]),
                description="OpenRouter TTS API (/api/v1/audio/speech) using fish-audio/s3-pro:free with character gender & [emotion] tags",
                is_active=True,
                is_builtin=True
            ),
            # Real Production SFX Module
            ProviderModule(
                id="builtin_sfx_stable",
                name="Stable Audio 3 SFX",
                category="sfx",
                provider_type="gradio_space",
                endpoint=settings.SFX_SPACE_NAME,
                model_name="small-sfx",
                parameters=dict(cls.DEFAULT_MODULE_PARAMS["builtin_sfx_stable"]),
                description="Small-sfx sound effect generator with local SHA256 cache (Stability AI Space)",
                is_active=True,
                is_builtin=True
            ),
            # Real Production LLM Module
            ProviderModule(
                id="builtin_llm_openai",
                name="OpenAI / Compatible LLM",
                category="llm",
                provider_type="openai_compatible",
                endpoint=settings.OPENAI_BASE_URL,
                model_name=settings.OPENAI_MODEL,
                api_key=None,
                parameters=dict(cls.DEFAULT_MODULE_PARAMS["builtin_llm_openai"]),
                description="OpenAI-compatible chat completion endpoint for narrative orchestration & screenplays",
                is_active=True,
                is_builtin=True
            ),
        ]

        # Purge obsolete dummy mock modules, legacy HF TTS builtin & unused test entries
        dummy_ids = [
            "builtin_image_mock",
            "builtin_tts_mock",
            "builtin_tts_drama3",
            "builtin_sfx_mock",
            "builtin_llm_mock",
            "c0f1053f-ce66-40cd-96c1-15efd7fdeac1"
        ]

        result = await session.execute(select(ProviderModule))
        existing = {m.id: m for m in result.scalars().all()}

        for d_id in dummy_ids:
            if d_id in existing:
                await session.delete(existing[d_id])
                del existing[d_id]

        for b in builtins:
            if b.id not in existing:
                # Preserve custom active module in same category if one already exists
                if any(m.category == b.category and m.is_active for m in existing.values()):
                    b.is_active = False
                session.add(b)
            elif existing[b.id].parameters is None:
                existing[b.id].parameters = dict(b.parameters or {})
        await session.commit()

        # Re-fetch all modules and apply active ones
        result = await session.execute(select(ProviderModule))
        all_modules = result.scalars().all()
        for mod in all_modules:
            if mod.is_active:
                cls.apply_module(mod)

    @classmethod
    def get_llm_provider(cls) -> BaseLLMProvider:
        if cls._llm_provider is None:
            if settings.LLM_PROVIDER == "mock":
                cls._llm_provider = MockLLMProvider()
            else:
                cls._llm_provider = OpenAICompatibleProvider()
        return cls._llm_provider

    @classmethod
    def get_image_provider(cls) -> BaseImageProvider:
        if cls._image_provider is None:
            if settings.IMAGE_PROVIDER == "mock":
                cls._image_provider = MockImageProvider()
            else:
                cls._image_provider = ViggleQwenImageProvider()
        return cls._image_provider

    @classmethod
    def get_tts_provider(cls) -> BaseTTSProvider:
        if cls._tts_provider is None:
            if settings.TTS_PROVIDER == "mock":
                cls._tts_provider = MockTTSProvider()
            elif settings.TTS_PROVIDER == "fish_audio_drama":
                cls._tts_provider = FishAudioDrama3Provider()
            else:
                cls._tts_provider = OpenRouterTTSProvider()
        return cls._tts_provider

    @classmethod
    def get_sfx_provider(cls) -> BaseSFXProvider:
        if cls._sfx_provider is None:
            if settings.SFX_PROVIDER == "mock":
                cls._sfx_provider = MockSFXProvider()
            else:
                cls._sfx_provider = StableAudio3Provider()
        return cls._sfx_provider
