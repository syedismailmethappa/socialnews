import { useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  BarChart3,
  Bookmark,
  CheckCircle2,
  Clock,
  ExternalLink,
  Eye,
  Film,
  Heart,
  Image as ImageIcon,
  Loader2,
  MessageCircle,
  Newspaper,
  RefreshCw,
  Share2,
  ShieldAlert,
  TrendingUp,
  Users,
  XCircle,
} from 'lucide-react';
import { useAppStore } from '../stores/useAppStore';
import { extractApiError, newspilotApi } from '../services/api';
import type { MediaPerformanceItem } from '../types';

type DateRangeOption = 7 | 14 | 30 | 90;
type PostTypeFilter = 'all' | 'reel' | 'image';

const DATE_RANGE_OPTIONS: { value: DateRangeOption; label: string }[] = [
  { value: 7, label: '7D' },
  { value: 14, label: '14D' },
  { value: 30, label: '30D' },
  { value: 90, label: '90D' },
];

const POST_TYPE_OPTIONS: { value: PostTypeFilter; label: string }[] = [
  { value: 'all', label: 'All' },
  { value: 'reel', label: 'Reels' },
  { value: 'image', label: 'Images' },
];

function formatMetric(value: number | null | undefined): string {
  if (typeof value === 'number' && Number.isFinite(value)) {
    return value.toLocaleString('en-IN');
  }
  return 'Unavailable';
}

function formatRate(value: number | null | undefined): string {
  if (typeof value === 'number' && Number.isFinite(value)) {
    return `${value.toFixed(2)}%`;
  }
  return 'Unavailable';
}

function formatTimestampIst(iso: string | null | undefined): string {
  if (!iso) return 'Never synced';
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return 'Never synced';
  return new Intl.DateTimeFormat('en-IN', {
    timeZone: 'Asia/Kolkata',
    day: '2-digit',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    hour12: true,
  }).format(parsed);
}

function formatPostDateIst(iso: string | null | undefined): string {
  if (!iso) return '—';
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return '—';
  return new Intl.DateTimeFormat('en-IN', {
    timeZone: 'Asia/Kolkata',
    day: '2-digit',
    month: 'short',
    hour: '2-digit',
    minute: '2-digit',
    hour12: true,
  }).format(parsed);
}

function isSafeExternalUrl(url: string | null | undefined): boolean {
  if (!url) return false;
  try {
    const parsed = new URL(url);
    return parsed.protocol === 'https:' || parsed.protocol === 'http:';
  } catch {
    return false;
  }
}

