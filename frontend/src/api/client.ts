import axios from 'axios';
import {
  Episode,
  Character,
  GlobalCharacter,
  Scene,
  SceneModifyResponse,
  AudioTurnTiming,
  TokenStatus,
  Drama3Tags,
  ProviderModule,
  StorageSettingsStatus,
  DatabaseTestResult,
  CatboxTestResult,
  DatabaseMigrateResult,
  AuthStatus,
  FishVoiceOption,
  SfxTimingConfig,
  VideoAccelStatus,
} from '../types';

const API_ORIGIN = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/$/, '');
const API_BASE = `${API_ORIGIN}/api/v1`;
const TOKEN_STORAGE_KEY = 'realistan_admin_token';

axios.defaults.withCredentials = true;

let unauthorizedHandler: (() => void) | null = null;
let _mediaMode: 'local' | 'local_catbox' | 'catbox' = 'local';
let _onRender = false;
let _hasLoadedStorageConfig = false;
let _localMirrorUrls: Record<string, string> = {};

function _syncMirrorConfig(status?: StorageSettingsStatus | null): void {
  if (!status) return;
  _mediaMode = status.media_storage_mode;
  _onRender = Boolean(status.on_render);
  _hasLoadedStorageConfig = true;
  _localMirrorUrls = status.local_mirror_urls || {};
}

async function _refreshMirrorsIfLocal(): Promise<void> {
  if (_onRender || _mediaMode === 'catbox') return;
  try {
    const res = await axios.get<StorageSettingsStatus>(`${API_BASE}/settings/storage`);
    _syncMirrorConfig(res.data);
  } catch {
    // Fallback endpoint (/settings/local-media) still resolves newly created local mirrors cleanly.
  }
}

function getStoredToken(): string | null {
  try {
    return window.localStorage.getItem(TOKEN_STORAGE_KEY);
  } catch {
    return null;
  }
}

function setStoredToken(token: string | null): void {
  try {
    if (token) {
      window.localStorage.setItem(TOKEN_STORAGE_KEY, token);
    } else {
      window.localStorage.removeItem(TOKEN_STORAGE_KEY);
    }
  } catch {
    // Ignore storage errors (private mode, etc.)
  }
}

axios.interceptors.request.use((config) => {
  const token = getStoredToken();
  if (token) {
    const headers = axios.AxiosHeaders.from(config.headers);
    if (!headers.get('Authorization')) {
      headers.set('Authorization', `Bearer ${token}`);
    }
    config.headers = headers;
  }
  return config;
});

axios.interceptors.response.use(
  (response) => response,
  (error) => {
    const status = error?.response?.status;
    const reqUrl: string = error?.config?.url || '';
    const isAuthEndpoint = reqUrl.includes('/auth/login') || reqUrl.includes('/auth/status') || reqUrl.includes('/auth/logout');
    if (status === 401 && !isAuthEndpoint) {
      setStoredToken(null);
      if (unauthorizedHandler) {
        unauthorizedHandler();
      }
    }
    return Promise.reject(error);
  }
);

