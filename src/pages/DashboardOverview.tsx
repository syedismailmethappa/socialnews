import { useEffect, useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import {
  AlertTriangle,
  ArrowUpRight,
  Calendar,
  CheckCircle2,
  Clock,
  Film,
  Image as ImageIcon,
  Instagram,
  Layers,
  Newspaper,
  PauseCircle,
  PlayCircle,
  RefreshCw,
  Rss,
  ShieldCheck,
  Sparkles,
  X,
} from 'lucide-react';
import { toast } from 'sonner';
import { useAppStore } from '../stores/useAppStore';
import { extractApiError, newspilotApi } from '../services/api';
import { cn, formatIstTime } from '../utils/cn';
import type { DailyReelDashboard } from '../types';

const DEMO_PIPELINE_DATA = [
  { day: 'Mon', collected: 42, verified: 18, published: 34 },
  { day: 'Tue', collected: 38, verified: 16, published: 32 },
  { day: 'Wed', collected: 51, verified: 24, published: 36 },
  { day: 'Thu', collected: 46, verified: 21, published: 35 },
  { day: 'Fri', collected: 49, verified: 22, published: 30 },
];

interface ProviderHealthEntry {
  key: string;
  label: string;
  enabled: boolean;
  configured: boolean;
  status: string;
  note?: string;
}

interface TimelineSlot {
  id: string;
  post_type?: 'reel' | 'image';
  slot_time_ist: string;
  status: string;
  reason?: string;
}

interface TooltipPayloadEntry {
  dataKey?: string;
  name?: string;
  value?: number | string;
  color?: string;
}

function EditorialChartTooltip({
  active,
  payload,
  label,
}: {
  active?: boolean;
  payload?: TooltipPayloadEntry[];
  label?: string;
}) {
  if (!active || !payload || payload.length === 0) return null;
  return (
    <div className="rounded-xl border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] px-3.5 py-2.5 shadow-lg shadow-[#081225]/10 dark:shadow-black/50">
      <p className="text-[11px] font-semibold text-slate-500 dark:text-slate-400 mb-1.5">{label}</p>
      <div className="space-y-1">
        {payload.map((entry) => (
          <div
            key={String(entry.dataKey ?? entry.name)}
            className="flex items-center justify-between gap-5 text-xs"
          >
            <span className="flex items-center gap-2 text-slate-600 dark:text-slate-300">
              <span
                className="inline-block w-2 h-2 rounded-[2px] shrink-0"
                style={{ backgroundColor: entry.color }}
              />
              {entry.name}
            </span>
            <span className="font-mono font-semibold tabular-nums text-[#081225] dark:text-[#F8FAFC]">
              {entry.value}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}

function getNextSlotCountdown(
  nextSlotTimeIst: string | undefined,
  intervalMinutes: number,
  nowMs: number
): { label: string; targetLabel: string } {
  // Compute current time in IST (UTC+05:30)
  const istOffsetMs = 330 * 60 * 1000;
  const istDate = new Date(nowMs + istOffsetMs);
  const currentSecondsOfDay =
    istDate.getUTCHours() * 3600 + istDate.getUTCMinutes() * 60 + istDate.getUTCSeconds();

  let targetSecondsOfDay: number;
  let targetLabel: string;

  if (nextSlotTimeIst && /^\d{2}:\d{2}$/.test(nextSlotTimeIst.trim())) {
    const [hh, mm] = nextSlotTimeIst.trim().split(':').map(Number);
    targetSecondsOfDay = hh * 3600 + mm * 60;
    targetLabel = `${nextSlotTimeIst.trim()} IST`;
  } else {
    const step = Math.max(30, intervalMinutes || 120) * 60;
    const nextBucket = Math.ceil((currentSecondsOfDay + 1) / step) * step;
    targetSecondsOfDay = nextBucket % 86400;
    const hh = String(Math.floor(targetSecondsOfDay / 3600)).padStart(2, '0');
    const mm = String(Math.floor((targetSecondsOfDay % 3600) / 60)).padStart(2, '0');
    targetLabel = `${hh}:${mm} IST`;
  }

  let diffSec = targetSecondsOfDay - currentSecondsOfDay;
  if (diffSec < 0) diffSec += 86400;

  const h = Math.floor(diffSec / 3600);
  const m = Math.floor((diffSec % 3600) / 60);
  const s = diffSec % 60;
  const label = `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
  return { label, targetLabel };
}

function normalizeProviderHealth(payload: unknown): ProviderHealthEntry[] {
  if (!payload || typeof payload !== 'object') return [];
  const data = payload as Record<string, unknown>;
  const rawList = Array.isArray(data.providers)
    ? data.providers
    : Array.isArray(payload)
    ? payload
    : [];

  if (rawList.length > 0) {
    return rawList.map((item, idx) => {
      const p = (item || {}) as Record<string, unknown>;
      const enabled = Boolean(p.enabled ?? p.is_enabled ?? false);
      const configured = Boolean(p.configured ?? p.is_configured ?? p.available ?? enabled);
      const key = String(p.key ?? p.name ?? `provider-${idx}`);
      return {
        key,
        label: String(p.label ?? p.display_name ?? p.name ?? key),
        enabled,
        configured,
        status: String(
          p.status ?? (enabled ? (configured ? 'Active' : 'Missing key') : 'Disabled')
        ),
        note: typeof p.note === 'string' ? p.note : typeof p.reason === 'string' ? p.reason : undefined,
      };
    });
  }

  // Handle keyed dictionary response shapes cleanly
  const mapEntries: Array<[string, string]> = [
    ['wikimedia_commons', 'Wikimedia Commons'],
    ['pexels', 'Pexels'],
    ['unsplash', 'Unsplash'],
    ['nasa', 'NASA Public Media'],
    ['nasa_media', 'NASA Public Media'],
    ['workspace_library', 'Workspace Library'],
  ];
  const out: ProviderHealthEntry[] = [];
  for (const [k, label] of mapEntries) {
    const val = data[k];
    if (val && typeof val === 'object') {
      const o = val as Record<string, unknown>;
      const enabled = Boolean(o.enabled ?? false);
      const configured = Boolean(o.configured ?? o.available ?? enabled);
      out.push({
        key: k,
        label,
        enabled,
        configured,
        status: String(
          o.status ?? (enabled ? (configured ? 'Ready' : 'Key required') : 'Disabled')
        ),
        note: typeof o.note === 'string' ? o.note : undefined,
      });
    }
  }
  return out;
}

export function DashboardOverview() {
  const {
    articles,
    sources,
    scheduledPosts,
    videoProjects,
    scheduleSlots,
    instagramAccounts,
    workspaces,
    activeWorkspaceId,
    backendConnected,
    isDemoMode,
    authStatus,
    toggleAutomationPaused,
    setDailyReelPolicy,
    hydrateWorkspaceData,
  } = useAppStore();
  const navigate = useNavigate();

  const [reelDashboard, setReelDashboard] = useState<DailyReelDashboard | null>(null);
  const [loadingReelDash, setLoadingReelDash] = useState(false);
  const [providerHealth, setProviderHealth] = useState<ProviderHealthEntry[]>([]);
  const [slotFilter, setSlotFilter] = useState<'all' | 'reel' | 'image' | 'attention'>('all');
  const [selectedSlot, setSelectedSlot] = useState<TimelineSlot | null>(null);
  const [updatingInterval, setUpdatingInterval] = useState(false);
  const [nowMs, setNowMs] = useState(() => Date.now());

  const activeWorkspace = workspaces.find((w) => w.id === activeWorkspaceId) ?? workspaces[0];

  // Live 1-second IST countdown clock
  useEffect(() => {
    const timer = window.setInterval(() => setNowMs(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);

  useEffect(() => {
    if (authStatus !== 'authenticated' || !activeWorkspace || isDemoMode) {
      setReelDashboard(null);
      setProviderHealth([]);
      return;
    }
    let cancelled = false;
    setLoadingReelDash(true);
    newspilotApi.publishing
      .dailyDashboard()
      .then((resp) => {
        if (!cancelled && resp.data) {
          setReelDashboard(resp.data as DailyReelDashboard);
        }
      })
      .catch(() => {
        if (!cancelled) setReelDashboard(null);
      })
      .finally(() => {
        if (!cancelled) setLoadingReelDash(false);
      });

    newspilotApi.workspaces
      .mediaProviderStatus(activeWorkspace.id)
      .then((resp) => {
        if (!cancelled) {
          setProviderHealth(normalizeProviderHealth(resp.data));
        }
      })
      .catch(() => {
        if (!cancelled) setProviderHealth([]);
      });

    return () => {
      cancelled = true;
    };
  }, [authStatus, activeWorkspace?.id, isDemoMode]);

  const verifiedCount = articles.filter(
    (a) => a.verificationStatus === 'multiple_sources' || a.verificationStatus === 'approved'
  ).length;
  const publishedCount = scheduledPosts.filter((p) => p.status === 'published').length;
  const failedCount = scheduledPosts.filter((p) => p.status === 'failed').length;
  const activeSources = sources.filter((s) => s.enabled).length;

  const countdown = getNextSlotCountdown(
    reelDashboard?.next_slot_time_ist,
    activeWorkspace?.cycleIntervalMinutes || reelDashboard?.cycle_interval_minutes || 120,
    nowMs
  );

  const timelineSlots: TimelineSlot[] = useMemo(() => {
    if (reelDashboard?.slots && reelDashboard.slots.length > 0) {
      return reelDashboard.slots as TimelineSlot[];
    }
    if (!activeWorkspace) return [];
    const interval = activeWorkspace.cycleIntervalMinutes || 120;
    const o1 = activeWorkspace.imagePostOffset1Minutes ?? 5;
    const o2 = activeWorkspace.imagePostOffset2Minutes ?? 10;
    return Array.from({ length: 12 }, (_, c) => {
      const baseMin = c * interval;
      const fmt = (m: number) => {
        const w = ((m % 1440) + 1440) % 1440;
        return `${String(Math.floor(w / 60)).padStart(2, '0')}:${String(w % 60).padStart(2, '0')}`;
      };
      return [
        { id: `c-${c}-r`, post_type: 'reel' as const, slot_time_ist: fmt(baseMin), status: 'pending', reason: '' },
        { id: `c-${c}-i1`, post_type: 'image' as const, slot_time_ist: fmt(baseMin + o1), status: 'pending', reason: '' },
        { id: `c-${c}-i2`, post_type: 'image' as const, slot_time_ist: fmt(baseMin + o2), status: 'pending', reason: '' },
      ];
    }).flat();
  }, [reelDashboard?.slots, activeWorkspace]);

  const skippedOrFailedSlots = useMemo(
    () => timelineSlots.filter((s) => s.status === 'skipped' || s.status === 'failed' || s.status === 'awaiting_review'),
    [timelineSlots]
  );

  const filteredSlots = timelineSlots.filter((s) => {
    if (slotFilter === 'all') return true;
    if (slotFilter === 'attention') {
      return s.status === 'skipped' || s.status === 'failed' || s.status === 'awaiting_review';
    }
    return (s.post_type || 'reel') === slotFilter;
  });

  const reelsPublished = reelDashboard?.reels_published ?? 0;
  const reelsTarget = reelDashboard?.daily_reel_target ?? 12;
  const imagesPublished = reelDashboard?.images_published ?? 0;
  const imagesTarget = reelDashboard?.daily_image_target ?? 24;

  const recentArticles = articles.slice(0, 6);

  const fallbackProviderSummary: ProviderHealthEntry[] = activeWorkspace
    ? [
        {
          key: 'wikimedia_commons',
          label: 'Wikimedia Commons',
          enabled: activeWorkspace.enableWikimediaCommons !== false,
          configured: true,
          status: activeWorkspace.enableWikimediaCommons === false ? 'Disabled' : 'Ready',
        },
        {
          key: 'pexels',
          label: 'Pexels Stock',
          enabled: Boolean(activeWorkspace.enablePexels),
          configured: Boolean(activeWorkspace.enablePexels),
          status: activeWorkspace.enablePexels ? 'Enabled' : 'Disabled',
        },
        {
          key: 'unsplash',
          label: 'Unsplash',
          enabled: Boolean(activeWorkspace.enableUnsplash),
          configured: Boolean(activeWorkspace.enableUnsplash),
          status: activeWorkspace.enableUnsplash ? 'Enabled' : 'Disabled',
        },
        {
          key: 'nasa_media',
          label: 'NASA Public Media',
          enabled: Boolean(activeWorkspace.enableNasaMedia),
          configured: Boolean(activeWorkspace.enableNasaMedia),
          status: activeWorkspace.enableNasaMedia ? 'Space news only' : 'Disabled',
        },
      ]
    : [];

  const displayProviders = providerHealth.length > 0 ? providerHealth : fallbackProviderSummary;

  const liveChartData = [
    {
      day: 'Today',
      collected: articles.length,
      verified: verifiedCount,
      published: reelDashboard?.total_published ?? publishedCount,
    },
  ];
  const chartData = isDemoMode ? DEMO_PIPELINE_DATA : liveChartData;

  const notifyAction = async (action: string) => {
    if (isDemoMode) {
      toast.info(`${action} is disabled in Demo Mode. Sign in to run real pipelines.`);
      return;
    }
    if (!backendConnected || !activeWorkspace) {
      toast.error(`${action} requires a connected Django backend and workspace.`);
      return;
    }
    try {
      const resp = await newspilotApi.news.collect(activeWorkspace.id);
      const totals = resp.data?.totals as { collected?: number; errors?: number } | undefined;
      await hydrateWorkspaceData(activeWorkspace.id);
      toast.success(
        `${action} completed — collected ${totals?.collected ?? 0} articles${totals?.errors ? ` (${totals.errors} errors)` : ''}.`
      );
    } catch (err) {
      toast.error(extractApiError(err, `Failed to run ${action.toLowerCase()}.`).message);
    }
  };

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
        toast.error(extractApiError(err, 'Could not update pause state.').message);
        return;
      }
    }
    toggleAutomationPaused();
    setReelDashboard((prev) =>
      prev ? { ...prev, automation_paused: !activeWorkspace.automationPaused } : prev
    );
    toast.success(activeWorkspace.automationPaused ? 'Automation resumed.' : 'Automation paused.');
  };

  return (
    <div className="space-y-6">
      {/* Newsroom Broadcast Header & Live Countdown */}
      <section className="rounded-2xl border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] p-5 sm:p-6">
        <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-5">
          <div className="space-y-1.5 min-w-0">
            <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1 text-xs font-medium">
              <span
                className={cn(
                  'font-semibold uppercase tracking-[0.08em]',
                  activeWorkspace?.automationPaused
                    ? 'text-[#F01832] dark:text-[#FF5B6E]'
                    : 'text-emerald-700 dark:text-emerald-400'
                )}
              >
                {activeWorkspace?.automationPaused ? 'Broadcast Paused' : '24/7 Live Automation'}
              </span>
              <span aria-hidden="true" className="text-slate-300 dark:text-slate-600">·</span>
              <span className="text-slate-500 dark:text-slate-400">
                {reelDashboard?.slot_date_ist ? `${reelDashboard.slot_date_ist} IST` : 'Asia/Kolkata'}
              </span>
              <span aria-hidden="true" className="text-slate-300 dark:text-slate-600">·</span>
              <span className="font-mono text-slate-600 dark:text-slate-300 tabular-nums">
                12 Reels + 24 Images / day
              </span>
            </div>
            <h1 className="font-display text-2xl sm:text-[26px] font-extrabold tracking-[-0.03em] text-[#081225] dark:text-[#F8FAFC]">
              Newsroom Command Center
            </h1>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              {isDemoMode
                ? 'Isolated preview workspace — connect Django backend for live publishing metrics.'
                : activeWorkspace
                ? `${activeWorkspace.name} · ${activeWorkspace.automationMode} mode`
                : 'Select a workspace to monitor publishing slots.'}
            </p>
          </div>

          <div className="flex flex-col sm:flex-row sm:items-center gap-3 shrink-0">
            {/* Next Slot Countdown */}
            <div className="rounded-xl border border-slate-200 dark:border-[#1E325C] bg-[#F8FAFC] dark:bg-[#081225] px-4 py-2.5 flex items-center gap-3.5">
              <Clock className="w-4 h-4 text-[#1259E8] dark:text-[#60A5FA] shrink-0" />
              <div className="min-w-0">
                <p className="text-[10px] font-semibold uppercase tracking-[0.08em] text-slate-500 dark:text-slate-400">
                  Next slot ({countdown.targetLabel})
                </p>
                <p className="font-mono text-lg font-bold leading-tight tabular-nums text-[#081225] dark:text-[#F8FAFC]">
                  {countdown.label}
                </p>
              </div>
            </div>

            {/* Action buttons */}
            <div className="flex flex-wrap items-center gap-2">
              <button
                onClick={() => void notifyAction('News collection')}
                className="min-h-[42px] inline-flex items-center gap-2 px-4 rounded-xl bg-[#1259E8] hover:bg-[#0F49BD] text-white text-xs font-semibold transition-colors whitespace-nowrap"
              >
                <RefreshCw className="w-3.5 h-3.5" />
                <span>Collect news</span>
              </button>
              <button
                onClick={() => navigate('/app/templates')}
                className="min-h-[42px] inline-flex items-center gap-1.5 px-3.5 rounded-xl border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#081225] text-slate-700 dark:text-slate-200 text-xs font-semibold hover:bg-slate-50 dark:hover:bg-[#132548] transition-colors whitespace-nowrap"
              >
                <Layers className="w-3.5 h-3.5 text-slate-400" />
                <span>Templates</span>
              </button>
              {activeWorkspace && (
                <button
                  onClick={() => void handlePauseToggle()}
                  className={cn(
                    'min-h-[42px] inline-flex items-center gap-1.5 px-3.5 rounded-xl border text-xs font-semibold transition-colors whitespace-nowrap',
                    activeWorkspace.automationPaused
                      ? 'border-emerald-500/40 bg-emerald-600 text-white hover:bg-emerald-700'
                      : 'border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#081225] text-[#F01832] dark:text-[#FF5B6E] hover:bg-[#F01832]/[0.06] dark:hover:bg-[#F01832]/15'
                  )}
                >
                  {activeWorkspace.automationPaused ? (
                    <PlayCircle className="w-3.5 h-3.5" />
                  ) : (
                    <PauseCircle className="w-3.5 h-3.5" />
                  )}
                  <span>{activeWorkspace.automationPaused ? 'Resume' : 'Pause'}</span>
                </button>
              )}
            </div>
          </div>
        </div>
      </section>

      {/* Primary Broadcast KPI Strip */}
      <section className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-6 gap-3.5">
        {[
          {
            label: 'Reels published',
            value: `${reelsPublished}/${reelsTarget}`,
            sub: `${reelDashboard?.reels_rendering ?? 0} rendering · ${reelDashboard?.reels_ready ?? 0} ready`,
            icon: Film,
            accent: 'text-[#1259E8] dark:text-[#60A5FA]',
          },
          {
            label: 'Images published',
            value: `${imagesPublished}/${imagesTarget}`,
            sub: '1080×1350 Tamil graphics',
            icon: ImageIcon,
            accent: 'text-[#1259E8] dark:text-[#60A5FA]',
          },
          {
            label: 'Collected stories',
            value: String(articles.length),
            sub: `${activeSources} active RSS feeds`,
            icon: Newspaper,
            accent: 'text-slate-500 dark:text-slate-400',
          },
          {
            label: 'Verified stories',
            value: String(verifiedCount),
            sub: 'Cleared for studio',
            icon: CheckCircle2,
            accent: 'text-emerald-600 dark:text-emerald-400',
          },
          {
            label: 'Skipped / Blocked',
            value: String(skippedOrFailedSlots.length || reelDashboard?.blocked_slots || 0),
            sub: `${failedCount || reelDashboard?.failed_slots || 0} failed publish`,
            icon: AlertTriangle,
            accent: skippedOrFailedSlots.length > 0 ? 'text-[#F01832] dark:text-[#FF5B6E]' : 'text-slate-400',
          },
          {
            label: 'Video projects',
            value: String(videoProjects.length),
            sub: '9:16 30fps vertical Reels',
            icon: Sparkles,
            accent: 'text-slate-500 dark:text-slate-400',
          },
        ].map((item) => {
          const Icon = item.icon;
          return (
            <div
              key={item.label}
              className="rounded-2xl border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] p-4 flex flex-col justify-between"
            >
              <div className="flex items-start justify-between gap-2">
                <p className="text-[12px] font-medium text-slate-500 dark:text-slate-400 leading-snug">
                  {item.label}
                </p>
                <Icon className={cn('w-4 h-4 shrink-0 mt-0.5', item.accent)} strokeWidth={1.9} />
              </div>
              <div className="mt-3.5">
                <p className="font-mono text-2xl font-bold tracking-[-0.03em] leading-none tabular-nums text-[#081225] dark:text-[#F8FAFC]">
                  {item.value}
                </p>
                <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-2 truncate">
                  {item.sub}
                </p>
              </div>
            </div>
          );
        })}
      </section>

      {/* Interactive 24-Hour Publishing Timeline + Daily Quotas */}
      {activeWorkspace && (
        <section className="rounded-2xl border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] p-5 sm:p-6 space-y-5">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <h2 className="font-display text-[15px] font-bold tracking-[-0.015em] text-[#081225] dark:text-[#F8FAFC]">
                24-Hour Publishing Timeline (IST)
              </h2>
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                {reelDashboard
                  ? `Cap remaining ${reelDashboard.daily_cap_remaining}/${reelDashboard.daily_cap_max} · Pending ${reelDashboard.pending_slots ?? reelDashboard.remaining_slots}`
                  : loadingReelDash
                  ? 'Loading today’s 36-slot IST schedule…'
                  : '1 Reel every 2h, image posts at +5m and +10m, prepared 35m before each cycle.'}
              </p>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <div className="flex items-center gap-0.5 rounded-xl border border-slate-200 dark:border-[#1E325C] bg-[#F8FAFC] dark:bg-[#081225] p-0.5 text-[11px]">
                {(
                  [
                    ['all', `All (${timelineSlots.length})`],
                    ['reel', `Reels (${timelineSlots.filter((s) => (s.post_type || 'reel') === 'reel').length})`],
                    ['image', `Images (${timelineSlots.filter((s) => s.post_type === 'image').length})`],
                    ['attention', `Attention (${skippedOrFailedSlots.length})`],
                  ] as const
                ).map(([tab, label]) => (
                  <button
                    key={tab}
                    type="button"
                    onClick={() => setSlotFilter(tab)}
                    className={cn(
                      'px-2.5 py-1.5 rounded-lg font-semibold transition-colors whitespace-nowrap',
                      slotFilter === tab
                        ? 'bg-[#1259E8] text-white'
                        : 'text-slate-500 dark:text-slate-400 hover:text-[#081225] dark:hover:text-white'
                    )}
                  >
                    {label}
                  </button>
                ))}
              </div>

              <select
                aria-label="Publishing interval"
                value={activeWorkspace.cycleIntervalMinutes || reelDashboard?.cycle_interval_minutes || 120}
                disabled={updatingInterval}
                onChange={async (e) => {
                  const nextInterval = Number(e.target.value);
                  if (authStatus === 'authenticated') {
                    setUpdatingInterval(true);
                    try {
                      await newspilotApi.workspaces.setDailyReelPolicy(activeWorkspace.id, {
                        schedule_mode: 'rolling_24_7',
                        cycle_interval_minutes: nextInterval,
                      });
                    } catch (err) {
                      toast.error(extractApiError(err, 'Failed to update interval.').message);
                      setUpdatingInterval(false);
                      return;
                    }
                    setUpdatingInterval(false);
                  }
                  setDailyReelPolicy({ scheduleMode: 'rolling_24_7', cycleIntervalMinutes: nextInterval });
                  toast.success(`Publishing interval set to every ${nextInterval} min.`);
                }}
                className="rounded-xl border border-slate-200 dark:border-[#1E325C] bg-[#F8FAFC] dark:bg-[#081225] px-2.5 py-1.5 text-[11px] font-mono text-slate-700 dark:text-slate-200"
              >
                {[60, 120, 180, 240, 360].map((m) => (
                  <option key={m} value={m}>
                    Every {m}m
                  </option>
                ))}
              </select>
            </div>
          </div>

          {/* 36-Slot Interactive Grid */}
          {filteredSlots.length === 0 ? (
            <p className="text-xs text-slate-500 dark:text-slate-400 py-6 text-center rounded-xl border border-dashed border-slate-200 dark:border-[#1E325C]">
              No publishing slots match this filter.
            </p>
          ) : (
            <div className="grid grid-cols-3 sm:grid-cols-6 lg:grid-cols-9 xl:grid-cols-12 gap-2">
              {filteredSlots.map((s) => {
                const isSelected = selectedSlot?.id === s.id;
                const isAlert = s.status === 'skipped' || s.status === 'failed' || s.status === 'awaiting_review';
                return (
                  <button
                    key={s.id}
                    type="button"
                    onClick={() => setSelectedSlot(isSelected ? null : s)}
                    className={cn(
                      'rounded-xl border px-2 py-2.5 text-center transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#1259E8]',
                      isSelected && 'ring-2 ring-[#1259E8]',
                      s.status === 'published'
                        ? 'border-emerald-500/35 bg-emerald-500/[0.08] text-emerald-900 dark:text-emerald-200'
                        : s.status === 'failed'
                        ? 'border-[#F01832]/40 bg-[#F01832]/[0.08] text-[#9E0E20] dark:text-[#FF8A98]'
                        : s.status === 'skipped' || s.status === 'awaiting_review'
                        ? 'border-amber-500/40 bg-amber-500/[0.08] text-amber-900 dark:text-amber-200'
                        : s.status === 'container_ready' || s.status === 'ready'
                        ? 'border-[#1259E8]/40 bg-[#1259E8]/[0.08] text-[#0F49BD] dark:text-[#93C5FD]'
                        : 'border-slate-200 dark:border-[#1E325C] bg-[#F8FAFC] dark:bg-[#081225] text-slate-700 dark:text-slate-300 hover:border-slate-300 dark:hover:border-[#2C4780]'
                    )}
                  >
                    <div className="flex items-center justify-center gap-1">
                      <span className="font-mono text-[11px] font-bold tabular-nums">
                        {s.slot_time_ist}
                      </span>
                      <span className="font-mono text-[9px] font-semibold uppercase opacity-75">
                        {(s.post_type || 'reel') === 'image' ? 'I' : 'R'}
                      </span>
                    </div>
                    <p className="text-[10px] capitalize truncate mt-0.5 opacity-85">
                      {s.status.replace('_', ' ')}
                    </p>
                    {isAlert && s.reason && (
                      <p className="text-[9px] truncate mt-0.5 font-medium">View reason</p>
                    )}
                  </button>
                );
              })}
            </div>
          )}

          {/* Selected Slot Inspector with Clear Skipped-Post Explanation */}
          {selectedSlot && (
            <div className="rounded-xl border border-slate-200 dark:border-[#1E325C] bg-[#F8FAFC] dark:bg-[#081225] p-4 flex items-start justify-between gap-4">
              <div className="space-y-1 min-w-0">
                <div className="flex flex-wrap items-center gap-x-2 text-xs">
                  <span className="font-mono font-bold text-[#081225] dark:text-[#F8FAFC] tabular-nums">
                    {selectedSlot.slot_time_ist} IST
                  </span>
                  <span aria-hidden="true" className="text-slate-300 dark:text-slate-600">·</span>
                  <span className="capitalize font-medium text-slate-600 dark:text-slate-300">
                    {selectedSlot.post_type === 'image' ? 'Image post (1080×1350)' : 'Reel video (1080×1920)'}
                  </span>
                  <span aria-hidden="true" className="text-slate-300 dark:text-slate-600">·</span>
                  <span className="capitalize font-semibold text-[#1259E8] dark:text-[#60A5FA]">
                    {selectedSlot.status.replace('_', ' ')}
                  </span>
                </div>
                <p className="text-xs text-slate-600 dark:text-slate-300">
                  {selectedSlot.reason
                    ? selectedSlot.reason
                    : selectedSlot.status === 'pending'
                    ? 'Awaiting scheduled content preparation (starts 35 minutes before cycle start).'
                    : selectedSlot.status === 'published'
                    ? 'Published successfully via Instagram Graph API.'
                    : 'No skip or error reason reported for this slot.'}
                </p>
              </div>
              <button
                type="button"
                onClick={() => setSelectedSlot(null)}
                aria-label="Close slot detail"
                className="p-1.5 rounded-lg text-slate-400 hover:text-[#081225] dark:hover:text-white hover:bg-slate-200/70 dark:hover:bg-[#132548]"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
          )}

          {/* Daily Quota Progress Bars */}
          <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-3 pt-1">
            {[
              {
                label: `IG 24h Quota (${reelDashboard?.quota?.ig_quota_source === 'instagram_graph_api' ? 'live' : 'est.'})`,
                used: reelDashboard?.quota?.ig_quota_used ?? reelDashboard?.total_published ?? 0,
                limit: reelDashboard?.quota?.ig_quota_limit ?? 50,
              },
              {
                label: 'Video Renders Today',
                used: reelDashboard?.quota?.videos_created_today ?? reelDashboard?.videos_created_today ?? 0,
                limit: reelDashboard?.quota?.max_videos_daily ?? reelDashboard?.max_videos_daily ?? 12,
              },
              {
                label: 'Image Renders Today',
                used: reelDashboard?.quota?.images_created_today ?? 0,
                limit: reelDashboard?.quota?.max_images_daily ?? 24,
              },
              {
                label: 'Articles Collected Today',
                used: reelDashboard?.quota?.articles_collected_today ?? reelDashboard?.news_collected ?? articles.length,
                limit: reelDashboard?.quota?.max_articles_daily ?? 120,
              },
            ].map((q) => {
              const pct = Math.min(100, Math.round((q.used / Math.max(1, q.limit)) * 100));
              return (
                <div
                  key={q.label}
                  className="rounded-xl border border-slate-100 dark:border-[#1E325C] bg-[#F8FAFC] dark:bg-[#081225] p-3.5 space-y-2"
                >
                  <div className="flex items-center justify-between gap-2 text-[11px]">
                    <span className="font-medium text-slate-600 dark:text-slate-400 truncate">
                      {q.label}
                    </span>
                    <span className="font-mono font-bold tabular-nums text-[#081225] dark:text-[#F8FAFC]">
                      {q.used}/{q.limit}
                    </span>
                  </div>
                  <div className="h-1.5 rounded-full bg-slate-200 dark:bg-[#132548] overflow-hidden">
                    <div
                      className={cn(
                        'h-full rounded-full transition-all',
                        pct >= 90 ? 'bg-[#F01832]' : pct >= 70 ? 'bg-amber-500' : 'bg-[#1259E8]'
                      )}
                      style={{ width: `${pct}%` }}
                    />
                  </div>
                </div>
              );
            })}
          </div>
        </section>
      )}

      {/* Middle Split: Recent News Feed + Editorial Throughput Chart */}
      <section className="grid lg:grid-cols-12 gap-5 items-stretch">
        <div className="lg:col-span-6 rounded-2xl border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] overflow-hidden flex flex-col">
          <div className="px-5 py-4 border-b border-slate-100 dark:border-[#1E325C] flex items-center justify-between gap-3">
            <div>
              <h2 className="font-display text-[15px] font-bold tracking-[-0.015em] text-[#081225] dark:text-[#F8FAFC]">
                Recent News Feed
              </h2>
              <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5">
                Latest collected Tamil &amp; English stories
              </p>
            </div>
            <button
              onClick={() => navigate('/app/news')}
              className="inline-flex items-center gap-1 text-xs font-semibold text-[#1259E8] dark:text-[#60A5FA] hover:underline whitespace-nowrap"
            >
              <span>Open News Desk</span>
              <ArrowUpRight className="w-3.5 h-3.5" />
            </button>
          </div>
          {recentArticles.length === 0 ? (
            <div className="py-12 px-6 text-center text-xs text-slate-500 dark:text-slate-400">
              No stories collected yet. Click <span className="font-semibold">Collect news</span> to fetch verified feeds.
            </div>
          ) : (
            <div className="divide-y divide-slate-100 dark:divide-[#1E325C]/70 flex-1">
              {recentArticles.map((art) => (
                <button
                  key={art.id}
                  type="button"
                  onClick={() => navigate('/app/news')}
                  className="w-full text-left px-5 py-3.5 hover:bg-slate-50 dark:hover:bg-[#132548]/60 transition-colors flex items-start justify-between gap-4"
                >
                  <div className="min-w-0 space-y-1">
                    <p className="text-[13px] font-semibold font-tamil text-[#081225] dark:text-[#F8FAFC] line-clamp-2">
                      {art.summaries?.ta?.headline || art.summaries?.en?.headline || art.title}
                    </p>
                    <p className="text-[11px] text-slate-500 dark:text-slate-400 truncate">
                      {art.publisher || 'Verified Source'} · {art.category} ·{' '}
                      <span
                        className={cn(
                          'capitalize font-medium',
                          art.verificationStatus === 'approved' ||
                            art.verificationStatus === 'multiple_sources'
                            ? 'text-emerald-600 dark:text-emerald-400'
                            : 'text-amber-600 dark:text-amber-400'
                        )}
                      >
                        {art.verificationStatus.replace('_', ' ')}
                      </span>
                    </p>
                  </div>
                  <span className="font-mono text-[10px] font-semibold text-slate-400 uppercase shrink-0 mt-0.5">
                    {art.language}
                  </span>
                </button>
              ))}
            </div>
          )}
        </div>

        <div className="lg:col-span-6 rounded-2xl border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] p-5 flex flex-col">
          <div className="flex flex-wrap items-start justify-between gap-3 mb-5">
            <div>
              <h2 className="font-display text-[15px] font-bold tracking-[-0.015em] text-[#081225] dark:text-[#F8FAFC]">
                {isDemoMode ? 'Editorial Throughput (Demo)' : 'Editorial Throughput'}
              </h2>
              <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5">
                {isDemoMode
                  ? 'Collected vs. verified vs. published posts across 5 days'
                  : 'Live counts stored in your active workspace'}
              </p>
            </div>
            <div className="flex items-center gap-4 text-[11px] text-slate-500 dark:text-slate-400">
              <span className="flex items-center gap-1.5">
                <span className="w-2 h-2 rounded-[2px] bg-slate-400" />
                Collected
              </span>
              <span className="flex items-center gap-1.5">
                <span className="w-2 h-2 rounded-[2px] bg-[#1259E8]" />
                Verified
              </span>
              <span className="flex items-center gap-1.5">
                <span className="w-2 h-2 rounded-[2px] bg-[#F01832]" />
                Published
              </span>
            </div>
          </div>

          <div className="h-64 w-full mt-auto">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={chartData} margin={{ top: 8, right: 4, left: -24, bottom: 0 }} barGap={4}>
                <CartesianGrid
                  strokeDasharray="3 3"
                  vertical={false}
                  stroke="rgba(148,163,184,0.18)"
                />
                <XAxis
                  dataKey="day"
                  tick={{ fontSize: 12, fill: '#94A3B8' }}
                  axisLine={false}
                  tickLine={false}
                  dy={6}
                />
                <YAxis
                  tick={{ fontSize: 11, fill: '#94A3B8' }}
                  axisLine={false}
                  tickLine={false}
                />
                <Tooltip
                  content={<EditorialChartTooltip />}
                  cursor={{ fill: 'rgba(18,89,232,0.06)', radius: 6 }}
                />
                <Bar dataKey="collected" name="Collected" fill="#64748B" radius={[4, 4, 0, 0]} maxBarSize={26} />
                <Bar dataKey="verified" name="Verified" fill="#1259E8" radius={[4, 4, 0, 0]} maxBarSize={26} />
                <Bar dataKey="published" name="Published" fill="#F01832" radius={[4, 4, 0, 0]} maxBarSize={26} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      </section>

      {/* Bottom Split: Publishing Queue + Media Provider Health & Instagram Status */}
      <section className="grid lg:grid-cols-12 gap-5">
        <div className="lg:col-span-7 rounded-2xl border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] overflow-hidden">
          <div className="px-5 py-4 border-b border-slate-100 dark:border-[#1E325C] flex items-center justify-between gap-3">
            <h2 className="font-display text-[15px] font-bold tracking-[-0.015em] text-[#081225] dark:text-[#F8FAFC]">
              Rendering &amp; Publishing Queue
            </h2>
            <button
              onClick={() => navigate('/app/calendar')}
              className="inline-flex items-center gap-1 text-xs font-semibold text-[#1259E8] dark:text-[#60A5FA] hover:underline whitespace-nowrap"
            >
              <span>Publishing Calendar</span>
              <ArrowUpRight className="w-3.5 h-3.5" />
            </button>
          </div>
          <div className="overflow-x-auto">
            {scheduledPosts.length === 0 ? (
              <div className="py-12 px-6 text-center">
                <p className="text-sm font-medium text-slate-700 dark:text-slate-300">
                  No scheduled posts yet
                </p>
                <p className="text-xs text-slate-500 dark:text-slate-400 mt-1">
                  Approved drafts scheduled from the calendar will appear here.
                </p>
              </div>
            ) : (
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-slate-100 dark:border-[#1E325C] text-left text-[11px] font-semibold uppercase tracking-[0.05em] text-slate-500 dark:text-slate-400">
                    <th className="py-3 px-5">Post</th>
                    <th className="py-3 px-4">Format</th>
                    <th className="py-3 px-4">Schedule (IST)</th>
                    <th className="py-3 px-5 text-right">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-[#1E325C]/60">
                  {scheduledPosts.slice(0, 8).map((post) => (
                    <tr
                      key={post.id}
                      className="hover:bg-slate-50 dark:hover:bg-[#132548]/50 transition-colors"
                    >
                      <td className="py-3.5 px-5">
                        <p className="text-[13px] font-semibold font-tamil text-[#081225] dark:text-[#F8FAFC]">
                          {post.title}
                        </p>
                        <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5">
                          {post.accountHandle} · {post.language.toUpperCase()}
                        </p>
                      </td>
                      <td className="py-3.5 px-4 text-xs capitalize text-slate-600 dark:text-slate-300">
                        {post.postType}
                      </td>
                      <td className="py-3.5 px-4 font-mono text-xs tabular-nums text-slate-600 dark:text-slate-300 whitespace-nowrap">
                        {formatIstTime(post.scheduledFor, activeWorkspace?.timezone || 'Asia/Kolkata')}
                      </td>
                      <td className="py-3.5 px-5 text-right text-xs font-semibold capitalize whitespace-nowrap">
                        <span
                          className={
                            post.status === 'published'
                              ? 'text-emerald-600 dark:text-emerald-400'
                              : post.status === 'failed'
                              ? 'text-[#F01832] dark:text-[#FF5B6E]'
                              : post.status === 'awaiting_review'
                              ? 'text-amber-600 dark:text-amber-400'
                              : 'text-[#1259E8] dark:text-[#60A5FA]'
                          }
                        >
                          {post.status.replace('_', ' ')}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </div>

        <div className="lg:col-span-5 space-y-5">
          {/* Media Provider Health Indicators */}
          <div className="rounded-2xl border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] p-5">
            <div className="flex items-center justify-between gap-2 mb-3.5">
              <div className="flex items-center gap-2">
                <ShieldCheck className="w-4 h-4 text-[#1259E8] dark:text-[#60A5FA]" />
                <h2 className="font-display text-[15px] font-bold tracking-[-0.015em] text-[#081225] dark:text-[#F8FAFC]">
                  Media Provider Health
                </h2>
              </div>
              <button
                onClick={() => navigate('/app/settings')}
                className="text-xs font-semibold text-[#1259E8] dark:text-[#60A5FA] hover:underline"
              >
                Configure
              </button>
            </div>
            <div className="divide-y divide-slate-100 dark:divide-[#1E325C]/70">
              {displayProviders.map((prov) => (
                <div key={prov.key} className="py-2.5 flex items-center justify-between gap-3 text-xs">
                  <div className="min-w-0">
                    <p className="font-medium text-[#081225] dark:text-[#F8FAFC] truncate">
                      {prov.label}
                    </p>
                    {prov.note && (
                      <p className="text-[10px] text-slate-500 dark:text-slate-400 truncate">
                        {prov.note}
                      </p>
                    )}
                  </div>
                  <span
                    className={cn(
                      'font-semibold whitespace-nowrap shrink-0',
                      !prov.enabled
                        ? 'text-slate-400 dark:text-slate-500'
                        : prov.configured
                        ? 'text-emerald-600 dark:text-emerald-400'
                        : 'text-amber-600 dark:text-amber-400'
                    )}
                  >
                    {prov.status}
                  </span>
                </div>
              ))}
            </div>
          </div>

          {/* Instagram & Infrastructure Status */}
          <div className="rounded-2xl border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] p-5">
            <h2 className="font-display text-[15px] font-bold tracking-[-0.015em] text-[#081225] dark:text-[#F8FAFC] mb-3.5">
              Instagram &amp; Broadcast Services
            </h2>
            <div className="divide-y divide-slate-100 dark:divide-[#1E325C]/70">
              {(() => {
                const igHealth = reelDashboard?.instagram_health;
                const primaryIg = instagramAccounts.find((a) => a.status === 'connected' && a.canPublish) || instagramAccounts[0];
                const igStatusText = isDemoMode
                  ? 'Demo preview mode'
                  : igHealth
                  ? igHealth.connected
                    ? `@${igHealth.username || 'instagram'} · Ready`
                    : igHealth.status === 'expired'
                    ? `@${igHealth.username || 'instagram'} · Token expired`
                    : 'Not connected · OAuth required'
                  : primaryIg
                  ? primaryIg.canPublish
                    ? `@${primaryIg.username} · Ready`
                    : `${primaryIg.status} · Reconnect required`
                  : backendConnected
                  ? 'Not connected · OAuth required'
                  : 'Requires OAuth / backend';

                const wh = reelDashboard?.worker_health;
                const hbAge = wh?.last_heartbeat_age_seconds;
                const hbLabel =
                  hbAge === null || hbAge === undefined
                    ? 'no heartbeat yet'
                    : hbAge < 60
                    ? `${hbAge}s ago`
                    : hbAge < 3600
                    ? `${Math.floor(hbAge / 60)}m ago`
                    : `${Math.floor(hbAge / 3600)}h ago`;
                const workerText = wh
                  ? `${wh.status} · ${wh.active_leased_jobs} active · ${hbLabel}`
                  : '1080×1920 · 30 FPS H.264';

                const schedModeLabel =
                  (reelDashboard?.schedule_mode || activeWorkspace?.scheduleMode) === 'fixed_batches'
                    ? 'Fixed batches'
                    : '24/7 rolling IST';
                const schedText = `${timelineSlots.length || scheduleSlots.length} IST slots · ${schedModeLabel}`;

                return [
                  {
                    icon: Instagram,
                    name: 'Instagram Graph API',
                    status: igStatusText,
                    to: '/app/instagram',
                  },
                  {
                    icon: Rss,
                    name: 'News RSS Feeds',
                    status: isDemoMode
                      ? `${activeSources} active (demo)`
                      : reelDashboard?.source_health
                      ? `${reelDashboard.source_health.healthy}/${reelDashboard.source_health.enabled} healthy`
                      : `${activeSources} active`,
                    to: '/app/sources',
                  },
                  {
                    icon: Calendar,
                    name: 'Scheduler & GitHub Actions',
                    status: schedText,
                    to: '/app/automation',
                  },
                  {
                    icon: Film,
                    name: 'FFmpeg Video Worker',
                    status: workerText,
                    to: '/app/videos',
                  },
                ];
              })().map((svc) => {
                const Icon = svc.icon;
                return (
                  <button
                    key={svc.name}
                    onClick={() => navigate(svc.to)}
                    className="group w-full py-2.5 flex items-center justify-between gap-3 text-left"
                  >
                    <span className="flex items-center gap-3 min-w-0">
                      <span className="w-8 h-8 rounded-lg bg-[#F8FAFC] dark:bg-[#081225] border border-slate-200 dark:border-[#1E325C] flex items-center justify-center shrink-0 text-slate-500 dark:text-slate-400 group-hover:text-[#1259E8] dark:group-hover:text-[#60A5FA] transition-colors">
                        <Icon className="w-4 h-4" strokeWidth={1.8} />
                      </span>
                      <span className="min-w-0">
                        <span className="block text-[13px] font-medium text-[#081225] dark:text-[#F8FAFC] truncate">
                          {svc.name}
                        </span>
                        <span className="block text-[11px] text-slate-500 dark:text-slate-400 truncate">
                          {svc.status}
                        </span>
                      </span>
                    </span>
                    <ArrowUpRight className="w-4 h-4 text-slate-300 dark:text-slate-600 group-hover:text-[#1259E8] dark:group-hover:text-[#60A5FA] shrink-0 transition-colors" />
                  </button>
                );
              })}
            </div>
          </div>
        </div>
      </section>

      {/* Real DB-backed System Health, Quotas & Failure Diagnostics */}
      {reelDashboard && (reelDashboard.worker_health || reelDashboard.source_health || reelDashboard.gemini_quota || reelDashboard.jobs_summary || (reelDashboard.skipped_reasons && reelDashboard.skipped_reasons.length > 0)) && (
        <section className="rounded-2xl border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="font-display text-[15px] font-bold tracking-[-0.015em] text-[#081225] dark:text-[#F8FAFC]">
              System Health &amp; Quotas
            </h2>
            {reelDashboard.next_scheduled_at_ist && (
              <span className="text-[11px] font-medium text-slate-500 dark:text-slate-400">
                Next publish: {reelDashboard.next_scheduled_at_ist}
              </span>
            )}
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-3 text-[12px]">
            {reelDashboard.worker_health && (
              <div className="rounded-xl border border-slate-200 dark:border-[#1E325C] bg-[#F8FAFC] dark:bg-[#081225] p-3.5">
                <p className="text-[11px] font-medium text-slate-500 dark:text-slate-400">Worker Health</p>
                <p
                  className={cn(
                    'mt-1 text-[14px] font-bold capitalize',
                    reelDashboard.worker_health.status === 'healthy'
                      ? 'text-emerald-600 dark:text-emerald-400'
                      : reelDashboard.worker_health.status === 'degraded'
                      ? 'text-red-600 dark:text-red-400'
                      : 'text-slate-700 dark:text-slate-200'
                  )}
                >
                  {reelDashboard.worker_health.status}
                </p>
                <p className="mt-1 text-[11px] text-slate-500 dark:text-slate-400">
                  Leased: {reelDashboard.worker_health.active_leased_jobs} · Stale: {reelDashboard.worker_health.stale_leased_jobs}
                </p>
              </div>
            )}

            {reelDashboard.gemini_quota && (
              <div className="rounded-xl border border-slate-200 dark:border-[#1E325C] bg-[#F8FAFC] dark:bg-[#081225] p-3.5">
                <p className="text-[11px] font-medium text-slate-500 dark:text-slate-400">Gemini AI Quota</p>
                <p className="mt-1 text-[14px] font-bold text-[#081225] dark:text-[#F8FAFC]">
                  {reelDashboard.gemini_quota.requests_used_today} / {reelDashboard.gemini_quota.requests_limit}
                </p>
                <p
                  className={cn(
                    'mt-1 text-[11px]',
                    reelDashboard.gemini_quota.quota_exhausted
                      ? 'text-red-600 dark:text-red-400 font-medium'
                      : 'text-slate-500 dark:text-slate-400'
                  )}
                >
                  {reelDashboard.gemini_quota.requests_remaining} left · {reelDashboard.gemini_quota.quota_errors_today} quota errs
                  {reelDashboard.gemini_quota.service_unavailable_errors_today
                    ? ` · ${reelDashboard.gemini_quota.service_unavailable_errors_today} 503`
                    : ''}
                </p>
                {reelDashboard.gemini_quota.by_agent && Object.keys(reelDashboard.gemini_quota.by_agent).length > 0 && (
                  <p className="mt-1 text-[10px] text-slate-500 dark:text-slate-400 break-words">
                    {Object.entries(reelDashboard.gemini_quota.by_agent)
                      .sort((a, b) => b[1] - a[1])
                      .map(([agent, count]) => `${agent.replace(/_agent$/, '').replace(/^visual_search_metadata$/, 'visual_meta')}: ${count}`)
                      .join(' · ')}
                  </p>
                )}
                {reelDashboard.gemini_quota.next_reset_at_ist && (
                  <p className="mt-0.5 text-[10px] text-slate-500 dark:text-slate-400">
                    Resets {reelDashboard.gemini_quota.next_reset_at_ist}
                    {reelDashboard.gemini_quota.cooldown_active && reelDashboard.gemini_quota.cooldown_kind
                      ? ` · cooldown (${reelDashboard.gemini_quota.cooldown_kind})`
                      : ''}
                  </p>
                )}
              </div>
            )}

            {reelDashboard.quota && (
              <div className="rounded-xl border border-slate-200 dark:border-[#1E325C] bg-[#F8FAFC] dark:bg-[#081225] p-3.5">
                <p className="text-[11px] font-medium text-slate-500 dark:text-slate-400">IG &amp; Render Quotas</p>
                <p className="mt-1 text-[14px] font-bold text-[#081225] dark:text-[#F8FAFC]">
                  IG {reelDashboard.quota.ig_quota_remaining} left
                </p>
                <p className="mt-1 text-[11px] text-slate-500 dark:text-slate-400">
                  Reels: {reelDashboard.quota.video_renders_remaining ?? Math.max(0, reelDashboard.quota.max_videos_daily - reelDashboard.quota.videos_created_today)} left ({reelDashboard.quota.video_failed_today ?? 0} failed) · Img: {reelDashboard.quota.image_renders_remaining ?? Math.max(0, reelDashboard.quota.max_images_daily - reelDashboard.quota.images_created_today)} left ({reelDashboard.quota.image_failed_today ?? 0} failed)
                </p>
              </div>
            )}

            {reelDashboard.jobs_summary && (
              <div className="rounded-xl border border-slate-200 dark:border-[#1E325C] bg-[#F8FAFC] dark:bg-[#081225] p-3.5">
                <p className="text-[11px] font-medium text-slate-500 dark:text-slate-400">Queue &amp; Failures</p>
                <p className="mt-1 text-[14px] font-bold text-[#081225] dark:text-[#F8FAFC]">
                  {reelDashboard.jobs_summary.queued_jobs} queued · {reelDashboard.jobs_summary.leased_jobs} running
                </p>
                <p className="mt-1 text-[11px] text-slate-500 dark:text-slate-400">
                  Failed today: {reelDashboard.jobs_summary.failed_jobs_today} · Stale: {reelDashboard.jobs_summary.stale_jobs}
                </p>
              </div>
            )}
          </div>

          {reelDashboard.source_health && reelDashboard.source_health.sources.length > 0 && (
            <div className="space-y-2">
              <p className="text-[12px] font-semibold text-[#081225] dark:text-[#F8FAFC]">
                News Source Health ({reelDashboard.source_health.healthy}/{reelDashboard.source_health.enabled} healthy)
              </p>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
                {reelDashboard.source_health.sources.map((src) => (
                  <div
                    key={src.id}
                    className="rounded-xl border border-slate-200 dark:border-[#1E325C] bg-[#F8FAFC] dark:bg-[#081225] px-3 py-2 flex items-start justify-between gap-2 text-[11px]"
                  >
                    <div className="min-w-0">
                      <p className="font-semibold text-[#081225] dark:text-[#F8FAFC] truncate">{src.name}</p>
                      {src.last_error && (
                        <p className="text-red-600 dark:text-red-400 truncate mt-0.5">{src.last_error}</p>
                      )}
                    </div>
                    <span
                      className={cn(
                        'font-semibold whitespace-nowrap shrink-0 capitalize',
                        src.status === 'healthy'
                          ? 'text-emerald-600 dark:text-emerald-400'
                          : src.status === 'quota_limited' || src.status === 'error'
                          ? 'text-red-600 dark:text-red-400'
                          : 'text-slate-500 dark:text-slate-400'
                      )}
                    >
                      {src.status.replace('_', ' ')}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          )}

          {reelDashboard.jobs_summary && reelDashboard.jobs_summary.recent_failures.length > 0 && (
            <div className="space-y-1.5">
              <p className="text-[12px] font-semibold text-red-600 dark:text-red-400">Recent Job Failures</p>
              <div className="space-y-1.5">
                {reelDashboard.jobs_summary.recent_failures.map((f) => (
                  <div
                    key={f.id}
                    className="rounded-xl border border-red-200 dark:border-red-900/50 bg-red-50/70 dark:bg-red-950/30 px-3 py-2 text-[11px]"
                  >
                    <span className="font-semibold text-red-700 dark:text-red-300">
                      {f.job_type} ({f.attempts}/{f.max_attempts}):
                    </span>{' '}
                    <span className="text-red-800 dark:text-red-200">{f.error}</span>
                  </div>
                ))}
              </div>
            </div>
          )}

          {reelDashboard.skipped_reasons && reelDashboard.skipped_reasons.length > 0 && (
            <div className="space-y-1.5">
              <p className="text-[12px] font-semibold text-[#081225] dark:text-[#F8FAFC]">Skipped &amp; Deferred Reasons</p>
              <div className="space-y-1.5">
                {reelDashboard.skipped_reasons.map((item, idx) => (
                  <div
                    key={`${item.status}-${idx}`}
                    className="rounded-xl border border-slate-200 dark:border-[#1E325C] bg-[#F8FAFC] dark:bg-[#081225] px-3 py-2 flex items-center justify-between gap-2 text-[11px]"
                  >
                    <span className="text-slate-700 dark:text-slate-200 truncate">{item.reason}</span>
                    <span className="font-semibold text-amber-600 dark:text-amber-400 whitespace-nowrap shrink-0">
                      {item.count} {item.status}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </section>
      )}
    </div>
  );
}
