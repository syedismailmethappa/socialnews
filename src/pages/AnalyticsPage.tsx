import { BarChart3, CheckCircle2, Eye, Heart, MessageCircle, Newspaper, Bookmark, XCircle } from 'lucide-react';
import { useAppStore } from '../stores/useAppStore';

export function AnalyticsPage() {
  const { analyticsOverview, scheduledPosts, articles, isDemoMode } = useAppStore();

  const published = isDemoMode
    ? scheduledPosts.filter((p) => p.status === 'published').length
    : analyticsOverview?.publishedPosts ?? 0;
  const failed = isDemoMode
    ? scheduledPosts.filter((p) => p.status === 'failed').length
    : analyticsOverview?.failedPosts ?? 0;
  const collected = isDemoMode
    ? articles.length
    : analyticsOverview?.collectedArticles ?? articles.length;

  const latest = analyticsOverview?.insightsAvailable ? analyticsOverview.snapshots[0] : null;

  const cards = [
    { label: 'Collected articles', value: String(collected), sub: 'News Desk total', icon: Newspaper, accent: 'text-[#1259E8] dark:text-[#60A5FA]' },
    { label: 'Published posts', value: String(published), sub: 'Instagram Graph API', icon: CheckCircle2, accent: 'text-emerald-600 dark:text-emerald-400' },
    { label: 'Failed submissions', value: String(failed), sub: 'Needs attention', icon: XCircle, accent: failed > 0 ? 'text-[#F01832] dark:text-[#FF5B6E]' : 'text-slate-400' },
    { label: 'Reach (Meta Insights)', value: latest ? String(latest.reach) : 'Unavailable', sub: 'Account insights', icon: BarChart3, accent: 'text-slate-500 dark:text-slate-400' },
    { label: 'Reel views', value: latest ? String(latest.views) : 'Unavailable', sub: 'Meta Insights', icon: Eye, accent: 'text-slate-500 dark:text-slate-400' },
    { label: 'Likes', value: latest ? String(latest.likes) : 'Unavailable', sub: 'Meta Insights', icon: Heart, accent: 'text-slate-500 dark:text-slate-400' },
    { label: 'Comments', value: latest ? String(latest.comments) : 'Unavailable', sub: 'Meta Insights', icon: MessageCircle, accent: 'text-slate-500 dark:text-slate-400' },
    { label: 'Saves', value: latest ? String(latest.saves) : 'Unavailable', sub: 'Meta Insights', icon: Bookmark, accent: 'text-slate-500 dark:text-slate-400' },
  ];

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-2">
        <div>
          <h1 className="font-display text-2xl font-extrabold tracking-[-0.03em] text-[#081225] dark:text-[#F8FAFC]">
            Broadcast Analytics
          </h1>
          <p className="text-xs text-slate-500 dark:text-slate-400 mt-1">
            Supported Instagram account and media insights. Unavailable Meta metrics are shown as Unavailable rather than zero or fabricated values.
          </p>
        </div>
        <span className="text-[11px] font-medium text-slate-500 dark:text-slate-400">
          {isDemoMode ? 'Sample dataset · Demo mode' : 'Live workspace data'}
        </span>
      </div>

      <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-4">
        {cards.map((card) => {
          const Icon = card.icon;
          return (
            <div
              key={card.label}
              className="rounded-2xl border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] p-5 flex flex-col justify-between"
            >
              <div className="flex items-start justify-between gap-2">
                <p className="text-xs font-medium text-slate-500 dark:text-slate-400">{card.label}</p>
                <Icon className={`w-4 h-4 shrink-0 ${card.accent}`} strokeWidth={1.9} />
              </div>
              <div className="mt-4">
                <p className="font-mono text-2xl font-bold tabular-nums tracking-[-0.02em] text-[#081225] dark:text-[#F8FAFC]">
                  {card.value}
                </p>
                <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-1.5">{card.sub}</p>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
