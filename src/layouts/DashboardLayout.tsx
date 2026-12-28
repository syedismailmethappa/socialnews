import { useEffect, useRef, useState } from 'react';
import { Link, NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom';
import {
  BarChart3,
  Bell,
  Calendar,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Command,
  FileCheck2,
  Film,
  FolderOpen,
  Instagram,
  Layers,
  LayoutDashboard,
  LogOut,
  Menu,
  Moon,
  Palette,
  PauseCircle,
  PlayCircle,
  Rss,
  Settings,
  Square,
  Sun,
  User as UserIcon,
  Volume2,
  Workflow,
  X,
} from 'lucide-react';
import { toast } from 'sonner';
import { useAppStore } from '../stores/useAppStore';
import { newspilotApi, extractApiError } from '../services/api';
import { PreviewBanner } from '../components/ui/PreviewBanner';
import { cn } from '../utils/cn';
import {
  isBroadcastIntroPlaying,
  playNewsBroadcastIntro,
  stopNewsBroadcastIntro,
  subscribeBroadcastIntroState,
} from '../utils/broadcastAudio';

const LOGO_SRC = '/assets/aistudio/IsmaNEWS_global_broadcast_logo_c12937e7.png';

interface NavItem {
  to: string;
  label: string;
  icon: typeof LayoutDashboard;
  end?: boolean;
}

const PRIMARY_NAV_ITEMS: NavItem[] = [
  { to: '/app', label: 'Dashboard', icon: LayoutDashboard, end: true },
  { to: '/app/news', label: 'News Desk', icon: FileCheck2 },
  { to: '/app/instagram', label: 'Content Studio', icon: Instagram },
  { to: '/app/videos', label: 'Video Studio', icon: Film },
  { to: '/app/templates', label: 'Template Studio', icon: Layers },
  { to: '/app/media', label: 'Media Library', icon: FolderOpen },
  { to: '/app/calendar', label: 'Publishing Calendar', icon: Calendar },
  { to: '/app/automation', label: 'Automation', icon: Workflow },
  { to: '/app/analytics', label: 'Analytics', icon: BarChart3 },
  { to: '/app/settings', label: 'Settings', icon: Settings },
];

const SECONDARY_NAV_ITEMS: NavItem[] = [
  { to: '/app/sources', label: 'News Sources', icon: Rss },
  { to: '/app/brand-kit', label: 'Brand Kit', icon: Palette },
];

const ALL_NAV_ITEMS: NavItem[] = [...PRIMARY_NAV_ITEMS, ...SECONDARY_NAV_ITEMS];

function getInitials(name: string, email: string): string {
  const source = name.trim() || email.split('@')[0] || 'U';
  const parts = source.split(/\s+/).filter(Boolean);
  if (parts.length >= 2) {
    return `${parts[0][0]}${parts[1][0]}`.toUpperCase();
  }
  return source.slice(0, 2).toUpperCase();
}

export function DashboardLayout() {
  const {
    theme,
    toggleTheme,
    sidebarCollapsed,
    setSidebarCollapsed,
    setCommandPaletteOpen,
    authStatus,
    isDemoMode,
    user,
    logout,
    workspaces,
    activeWorkspaceId,
    setActiveWorkspace,
    toggleAutomationPaused,
    notifications,
    markNotificationRead,
  } = useAppStore();

  const [mobileOpen, setMobileOpen] = useState(false);
  const [notifOpen, setNotifOpen] = useState(false);
  const [accountOpen, setAccountOpen] = useState(false);
  const [loggingOut, setLoggingOut] = useState(false);
  const [introPlaying, setIntroPlaying] = useState(() => isBroadcastIntroPlaying());
  const notifRef = useRef<HTMLDivElement>(null);
  const accountRef = useRef<HTMLDivElement>(null);
  const navigate = useNavigate();
  const location = useLocation();

  const activeNav =
    ALL_NAV_ITEMS.find((item) =>
      item.end ? location.pathname === item.to : location.pathname.startsWith(item.to)
    ) ?? PRIMARY_NAV_ITEMS[0];
  const ActiveNavIcon = activeNav.icon;

  const activeWorkspace = workspaces.find((w) => w.id === activeWorkspaceId) ?? workspaces[0];
  const unreadCount = notifications.filter((n) => !n.isRead).length;

  const displayName = isDemoMode
    ? 'Demo Visitor'
    : user?.fullName || user?.email?.split('@')[0] || 'Account';
  const displayEmail = isDemoMode ? 'Isolated sample workspace' : user?.email || '';
  const avatarUrl = !isDemoMode ? user?.profile?.avatarUrl : '';
  const initials = isDemoMode ? 'DM' : getInitials(user?.fullName || '', user?.email || '');

  useEffect(() => subscribeBroadcastIntroState(setIntroPlaying), []);

  useEffect(() => {
    if (!notifOpen && !accountOpen) return;
    const handlePointerDown = (event: MouseEvent) => {
      const target = event.target as Node;
      if (notifOpen && notifRef.current && !notifRef.current.contains(target)) {
        setNotifOpen(false);
      }
      if (accountOpen && accountRef.current && !accountRef.current.contains(target)) {
        setAccountOpen(false);
      }
    };
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setNotifOpen(false);
        setAccountOpen(false);
      }
    };
    document.addEventListener('mousedown', handlePointerDown);
    document.addEventListener('keydown', handleKeyDown);
    return () => {
      document.removeEventListener('mousedown', handlePointerDown);
      document.removeEventListener('keydown', handleKeyDown);
    };
  }, [notifOpen, accountOpen]);

  const handlePauseToggle = async () => {
    if (!activeWorkspace) return;
    if (authStatus === 'authenticated') {
      try {
        if (activeWorkspace.automationPaused) {
          await newspilotApi.automation.resume(activeWorkspace.id);
        } else {
          await newspilotApi.automation.pause(activeWorkspace.id);
        }
      } catch (err) {
        toast.error(extractApiError(err, 'Unable to update automation pause state.').message);
        return;
      }
    }
    toggleAutomationPaused();
    toast.success(
      activeWorkspace.automationPaused
        ? 'Automation resumed for this workspace.'
        : 'Emergency pause activated. New publishing submissions are blocked.'
    );
  };

  const handleIntroAudioToggle = () => {
    if (isBroadcastIntroPlaying()) {
      stopNewsBroadcastIntro();
      return;
    }
    playNewsBroadcastIntro();
  };

  const handleLogout = async () => {
    if (loggingOut) return;
    setLoggingOut(true);
    setAccountOpen(false);
    setMobileOpen(false);
    stopNewsBroadcastIntro();
    setIntroPlaying(false);
    try {
      await logout();
      navigate(isDemoMode ? '/' : '/login', { replace: true });
    } finally {
      setLoggingOut(false);
    }
  };

  const renderNavLink = (
    item: (typeof ALL_NAV_ITEMS)[number],
    collapsed: boolean,
    onNavigate?: () => void
  ) => {
    const Icon = item.icon;
    return (
      <NavLink
        key={item.to}
        to={item.to}
        end={item.end}
        onClick={onNavigate}
        title={collapsed ? item.label : undefined}
        className={({ isActive }) =>
          cn(
            'flex items-center gap-2.5 px-3 min-h-[40px] rounded-xl text-[13px] font-medium transition-colors duration-150 whitespace-nowrap',
            collapsed && 'justify-center px-0',
            isActive
              ? 'bg-[#1259E8]/10 text-[#1259E8] dark:bg-[#1259E8]/20 dark:text-[#F8FAFC] ring-1 ring-[#1259E8]/20 dark:ring-[#1259E8]/40'
              : 'text-slate-600 dark:text-slate-400 hover:bg-slate-100/90 dark:hover:bg-[#132548] hover:text-[#081225] dark:hover:text-[#F8FAFC]'
          )
        }
      >
        {({ isActive }) => (
          <>
            <Icon
              className={cn(
                'w-[16px] h-[16px] shrink-0 transition-colors duration-150',
                isActive ? 'text-[#1259E8] dark:text-[#60A5FA]' : 'text-slate-400 dark:text-slate-500'
              )}
              strokeWidth={isActive ? 2.15 : 1.75}
            />
            {!collapsed && <span className="truncate">{item.label}</span>}
          </>
        )}
      </NavLink>
    );
  };

  return (
    <div className="min-h-screen flex flex-col bg-[#F8FAFC] dark:bg-[#081225] text-[#081225] dark:text-[#F8FAFC]">
      <PreviewBanner />

      <div className="flex flex-1 min-h-0">
        {/* Desktop Sidebar */}
        <aside
          className={cn(
            'hidden lg:flex flex-col shrink-0 border-r border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] transition-[width] duration-200',
            sidebarCollapsed ? 'w-[76px]' : 'w-[256px]'
          )}
        >
          <div className="h-16 px-4 flex items-center justify-between border-b border-slate-200 dark:border-[#1E325C]">
            <Link
              to="/"
              className="flex items-center gap-2.5 min-w-0 shrink-0 group"
              aria-label="IsmaNEWS home"
            >
              <img
                src={LOGO_SRC}
                alt="IsmaNEWS"
                referrerPolicy="no-referrer"
                className="w-8 h-8 rounded-lg object-cover ring-1 ring-slate-200 dark:ring-white/15 shrink-0 transition-transform duration-150 group-hover:scale-105"
              />
              {!sidebarCollapsed && (
                <div className="min-w-0 leading-tight">
                  <span className="block font-display text-[15px] font-extrabold tracking-[-0.025em] text-[#081225] dark:text-[#F8FAFC] whitespace-nowrap">
                    Isma<span className="text-[#F01832]">NEWS</span>
                  </span>
                  <span className="block font-tamil text-[10px] font-medium text-slate-500 dark:text-slate-400 truncate">
                    தமிழ் செய்தி அறை
                  </span>
                </div>
              )}
            </Link>
            {!sidebarCollapsed && (
              <button
                onClick={() => setSidebarCollapsed(true)}
                className="p-1.5 rounded-lg text-slate-400 hover:text-[#081225] dark:hover:text-white hover:bg-slate-100 dark:hover:bg-[#132548] transition-colors duration-150"
                aria-label="Collapse sidebar"
              >
                <ChevronLeft className="w-4 h-4" />
              </button>
            )}
          </div>

          {sidebarCollapsed && (
            <div className="px-3 pt-3 flex justify-center">
              <button
                onClick={() => setSidebarCollapsed(false)}
                className="p-2 rounded-lg text-slate-400 hover:text-[#081225] dark:hover:text-white hover:bg-slate-100 dark:hover:bg-[#132548] transition-colors duration-150"
                aria-label="Expand sidebar"
              >
                <ChevronRight className="w-4 h-4" />
              </button>
            </div>
          )}

          {!sidebarCollapsed && workspaces.length > 0 && (
            <div className="px-3 pt-3 pb-2">
              <label
                htmlFor="ws-select"
                className="block px-1 text-[11px] font-medium text-slate-500 dark:text-slate-400 mb-1.5"
              >
                Workspace
              </label>
              <select
                id="ws-select"
                value={activeWorkspace?.id || ''}
                onChange={(e) => {
                  void setActiveWorkspace(e.target.value);
                  toast.message('Switched active workspace.');
                }}
                className="w-full rounded-xl border border-slate-200 dark:border-[#1E325C] bg-[#F8FAFC] dark:bg-[#081225] px-3 py-2 text-xs font-medium text-[#081225] dark:text-[#F8FAFC] hover:border-slate-300 dark:hover:border-[#2C4780] focus:outline-none focus:ring-2 focus:ring-[#1259E8]/30 focus:border-[#1259E8] transition-colors duration-150"
              >
                {workspaces.map((ws) => (
                  <option key={ws.id} value={ws.id}>
                    {ws.name}
                  </option>
                ))}
              </select>
            </div>
          )}

          <nav className="flex-1 overflow-y-auto px-3 py-2 space-y-4">
            <div className="space-y-0.5">
              {!sidebarCollapsed && (
                <p className="px-3 pb-1 text-[10px] font-semibold uppercase tracking-[0.08em] text-slate-400 dark:text-slate-500">
                  Newsroom
                </p>
              )}
              {PRIMARY_NAV_ITEMS.map((item) => renderNavLink(item, sidebarCollapsed))}
            </div>

            <div className="space-y-0.5 pt-2 border-t border-slate-100 dark:border-[#1E325C]/70">
              {!sidebarCollapsed && (
                <p className="px-3 pb-1 text-[10px] font-semibold uppercase tracking-[0.08em] text-slate-400 dark:text-slate-500">
                  Desk Tools
                </p>
              )}
              {SECONDARY_NAV_ITEMS.map((item) => renderNavLink(item, sidebarCollapsed))}
            </div>
          </nav>

          {activeWorkspace && (
            <div className="p-3 border-t border-slate-200 dark:border-[#1E325C]">
              <button
                onClick={handlePauseToggle}
                className={cn(
                  'w-full min-h-[40px] flex items-center justify-center gap-2 rounded-xl px-3 py-2 text-xs font-semibold transition-colors duration-150 whitespace-nowrap',
                  activeWorkspace.automationPaused
                    ? 'bg-emerald-600 text-white hover:bg-emerald-700'
                    : 'bg-[#F8FAFC] dark:bg-[#081225] text-[#F01832] dark:text-[#FF5B6E] border border-slate-200 dark:border-[#1E325C] hover:border-[#F01832]/40 hover:bg-[#F01832]/[0.06] dark:hover:bg-[#F01832]/15'
                )}
              >
                {activeWorkspace.automationPaused ? (
                  <>
                    <PlayCircle className="w-3.5 h-3.5 shrink-0" />
                    {!sidebarCollapsed && <span>Resume automation</span>}
                  </>
                ) : (
                  <>
                    <PauseCircle className="w-3.5 h-3.5 shrink-0" />
                    {!sidebarCollapsed && <span>Pause automation</span>}
                  </>
                )}
              </button>
            </div>
          )}
        </aside>

        {/* Mobile Drawer */}
        {mobileOpen && (
          <div className="fixed inset-0 z-50 lg:hidden flex">
            <div
              className="fixed inset-0 bg-[#081225]/70 backdrop-blur-[2px]"
              onClick={() => setMobileOpen(false)}
            />
            <div className="relative w-72 max-w-[84vw] bg-white dark:bg-[#0D1B36] border-r border-slate-200 dark:border-[#1E325C] flex flex-col">
              <div className="h-16 px-4 flex items-center justify-between border-b border-slate-200 dark:border-[#1E325C]">
                <Link
                  to="/"
                  onClick={() => setMobileOpen(false)}
                  className="flex items-center gap-2.5"
                >
                  <img
                    src={LOGO_SRC}
                    alt="IsmaNEWS"
                    referrerPolicy="no-referrer"
                    className="w-8 h-8 rounded-lg object-cover ring-1 ring-slate-200 dark:ring-white/15 shrink-0"
                  />
                  <div className="leading-tight">
                    <span className="block font-display text-[15px] font-extrabold tracking-[-0.025em] text-[#081225] dark:text-[#F8FAFC]">
                      Isma<span className="text-[#F01832]">NEWS</span>
                    </span>
                    <span className="block font-tamil text-[10px] text-slate-500 dark:text-slate-400">
                      தமிழ் செய்தி அறை
                    </span>
                  </div>
                </Link>
                <button
                  onClick={() => setMobileOpen(false)}
                  className="p-2 min-w-[40px] min-h-[40px] flex items-center justify-center rounded-lg text-slate-500 hover:bg-slate-100 dark:hover:bg-[#132548]"
                  aria-label="Close menu"
                >
                  <X className="w-4 h-4" />
                </button>
              </div>
              <nav className="flex-1 overflow-y-auto px-3 py-3 space-y-4">
                <div className="space-y-0.5">
                  <p className="px-3 pb-1 text-[10px] font-semibold uppercase tracking-[0.08em] text-slate-400 dark:text-slate-500">
                    Newsroom
                  </p>
                  {PRIMARY_NAV_ITEMS.map((item) =>
                    renderNavLink(item, false, () => setMobileOpen(false))
                  )}
                </div>
                <div className="space-y-0.5 pt-2 border-t border-slate-100 dark:border-[#1E325C]/70">
                  <p className="px-3 pb-1 text-[10px] font-semibold uppercase tracking-[0.08em] text-slate-400 dark:text-slate-500">
                    Desk Tools
                  </p>
                  {SECONDARY_NAV_ITEMS.map((item) =>
                    renderNavLink(item, false, () => setMobileOpen(false))
                  )}
                </div>
              </nav>
              <div className="p-3 border-t border-slate-200 dark:border-[#1E325C] space-y-2">
                <div className="px-2 py-1 text-xs">
                  <p className="font-semibold text-[#081225] dark:text-[#F8FAFC] truncate">
                    {displayName}
                  </p>
                  <p className="text-slate-500 dark:text-slate-400 truncate">{displayEmail}</p>
                </div>
                <button
                  onClick={handleLogout}
                  disabled={loggingOut}
                  className="w-full min-h-[44px] flex items-center justify-center gap-2 rounded-xl border border-slate-200 dark:border-[#1E325C] px-3 py-2 text-xs font-medium text-slate-700 dark:text-slate-200 hover:bg-slate-100 dark:hover:bg-[#132548] transition-colors duration-150"
                >
                  <LogOut className="w-3.5 h-3.5" />
                  <span>{isDemoMode ? 'Exit Demo' : 'Log out'}</span>
                </button>
              </div>
            </div>
          </div>
        )}

        {/* Main Column */}
        <div className="flex-1 flex flex-col min-w-0">
          <header className="sticky top-0 z-30 bg-white/90 dark:bg-[#0D1B36]/90 backdrop-blur-xl border-b border-slate-200 dark:border-[#1E325C]">
            <div aria-hidden="true" className="h-[2px] w-full ismanews-hairline" />

            <div className="h-[62px] px-4 sm:px-6 lg:px-8 flex items-center justify-between gap-4">
              <div className="flex items-center gap-3 min-w-0">
                <button
                  onClick={() => setMobileOpen(true)}
                  className="lg:hidden min-w-[40px] min-h-[40px] flex items-center justify-center rounded-xl border border-slate-200 dark:border-[#1E325C] text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-[#132548] transition-colors duration-150 shrink-0"
                  aria-label="Open menu"
                >
                  <Menu className="w-4 h-4" />
                </button>

                <img
                  src={LOGO_SRC}
                  alt="IsmaNEWS"
                  referrerPolicy="no-referrer"
                  className="lg:hidden w-7 h-7 rounded-lg object-cover ring-1 ring-slate-200 dark:ring-white/15 shrink-0"
                />

                <div className="hidden sm:flex w-9 h-9 rounded-xl bg-[#1259E8]/10 dark:bg-[#1259E8]/20 border border-[#1259E8]/20 dark:border-[#1259E8]/35 items-center justify-center shrink-0">
                  <ActiveNavIcon
                    className="w-[17px] h-[17px] text-[#1259E8] dark:text-[#60A5FA]"
                    strokeWidth={2}
                  />
                </div>

                <div className="min-w-0">
                  <h1 className="font-display text-[15px] sm:text-base font-bold tracking-[-0.02em] text-[#081225] dark:text-[#F8FAFC] truncate">
                    {activeNav.label}
                  </h1>
                  <div className="hidden sm:flex items-center gap-1.5 text-[11px] text-slate-500 dark:text-slate-400 truncate leading-tight mt-0.5">
                    <span className="font-medium text-slate-700 dark:text-slate-300 truncate">
                      {activeWorkspace?.name ?? 'No workspace selected'}
                    </span>
                    {activeWorkspace && (
                      <>
                        <span aria-hidden="true" className="text-slate-300 dark:text-slate-600">
                          ·
                        </span>
                        <span
                          className={cn(
                            'capitalize whitespace-nowrap font-medium',
                            activeWorkspace.automationPaused
                              ? 'text-[#F01832] dark:text-[#FF5B6E]'
                              : 'text-emerald-700 dark:text-emerald-400'
                          )}
                        >
                          {activeWorkspace.automationPaused
                            ? 'Paused'
                            : `${activeWorkspace.automationMode} mode`}
                        </span>
                        <span
                          aria-hidden="true"
                          className="hidden md:inline text-slate-300 dark:text-slate-600"
                        >
                          ·
                        </span>
                        <span className="hidden md:inline font-mono tabular-nums whitespace-nowrap text-slate-400 dark:text-slate-500">
                          {activeWorkspace.timezone}
                        </span>
                      </>
                    )}
                  </div>
                </div>
              </div>

              <div className="flex items-center gap-1.5 sm:gap-2 shrink-0">
                <button
                  onClick={() => setCommandPaletteOpen(true)}
                  className="hidden md:flex items-center gap-2.5 h-9 px-3.5 rounded-xl border border-slate-200 dark:border-[#1E325C] bg-[#F8FAFC] dark:bg-[#081225] text-xs font-medium text-slate-500 dark:text-slate-400 hover:text-[#081225] dark:hover:text-[#F8FAFC] hover:border-slate-300 dark:hover:border-[#2C4780] transition-colors duration-150 whitespace-nowrap shrink-0"
                >
                  <Command className="w-3.5 h-3.5 text-slate-400" />
                  <span>Quick jump</span>
                  <kbd className="font-mono text-[10px] text-slate-400 pl-1.5 border-l border-slate-200 dark:border-[#1E325C]">
                    Ctrl+K
                  </kbd>
                </button>

                <button
                  type="button"
                  onClick={handleIntroAudioToggle}
                  className={cn(
                    'h-9 w-9 flex items-center justify-center rounded-xl border transition-colors duration-150 shrink-0',
                    introPlaying
                      ? 'border-[#F01832]/40 bg-[#F01832]/10 text-[#F01832] dark:text-[#FF5B6E]'
                      : 'border-transparent hover:border-slate-200 dark:hover:border-[#1E325C] text-slate-500 dark:text-slate-400 hover:text-[#081225] dark:hover:text-[#F8FAFC] hover:bg-slate-100 dark:hover:bg-[#132548]'
                  )}
                  aria-label={
                    introPlaying
                      ? 'Stop 6-second news intro audio'
                      : 'Play 6-second news intro audio'
                  }
                  title={introPlaying ? 'Stop intro audio' : 'Play 6s news intro'}
                >
                  {introPlaying ? (
                    <Square className="w-[14px] h-[14px] fill-current" />
                  ) : (
                    <Volume2 className="w-[17px] h-[17px]" />
                  )}
                </button>

                <button
                  onClick={toggleTheme}
                  className="h-9 w-9 flex items-center justify-center rounded-xl border border-transparent hover:border-slate-200 dark:hover:border-[#1E325C] text-slate-500 dark:text-slate-400 hover:text-[#081225] dark:hover:text-[#F8FAFC] hover:bg-slate-100 dark:hover:bg-[#132548] transition-colors duration-150 shrink-0"
                  aria-label="Toggle color theme"
                  title={theme === 'dark' ? 'Switch to light theme' : 'Switch to dark theme'}
                >
                  {theme === 'dark' ? (
                    <Sun className="w-[17px] h-[17px]" />
                  ) : (
                    <Moon className="w-[17px] h-[17px]" />
                  )}
                </button>

                <div className="relative" ref={notifRef}>
                  <button
                    onClick={() => {
                      setNotifOpen((v) => !v);
                      setAccountOpen(false);
                    }}
                    className={cn(
                      'h-9 w-9 flex items-center justify-center rounded-xl border transition-colors duration-150 relative shrink-0',
                      notifOpen
                        ? 'border-slate-300 dark:border-[#2C4780] bg-slate-100 dark:bg-[#132548] text-[#081225] dark:text-[#F8FAFC]'
                        : 'border-transparent hover:border-slate-200 dark:hover:border-[#1E325C] text-slate-500 dark:text-slate-400 hover:text-[#081225] dark:hover:text-[#F8FAFC] hover:bg-slate-100 dark:hover:bg-[#132548]'
                    )}
                    aria-label="Notifications"
                  >
                    <Bell className="w-[17px] h-[17px]" />
                    {unreadCount > 0 && (
                      <span className="absolute -top-0.5 -right-0.5 min-w-[16px] h-[16px] px-1 rounded-full bg-[#F01832] text-white text-[9px] font-bold flex items-center justify-center tabular-nums ring-2 ring-white dark:ring-[#0D1B36]">
                        {unreadCount}
                      </span>
                    )}
                  </button>
                  {notifOpen && (
                    <div className="absolute right-0 mt-2.5 w-80 rounded-2xl border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] shadow-xl shadow-[#081225]/10 dark:shadow-black/50 p-3 space-y-2 z-50">
                      <div className="flex items-center justify-between px-1 pb-2 border-b border-slate-100 dark:border-[#1E325C]">
                        <span className="text-xs font-semibold text-[#081225] dark:text-[#F8FAFC]">
                          Notifications
                        </span>
                        <span className="text-[11px] text-slate-500 dark:text-slate-400 tabular-nums">
                          {unreadCount} unread
                        </span>
                      </div>
                      <div className="divide-y divide-slate-100 dark:divide-[#1E325C]/70 max-h-72 overflow-y-auto">
                        {notifications.length === 0 ? (
                          <p className="text-xs text-slate-500 py-6 px-1 text-center">
                            No notifications yet.
                          </p>
                        ) : (
                          notifications.map((n) => (
                            <button
                              key={n.id}
                              onClick={async () => {
                                if (authStatus === 'authenticated') {
                                  try {
                                    await newspilotApi.notifications.markRead(n.id);
                                  } catch (err) {
                                    toast.error(
                                      extractApiError(err, 'Failed to mark notification read.')
                                        .message
                                    );
                                    return;
                                  }
                                }
                                markNotificationRead(n.id);
                              }}
                              className="w-full text-left py-2.5 px-1.5 hover:bg-slate-50 dark:hover:bg-[#132548] rounded-lg transition-colors duration-150"
                            >
                              <div className="flex items-center justify-between gap-2 text-xs">
                                <span
                                  className={cn(
                                    'font-medium',
                                    n.isRead
                                      ? 'text-slate-500 dark:text-slate-400'
                                      : 'text-[#081225] dark:text-[#F8FAFC]'
                                  )}
                                >
                                  {n.title}
                                </span>
                                <span className="text-[10px] capitalize text-slate-400">
                                  {n.severity}
                                </span>
                              </div>
                              <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5 line-clamp-2">
                                {n.message}
                              </p>
                            </button>
                          ))
                        )}
                      </div>
                    </div>
                  )}
                </div>

                <div
                  className="hidden sm:block h-5 w-px bg-slate-200 dark:bg-[#1E325C] mx-0.5"
                  aria-hidden="true"
                />

                <div className="relative" ref={accountRef}>
                  <button
                    type="button"
                    onClick={() => {
                      setAccountOpen((v) => !v);
                      setNotifOpen(false);
                    }}
                    className={cn(
                      'flex items-center gap-2.5 h-10 pl-1.5 pr-2.5 rounded-xl border transition-colors duration-150 shrink-0',
                      accountOpen
                        ? 'border-slate-300 dark:border-[#2C4780] bg-slate-100 dark:bg-[#132548]'
                        : 'border-slate-200 dark:border-[#1E325C] bg-[#F8FAFC] dark:bg-[#081225] hover:bg-slate-100 dark:hover:bg-[#132548]'
                    )}
                    aria-label="Account menu"
                    aria-expanded={accountOpen}
                  >
                    <div className="w-7 h-7 rounded-lg overflow-hidden bg-[#1259E8] text-white flex items-center justify-center text-[11px] font-bold shrink-0">
                      {avatarUrl ? (
                        <img
                          src={avatarUrl}
                          alt={displayName}
                          referrerPolicy="no-referrer"
                          className="w-full h-full object-cover"
                        />
                      ) : (
                        <span>{initials}</span>
                      )}
                    </div>
                    <div className="hidden md:flex flex-col items-start text-left min-w-0 leading-tight">
                      <span className="text-xs font-semibold text-[#081225] dark:text-[#F8FAFC] max-w-[132px] truncate">
                        {displayName}
                      </span>
                      <span className="text-[10px] text-slate-500 dark:text-slate-400 capitalize whitespace-nowrap">
                        {isDemoMode ? 'Demo' : activeWorkspace?.role || 'Member'}
                      </span>
                    </div>
                    <ChevronDown
                      className={cn(
                        'hidden md:block w-3.5 h-3.5 text-slate-400 transition-transform duration-150 shrink-0',
                        accountOpen && 'rotate-180'
                      )}
                    />
                  </button>

                  {accountOpen && (
                    <div className="absolute right-0 mt-2.5 w-64 rounded-2xl border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] shadow-xl shadow-[#081225]/10 dark:shadow-black/50 p-2 z-50">
                      <div className="px-3 py-2.5 border-b border-slate-100 dark:border-[#1E325C]">
                        <p className="text-xs font-semibold text-[#081225] dark:text-[#F8FAFC] truncate">
                          {displayName}
                        </p>
                        <p className="text-[11px] text-slate-500 dark:text-slate-400 truncate mt-0.5">
                          {displayEmail}
                        </p>
                        {activeWorkspace && (
                          <p className="text-[10px] font-mono text-slate-400 mt-1 truncate">
                            {activeWorkspace.name} · {activeWorkspace.role}
                          </p>
                        )}
                      </div>
                      <div className="pt-1.5 space-y-0.5">
                        <button
                          type="button"
                          onClick={() => {
                            setAccountOpen(false);
                            navigate('/app/settings');
                          }}
                          className="w-full flex items-center gap-2.5 px-3 py-2 rounded-xl text-xs font-medium text-slate-700 dark:text-slate-200 hover:bg-slate-100 dark:hover:bg-[#132548] transition-colors duration-150"
                        >
                          <UserIcon className="w-3.5 h-3.5 text-slate-400" />
                          <span>Account &amp; Workspace Settings</span>
                        </button>
                        <button
                          type="button"
                          onClick={handleLogout}
                          disabled={loggingOut}
                          className="w-full flex items-center gap-2.5 px-3 py-2 rounded-xl text-xs font-medium text-[#F01832] dark:text-[#FF5B6E] hover:bg-[#F01832]/[0.07] dark:hover:bg-[#F01832]/15 transition-colors duration-150 disabled:opacity-60"
                        >
                          <LogOut className="w-3.5 h-3.5" />
                          <span>{isDemoMode ? 'Exit Demo Mode' : 'Log out'}</span>
                        </button>
                      </div>
                    </div>
                  )}
                </div>
              </div>
            </div>
          </header>

          <main className="flex-1 px-4 sm:px-6 lg:px-8 py-6 lg:py-8 max-w-[1440px] w-full mx-auto">
            <Outlet />
          </main>
        </div>
      </div>
    </div>
  );
}
