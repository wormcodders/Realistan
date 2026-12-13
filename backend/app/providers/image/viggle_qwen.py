import os
import shutil
import uuid
import logging
from typing import Optional, List, Any
from pathlib import Path
from gradio_client import handle_file

from app.core.config import settings
from app.core.token_manager import HFTokenManager
from app.providers.base import BaseImageProvider
from app.providers.mock_providers import MockImageProvider
from app.providers.gradio_utils import create_gradio_client
from app.services.media_storage import MediaStorageService

logger = logging.getLogger("ViggleQwenImageProvider")

class ViggleQwenImageProvider(BaseImageProvider):
    def __init__(
        self,
        space_name: Optional[str] = None,
        version: Optional[str] = None,
        steps: Optional[int] = None,
        enhance: Optional[str] = None,
        custom_width: Optional[int] = None,
        custom_height: Optional[int] = None,
    ):
        self.space_name = space_name or settings.IMAGE_SPACE_NAME
        self.version = version or "v0.3"
        self.steps = int(steps) if steps else 6
        self.enhance = enhance or "Off"
        self.default_width = int(custom_width or settings.DEFAULT_WIDTH)
        self.default_height = int(custom_height or settings.DEFAULT_HEIGHT)
        self.mock_fallback = MockImageProvider()

    async def generate_image(
        self,
        prompt: str,
        negative_prompt: str = "",
        reference_images: Optional[List[str]] = None,
        custom_width: Optional[int] = None,
        custom_height: Optional[int] = None,
        seed: int = 0,
        randomize_seed: bool = True,
        session: Any = None,
        **kwargs
    ) -> str:
        resolved_width = int(custom_width or self.default_width)
        resolved_height = int(custom_height or self.default_height)
        # Prepare reference images for Gradio Gallery (up to 6)
        refs = []
        if reference_images:
            for ref_path in reference_images[:6]:
                try:
                    local_ref = await MediaStorageService.ensure_local_file(ref_path)
                    if local_ref and os.path.exists(local_ref):
                        refs.append({"image": handle_file(local_ref), "caption": None})
                except Exception as e:
                    logger.warning(f"Could not handle reference image {ref_path}: {e}")

        # Attempt call with token rotation across DB-stored HF tokens
        max_attempts = max(1, await HFTokenManager.get_pool_size(session=session))
        last_error = None

        for attempt in range(max_attempts):
            async with HFTokenManager.lease_token(service="image", session=session) as active_token:
                try:
                    logger.info(f"Calling Viggle Qwen Image API on '{self.space_name}' (attempt {attempt+1}/{max_attempts})...")
                    client = create_gradio_client(self.space_name, hf_token=active_token)
                    
                    result = client.predict(
                        prompt=prompt,
                        refs=refs,
                        size_label="Custom · set width and height below",
                        seed=seed,
                        randomize_seed=randomize_seed,
                        enhance=self.enhance,
                        steps=self.steps,
                        custom_width=float(resolved_width),
                        custom_height=float(resolved_height),
                        version=self.version,
                        api_name="/generate"
                    )
                    
                    if active_token:
                        await HFTokenManager.record_success(active_token, service="image")
                        
                    # Result is tuple where result[0] is dict with 'path'
                    if result and isinstance(result, (list, tuple)) and len(result) > 0:
                        first_elem = result[0]
                        raw_path = first_elem.get("path") if isinstance(first_elem, dict) else first_elem
                        if isinstance(raw_path, str) and os.path.exists(raw_path):
                            ext = Path(raw_path).suffix or ".png"
                            target_filename = f"img_qwen_{uuid.uuid4().hex[:12]}{ext}"
                            target_path = settings.MEDIA_DIR / target_filename
                            shutil.copy2(raw_path, str(target_path))
                            return str(target_path)
                            
                    raise ValueError(f"Unexpected output format from Viggle Qwen: {result}")

                except Exception as e:
                    err_str = str(e)
                    last_error = err_str
                    logger.error(f"Viggle Qwen call failed: {err_str}")
                    
                    # Check for token exhaustion / quota error
                    if HFTokenManager.is_quota_error(err_str) and active_token:
                        await HFTokenManager.mark_exhausted(active_token, service="image", hours=24)
                        continue  # Try next token in pool
                    else:
                        break

        logger.warning(f"Falling back to mock image provider due to: {last_error}")
        return await self.mock_fallback.generate_image(
            prompt=prompt,
            negative_prompt=negative_prompt,
            reference_images=reference_images,
            custom_width=resolved_width,
            custom_height=resolved_height,
            seed=seed,
            randomize_seed=randomize_seed
        )
