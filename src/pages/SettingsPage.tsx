import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { LogOut, Plus } from 'lucide-react';
import { toast } from 'sonner';
import { useAppStore } from '../stores/useAppStore';
import { extractApiError, newspilotApi } from '../services/api';
import type { AutomationMode } from '../types';

export function SettingsPage() {
  const {
    workspaces,
    activeWorkspaceId,
    setAutomationMode,
    backendConnected,
    authStatus,
    isDemoMode,
    user,
    logout,
    createWorkspace,
  } = useAppStore();
  const activeWorkspace = workspaces.find((w) => w.id === activeWorkspaceId) ?? workspaces[0];
  const [confirmAutoOpen, setConfirmAutoOpen] = useState(false);
  const [updatingMode, setUpdatingMode] = useState(false);
  const [newWorkspaceName, setNewWorkspaceName] = useState('');
  const [creatingWorkspace, setCreatingWorkspace] = useState(false);
  const navigate = useNavigate();

  const applyModeChange = async (mode: AutomationMode, confirmed = false) => {
    if (!activeWorkspace || updatingMode) return;
    if (authStatus === 'authenticated') {
      setUpdatingMode(true);
      try {
        await newspilotApi.workspaces.setAutomationMode(activeWorkspace.id, mode, confirmed);
      } catch (err) {
        toast.error(extractApiError(err, 'Failed to update automation mode.').message);
        setUpdatingMode(false);
        return;
      }
      setUpdatingMode(false);
    }
    setAutomationMode(mode);
    toast.success(
      mode === 'automatic'
        ? 'Fully automatic mode confirmed for this workspace.'
        : `Switched workspace to ${mode} mode.`
    );
  };

  const handleModeChange = (mode: AutomationMode) => {
    if (mode === 'automatic') {
      setConfirmAutoOpen(true);
      return;
    }
    void applyModeChange(mode, false);
  };

  const handleCreateWorkspace = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newWorkspaceName.trim() || creatingWorkspace) return;
    setCreatingWorkspace(true);
    try {
      const res = await createWorkspace(newWorkspaceName.trim());
      if (!res.ok) {
        toast.error(res.error?.message || 'Could not create workspace.');
        return;
      }
      setNewWorkspaceName('');
      toast.success('Workspace created in Approval mode (Asia/Kolkata).');
    } finally {
      setCreatingWorkspace(false);
    }
  };

  const handleLogout = async () => {
    await logout();
    navigate(isDemoMode ? '/' : '/login', { replace: true });
  };

  return (
    <div className="space-y-6 max-w-4xl">
      <div>
        <h1 className="font-display text-2xl font-bold tracking-tight">Account &amp; Workspace Settings</h1>
        <p className="text-sm text-slate-500 mt-1">
          Manage your profile, publishing mode, timezone, workspaces, and session controls.
        </p>
      </div>

      {/* Account Card */}
      <div className="rounded-xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] p-6 flex flex-wrap items-center justify-between gap-4">
        <div className="space-y-1 text-sm">
          <h2 className="font-display font-semibold text-base">
            {isDemoMode ? 'Demo Visitor' : user?.fullName || 'Signed-in User'}
          </h2>
          <p className="text-xs text-slate-500">
            {isDemoMode ? 'Exploring isolated sample workspace data' : user?.email}
          </p>
          {!isDemoMode && user && (
            <p className="text-xs font-mono text-slate-400">
              {user.profile.timezone} · {user.profile.preferredLanguage.toUpperCase()}
              {activeWorkspace ? ` · Role: ${activeWorkspace.role}` : ''}
            </p>
          )}
        </div>
        <button
          type="button"
          onClick={handleLogout}
          className="inline-flex items-center gap-2 px-4 py-2 rounded-lg border border-red-500/30 text-red-600 dark:text-red-400 text-xs font-semibold hover:bg-red-500/10 transition-colors"
        >
          <LogOut className="w-3.5 h-3.5" />
          <span>{isDemoMode ? 'Exit Demo' : 'Log out'}</span>
        </button>
      </div>

      {/* Automation Mode */}
      {activeWorkspace && (
        <div className="rounded-xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] p-6 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="font-display font-semibold text-base">Automation publishing mode</h2>
            <span className="text-xs font-mono text-slate-500">
              {activeWorkspace.name} · {activeWorkspace.timezone}
            </span>
          </div>
          <div className="grid sm:grid-cols-3 gap-3">
            {(
              [
                ['manual', 'Manual mode', 'Generate content only. You publish manually.'],
                ['approval', 'Approval mode (default)', 'Queue drafts for human review before posting.'],
                ['automatic', 'Fully automatic', 'Publish eligible verified posts automatically.'],
              ] as const
            ).map(([mode, title, desc]) => (
              <button
                key={mode}
                disabled={updatingMode}
                onClick={() => handleModeChange(mode)}
                className={`text-left p-4 rounded-xl border transition-colors disabled:opacity-60 ${
                  activeWorkspace.automationMode === mode
                    ? 'border-[#3B82F6] bg-[#3B82F6]/8'
                    : 'border-slate-200 dark:border-[#1F2A40] hover:bg-slate-50 dark:hover:bg-[#151E30]'
                }`}
              >
                <div className="text-sm font-semibold">{title}</div>
                <p className="text-xs text-slate-500 mt-1">{desc}</p>
              </button>
            ))}
          </div>
        </div>
      )}

      {/* Create additional workspace (authenticated mode only) */}
      {authStatus === 'authenticated' && (
        <div className="rounded-xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] p-6 space-y-3">
          <h2 className="font-display font-semibold text-base">Create a new workspace</h2>
          <p className="text-xs text-slate-500">
            New workspaces default to Approval mode and Asia/Kolkata timezone with you as Owner.
          </p>
          <form onSubmit={handleCreateWorkspace} className="flex flex-wrap gap-3 pt-1">
            <input
              type="text"
              value={newWorkspaceName}
              onChange={(e) => setNewWorkspaceName(e.target.value)}
              placeholder="e.g. Evening Tamil Desk"
              disabled={creatingWorkspace}
              className="flex-1 min-w-[200px] rounded-lg border border-slate-300 dark:border-[#1F2A40] bg-transparent px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-[#3B82F6]"
            />
            <button
              type="submit"
              disabled={creatingWorkspace || !newWorkspaceName.trim()}
              className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-[#3B82F6] text-white text-xs font-semibold hover:bg-[#2563EB] disabled:opacity-60"
            >
              <Plus className="w-3.5 h-3.5" />
              <span>{creatingWorkspace ? 'Creating…' : 'Create workspace'}</span>
            </button>
          </form>
        </div>
      )}

      {/* Free-tier daily quotas */}
      <div className="rounded-xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] p-6 space-y-3 text-sm">
        <h2 className="font-display font-semibold text-base">Free-tier daily limits</h2>
        <div className="grid sm:grid-cols-3 gap-4 text-xs pt-2">
          <div>
            <p className="text-slate-500">Max articles collected</p>
            <p className="font-mono font-semibold text-base tabular-nums mt-0.5">120 / day</p>
          </div>
          <div>
            <p className="text-slate-500">Max Gemini requests</p>
            <p className="font-mono font-semibold text-base tabular-nums mt-0.5">60 / day</p>
          </div>
          <div>
            <p className="text-slate-500">Max video renders</p>
            <p className="font-mono font-semibold text-base tabular-nums mt-0.5">3 / day</p>
          </div>
        </div>
      </div>

      {/* Integration Status */}
      <div className="rounded-xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] p-6 space-y-2 text-xs">
        <h2 className="font-display font-semibold text-base mb-2">Backend &amp; Integration Status</h2>
        <p className="text-slate-600 dark:text-slate-400">
          Django API:{' '}
          <span className="font-mono">
            {backendConnected ? 'Connected' : isDemoMode ? 'Offline (Demo Mode)' : 'Unreachable'}
          </span>
        </p>
        <p className="text-slate-600 dark:text-slate-400">
          Server-side credentials (GEMINI_API_KEY, FIELD_ENCRYPTION_KEY, INSTAGRAM_APP_SECRET, CLOUDINARY_API_SECRET) are configured only in backend/.env or Render environment variables — never in the browser.
        </p>
      </div>

      {/* Confirmation Dialog for Fully Automatic Mode */}
      {confirmAutoOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4">
          <div className="max-w-md w-full rounded-xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] p-6 space-y-4">
            <h3 className="font-display font-bold text-lg">Confirm Fully Automatic Mode</h3>
            <p className="text-sm text-slate-600 dark:text-slate-400">
              When enabled, verified non-sensitive stories that meet your source rules will be published automatically to connected Instagram accounts without waiting for manual click approval. Sensitive or disputed topics remain blocked.
            </p>
            <div className="flex items-center justify-end gap-3 pt-2">
              <button
                onClick={() => setConfirmAutoOpen(false)}
                className="px-4 py-2 rounded-lg border border-slate-300 dark:border-[#1F2A40] text-xs font-medium"
              >
                Cancel
              </button>
              <button
                disabled={updatingMode}
                onClick={() => {
                  setConfirmAutoOpen(false);
                  void applyModeChange('automatic', true);
                }}
                className="px-4 py-2 rounded-lg bg-[#3B82F6] text-white text-xs font-semibold disabled:opacity-60"
              >
                Enable automatic mode
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
