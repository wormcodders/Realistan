import axios from 'axios';
import {
  Episode,
  Character,
  Scene,
  SceneModifyResponse,
  TokenStatus,
  Drama3Tags,
  ProviderModule,
  StorageSettingsStatus,
  DatabaseTestResult,
  CatboxTestResult,
  DatabaseMigrateResult,
  AuthStatus,
} from '../types';

const API_ORIGIN = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/$/, '');
const API_BASE = `${API_ORIGIN}/api/v1`;
const TOKEN_STORAGE_KEY = 'realistan_admin_token';

axios.defaults.withCredentials = true;

let unauthorizedHandler: (() => void) | null = null;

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

  createEpisode: async (data: { title?: string; premise?: string; cover_image_url?: string }): Promise<Episode> => {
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
    return res.data;
  },

  orchestrateStoryline: async (id: string, target_scenes: number = 5, injected_data?: any): Promise<any> => {
    const res = await axios.post(`${API_BASE}/episodes/${id}/orchestrate`, { target_scenes, injected_data });
    return res.data;
  },

  importScript: async (id: string, data: any): Promise<Episode> => {
    const res = await axios.post(`${API_BASE}/episodes/${id}/import-script`, { data });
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
    return res.data;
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

  updateCharacter: async (id: string, data: Partial<Character>): Promise<Character> => {
    const res = await axios.patch(`${API_BASE}/characters/${id}`, data);
    return res.data;
  },

  uploadCharacterReference: async (id: string, file: File): Promise<{ reference_image_url: string }> => {
    const formData = new FormData();
    formData.append('file', file);
    const res = await axios.post(`${API_BASE}/characters/${id}/upload-reference`, formData);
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
    return res.data;
  },

  uploadCustomSceneImage: async (id: string, file: File): Promise<{ image_url: string }> => {
    const formData = new FormData();
    formData.append('file', file);
    const res = await axios.post(`${API_BASE}/scenes/${id}/upload-custom-image`, formData);
    return res.data;
  },

  generateSceneVoice: async (id: string, speed: number = 1.0): Promise<{ audio_url: string; audio_duration: number }> => {
    const res = await axios.post(`${API_BASE}/scenes/${id}/generate-voice?speed=${speed}`);
    return res.data;
  },

  adjustSceneVoiceSpeed: async (id: string, speed: number): Promise<{ audio_url: string; audio_duration: number }> => {
    const res = await axios.post(`${API_BASE}/scenes/${id}/adjust-voice-speed`, { speed });
    return res.data;
  },

  generateSceneSfx: async (id: string): Promise<{ sfx_audio_url: string; cached: boolean }> => {
    const res = await axios.post(`${API_BASE}/scenes/${id}/generate-sfx`);
    return res.data;
  },

  renderSceneClip: async (
    id: string,
    motionStyle: string = 'push_in',
    animateDialogue: boolean = true,
    sfxPosition: 'before' | 'after' = 'before'
  ): Promise<{ clip_url: string }> => {
    const res = await axios.post(`${API_BASE}/scenes/${id}/render-clip?motion_style=${motionStyle}&animate_dialogue=${animateDialogue}&sfx_position=${sfxPosition}&sfx_gap=1.5`);
    return res.data;
  },

  batchGenerateImages: async (episodeId: string): Promise<{ generated_count: number }> => {
    const res = await axios.post(`${API_BASE}/episodes/${episodeId}/batch-generate-images`);
    return res.data;
  },

  batchGenerateVoices: async (episodeId: string): Promise<{ generated_count: number }> => {
    const res = await axios.post(`${API_BASE}/episodes/${episodeId}/batch-generate-voices`);
    return res.data;
  },

  batchRenderClips: async (
    episodeId: string,
    motionStyle: string = 'push_in',
    animateDialogue: boolean = true,
    sfxPosition: 'before' | 'after' = 'before'
  ): Promise<{ rendered_count: number }> => {
    const res = await axios.post(`${API_BASE}/episodes/${episodeId}/batch-render-clips?motion_style=${motionStyle}&animate_dialogue=${animateDialogue}&sfx_position=${sfxPosition}&sfx_gap=1.5`);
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
  getStorageSettings: async (): Promise<StorageSettingsStatus> => {
    const res = await axios.get(`${API_BASE}/settings/storage`);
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
    media_storage_mode?: 'local' | 'catbox';
    catbox_userhash?: string;
    clear_catbox_userhash?: boolean;
    admin_key?: string;
  }): Promise<StorageSettingsStatus> => {
    const res = await axios.put(`${API_BASE}/settings/storage`, payload);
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
    return res.data;
  },

  // Asset URL converter
  getMediaUrl: (path?: string): string => {
    if (!path) return '';
    if (path.startsWith('http://') || path.startsWith('https://')) return path;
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
