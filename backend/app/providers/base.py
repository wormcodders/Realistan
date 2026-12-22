from abc import ABC, abstractmethod
from typing import Optional, List, Dict, Any

class BaseLLMProvider(ABC):
    @abstractmethod
    async def generate_text(self, system_prompt: str, user_prompt: str, json_mode: bool = False) -> str:
        """Generates text or structured JSON from the model."""
        pass

class BaseImageProvider(ABC):
    @abstractmethod
    async def generate_image(
        self,
        prompt: str,
        negative_prompt: str = "",
        reference_images: Optional[List[str]] = None,
        custom_width: int = 1152,
        custom_height: int = 2048,
        seed: int = 0,
        randomize_seed: bool = True,
        session: Any = None,
        **kwargs
    ) -> str:
        """Generates a 9:16 portrait image and returns the local file path."""
        pass

class BaseTTSProvider(ABC):
    @abstractmethod
    async def generate_speech(
        self,
        script: str,
        speaker_samples: Optional[Dict[int, str]] = None,  # {0: "/path/to/s0.wav", 1: ...}
        speaker_transcripts: Optional[Dict[int, str]] = None,
        speaker_genders: Optional[Dict[int, str]] = None,  # {0: "Indian Woman", 1: "Indian Man"}
        speaker_names: Optional[Dict[int, str]] = None,
        speaker_voice_ids: Optional[Dict[int, str]] = None,  # {0: "fish_voice_id", ...}
        director_note: str = "",
        session: Any = None,
        **kwargs
    ) -> str:
        """Generates vocal speech dialogue take and returns local audio file path."""
        pass

class BaseSFXProvider(ABC):
    @abstractmethod
    async def generate_sfx(
        self,
        prompt: str,
        duration: float = 3.0,
        session: Any = None,
        **kwargs
    ) -> str:
        """Generates sound effect audio and returns local audio file path."""
        pass
