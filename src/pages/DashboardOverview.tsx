import { useEffect, useState } from 'react';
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
  ArrowUpRight,
  Calendar,
  CheckCircle2,
  Clock,
  Film,
  Instagram,
  Layers,
  Newspaper,
  PauseCircle,
  PlayCircle,
  RefreshCw,
  Rss,
  Send,
  Sparkles,
} from 'lucide-react';
import { toast } from 'sonner';
import { useAppStore } from '../stores/useAppStore';
import { extractApiError, newspilotApi } from '../services/api';
import { formatIstTime } from '../utils/cn';
import type { DailyReelDashboard } from '../types';

const DEMO_PIPELINE_DATA = [
  { day: 'Mon', collected: 42, verified: 10, published: 3 },
  { day: 'Tue', collected: 38, verified: 9, published: 2 },
  { day: 'Wed', collected: 51, verified: 10, published: 3 },
  { day: 'Thu', collected: 46, verified: 10, published: 2 },
  { day: 'Fri', collected: 49, verified: 8, published: 1 },
];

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
    <div className="rounded-xl border border-slate-200/90 dark:border-white/[0.1] bg-white dark:bg-[#101520] px-3.5 py-2.5 shadow-lg shadow-slate-900/5 dark:shadow-black/40">
      <p className="text-[11px] font-medium text-slate-500 dark:text-slate-400 mb-1.5">{label}</p>
      <div className="space-y-1">
        {payload.map((entry) => (
          <div key={String(entry.dataKey ?? entry.name)} className="flex items-center justify-between gap-5 text-xs">
            <span className="flex items-center gap-2 text-slate-600 dark:text-slate-300">
              <span
                className="inline-block w-2 h-2 rounded-[2px] shrink-0"
                style={{ backgroundColor: entry.color }}
              />
              {entry.name}
            </span>
            <span className="font-mono font-medium tabular-nums text-slate-900 dark:text-white">
              {entry.value}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}

export function DashboardOverview() {
  const {
    articles,
    sources,
    scheduledPosts,
    videoProjects,
    templates,
    scheduleSlots,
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
  const [slotFilter, setSlotFilter] = useState<'all' | 'reel' | 'image'>('all');
  const [updatingInterval, setUpdatingInterval] = useState(false);

  const activeWorkspace = workspaces.find((w) => w.id === activeWorkspaceId) ?? workspaces[0];

  useEffect(() => {
    if (authStatus !== 'authenticated' || !activeWorkspace || isDemoMode) {
      setReelDashboard(null);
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
    return () => {
      cancelled = true;
    };
  }, [authStatus, activeWorkspace?.id, isDemoMode]);

  const verifiedCount = articles.filter(
    (a) => a.verificationStatus === 'multiple_sources' || a.verificationStatus === 'approved'
  ).length;
  const topTenCount = articles.filter((a) => a.inTopTen).length;
  const publishedCount = scheduledPosts.filter((p) => p.status === 'published').length;
  const failedCount = scheduledPosts.filter((p) => p.status === 'failed').length;
  const activeSources = sources.filter((s) => s.enabled).length;

  const liveChartData = [
    {
      day: 'Current',
      collected: articles.length,
      verified: verifiedCount,
      published: publishedCount,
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

  const kpis = [
    {
      label: 'Collected stories',
      value: articles.length,
      sub: `${activeSources} active feeds`,
      icon: Newspaper,
    },
    {
      label: 'Verified stories',
      value: verifiedCount,
      sub: 'Multi-source / approved',
      icon: CheckCircle2,
    },
    {
      label: 'Top 10 selected',
      value: topTenCount,
      sub: `Limit ${activeWorkspace?.dailyNewsLimit ?? 10}/day`,
      icon: Sparkles,
    },
    {
      label: 'Templates ready',
      value: templates.length,
      sub: 'EN / TA / HI presets',
      icon: Layers,
    },
    {
      label: 'Video projects',
      value: videoProjects.length,
      sub: '9:16 H.264 Reels',
      icon: Film,
    },
    {
      label: 'Published / Failed',
      value: `${publishedCount} / ${failedCount}`,
      sub: 'Official Graph API',
      icon: Send,
    },
  ];

  return (
    <div className="space-y-6 lg:space-y-7">
      {/* Simple Starting Header */}
      <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-4 pb-1">
        <div className="min-w-0">
          <h1 className="font-display text-2xl sm:text-[26px] font-semibold tracking-[-0.025em] text-slate-950 dark:text-white text-balance">
            Newsroom Overview
          </h1>
          <p className="text-[13px] text-slate-500 dark:text-slate-400 mt-1">
            {isDemoMode
              ? 'Sample dataset · Demo Mode'
              : activeWorkspace
              ? `${activeWorkspace.name} · ${activeWorkspace.timezone}`
              : 'Live workspace metrics'}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2 shrink-0">
          <button
            onClick={() => void notifyAction('News collection')}
            className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-blue-600 text-white text-xs font-medium hover:bg-blue-700 active:scale-[0.99] transition-[background-color,transform] duration-150 whitespace-nowrap shrink-0"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            <span>Collect news</span>
          </button>
          <button
            onClick={() => navigate('/app/templates')}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-slate-200/90 dark:border-white/[0.09] bg-white dark:bg-[#101520] text-slate-700 dark:text-slate-200 text-xs font-medium hover:border-slate-300 dark:hover:border-white/[0.16] hover:bg-slate-50 dark:hover:bg-white/[0.04] transition-colors duration-150 whitespace-nowrap shrink-0"
          >
            <Layers className="w-3.5 h-3.5 text-slate-400" />
            <span>Create graphic</span>
          </button>
          <button
            onClick={() => navigate('/app/videos')}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-slate-200/90 dark:border-white/[0.09] bg-white dark:bg-[#101520] text-slate-700 dark:text-slate-200 text-xs font-medium hover:border-slate-300 dark:hover:border-white/[0.16] hover:bg-slate-50 dark:hover:bg-white/[0.04] transition-colors duration-150 whitespace-nowrap shrink-0"
          >
            <Film className="w-3.5 h-3.5 text-slate-400" />
            <span>Video studio</span>
          </button>
          {activeWorkspace && (
            <button
              onClick={async () => {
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
                toast.success(activeWorkspace.automationPaused ? 'Automation resumed.' : 'Automation paused.');
              }}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-slate-200/90 dark:border-white/[0.09] bg-white dark:bg-[#101520] text-slate-700 dark:text-slate-200 text-xs font-medium hover:border-slate-300 dark:hover:border-white/[0.16] hover:bg-slate-50 dark:hover:bg-white/[0.04] transition-colors duration-150 whitespace-nowrap shrink-0"
            >
              {activeWorkspace.automationPaused ? (
                <PlayCircle className="w-3.5 h-3.5 text-emerald-500" />
              ) : (
                <PauseCircle className="w-3.5 h-3.5 text-red-500" />
              )}
              <span>{activeWorkspace.automationPaused ? 'Resume' : 'Pause'}</span>
            </button>
          )}
        </div>
      </div>

      {/* Modern KPI Grid — single-level flat cards */}
      <div className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-6 gap-3.5">
        {kpis.map((item) => {
          const Icon = item.icon;
          return (
            <div
              key={item.label}
              className="rounded-2xl border border-slate-200/80 dark:border-white/[0.08] bg-white dark:bg-[#101520] p-4 sm:p-5 hover:border-slate-300 dark:hover:border-white/[0.14] transition-colors duration-150 flex flex-col justify-between"
            >
              <div className="flex items-start justify-between gap-2">
                <p className="text-[12px] font-medium text-slate-500 dark:text-slate-400 leading-snug">
                  {item.label}
                </p>
                <Icon className="w-4 h-4 text-slate-400/80 dark:text-slate-500 shrink-0 mt-0.5" strokeWidth={1.75} />
              </div>
              <div className="mt-4">
                <p className="font-display text-[26px] font-semibold tracking-[-0.03em] leading-none tabular-nums text-slate-950 dark:text-white">
                  {item.value}
                </p>
                <p className="text-[11px] text-slate-400 dark:text-slate-500 mt-2 truncate">
                  {item.sub}
                </p>
              </div>
            </div>
          );
        })}
      </div>

      {/* 24/7 News Automation Dashboard */}
      {activeWorkspace && (
        <div className="rounded-2xl border border-slate-200/80 dark:border-white/[0.08] bg-white dark:bg-[#101520] p-5 sm:p-6 space-y-5">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <h2 className="font-display font-semibold text-[15px] tracking-[-0.015em] text-slate-950 dark:text-white">
                24/7 News Automation Dashboard
              </h2>
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                {reelDashboard
                  ? `${reelDashboard.slot_date_ist} (IST) · ${reelDashboard.automation_paused ? 'Paused' : 'Active'} · ${reelDashboard.daily_reel_target ?? 12} Reels + ${reelDashboard.daily_image_target ?? 24} Images = ${reelDashboard.daily_total_target ?? 36}/day · Cap remaining ${reelDashboard.daily_cap_remaining}/${reelDashboard.daily_cap_max}`
                  : loadingReelDash
                  ? 'Loading today’s 24/7 IST schedule…'
                  : '12 Reels + 24 Image posts = 36 IST publishing slots / day'}
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              {reelDashboard?.next_slot_time_ist && (
                <span className="inline-flex items-center gap-1.5 text-xs font-mono text-slate-600 dark:text-slate-300">
                  <Clock className="w-3.5 h-3.5 text-blue-500" />
                  <span>
                    Next: {reelDashboard.next_slot_time_ist} IST
                    {reelDashboard.next_slot_post_type
                      ? ` (${reelDashboard.next_slot_post_type === 'image' ? 'Image' : 'Reel'})`
                      : ''}
                  </span>
                </span>
              )}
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
                className="rounded-lg border border-slate-200 dark:border-white/[0.1] bg-white dark:bg-[#0F1624] px-2.5 py-1.5 text-[11px] font-mono text-slate-700 dark:text-slate-200"
              >
                {[60, 120, 180, 240, 360].map((m) => (
                  <option key={m} value={m}>
                    Every {m}m
                  </option>
                ))}
              </select>
              <button
                onClick={async () => {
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
                }}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-200 dark:border-white/[0.1] px-2.5 py-1.5 text-[11px] font-medium text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-white/[0.04]"
              >
                {activeWorkspace.automationPaused ? (
                  <PlayCircle className="w-3.5 h-3.5 text-emerald-500" />
                ) : (
                  <PauseCircle className="w-3.5 h-3.5 text-red-500" />
                )}
                <span>{activeWorkspace.automationPaused ? 'Resume' : 'Pause'}</span>
              </button>
              <button
                onClick={() => navigate('/app/settings')}
                className="inline-flex items-center gap-1 text-xs font-medium text-blue-600 dark:text-blue-400 hover:underline whitespace-nowrap shrink-0"
              >
                <span>Edit schedule</span>
                <ArrowUpRight className="w-3.5 h-3.5" />
              </button>
            </div>
          </div>

          <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-8 gap-3 text-xs">
            {[
              [
                'Daily target',
                `${reelDashboard?.daily_total_target ?? 36} (${reelDashboard?.daily_reel_target ?? 12}R/${reelDashboard?.daily_image_target ?? 24}I)`,
              ],
              [
                'Published',
                `${reelDashboard?.total_published ?? publishedCount} (${reelDashboard?.reels_published ?? 0}R/${reelDashboard?.images_published ?? 0}I)`,
              ],
              ['Rendering', String(reelDashboard?.reels_rendering ?? 0)],
              ['Pending', String(reelDashboard?.pending_slots ?? reelDashboard?.remaining_slots ?? 36)],
              ['Ready', String(reelDashboard?.reels_ready ?? 0)],
              ['Blocked', String(reelDashboard?.blocked_slots ?? reelDashboard?.reels_awaiting_review ?? 0)],
              ['Failed', String(reelDashboard?.failed_slots ?? 0)],
              [
                'Publish delay',
                reelDashboard?.latest_publish_delay_seconds !== null &&
                reelDashboard?.latest_publish_delay_seconds !== undefined
                  ? `${reelDashboard.latest_publish_delay_seconds}s${
                      reelDashboard.avg_publish_delay_seconds !== null
                        ? ` (avg ${reelDashboard.avg_publish_delay_seconds}s)`
                        : ''
                    }`
                  : '—',
              ],
            ].map(([label, val]) => (
              <div
                key={label}
                className="rounded-xl border border-slate-100 dark:border-white/[0.06] bg-slate-50/70 dark:bg-white/[0.02] p-3"
              >
                <p className="text-[11px] text-slate-500 dark:text-slate-400 truncate">{label}</p>
                <p className="font-mono font-semibold text-sm tabular-nums text-slate-900 dark:text-white mt-1">
                  {val}
                </p>
              </div>
            ))}
          </div>

          {/* API Quota & Resource Usage */}
          <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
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
                  className="rounded-xl border border-slate-100 dark:border-white/[0.06] p-3 space-y-1.5"
                >
                  <div className="flex items-center justify-between gap-2 text-[11px]">
                    <span className="text-slate-500 dark:text-slate-400 truncate">{q.label}</span>
                    <span className="font-mono font-semibold tabular-nums text-slate-800 dark:text-slate-200">
                      {q.used}/{q.limit}
                    </span>
                  </div>
                  <div className="h-1.5 rounded-full bg-slate-100 dark:bg-white/[0.06] overflow-hidden">
                    <div
                      className={`h-full rounded-full transition-all ${
                        pct >= 90 ? 'bg-red-500' : pct >= 70 ? 'bg-amber-500' : 'bg-blue-500'
                      }`}
                      style={{ width: `${pct}%` }}
                    />
                  </div>
                </div>
              );
            })}
          </div>

          {/* Filterable 36-Slot IST Grid */}
          <div className="space-y-2.5 pt-1">
            <div className="flex items-center justify-between gap-2">
              <span className="text-[11px] font-medium text-slate-500 dark:text-slate-400">
                Today&apos;s IST publishing timeline
              </span>
              <div className="flex items-center gap-1 rounded-lg border border-slate-200/80 dark:border-white/[0.08] p-0.5 text-[11px]">
                {(['all', 'reel', 'image'] as const).map((tab) => (
                  <button
                    key={tab}
                    type="button"
                    onClick={() => setSlotFilter(tab)}
                    className={`px-2.5 py-1 rounded-md capitalize font-medium transition-colors ${
                      slotFilter === tab
                        ? 'bg-blue-600 text-white'
                        : 'text-slate-500 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white'
                    }`}
                  >
                    {tab === 'all' ? 'All' : tab === 'reel' ? 'Reels' : 'Images'}
                  </button>
                ))}
              </div>
            </div>

            <div className="grid grid-cols-3 sm:grid-cols-6 lg:grid-cols-9 xl:grid-cols-12 gap-2">
              {(() => {
                const rawSlots =
                  reelDashboard?.slots && reelDashboard.slots.length > 0
                    ? reelDashboard.slots
                    : Array.from({ length: 12 }, (_, c) => {
                        const baseMin = c * (activeWorkspace.cycleIntervalMinutes || 120);
                        const fmt = (m: number) => {
                          const w = ((m % 1440) + 1440) % 1440;
                          return `${String(Math.floor(w / 60)).padStart(2, '0')}:${String(w % 60).padStart(2, '0')}`;
                        };
                        return [
                          {
                            id: `c-${c}-r`,
                            post_type: 'reel' as const,
                            slot_time_ist: fmt(baseMin),
                            status: 'pending' as const,
                            reason: '',
                          },
                          {
                            id: `c-${c}-i1`,
                            post_type: 'image' as const,
                            slot_time_ist: fmt(baseMin + (activeWorkspace.imagePostOffset1Minutes ?? 5)),
                            status: 'pending' as const,
                            reason: '',
                          },
                          {
                            id: `c-${c}-i2`,
                            post_type: 'image' as const,
                            slot_time_ist: fmt(baseMin + (activeWorkspace.imagePostOffset2Minutes ?? 10)),
                            status: 'pending' as const,
                            reason: '',
                          },
                        ];
                      }).flat();
                return rawSlots
                  .filter((s) => slotFilter === 'all' || (s.post_type || 'reel') === slotFilter)
                  .map((s) => (
                    <div
                      key={s.id}
                      title={s.reason || `${s.slot_time_ist} IST (${s.post_type || 'reel'}) — ${s.status}`}
                      className={`rounded-lg border px-2 py-2 text-center ${
                        s.status === 'published'
                          ? 'border-emerald-500/30 bg-emerald-500/5'
                          : s.status === 'failed'
                          ? 'border-red-500/30 bg-red-500/5'
                          : s.status === 'skipped' || s.status === 'awaiting_review'
                          ? 'border-amber-500/30 bg-amber-500/5'
                          : s.status === 'container_ready' || s.status === 'ready'
                          ? 'border-blue-500/30 bg-blue-500/5'
                          : 'border-slate-200/80 dark:border-white/[0.06]'
                      }`}
                    >
                      <div className="flex items-center justify-center gap-1">
                        <span className="font-mono text-[11px] font-semibold tabular-nums text-slate-900 dark:text-slate-100">
                          {s.slot_time_ist}
                        </span>
                        <span className="text-[9px] font-mono uppercase text-slate-400">
                          {(s.post_type || 'reel') === 'image' ? 'I' : 'R'}
                        </span>
                      </div>
                      <p className="text-[10px] capitalize text-slate-500 dark:text-slate-400 truncate mt-0.5">
                        {s.status.replace('_', ' ')}
                      </p>
                    </div>
                  ));
              })()}
            </div>
          </div>
        </div>
      )}

      {/* Main Split: Chart + Daily Schedule */}
      <div className="grid lg:grid-cols-12 gap-5 items-stretch">
        <div className="lg:col-span-7 rounded-2xl border border-slate-200/80 dark:border-white/[0.08] bg-white dark:bg-[#101520] p-5 sm:p-6 flex flex-col">
          <div className="flex flex-wrap items-start justify-between gap-3 mb-6">
            <div>
              <h2 className="font-display font-semibold text-[15px] tracking-[-0.015em] text-slate-950 dark:text-white">
                {isDemoMode ? 'Editorial throughput (demo)' : 'Editorial throughput'}
              </h2>
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                {isDemoMode
                  ? 'Collected vs. verified vs. published posts across 5 days'
                  : 'Live counts stored in your active workspace'}
              </p>
            </div>
            <div className="flex items-center gap-4 text-[11px] text-slate-500 dark:text-slate-400">
              <span className="flex items-center gap-1.5">
                <span className="w-2 h-2 rounded-[2px] bg-slate-300 dark:bg-slate-600" />
                Collected
              </span>
              <span className="flex items-center gap-1.5">
                <span className="w-2 h-2 rounded-[2px] bg-blue-500" />
                Verified
              </span>
              <span className="flex items-center gap-1.5">
                <span className="w-2 h-2 rounded-[2px] bg-indigo-500" />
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
                <Tooltip content={<EditorialChartTooltip />} cursor={{ fill: 'rgba(148,163,184,0.08)', radius: 6 }} />
                <Bar dataKey="collected" name="Collected" fill="#94A3B8" radius={[5, 5, 0, 0]} maxBarSize={28} />
                <Bar dataKey="verified" name="Verified" fill="#3B82F6" radius={[5, 5, 0, 0]} maxBarSize={28} />
                <Bar dataKey="published" name="Published" fill="#6366F1" radius={[5, 5, 0, 0]} maxBarSize={28} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="lg:col-span-5 rounded-2xl border border-slate-200/80 dark:border-white/[0.08] bg-white dark:bg-[#101520] p-5 sm:p-6 flex flex-col">
          <div className="flex items-center justify-between gap-3 mb-4">
            <h2 className="font-display font-semibold text-[15px] tracking-[-0.015em] text-slate-950 dark:text-white">
              Daily IST schedule
            </h2>
            <button
              onClick={() => navigate('/app/automation')}
              className="inline-flex items-center gap-1 text-xs font-medium text-blue-600 dark:text-blue-400 hover:underline whitespace-nowrap shrink-0"
            >
              <span>Configure</span>
              <ArrowUpRight className="w-3.5 h-3.5" />
            </button>
          </div>
          <div className="divide-y divide-slate-100 dark:divide-white/[0.06] flex-1">
            {scheduleSlots.slice(0, 6).map((slot) => (
              <div
                key={slot.id}
                className="py-3 first:pt-1 last:pb-0 flex items-center justify-between gap-4 hover:bg-slate-50/70 dark:hover:bg-white/[0.02] -mx-2 px-2 rounded-lg transition-colors duration-150"
              >
                <div className="min-w-0">
                  <p className="text-[13px] font-medium text-slate-900 dark:text-slate-100 truncate">
                    {slot.task}
                  </p>
                  <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5 truncate">
                    {slot.agent}
                  </p>
                </div>
                <div className="text-right shrink-0">
                  <span className="font-mono text-xs font-medium tabular-nums text-slate-800 dark:text-slate-200">
                    {slot.timeIst}
                  </span>
                  <p
                    className={
                      slot.enabled
                        ? 'text-[10px] font-medium text-emerald-600 dark:text-emerald-400 mt-0.5'
                        : 'text-[10px] text-slate-400 dark:text-slate-500 mt-0.5'
                    }
                  >
                    {slot.enabled ? 'Enabled' : 'Disabled'}
                  </p>
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* Upcoming Schedule & Connected Services */}
      <div className="grid lg:grid-cols-12 gap-5">
        <div className="lg:col-span-8 rounded-2xl border border-slate-200/80 dark:border-white/[0.08] bg-white dark:bg-[#101520] overflow-hidden">
          <div className="px-5 sm:px-6 py-4 border-b border-slate-100 dark:border-white/[0.06] flex items-center justify-between gap-3">
            <h2 className="font-display font-semibold text-[15px] tracking-[-0.015em] text-slate-950 dark:text-white">
              Publishing queue
            </h2>
            <button
              onClick={() => navigate('/app/calendar')}
              className="inline-flex items-center gap-1 text-xs font-medium text-blue-600 dark:text-blue-400 hover:underline whitespace-nowrap shrink-0"
            >
              <span>Open calendar</span>
              <ArrowUpRight className="w-3.5 h-3.5" />
            </button>
          </div>
          <div className="overflow-x-auto">
            {scheduledPosts.length === 0 ? (
              <div className="py-12 px-6 text-center">
                <p className="text-sm font-medium text-slate-700 dark:text-slate-300">No scheduled posts yet</p>
                <p className="text-xs text-slate-500 dark:text-slate-400 mt-1">
                  Approved drafts scheduled from the calendar will appear here.
                </p>
              </div>
            ) : (
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-slate-100 dark:border-white/[0.06] text-left text-[11px] font-medium uppercase tracking-[0.05em] text-slate-400 dark:text-slate-500">
                    <th className="py-3 px-5 sm:px-6 font-medium">Post</th>
                    <th className="py-3 px-4 font-medium">Type</th>
                    <th className="py-3 px-4 font-medium">Schedule (IST)</th>
                    <th className="py-3 px-5 sm:px-6 font-medium text-right">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-white/[0.05]">
                  {scheduledPosts.map((post) => (
                    <tr
                      key={post.id}
                      className="hover:bg-slate-50/80 dark:hover:bg-white/[0.025] transition-colors duration-150"
                    >
                      <td className="py-3.5 px-5 sm:px-6">
                        <p className="text-[13px] font-medium text-slate-900 dark:text-slate-100">
                          {post.title}
                        </p>
                        <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5">
                          {post.accountHandle} · {post.language.toUpperCase()}
                        </p>
                      </td>
                      <td className="py-3.5 px-4 text-xs capitalize text-slate-600 dark:text-slate-400">
                        {post.postType}
                      </td>
                      <td className="py-3.5 px-4 font-mono text-xs tabular-nums text-slate-600 dark:text-slate-300 whitespace-nowrap">
                        {formatIstTime(post.scheduledFor, activeWorkspace?.timezone || 'Asia/Kolkata')}
                      </td>
                      <td className="py-3.5 px-5 sm:px-6 text-right text-xs font-medium capitalize whitespace-nowrap">
                        <span
                          className={
                            post.status === 'published'
                              ? 'text-emerald-600 dark:text-emerald-400'
                              : post.status === 'failed'
                              ? 'text-red-600 dark:text-red-400'
                              : post.status === 'awaiting_review'
                              ? 'text-amber-600 dark:text-amber-400'
                              : 'text-blue-600 dark:text-blue-400'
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

        <div className="lg:col-span-4 rounded-2xl border border-slate-200/80 dark:border-white/[0.08] bg-white dark:bg-[#101520] p-5 sm:p-6">
          <h2 className="font-display font-semibold text-[15px] tracking-[-0.015em] text-slate-950 dark:text-white mb-4">
            Connected services
          </h2>
          <div className="divide-y divide-slate-100 dark:divide-white/[0.06]">
            {[
              { icon: Instagram, name: 'Instagram Graph API', status: backendConnected ? 'Ready' : 'Requires OAuth setup', to: '/app/instagram' },
              { icon: Rss, name: 'News RSS feeds', status: isDemoMode ? `${activeSources} active (demo)` : `${activeSources} active`, to: '/app/sources' },
              { icon: Calendar, name: 'GitHub Actions scheduler', status: 'Cron workflows ready', to: '/app/automation' },
              { icon: Film, name: 'FFmpeg video worker', status: 'Configured via worker', to: '/app/videos' },
            ].map((svc) => {
              const Icon = svc.icon;
              return (
                <button
                  key={svc.name}
                  onClick={() => navigate(svc.to)}
                  className="group w-full py-3.5 first:pt-1 last:pb-0 flex items-center justify-between gap-3 text-left transition-colors duration-150"
                >
                  <span className="flex items-center gap-3 min-w-0">
                    <span className="w-8 h-8 rounded-lg bg-slate-100/90 dark:bg-white/[0.05] flex items-center justify-center shrink-0 text-slate-500 dark:text-slate-400 group-hover:text-blue-600 dark:group-hover:text-blue-400 transition-colors duration-150">
                      <Icon className="w-4 h-4" strokeWidth={1.75} />
                    </span>
                    <span className="min-w-0">
                      <span className="block text-[13px] font-medium text-slate-900 dark:text-slate-100 truncate">
                        {svc.name}
                      </span>
                      <span className="block text-[11px] text-slate-500 dark:text-slate-400 truncate mt-0.5">
                        {svc.status}
                      </span>
                    </span>
                  </span>
                  <ArrowUpRight className="w-4 h-4 text-slate-300 dark:text-slate-600 group-hover:text-slate-600 dark:group-hover:text-slate-300 shrink-0 transition-colors duration-150" />
                </button>
              );
            })}
          </div>
        </div>
      </div>
    </div>
  );
}
