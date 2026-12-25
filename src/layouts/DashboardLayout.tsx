import { useState } from 'react';
import { Link, NavLink, Outlet, useNavigate } from 'react-router-dom';
import {
  BarChart3,
  Bell,
  Calendar,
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
  Sun,
  User as UserIcon,
  Workflow,
  X,
} from 'lucide-react';
import { toast } from 'sonner';
import { useAppStore } from '../stores/useAppStore';
import { newspilotApi, extractApiError } from '../services/api';
import { PreviewBanner } from '../components/ui/PreviewBanner';
import { cn } from '../utils/cn';

const NAV_ITEMS = [
  { to: '/app', label: 'Overview', icon: LayoutDashboard, end: true },
  { to: '/app/news', label: 'Editorial', icon: FileCheck2 },
  { to: '/app/sources', label: 'Sources', icon: Rss },
  { to: '/app/templates', label: 'Template Studio', icon: Layers },
  { to: '/app/videos', label: 'Video Studio', icon: Film },
  { to: '/app/media', label: 'Media Library', icon: FolderOpen },
  { to: '/app/calendar', label: 'Calendar', icon: Calendar },
  { to: '/app/automation', label: 'Workflows', icon: Workflow },
  { to: '/app/instagram', label: 'Instagram', icon: Instagram },
  { to: '/app/brand-kit', label: 'Brand Kit', icon: Palette },
  { to: '/app/analytics', label: 'Analytics', icon: BarChart3 },
  { to: '/app/settings', label: 'Settings', icon: Settings },
];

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
  const navigate = useNavigate();

  const activeWorkspace = workspaces.find((w) => w.id === activeWorkspaceId) ?? workspaces[0];
  const unreadCount = notifications.filter((n) => !n.isRead).length;

  const displayName = isDemoMode
    ? 'Demo Visitor'
    : user?.fullName || user?.email?.split('@')[0] || 'Account';
  const displayEmail = isDemoMode ? 'Isolated sample workspace' : user?.email || '';
  const avatarUrl = !isDemoMode ? user?.profile?.avatarUrl : '';
  const initials = isDemoMode ? 'DM' : getInitials(user?.fullName || '', user?.email || '');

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

  const handleLogout = async () => {
    if (loggingOut) return;
    setLoggingOut(true);
    setAccountOpen(false);
    setMobileOpen(false);
    try {
      await logout();
      navigate(isDemoMode ? '/' : '/login', { replace: true });
    } finally {
      setLoggingOut(false);
    }
  };

  return (
    <div className="min-h-screen flex flex-col bg-[#F8FAFC] dark:bg-[#090D16] text-slate-900 dark:text-slate-100">
      <PreviewBanner />

      <div className="flex flex-1 min-h-0">
        {/* Desktop Sidebar */}
        <aside
          className={cn(
            'hidden lg:flex flex-col shrink-0 border-r border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] transition-[width] duration-200',
            sidebarCollapsed ? 'w-[72px]' : 'w-[252px]'
          )}
        >
          <div className="h-16 px-4 flex items-center justify-between border-b border-slate-200 dark:border-[#1F2A40]">
            <Link
              to="/"
              className="font-display font-bold tracking-tight text-slate-900 dark:text-white whitespace-nowrap shrink-0 overflow-hidden"
            >
              {sidebarCollapsed ? 'NP' : 'NewsPilot AI'}
            </Link>
            <button
              onClick={() => setSidebarCollapsed(!sidebarCollapsed)}
              className="p-1.5 rounded-md text-slate-500 hover:bg-slate-100 dark:hover:bg-[#151E30] transition-colors"
              aria-label={sidebarCollapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            >
              {sidebarCollapsed ? <ChevronRight className="w-4 h-4" /> : <ChevronLeft className="w-4 h-4" />}
            </button>
          </div>

          {!sidebarCollapsed && workspaces.length > 0 && (
            <div className="p-3 border-b border-slate-200 dark:border-[#1F2A40]">
              <label htmlFor="ws-select" className="block text-[11px] font-medium text-slate-500 mb-1.5">
                Active workspace
              </label>
              <select
                id="ws-select"
                value={activeWorkspace?.id || ''}
                onChange={(e) => {
                  void setActiveWorkspace(e.target.value);
                  toast.message('Switched active workspace.');
                }}
                className="w-full rounded-lg border border-slate-200 dark:border-[#1F2A40] bg-slate-50 dark:bg-[#090D16] px-2.5 py-2 text-xs font-medium text-slate-900 dark:text-slate-100 focus:outline-none focus:ring-2 focus:ring-[#3B82F6]"
              >
                {workspaces.map((ws) => (
                  <option key={ws.id} value={ws.id}>
                    {ws.name}
                  </option>
                ))}
              </select>
            </div>
          )}

          <nav className="flex-1 overflow-y-auto p-3 space-y-1">
            {NAV_ITEMS.map((item) => {
              const Icon = item.icon;
              return (
                <NavLink
                  key={item.to}
                  to={item.to}
                  end={item.end}
                  title={sidebarCollapsed ? item.label : undefined}
                  className={({ isActive }) =>
                    cn(
                      'flex items-center gap-3 px-3 py-2 rounded-lg text-sm font-medium transition-colors whitespace-nowrap',
                      isActive
                        ? 'bg-[#3B82F6]/10 text-[#1D4ED8] dark:text-[#60A5FA]'
                        : 'text-slate-600 dark:text-slate-400 hover:bg-slate-100 dark:hover:bg-[#151E30] hover:text-slate-900 dark:hover:text-slate-100'
                    )
                  }
                >
                  <Icon className="w-4 h-4 shrink-0" />
                  {!sidebarCollapsed && <span>{item.label}</span>}
                </NavLink>
              );
            })}
          </nav>

          {activeWorkspace && (
            <div className="p-3 border-t border-slate-200 dark:border-[#1F2A40] space-y-2">
              <button
                onClick={handlePauseToggle}
                className={cn(
                  'w-full flex items-center justify-center gap-2 rounded-lg px-3 py-2 text-xs font-semibold transition-colors whitespace-nowrap',
                  activeWorkspace.automationPaused
                    ? 'bg-emerald-600 text-white hover:bg-emerald-700'
                    : 'bg-red-500/10 text-red-600 dark:text-red-400 border border-red-500/25 hover:bg-red-500/20'
                )}
              >
                {activeWorkspace.automationPaused ? (
                  <>
                    <PlayCircle className="w-4 h-4 shrink-0" />
                    {!sidebarCollapsed && <span>Resume automation</span>}
                  </>
                ) : (
                  <>
                    <PauseCircle className="w-4 h-4 shrink-0" />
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
            <div className="fixed inset-0 bg-black/60" onClick={() => setMobileOpen(false)} />
            <div className="relative w-72 max-w-[82vw] bg-white dark:bg-[#0F1624] border-r border-slate-200 dark:border-[#1F2A40] flex flex-col">
              <div className="h-16 px-4 flex items-center justify-between border-b border-slate-200 dark:border-[#1F2A40]">
                <span className="font-display font-bold text-slate-900 dark:text-white">NewsPilot AI</span>
                <button onClick={() => setMobileOpen(false)} className="p-2 text-slate-500" aria-label="Close menu">
                  <X className="w-5 h-5" />
                </button>
              </div>
              <nav className="flex-1 overflow-y-auto p-3 space-y-1">
                {NAV_ITEMS.map((item) => {
                  const Icon = item.icon;
                  return (
                    <NavLink
                      key={item.to}
                      to={item.to}
                      end={item.end}
                      onClick={() => setMobileOpen(false)}
                      className={({ isActive }) =>
                        cn(
                          'flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm font-medium',
                          isActive
                            ? 'bg-[#3B82F6]/10 text-[#1D4ED8] dark:text-[#60A5FA]'
                            : 'text-slate-600 dark:text-slate-400'
                        )
                      }
                    >
                      <Icon className="w-4 h-4" />
                      <span>{item.label}</span>
                    </NavLink>
                  );
                })}
              </nav>
              <div className="p-3 border-t border-slate-200 dark:border-[#1F2A40] space-y-2">
                <div className="px-2 py-1 text-xs">
                  <p className="font-medium text-slate-900 dark:text-white truncate">{displayName}</p>
                  <p className="text-slate-500 truncate">{displayEmail}</p>
                </div>
                <button
                  onClick={handleLogout}
                  disabled={loggingOut}
                  className="w-full flex items-center justify-center gap-2 rounded-lg border border-slate-200 dark:border-[#1F2A40] px-3 py-2 text-xs font-medium text-slate-700 dark:text-slate-200 hover:bg-slate-100 dark:hover:bg-[#151E30]"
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
          <header className="h-16 px-4 lg:px-8 border-b border-slate-200 dark:border-[#1F2A40] bg-white/85 dark:bg-[#0F1624]/85 backdrop-blur-md flex items-center justify-between gap-4 sticky top-0 z-30">
            <div className="flex items-center gap-3 min-w-0">
              <button
                onClick={() => setMobileOpen(true)}
                className="lg:hidden p-2 rounded-lg text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-[#151E30]"
                aria-label="Open menu"
              >
                <Menu className="w-5 h-5" />
              </button>
              <div className="flex items-center gap-2 text-sm text-slate-500 dark:text-slate-400 truncate">
                <span className="font-medium text-slate-900 dark:text-slate-100 truncate">
                  {activeWorkspace?.name ?? 'No workspace selected'}
                </span>
                {activeWorkspace && (
                  <>
                    <span aria-hidden="true">/</span>
                    <span className="capitalize whitespace-nowrap">
                      {activeWorkspace.automationPaused ? 'Paused' : `${activeWorkspace.automationMode} mode`}
                    </span>
                    <span aria-hidden="true" className="hidden sm:inline">·</span>
                    <span className="hidden sm:inline font-mono text-xs tabular-nums whitespace-nowrap">
                      {activeWorkspace.timezone}
                    </span>
                  </>
                )}
              </div>
            </div>

            <div className="flex items-center gap-2 shrink-0">
              <button
                onClick={() => setCommandPaletteOpen(true)}
                className="hidden sm:flex items-center gap-2 px-3 py-1.5 rounded-lg border border-slate-200 dark:border-[#1F2A40] text-xs text-slate-500 hover:text-slate-900 dark:hover:text-slate-100 hover:bg-slate-100 dark:hover:bg-[#151E30] transition-colors whitespace-nowrap"
              >
                <Command className="w-3.5 h-3.5" />
                <span>Quick jump</span>
                <kbd className="font-mono text-[10px] opacity-70">Ctrl+K</kbd>
              </button>

              <button
                onClick={toggleTheme}
                className="p-2 rounded-lg text-slate-500 hover:bg-slate-100 dark:hover:bg-[#151E30] transition-colors"
                aria-label="Toggle color theme"
              >
                {theme === 'dark' ? <Sun className="w-4 h-4" /> : <Moon className="w-4 h-4" />}
              </button>

              <div className="relative">
                <button
                  onClick={() => {
                    setNotifOpen((v) => !v);
                    setAccountOpen(false);
                  }}
                  className="p-2 rounded-lg text-slate-500 hover:bg-slate-100 dark:hover:bg-[#151E30] transition-colors relative"
                  aria-label="Notifications"
                >
                  <Bell className="w-4 h-4" />
                  {unreadCount > 0 && (
                    <span className="absolute -top-0.5 -right-0.5 min-w-[16px] h-4 px-1 rounded-full bg-[#EF4444] text-white text-[10px] font-semibold flex items-center justify-center tabular-nums">
                      {unreadCount}
                    </span>
                  )}
                </button>
                {notifOpen && (
                  <div className="absolute right-0 mt-2 w-80 rounded-xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] shadow-xl p-3 space-y-2 z-50">
                    <div className="flex items-center justify-between px-1">
                      <span className="text-xs font-semibold">Notifications</span>
                      <span className="text-[11px] text-slate-500 tabular-nums">{unreadCount} unread</span>
                    </div>
                    <div className="divide-y divide-slate-100 dark:divide-[#1F2A40] max-h-72 overflow-y-auto">
                      {notifications.length === 0 ? (
                        <p className="text-xs text-slate-500 py-4 px-1 text-center">No notifications yet.</p>
                      ) : (
                        notifications.map((n) => (
                          <button
                            key={n.id}
                            onClick={async () => {
                              if (authStatus === 'authenticated') {
                                try {
                                  await newspilotApi.notifications.markRead(n.id);
                                } catch (err) {
                                  toast.error(extractApiError(err, 'Failed to mark notification read.').message);
                                  return;
                                }
                              }
                              markNotificationRead(n.id);
                            }}
                            className="w-full text-left py-2.5 px-1 hover:bg-slate-50 dark:hover:bg-[#151E30] rounded transition-colors"
                          >
                            <div className="flex items-center justify-between gap-2 text-xs">
                              <span className={cn('font-medium', n.isRead ? 'text-slate-500' : 'text-slate-900 dark:text-slate-100')}>
                                {n.title}
                              </span>
                              <span className="text-[10px] uppercase text-slate-400">{n.severity}</span>
                            </div>
                            <p className="text-xs text-slate-500 mt-0.5 line-clamp-2">{n.message}</p>
                          </button>
                        ))
                      )}
                    </div>
                  </div>
                )}
              </div>

              <div className="relative">
                <button
                  type="button"
                  onClick={() => {
                    setAccountOpen((v) => !v);
                    setNotifOpen(false);
                  }}
                  className="flex items-center gap-2.5 pl-1 pr-2 py-1 rounded-full hover:bg-slate-100 dark:hover:bg-[#151E30] transition-colors shrink-0"
                  aria-label="Account menu"
                >
                  <div className="w-8 h-8 rounded-full overflow-hidden border border-slate-200 dark:border-[#1F2A40] bg-[#3B82F6]/15 text-[#1D4ED8] dark:text-[#60A5FA] flex items-center justify-center text-xs font-semibold shrink-0">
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
                  <span className="hidden md:block text-xs font-medium text-slate-700 dark:text-slate-200 max-w-[140px] truncate">
                    {displayName}
                  </span>
                </button>

                {accountOpen && (
                  <div className="absolute right-0 mt-2 w-64 rounded-xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] shadow-xl p-2 z-50">
                    <div className="px-3 py-2.5 border-b border-slate-100 dark:border-[#1F2A40]">
                      <p className="text-xs font-semibold text-slate-900 dark:text-white truncate">{displayName}</p>
                      <p className="text-[11px] text-slate-500 truncate mt-0.5">{displayEmail}</p>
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
                        className="w-full flex items-center gap-2.5 px-3 py-2 rounded-lg text-xs font-medium text-slate-700 dark:text-slate-200 hover:bg-slate-100 dark:hover:bg-[#151E30] transition-colors"
                      >
                        <UserIcon className="w-3.5 h-3.5 text-slate-400" />
                        <span>Account &amp; Workspace Settings</span>
                      </button>
                      <button
                        type="button"
                        onClick={handleLogout}
                        disabled={loggingOut}
                        className="w-full flex items-center gap-2.5 px-3 py-2 rounded-lg text-xs font-medium text-red-600 dark:text-red-400 hover:bg-red-500/10 transition-colors disabled:opacity-60"
                      >
                        <LogOut className="w-3.5 h-3.5" />
                        <span>{isDemoMode ? 'Exit Demo Mode' : 'Log out'}</span>
                      </button>
                    </div>
                  </div>
                )}
              </div>
            </div>
          </header>

          <main className="flex-1 p-4 sm:p-6 lg:p-8 max-w-[1600px] w-full mx-auto">
            <Outlet />
          </main>
        </div>
      </div>
    </div>
  );
}
