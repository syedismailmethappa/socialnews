import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { LogOut, Plus, Save } from 'lucide-react';
import { toast } from 'sonner';
import { useAppStore } from '../stores/useAppStore';
import { extractApiError, newspilotApi } from '../services/api';
import type { AutomationMode, LanguageCode } from '../types';

export function SettingsPage() {
  const {
    workspaces,
    activeWorkspaceId,
    setAutomationMode,
    setLicensedImagePolicy,
    backendConnected,
    authStatus,
    isDemoMode,
    user,
    logout,
    createWorkspace,
    updateWorkspace,
    updateUserProfile,
  } = useAppStore();
  const activeWorkspace = workspaces.find((w) => w.id === activeWorkspaceId) ?? workspaces[0];
  const [confirmAutoOpen, setConfirmAutoOpen] = useState(false);
  const [confirmAutoCcOpen, setConfirmAutoCcOpen] = useState(false);
  const [updatingMode, setUpdatingMode] = useState(false);
  const [updatingImagePolicy, setUpdatingImagePolicy] = useState(false);
  const [newWorkspaceName, setNewWorkspaceName] = useState('');
  const [creatingWorkspace, setCreatingWorkspace] = useState(false);

  // User profile preferences state
  const [fullName, setFullName] = useState(user?.fullName || '');
  const [userTimezone, setUserTimezone] = useState(user?.profile.timezone || 'Asia/Kolkata');
  const [userLang, setUserLang] = useState<LanguageCode>(user?.profile.preferredLanguage || 'en');
  const [savingUser, setSavingUser] = useState(false);

  // Workspace preferences state
  const [wsName, setWsName] = useState(activeWorkspace?.name || '');
  const [wsTimezone, setWsTimezone] = useState(activeWorkspace?.timezone || 'Asia/Kolkata');
  const [wsRegion, setWsRegion] = useState(activeWorkspace?.region || 'India');
  const [wsDailyLimit, setWsDailyLimit] = useState(activeWorkspace?.dailyNewsLimit || 10);
  const [savingWs, setSavingWs] = useState(false);

  const navigate = useNavigate();

  useEffect(() => {
    setFullName(user?.fullName || '');
    setUserTimezone(user?.profile.timezone || 'Asia/Kolkata');
    setUserLang(user?.profile.preferredLanguage || 'en');
  }, [user]);

  useEffect(() => {
    setWsName(activeWorkspace?.name || '');
    setWsTimezone(activeWorkspace?.timezone || 'Asia/Kolkata');
    setWsRegion(activeWorkspace?.region || 'India');
    setWsDailyLimit(activeWorkspace?.dailyNewsLimit || 10);
  }, [activeWorkspace]);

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

  const applyLicensedImagePolicy = async (
    patch: { auto_discover_licensed_images?: boolean; auto_approve_verified_cc_images?: boolean },
    confirmed = false
  ) => {
    if (!activeWorkspace || updatingImagePolicy) return;
    if (authStatus === 'authenticated') {
      setUpdatingImagePolicy(true);
      try {
        await newspilotApi.workspaces.setLicensedImagePolicy(activeWorkspace.id, {
          ...patch,
          confirmed,
        });
      } catch (err) {
        toast.error(extractApiError(err, 'Failed to update licensed image policy.').message);
        setUpdatingImagePolicy(false);
        return;
      }
      setUpdatingImagePolicy(false);
    }
    setLicensedImagePolicy({
      ...(patch.auto_discover_licensed_images !== undefined
        ? { autoDiscoverLicensedImages: patch.auto_discover_licensed_images }
        : {}),
      ...(patch.auto_approve_verified_cc_images !== undefined
        ? { autoApproveVerifiedCcImages: patch.auto_approve_verified_cc_images }
        : {}),
    });
    toast.success('Licensed image policy updated.');
  };

  const handleSaveUserPrefs = async (e: React.FormEvent) => {
    e.preventDefault();
    if (authStatus !== 'authenticated') return;
    setSavingUser(true);
    try {
      const res = await updateUserProfile({
        full_name: fullName.trim(),
        profile: {
          timezone: userTimezone.trim() || 'Asia/Kolkata',
          preferred_language: userLang,
        },
      });
      if (!res.ok) {
        toast.error(res.error?.message || 'Could not save user preferences.');
        return;
      }
      toast.success('User preferences saved.');
    } finally {
      setSavingUser(false);
    }
  };

  const handleSaveWorkspacePrefs = async (e: React.FormEvent) => {
    e.preventDefault();
    if (authStatus !== 'authenticated' || !activeWorkspace) return;
    setSavingWs(true);
    try {
      const res = await updateWorkspace(activeWorkspace.id, {
        name: wsName.trim() || activeWorkspace.name,
        timezone: wsTimezone.trim() || 'Asia/Kolkata',
        default_region: wsRegion.trim() || 'India',
        daily_news_limit: Math.max(1, Math.min(25, Number(wsDailyLimit) || 10)),
      });
      if (!res.ok) {
        toast.error(res.error?.message || 'Could not save workspace settings.');
        return;
      }
      toast.success('Workspace preferences saved.');
    } finally {
      setSavingWs(false);
    }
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

      {/* User Preferences (authenticated) */}
      {authStatus === 'authenticated' && user && (
        <form
          onSubmit={(e) => void handleSaveUserPrefs(e)}
          className="rounded-xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] p-6 space-y-4"
        >
          <h2 className="font-display font-semibold text-base">User preferences</h2>
          <div className="grid sm:grid-cols-3 gap-4">
            <div>
              <label className="block text-xs text-slate-500 mb-1">Full name</label>
              <input
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
                className="w-full rounded-lg border border-slate-300 dark:border-[#1F2A40] bg-transparent px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs text-slate-500 mb-1">Timezone</label>
              <input
                value={userTimezone}
                onChange={(e) => setUserTimezone(e.target.value)}
                className="w-full rounded-lg border border-slate-300 dark:border-[#1F2A40] bg-transparent px-3 py-2 text-sm font-mono"
              />
            </div>
            <div>
              <label className="block text-xs text-slate-500 mb-1">Preferred language</label>
              <select
                value={userLang}
                onChange={(e) => setUserLang(e.target.value as LanguageCode)}
                className="w-full rounded-lg border border-slate-300 dark:border-[#1F2A40] bg-white dark:bg-[#090D16] px-3 py-2 text-sm"
              >
                <option value="en">English (EN)</option>
                <option value="ta">Tamil (TA)</option>
                <option value="hi">Hindi (HI)</option>
              </select>
            </div>
          </div>
          <button
            type="submit"
            disabled={savingUser}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-[#3B82F6] text-white text-xs font-semibold hover:bg-[#2563EB] disabled:opacity-60"
          >
            <Save className="w-3.5 h-3.5" />
            <span>{savingUser ? 'Saving…' : 'Save user preferences'}</span>
          </button>
        </form>
      )}

      {/* Workspace Preferences (authenticated) */}
      {authStatus === 'authenticated' && activeWorkspace && (
        <form
          onSubmit={(e) => void handleSaveWorkspacePrefs(e)}
          className="rounded-xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] p-6 space-y-4"
        >
          <h2 className="font-display font-semibold text-base">Workspace preferences</h2>
          <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-4">
            <div>
              <label className="block text-xs text-slate-500 mb-1">Workspace name</label>
              <input
                value={wsName}
                onChange={(e) => setWsName(e.target.value)}
                className="w-full rounded-lg border border-slate-300 dark:border-[#1F2A40] bg-transparent px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs text-slate-500 mb-1">Timezone</label>
              <input
                value={wsTimezone}
                onChange={(e) => setWsTimezone(e.target.value)}
                className="w-full rounded-lg border border-slate-300 dark:border-[#1F2A40] bg-transparent px-3 py-2 text-sm font-mono"
              />
            </div>
            <div>
              <label className="block text-xs text-slate-500 mb-1">Default region</label>
              <input
                value={wsRegion}
                onChange={(e) => setWsRegion(e.target.value)}
                className="w-full rounded-lg border border-slate-300 dark:border-[#1F2A40] bg-transparent px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs text-slate-500 mb-1">Daily headline limit</label>
              <input
                type="number"
                min={1}
                max={25}
                value={wsDailyLimit}
                onChange={(e) => setWsDailyLimit(Number(e.target.value))}
                className="w-full rounded-lg border border-slate-300 dark:border-[#1F2A40] bg-transparent px-3 py-2 text-sm font-mono"
              />
            </div>
          </div>
          <button
            type="submit"
            disabled={savingWs}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-[#3B82F6] text-white text-xs font-semibold hover:bg-[#2563EB] disabled:opacity-60"
          >
            <Save className="w-3.5 h-3.5" />
            <span>{savingWs ? 'Saving…' : 'Save workspace preferences'}</span>
          </button>
        </form>
      )}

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

      {/* Licensed News Image Automation */}
      {activeWorkspace && (
        <div className="rounded-xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] p-6 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="font-display font-semibold text-base">Licensed news image discovery</h2>
            <span className="text-xs font-mono text-slate-500">Wikimedia Commons (free)</span>
          </div>
          <p className="text-xs text-slate-500">
            Searches Wikimedia Commons using article titles, people, places, and events, verifying individual license metadata before attaching. BBC, Reuters, AP, Google Images, and unverified publisher photos are never auto-approved.
          </p>
          <div className="space-y-3">
            <label className="flex items-start justify-between gap-4 p-3.5 rounded-xl border border-slate-200 dark:border-[#1F2A40] cursor-pointer">
              <div className="space-y-0.5">
                <div className="text-sm font-semibold">Auto-discover Wikimedia Commons photos</div>
                <p className="text-xs text-slate-500">
                  Find relevant CC0, public domain, and CC BY photographs automatically during news collection.
                </p>
              </div>
              <input
                type="checkbox"
                disabled={updatingImagePolicy}
                checked={activeWorkspace.autoDiscoverLicensedImages ?? true}
                onChange={(e) =>
                  void applyLicensedImagePolicy({ auto_discover_licensed_images: e.target.checked })
                }
                className="mt-1 h-4 w-4 accent-[#3B82F6]"
              />
            </label>

            <label className="flex items-start justify-between gap-4 p-3.5 rounded-xl border border-slate-200 dark:border-[#1F2A40] cursor-pointer">
              <div className="space-y-0.5">
                <div className="text-sm font-semibold">Auto-approve verified CC0, public domain &amp; CC BY images</div>
                <p className="text-xs text-slate-500">
                  Opt-in only. Automatically approves Wikimedia Commons photos with verified license URL, photographer attribution, relevance, and current-event checks, and includes them in rendered Reels.
                </p>
              </div>
              <input
                type="checkbox"
                disabled={updatingImagePolicy}
                checked={Boolean(activeWorkspace.autoApproveVerifiedCcImages)}
                onChange={(e) => {
                  if (e.target.checked) {
                    setConfirmAutoCcOpen(true);
                  } else {
                    void applyLicensedImagePolicy({ auto_approve_verified_cc_images: false }, false);
                  }
                }}
                className="mt-1 h-4 w-4 accent-[#3B82F6]"
              />
            </label>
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

      {/* Confirmation Dialog for Auto-Approving Verified Open-License Images */}
      {confirmAutoCcOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4">
          <div className="max-w-md w-full rounded-xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] p-6 space-y-4">
            <h3 className="font-display font-bold text-lg">Confirm Verified License Auto-Approval</h3>
            <p className="text-sm text-slate-600 dark:text-slate-400">
              Only Wikimedia Commons photographs with individually verified CC0, public domain, or CC BY license metadata, valid license URLs, attribution, relevance, and current-event checks will be auto-approved. BBC, Reuters, AP, Google Images, ShareAlike (SA), NC/ND, and historical photos remain blocked or pending manual review.
            </p>
            <div className="flex items-center justify-end gap-3 pt-2">
              <button
                onClick={() => setConfirmAutoCcOpen(false)}
                className="px-4 py-2 rounded-lg border border-slate-300 dark:border-[#1F2A40] text-xs font-medium"
              >
                Cancel
              </button>
              <button
                disabled={updatingImagePolicy}
                onClick={() => {
                  setConfirmAutoCcOpen(false);
                  void applyLicensedImagePolicy({ auto_approve_verified_cc_images: true }, true);
                }}
                className="px-4 py-2 rounded-lg bg-[#3B82F6] text-white text-xs font-semibold disabled:opacity-60"
              >
                Enable verified auto-approval
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
