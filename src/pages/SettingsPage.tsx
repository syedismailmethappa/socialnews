import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { LogOut, Plus, Save } from 'lucide-react';
import { toast } from 'sonner';
import { useAppStore } from '../stores/useAppStore';
import { extractApiError, newspilotApi, unwrapList } from '../services/api';
import { DEFAULT_VOICE_OPTIONS, getVoiceLabelById, type VoiceOption } from '../data/voices';
import type { AutomationMode, LanguageCode, MediaProviderStatusResponse } from '../types';

export function SettingsPage() {
  const {
    workspaces,
    activeWorkspaceId,
    setAutomationMode,
    setLicensedImagePolicy,
    setDailyReelPolicy,
    setDefaultAutomationVoice,
    backendConnected,
    authStatus,
    isDemoMode,
    user,
    logout,
    createWorkspace,
    updateWorkspace,
    updateUserProfile,
    loadUserWorkspaces,
    syncWorkspaceFromApi,
  } = useAppStore();
  const activeWorkspace = workspaces.find((w) => w.id === activeWorkspaceId) ?? workspaces[0];
  const [confirmAutoOpen, setConfirmAutoOpen] = useState(false);
  const [confirmAutoCcOpen, setConfirmAutoCcOpen] = useState(false);
  const [confirmTextOnlyFallbackOpen, setConfirmTextOnlyFallbackOpen] = useState(false);
  const [confirmReelPipelineOpen, setConfirmReelPipelineOpen] = useState(false);
  const [confirm247Open, setConfirm247Open] = useState(false);
  const [confirmReelAutoApproveOpen, setConfirmReelAutoApproveOpen] = useState(false);
  const [updatingMode, setUpdatingMode] = useState(false);
  const [updatingImagePolicy, setUpdatingImagePolicy] = useState(false);
  const [providerStatus, setProviderStatus] = useState<MediaProviderStatusResponse | null>(null);
  const [updatingReelPolicy, setUpdatingReelPolicy] = useState(false);
  const [scheduleMode, setScheduleMode] = useState<'rolling_24_7' | 'fixed_batches'>('rolling_24_7');
  const [cycleIntervalMinutes, setCycleIntervalMinutes] = useState(120);
  const [cycleStartTimeIst, setCycleStartTimeIst] = useState('00:00');
  const [imageOffset1, setImageOffset1] = useState(5);
  const [imageOffset2, setImageOffset2] = useState(10);
  const [maxMissedCycles, setMaxMissedCycles] = useState(1);
  const [morningSlots, setMorningSlots] = useState<string[]>(['07:30', '08:30', '09:30', '11:30', '13:30']);
  const [eveningSlots, setEveningSlots] = useState<string[]>(['19:30', '20:15', '21:00', '21:45', '22:30']);
  const [newWorkspaceName, setNewWorkspaceName] = useState('');
  const [creatingWorkspace, setCreatingWorkspace] = useState(false);
  const [availableVoices, setAvailableVoices] = useState<VoiceOption[]>(DEFAULT_VOICE_OPTIONS);
  const [defaultVoiceId, setDefaultVoiceId] = useState<string>(activeWorkspace?.defaultAutomationVoiceId || '');
  const [savingVoice, setSavingVoice] = useState(false);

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
    if (authStatus === 'authenticated') {
      void loadUserWorkspaces();
    }
  }, [authStatus, loadUserWorkspaces]);

  useEffect(() => {
    if (authStatus !== 'authenticated' || !activeWorkspace?.id) {
      setProviderStatus(null);
      return;
    }
    let cancelled = false;
    void newspilotApi.workspaces
      .mediaProviderStatus(activeWorkspace.id)
      .then((resp) => {
        if (!cancelled && resp.data && typeof resp.data === 'object') {
          setProviderStatus(resp.data as MediaProviderStatusResponse);
        }
      })
      .catch(() => {
        if (!cancelled) setProviderStatus(null);
      });
    return () => {
      cancelled = true;
    };
  }, [authStatus, activeWorkspace?.id]);

  useEffect(() => {
    setWsName(activeWorkspace?.name || '');
    setWsTimezone(activeWorkspace?.timezone || 'Asia/Kolkata');
    setWsRegion(activeWorkspace?.region || 'India');
    setWsDailyLimit(activeWorkspace?.dailyNewsLimit || 10);
    setScheduleMode(activeWorkspace?.scheduleMode || 'rolling_24_7');
    setCycleIntervalMinutes(activeWorkspace?.cycleIntervalMinutes || 120);
    setCycleStartTimeIst(activeWorkspace?.cycleStartTimeIst || '00:00');
    setImageOffset1(activeWorkspace?.imagePostOffset1Minutes ?? 5);
    setImageOffset2(activeWorkspace?.imagePostOffset2Minutes ?? 10);
    setMaxMissedCycles(activeWorkspace?.maxMissedCyclesPerTick || 1);
    setMorningSlots(
      activeWorkspace?.morningReelSlots?.length
        ? activeWorkspace.morningReelSlots
        : ['07:30', '08:30', '09:30', '11:30', '13:30']
    );
    setEveningSlots(
      activeWorkspace?.eveningReelSlots?.length
        ? activeWorkspace.eveningReelSlots
        : ['19:30', '20:15', '21:00', '21:45', '22:30']
    );
    setDefaultVoiceId(activeWorkspace?.defaultAutomationVoiceId || '');
  }, [activeWorkspace]);

  useEffect(() => {
    if (authStatus !== 'authenticated' || !activeWorkspace?.id) {
      setAvailableVoices(DEFAULT_VOICE_OPTIONS);
      return;
    }
    let cancelled = false;
    void newspilotApi.videos
      .voices()
      .then((resp) => {
        if (cancelled) return;
        const list = unwrapList<Record<string, unknown>>(resp.data).map((v) => ({
          id: String(v.id || ''),
          name: String(v.name || v.voice_id || 'Voice'),
          provider: String(v.provider || 'edge_tts'),
          language: String(v.language || 'en') as LanguageCode,
          voice_id: String(v.voice_id || ''),
          gender: v.gender ? String(v.gender) : undefined,
        }));
        if (list.length > 0) setAvailableVoices(list);
      })
      .catch(() => {
        if (!cancelled) setAvailableVoices(DEFAULT_VOICE_OPTIONS);
      });
    return () => {
      cancelled = true;
    };
  }, [authStatus, activeWorkspace?.id]);

  const canManageWorkspacePolicy =
    !activeWorkspace || activeWorkspace.role === 'owner' || activeWorkspace.role === 'admin' || isDemoMode;

  const handleSaveDefaultAutomationVoice = async () => {
    if (!activeWorkspace || savingVoice) return;
    if (authStatus === 'authenticated') {
      setSavingVoice(true);
      try {
        const resp = await newspilotApi.workspaces.setDefaultAutomationVoice(activeWorkspace.id, defaultVoiceId);
        if (resp.data && typeof resp.data === 'object' && 'id' in (resp.data as Record<string, unknown>)) {
          syncWorkspaceFromApi(resp.data as Record<string, unknown>);
        }
        await loadUserWorkspaces();
      } catch (err) {
        toast.error(extractApiError(err, 'Failed to save default automation voice.').message);
        return;
      } finally {
        setSavingVoice(false);
      }
    } else {
      setDefaultAutomationVoice(defaultVoiceId);
    }
    toast.success(
      defaultVoiceId
        ? `Default automation voice saved: ${getVoiceLabelById(availableVoices, defaultVoiceId)}. Applies to future automated Reels only.`
        : 'Default automation voice reset to language default.'
    );
  };

  const applyModeChange = async (mode: AutomationMode, confirmed = false) => {
    if (!activeWorkspace || updatingMode) return;
    if (authStatus === 'authenticated') {
      setUpdatingMode(true);
      try {
        const resp = await newspilotApi.workspaces.setAutomationMode(activeWorkspace.id, mode, confirmed);
        if (resp.data && typeof resp.data === 'object' && 'id' in (resp.data as Record<string, unknown>)) {
          syncWorkspaceFromApi(resp.data as Record<string, unknown>);
        }
        await loadUserWorkspaces();
      } catch (err) {
        toast.error(extractApiError(err, 'Failed to update automation mode.').message);
        return;
      } finally {
        setUpdatingMode(false);
      }
    } else {
      setAutomationMode(mode);
    }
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
    patch: {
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
    },
    confirmed = false
  ) => {
    if (!activeWorkspace || updatingImagePolicy) return;
    if (authStatus === 'authenticated') {
      setUpdatingImagePolicy(true);
      try {
        const resp = await newspilotApi.workspaces.setLicensedImagePolicy(activeWorkspace.id, {
          ...patch,
          confirmed,
        });
        if (resp.data && typeof resp.data === 'object' && 'id' in (resp.data as Record<string, unknown>)) {
          syncWorkspaceFromApi(resp.data as Record<string, unknown>);
        }
        await loadUserWorkspaces();
        void newspilotApi.workspaces
          .mediaProviderStatus(activeWorkspace.id)
          .then((st) => {
            if (st.data && typeof st.data === 'object') {
              setProviderStatus(st.data as MediaProviderStatusResponse);
            }
          })
          .catch(() => {});
      } catch (err) {
        toast.error(extractApiError(err, 'Failed to update media discovery settings.').message);
        return;
      } finally {
        setUpdatingImagePolicy(false);
      }
    } else {
      setLicensedImagePolicy({
        ...(patch.auto_discover_licensed_images !== undefined
          ? { autoDiscoverLicensedImages: patch.auto_discover_licensed_images }
          : {}),
        ...(patch.auto_approve_verified_cc_images !== undefined
          ? { autoApproveVerifiedCcImages: patch.auto_approve_verified_cc_images }
          : {}),
        ...(patch.enable_wikimedia_commons !== undefined
          ? { enableWikimediaCommons: patch.enable_wikimedia_commons }
          : {}),
        ...(patch.enable_pexels !== undefined ? { enablePexels: patch.enable_pexels } : {}),
        ...(patch.enable_unsplash !== undefined ? { enableUnsplash: patch.enable_unsplash } : {}),
        ...(patch.enable_nasa_media !== undefined ? { enableNasaMedia: patch.enable_nasa_media } : {}),
        ...(patch.enable_stock_video_fallback !== undefined
          ? { enableStockVideoFallback: patch.enable_stock_video_fallback }
          : {}),
        ...(patch.enable_illustrative_photo_fallback !== undefined
          ? { enableIllustrativePhotoFallback: patch.enable_illustrative_photo_fallback }
          : {}),
        ...(patch.enable_ai_illustration_fallback !== undefined
          ? { enableAiIllustrationFallback: patch.enable_ai_illustration_fallback }
          : {}),
        ...(patch.enable_text_only_fallback !== undefined
          ? { enableTextOnlyFallback: patch.enable_text_only_fallback }
          : {}),
      });
    }
    toast.success('Media discovery settings updated.');
  };

  const applyDailyReelPolicy = async (
    patch: {
      schedule_mode?: 'rolling_24_7' | 'fixed_batches';
      cycle_interval_minutes?: number;
      cycle_start_time_ist?: string;
      image_post_offset_1_minutes?: number;
      image_post_offset_2_minutes?: number;
      max_missed_cycles_per_tick?: number;
      morning_reel_slots?: string[];
      evening_reel_slots?: string[];
      auto_reel_pipeline_enabled?: boolean;
      auto_24_7_enabled?: boolean;
      auto_approve_verified_content?: boolean;
      auto_prepare_ig_containers?: boolean;
    },
    confirmed = false
  ) => {
    if (!activeWorkspace || updatingReelPolicy) return;
    if (authStatus === 'authenticated') {
      setUpdatingReelPolicy(true);
      try {
        const resp = await newspilotApi.workspaces.setDailyReelPolicy(activeWorkspace.id, {
          ...patch,
          confirmed,
        });
        if (resp.data && typeof resp.data === 'object' && 'id' in (resp.data as Record<string, unknown>)) {
          syncWorkspaceFromApi(resp.data as Record<string, unknown>);
        }
        await loadUserWorkspaces();
      } catch (err) {
        toast.error(extractApiError(err, 'Failed to update 24/7 publishing schedule.').message);
        return;
      } finally {
        setUpdatingReelPolicy(false);
      }
    } else {
      setDailyReelPolicy({
        ...(patch.schedule_mode ? { scheduleMode: patch.schedule_mode } : {}),
        ...(patch.cycle_interval_minutes !== undefined
          ? { cycleIntervalMinutes: patch.cycle_interval_minutes }
          : {}),
        ...(patch.cycle_start_time_ist ? { cycleStartTimeIst: patch.cycle_start_time_ist } : {}),
        ...(patch.image_post_offset_1_minutes !== undefined
          ? { imagePostOffset1Minutes: patch.image_post_offset_1_minutes }
          : {}),
        ...(patch.image_post_offset_2_minutes !== undefined
          ? { imagePostOffset2Minutes: patch.image_post_offset_2_minutes }
          : {}),
        ...(patch.max_missed_cycles_per_tick !== undefined
          ? { maxMissedCyclesPerTick: patch.max_missed_cycles_per_tick }
          : {}),
        ...(patch.morning_reel_slots ? { morningReelSlots: patch.morning_reel_slots } : {}),
        ...(patch.evening_reel_slots ? { eveningReelSlots: patch.evening_reel_slots } : {}),
        ...(patch.auto_reel_pipeline_enabled !== undefined
          ? { autoReelPipelineEnabled: patch.auto_reel_pipeline_enabled }
          : {}),
        ...(patch.auto_24_7_enabled !== undefined ? { auto247Enabled: patch.auto_24_7_enabled } : {}),
        ...(patch.auto_approve_verified_content !== undefined
          ? { autoApproveVerifiedContent: patch.auto_approve_verified_content }
          : {}),
        ...(patch.auto_prepare_ig_containers !== undefined
          ? { autoPrepareIgContainers: patch.auto_prepare_ig_containers }
          : {}),
      });
    }
    toast.success('24/7 publishing schedule updated.');
  };

  const previewCycles = (() => {
    const [hhRaw, mmRaw] = (cycleStartTimeIst || '00:00').split(':');
    const startMin = Math.max(0, Math.min(23, Number(hhRaw) || 0)) * 60 + Math.max(0, Math.min(59, Number(mmRaw) || 0));
    const step = Math.max(60, Math.min(360, Number(cycleIntervalMinutes) || 120));
    const count = Math.min(12, Math.max(1, Math.floor(1440 / step)));
    const fmt = (m: number) => {
      const wrapped = ((m % 1440) + 1440) % 1440;
      const h = Math.floor(wrapped / 60);
      const min = wrapped % 60;
      return `${String(h).padStart(2, '0')}:${String(min).padStart(2, '0')}`;
    };
    return Array.from({ length: count }, (_, idx) => {
      const base = startMin + idx * step;
      return {
        idx,
        reel: fmt(base),
        img1: fmt(base + Math.max(0, imageOffset1)),
        img2: fmt(base + Math.max(0, imageOffset2)),
      };
    });
  })();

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
      <div className="rounded-xl border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] p-6 flex flex-wrap items-center justify-between gap-4">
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
          className="rounded-xl border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] p-6 space-y-4"
        >
          <h2 className="font-display font-semibold text-base">User preferences</h2>
          <div className="grid sm:grid-cols-3 gap-4">
            <div>
              <label className="block text-xs text-slate-500 mb-1">Full name</label>
              <input
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
                className="w-full rounded-lg border border-slate-300 dark:border-[#1E325C] bg-transparent px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs text-slate-500 mb-1">Timezone</label>
              <input
                value={userTimezone}
                onChange={(e) => setUserTimezone(e.target.value)}
                className="w-full rounded-lg border border-slate-300 dark:border-[#1E325C] bg-transparent px-3 py-2 text-sm font-mono"
              />
            </div>
            <div>
              <label className="block text-xs text-slate-500 mb-1">Preferred language</label>
              <select
                value={userLang}
                onChange={(e) => setUserLang(e.target.value as LanguageCode)}
                className="w-full rounded-lg border border-slate-300 dark:border-[#1E325C] bg-white dark:bg-[#081225] px-3 py-2 text-sm"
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
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-[#1259E8] text-white text-xs font-semibold hover:bg-[#0F49BD] disabled:opacity-60"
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
          className="rounded-xl border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] p-6 space-y-4"
        >
          <h2 className="font-display font-semibold text-base">Workspace preferences</h2>
          <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-4">
            <div>
              <label className="block text-xs text-slate-500 mb-1">Workspace name</label>
              <input
                value={wsName}
                onChange={(e) => setWsName(e.target.value)}
                className="w-full rounded-lg border border-slate-300 dark:border-[#1E325C] bg-transparent px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs text-slate-500 mb-1">Timezone</label>
              <input
                value={wsTimezone}
                onChange={(e) => setWsTimezone(e.target.value)}
                className="w-full rounded-lg border border-slate-300 dark:border-[#1E325C] bg-transparent px-3 py-2 text-sm font-mono"
              />
            </div>
            <div>
              <label className="block text-xs text-slate-500 mb-1">Default region</label>
              <input
                value={wsRegion}
                onChange={(e) => setWsRegion(e.target.value)}
                className="w-full rounded-lg border border-slate-300 dark:border-[#1E325C] bg-transparent px-3 py-2 text-sm"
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
                className="w-full rounded-lg border border-slate-300 dark:border-[#1E325C] bg-transparent px-3 py-2 text-sm font-mono"
              />
            </div>
          </div>
          <button
            type="submit"
            disabled={savingWs}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-[#1259E8] text-white text-xs font-semibold hover:bg-[#0F49BD] disabled:opacity-60"
          >
            <Save className="w-3.5 h-3.5" />
            <span>{savingWs ? 'Saving…' : 'Save workspace preferences'}</span>
          </button>
        </form>
      )}

      {/* Automation Mode */}
      {activeWorkspace && (
        <div className="rounded-xl border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] p-6 space-y-4">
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
                    ? 'border-[#1259E8] bg-[#1259E8]/8'
                    : 'border-slate-200 dark:border-[#1E325C] hover:bg-slate-50 dark:hover:bg-[#132548]'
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
        <div className="rounded-xl border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] p-6 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="font-display font-semibold text-base">Media Discovery Providers</h2>
            <span className="text-xs font-mono text-slate-500">
              {providerStatus?.gemini_search_metadata_available
                ? 'Gemini search metadata ready'
                : 'Priority: Actual → Person/Place → Stock → Video → AI'}
            </span>
          </div>
          <p className="text-xs text-slate-500">
            Configure licensed visual providers and fallback priority for Tamil Reels and 1080×1350 image posts. Optional providers remain disabled until enabled and configured with server-side API keys. BBC, Reuters, AP, Getty, Google Images, and unverified publisher photos are never auto-approved.
          </p>

          {providerStatus?.providers?.length ? (
            <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-2.5">
              {providerStatus.providers.map((p) => {
                const statusLabel = !p.enabled
                  ? 'Disabled'
                  : p.available
                  ? 'Ready'
                  : p.requires_key && !p.configured
                  ? 'Key missing'
                  : 'Unavailable';
                const statusTone =
                  statusLabel === 'Ready'
                    ? 'text-emerald-600 dark:text-emerald-400 border-emerald-200 dark:border-emerald-900/60 bg-emerald-50/70 dark:bg-emerald-950/30'
                    : statusLabel === 'Key missing'
                    ? 'text-amber-600 dark:text-amber-400 border-amber-200 dark:border-amber-900/60 bg-amber-50/70 dark:bg-amber-950/30'
                    : 'text-slate-500 border-slate-200 dark:border-[#1E325C] bg-slate-50/60 dark:bg-[#0B111E]';
                return (
                  <div
                    key={p.id}
                    className="rounded-lg border border-slate-200 dark:border-[#1E325C] p-3 space-y-1"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-semibold truncate">{p.name}</span>
                      <span className={`text-[10px] font-mono px-1.5 py-0.5 rounded border ${statusTone}`}>
                        {statusLabel}
                      </span>
                    </div>
                    <p className="text-[11px] text-slate-500 leading-snug">{p.license_summary}</p>
                    {p.requires_key && !p.configured && p.required_env.length > 0 && (
                      <p className="text-[10px] font-mono text-amber-600 dark:text-amber-400">
                        Set {p.required_env.join(' & ')} on backend
                      </p>
                    )}
                  </div>
                );
              })}
            </div>
          ) : null}

          <div className="space-y-3">
            <label className="flex items-start justify-between gap-4 p-3.5 rounded-xl border border-slate-200 dark:border-[#1E325C] cursor-pointer">
              <div className="space-y-0.5">
                <div className="text-sm font-semibold">Auto-discover licensed news visuals</div>
                <p className="text-xs text-slate-500">
                  Run automatic multi-source licensed discovery during news collection and rolling cycle prep.
                </p>
              </div>
              <input
                type="checkbox"
                name="auto_discover_licensed_images"
                disabled={updatingImagePolicy}
                checked={activeWorkspace.autoDiscoverLicensedImages ?? true}
                onChange={(e) =>
                  void applyLicensedImagePolicy({ auto_discover_licensed_images: e.target.checked })
                }
                className="mt-1 h-4 w-4 accent-[#1259E8]"
              />
            </label>

            <label className="flex items-start justify-between gap-4 p-3.5 rounded-xl border border-slate-200 dark:border-[#1E325C] cursor-pointer">
              <div className="space-y-0.5">
                <div className="text-sm font-semibold">Auto-approve verified CC0, public domain &amp; CC BY images</div>
                <p className="text-xs text-slate-500">
                  Opt-in only. Automatically approves verified open-license visuals with license URL, photographer attribution, relevance, and current-event checks.
                </p>
              </div>
              <input
                type="checkbox"
                name="auto_approve_verified_cc_images"
                disabled={updatingImagePolicy}
                checked={Boolean(activeWorkspace.autoApproveVerifiedCcImages)}
                onChange={(e) => {
                  if (e.target.checked) {
                    setConfirmAutoCcOpen(true);
                  } else {
                    void applyLicensedImagePolicy({ auto_approve_verified_cc_images: false }, false);
                  }
                }}
                className="mt-1 h-4 w-4 accent-[#1259E8]"
              />
            </label>

            <div className="grid sm:grid-cols-2 gap-3 pt-1">
              <label className="flex items-start justify-between gap-3 p-3.5 rounded-xl border border-slate-200 dark:border-[#1E325C] cursor-pointer">
                <div className="space-y-0.5">
                  <div className="text-sm font-semibold">Enable Wikimedia Commons</div>
                  <p className="text-xs text-slate-500">Free CC0, Public Domain &amp; CC BY photos (default ON).</p>
                </div>
                <input
                  type="checkbox"
                  name="enable_wikimedia_commons"
                  disabled={updatingImagePolicy}
                  checked={activeWorkspace.enableWikimediaCommons ?? true}
                  onChange={(e) =>
                    void applyLicensedImagePolicy({ enable_wikimedia_commons: e.target.checked })
                  }
                  className="mt-1 h-4 w-4 accent-[#1259E8]"
                />
              </label>

              <label className="flex items-start justify-between gap-3 p-3.5 rounded-xl border border-slate-200 dark:border-[#1E325C] cursor-pointer">
                <div className="space-y-0.5">
                  <div className="text-sm font-semibold">Enable Pexels</div>
                  <p className="text-xs text-slate-500">Illustrative photos &amp; portrait video (requires PEXELS_API_KEY).</p>
                </div>
                <input
                  type="checkbox"
                  name="enable_pexels"
                  disabled={updatingImagePolicy}
                  checked={Boolean(activeWorkspace.enablePexels)}
                  onChange={(e) => void applyLicensedImagePolicy({ enable_pexels: e.target.checked })}
                  className="mt-1 h-4 w-4 accent-[#1259E8]"
                />
              </label>

              <label className="flex items-start justify-between gap-3 p-3.5 rounded-xl border border-slate-200 dark:border-[#1E325C] cursor-pointer">
                <div className="space-y-0.5">
                  <div className="text-sm font-semibold">Enable Unsplash</div>
                  <p className="text-xs text-slate-500">Hotlinked illustrative photos with UTM attribution (requires UNSPLASH_ACCESS_KEY).</p>
                </div>
                <input
                  type="checkbox"
                  name="enable_unsplash"
                  disabled={updatingImagePolicy}
                  checked={Boolean(activeWorkspace.enableUnsplash)}
                  onChange={(e) => void applyLicensedImagePolicy({ enable_unsplash: e.target.checked })}
                  className="mt-1 h-4 w-4 accent-[#1259E8]"
                />
              </label>

              <label className="flex items-start justify-between gap-3 p-3.5 rounded-xl border border-slate-200 dark:border-[#1E325C] cursor-pointer">
                <div className="space-y-0.5">
                  <div className="text-sm font-semibold">Enable public-domain specialist collections</div>
                  <p className="text-xs text-slate-500">NASA Image Library for space/astronomy news only (logos &amp; 3rd-party © filtered).</p>
                </div>
                <input
                  type="checkbox"
                  name="enable_nasa_media"
                  disabled={updatingImagePolicy}
                  checked={Boolean(activeWorkspace.enableNasaMedia)}
                  onChange={(e) => void applyLicensedImagePolicy({ enable_nasa_media: e.target.checked })}
                  className="mt-1 h-4 w-4 accent-[#1259E8]"
                />
              </label>

              <label className="flex items-start justify-between gap-3 p-3.5 rounded-xl border border-slate-200 dark:border-[#1E325C] cursor-pointer">
                <div className="space-y-0.5">
                  <div className="text-sm font-semibold">Enable illustrative stock photo fallback</div>
                  <p className="text-xs text-slate-500">Labeled clearly in Tamil (&ldquo;விளக்கப் படம்&rdquo;) when actual photos are unavailable.</p>
                </div>
                <input
                  type="checkbox"
                  name="enable_illustrative_photo_fallback"
                  disabled={updatingImagePolicy}
                  checked={Boolean(activeWorkspace.enableIllustrativePhotoFallback)}
                  onChange={(e) =>
                    void applyLicensedImagePolicy({ enable_illustrative_photo_fallback: e.target.checked })
                  }
                  className="mt-1 h-4 w-4 accent-[#1259E8]"
                />
              </label>

              <label className="flex items-start justify-between gap-3 p-3.5 rounded-xl border border-slate-200 dark:border-[#1E325C] cursor-pointer">
                <div className="space-y-0.5">
                  <div className="text-sm font-semibold">Enable licensed stock footage fallback</div>
                  <p className="text-xs text-slate-500">Portrait HD MP4 clips from Pexels (audio stripped, labeled &ldquo;விளக்கக் காட்சி&rdquo;).</p>
                </div>
                <input
                  type="checkbox"
                  name="enable_stock_video_fallback"
                  disabled={updatingImagePolicy}
                  checked={Boolean(activeWorkspace.enableStockVideoFallback)}
                  onChange={(e) =>
                    void applyLicensedImagePolicy({ enable_stock_video_fallback: e.target.checked })
                  }
                  className="mt-1 h-4 w-4 accent-[#1259E8]"
                />
              </label>

              <label className="flex items-start justify-between gap-3 p-3.5 rounded-xl border border-slate-200 dark:border-[#1E325C] cursor-pointer">
                <div className="space-y-0.5">
                  <div className="text-sm font-semibold">Enable AI illustration fallback</div>
                  <p className="text-xs text-slate-500">Original concept art labeled &ldquo;AI விளக்கப் படம்&rdquo; (requires Gemini &amp; Cloudinary).</p>
                </div>
                <input
                  type="checkbox"
                  name="enable_ai_illustration_fallback"
                  disabled={updatingImagePolicy}
                  checked={Boolean(activeWorkspace.enableAiIllustrationFallback)}
                  onChange={(e) =>
                    void applyLicensedImagePolicy({ enable_ai_illustration_fallback: e.target.checked })
                  }
                  className="mt-1 h-4 w-4 accent-[#1259E8]"
                />
              </label>

              <label className="flex items-start justify-between gap-3 p-3.5 rounded-xl border border-slate-200 dark:border-[#1E325C] cursor-pointer">
                <div className="space-y-0.5">
                  <div className="text-sm font-semibold">Enable text-only graphics fallback</div>
                  <p className="text-xs text-slate-500">Off by default. Only turn on to allow plain text-only Reels when no visual exists.</p>
                </div>
                <input
                  type="checkbox"
                  name="enable_text_only_fallback"
                  disabled={updatingImagePolicy}
                  checked={Boolean(activeWorkspace.enableTextOnlyFallback)}
                  onChange={(e) => {
                    if (e.target.checked) {
                      setConfirmTextOnlyFallbackOpen(true);
                    } else {
                      void applyLicensedImagePolicy({ enable_text_only_fallback: false }, false);
                    }
                  }}
                  className="mt-1 h-4 w-4 accent-[#1259E8]"
                />
              </label>
            </div>
          </div>
        </div>
      )}

      {/* Default Automation Voice */}
      {activeWorkspace && (
        <div className="rounded-xl border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] p-6 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="font-display font-semibold text-base">Default Automation Voice</h2>
            <span className="text-xs font-mono text-slate-500">
              {getVoiceLabelById(availableVoices, activeWorkspace.defaultAutomationVoiceId)}
            </span>
          </div>
          <p className="text-xs text-slate-500">
            Sets the default narration voice for future automated Reels in this workspace. Existing Reels and manual per-video voice selections in Video Studio remain independent.
          </p>
          <div className="flex flex-col sm:flex-row sm:items-end gap-3">
            <label className="flex-1 space-y-1">
              <span className="block text-xs font-medium text-slate-600 dark:text-slate-300">
                Default Automation Voice
              </span>
              <select
                name="default_automation_voice_id"
                aria-label="Default Automation Voice"
                value={defaultVoiceId}
                disabled={savingVoice || !canManageWorkspacePolicy}
                onChange={(e) => setDefaultVoiceId(e.target.value)}
                className="w-full rounded-lg border border-slate-300 dark:border-[#1E325C] bg-white dark:bg-[#081225] px-3 py-2 text-sm disabled:opacity-60"
              >
                <option value="">Use language default (Pallavi — Tamil Female)</option>
                {[...availableVoices]
                  .sort((a, b) => {
                    if (a.language === 'ta' && b.language !== 'ta') return -1;
                    if (b.language === 'ta' && a.language !== 'ta') return 1;
                    return a.name.localeCompare(b.name);
                  })
                  .map((v) => (
                    <option key={v.voice_id} value={v.voice_id}>
                      [{v.language.toUpperCase()}] {v.name} ({v.voice_id})
                    </option>
                  ))}
              </select>
            </label>
            <button
              type="button"
              disabled={savingVoice || !canManageWorkspacePolicy}
              onClick={() => void handleSaveDefaultAutomationVoice()}
              className="inline-flex items-center justify-center gap-1.5 px-4 py-2 rounded-lg bg-[#1259E8] text-white text-xs font-semibold hover:bg-[#0F49BD] disabled:opacity-60"
            >
              <Save className="w-3.5 h-3.5" />
              <span>{savingVoice ? 'Saving…' : 'Save default voice'}</span>
            </button>
          </div>
          {!canManageWorkspacePolicy && (
            <p className="text-[11px] text-amber-600 dark:text-amber-400">
              Only workspace owners or administrators can change the default automation voice.
            </p>
          )}
        </div>
      )}

      {/* 24/7 Automated Publishing Schedule & Auto-Approval */}
      {activeWorkspace && (
        <div className="rounded-xl border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] p-6 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="font-display font-semibold text-base">24/7 Automated Publishing Schedule (IST)</h2>
            <span className="text-xs font-mono text-slate-500">
              {scheduleMode === 'rolling_24_7'
                ? `Asia/Kolkata · ${previewCycles.length} Reels + ${previewCycles.length * 2} Images = ${previewCycles.length * 3} posts/day`
                : 'Asia/Kolkata · 5 morning + 5 evening'}
            </span>
          </div>
          <p className="text-xs text-slate-500">
            In Rolling 24/7 mode, news collects every cycle to prepare 3 distinct verified stories: 1 individual 9:16 Tamil Reel plus 2 branded Tamil image posts at your configured minute offsets. Posts never publish before their slot time and respect Instagram&apos;s live publishing quota.
          </p>

          <div className="grid sm:grid-cols-2 gap-3">
            {[
              {
                key: 'rolling_24_7' as const,
                title: 'Rolling 24/7 (12 Reels + 24 Images)',
                desc: '1 Reel every 2h starting 00:00 IST, plus Image 1 (+5m) & Image 2 (+10m). Repeats continuously.',
              },
              {
                key: 'fixed_batches' as const,
                title: 'Fixed Batches (Legacy)',
                desc: '5 morning + 5 evening fixed Reel slots with no automatic cycle images.',
              },
            ].map((opt) => {
              const selected = scheduleMode === opt.key;
              return (
                <button
                  key={opt.key}
                  type="button"
                  disabled={updatingReelPolicy}
                  onClick={() => setScheduleMode(opt.key)}
                  className={`text-left p-3.5 rounded-xl border transition-colors ${
                    selected
                      ? 'border-[#1259E8] bg-[#1259E8]/10'
                      : 'border-slate-200 dark:border-[#1E325C] hover:border-slate-300 dark:hover:border-slate-600'
                  }`}
                >
                  <div className="text-sm font-semibold">{opt.title}</div>
                  <p className="text-xs text-slate-500 mt-1">{opt.desc}</p>
                </button>
              );
            })}
          </div>

          {scheduleMode === 'rolling_24_7' ? (
            <div className="space-y-4">
              <div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
                <label className="space-y-1">
                  <span className="text-xs font-medium text-slate-600 dark:text-slate-300">Interval (min)</span>
                  <select
                    value={cycleIntervalMinutes}
                    disabled={updatingReelPolicy}
                    onChange={(e) => setCycleIntervalMinutes(Number(e.target.value))}
                    className="w-full rounded-lg border border-slate-300 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] px-2.5 py-2 text-xs font-mono"
                  >
                    {[60, 120, 180, 240, 360].map((val) => (
                      <option key={val} value={val}>
                        Every {val}m ({Math.floor(1440 / val)}/d)
                      </option>
                    ))}
                  </select>
                </label>
                <label className="space-y-1">
                  <span className="text-xs font-medium text-slate-600 dark:text-slate-300">Start time (IST)</span>
                  <input
                    type="time"
                    value={cycleStartTimeIst}
                    disabled={updatingReelPolicy}
                    onChange={(e) => setCycleStartTimeIst(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 dark:border-[#1E325C] bg-transparent px-2.5 py-1.5 text-xs font-mono"
                  />
                </label>
                <label className="space-y-1">
                  <span className="text-xs font-medium text-slate-600 dark:text-slate-300">Image 1 offset</span>
                  <input
                    type="number"
                    min={1}
                    max={55}
                    value={imageOffset1}
                    disabled={updatingReelPolicy}
                    onChange={(e) => setImageOffset1(Number(e.target.value))}
                    className="w-full rounded-lg border border-slate-300 dark:border-[#1E325C] bg-transparent px-2.5 py-1.5 text-xs font-mono"
                  />
                </label>
                <label className="space-y-1">
                  <span className="text-xs font-medium text-slate-600 dark:text-slate-300">Image 2 offset</span>
                  <input
                    type="number"
                    min={2}
                    max={58}
                    value={imageOffset2}
                    disabled={updatingReelPolicy}
                    onChange={(e) => setImageOffset2(Number(e.target.value))}
                    className="w-full rounded-lg border border-slate-300 dark:border-[#1E325C] bg-transparent px-2.5 py-1.5 text-xs font-mono"
                  />
                </label>
                <label className="space-y-1">
                  <span className="text-xs font-medium text-slate-600 dark:text-slate-300">Max catch-up</span>
                  <select
                    value={maxMissedCycles}
                    disabled={updatingReelPolicy}
                    onChange={(e) => setMaxMissedCycles(Number(e.target.value))}
                    className="w-full rounded-lg border border-slate-300 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] px-2.5 py-2 text-xs font-mono"
                  >
                    <option value={1}>1 cycle / tick</option>
                    <option value={2}>2 cycles / tick</option>
                  </select>
                </label>
              </div>

              <div className="rounded-lg border border-slate-200 dark:border-[#1E325C] bg-slate-50/60 dark:bg-white/[0.02] p-3">
                <div className="text-[11px] font-medium text-slate-500 mb-2">
                  Cycle schedule preview (IST) — R: Reel · I1: Image 1 · I2: Image 2
                </div>
                <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 gap-1.5 text-[11px] font-mono">
                  {previewCycles.map((c) => (
                    <div
                      key={c.idx}
                      className="rounded border border-slate-200/80 dark:border-white/[0.06] bg-white dark:bg-[#0D1B36] px-2 py-1 text-slate-700 dark:text-slate-300"
                    >
                      {c.reel} R · {c.img1} I1 · {c.img2} I2
                    </div>
                  ))}
                </div>
              </div>
            </div>
          ) : (
            <div className="grid sm:grid-cols-2 gap-4">
              <div className="space-y-2">
                <div className="text-xs font-semibold text-slate-700 dark:text-slate-300">Morning batch (5 slots IST)</div>
                <div className="grid grid-cols-5 gap-2">
                  {morningSlots.map((val, idx) => (
                    <input
                      key={`m-${idx}`}
                      type="time"
                      value={val}
                      disabled={updatingReelPolicy}
                      onChange={(e) => {
                        const next = [...morningSlots];
                        next[idx] = e.target.value;
                        setMorningSlots(next);
                      }}
                      className="rounded-lg border border-slate-300 dark:border-[#1E325C] bg-transparent px-1.5 py-1.5 text-xs font-mono text-center"
                    />
                  ))}
                </div>
              </div>

              <div className="space-y-2">
                <div className="text-xs font-semibold text-slate-700 dark:text-slate-300">Evening batch (5 slots IST)</div>
                <div className="grid grid-cols-5 gap-2">
                  {eveningSlots.map((val, idx) => (
                    <input
                      key={`e-${idx}`}
                      type="time"
                      value={val}
                      disabled={updatingReelPolicy}
                      onChange={(e) => {
                        const next = [...eveningSlots];
                        next[idx] = e.target.value;
                        setEveningSlots(next);
                      }}
                      className="rounded-lg border border-slate-300 dark:border-[#1E325C] bg-transparent px-1.5 py-1.5 text-xs font-mono text-center"
                    />
                  ))}
                </div>
              </div>
            </div>
          )}

          <button
            type="button"
            disabled={updatingReelPolicy}
            onClick={() =>
              void applyDailyReelPolicy(
                scheduleMode === 'rolling_24_7'
                  ? {
                      schedule_mode: 'rolling_24_7',
                      cycle_interval_minutes: cycleIntervalMinutes,
                      cycle_start_time_ist: cycleStartTimeIst,
                      image_post_offset_1_minutes: imageOffset1,
                      image_post_offset_2_minutes: imageOffset2,
                      max_missed_cycles_per_tick: maxMissedCycles,
                    }
                  : {
                      schedule_mode: 'fixed_batches',
                      morning_reel_slots: morningSlots,
                      evening_reel_slots: eveningSlots,
                    }
              )
            }
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-[#1259E8] text-white text-xs font-semibold hover:bg-[#0F49BD] disabled:opacity-60"
          >
            <Save className="w-3.5 h-3.5" />
            <span>{updatingReelPolicy ? 'Saving…' : 'Save publishing schedule'}</span>
          </button>

          <div className="space-y-3 pt-2">
            <label className="flex items-start justify-between gap-4 p-3.5 rounded-xl border border-slate-200 dark:border-[#1E325C] cursor-pointer">
              <div className="space-y-0.5">
                <div className="text-sm font-semibold">Enable 24/7 automated news pipeline (36 posts/day)</div>
                <p className="text-xs text-slate-500">
                  Owner/Admin opt-in. Automatically collects news every cycle, creates 12 Reels + 24 Image slots per IST day, and enforces live Instagram quota and catch-up limits.
                </p>
              </div>
              <input
                type="checkbox"
                name="auto_24_7_enabled"
                data-testid="toggle-auto-24-7-enabled"
                disabled={updatingReelPolicy}
                checked={Boolean(activeWorkspace.auto247Enabled)}
                onChange={(e) => {
                  if (e.target.checked) {
                    setConfirm247Open(true);
                  } else {
                    void applyDailyReelPolicy({ auto_24_7_enabled: false }, false);
                  }
                }}
                className="mt-1 h-4 w-4 accent-[#1259E8]"
              />
            </label>

            <label className="flex items-start justify-between gap-4 p-3.5 rounded-xl border border-slate-200 dark:border-[#1E325C] cursor-pointer">
              <div className="space-y-0.5">
                <div className="text-sm font-semibold">Enable automated Reel pipeline (legacy batch mode)</div>
                <p className="text-xs text-slate-500">
                  Owner/Admin opt-in. Automatically creates daily IST Reel slots and queues individual Tamil Reels while respecting MAX_VIDEOS_DAILY.
                </p>
              </div>
              <input
                type="checkbox"
                disabled={updatingReelPolicy}
                checked={Boolean(activeWorkspace.autoReelPipelineEnabled)}
                onChange={(e) => {
                  if (e.target.checked) {
                    setConfirmReelPipelineOpen(true);
                  } else {
                    void applyDailyReelPolicy({ auto_reel_pipeline_enabled: false }, false);
                  }
                }}
                className="mt-1 h-4 w-4 accent-[#1259E8]"
              />
            </label>

            <label className="flex items-start justify-between gap-4 p-3.5 rounded-xl border border-slate-200 dark:border-[#1E325C] cursor-pointer">
              <div className="space-y-0.5">
                <div className="text-sm font-semibold">Auto-approve verified, rights-cleared content</div>
                <p className="text-xs text-slate-500">
                  Opt-in only. Sensitive, conflicting, unverified, or pending-rights stories are still sent to editorial review.
                </p>
              </div>
              <input
                type="checkbox"
                name="auto_approve_verified_content"
                data-testid="toggle-auto-approve-verified-content"
                disabled={updatingReelPolicy}
                checked={Boolean(activeWorkspace.autoApproveVerifiedContent)}
                onChange={(e) => {
                  if (e.target.checked) {
                    setConfirmReelAutoApproveOpen(true);
                  } else {
                    void applyDailyReelPolicy({ auto_approve_verified_content: false }, false);
                  }
                }}
                className="mt-1 h-4 w-4 accent-[#1259E8]"
              />
            </label>

            <label className="flex items-start justify-between gap-4 p-3.5 rounded-xl border border-slate-200 dark:border-[#1E325C] cursor-pointer">
              <div className="space-y-0.5">
                <div className="text-sm font-semibold">Pre-create Instagram media containers</div>
                <p className="text-xs text-slate-500">
                  Creates Reel and image containers shortly before each scheduled slot time so publishing runs precisely on schedule.
                </p>
              </div>
              <input
                type="checkbox"
                disabled={updatingReelPolicy}
                checked={activeWorkspace.autoPrepareIgContainers ?? true}
                onChange={(e) =>
                  void applyDailyReelPolicy({ auto_prepare_ig_containers: e.target.checked })
                }
                className="mt-1 h-4 w-4 accent-[#1259E8]"
              />
            </label>
          </div>
        </div>
      )}

      {/* Create additional workspace (authenticated mode only) */}
      {authStatus === 'authenticated' && (
        <div className="rounded-xl border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] p-6 space-y-3">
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
              className="flex-1 min-w-[200px] rounded-lg border border-slate-300 dark:border-[#1E325C] bg-transparent px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-[#1259E8]"
            />
            <button
              type="submit"
              disabled={creatingWorkspace || !newWorkspaceName.trim()}
              className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-[#1259E8] text-white text-xs font-semibold hover:bg-[#0F49BD] disabled:opacity-60"
            >
              <Plus className="w-3.5 h-3.5" />
              <span>{creatingWorkspace ? 'Creating…' : 'Create workspace'}</span>
            </button>
          </form>
        </div>
      )}

      {/* Configured daily quotas */}
      <div className="rounded-xl border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] p-6 space-y-3 text-sm">
        <h2 className="font-display font-semibold text-base">Daily publishing &amp; render limits</h2>
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-4 text-xs pt-2">
          <div>
            <p className="text-slate-500">Max articles collected</p>
            <p className="font-mono font-semibold text-base tabular-nums mt-0.5">120 / day</p>
          </div>
          <div>
            <p className="text-slate-500">Max video renders</p>
            <p className="font-mono font-semibold text-base tabular-nums mt-0.5">12 / day</p>
          </div>
          <div>
            <p className="text-slate-500">Max image renders</p>
            <p className="font-mono font-semibold text-base tabular-nums mt-0.5">24 / day</p>
          </div>
          <div>
            <p className="text-slate-500">Max total IG posts</p>
            <p className="font-mono font-semibold text-base tabular-nums mt-0.5">36 / day</p>
          </div>
        </div>
      </div>

      {/* Integration Status */}
      <div className="rounded-xl border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] p-6 space-y-2 text-xs">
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
          <div className="max-w-md w-full rounded-xl border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] p-6 space-y-4">
            <h3 className="font-display font-bold text-lg">Confirm Fully Automatic Mode</h3>
            <p className="text-sm text-slate-600 dark:text-slate-400">
              When enabled, verified non-sensitive stories that meet your source rules will be published automatically to connected Instagram accounts without waiting for manual click approval. Sensitive or disputed topics remain blocked.
            </p>
            <div className="flex items-center justify-end gap-3 pt-2">
              <button
                onClick={() => setConfirmAutoOpen(false)}
                className="px-4 py-2 rounded-lg border border-slate-300 dark:border-[#1E325C] text-xs font-medium"
              >
                Cancel
              </button>
              <button
                disabled={updatingMode}
                onClick={() => {
                  setConfirmAutoOpen(false);
                  void applyModeChange('automatic', true);
                }}
                className="px-4 py-2 rounded-lg bg-[#1259E8] text-white text-xs font-semibold disabled:opacity-60"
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
          <div className="max-w-md w-full rounded-xl border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] p-6 space-y-4">
            <h3 className="font-display font-bold text-lg">Confirm Verified License Auto-Approval</h3>
            <p className="text-sm text-slate-600 dark:text-slate-400">
              Only Wikimedia Commons photographs with individually verified CC0, public domain, or CC BY license metadata, valid license URLs, attribution, relevance, and current-event checks will be auto-approved. BBC, Reuters, AP, Google Images, ShareAlike (SA), NC/ND, and historical photos remain blocked or pending manual review.
            </p>
            <div className="flex items-center justify-end gap-3 pt-2">
              <button
                onClick={() => setConfirmAutoCcOpen(false)}
                className="px-4 py-2 rounded-lg border border-slate-300 dark:border-[#1E325C] text-xs font-medium"
              >
                Cancel
              </button>
              <button
                disabled={updatingImagePolicy}
                onClick={() => {
                  setConfirmAutoCcOpen(false);
                  void applyLicensedImagePolicy({ auto_approve_verified_cc_images: true }, true);
                }}
                className="px-4 py-2 rounded-lg bg-[#1259E8] text-white text-xs font-semibold disabled:opacity-60"
              >
                Enable verified auto-approval
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Confirmation Dialog for 24/7 Automated Pipeline */}
      {confirm247Open && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4">
          <div className="max-w-md w-full rounded-xl border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] p-6 space-y-4">
            <h3 className="font-display font-bold text-lg">Confirm 24/7 Automated Pipeline</h3>
            <p className="text-sm text-slate-600 dark:text-slate-400">
              This enables continuous 24/7 news collection and publishing (up to 12 Reels + 24 Image posts = 36 posts per IST day). Posts never publish early, missed cycles are burst-capped, Instagram&apos;s live quota is checked before publishing, and backend DRY_RUN/live-publish gates still apply.
            </p>
            <div className="flex items-center justify-end gap-3 pt-2">
              <button
                onClick={() => setConfirm247Open(false)}
                className="px-4 py-2 rounded-lg border border-slate-300 dark:border-[#1E325C] text-xs font-medium"
              >
                Cancel
              </button>
              <button
                disabled={updatingReelPolicy}
                onClick={() => {
                  setConfirm247Open(false);
                  void applyDailyReelPolicy({ auto_24_7_enabled: true }, true);
                }}
                className="px-4 py-2 rounded-lg bg-[#1259E8] text-white text-xs font-semibold disabled:opacity-60"
              >
                Enable 24/7 pipeline
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Confirmation Dialog for Daily Reel Pipeline */}
      {confirmReelPipelineOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4">
          <div className="max-w-md w-full rounded-xl border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] p-6 space-y-4">
            <h3 className="font-display font-bold text-lg">Confirm Automated Reel Pipeline</h3>
            <p className="text-sm text-slate-600 dark:text-slate-400">
              This enables automatic creation of daily IST Reel slots and queues individual Tamil news Reels while respecting your MAX_VIDEOS_DAILY render limit and DRY_RUN protections.
            </p>
            <div className="flex items-center justify-end gap-3 pt-2">
              <button
                onClick={() => setConfirmReelPipelineOpen(false)}
                className="px-4 py-2 rounded-lg border border-slate-300 dark:border-[#1E325C] text-xs font-medium"
              >
                Cancel
              </button>
              <button
                disabled={updatingReelPolicy}
                onClick={() => {
                  setConfirmReelPipelineOpen(false);
                  void applyDailyReelPolicy({ auto_reel_pipeline_enabled: true }, true);
                }}
                className="px-4 py-2 rounded-lg bg-[#1259E8] text-white text-xs font-semibold disabled:opacity-60"
              >
                Enable Reel pipeline
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Confirmation Dialog for Auto-Approving Verified Reels */}
      {confirmReelAutoApproveOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4">
          <div className="max-w-md w-full rounded-xl border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] p-6 space-y-4">
            <h3 className="font-display font-bold text-lg">Confirm Verified Reel Auto-Approval</h3>
            <p className="text-sm text-slate-600 dark:text-slate-400">
              Only non-sensitive, verified stories with cleared image rights (or approved text-only graphics) will be auto-scheduled to their IST time slot. Sensitive, disputed, or unresolved-rights items always stay in editorial review. Live publishing still requires backend DRY_RUN=false and dual live-publish gates.
            </p>
            <div className="flex items-center justify-end gap-3 pt-2">
              <button
                onClick={() => setConfirmReelAutoApproveOpen(false)}
                className="px-4 py-2 rounded-lg border border-slate-300 dark:border-[#1E325C] text-xs font-medium"
              >
                Cancel
              </button>
              <button
                disabled={updatingReelPolicy}
                onClick={() => {
                  setConfirmReelAutoApproveOpen(false);
                  void applyDailyReelPolicy({ auto_approve_verified_content: true }, true);
                }}
                className="px-4 py-2 rounded-lg bg-[#1259E8] text-white text-xs font-semibold disabled:opacity-60"
              >
                Enable Reel auto-approval
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Confirmation Dialog for Automatic Text-Only Video Fallback */}
      {confirmTextOnlyFallbackOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4">
          <div className="max-w-md w-full rounded-xl border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] p-6 space-y-4">
            <h3 className="font-display font-bold text-lg">Confirm Automatic Text-Only Fallback</h3>
            <p className="text-sm text-slate-600 dark:text-slate-400">
              When disabled (recommended), articles with no suitable licensed photo, stock clip, or AI illustration are skipped in favor of another verified story. Enabling this allows automatic plain text-only Reels when every enabled visual provider returns no match.
            </p>
            <div className="flex items-center justify-end gap-3 pt-2">
              <button
                onClick={() => setConfirmTextOnlyFallbackOpen(false)}
                className="px-4 py-2 rounded-lg border border-slate-300 dark:border-[#1E325C] text-xs font-medium"
              >
                Cancel
              </button>
              <button
                disabled={updatingImagePolicy}
                onClick={() => {
                  setConfirmTextOnlyFallbackOpen(false);
                  void applyLicensedImagePolicy({ enable_text_only_fallback: true }, true);
                }}
                className="px-4 py-2 rounded-lg bg-[#1259E8] text-white text-xs font-semibold disabled:opacity-60"
              >
                Enable text-only fallback
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
