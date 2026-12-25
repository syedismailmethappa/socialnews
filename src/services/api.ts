import axios from 'axios';

const API_ORIGIN = import.meta.env.VITE_API_ORIGIN || '';

let inMemoryAccessToken: string | null = null;
let inMemoryWorkspaceId: string | null = null;

export function setApiAccessToken(token: string | null) {
  inMemoryAccessToken = token;
}

export function setApiWorkspaceId(workspaceId: string | null) {
  inMemoryWorkspaceId = workspaceId;
}

export const apiClient = axios.create({
  baseURL: API_ORIGIN ? `${API_ORIGIN.replace(/\/$/, '')}/api/v1` : '/api/v1',
  timeout: 12000,
  headers: {
    'Content-Type': 'application/json',
  },
});

apiClient.interceptors.request.use((config) => {
  if (inMemoryAccessToken) {
    config.headers.Authorization = `Bearer ${inMemoryAccessToken}`;
  }
  if (inMemoryWorkspaceId) {
    config.headers['X-Workspace-Id'] = inMemoryWorkspaceId;
  }
  return config;
});

/**
 * Typed client aligned 1:1 with backend/config/urls.py and DRF router endpoints.
 */
export const newspilotApi = {
  auth: {
    register: (data: { email: string; password: string; full_name?: string; workspace_name?: string }) =>
      apiClient.post('/auth/register/', data),
    login: (data: { email: string; password: string }) =>
      apiClient.post('/auth/login/', data),
    refresh: (refresh: string) =>
      apiClient.post('/auth/refresh/', { refresh }),
    logout: (refresh?: string) =>
      apiClient.post('/auth/logout/', { refresh }),
    passwordReset: (email: string) =>
      apiClient.post('/auth/password-reset/', { email }),
    profile: () => apiClient.get('/auth/profile/'),
  },
  workspaces: {
    list: () => apiClient.get('/workspaces/'),
    members: () => apiClient.get('/workspaces/members/'),
    brandKits: () => apiClient.get('/workspaces/brand-kits/'),
    setAutomationMode: (id: string, automation_mode: 'manual' | 'approval' | 'automatic', confirmed = false) =>
      apiClient.post(`/workspaces/${id}/set_automation_mode/`, { automation_mode, confirmed }),
  },
  sources: {
    list: () => apiClient.get('/news/sources/'),
    create: (payload: Record<string, unknown>) => apiClient.post('/news/sources/', payload),
    testConnectivity: (id: string) => apiClient.post(`/news/sources/${id}/test_connectivity/`),
  },
  news: {
    list: () => apiClient.get('/news/'),
    collect: (workspace_id: string) => apiClient.post('/news/collect/', { workspace_id }),
    topHeadlines: (workspace_id: string) => apiClient.get('/news/top-headlines/', { params: { workspace_id } }),
    verify: (id: string) => apiClient.post(`/news/${id}/verify/`),
    summarize: (id: string, language: 'en' | 'ta' | 'hi') => apiClient.post(`/news/${id}/summarize/`, { language }),
    approve: (id: string) => apiClient.post(`/news/${id}/approve/`),
    reject: (id: string) => apiClient.post(`/news/${id}/reject/`),
  },
  templates: {
    list: () => apiClient.get('/templates/'),
    renderPng: (id: string, payload: Record<string, unknown>) =>
      apiClient.post(`/templates/${id}/render/`, payload, { responseType: 'blob' }),
    previewPng: (id: string, payload: Record<string, unknown>) =>
      apiClient.post(`/templates/${id}/preview/`, payload, { responseType: 'blob' }),
  },
  media: {
    list: () => apiClient.get('/media/'),
    upload: (formData: FormData) =>
      apiClient.post('/media/upload/', formData, { headers: { 'Content-Type': 'multipart/form-data' } }),
    remove: (id: string) => apiClient.delete(`/media/${id}/`),
  },
  videos: {
    list: () => apiClient.get('/videos/'),
    voices: () => apiClient.get('/videos/voices/'),
    voicePreview: (payload: { text: string; voice_id: string }) => apiClient.post('/videos/voice-preview/', payload),
    generate: (payload: Record<string, unknown>) => apiClient.post('/videos/generate/', payload),
    render: (id: string) => apiClient.post(`/videos/${id}/render/`),
    status: (id: string) => apiClient.get(`/videos/${id}/status/`),
  },
  instagram: {
    connect: (workspace_id: string) => apiClient.post('/instagram/connect/', { workspace_id }),
    callback: (payload: { code: string; state: string }) => apiClient.post('/instagram/callback/', payload),
    accounts: (workspace_id: string) => apiClient.get('/instagram/accounts/', { params: { workspace_id } }),
    refreshToken: (id: string) => apiClient.post(`/instagram/refresh/${id}/`),
    disconnect: (id: string) => apiClient.post(`/instagram/disconnect/${id}/`),
  },
  publishing: {
    drafts: () => apiClient.get('/publishing/drafts/'),
    approveDraft: (id: string) => apiClient.post(`/publishing/drafts/${id}/approve/`),
    schedule: () => apiClient.get('/publishing/schedule/'),
    publishNow: (id: string) => apiClient.post(`/publishing/schedule/${id}/publish/`),
    retry: (id: string) => apiClient.post(`/publishing/schedule/${id}/retry/`),
    history: () => apiClient.get('/publishing/history/'),
  },
  automation: {
    workflows: () => apiClient.get('/automation/workflows/'),
    runWorkflow: (id: string) => apiClient.post(`/automation/workflows/${id}/run/`),
    executions: () => apiClient.get('/automation/executions/'),
    pause: (workspace_id: string) => apiClient.post('/automation/pause/', { workspace_id }),
    resume: (workspace_id: string) => apiClient.post('/automation/resume/', { workspace_id }),
  },
  analytics: {
    overview: (workspace_id: string) => apiClient.get('/analytics/', { params: { workspace_id } }),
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
    const resp = await axios.get(`${API_ORIGIN.replace(/\/$/, '')}/api/health/`, {
      timeout: 2500,
    });
    return resp.status === 200 && resp.data?.status === 'ok';
  } catch {
    return false;
  }
}
