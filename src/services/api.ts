import axios, { AxiosError, type InternalAxiosRequestConfig } from 'axios';

const API_ORIGIN = (import.meta.env?.VITE_API_ORIGIN || '').trim().replace(/\/$/, '');

// Short-lived access token held strictly in JS memory (never localStorage / sessionStorage)
let inMemoryAccessToken: string | null = null;
let inMemoryWorkspaceId: string | null = null;
let demoModeActive = false;
let onSessionExpiredCallback: (() => void) | null = null;

// Single-flight refresh state to avoid parallel refresh races
let refreshPromise: Promise<string | null> | null = null;

interface RetryableConfig extends InternalAxiosRequestConfig {
  _retry?: boolean;
  _skipAuthRefresh?: boolean;
}

export function setApiAccessToken(token: string | null) {
  inMemoryAccessToken = token;
}

export function getApiAccessToken(): string | null {
  return inMemoryAccessToken;
}

export function setApiWorkspaceId(workspaceId: string | null) {
  inMemoryWorkspaceId = workspaceId;
}

export function setApiDemoMode(enabled: boolean) {
  demoModeActive = enabled;
  if (enabled) {
    inMemoryAccessToken = null;
    inMemoryWorkspaceId = null;
  }
}

export function setOnSessionExpired(cb: (() => void) | null) {
  onSessionExpiredCallback = cb;
}

export function isApiOriginConfigured(): boolean {
  return Boolean(API_ORIGIN);
}

export function getApiOrigin(): string {
  return API_ORIGIN;
}

function readCookie(name: string): string | null {
  if (typeof document === 'undefined') return null;
  const escaped = name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const match = document.cookie.match(new RegExp(`(?:^|; )${escaped}=([^;]*)`));
  return match ? decodeURIComponent(match[1]) : null;
}

function isAuthEndpoint(url?: string): boolean {
  if (!url) return false;
  return (
    url.includes('/auth/login/') ||
    url.includes('/auth/register/') ||
    url.includes('/auth/refresh/') ||
    url.includes('/auth/logout/') ||
    url.includes('/auth/csrf/') ||
    url.includes('/auth/password-reset/')
  );
}

export const apiClient = axios.create({
  baseURL: API_ORIGIN ? `${API_ORIGIN}/api/v1` : '/api/v1',
  timeout: 12000,
  withCredentials: true,
  headers: {
    'Content-Type': 'application/json',
    'X-Requested-With': 'XMLHttpRequest',
  },
});

apiClient.interceptors.request.use((config) => {
  const url = config.url || '';
  if (demoModeActive && !isAuthEndpoint(url)) {
    return Promise.reject(
      new Error('Demo mode is isolated. Sign in to a real workspace to access production APIs.')
    );
  }
  config.headers['X-Requested-With'] = 'XMLHttpRequest';
  const csrfToken = readCookie('csrftoken');
  if (csrfToken && config.method && !['get', 'head', 'options'].includes(config.method.toLowerCase())) {
    config.headers['X-CSRFToken'] = csrfToken;
  }
  if (inMemoryAccessToken && !isAuthEndpoint(url)) {
    config.headers.Authorization = `Bearer ${inMemoryAccessToken}`;
  }
  if (inMemoryWorkspaceId && !isAuthEndpoint(url)) {
    config.headers['X-Workspace-Id'] = inMemoryWorkspaceId;
  }
  return config;
});

export async function refreshAccessToken(): Promise<string | null> {
  if (refreshPromise) return refreshPromise;
  refreshPromise = (async () => {
    try {
      const resp = await axios.post(
        `${API_ORIGIN ? `${API_ORIGIN}/api/v1` : '/api/v1'}/auth/refresh/`,
        {},
        {
          timeout: 10000,
          withCredentials: true,
          headers: {
            'Content-Type': 'application/json',
            'X-Requested-With': 'XMLHttpRequest',
            ...(readCookie('csrftoken') ? { 'X-CSRFToken': readCookie('csrftoken') as string } : {}),
          },
        }
      );
      const nextToken = resp.data?.access as string | undefined;
      if (!nextToken) {
        inMemoryAccessToken = null;
        return null;
      }
      inMemoryAccessToken = nextToken;
      return nextToken;
    } catch {
      inMemoryAccessToken = null;
      return null;
    } finally {
      refreshPromise = null;
    }
  })();
  return refreshPromise;
}

