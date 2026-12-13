import os
import logging
from typing import Optional, Any
from pathlib import Path
from app.core.config import settings
from app.core.token_manager import HFTokenManager
from app.providers.base import BaseSFXProvider
from app.providers.mock_providers import MockSFXProvider
from app.providers.gradio_utils import create_gradio_client

logger = logging.getLogger("StableAudio3Provider")

class StableAudio3Provider(BaseSFXProvider):
    def __init__(
        self,
        space_name: Optional[str] = None,
        variant_key: Optional[str] = None,
        steps: Optional[float] = None,
        cfg_scale: Optional[float] = None,
        sampler_type: Optional[str] = None,
        default_duration: Optional[float] = None,
    ):
        self.space_name = space_name or settings.SFX_SPACE_NAME
        self.variant_key = variant_key or "small-sfx"
        self.steps = 8.0 if steps is None else float(steps)
        self.cfg_scale = 1.0 if cfg_scale is None else float(cfg_scale)
        self.sampler_type = sampler_type or "pingpong"
        self.default_duration = 3.0 if default_duration is None else float(default_duration)
        self.mock_fallback = MockSFXProvider()

    async def generate_sfx(
        self,
        prompt: str,
        duration: Optional[float] = None,
        session: Any = None,
        **kwargs
    ) -> str:
        target_duration = float(duration if duration is not None else self.default_duration)
        max_attempts = max(1, await HFTokenManager.get_pool_size(session=session))
        last_error = None

        for attempt in range(max_attempts):
            async with HFTokenManager.lease_token(service="sfx", session=session) as active_token:
                try:
                    logger.info(f"Calling Stable Audio 3 on '{self.space_name}' (attempt {attempt+1}/{max_attempts})...")
                    client = create_gradio_client(self.space_name, hf_token=active_token)
                    
                    result = client.predict(
                        variant_key=self.variant_key,
                        prompt=prompt,
                        duration=target_duration,
                        steps=self.steps,
                        cfg_scale=self.cfg_scale,
                        sampler_type=self.sampler_type,
                        seed=0,
                        api_name="/infer"
                    )

                    if active_token:
                        await HFTokenManager.record_success(active_token, service="sfx")

                    if result and isinstance(result, str) and os.path.exists(result):
                        return result
                    elif result and isinstance(result, (list, tuple)) and len(result) > 0 and isinstance(result[0], str):
                        return result[0]

                    raise ValueError(f"Unexpected output from Stable Audio: {result}")

                except Exception as e:
                    err_str = str(e)
                    last_error = err_str
                    logger.error(f"Stable Audio call failed: {err_str}")
                    
                    if HFTokenManager.is_quota_error(err_str) and active_token:
                        await HFTokenManager.mark_exhausted(active_token, service="sfx", hours=24)
                        continue
                    else:
                        break

        logger.warning(f"Falling back to mock SFX due to: {last_error}")
        return await self.mock_fallback.generate_sfx(prompt=prompt, duration=target_duration)
