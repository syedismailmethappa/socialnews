import { useEffect, useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  Calendar,
  FileCheck2,
  Film,
  LayoutDashboard,
  Layers,
  Moon,
  PauseCircle,
  PlayCircle,
  Rss,
  Search,
  Settings,
  Sun,
  Workflow,
  BarChart3,
  FolderOpen,
  Palette,
  Instagram,
} from 'lucide-react';
import { toast } from 'sonner';
import { useAppStore } from '../../stores/useAppStore';

export function CommandPalette() {
  const {
    commandPaletteOpen,
    setCommandPaletteOpen,
    toggleTheme,
    theme,
    toggleAutomationPaused,
    workspaces,
    activeWorkspaceId,
  } = useAppStore();
  const [query, setQuery] = useState('');
  const navigate = useNavigate();

  const activeWorkspace = workspaces.find((w) => w.id === activeWorkspaceId) ?? workspaces[0];

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        setCommandPaletteOpen(!commandPaletteOpen);
      } else if (e.key === 'Escape' && commandPaletteOpen) {
        setCommandPaletteOpen(false);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [commandPaletteOpen, setCommandPaletteOpen]);

  const actions = useMemo(
    () => [
      { id: 'overview', label: 'Dashboard overview', group: 'Navigate', icon: LayoutDashboard, run: () => navigate('/app') },
      { id: 'news', label: 'Editorial newsroom', group: 'Navigate', icon: FileCheck2, run: () => navigate('/app/news') },
      { id: 'sources', label: 'News sources & RSS feeds', group: 'Navigate', icon: Rss, run: () => navigate('/app/sources') },
      { id: 'templates', label: 'Template Studio (Fabric.js)', group: 'Navigate', icon: Layers, run: () => navigate('/app/templates') },
      { id: 'videos', label: 'Video Studio (9:16 Reels)', group: 'Navigate', icon: Film, run: () => navigate('/app/videos') },
      { id: 'media', label: 'Media library', group: 'Navigate', icon: FolderOpen, run: () => navigate('/app/media') },
      { id: 'calendar', label: 'Content calendar', group: 'Navigate', icon: Calendar, run: () => navigate('/app/calendar') },
      { id: 'automation', label: 'Automation workflow builder', group: 'Navigate', icon: Workflow, run: () => navigate('/app/automation') },
      { id: 'instagram', label: 'Instagram connection', group: 'Navigate', icon: Instagram, run: () => navigate('/app/instagram') },
      { id: 'brand', label: 'Brand kit', group: 'Navigate', icon: Palette, run: () => navigate('/app/brand-kit') },
      { id: 'analytics', label: 'Analytics', group: 'Navigate', icon: BarChart3, run: () => navigate('/app/analytics') },
      { id: 'settings', label: 'Workspace settings', group: 'Navigate', icon: Settings, run: () => navigate('/app/settings') },
      ...(activeWorkspace
        ? [
            {
              id: 'pause',
              label: activeWorkspace.automationPaused ? 'Resume automation' : 'Emergency pause automation',
              group: 'Actions',
              icon: activeWorkspace.automationPaused ? PlayCircle : PauseCircle,
              run: () => {
                toggleAutomationPaused();
                toast.success(
                  activeWorkspace.automationPaused
                    ? 'Automation resumed.'
                    : 'Emergency pause activated — publishing blocked.'
                );
              },
            },
          ]
        : []),
      {
        id: 'theme',
        label: `Switch to ${theme === 'dark' ? 'light' : 'dark'} mode`,
        group: 'Actions',
        icon: theme === 'dark' ? Sun : Moon,
        run: toggleTheme,
      },
    ],
    [activeWorkspace, navigate, theme, toggleAutomationPaused, toggleTheme]
  );

  const filtered = actions.filter((a) =>
    `${a.label} ${a.group}`.toLowerCase().includes(query.trim().toLowerCase())
  );

  if (!commandPaletteOpen) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center bg-black/60 backdrop-blur-sm pt-[14vh] px-4"
      onClick={() => setCommandPaletteOpen(false)}
      role="dialog"
      aria-modal="true"
      aria-label="Command palette"
    >
      <div
        className="w-full max-w-lg rounded-xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] shadow-2xl overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center gap-3 px-4 py-3 border-b border-slate-200 dark:border-[#1F2A40]">
          <Search className="w-4 h-4 text-slate-400 shrink-0" />
          <input
            autoFocus
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search pages, studios, or actions..."
            className="w-full bg-transparent text-sm text-slate-900 dark:text-slate-100 placeholder:text-slate-400 focus:outline-none"
          />
          <kbd className="text-[11px] font-mono text-slate-500 border border-slate-200 dark:border-[#1F2A40] rounded px-1.5 py-0.5">
            ESC
          </kbd>
        </div>
        <div className="max-h-80 overflow-y-auto p-2 space-y-1">
          {filtered.length === 0 ? (
            <p className="py-8 text-center text-sm text-slate-500">No matching commands.</p>
          ) : (
            filtered.map((item) => {
              const Icon = item.icon;
              return (
                <button
                  key={item.id}
                  onClick={() => {
                    item.run();
                    setCommandPaletteOpen(false);
                    setQuery('');
                  }}
                  className="w-full flex items-center justify-between gap-3 px-3 py-2.5 rounded-lg text-sm text-left text-slate-700 dark:text-slate-200 hover:bg-slate-100 dark:hover:bg-[#151E30] transition-colors"
                >
                  <span className="flex items-center gap-3">
                    <Icon className="w-4 h-4 text-slate-400" />
                    <span>{item.label}</span>
                  </span>
                  <span className="text-xs text-slate-500">{item.group}</span>
                </button>
              );
            })
          )}
        </div>
      </div>
    </div>
  );
}