export function AnalyticsPage() {
  const {
    analyticsOverview,
    scheduledPosts,
    articles,
    activeWorkspaceId,
    isDemoMode,
    fetchAnalyticsOverview,
    refreshAnalyticsInsights,
  } = useAppStore();

  const [days, setDays] = useState<DateRangeOption>(30);
  const [postType, setPostType] = useState<PostTypeFilter>('all');
  const [loadingFilter, setLoadingFilter] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [feedback, setFeedback] = useState<{
    tone: 'success' | 'warning' | 'error' | 'info';
    text: string;
  } | null>(null);
  const [reauthLoading, setReauthLoading] = useState(false);
  const [reauthUrl, setReauthUrl] = useState<string | null>(null);
  const [reauthScopes, setReauthScopes] = useState<string[]>([]);
  const [reauthError, setReauthError] = useState<string | null>(null);

  useEffect(() => {
    if (isDemoMode || !activeWorkspaceId) return;
    let cancelled = false;
    setLoadingFilter(true);
    fetchAnalyticsOverview({ days, post_type: postType }).then((res) => {
      if (cancelled) return;
      setLoadingFilter(false);
      if (!res.ok && res.error?.message) {
        setFeedback({ tone: 'error', text: res.error.message });
      }
    });
    return () => {
      cancelled = true;
    };
  }, [activeWorkspaceId, days, postType, isDemoMode, fetchAnalyticsOverview]);

  const handleRefresh = async () => {
    if (isDemoMode || !activeWorkspaceId || refreshing) return;
    setRefreshing(true);
    setFeedback(null);
    const res = await refreshAnalyticsInsights({
      days,
      post_type: postType,
      limit: 50,
      force: true,
    });
    setRefreshing(false);
    if (!res.ok) {
      setFeedback({
        tone: 'error',
        text: res.error?.message || 'Unable to sync Instagram insights right now.',
      });
      return;
    }
    const sr = res.data?.syncResult;
    if (!sr) {
      setFeedback({ tone: 'success', text: 'Insights refreshed.' });
      return;
    }
    if (sr.rateLimited) {
      setFeedback({
        tone: 'warning',
        text: sr.reason || 'Meta API rate limit reached. Showing cached snapshots.',
      });
    } else if (sr.status === 'permission_required' || (sr.reauthRequired && !sr.synced)) {
      setFeedback({
        tone: 'warning',
        text: sr.permissions?.reason || sr.reason || 'Additional Instagram insights permission is required.',
      });
    } else if (sr.synced) {
      const parts = [
        `${sr.mediaSynced} post${sr.mediaSynced === 1 ? '' : 's'} synced`,
        sr.accountSynced ? 'account metrics updated' : null,
        sr.mediaFailed > 0 ? `${sr.mediaFailed} unavailable` : null,
      ].filter(Boolean);
      setFeedback({ tone: 'success', text: `Instagram insights synced: ${parts.join(' · ')}.` });
    } else if (sr.cached) {
      setFeedback({
        tone: 'info',
        text: sr.reason || 'Showing recently cached Instagram insights.',
      });
    } else {
      setFeedback({
        tone: 'warning',
        text: sr.reason || 'No supported insight metrics were returned by Meta.',
      });
    }
  };

  const handlePrepareReauth = async () => {
    if (isDemoMode || !activeWorkspaceId || reauthLoading) return;
    setReauthLoading(true);
    setReauthError(null);
    setReauthUrl(null);
    try {
      const resp = await newspilotApi.instagram.connect(activeWorkspaceId, {
        include_insights: true,
      });
      const data = resp.data as {
        authorization_url?: string;
        requested_scopes?: string[];
      };
      if (data.authorization_url && isSafeExternalUrl(data.authorization_url)) {
        setReauthUrl(data.authorization_url);
        setReauthScopes(Array.isArray(data.requested_scopes) ? data.requested_scopes : []);
      } else {
        setReauthError('Backend did not return a valid Meta authorization URL.');
      }
    } catch (err) {
      setReauthError(extractApiError(err, 'Unable to start Instagram reauthorization.').message);
    } finally {
      setReauthLoading(false);
    }
  };

  const published = isDemoMode
    ? scheduledPosts.filter((p) => p.status === 'published').length
    : analyticsOverview?.publishedPosts ?? 0;
  const publishedReels = isDemoMode
    ? scheduledPosts.filter((p) => p.status === 'published' && p.postType === 'reel').length
    : analyticsOverview?.publishedReelsCount ?? 0;
  const publishedImages = isDemoMode
    ? scheduledPosts.filter((p) => p.status === 'published' && p.postType === 'image').length
    : analyticsOverview?.publishedImagesCount ?? 0;
  const failed = isDemoMode
    ? scheduledPosts.filter((p) => p.status === 'failed').length
    : analyticsOverview?.failedPosts ?? 0;
  const collected = isDemoMode
    ? articles.length
    : analyticsOverview?.collectedArticles ?? 0;

  const accountInsights = isDemoMode ? null : analyticsOverview?.accountInsights ?? null;
  const summary = isDemoMode ? null : analyticsOverview?.summary ?? null;
  const permissions = isDemoMode ? null : analyticsOverview?.permissions ?? null;
  const mediaPerformance: MediaPerformanceItem[] = useMemo(
    () => (isDemoMode ? [] : analyticsOverview?.mediaPerformance ?? []),
    [isDemoMode, analyticsOverview]
  );
  const topReels: MediaPerformanceItem[] = useMemo(
    () => (isDemoMode ? [] : analyticsOverview?.topReels ?? []),
    [isDemoMode, analyticsOverview]
  );

  const showReauthBanner = Boolean(!isDemoMode && permissions?.accountConnected && permissions.reauthRequired);
  const showRateLimitBanner = Boolean(!isDemoMode && analyticsOverview?.rateLimited);
  const defaultReason =
    analyticsOverview?.insightsReason || 'Not yet synced from Meta Graph API. Click Refresh Insights.';

  const engagementBreakdown = useMemo(() => {
    if (!summary) return 'Meta Insights';
    const hasAny =
      summary.totalLikes !== null ||
      summary.totalComments !== null ||
      summary.totalSaves !== null ||
      summary.totalShares !== null;
    if (!hasAny) return defaultReason;
    return [
      `L ${summary.totalLikes !== null ? summary.totalLikes.toLocaleString('en-IN') : '—'}`,
      `C ${summary.totalComments !== null ? summary.totalComments.toLocaleString('en-IN') : '—'}`,
      `Sv ${summary.totalSaves !== null ? summary.totalSaves.toLocaleString('en-IN') : '—'}`,
      `Sh ${summary.totalShares !== null ? summary.totalShares.toLocaleString('en-IN') : '—'}`,
    ].join(' · ');
  }, [summary, defaultReason]);

  const cards = [
    {
      label: 'Collected articles',
      value: collected.toLocaleString('en-IN'),
      sub: analyticsOverview?.collectedTodayIst
        ? `${analyticsOverview.collectedTodayIst.toLocaleString('en-IN')} collected today (IST)`
        : 'News Desk total',
      icon: Newspaper,
      accent: 'text-[#1259E8] dark:text-[#60A5FA]',
      unavailable: false,
    },
    {
      label: 'Published posts',
      value: published.toLocaleString('en-IN'),
      sub: `${publishedReels} Reels · ${publishedImages} Images`,
      icon: CheckCircle2,
      accent: 'text-emerald-600 dark:text-emerald-400',
      unavailable: false,
    },
    {
      label: 'Failed submissions',
      value: failed.toLocaleString('en-IN'),
      sub: failed > 0 ? 'Needs attention' : 'All clear',
      icon: XCircle,
      accent: failed > 0 ? 'text-[#F01832] dark:text-[#FF5B6E]' : 'text-slate-400',
      unavailable: false,
    },
    {
      label: 'Followers',
      value: formatMetric(accountInsights?.followersCount),
      sub:
        accountInsights?.followersCount !== null && accountInsights?.followersCount !== undefined
          ? 'Instagram profile'
          : accountInsights?.unavailableReason || defaultReason,
      icon: Users,
      accent: 'text-[#1259E8] dark:text-[#60A5FA]',
      unavailable: accountInsights?.followersCount === null || accountInsights?.followersCount === undefined,
    },
    {
      label: 'Account reach',
      value: formatMetric(accountInsights?.reach),
      sub:
        accountInsights?.reach !== null && accountInsights?.reach !== undefined
          ? 'Last 24h account insight'
          : accountInsights?.unavailableReason || defaultReason,
      icon: BarChart3,
      accent: 'text-[#1259E8] dark:text-[#60A5FA]',
      unavailable: accountInsights?.reach === null || accountInsights?.reach === undefined,
    },
    {
      label: `Reel views (${days}D)`,
      value: formatMetric(summary?.reelViews),
      sub:
        summary?.reelViews !== null && summary?.reelViews !== undefined
          ? `${summary.postsWithInsights} synced post${summary.postsWithInsights === 1 ? '' : 's'}`
          : defaultReason,
      icon: Eye,
      accent: 'text-[#1259E8] dark:text-[#60A5FA]',
      unavailable: summary?.reelViews === null || summary?.reelViews === undefined,
    },
    {
      label: `Total engagement (${days}D)`,
      value: formatMetric(summary?.totalEngagement),
      sub: engagementBreakdown,
      icon: Heart,
      accent: 'text-[#F01832] dark:text-[#FF5B6E]',
      unavailable: summary?.totalEngagement === null || summary?.totalEngagement === undefined,
    },
    {
      label: `Engagement rate (${days}D)`,
      value: formatRate(summary?.engagementRate),
      sub:
        summary?.engagementRate !== null && summary?.engagementRate !== undefined
          ? 'Engagements / Reach'
          : defaultReason,
      icon: TrendingUp,
      accent: 'text-emerald-600 dark:text-emerald-400',
      unavailable: summary?.engagementRate === null || summary?.engagementRate === undefined,
    },
  ];

  return (
    <div className="space-y-6">
      <div className="flex flex-col lg:flex-row lg:items-end justify-between gap-4">
        <div>
          <h1 className="font-display text-2xl font-extrabold tracking-[-0.03em] text-[#081225] dark:text-[#F8FAFC]">
            Broadcast Analytics
          </h1>
          <p className="text-xs text-slate-500 dark:text-slate-400 mt-1">
            Real Instagram account and media insights. Zero is shown only when Meta returns 0; missing metrics stay Unavailable.
          </p>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 mt-2 text-[11px] text-slate-500 dark:text-slate-400">
            <span className="inline-flex items-center gap-1.5">
              <Clock className="w-3.5 h-3.5" />
              Last synced:{' '}
              <span className="font-mono text-[#081225] dark:text-slate-200">
                {isDemoMode ? 'Demo mode' : formatTimestampIst(analyticsOverview?.lastSyncedAt)}
              </span>
            </span>
            {!isDemoMode && analyticsOverview?.accountConnected && (
              <span>
                Account:{' '}
                <span className="font-medium text-[#081225] dark:text-slate-200">
                  @{analyticsOverview.accountUsername || 'connected'}
                </span>{' '}
                ({analyticsOverview.accountLoginMode === 'facebook_login' ? 'Facebook Login' : 'Instagram Login'})
              </span>
            )}
            {!isDemoMode && analyticsOverview?.cached && (
              <span className="text-slate-400 dark:text-slate-500">Cached snapshot</span>
            )}
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div
            className="inline-flex rounded-xl border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] p-1"
            role="group"
            aria-label="Date range"
          >
            {DATE_RANGE_OPTIONS.map((opt) => (
              <button
                key={opt.value}
                type="button"
                onClick={() => setDays(opt.value)}
                className={`px-2.5 py-1 text-[11px] font-semibold rounded-lg transition-colors ${
                  days === opt.value
                    ? 'bg-[#1259E8] text-white'
                    : 'text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-[#142547]'
                }`}
              >
                {opt.label}
              </button>
            ))}
          </div>

          <div
            className="inline-flex rounded-xl border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] p-1"
            role="group"
            aria-label="Post type filter"
          >
            {POST_TYPE_OPTIONS.map((opt) => (
              <button
                key={opt.value}
                type="button"
                onClick={() => setPostType(opt.value)}
                className={`px-2.5 py-1 text-[11px] font-semibold rounded-lg transition-colors ${
                  postType === opt.value
                    ? 'bg-[#081225] text-white dark:bg-[#1E3A70]'
                    : 'text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-[#142547]'
                }`}
              >
                {opt.label}
              </button>
            ))}
          </div>

          <button
            type="button"
            onClick={handleRefresh}
            disabled={isDemoMode || refreshing || !activeWorkspaceId}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-[#1259E8] hover:bg-[#0E49C0] disabled:opacity-50 disabled:cursor-not-allowed text-white text-xs font-semibold transition-colors"
          >
            {refreshing ? (
              <Loader2 className="w-3.5 h-3.5 animate-spin" />
            ) : (
              <RefreshCw className="w-3.5 h-3.5" />
            )}
            {refreshing ? 'Syncing…' : 'Refresh Insights'}
          </button>
        </div>
      </div>

      {feedback && (
        <div
          className={`rounded-2xl border px-4 py-3 text-xs flex items-center justify-between gap-3 ${
            feedback.tone === 'success'
              ? 'border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-900/60 dark:bg-emerald-950/40 dark:text-emerald-300'
              : feedback.tone === 'warning'
              ? 'border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-900/60 dark:bg-amber-950/40 dark:text-amber-300'
              : feedback.tone === 'error'
              ? 'border-red-200 bg-red-50 text-red-800 dark:border-red-900/60 dark:bg-red-950/40 dark:text-red-300'
              : 'border-slate-200 bg-slate-50 text-slate-700 dark:border-[#1E325C] dark:bg-[#0D1B36] dark:text-slate-300'
          }`}
        >
          <span>{feedback.text}</span>
          <button
            type="button"
            onClick={() => setFeedback(null)}
            className="text-[11px] font-semibold underline underline-offset-2 shrink-0"
          >
            Dismiss
          </button>
        </div>
      )}

      {showRateLimitBanner && (
        <div className="rounded-2xl border border-amber-200 dark:border-amber-900/60 bg-amber-50 dark:bg-amber-950/30 p-4 flex items-start gap-3">
          <AlertTriangle className="w-4 h-4 text-amber-600 dark:text-amber-400 shrink-0 mt-0.5" />
          <div className="text-xs text-amber-900 dark:text-amber-200 space-y-1">
            <p className="font-semibold">Meta API rate limit cooldown active</p>
            <p className="text-amber-800/90 dark:text-amber-300/90">
              {analyticsOverview?.insightsReason ||
                'Previously synced snapshots remain visible. Retry Refresh Insights after the cooldown window.'}
            </p>
          </div>
        </div>
      )}

      {showReauthBanner && permissions && (
        <div className="rounded-2xl border border-[#1E325C]/25 dark:border-[#1E325C] bg-[#F5F8FF] dark:bg-[#0D1B36] p-5 flex flex-col lg:flex-row lg:items-center justify-between gap-4">
          <div className="flex items-start gap-3">
            <ShieldAlert className="w-5 h-5 text-[#F01832] dark:text-[#FF5B6E] shrink-0 mt-0.5" />
            <div className="space-y-1.5 text-xs">
              <p className="font-semibold text-[#081225] dark:text-[#F8FAFC]">
                Insights permission required ({permissions.loginMode === 'facebook_login' ? 'Facebook Login' : 'Instagram Login'})
              </p>
              <p className="text-slate-600 dark:text-slate-300">{permissions.reason}</p>
              <p className="text-[11px] text-slate-500 dark:text-slate-400">
                Missing:{' '}
                <span className="font-mono text-[#F01832] dark:text-[#FF5B6E]">
                  {permissions.missingScopes.join(', ') || permissions.requiredInsightsScope}
                </span>
                {permissions.preservedPublishingScopes.length > 0 && (
                  <>
                    {' · '}Preserved publishing scopes:{' '}
                    <span className="font-mono text-emerald-700 dark:text-emerald-400">
                      {permissions.preservedPublishingScopes.join(', ')}
                    </span>
                  </>
                )}
              </p>
              {reauthError && (
                <p className="text-[11px] text-[#F01832] dark:text-[#FF5B6E] font-medium">{reauthError}</p>
              )}
              {reauthUrl && (
                <div className="pt-1 flex flex-wrap items-center gap-3">
                  <a
                    href={reauthUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[#1259E8] hover:bg-[#0E49C0] text-white font-semibold text-xs transition-colors"
                  >
                    Open Meta Authorization
                    <ExternalLink className="w-3.5 h-3.5" />
                  </a>
                  {reauthScopes.length > 0 && (
                    <span className="text-[11px] text-slate-500 dark:text-slate-400">
                      Scopes requested: <span className="font-mono">{reauthScopes.join(', ')}</span>
                    </span>
                  )}
                </div>
              )}
            </div>
          </div>

          {!reauthUrl && (
            <button
              type="button"
              onClick={handlePrepareReauth}
              disabled={reauthLoading}
              className="shrink-0 inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-[#1259E8] text-[#1259E8] dark:text-[#60A5FA] dark:border-[#60A5FA]/50 hover:bg-[#1259E8]/5 text-xs font-semibold transition-colors disabled:opacity-50"
            >
              {reauthLoading && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
              Reauthorize with Insights
            </button>
          )}
        </div>
      )}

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
                <p
                  className={`font-mono font-bold tabular-nums tracking-[-0.02em] ${
                    card.unavailable
                      ? 'text-lg text-slate-400 dark:text-slate-500'
                      : 'text-2xl text-[#081225] dark:text-[#F8FAFC]'
                  }`}
                >
                  {card.value}
                </p>
                <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-1.5 line-clamp-2" title={card.sub}>
                  {card.sub}
                </p>
              </div>
            </div>
          );
        })}
      </div>

      {/* Top-Performing Reels */}
      <section className="rounded-2xl border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] p-5">
        <div className="flex items-center justify-between gap-2 mb-4">
          <div className="flex items-center gap-2">
            <Film className="w-4 h-4 text-[#1259E8] dark:text-[#60A5FA]" />
            <h2 className="font-display text-base font-bold text-[#081225] dark:text-[#F8FAFC]">
              Top-Performing Reels
            </h2>
          </div>
          <span className="text-[11px] text-slate-500 dark:text-slate-400">
            Last {days} days · Ranked by views &amp; reach
          </span>
        </div>

        {topReels.length === 0 ? (
          <div className="rounded-xl border border-dashed border-slate-200 dark:border-[#1E325C] p-6 text-center text-xs text-slate-500 dark:text-slate-400">
            {isDemoMode
              ? 'Real top-performing Reels appear here when connected to a live workspace.'
              : defaultReason}
          </div>
        ) : (
          <div className="divide-y divide-slate-100 dark:divide-[#1E325C]/70">
            {topReels.map((reel, idx) => (
              <div
                key={reel.publishedPostId}
                className="py-3.5 flex flex-col lg:flex-row lg:items-center justify-between gap-3"
              >
                <div className="flex items-start gap-3 min-w-0">
                  <span className="font-mono text-xs font-bold text-[#1259E8] dark:text-[#60A5FA] w-6 shrink-0 pt-0.5">
                    #{idx + 1}
                  </span>
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <p className="text-sm font-semibold text-[#081225] dark:text-[#F8FAFC] truncate">
                        {reel.title}
                      </p>
                      {isSafeExternalUrl(reel.permalink) && (
                        <a
                          href={reel.permalink}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="text-slate-400 hover:text-[#1259E8] dark:hover:text-[#60A5FA] shrink-0"
                          aria-label={`Open ${reel.title} on Instagram`}
                        >
                          <ExternalLink className="w-3.5 h-3.5" />
                        </a>
                      )}
                    </div>
                    <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5">
                      {formatPostDateIst(reel.publishedAt)}
                      {reel.reason ? ` · ${reel.reason}` : ''}
                    </p>
                  </div>
                </div>

                <div className="grid grid-cols-3 sm:grid-cols-6 gap-x-4 gap-y-2 text-right shrink-0">
                  <div>
                    <p className="text-[10px] uppercase tracking-wide text-slate-400">Views</p>
                    <p className="font-mono text-xs font-semibold tabular-nums text-[#081225] dark:text-slate-100">
                      {formatMetric(reel.views)}
                    </p>
                  </div>
                  <div>
                    <p className="text-[10px] uppercase tracking-wide text-slate-400">Reach</p>
                    <p className="font-mono text-xs font-semibold tabular-nums text-[#081225] dark:text-slate-100">
                      {formatMetric(reel.reach)}
                    </p>
                  </div>
                  <div>
                    <p className="text-[10px] uppercase tracking-wide text-slate-400">Likes</p>
                    <p className="font-mono text-xs font-semibold tabular-nums text-[#081225] dark:text-slate-100">
                      {formatMetric(reel.likes)}
                    </p>
                  </div>
                  <div>
                    <p className="text-[10px] uppercase tracking-wide text-slate-400">Saves</p>
                    <p className="font-mono text-xs font-semibold tabular-nums text-[#081225] dark:text-slate-100">
                      {formatMetric(reel.saves)}
                    </p>
                  </div>
                  <div>
                    <p className="text-[10px] uppercase tracking-wide text-slate-400">Shares</p>
                    <p className="font-mono text-xs font-semibold tabular-nums text-[#081225] dark:text-slate-100">
                      {formatMetric(reel.shares)}
                    </p>
                  </div>
                  <div>
                    <p className="text-[10px] uppercase tracking-wide text-slate-400">Eng. Rate</p>
                    <p className="font-mono text-xs font-semibold tabular-nums text-emerald-600 dark:text-emerald-400">
                      {formatRate(reel.engagementRate)}
                    </p>
                  </div>
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* Per-Post Performance Table */}
      <section className="rounded-2xl border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] overflow-hidden">
        <div className="p-5 border-b border-slate-200 dark:border-[#1E325C] flex flex-col sm:flex-row sm:items-center justify-between gap-2">
          <div>
            <h2 className="font-display text-base font-bold text-[#081225] dark:text-[#F8FAFC]">
              Per-Post Performance
            </h2>
            <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5">
              {loadingFilter
                ? 'Loading filtered posts…'
                : `${mediaPerformance.length} published post${mediaPerformance.length === 1 ? '' : 's'} in range`}
              {summary ? ` · ${summary.postsWithInsights} with synced Meta metrics` : ''}
            </p>
          </div>
          <div className="flex items-center gap-3 text-[11px] text-slate-500 dark:text-slate-400">
            <span className="inline-flex items-center gap-1"><Eye className="w-3 h-3" /> Views</span>
            <span className="inline-flex items-center gap-1"><Heart className="w-3 h-3" /> Likes</span>
            <span className="inline-flex items-center gap-1"><MessageCircle className="w-3 h-3" /> Comments</span>
            <span className="inline-flex items-center gap-1"><Bookmark className="w-3 h-3" /> Saves</span>
            <span className="inline-flex items-center gap-1"><Share2 className="w-3 h-3" /> Shares</span>
          </div>
        </div>

        {mediaPerformance.length === 0 ? (
          <div className="p-8 text-center text-xs text-slate-500 dark:text-slate-400">
            {isDemoMode
              ? 'Published Instagram post metrics appear here in a live workspace.'
              : loadingFilter
              ? 'Loading Instagram posts…'
              : 'No published posts match the selected date range and type filter.'}
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="border-b border-slate-200 dark:border-[#1E325C] text-[10px] uppercase tracking-wider text-slate-500 dark:text-slate-400">
                  <th className="py-3 px-4 font-semibold">Post</th>
                  <th className="py-3 px-3 font-semibold">Type</th>
                  <th className="py-3 px-3 font-semibold">Published (IST)</th>
                  <th className="py-3 px-3 font-semibold text-right">Views</th>
                  <th className="py-3 px-3 font-semibold text-right">Reach</th>
                  <th className="py-3 px-3 font-semibold text-right">Likes</th>
                  <th className="py-3 px-3 font-semibold text-right">Comments</th>
                  <th className="py-3 px-3 font-semibold text-right">Saves</th>
                  <th className="py-3 px-3 font-semibold text-right">Shares</th>
                  <th className="py-3 px-3 font-semibold text-right">Eng. Rate</th>
                  <th className="py-3 px-4 font-semibold">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-[#1E325C]/60 text-xs">
                {mediaPerformance.map((item) => (
                  <tr
                    key={item.publishedPostId}
                    className="hover:bg-slate-50/80 dark:hover:bg-[#112242]/60 transition-colors"
                  >
                    <td className="py-3 px-4 max-w-[260px]">
                      <div className="flex items-center gap-1.5 min-w-0">
                        <span className="font-medium text-[#081225] dark:text-[#F8FAFC] truncate" title={item.title}>
                          {item.title}
                        </span>
                        {isSafeExternalUrl(item.permalink) && (
                          <a
                            href={item.permalink}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="text-slate-400 hover:text-[#1259E8] dark:hover:text-[#60A5FA] shrink-0"
                            aria-label={`View ${item.title} on Instagram`}
                          >
                            <ExternalLink className="w-3 h-3" />
                          </a>
                        )}
                      </div>
                      {item.reason && (
                        <p className="text-[10px] text-slate-400 dark:text-slate-500 mt-0.5 truncate" title={item.reason}>
                          {item.reason}
                        </p>
                      )}
                    </td>
                    <td className="py-3 px-3 whitespace-nowrap">
                      <span className="inline-flex items-center gap-1 text-[11px] font-medium text-slate-600 dark:text-slate-300">
                        {item.postType === 'reel' ? (
                          <Film className="w-3.5 h-3.5 text-[#1259E8] dark:text-[#60A5FA]" />
                        ) : (
                          <ImageIcon className="w-3.5 h-3.5 text-slate-400" />
                        )}
                        {item.postType === 'reel' ? 'Reel' : item.postType === 'carousel' ? 'Carousel' : 'Image'}
                      </span>
                    </td>
                    <td className="py-3 px-3 whitespace-nowrap text-[11px] text-slate-500 dark:text-slate-400 font-mono">
                      {formatPostDateIst(item.publishedAt)}
                    </td>
                    <td className={`py-3 px-3 text-right font-mono tabular-nums ${item.views === null ? 'text-slate-400' : 'text-[#081225] dark:text-slate-100'}`}>
                      {formatMetric(item.views)}
                    </td>
                    <td className={`py-3 px-3 text-right font-mono tabular-nums ${item.reach === null ? 'text-slate-400' : 'text-[#081225] dark:text-slate-100'}`}>
                      {formatMetric(item.reach)}
                    </td>
                    <td className={`py-3 px-3 text-right font-mono tabular-nums ${item.likes === null ? 'text-slate-400' : 'text-[#081225] dark:text-slate-100'}`}>
                      {formatMetric(item.likes)}
                    </td>
                    <td className={`py-3 px-3 text-right font-mono tabular-nums ${item.comments === null ? 'text-slate-400' : 'text-[#081225] dark:text-slate-100'}`}>
                      {formatMetric(item.comments)}
                    </td>
                    <td className={`py-3 px-3 text-right font-mono tabular-nums ${item.saves === null ? 'text-slate-400' : 'text-[#081225] dark:text-slate-100'}`}>
                      {formatMetric(item.saves)}
                    </td>
                    <td className={`py-3 px-3 text-right font-mono tabular-nums ${item.shares === null ? 'text-slate-400' : 'text-[#081225] dark:text-slate-100'}`}>
                      {formatMetric(item.shares)}
                    </td>
                    <td className={`py-3 px-3 text-right font-mono tabular-nums ${item.engagementRate === null ? 'text-slate-400' : 'text-emerald-600 dark:text-emerald-400 font-semibold'}`}>
                      {formatRate(item.engagementRate)}
                    </td>
                    <td className="py-3 px-4 whitespace-nowrap">
                      <span
                        className={`text-[11px] font-semibold ${
                          item.status === 'available'
                            ? 'text-emerald-600 dark:text-emerald-400'
                            : item.status === 'partial'
                            ? 'text-amber-600 dark:text-amber-400'
                            : 'text-slate-500 dark:text-slate-400'
                        }`}
                        title={item.reason || undefined}
                      >
                        {item.status === 'available'
                          ? 'Synced'
                          : item.status === 'partial'
                          ? 'Partial'
                          : item.status === 'missing_media_id'
                          ? 'No Media ID'
                          : 'Unavailable'}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
