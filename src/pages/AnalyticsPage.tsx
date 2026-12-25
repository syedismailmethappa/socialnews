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

  return (
    <div className="space-y-6">
      <div>
        <h1 className="font-display text-2xl font-bold tracking-tight">Analytics</h1>
        <p className="text-sm text-slate-500 mt-1">
          Supported Instagram account and media insights. Unavailable Meta metrics are explicitly shown as Unavailable rather than zero or fabricated values.
        </p>
      </div>

      <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-4">
        {[
          { label: 'Collected articles', value: String(collected) },
          { label: 'Published posts', value: String(published) },
          { label: 'Failed submissions', value: String(failed) },
          { label: 'Reach (Meta Insights)', value: latest ? String(latest.reach) : 'Unavailable' },
          { label: 'Reel views (Meta Insights)', value: latest ? String(latest.views) : 'Unavailable' },
          { label: 'Likes (Meta Insights)', value: latest ? String(latest.likes) : 'Unavailable' },
          { label: 'Comments (Meta Insights)', value: latest ? String(latest.comments) : 'Unavailable' },
          { label: 'Saves (Meta Insights)', value: latest ? String(latest.saves) : 'Unavailable' },
        ].map((card) => (
          <div key={card.label} className="rounded-xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] p-5">
            <p className="text-xs text-slate-500">{card.label}</p>
            <p className="font-display text-2xl font-bold tabular-nums mt-2 text-slate-900 dark:text-slate-100">
              {card.value}
            </p>
          </div>
        ))}
      </div>
    </div>
  );
}
