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
    hydrateWorkspaceData,
  } = useAppStore();
  const navigate = useNavigate();

  const activeWorkspace = workspaces.find((w) => w.id === activeWorkspaceId) ?? workspaces[0];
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