apiClient.interceptors.response.use(
  (response) => response,
  async (error: AxiosError) => {
    const original = error.config as RetryableConfig | undefined;
    if (
      error.response?.status === 401 &&
      original &&
      !original._retry &&
      !original._skipAuthRefresh &&
      !isAuthEndpoint(original.url) &&
      !demoModeActive
    ) {
      original._retry = true;
      const newToken = await refreshAccessToken();
      if (newToken) {
        original.headers.Authorization = `Bearer ${newToken}`;
        return apiClient(original);
      }
      inMemoryAccessToken = null;
      inMemoryWorkspaceId = null;
      onSessionExpiredCallback?.();
    }
    return Promise.reject(error);
  }
);

export interface ParsedApiError {
  message: string;
  fieldErrors: Record<string, string>;
  isNetworkError: boolean;
  status?: number;
}

export function extractApiError(error: unknown, fallback = 'Request failed. Please try again.'): ParsedApiError {
  if (axios.isAxiosError(error)) {
    const status = error.response?.status;
    if (!error.response) {
      return {
        message: API_ORIGIN
          ? `Cannot reach the Django backend at ${API_ORIGIN}. Confirm the server is running and CORS is configured.`
          : 'Backend API origin (VITE_API_ORIGIN) is not configured or unreachable.',
        fieldErrors: {},
        isNetworkError: true,
      };
    }
    const data = error.response.data;
    const fieldErrors: Record<string, string> = {};
    if (data && typeof data === 'object' && !Array.isArray(data)) {
      for (const [key, value] of Object.entries(data as Record<string, unknown>)) {
        if (key === 'detail' || key === 'non_field_errors') continue;
        if (Array.isArray(value) && value.length > 0) {
          fieldErrors[key] = String(value[0]);
        } else if (typeof value === 'string') {
          fieldErrors[key] = value;
        }
      }
      if (typeof (data as Record<string, unknown>).detail === 'string') {
        return { message: String((data as Record<string, unknown>).detail), fieldErrors, isNetworkError: false, status };
      }
      const nonField = (data as Record<string, unknown>).non_field_errors;
      if (Array.isArray(nonField) && nonField.length > 0) {
        return { message: String(nonField[0]), fieldErrors, isNetworkError: false, status };
      }
      const firstFieldMsg = Object.values(fieldErrors)[0];
      if (firstFieldMsg) {
        return { message: firstFieldMsg, fieldErrors, isNetworkError: false, status };
      }
    }
    return { message: fallback, fieldErrors, isNetworkError: false, status };
  }
  if (error instanceof Error) {
    return { message: error.message || fallback, fieldErrors: {}, isNetworkError: false };
  }
  return { message: fallback, fieldErrors: {}, isNetworkError: false };
}

export interface PaginatedResponse<T> {
  count: number;
  next: string | null;
  previous: string | null;
  results: T[];
}

/**
 * Normalize DRF paginated responses ({ count, next, previous, results }) or plain arrays.
 */
export function unwrapList<T = Record<string, unknown>>(payload: unknown): T[] {
  if (Array.isArray(payload)) {
    return payload as T[];
  }
  if (payload && typeof payload === 'object' && Array.isArray((payload as PaginatedResponse<T>).results)) {
    return (payload as PaginatedResponse<T>).results;
  }
  return [];
}

/**
 * Typed client aligned 1:1 with backend/config/urls.py and DRF router endpoints.
 */
