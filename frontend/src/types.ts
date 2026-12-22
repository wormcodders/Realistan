export interface GlobalCharacter {
  id: string;
  name: string;
  default_tag: string;
  gender?: string;
  voice_id?: string;
  description: string;
  reference_image_url?: string;
  created_at: string;
  updated_at?: string;
}

export interface Character {
  id: string;
  episode_id: string;
  global_character_id?: string | null;
  name: string;
  tag: string;
  gender?: string;
  voice_id?: string;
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

export interface WordTiming {
  index: number;
  text: string;
  start_sec: number;
  end_sec: number;
}

export interface AudioTurnTiming {
  turn_index: number;
  slot: number;
  bubble_type: 'speech' | 'thought' | 'narration';
  text: string;
  raw_text?: string;
  start_sec: number;
  end_sec: number;
  duration_sec: number;
  lead_expr_sec?: number;
  tail_expr_sec?: number;
  timing_version?: number;
  timing_source?: 'openrouter_words' | 'acoustic_dp' | string;
  word_timings?: WordTiming[];
}

export type SfxPlacementMode = 'before' | 'after' | 'between' | 'at_time';

export interface SfxTimingConfig {
  mode: SfxPlacementMode;
  after_turn_index?: number;
  offset_sec?: number;
  insert_pause?: boolean;
  gap_sec?: number;
  volume?: number;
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
  previous_raw_image_url?: string;
  previous_image_url?: string;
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
  previous_audio_url?: string;
  previous_audio_duration?: number;
  previous_audio_turn_timings?: AudioTurnTiming[];
  audio_approved: boolean;
  sfx_prompt?: string;
  sfx_duration: number;
  sfx_audio_url?: string;
  sfx_timing?: SfxTimingConfig | null;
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

export interface ScenePlanItem {
  scene_number: number;
  beat: string;
  location_anchor?: string;
  visual_shot?: string;
  pace_action?: 'kept' | 'split' | 'merged' | 'created' | string;
  source_scene_numbers?: number[];
  pace_reason?: string;
  dialogue_slice?: string;
  sfx_prompt?: string | null;
  sfx_timing?: SfxTimingConfig | null;
}

export interface OptimizationSummary {
  original_scene_count: number;
  optimized_scene_count: number;
  split_count: number;
  merged_count: number;
  notes: string[];
}

export interface Episode {
  id: string;
  title?: string;
  cover_image_url?: string;
  premise?: string;
  narrator_voice?: string;
  narrator_voice_id?: string;
  aspect_ratio: string;
  current_step: 'CAST_SETUP' | 'OUTLINE_REVIEW' | 'SCRIPT_REVIEW' | 'MEDIA_REVIEW' | 'CLIPS_REVIEW' | 'COMPLETED';
  outline_data?: {
    title?: string;
    logline?: string;
    primary_setting?: string;
    synopsis?: string;
    characters_used?: Array<{ name: string; tag: string; role_in_episode: string }>;
    narrative_beats?: string[];
    scene_plans?: ScenePlanItem[];
    optimization_summary?: OptimizationSummary;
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
  media_storage_mode: 'local' | 'local_catbox' | 'catbox';
  has_catbox_userhash: boolean;
  masked_catbox_userhash: string;
  catbox_ready: boolean;
  on_render: boolean;
  requires_admin_key: boolean;
  runtime_updates_allowed: boolean;
  local_mirror_urls?: Record<string, string>;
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
    global_characters?: number;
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

export interface FishVoiceOption {
  voice_id: string;
  title: string;
  languages: string[];
  tags: string[];
  curated: boolean;
}

export interface VideoAccelStatus {
  mode: string;
  backend: 'nvenc' | 'cpu' | string;
  encoder: string;
  gpu_name?: string;
  label: string;
  recommended_concurrency: number;
}
