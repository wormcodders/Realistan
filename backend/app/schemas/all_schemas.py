from pydantic import BaseModel, Field, ConfigDict
from typing import Optional, List, Dict, Any, Literal
from datetime import datetime

class CharacterCreate(BaseModel):
    name: str
    tag: Optional[str] = None
    gender: Optional[str] = ""
    voice_id: Optional[str] = ""
    description: Optional[str] = ""
    speaker_slot: Optional[int] = 0
    voice_sample_transcript: Optional[str] = ""
    global_character_id: Optional[str] = None

class CharacterUpdate(BaseModel):
    name: Optional[str] = None
    gender: Optional[str] = None
    voice_id: Optional[str] = None
    description: Optional[str] = None
    speaker_slot: Optional[int] = None
    voice_sample_transcript: Optional[str] = None

class CharacterResponse(BaseModel):
    id: str
    episode_id: str
    global_character_id: Optional[str] = None
    name: str
    tag: str
    gender: Optional[str] = ""
    voice_id: Optional[str] = ""
    description: Optional[str]
    reference_image_url: Optional[str]
    voice_sample_audio_url: Optional[str]
    voice_sample_transcript: Optional[str]
    speaker_slot: int
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class GlobalCharacterCreate(BaseModel):
    name: str
    default_tag: Optional[str] = None
    gender: Optional[str] = ""
    voice_id: Optional[str] = ""
    description: Optional[str] = ""


class GlobalCharacterUpdate(BaseModel):
    name: Optional[str] = None
    default_tag: Optional[str] = None
    gender: Optional[str] = None
    voice_id: Optional[str] = None
    description: Optional[str] = None


class GlobalCharacterResponse(BaseModel):
    id: str
    name: str
    default_tag: str
    gender: Optional[str] = ""
    voice_id: Optional[str] = ""
    description: Optional[str] = ""
    reference_image_url: Optional[str] = None
    created_at: datetime
    updated_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class ImportGlobalCharactersRequest(BaseModel):
    global_character_ids: List[str] = Field(default_factory=list)

class SceneUpdate(BaseModel):
    scene_heading: Optional[str] = None
    speaker: Optional[str] = None
    dialogue: Optional[str] = None
    image_prompt: Optional[str] = None
    image_approved: Optional[bool] = None
    bubble_positions: Optional[List[Dict[str, Any]]] = None
    audio_approved: Optional[bool] = None
    sfx_prompt: Optional[str] = None
    sfx_duration: Optional[float] = None
    sfx_timing: Optional[Dict[str, Any]] = None
    sfx_approved: Optional[bool] = None
    clip_approved: Optional[bool] = None
    status: Optional[str] = None

class SceneGenerateSfxRequest(BaseModel):
    prompt: Optional[str] = None
    duration: Optional[float] = None
    force_regenerate: bool = False

class SceneResponse(BaseModel):
    id: str
    episode_id: str
    scene_number: int
    scene_heading: Optional[str]
    speaker: str
    character_ids: List[str]
    dialogue: str
    ai_history: Optional[List[Dict[str, Any]]] = []
    # Strictly photorealistic prompt (non-animated) with character visual traits injected
    image_prompt: str
    raw_image_url: Optional[str] = None
    image_url: Optional[str]
    previous_raw_image_url: Optional[str] = None
    previous_image_url: Optional[str] = None
    image_approved: bool
    bubble_positions: Optional[List[Dict[str, Any]]] = None
    audio_url: Optional[str]
    audio_duration: float
    audio_turn_timings: Optional[List[Dict[str, Any]]] = None
    previous_audio_url: Optional[str] = None
    previous_audio_duration: Optional[float] = None
    previous_audio_turn_timings: Optional[List[Dict[str, Any]]] = None
    audio_approved: bool
    sfx_prompt: Optional[str]
    sfx_duration: float
    sfx_audio_url: Optional[str]
    sfx_timing: Optional[Dict[str, Any]] = None
    sfx_approved: bool
    clip_url: Optional[str]
    clip_approved: bool
    status: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)

class ApproveOutlineRequest(BaseModel):
    mode: Literal["all_sequential", "first_only", "empty"] = "all_sequential"

class SceneGenerateNextRequest(BaseModel):
    instruction: Optional[str] = None
    beat: Optional[str] = None

class SceneModifyRequest(BaseModel):
    instruction: str
    truncate_downstream: bool = True

class SceneModifyResponse(BaseModel):
    scene: SceneResponse
    scenes: List[SceneResponse]
    truncated_count: int = 0

class SceneCreateRequest(BaseModel):
    scene_heading: Optional[str] = None
    speaker: Optional[str] = None
    dialogue: Optional[str] = ""
    image_prompt: Optional[str] = ""
    sfx_prompt: Optional[str] = None
    sfx_duration: Optional[float] = 0.0

