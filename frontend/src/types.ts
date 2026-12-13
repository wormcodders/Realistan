export interface Character {
  id: string;
  episode_id: string;
  name: string;
  tag: string;
  gender?: string;
  description: string;
  reference_image_url?: string;
  voice_sample_audio_url?: string;
  voice_sample_transcript?: string;
  speaker_slot: number;
  created_at: string;
}

export interface SceneAIHistoryEntry {
  instruction: string;
  action?: string;
  heading?: string;
  dialogue_preview?: string;
  timestamp?: string;
}

export interface AudioTurnTiming {
  turn_index: number;
  slot: number;
  bubble_type: 'speech' | 'thought' | 'narration';
  text: string;
  start_sec: number;
  end_sec: number;
  duration_sec: number;
}

export interface Scene {
  id: string;
  episode_id: string;
  scene_number: number;
  scene_heading?: string;
  speaker: string;
  character_ids: string[];
  dialogue: string;
  ai_history?: SceneAIHistoryEntry[];
  image_prompt: string;
  raw_image_url?: string;
  image_url?: string;
  image_approved: boolean;
  bubble_positions?: Array<{
    bubble_idx?: number;
    slot: number;
    speaker_slot?: number;
    x_pct: number;
    y_pct: number;
    w_pct?: number;
    h_pct?: number;
    tail_dir?: string;
    bubble_type?: 'speech' | 'thought';
    font_size?: number;
  }>;
  audio_url?: string;
  audio_duration: number;
  audio_turn_timings?: AudioTurnTiming[];
  audio_approved: boolean;
  sfx_prompt?: string;
  sfx_duration: number;
  sfx_audio_url?: string;
  sfx_approved: boolean;
  clip_url?: string;
  clip_approved: boolean;
  status: string;
  created_at: string;
}

export interface SceneModifyResponse {
  scene: Scene;
  scenes: Scene[];
  truncated_count: number;
}

export interface Episode {
  id: string;
  title?: string;
  cover_image_url?: string;
  premise?: string;
  narrator_voice?: string;
  aspect_ratio: string;
  current_step: 'CAST_SETUP' | 'OUTLINE_REVIEW' | 'SCRIPT_REVIEW' | 'MEDIA_REVIEW' | 'CLIPS_REVIEW' | 'COMPLETED';
  outline_data?: {
    title?: string;
    logline?: string;
    primary_setting?: string;
    synopsis?: string;
    characters_used?: Array<{ name: string; tag: string; role_in_episode: string }>;
    narrative_beats?: string[];
  };
  characters: Character[];
  scenes: Scene[];
  master_video_url?: string;
  created_at: string;
  updated_at: string;
}

export interface ServiceStatus {
  is_exhausted: boolean;
  remaining_seconds: number;
  cooldown_until?: string | null;
}

export interface TokenStatus {
  token_hash?: string;
  masked_token: string;
  pool_order?: number;
  in_flight?: number;
  is_exhausted: boolean;
  is_fully_exhausted?: boolean;
  has_cooldown?: boolean;
  remaining_seconds: number;
  exhausted_until?: string;
  services?: {
    image: ServiceStatus;
    tts: ServiceStatus;
    sfx: ServiceStatus;
  };
  success_count: number;
  failure_count: number;
  last_used_at?: string;
}

export interface Drama3Tags {
  speaker_tags: string[];
  point_emotion_tags: string[];
  scoped_tags: string[];
  style_prefixes: string[];
}

export interface ProviderModule {
  id: string;
  name: string;
  category: 'image' | 'tts' | 'sfx' | 'llm';
  provider_type: 'gradio_space' | 'openai_compatible' | 'openrouter_tts' | 'mock';
  endpoint?: string;
  model_name?: string;
  api_key?: string;
  parameters?: Record<string, any> | null;
  description?: string;
  is_active: boolean;
  is_builtin: boolean;
  created_at: string;
}

export interface StorageSettingsStatus {
  database_mode: 'local' | 'supabase';
  configured_database_mode: 'local' | 'supabase';
  dialect: string;
  masked_database_url: string;
  local_database_url: string;
  has_supabase_url: boolean;
  masked_supabase_url: string;
  media_storage_mode: 'local' | 'catbox';
  has_catbox_userhash: boolean;
  masked_catbox_userhash: string;
  catbox_ready: boolean;
  on_render: boolean;
  requires_admin_key: boolean;
  runtime_updates_allowed: boolean;
}

export interface DatabaseTestResult {
  ok: boolean;
  dialect: string;
  masked_url: string;
}

export interface CatboxTestResult {
  ok: boolean;
  uploaded_url: string;
  deleted_remote: boolean;
}

export interface DatabaseMigrateResult {
  ok: boolean;
  source: string;
  target: string;
  counts: {
    episodes: number;
    characters: number;
    scenes: number;
    provider_modules: number;
    sfx_cache: number;
    hf_tokens: number;
    uploaded_media: number;
  };
  active_status?: StorageSettingsStatus;
}

export interface AuthStatus {
  authenticated: boolean;
  auth_required: boolean;
  password_configured: boolean;
  on_render: boolean;
}
