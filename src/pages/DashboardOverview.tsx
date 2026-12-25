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
  Calendar,
  Film,
  Layers,
  PauseCircle,
  PlayCircle,
  RefreshCw,
  Rss,
  Instagram,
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

  return (
    <div className="space-y-8">
      {/* Header & Quick Actions */}
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-display text-2xl font-bold tracking-tight">Newsroom Overview</h1>
          <p className="text-sm text-slate-500 mt-1">
            {isDemoMode
              ? 'Isolated sample dataset (Demo Mode).'
              : activeWorkspace
              ? `Live workspace: ${activeWorkspace.name} (${activeWorkspace.timezone}).`
              : 'Live metrics from Django.'}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            onClick={() => void notifyAction('News collection')}
            className="inline-flex items-center gap-2 px-3.5 py-2 rounded-lg bg-[#3B82F6] text-white text-xs font-semibold hover:bg-[#2563EB] transition-colors whitespace-nowrap"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            <span>Collect news</span>
          </button>
          <button
            onClick={() => navigate('/app/templates')}
            className="inline-flex items-center gap-2 px-3.5 py-2 rounded-lg border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] text-xs font-medium hover:bg-slate-50 dark:hover:bg-[#151E30] transition-colors whitespace-nowrap"
          >
            <Layers className="w-3.5 h-3.5" />
            <span>Create graphic</span>
          </button>
          <button
            onClick={() => navigate('/app/videos')}
            className="inline-flex items-center gap-2 px-3.5 py-2 rounded-lg border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] text-xs font-medium hover:bg-slate-50 dark:hover:bg-[#151E30] transition-colors whitespace-nowrap"
          >
            <Film className="w-3.5 h-3.5" />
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
              className="inline-flex items-center gap-2 px-3.5 py-2 rounded-lg border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] text-xs font-medium hover:bg-slate-50 dark:hover:bg-[#151E30] transition-colors whitespace-nowrap"
            >
              {activeWorkspace.automationPaused ? <PlayCircle className="w-3.5 h-3.5 text-emerald-500" /> : <PauseCircle className="w-3.5 h-3.5 text-red-500" />}
              <span>{activeWorkspace.automationPaused ? 'Resume' : 'Pause'}</span>
            </button>
          )}
        </div>
      </div>

      {/* KPI Strip — single elevation hairline divider */}
      <div className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-6 rounded-xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] divide-y md:divide-y-0 md:divide-x divide-slate-200 dark:divide-[#1F2A40]">
        {[
          { label: 'Collected stories', value: articles.length, sub: `${activeSources} active feeds` },
          { label: 'Verified stories', value: verifiedCount, sub: 'Multi-source / approved' },
          { label: 'Top 10 selected', value: topTenCount, sub: `Limit ${activeWorkspace?.dailyNewsLimit ?? 10}/day` },
          { label: 'Templates ready', value: templates.length, sub: 'EN / TA / HI presets' },
          { label: 'Video projects', value: videoProjects.length, sub: '9:16 H.264 Reels' },
          { label: 'Published / Failed', value: `${publishedCount} / ${failedCount}`, sub: 'Official Graph API' },
        ].map((item) => (
          <div key={item.label} className="p-5">
            <p className="text-xs text-slate-500">{item.label}</p>
            <p className="font-display text-2xl font-bold tabular-nums mt-1">{item.value}</p>
            <p className="text-[11px] text-slate-400 mt-1">{item.sub}</p>
          </div>
        ))}
      </div>

      {/* Main Split: Chart + Daily Schedule */}
      <div className="grid lg:grid-cols-12 gap-6 items-stretch">
        <div className="lg:col-span-7 rounded-xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] p-6 flex flex-col">
          <div className="flex items-center justify-between gap-4 mb-6">
            <div>
              <h2 className="font-display font-semibold text-base">
                {isDemoMode ? 'Editorial throughput (demo)' : 'Editorial throughput'}
              </h2>
              <p className="text-xs text-slate-500 mt-0.5">
                {isDemoMode
                  ? 'Collected vs. verified vs. published posts across 5 days'
                  : 'Live counts stored in your active workspace'}
              </p>
            </div>
            <span className="text-[11px] font-mono text-slate-400">
              {isDemoMode ? 'Sample figures' : 'Live DB'}
            </span>
          </div>
          <div className="h-64 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={chartData} margin={{ top: 8, right: 8, left: -20, bottom: 0 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="rgba(148,163,184,0.15)" />
                <XAxis dataKey="day" tick={{ fontSize: 12, fill: '#94A3B8' }} axisLine={false} tickLine={false} />
                <YAxis tick={{ fontSize: 12, fill: '#94A3B8' }} axisLine={false} tickLine={false} />
                <Tooltip
                  contentStyle={{
                    backgroundColor: '#0F1624',
                    border: '1px solid #1F2A40',
                    borderRadius: '8px',
                    color: '#F1F5F9',
                    fontSize: '12px',
                  }}
                />
                <Bar dataKey="collected" name="Collected" fill="#334155" radius={[4, 4, 0, 0]} />
                <Bar dataKey="verified" name="Verified" fill="#3B82F6" radius={[4, 4, 0, 0]} />
                <Bar dataKey="published" name="Published" fill="#8B5CF6" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>


        <div className="lg:col-span-5 rounded-xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] p-6">
          <div className="flex items-center justify-between mb-4">
            <h2 className="font-display font-semibold text-base">Daily IST automation schedule</h2>
            <button onClick={() => navigate('/app/automation')} className="text-xs text-[#3B82F6] hover:underline">
              Configure
            </button>
          </div>
          <div className="divide-y divide-slate-100 dark:divide-[#1F2A40]">
            {scheduleSlots.slice(0, 6).map((slot) => (
              <div key={slot.id} className="py-3 flex items-start justify-between gap-4">
                <div className="min-w-0">
                  <p className="text-xs font-medium text-slate-900 dark:text-slate-100 truncate">{slot.task}</p>
                  <p className="text-[11px] text-slate-500 mt-0.5">{slot.agent}</p>
                </div>
                <div className="text-right shrink-0">
                  <span className="font-mono text-xs tabular-nums text-slate-700 dark:text-slate-300">
                    {slot.timeIst}
                  </span>
                  <p className="text-[10px] text-slate-400">{slot.enabled ? 'Enabled' : 'Disabled'}</p>
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* Upcoming Schedule & Quick Navigation */}
      <div className="grid lg:grid-cols-12 gap-6">
        <div className="lg:col-span-8 rounded-xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] overflow-hidden">
          <div className="px-6 py-4 border-b border-slate-200 dark:border-[#1F2A40] flex items-center justify-between">
            <h2 className="font-display font-semibold text-base">Publishing queue</h2>
            <button onClick={() => navigate('/app/calendar')} className="text-xs text-[#3B82F6] hover:underline">
              Open calendar
            </button>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-slate-200 dark:border-[#1F2A40] text-left text-xs text-slate-500">
                  <th className="py-3 px-6 font-medium">Post</th>
                  <th className="py-3 px-4 font-medium">Type</th>
                  <th className="py-3 px-4 font-medium">Schedule (IST)</th>
                  <th className="py-3 px-6 font-medium text-right">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-[#1F2A40]">
                {scheduledPosts.map((post) => (
                  <tr key={post.id} className="hover:bg-slate-50 dark:hover:bg-[#151E30]/60 transition-colors">
                    <td className="py-3.5 px-6 font-medium text-slate-900 dark:text-slate-100">
                      {post.title}
                      <span className="block text-xs font-normal text-slate-500 mt-0.5">
                        {post.accountHandle} · {post.language.toUpperCase()}
                      </span>
                    </td>
                    <td className="py-3.5 px-4 text-xs capitalize text-slate-600 dark:text-slate-400">
                      {post.postType}
                    </td>
                    <td className="py-3.5 px-4 font-mono text-xs tabular-nums text-slate-600 dark:text-slate-300 whitespace-nowrap">
                      {formatIstTime(post.scheduledFor, activeWorkspace?.timezone || 'Asia/Kolkata')}
                    </td>
                    <td className="py-3.5 px-6 text-right text-xs font-medium capitalize">
                      <span
                        className={
                          post.status === 'published'
                            ? 'text-emerald-600 dark:text-emerald-400'
                            : post.status === 'failed'
                            ? 'text-red-600 dark:text-red-400'
                            : post.status === 'awaiting_review'
                            ? 'text-amber-600 dark:text-amber-400'
                            : 'text-[#3B82F6]'
                        }
                      >
                        {post.status.replace('_', ' ')}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        <div className="lg:col-span-4 rounded-xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] p-6 space-y-4">
          <h2 className="font-display font-semibold text-base">Connected services</h2>
          <div className="divide-y divide-slate-100 dark:divide-[#1F2A40] text-xs">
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
                  className="w-full py-3.5 flex items-center justify-between gap-3 text-left hover:opacity-80 transition-opacity"
                >
                  <span className="flex items-center gap-2.5 text-slate-800 dark:text-slate-200 font-medium">
                    <Icon className="w-4 h-4 text-slate-400" />
                    <span>{svc.name}</span>
                  </span>
                  <span className="text-slate-500 whitespace-nowrap">{svc.status}</span>
                </button>
              );
            })}
          </div>
        </div>
      </div>
    </div>
  );
}