class EpisodeCreate(BaseModel):
    title: Optional[str] = "Untitled Episode"
    premise: Optional[str] = ""
    cover_image_url: Optional[str] = None
    narrator_voice: Optional[str] = "Man Voice"
    narrator_voice_id: Optional[str] = ""

class EpisodeUpdate(BaseModel):
    title: Optional[str] = None
    premise: Optional[str] = None
    cover_image_url: Optional[str] = None
    narrator_voice: Optional[str] = None
    narrator_voice_id: Optional[str] = None
    current_step: Optional[str] = None
    outline_data: Optional[Dict[str, Any]] = None
    master_video_url: Optional[str] = None

class OrchestrateRequest(BaseModel):
    target_scenes: Optional[int] = 5
    injected_data: Optional[Any] = None
    smart_pace: bool = True

class ScriptImportRequest(BaseModel):
    data: Any
    smart_pace: bool = True
    use_ai_pacing: bool = False

class EpisodeResponse(BaseModel):
    id: str
    title: Optional[str]
    cover_image_url: Optional[str]
    premise: Optional[str]
    narrator_voice: Optional[str] = "Man Voice"
    narrator_voice_id: Optional[str] = ""
    aspect_ratio: str
    current_step: str
    outline_data: Optional[Dict[str, Any]]
    master_video_url: Optional[str] = None
    characters: List[CharacterResponse] = []
    scenes: List[SceneResponse] = []
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)

class ModuleCreate(BaseModel):
    name: str
    category: str  # "image", "tts", "sfx", "llm"
    provider_type: str  # "gradio_space", "openai_compatible", "openrouter_tts", "mock"
    endpoint: Optional[str] = None
    model_name: Optional[str] = None
    api_key: Optional[str] = None
    parameters: Optional[Dict[str, Any]] = None
    description: Optional[str] = ""
    is_active: Optional[bool] = False

class ModuleUpdate(BaseModel):
    name: Optional[str] = None
    endpoint: Optional[str] = None
    model_name: Optional[str] = None
    api_key: Optional[str] = None
    parameters: Optional[Dict[str, Any]] = None
    description: Optional[str] = None
    is_active: Optional[bool] = None

class ModuleResponse(BaseModel):
    id: str
    name: str
    category: str
    provider_type: str
    endpoint: Optional[str]
    model_name: Optional[str]
    api_key: Optional[str] = None
    parameters: Optional[Dict[str, Any]] = None
    description: Optional[str]
    is_active: bool
    is_builtin: bool
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class StorageSettingsStatusResponse(BaseModel):
    database_mode: Literal["local", "supabase"]
    configured_database_mode: Literal["local", "supabase"]
    dialect: str
    masked_database_url: str
    local_database_url: str
    has_supabase_url: bool
    masked_supabase_url: str
    media_storage_mode: Literal["local", "local_catbox", "catbox"]
    has_catbox_userhash: bool
    masked_catbox_userhash: str
    catbox_ready: bool
    on_render: bool
    requires_admin_key: bool
    runtime_updates_allowed: bool
    local_mirror_urls: Dict[str, str] = Field(default_factory=dict)


class DatabaseTestRequest(BaseModel):
    database_mode: Literal["local", "supabase"] = "supabase"
    supabase_db_url: Optional[str] = None
    admin_key: Optional[str] = None


class CatboxTestRequest(BaseModel):
    catbox_userhash: Optional[str] = None
    admin_key: Optional[str] = None


class StorageSettingsUpdateRequest(BaseModel):
    database_mode: Optional[Literal["local", "supabase"]] = None
    supabase_db_url: Optional[str] = None
    media_storage_mode: Optional[Literal["local", "local_catbox", "catbox"]] = None
    catbox_userhash: Optional[str] = None
    clear_catbox_userhash: bool = False
    admin_key: Optional[str] = None


class DatabaseMigrateRequest(BaseModel):
    source_url: Optional[str] = None
    target_url: Optional[str] = None
    upload_media_to_catbox: bool = True
    catbox_userhash: Optional[str] = None
    switch_to_target: bool = True
    admin_key: Optional[str] = None


class AuthStatusResponse(BaseModel):
    authenticated: bool
    auth_required: bool
    password_configured: bool
    on_render: bool


class AuthLoginRequest(BaseModel):
    password: str


class AuthLoginResponse(BaseModel):
    authenticated: bool
    token: Optional[str] = None


class TokenAddRequest(BaseModel):
    tokens: str


class TokenAddResponse(BaseModel):
    added: int
    skipped: int
    total: int


