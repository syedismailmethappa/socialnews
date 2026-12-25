import { create } from 'zustand';
import {
  DEFAULT_DAILY_SCHEDULE,
  DEMO_ARTICLES,
  DEMO_BRAND_KIT,
  DEMO_MEDIA,
  DEMO_NOTIFICATIONS,
  DEMO_SCHEDULED_POSTS,
  DEMO_SOURCES,
  DEMO_TEMPLATES,
  DEMO_VIDEO_PROJECTS,
  DEMO_WORKSPACES,
} from '../data/demoData';
import {
  extractApiError,
  newspilotApi,
  probeDjangoHealth,
  refreshAccessToken,
  setApiAccessToken,
  setApiDemoMode,
  setApiWorkspaceId,
  setOnSessionExpired,
  type ParsedApiError,
} from '../services/api';
import type {
  AuthStatus,
  AuthUser,
  AutomationMode,
  BrandKit,
  ContentTemplate,
  DailyScheduleSlot,
  MediaAsset,
  NewsArticle,
  NewsSource,
  NotificationItem,
  ScheduledPost,
  VideoProject,
  Workspace,
} from '../types';

const EMPTY_BRAND_KIT: BrandKit = {
  brandName: 'My Newsroom',
  instagramUsername: '',
  primaryColor: '#090D16',
  secondaryColor: '#151E30',
  accentColor: '#3B82F6',
  backgroundColor: '#0F1624',
  headlineFont: 'Plus Jakarta Sans',
  bodyFont: 'DM Sans',
  defaultHashtags: [],
  introAnimation: 'slide_up',
  outroAnimation: 'fade_brand',
};

function mapApiUser(raw: Record<string, unknown>): AuthUser {
  const profile = (raw.profile || {}) as Record<string, unknown>;
  return {
    id: String(raw.id || ''),
    email: String(raw.email || ''),
    fullName: String(raw.full_name || ''),
    dateJoined: raw.date_joined ? String(raw.date_joined) : undefined,
    profile: {
      avatarUrl: String(profile.avatar_url || ''),
      jobTitle: String(profile.job_title || ''),
      preferredLanguage: (profile.preferred_language as AuthUser['profile']['preferredLanguage']) || 'en',
      timezone: String(profile.timezone || 'Asia/Kolkata'),
      theme: (profile.theme as 'dark' | 'light') || 'dark',
    },
  };
}

function mapApiWorkspace(raw: Record<string, unknown>): Workspace {
  return {
    id: String(raw.id || ''),
    name: String(raw.name || 'Newsroom'),
    timezone: String(raw.timezone || 'Asia/Kolkata'),
    automationMode: (raw.automation_mode as AutomationMode) || 'approval',
    automationPaused: Boolean(raw.automation_paused),
    dailyNewsLimit: Number(raw.daily_news_limit || 10),
    region: String(raw.default_region || 'India'),
    role: (raw.role as Workspace['role']) || 'viewer',
  };
}

function applyThemeClass(theme: 'dark' | 'light') {
  if (typeof document !== 'undefined') {
    document.documentElement.classList.toggle('dark', theme === 'dark');
  }
}

interface AuthActionResult {
  ok: boolean;
  error?: ParsedApiError;
}

interface AppState {
  theme: 'dark' | 'light';
  backendConnected: boolean;
  sidebarCollapsed: boolean;
  commandPaletteOpen: boolean;

  // Real auth & explicit demo state
  authStatus: AuthStatus;
  user: AuthUser | null;
  isDemoMode: boolean;

  workspaces: Workspace[];
  activeWorkspaceId: string;
  brandKit: BrandKit;
  sources: NewsSource[];
  articles: NewsArticle[];
  templates: ContentTemplate[];
  videoProjects: VideoProject[];
  scheduledPosts: ScheduledPost[];
  mediaAssets: MediaAsset[];
  notifications: NotificationItem[];
  scheduleSlots: DailyScheduleSlot[];

  toggleTheme: () => void;
  setBackendConnected: (connected: boolean) => void;
  setSidebarCollapsed: (collapsed: boolean) => void;
  setCommandPaletteOpen: (open: boolean) => void;

  // Auth lifecycle actions
  initializeAuth: () => Promise<void>;
  login: (email: string, password: string) => Promise<AuthActionResult>;
  register: (payload: {
    email: string;
    password: string;
    fullName: string;
    workspaceName: string;
  }) => Promise<AuthActionResult>;
  logout: () => Promise<void>;
  enterDemoMode: () => void;
  exitDemoMode: () => void;
  loadUserWorkspaces: () => Promise<void>;
  createWorkspace: (name: string) => Promise<AuthActionResult>;