export const newspilotApi = {
  auth: {
    csrf: () => apiClient.get('/auth/csrf/'),
    register: (data: { email: string; password: string; full_name?: string; workspace_name?: string }) =>
      apiClient.post('/auth/register/', data),
    login: (data: { email: string; password: string }) =>
      apiClient.post('/auth/login/', data),
    refresh: () => refreshAccessToken(),
    logout: () => apiClient.post('/auth/logout/', {}),
    passwordReset: (email: string) =>
      apiClient.post('/auth/password-reset/', { email }),
    profile: () => apiClient.get('/auth/profile/'),
    updateProfile: (payload: { full_name?: string; profile?: Record<string, unknown> }) =>
      apiClient.patch('/auth/profile/', payload),
  },
  workspaces: {
    list: () => apiClient.get('/workspaces/'),
    create: (payload: { name: string; timezone?: string; automation_mode?: 'manual' | 'approval' | 'automatic' }) =>
      apiClient.post('/workspaces/', payload),
    update: (id: string, payload: Record<string, unknown>) =>
      apiClient.patch(`/workspaces/${id}/`, payload),
    members: () => apiClient.get('/workspaces/members/'),
    brandKits: () => apiClient.get('/workspaces/brand-kits/'),
    createBrandKit: (payload: Record<string, unknown>) =>
      apiClient.post('/workspaces/brand-kits/', payload),
    updateBrandKit: (id: string, payload: Record<string, unknown>) =>
      apiClient.patch(`/workspaces/brand-kits/${id}/`, payload),
    setAutomationMode: (id: string, automation_mode: 'manual' | 'approval' | 'automatic', confirmed = false) =>
      apiClient.post(`/workspaces/${id}/set_automation_mode/`, { automation_mode, confirmed }),
    setLicensedImagePolicy: (
      id: string,
      payload: {
        auto_discover_licensed_images?: boolean;
        auto_approve_verified_cc_images?: boolean;
        enable_wikimedia_commons?: boolean;
        enable_pexels?: boolean;
        enable_unsplash?: boolean;
        enable_nasa_media?: boolean;
        enable_stock_video_fallback?: boolean;
        enable_illustrative_photo_fallback?: boolean;
        enable_ai_illustration_fallback?: boolean;
        enable_text_only_fallback?: boolean;
        confirmed?: boolean;
      }
    ) => apiClient.post(`/workspaces/${id}/set_licensed_image_policy/`, payload),
    mediaProviderStatus: (id: string) =>
      apiClient.get(`/workspaces/${id}/media_provider_status/`),
    setDailyReelPolicy: (
      id: string,
      payload: {
        schedule_mode?: 'rolling_24_7' | 'fixed_batches';
        cycle_interval_minutes?: number;
        cycle_start_time_ist?: string;
        image_post_offset_1_minutes?: number;
        image_post_offset_2_minutes?: number;
        max_missed_cycles_per_tick?: number;
        morning_reel_slots?: string[];
        evening_reel_slots?: string[];
        daily_batch_size?: number;
        auto_reel_pipeline_enabled?: boolean;
        auto_24_7_enabled?: boolean;
        auto_approve_verified_content?: boolean;
        auto_prepare_ig_containers?: boolean;
        confirmed?: boolean;
      }
    ) => apiClient.post(`/workspaces/${id}/set_daily_reel_policy/`, payload),
    setDefaultAutomationVoice: (id: string, default_automation_voice_id: string) =>
      apiClient.post(`/workspaces/${id}/set_default_automation_voice/`, { default_automation_voice_id }),
  },
  sources: {
    list: () => apiClient.get('/news/sources/'),
    create: (payload: Record<string, unknown>) => apiClient.post('/news/sources/', payload),
    update: (id: string, payload: Record<string, unknown>) => apiClient.patch(`/news/sources/${id}/`, payload),
    remove: (id: string) => apiClient.delete(`/news/sources/${id}/`),
    testConnectivity: (id: string) => apiClient.post(`/news/sources/${id}/test_connectivity/`),
  },
  news: {
    list: () => apiClient.get('/news/'),
    detail: (id: string) => apiClient.get(`/news/${id}/`),
    update: (id: string, payload: Record<string, unknown>) => apiClient.patch(`/news/${id}/`, payload),
    collect: (workspace_id: string) => apiClient.post('/news/collect/', { workspace_id }),
    reclassify: () => apiClient.post('/news/reclassify/'),
    topHeadlines: (workspace_id: string) => apiClient.get('/news/top-headlines/', { params: { workspace_id } }),
    verify: (id: string) => apiClient.post(`/news/${id}/verify/`),
    summarize: (id: string, language: 'en' | 'ta' | 'hi') => apiClient.post(`/news/${id}/summarize/`, { language }),
    approve: (id: string) => apiClient.post(`/news/${id}/approve/`),
    reject: (id: string) => apiClient.post(`/news/${id}/reject/`),
    retryImage: (id: string, payload?: { original_url?: string; force?: boolean }) =>
      apiClient.post(`/news/${id}/retry-image/`, payload || {}),
    uploadPhoto: (id: string, formData: FormData) =>
      apiClient.post(`/news/${id}/upload-photo/`, formData, {
        headers: { 'Content-Type': 'multipart/form-data' },
      }),
    replaceImage: (id: string, payload: { image_url: string; image_source?: string; credit?: string; note?: string }) =>
      apiClient.post(`/news/${id}/replace-image/`, payload),
    approveImageRights: (
      id: string,
      payload: {
        decision: 'approve' | 'reject';
        license_type?: string;
        attribution?: string;
        credit?: string;
        permission_evidence?: string;
        note?: string;
        confirmed?: boolean;
      }
    ) => apiClient.post(`/news/${id}/approve-image-rights/`, payload),
    approveTextOnly: (
      id: string,
      payload: { enabled?: boolean; reason?: string; confirmed?: boolean }
    ) => apiClient.post(`/news/${id}/approve-text-only/`, payload),
    imageRightsAudit: (id: string) => apiClient.get(`/news/${id}/image-rights-audit/`),
    discoverLicensedImage: (id: string, payload?: { query?: string; force_replace?: boolean }) =>
      apiClient.post(`/news/${id}/discover-licensed-image/`, payload || {}),
  },
  templates: {
    list: () => apiClient.get('/templates/'),
    fontStatus: () => apiClient.get('/templates/font-status/'),
    create: (payload: Record<string, unknown>) => apiClient.post('/templates/', payload),
    update: (id: string, payload: Record<string, unknown>) => apiClient.patch(`/templates/${id}/`, payload),
    remove: (id: string) => apiClient.delete(`/templates/${id}/`),
    versions: (id: string) => apiClient.get(`/templates/${id}/versions/`),
    activate: (id: string, is_active: boolean) =>
      apiClient.post(`/templates/${id}/activate/`, { is_active }),
    rollback: (id: string, version_number: number) =>
      apiClient.post(`/templates/${id}/rollback/`, { version_number }),
    renderPng: (id: string, payload: Record<string, unknown>) =>
      apiClient.post(`/templates/${id}/render/`, payload, { responseType: 'blob' }),
    previewPng: (id: string, payload: Record<string, unknown>) =>
      apiClient.post(`/templates/${id}/preview/`, payload, { responseType: 'blob' }),
    generate: (payload: Record<string, unknown>) =>
      apiClient.post('/templates/generate/', payload, { timeout: 30000 }),
    generateWithTemplate: (id: string, payload: Record<string, unknown>) =>
      apiClient.post(`/templates/${id}/generate/`, payload, { timeout: 30000 }),
  },
  media: {
    list: () => apiClient.get('/media/'),
    create: (payload: Record<string, unknown>) => apiClient.post('/media/', payload),
    upload: (formData: FormData) =>
      apiClient.post('/media/upload/', formData, { headers: { 'Content-Type': 'multipart/form-data' } }),
    remove: (id: string) => apiClient.delete(`/media/${id}/`),
  },
  videos: {
    list: () => apiClient.get('/videos/'),
    templates: () => apiClient.get('/videos/templates/'),
    detail: (id: string) => apiClient.get(`/videos/${id}/`),
    remove: (id: string) => apiClient.delete(`/videos/${id}/`),
    voices: () => apiClient.get('/videos/voices/'),
    voicePreview: (payload: { text: string; voice_id: string }) => apiClient.post('/videos/voice-preview/', payload),
    generate: (payload: Record<string, unknown>) => apiClient.post('/videos/generate/', payload, { timeout: 30000 }),
    update: (id: string, payload: Record<string, unknown>) => apiClient.patch(`/videos/${id}/`, payload),
    createScene: (payload: Record<string, unknown>) => apiClient.post('/videos/scenes/', payload),
    updateScene: (sceneId: string, payload: Record<string, unknown>) => apiClient.patch(`/videos/scenes/${sceneId}/`, payload),
    deleteScene: (sceneId: string) => apiClient.delete(`/videos/scenes/${sceneId}/`),
    generateSubtitles: (id: string) => apiClient.post(`/videos/${id}/generate-subtitles/`),
    render: (id: string, payload: { dry_run?: boolean } = { dry_run: true }) =>
      apiClient.post(`/videos/${id}/render/`, { dry_run: payload.dry_run ?? true, schedule: false }),
    retry: (id: string, payload: { dry_run?: boolean } = { dry_run: true }) =>
      apiClient.post(`/videos/${id}/retry/`, { dry_run: payload.dry_run ?? true, schedule: false }),
    uploadImage: (id: string, formData: FormData) =>
      apiClient.post(`/videos/${id}/upload-image/`, formData, {
        headers: { 'Content-Type': 'multipart/form-data' },
        timeout: 30000,
      }),
    refreshImages: (id: string) => apiClient.post(`/videos/${id}/refresh-images/`, {}, { timeout: 30000 }),
    status: (id: string) => apiClient.get(`/videos/${id}/status/`),
  },
  instagram: {
    connect: (workspace_id: string, options?: { include_insights?: boolean }) =>
      apiClient.post('/instagram/connect/', {
        workspace_id,
        ...(options?.include_insights ? { include_insights: true } : {}),
      }),
    callback: (payload: { code: string; state: string }) => apiClient.post('/instagram/callback/', payload),
    accounts: (workspace_id: string) => apiClient.get('/instagram/accounts/', { params: { workspace_id } }),
    refreshToken: (id: string) => apiClient.post(`/instagram/refresh/${id}/`),
    disconnect: (id: string) => apiClient.post(`/instagram/disconnect/${id}/`),
  },
  publishing: {
    drafts: () => apiClient.get('/publishing/drafts/'),
    createDraft: (payload: Record<string, unknown>) => apiClient.post('/publishing/drafts/', payload),
    updateDraft: (id: string, payload: Record<string, unknown>) => apiClient.patch(`/publishing/drafts/${id}/`, payload),
    approveDraft: (id: string) => apiClient.post(`/publishing/drafts/${id}/approve/`),
    draftPreflight: (
      id: string,
      params?: { instagram_account_id?: string; dry_run?: boolean; live_publish_authorized?: boolean }
    ) => apiClient.get(`/publishing/drafts/${id}/preflight/`, { params }),
    schedule: () => apiClient.get('/publishing/schedule/'),
    createSchedule: (payload: Record<string, unknown>) => apiClient.post('/publishing/schedule/', payload),
    updateSchedule: (id: string, payload: Record<string, unknown>) => apiClient.patch(`/publishing/schedule/${id}/`, payload),
    cancelSchedule: (id: string) => apiClient.post(`/publishing/schedule/${id}/cancel/`),
    deleteSchedule: (id: string) => apiClient.delete(`/publishing/schedule/${id}/`),
    schedulePreflight: (
      id: string,
      params?: { dry_run?: boolean; live_publish_authorized?: boolean }
    ) => apiClient.get(`/publishing/schedule/${id}/preflight/`, { params }),
    reconcile: (id: string) => apiClient.post(`/publishing/schedule/${id}/reconcile/`),
    publishNow: (id: string, payload: { dry_run: boolean; live_publish_authorized: boolean }) =>
      apiClient.post(`/publishing/schedule/${id}/publish/`, payload),
    retry: (id: string) => apiClient.post(`/publishing/schedule/${id}/retry/`),
    history: () => apiClient.get('/publishing/history/'),
    dailyDashboard: () => apiClient.get('/publishing/daily-dashboard/'),
    prepareDailyReels: (payload?: {
      batch?: 'morning' | 'evening' | 'rolling';
      cycle_index?: number;
      dry_run?: boolean;
    }) => apiClient.post('/publishing/daily-dashboard/prepare/', payload || { dry_run: true }),
  },
  automation: {
    workflows: () => apiClient.get('/automation/workflows/'),
    createWorkflow: (payload: Record<string, unknown>) => apiClient.post('/automation/workflows/', payload),
    updateWorkflow: (id: string, payload: Record<string, unknown>) => apiClient.patch(`/automation/workflows/${id}/`, payload),
    runWorkflow: (id: string) => apiClient.post(`/automation/workflows/${id}/run/`),
    executions: () => apiClient.get('/automation/executions/'),
    pause: (workspace_id: string) => apiClient.post('/automation/pause/', { workspace_id }),
    resume: (workspace_id: string) => apiClient.post('/automation/resume/', { workspace_id }),
  },
  analytics: {
    overview: (
      workspace_id: string,
      params?: { days?: number; start_date?: string; end_date?: string; post_type?: string }
    ) => apiClient.get('/analytics/', { params: { workspace_id, ...params } }),
    refresh: (payload: {
      workspace_id: string;
      days?: number;
      limit?: number;
      force?: boolean;
      post_type?: string;
    }) => apiClient.post('/analytics/refresh/', payload, { timeout: 60000 }),
  },
  notifications: {
    list: () => apiClient.get('/notifications/'),
    markRead: (id: string) => apiClient.post(`/notifications/${id}/mark_read/`),
  },
};


export async function probeDjangoHealth(): Promise<boolean> {
  if (!API_ORIGIN) {
    return false;
  }
  try {
    const resp = await axios.get(`${API_ORIGIN}/api/health/`, {
      timeout: 2500,
    });
    return resp.status === 200 && resp.data?.status === 'ok';
  } catch {
    return false;
  }
}