export const api = {
  // Authentication
  setUnauthorizedHandler: (handler: (() => void) | null) => {
    unauthorizedHandler = handler;
  },

  getAuthStatus: async (): Promise<AuthStatus> => {
    const res = await axios.get(`${API_BASE}/auth/status`);
    return res.data;
  },

  loginWithPassword: async (password: string): Promise<{ authenticated: boolean; token?: string }> => {
    const res = await axios.post(`${API_BASE}/auth/login`, { password });
    if (res.data?.token) {
      setStoredToken(res.data.token);
    }
    return res.data;
  },

  logout: async (): Promise<void> => {
    setStoredToken(null);
    try {
      await axios.post(`${API_BASE}/auth/logout`);
    } catch {
      // Clear local session regardless
    }
  },

  // Episodes
  listEpisodes: async (): Promise<Episode[]> => {
    const res = await axios.get(`${API_BASE}/episodes`);
    return res.data;
  },

  createEpisode: async (data: {
    title?: string;
    premise?: string;
    cover_image_url?: string;
    narrator_voice?: string;
    narrator_voice_id?: string;
  }): Promise<Episode> => {
    const res = await axios.post(`${API_BASE}/episodes`, data);
    return res.data;
  },

  getEpisode: async (id: string): Promise<Episode> => {
    const res = await axios.get(`${API_BASE}/episodes/${id}`);
    return res.data;
  },

  updateEpisode: async (id: string, data: Partial<Episode>): Promise<Episode> => {
    const res = await axios.patch(`${API_BASE}/episodes/${id}`, data);
    return res.data;
  },

  deleteEpisode: async (id: string): Promise<void> => {
    await axios.delete(`${API_BASE}/episodes/${id}`);
  },

  uploadCover: async (id: string, file: File): Promise<{ cover_image_url: string }> => {
    const formData = new FormData();
    formData.append('file', file);
    const res = await axios.post(`${API_BASE}/episodes/${id}/upload-cover`, formData);
    await _refreshMirrorsIfLocal();
    return res.data;
  },

  orchestrateStoryline: async (
    id: string,
    target_scenes: number = 5,
    injected_data?: any,
    smart_pace: boolean = true
  ): Promise<any> => {
    const res = await axios.post(`${API_BASE}/episodes/${id}/orchestrate`, { target_scenes, injected_data, smart_pace });
    return res.data;
  },

  importScript: async (
    id: string,
    data: any,
    smart_pace: boolean = true,
    use_ai_pacing: boolean = false
  ): Promise<Episode> => {
    const res = await axios.post(`${API_BASE}/episodes/${id}/import-script`, { data, smart_pace, use_ai_pacing });
    return res.data;
  },

  approveOutline: async (
    id: string,
    mode: 'all_sequential' | 'first_only' | 'empty' = 'all_sequential'
  ): Promise<Episode> => {
    const res = await axios.post(`${API_BASE}/episodes/${id}/approve-outline`, { mode });
    return res.data;
  },

  renderFinalEpisode: async (id: string): Promise<{ master_video_url: string; status: string }> => {
    const res = await axios.post(`${API_BASE}/episodes/${id}/render-episode`);
    await _refreshMirrorsIfLocal();
    return res.data;
  },

  // Global Cast Library
  listGlobalCast: async (): Promise<GlobalCharacter[]> => {
    const res = await axios.get(`${API_BASE}/global-cast`);
    return res.data;
  },

  createGlobalCharacter: async (data: {
    name: string;
    default_tag?: string;
    gender?: string;
    voice_id?: string;
    description?: string;
  }): Promise<GlobalCharacter> => {
    const res = await axios.post(`${API_BASE}/global-cast`, data);
    return res.data;
  },

  updateGlobalCharacter: async (
    id: string,
    data: Partial<Pick<GlobalCharacter, 'name' | 'default_tag' | 'gender' | 'voice_id' | 'description'>>
  ): Promise<GlobalCharacter> => {
    const res = await axios.patch(`${API_BASE}/global-cast/${id}`, data);
    return res.data;
  },

  uploadGlobalCharacterReference: async (id: string, file: File): Promise<{ reference_image_url: string }> => {
    const formData = new FormData();
    formData.append('file', file);
    const res = await axios.post(`${API_BASE}/global-cast/${id}/upload-reference`, formData);
    await _refreshMirrorsIfLocal();
    return res.data;
  },

  deleteGlobalCharacter: async (id: string): Promise<void> => {
    await axios.delete(`${API_BASE}/global-cast/${id}`);
  },

  // Characters
  listCharacters: async (episodeId: string): Promise<Character[]> => {
    const res = await axios.get(`${API_BASE}/episodes/${episodeId}/characters`);
    return res.data;
  },

  createCharacter: async (episodeId: string, data: Partial<Character>): Promise<Character> => {
    const res = await axios.post(`${API_BASE}/episodes/${episodeId}/characters`, data);
    return res.data;
  },

  addCharactersFromGlobal: async (episodeId: string, globalCharacterIds: string[]): Promise<Character[]> => {
    const res = await axios.post(`${API_BASE}/episodes/${episodeId}/characters/from-global`, {
      global_character_ids: globalCharacterIds,
    });
    return res.data;
  },

  updateCharacter: async (id: string, data: Partial<Character>): Promise<Character> => {
    const res = await axios.patch(`${API_BASE}/characters/${id}`, data);
    return res.data;
  },

  saveCharacterToGlobal: async (id: string): Promise<GlobalCharacter> => {
    const res = await axios.post(`${API_BASE}/characters/${id}/save-to-global`);
    return res.data;
  },

  syncCharacterFromGlobal: async (id: string): Promise<Character> => {
    const res = await axios.post(`${API_BASE}/characters/${id}/sync-from-global`);
    return res.data;
  },

  uploadCharacterReference: async (id: string, file: File): Promise<{ reference_image_url: string }> => {
    const formData = new FormData();
    formData.append('file', file);
    const res = await axios.post(`${API_BASE}/characters/${id}/upload-reference`, formData);
    await _refreshMirrorsIfLocal();
    return res.data;
  },

  uploadCharacterVoice: async (id: string, file: File): Promise<{ voice_sample_audio_url: string }> => {
    const formData = new FormData();
    formData.append('file', file);
    const res = await axios.post(`${API_BASE}/characters/${id}/upload-voice`, formData);
    return res.data;
  },

  deleteCharacter: async (id: string): Promise<void> => {
    await axios.delete(`${API_BASE}/characters/${id}`);
  },

  // Scenes
  updateScene: async (id: string, data: Partial<Scene>): Promise<Scene> => {
    const res = await axios.patch(`${API_BASE}/scenes/${id}`, data);
    return res.data;
  },

  generateNextScene: async (
    episodeId: string,
    options?: { instruction?: string; beat?: string }
  ): Promise<Scene> => {
    const res = await axios.post(`${API_BASE}/episodes/${episodeId}/scenes/generate-next`, options || {});
    return res.data;
  },

  createManualScene: async (
    episodeId: string,
    data: { scene_heading?: string; speaker?: string; dialogue?: string; image_prompt?: string; sfx_prompt?: string | null; sfx_duration?: number }
  ): Promise<Scene> => {
    const res = await axios.post(`${API_BASE}/episodes/${episodeId}/scenes`, data);
    return res.data;
  },

  modifySceneWithAI: async (
    sceneId: string,
    instruction: string,
    truncateDownstream: boolean = true
  ): Promise<SceneModifyResponse> => {
    const res = await axios.post(`${API_BASE}/scenes/${sceneId}/modify`, {
      instruction,
      truncate_downstream: truncateDownstream
    });
    return res.data;
  },

  deleteScene: async (sceneId: string): Promise<{ status: string; id: string; remaining_count: number }> => {
    const res = await axios.delete(`${API_BASE}/scenes/${sceneId}`);
    return res.data;
  },

  generateSceneImage: async (id: string): Promise<{ image_url: string }> => {
    const res = await axios.post(`${API_BASE}/scenes/${id}/generate-image`);
    await _refreshMirrorsIfLocal();
    return res.data;
  },

  burnSceneBubbles: async (
    id: string,
    options?: {
      positions?: Array<{ bubble_idx?: number; slot: number; speaker_slot?: number; x_pct: number; y_pct: number; w_pct?: number; h_pct?: number; tail_dir?: string; bubble_type?: 'speech' | 'thought'; font_size?: number }>;
      swap?: boolean;
      preview_turn?: number;
    }
  ): Promise<{ image_url: string; bubble_positions?: Array<{ bubble_idx?: number; slot: number; speaker_slot?: number; x_pct: number; y_pct: number; w_pct?: number; h_pct?: number; tail_dir?: string; bubble_type?: 'speech' | 'thought'; font_size?: number }> }> => {
    const res = await axios.post(`${API_BASE}/scenes/${id}/burn-bubbles`, options || {});
    await _refreshMirrorsIfLocal();
    return res.data;
  },

  toggleSceneBubbles: async (
    id: string,
    options?: {
      positions?: Array<{ bubble_idx?: number; slot: number; speaker_slot?: number; x_pct: number; y_pct: number; w_pct?: number; h_pct?: number; tail_dir?: string; bubble_type?: 'speech' | 'thought'; font_size?: number }>;
      swap?: boolean;
      preview_turn?: number;
    }
  ): Promise<{ image_url: string; has_bubbles: boolean; bubble_positions?: Array<{ bubble_idx?: number; slot: number; speaker_slot?: number; x_pct: number; y_pct: number; w_pct?: number; h_pct?: number; tail_dir?: string; bubble_type?: 'speech' | 'thought'; font_size?: number }> }> => {
    const res = await axios.post(`${API_BASE}/scenes/${id}/toggle-bubbles`, options || {});
    await _refreshMirrorsIfLocal();
    return res.data;
  },

  uploadCustomSceneImage: async (id: string, file: File): Promise<{ image_url: string }> => {
    const formData = new FormData();
    formData.append('file', file);
    const res = await axios.post(`${API_BASE}/scenes/${id}/upload-custom-image`, formData);
    await _refreshMirrorsIfLocal();
    return res.data;
  },

  generateSceneVoice: async (id: string, speed: number = 1.0): Promise<{ audio_url: string; audio_duration: number }> => {
    const res = await axios.post(`${API_BASE}/scenes/${id}/generate-voice?speed=${speed}`);
    await _refreshMirrorsIfLocal();
    return res.data;
  },

  adjustSceneVoiceSpeed: async (id: string, speed: number): Promise<{ audio_url: string; audio_duration: number }> => {
    const res = await axios.post(`${API_BASE}/scenes/${id}/adjust-voice-speed`, { speed });
    await _refreshMirrorsIfLocal();
    return res.data;
  },

  realignSceneTimings: async (id: string): Promise<{ audio_turn_timings: AudioTurnTiming[] | null; audio_duration: number }> => {
    const res = await axios.post(`${API_BASE}/scenes/${id}/realign-timings`);
    return res.data;
  },

  generateSceneSfx: async (
    id: string,
    options?: { prompt?: string; duration?: number; force_regenerate?: boolean }
  ): Promise<{ sfx_audio_url: string; cached: boolean; sfx_prompt?: string; sfx_duration?: number }> => {
    const res = await axios.post(`${API_BASE}/scenes/${id}/generate-sfx`, options || {});
    await _refreshMirrorsIfLocal();
    return res.data;
  },

  restorePreviousSceneImage: async (id: string): Promise<{ image_url: string; raw_image_url: string }> => {
    const res = await axios.post(`${API_BASE}/scenes/${id}/restore-previous-image`);
    await _refreshMirrorsIfLocal();
    return res.data;
  },

  restorePreviousSceneVoice: async (id: string): Promise<{ audio_url: string; audio_duration: number }> => {
    const res = await axios.post(`${API_BASE}/scenes/${id}/restore-previous-voice`);
    await _refreshMirrorsIfLocal();
    return res.data;
  },

  cleanupStorage: async (options?: {
    includeLocalSqliteRefs?: boolean;
    clearTemp?: boolean;
    adminKey?: string;
  }): Promise<{
    ok: boolean;
    removed_media_files: number;
    removed_sfx_files: number;
    removed_temp_files: number;
    deduplicated_sfx_rows: number;
    retained_referenced_files: number;
    freed_mb: number;
  }> => {
    const params = new URLSearchParams({
      include_local_sqlite_refs: String(options?.includeLocalSqliteRefs ?? true),
      clear_temp: String(options?.clearTemp ?? true),
    });
    const res = await axios.post(
      `${API_BASE}/settings/cleanup-storage?${params.toString()}`,
      {},
      {
        headers: options?.adminKey ? { 'X-Settings-Admin-Key': options.adminKey } : undefined,
      }
    );
    return res.data;
  },

  previewSceneAudioMix: async (id: string, sfxTiming?: SfxTimingConfig | null): Promise<Blob> => {
    const res = await axios.post(`${API_BASE}/scenes/${id}/preview-mix`, sfxTiming || null, {
      responseType: 'blob',
    });
    return res.data;
  },

  renderSceneClip: async (
    id: string,
    motionStyle: string = 'speaker_focus',
    animateDialogue: boolean = true,
    sfxPosition?: 'before' | 'after'
  ): Promise<{ clip_url: string }> => {
    const sfxQuery = sfxPosition ? `&sfx_position=${sfxPosition}&sfx_gap=1.5` : '';
    const res = await axios.post(`${API_BASE}/scenes/${id}/render-clip?motion_style=${motionStyle}&animate_dialogue=${animateDialogue}${sfxQuery}`);
    await _refreshMirrorsIfLocal();
    return res.data;
  },

  batchGenerateImages: async (episodeId: string): Promise<{ generated_count: number }> => {
    const res = await axios.post(`${API_BASE}/episodes/${episodeId}/batch-generate-images`);
    await _refreshMirrorsIfLocal();
    return res.data;
  },

  batchGenerateVoices: async (episodeId: string): Promise<{ generated_count: number }> => {
    const res = await axios.post(`${API_BASE}/episodes/${episodeId}/batch-generate-voices`);
    await _refreshMirrorsIfLocal();
    return res.data;
  },

  batchRenderClips: async (
    episodeId: string,
    motionStyle: string = 'speaker_focus',
    animateDialogue: boolean = true,
    sfxPosition?: 'before' | 'after'
  ): Promise<{ rendered_count: number }> => {
    const sfxQuery = sfxPosition ? `&sfx_position=${sfxPosition}&sfx_gap=1.5` : '';
    const res = await axios.post(`${API_BASE}/episodes/${episodeId}/batch-render-clips?motion_style=${motionStyle}&animate_dialogue=${animateDialogue}${sfxQuery}`);
    await _refreshMirrorsIfLocal();
    return res.data;
  },

  // Tokens & Tags
  getTokenStatus: async (): Promise<TokenStatus[]> => {
    const res = await axios.get(`${API_BASE}/tokens/status`);
    return res.data;
  },

  addTokens: async (tokens: string): Promise<{ added: number; skipped: number; total: number }> => {
    const res = await axios.post(`${API_BASE}/tokens`, { tokens });
    return res.data;
  },

  deleteToken: async (tokenHash: string): Promise<void> => {
    await axios.delete(`${API_BASE}/tokens/${tokenHash}`);
  },

  searchFishVoices: async (query = '', language = 'hi'): Promise<FishVoiceOption[]> => {
    const res = await axios.get(`${API_BASE}/tokens/fish-voices`, {
      params: { query, language },
    });
    return res.data;
  },

  resetTokens: async (): Promise<void> => {
    await axios.post(`${API_BASE}/tokens/reset`);
  },

  resetSingleToken: async (tokenHash: string): Promise<void> => {
    await axios.post(`${API_BASE}/tokens/${tokenHash}/reset`);
  },

  getDrama3Tags: async (): Promise<Drama3Tags> => {
    const res = await axios.get(`${API_BASE}/tokens/drama3-tags`);
    return res.data;
  },

  // Modules & AI Providers
  listModules: async (): Promise<ProviderModule[]> => {
    const res = await axios.get(`${API_BASE}/modules`);
    return res.data;
  },

  createModule: async (data: Partial<ProviderModule>): Promise<ProviderModule> => {
    const res = await axios.post(`${API_BASE}/modules`, data);
    return res.data;
  },

  activateModule: async (id: string): Promise<ProviderModule> => {
    const res = await axios.post(`${API_BASE}/modules/${id}/activate`);
    return res.data;
  },

  updateModule: async (id: string, data: Partial<ProviderModule>): Promise<ProviderModule> => {
    const res = await axios.patch(`${API_BASE}/modules/${id}`, data);
    return res.data;
  },

  deleteModule: async (id: string): Promise<void> => {
    await axios.delete(`${API_BASE}/modules/${id}`);
  },

  // Storage & Database Settings
  getVideoAccelStatus: async (): Promise<VideoAccelStatus> => {
    const res = await axios.get(`${API_BASE}/settings/video-accel`);
    return res.data;
  },

  getStorageSettings: async (): Promise<StorageSettingsStatus> => {
    const res = await axios.get(`${API_BASE}/settings/storage`);
    _syncMirrorConfig(res.data);
    return res.data;
  },

  testDatabaseSettings: async (payload: {
    database_mode: 'local' | 'supabase';
    supabase_db_url?: string;
    admin_key?: string;
  }): Promise<DatabaseTestResult> => {
    const res = await axios.post(`${API_BASE}/settings/database/test`, payload);
    return res.data;
  },

  testCatboxSettings: async (payload: {
    catbox_userhash?: string;
    admin_key?: string;
  }): Promise<CatboxTestResult> => {
    const res = await axios.post(`${API_BASE}/settings/storage/test-catbox`, payload);
    return res.data;
  },

  updateStorageSettings: async (payload: {
    database_mode?: 'local' | 'supabase';
    supabase_db_url?: string;
    media_storage_mode?: 'local' | 'local_catbox' | 'catbox';
    catbox_userhash?: string;
    clear_catbox_userhash?: boolean;
    admin_key?: string;
  }): Promise<StorageSettingsStatus> => {
    const res = await axios.put(`${API_BASE}/settings/storage`, payload);
    _syncMirrorConfig(res.data);
    return res.data;
  },

  syncLocalMediaToCatbox: async (payload?: {
    catbox_userhash?: string;
    admin_key?: string;
  }): Promise<{
    ok: boolean;
    uploaded_files: number;
    updated_references: number;
    already_remote: number;
    skipped_missing: number;
  }> => {
    const res = await axios.post(`${API_BASE}/settings/sync-catbox`, payload || {});
    await _refreshMirrorsIfLocal();
    return res.data;
  },

  migrateDatabase: async (payload: {
    target_url?: string;
    upload_media_to_catbox: boolean;
    catbox_userhash?: string;
    switch_to_target: boolean;
    admin_key?: string;
  }): Promise<DatabaseMigrateResult> => {
    const res = await axios.post(`${API_BASE}/settings/database/migrate`, payload);
    if (res.data?.active_status) {
      _syncMirrorConfig(res.data.active_status);
    }
    return res.data;
  },

  appendCacheBust: (url: string, key: string | number): string => {
    if (!url) return '';
    return `${url}${url.includes('?') ? '&' : '?'}v=${encodeURIComponent(String(key))}`;
  },

  // Asset URL converter
  getMediaUrl: (path?: string): string => {
    if (!path) return '';
    if (path.startsWith('http://') || path.startsWith('https://')) {
      const prefersLocal =
        _hasLoadedStorageConfig &&
        !_onRender &&
        (_mediaMode === 'local' || _mediaMode === 'local_catbox');
      if (prefersLocal) {
        const localRel = _localMirrorUrls[path];
        if (localRel) {
          return `${API_ORIGIN}${localRel}`;
        }
        return `${API_BASE}/settings/local-media?url=${encodeURIComponent(path)}`;
      }
      return path;
    }
    const clean = path.replace(/\\/g, '/');
    const idx = clean.indexOf('/storage/media/');
    if (idx !== -1) {
      return `${API_ORIGIN}/media/${clean.substring(idx + '/storage/media/'.length)}`;
    }
    const sfxIdx = clean.indexOf('/storage/sfx_cache/');
    if (sfxIdx !== -1) {
      return `${API_ORIGIN}/sfx_cache/${clean.substring(sfxIdx + '/storage/sfx_cache/'.length)}`;
    }
    const parts = clean.split('/');
    return `${API_ORIGIN}/media/${parts[parts.length - 1]}`;
  }
};