  setActiveWorkspace: (id: string) => void;
  toggleAutomationPaused: () => void;
  setAutomationMode: (mode: AutomationMode) => void;
  updateBrandKit: (patch: Partial<BrandKit>) => void;
  approveArticle: (id: string) => void;
  rejectArticle: (id: string) => void;
  updateArticleHeadline: (id: string, title: string) => void;
  toggleSourceEnabled: (id: string) => void;
  addSource: (source: Omit<NewsSource, 'id' | 'lastFetchedAt' | 'articlesCollected'>) => void;
  saveTemplate: (tpl: ContentTemplate) => void;
  addScheduledPost: (post: ScheduledPost) => void;
  updatePostStatus: (id: string, status: ScheduledPost['status']) => void;
  reschedulePost: (id: string, scheduledFor: string) => void;
  toggleScheduleSlot: (id: string) => void;
  markNotificationRead: (id: string) => void;
  addMediaAsset: (asset: MediaAsset) => void;
  deleteMediaAsset: (id: string) => void;
}

let initPromise: Promise<void> | null = null;

function unauthenticatedReset() {
  setApiAccessToken(null);
  setApiWorkspaceId(null);
  setApiDemoMode(false);
  return {
    authStatus: 'unauthenticated' as const,
    user: null,
    isDemoMode: false,
    workspaces: [] as Workspace[],
    activeWorkspaceId: '',
    brandKit: EMPTY_BRAND_KIT,
    sources: [] as NewsSource[],
    articles: [] as NewsArticle[],
    templates: [] as ContentTemplate[],
    videoProjects: [] as VideoProject[],
    scheduledPosts: [] as ScheduledPost[],
    mediaAssets: [] as MediaAsset[],
    notifications: [] as NotificationItem[],
    scheduleSlots: [] as DailyScheduleSlot[],
  };
}

