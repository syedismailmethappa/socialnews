import { useAppStore } from '../stores/useAppStore';

export function AnalyticsPage() {
  const { backendConnected, scheduledPosts } = useAppStore();
  const published = scheduledPosts.filter((p) => p.status === 'published').length;
  const failed = scheduledPosts.filter((p) => p.status === 'failed').length;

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
          { label: 'Published posts (local log)', value: String(published) },
          { label: 'Failed submissions (local log)', value: String(failed) },
          { label: 'Reach (Meta Insights)', value: backendConnected ? 'Syncing' : 'Unavailable' },
          { label: 'Reel views (Meta Insights)', value: backendConnected ? 'Syncing' : 'Unavailable' },
          { label: 'Likes (Meta Insights)', value: 'Unavailable' },
          { label: 'Comments (Meta Insights)', value: 'Unavailable' },
          { label: 'Shares (Meta Insights)', value: 'Unavailable' },
          { label: 'Saves (Meta Insights)', value: 'Unavailable' },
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
