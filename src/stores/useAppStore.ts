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
import type {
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

interface AppState {
  theme: 'dark' | 'light';
  backendConnected: boolean;
  sidebarCollapsed: boolean;
  commandPaletteOpen: boolean;
  authenticated: boolean;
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
  setAuthenticated: (auth: boolean) => void;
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

export const useAppStore = create<AppState>((set) => ({
  theme: 'dark',
  backendConnected: false,
  sidebarCollapsed: false,
  commandPaletteOpen: false,
  authenticated: true, // Preview allows instant exploration; Sign-In page still works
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

  toggleTheme: () =>
    set((state) => {
      const next = state.theme === 'dark' ? 'light' : 'dark';
      if (typeof document !== 'undefined') {
        document.documentElement.classList.toggle('dark', next === 'dark');
      }
      return { theme: next };
    }),

  setBackendConnected: (connected) => set({ backendConnected: connected }),
  setSidebarCollapsed: (collapsed) => set({ sidebarCollapsed: collapsed }),
  setCommandPaletteOpen: (open) => set({ commandPaletteOpen: open }),
  setAuthenticated: (authenticated) => set({ authenticated }),
  setActiveWorkspace: (activeWorkspaceId) => set({ activeWorkspaceId }),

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
}));