export const useAppStore = create<AppState>((set, get) => {
  setOnSessionExpired(() => {
    set(unauthenticatedReset());
  });

  return {
    theme: 'dark',
    backendConnected: false,
    sidebarCollapsed: false,
    commandPaletteOpen: false,

    authStatus: 'initializing',
    user: null,
    isDemoMode: false,

    workspaces: [],
    activeWorkspaceId: '',
    brandKit: EMPTY_BRAND_KIT,
    sources: [],
    articles: [],
    templates: [],
    videoProjects: [],
    scheduledPosts: [],
    mediaAssets: [],
    notifications: [],
    scheduleSlots: [],

    toggleTheme: () =>
      set((state) => {
        const next = state.theme === 'dark' ? 'light' : 'dark';
        applyThemeClass(next);
        return { theme: next };
      }),

    setBackendConnected: (connected) => set({ backendConnected: connected }),
    setSidebarCollapsed: (collapsed) => set({ sidebarCollapsed: collapsed }),
    setCommandPaletteOpen: (open) => set({ commandPaletteOpen: open }),

    initializeAuth: async () => {
      if (initPromise) return initPromise;
      initPromise = (async () => {
        const healthy = await probeDjangoHealth();
        set({ backendConnected: healthy });
        if (!healthy) {
          // Never auto-bypass into Demo Mode when Django is offline
          set(unauthenticatedReset());
          return;
        }
        try {
          const access = await refreshAccessToken();
          if (!access) {
            set(unauthenticatedReset());
            return;
          }
          setApiDemoMode(false);
          const profileResp = await newspilotApi.auth.profile();
          const user = mapApiUser(profileResp.data as Record<string, unknown>);
          const rawWorkspaces = Array.isArray(profileResp.data?.workspaces)
            ? (profileResp.data.workspaces as Record<string, unknown>[])
            : [];
          const workspaces = rawWorkspaces.map(mapApiWorkspace);
          const activeWsId = workspaces[0]?.id || '';
          setApiWorkspaceId(activeWsId || null);
          applyThemeClass(user.profile.theme || 'dark');
          set({
            authStatus: 'authenticated',
            user,
            isDemoMode: false,
            theme: user.profile.theme || 'dark',
            workspaces,
            activeWorkspaceId: activeWsId,
            brandKit: { ...EMPTY_BRAND_KIT, brandName: workspaces[0]?.name || 'My Newsroom' },
            // Strictly clear demo datasets for authenticated users
            sources: [],
            articles: [],
            templates: [],
            videoProjects: [],
            scheduledPosts: [],
            mediaAssets: [],
            notifications: [],
            scheduleSlots: DEFAULT_DAILY_SCHEDULE,
          });
        } catch {
          set(unauthenticatedReset());
        }
      })();
      try {
        await initPromise;
      } finally {
        initPromise = null;
      }
    },

    login: async (email, password) => {
      try {
        setApiDemoMode(false);
        const resp = await newspilotApi.auth.login({
          email: email.trim().toLowerCase(),
          password,
        });
        const { access, user: rawUser, workspaces: rawWorkspaces } = resp.data;
        if (!access || !rawUser) {
          return {
            ok: false,
            error: { message: 'Authentication response was incomplete.', fieldErrors: {}, isNetworkError: false },
          };
        }
        setApiAccessToken(access);
        const user = mapApiUser(rawUser as Record<string, unknown>);
        const workspaces = Array.isArray(rawWorkspaces)
          ? (rawWorkspaces as Record<string, unknown>[]).map(mapApiWorkspace)
          : [];
        const activeWsId = workspaces[0]?.id || '';
        setApiWorkspaceId(activeWsId || null);
        applyThemeClass(user.profile.theme || 'dark');
        set({
          backendConnected: true,
          authStatus: 'authenticated',
          user,
          isDemoMode: false,
          theme: user.profile.theme || 'dark',
          workspaces,
          activeWorkspaceId: activeWsId,
          brandKit: { ...EMPTY_BRAND_KIT, brandName: workspaces[0]?.name || 'My Newsroom' },
          sources: [],
          articles: [],
          templates: [],
          videoProjects: [],
          scheduledPosts: [],
          mediaAssets: [],
          notifications: [],
          scheduleSlots: DEFAULT_DAILY_SCHEDULE,
        });
        return { ok: true };
      } catch (err) {
        const parsed = extractApiError(err, 'Invalid email or password.');
        if (parsed.isNetworkError) {
          set({ backendConnected: false });
        }
        return { ok: false, error: parsed };
      }
    },

    register: async ({ email, password, fullName, workspaceName }) => {
      try {
        setApiDemoMode(false);
        const resp = await newspilotApi.auth.register({
          email: email.trim().toLowerCase(),
          password,
          full_name: fullName.trim(),
          workspace_name: workspaceName.trim(),
        });
        const { access, user: rawUser, workspaces: rawWorkspaces } = resp.data;
        if (!access || !rawUser) {
          return {
            ok: false,
            error: { message: 'Registration response was incomplete.', fieldErrors: {}, isNetworkError: false },
          };
        }
        setApiAccessToken(access);
        const user = mapApiUser(rawUser as Record<string, unknown>);
        const workspaces = Array.isArray(rawWorkspaces)
          ? (rawWorkspaces as Record<string, unknown>[]).map(mapApiWorkspace)
          : [];
        const activeWsId = workspaces[0]?.id || '';
        setApiWorkspaceId(activeWsId || null);
        applyThemeClass(user.profile.theme || 'dark');
        set({
          backendConnected: true,
          authStatus: 'authenticated',
          user,
          isDemoMode: false,
          theme: user.profile.theme || 'dark',
          workspaces,
          activeWorkspaceId: activeWsId,
          brandKit: { ...EMPTY_BRAND_KIT, brandName: workspaces[0]?.name || workspaceName.trim() || 'My Newsroom' },
          sources: [],
          articles: [],
          templates: [],
          videoProjects: [],
          scheduledPosts: [],
          mediaAssets: [],
          notifications: [],
          scheduleSlots: DEFAULT_DAILY_SCHEDULE,
        });
        return { ok: true };
      } catch (err) {
        const parsed = extractApiError(err, 'Could not create your account.');
        if (parsed.isNetworkError) {
          set({ backendConnected: false });
        }
        return { ok: false, error: parsed };
      }
    },

    logout: async () => {
      const wasDemo = get().isDemoMode;
      if (!wasDemo) {
        try {
          await newspilotApi.auth.logout();
        } catch {
          // Clear client state even if network call fails or token already expired
        }
      }
      set(unauthenticatedReset());
    },

    enterDemoMode: () => {
      setApiAccessToken(null);
      setApiWorkspaceId(null);
      setApiDemoMode(true);
      set({
        authStatus: 'demo',
        user: null,
        isDemoMode: true,
        workspaces: DEMO_WORKSPACES,
        activeWorkspaceId: DEMO_WORKSPACES[0].id,
        brandKit: DEMO_BRAND_KIT,
        sources: DEMO_SOURCES,
        articles: DEMO_ARTICLES,
        templates: DEMO_TEMPLATES,
        videoProjects: DEMO_VIDEO_PROJECTS,
        scheduledPosts: DEMO_SCHEDULED_POSTS,
        mediaAssets: DEMO_MEDIA,
        notifications: DEMO_NOTIFICATIONS,
        scheduleSlots: DEFAULT_DAILY_SCHEDULE,
      });
    },

    exitDemoMode: () => {
      set(unauthenticatedReset());
    },

    loadUserWorkspaces: async () => {
      if (get().authStatus !== 'authenticated') return;
      try {
        const resp = await newspilotApi.workspaces.list();
        const rows = Array.isArray(resp.data?.results) ? resp.data.results : Array.isArray(resp.data) ? resp.data : [];
        const workspaces = (rows as Record<string, unknown>[]).map(mapApiWorkspace);
        const currentId = get().activeWorkspaceId;
        const nextActive = workspaces.some((w) => w.id === currentId) ? currentId : workspaces[0]?.id || '';
        setApiWorkspaceId(nextActive || null);
        set({ workspaces, activeWorkspaceId: nextActive });
      } catch {
        // Handled globally by interceptor on 401
      }
    },

    createWorkspace: async (name) => {
      if (get().authStatus !== 'authenticated') {
        return {
          ok: false,
          error: { message: 'Sign in to create a real workspace.', fieldErrors: {}, isNetworkError: false },
        };
      }
      try {
        const resp = await newspilotApi.workspaces.create({
          name: name.trim(),
          timezone: 'Asia/Kolkata',
          automation_mode: 'approval',
        });
        const ws = mapApiWorkspace(resp.data as Record<string, unknown>);
        setApiWorkspaceId(ws.id);
        set((state) => ({
          workspaces: [...state.workspaces, ws],
          activeWorkspaceId: ws.id,
        }));
        return { ok: true };
      } catch (err) {
        return { ok: false, error: extractApiError(err, 'Failed to create workspace.') };
      }
    },

    setActiveWorkspace: (activeWorkspaceId) => {
      if (get().authStatus === 'authenticated') {
        setApiWorkspaceId(activeWorkspaceId || null);
      }
      set({ activeWorkspaceId });
    },

    toggleAutomationPaused: () =>
      set((state) => ({
        workspaces: state.workspaces.map((ws) =>
          ws.id === state.activeWorkspaceId ? { ...ws, automationPaused: !ws.automationPaused } : ws
        ),
      })),

    setAutomationMode: (mode) =>
      set((state) => ({
        workspaces: state.workspaces.map((ws) =>
          ws.id === state.activeWorkspaceId ? { ...ws, automationMode: mode } : ws
        ),
      })),

    updateBrandKit: (patch) => set((state) => ({ brandKit: { ...state.brandKit, ...patch } })),

    approveArticle: (id) =>
      set((state) => ({
        articles: state.articles.map((a) =>
          a.id === id ? { ...a, editorialStatus: 'approved', verificationStatus: 'approved' } : a
        ),
      })),

    rejectArticle: (id) =>
      set((state) => ({
        articles: state.articles.map((a) => (a.id === id ? { ...a, editorialStatus: 'rejected' } : a)),
      })),

    updateArticleHeadline: (id, title) =>
      set((state) => ({
        articles: state.articles.map((a) => (a.id === id ? { ...a, title } : a)),
      })),

    toggleSourceEnabled: (id) =>
      set((state) => ({
        sources: state.sources.map((s) => (s.id === id ? { ...s, enabled: !s.enabled } : s)),
      })),

    addSource: (src) =>
      set((state) => ({
        sources: [
          {
            ...src,
            id: `src-${Date.now()}`,
            lastFetchedAt: new Date().toISOString(),
            articlesCollected: 0,
          },
          ...state.sources,
        ],
      })),

    saveTemplate: (tpl) =>
      set((state) => {
        const exists = state.templates.some((t) => t.id === tpl.id);
        return {
          templates: exists
            ? state.templates.map((t) => (t.id === tpl.id ? { ...tpl, version: t.version + 1 } : t))
            : [tpl, ...state.templates],
        };
      }),

    addScheduledPost: (post) =>
      set((state) => ({ scheduledPosts: [post, ...state.scheduledPosts] })),

    updatePostStatus: (id, status) =>
      set((state) => ({
        scheduledPosts: state.scheduledPosts.map((p) => (p.id === id ? { ...p, status } : p)),
      })),

    reschedulePost: (id, scheduledFor) =>
      set((state) => ({
        scheduledPosts: state.scheduledPosts.map((p) => (p.id === id ? { ...p, scheduledFor } : p)),
      })),

    toggleScheduleSlot: (id) =>
      set((state) => ({
        scheduleSlots: state.scheduleSlots.map((slot) =>
          slot.id === id ? { ...slot, enabled: !slot.enabled } : slot
        ),
      })),

    markNotificationRead: (id) =>
      set((state) => ({
        notifications: state.notifications.map((n) => (n.id === id ? { ...n, isRead: true } : n)),
      })),

    addMediaAsset: (asset) => set((state) => ({ mediaAssets: [asset, ...state.mediaAssets] })),
    deleteMediaAsset: (id) => set((state) => ({ mediaAssets: state.mediaAssets.filter((m) => m.id !== id) })),
  };
});
