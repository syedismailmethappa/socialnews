import { useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { CheckCircle2, ExternalLink, Film, ImageOff, Layers, RefreshCw, Search, Sparkles, ShieldCheck, XCircle } from 'lucide-react';
import { toast } from 'sonner';
import { useAppStore, mapApiArticle, mapApiVideoProject } from '../stores/useAppStore';
import { extractApiError, newspilotApi } from '../services/api';
import type { LanguageCode, NewsArticle } from '../types';
import { formatIstTime, labelVerification } from '../utils/cn';
import { ImageRightsPanel } from '../components/news/ImageRightsPanel';

export function NewsEditorialPage() {
  const {
    articles,
    activeWorkspaceId,
    approveArticle,
    rejectArticle,
    updateArticleHeadline,
    upsertArticle,
    upsertVideoProject,
    isDemoMode,
  } = useAppStore();
  const [search, setSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState<'all' | 'approved' | 'pending' | 'needs_review'>('all');
  const [selectedId, setSelectedId] = useState<string>(articles[0]?.id ?? '');
  const [summaryLang, setSummaryLang] = useState<LanguageCode>('en');
  const [editingTitle, setEditingTitle] = useState(false);
  const [draftTitle, setDraftTitle] = useState('');
  const [manualPublisherUrl, setManualPublisherUrl] = useState('');
  const [busyAction, setBusyAction] = useState<string | null>(null);
  const navigate = useNavigate();

  const getImageStatusInfo = (art: NewsArticle): { key: string; label: string; className: string } => {
    const key =
      art.imageStatus ||
      (art.imageUrl && art.imageUrl.startsWith('https://')
        ? /verify editorial rights|pending|unknown|unverified/i.test(art.imageLicense || '') || !art.imageLicense
          ? 'rights_pending'
          : 'available'
        : /news\.google\.com|news\.yahoo\.com|msn\.com|flipboard\.com/i.test(art.url || '')
        ? 'unresolved_publisher_url'
        : 'manual_required');
    const labels: Record<string, { label: string; className: string }> = {
      available: { label: 'Exact photo available', className: 'text-emerald-600 dark:text-emerald-400' },
      authorized: { label: 'Rights approved', className: 'text-emerald-600 dark:text-emerald-400' },
      text_only_approved: { label: 'Text-only approved', className: 'text-sky-600 dark:text-sky-400' },
      rights_rejected: { label: 'Rights rejected', className: 'text-red-600 dark:text-red-400' },
      unresolved_publisher_url: { label: 'Publisher URL unresolved', className: 'text-amber-600 dark:text-amber-400' },
      extraction_failed: { label: 'Image extraction failed', className: 'text-red-600 dark:text-red-400' },
      rights_pending: { label: 'Image rights pending', className: 'text-amber-600 dark:text-amber-400' },
      manual_required: { label: 'Manual photo required', className: 'text-slate-500 dark:text-slate-400' },
    };
    const match = labels[key] || labels.manual_required;
    return { key, label: art.imageStatusLabel || match.label, className: match.className };
  };

  const filtered = useMemo(() => {
    return articles.filter((a) => {
      if (statusFilter === 'approved' && a.editorialStatus !== 'approved') return false;
      if (statusFilter === 'pending' && a.editorialStatus !== 'pending') return false;
      if (statusFilter === 'needs_review' && a.verificationStatus !== 'needs_human_review') return false;
      if (search && !`${a.title} ${a.category} ${a.publisher}`.toLowerCase().includes(search.toLowerCase())) {
        return false;
      }
      return true;
    });
  }, [articles, search, statusFilter]);

  const selected: NewsArticle | undefined = articles.find((a) => a.id === selectedId) ?? filtered[0];
  const activeSummary = selected?.summaries[summaryLang];

  const handleSaveTitle = async () => {
    if (!selected || !draftTitle.trim()) return;
    if (isDemoMode) {
      updateArticleHeadline(selected.id, draftTitle.trim());
      setEditingTitle(false);
      toast.message('Headline updated in Demo Mode.');
      return;
    }
    setBusyAction('title');
    try {
      const resp = await newspilotApi.news.update(selected.id, { title: draftTitle.trim() });
      upsertArticle(mapApiArticle(resp.data as Record<string, unknown>));
      setEditingTitle(false);
      toast.success('Headline saved.');
    } catch (err) {
      toast.error(extractApiError(err, 'Failed to save headline.').message);
    } finally {
      setBusyAction(null);
    }
  };

  const handleRetryImage = async (withOriginalUrl = false) => {
    if (!selected || isDemoMode) {
      toast.info('Image extraction runs on Django when signed in.');
      return;
    }
    const cleanOriginalUrl = withOriginalUrl ? manualPublisherUrl.trim() : '';
    if (withOriginalUrl && !cleanOriginalUrl.startsWith('https://')) {
      toast.error('Enter the direct HTTPS publisher article URL.');
      return;
    }
    setBusyAction('retry-image');
    try {
      const resp = await newspilotApi.news.retryImage(
        selected.id,
        cleanOriginalUrl ? { original_url: cleanOriginalUrl } : undefined
      );
      const data = resp.data as { article?: Record<string, unknown>; status?: string; reason?: string; image_status_label?: string };
      if (data.article) {
        upsertArticle(mapApiArticle(data.article));
      } else {
        const detail = await newspilotApi.news.detail(selected.id);
        upsertArticle(mapApiArticle(detail.data as Record<string, unknown>));
      }
      setManualPublisherUrl('');
      if (data.status === 'found' || data.status === 'already_available') {
        toast.success(data.image_status_label || 'Exact article photo extracted.');
      } else {
        toast.info(data.reason || data.image_status_label || 'Could not extract article photo yet.');
      }
    } catch (err) {
      toast.error(extractApiError(err, 'Failed to retry image extraction.').message);
    } finally {
      setBusyAction(null);
    }
  };

  const handleApprove = async () => {
    if (!selected) return;
    if (isDemoMode) {
      approveArticle(selected.id);
      toast.message('Approved in Demo Mode.');
      return;
    }
    setBusyAction('approve');
    try {
      const resp = await newspilotApi.news.approve(selected.id);
      upsertArticle(mapApiArticle(resp.data as Record<string, unknown>));
      toast.success('Story approved and saved.');
    } catch (err) {
      toast.error(extractApiError(err, 'Failed to approve story.').message);
    } finally {
      setBusyAction(null);
    }
  };

  const handleReject = async () => {
    if (!selected) return;
    if (isDemoMode) {
      rejectArticle(selected.id);
      toast.message('Rejected in Demo Mode.');
      return;
    }
    setBusyAction('reject');
    try {
      const resp = await newspilotApi.news.reject(selected.id);
      upsertArticle(mapApiArticle(resp.data as Record<string, unknown>));
      toast.success('Story rejected and saved.');
    } catch (err) {
      toast.error(extractApiError(err, 'Failed to reject story.').message);
    } finally {
      setBusyAction(null);
    }
  };

  const handleVerify = async () => {
    if (!selected || isDemoMode) {
      toast.info('Verification runs on Django when signed in.');
      return;
    }
    setBusyAction('verify');
    try {
      await newspilotApi.news.verify(selected.id);
      const detail = await newspilotApi.news.detail(selected.id);
      upsertArticle(mapApiArticle(detail.data as Record<string, unknown>));
      toast.success('Verification status refreshed.');
    } catch (err) {
      toast.error(extractApiError(err, 'Failed to verify article.').message);
    } finally {
      setBusyAction(null);
    }
  };

  const handleGenerateSummary = async (lang: LanguageCode) => {
    if (!selected || isDemoMode) {
      toast.info('AI summaries run via Django & Gemini when signed in.');
      return;
    }
    setBusyAction('summarize');
    try {
      await newspilotApi.news.summarize(selected.id, lang);
      const detail = await newspilotApi.news.detail(selected.id);
      upsertArticle(mapApiArticle(detail.data as Record<string, unknown>));
      toast.success(`Generated and saved ${lang.toUpperCase()} summary.`);
    } catch (err) {
      toast.error(extractApiError(err, 'Failed to generate AI summary.').message);
    } finally {
      setBusyAction(null);
    }
  };

  const handleGenerateReel = async () => {
    if (!selected) {
      toast.error('Select an article first before generating a Reel.');
      return;
    }
    if (!isDemoMode && !activeWorkspaceId) {
      toast.error('No active workspace selected. Sign in or select a workspace first.');
      return;
    }
    if (selected.editorialStatus === 'rejected') {
      toast.error('Rejected articles cannot be turned into Reels.');
      return;
    }
    if (selected.isSensitive && selected.editorialStatus !== 'approved') {
      toast.error('Sensitive stories require explicit editorial approval before generating a Reel.');
      return;
    }
    if (selected.editorialStatus !== 'approved') {
      toast.error('Approve this article in Editorial Newsroom before generating a Reel.');
      return;
    }
    if (isDemoMode) {
      navigate(`/app/videos?articleId=${encodeURIComponent(selected.id)}&lang=${summaryLang}`);
      toast.info('Opened Video Studio in Demo Mode. Sign in to Django to persist and render real MP4 Reels.');
      return;
    }

    setBusyAction('reel');
    try {
      const resp = await newspilotApi.videos.generate({
        article_ids: [selected.id],
        language: summaryLang,
        video_type: 'single',
        target_duration_seconds: 30,
        title: (selected.summaries[summaryLang]?.headline || selected.title).slice(0, 180),
      });
      const raw = resp.data as Record<string, unknown>;
      const created = mapApiVideoProject(raw);
      upsertVideoProject(created);
      if (typeof raw.script_notice === 'string' && raw.script_notice) {
        toast.info(raw.script_notice);
      } else {
        toast.success(`Created ${summaryLang.toUpperCase()} Reel project in Video Studio.`);
      }
      navigate(
        `/app/videos?projectId=${encodeURIComponent(created.id)}&articleId=${encodeURIComponent(selected.id)}&lang=${summaryLang}`
      );
    } catch (err) {
      toast.error(extractApiError(err, 'Failed to create Reel project. Check Django logs and try again.').message);
    } finally {
      setBusyAction(null);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-display text-2xl font-bold tracking-tight">Editorial Newsroom</h1>
          <p className="text-sm text-slate-500 mt-1">
            Review multi-source corroboration, edit headlines, inspect EN / TA / HI summaries, and approve stories for publishing.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <div className="relative">
            <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search headlines..."
              className="pl-9 pr-3 py-2 w-56 rounded-lg border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] text-xs focus:outline-none focus:ring-2 focus:ring-[#3B82F6]"
            />
          </div>
          <div className="flex items-center gap-1 p-1 rounded-lg bg-slate-100 dark:bg-[#0F1624] border border-slate-200 dark:border-[#1F2A40]">
            {[
              { id: 'all', label: 'All' },
              { id: 'approved', label: 'Approved' },
              { id: 'pending', label: 'Pending' },
              { id: 'needs_review', label: 'Needs review' },
            ].map((tab) => (
              <button
                key={tab.id}
                onClick={() => setStatusFilter(tab.id as typeof statusFilter)}
                className={`px-3 py-1.5 rounded-md text-xs font-medium whitespace-nowrap transition-colors ${
                  statusFilter === tab.id
                    ? 'bg-white dark:bg-[#151E30] text-slate-900 dark:text-white shadow-sm'
                    : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white'
                }`}
              >
                {tab.label}
              </button>
            ))}
          </div>
          <button
            disabled={busyAction === 'reclassify' || isDemoMode}
            onClick={async () => {
              setBusyAction('reclassify');
              try {
                const resp = await newspilotApi.news.reclassify();
                const updated = (resp.data as { updated?: number }).updated ?? 0;
                await useAppStore.getState().hydrateWorkspaceData();
                toast.success(`Reclassified ${updated} article${updated === 1 ? '' : 's'} using source & content rules.`);
              } catch (err) {
                toast.error(extractApiError(err, 'Failed to reclassify articles.').message);
              } finally {
                setBusyAction(null);
              }
            }}
            className="px-3 py-2 rounded-lg border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] text-xs font-medium hover:bg-slate-100 dark:hover:bg-[#151E30] disabled:opacity-50"
          >
            {busyAction === 'reclassify' ? 'Reclassifying…' : 'Fix categories'}
          </button>
        </div>
      </div>

      <div className="grid lg:grid-cols-12 gap-6 items-start">
        {/* Articles List */}
        <div className="lg:col-span-5 space-y-3">
          {filtered.length === 0 ? (
            <div className="rounded-xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] p-8 text-center text-sm text-slate-500">
              {articles.length === 0
                ? 'No collected articles yet. Add an RSS source and run Collect News.'
                : 'No stories match this filter.'}
            </div>
          ) : (
            filtered.map((art) => (
              <button
                key={art.id}
                onClick={() => {
                  setSelectedId(art.id);
                  setEditingTitle(false);
                  setManualPublisherUrl('');
                }}
                className={`w-full text-left rounded-xl border p-4 transition-colors ${
                  selected?.id === art.id
                    ? 'border-[#3B82F6] bg-white dark:bg-[#0F1624]'
                    : 'border-slate-200 dark:border-[#1F2A40] bg-white/70 dark:bg-[#0F1624]/60 hover:bg-white dark:hover:bg-[#0F1624]'
                }`}
              >
                <div className="flex items-center justify-between gap-2 text-[11px] text-slate-500">
                  <span>
                    {art.category.replace('_', ' ')} · {art.region} · {formatIstTime(art.publishedAt)}
                  </span>
                  <span className="font-mono tabular-nums">{art.rankScore.toFixed(1)}</span>
                </div>
                <h3 className="font-display font-semibold text-sm mt-1.5 leading-snug text-slate-900 dark:text-slate-100">
                  {art.title}
                </h3>
                <div className="flex items-center justify-between gap-2 mt-3 text-xs">
                  <span
                    className={
                      art.isSensitive || art.verificationStatus === 'needs_human_review'
                        ? 'text-amber-600 dark:text-amber-400 font-medium'
                        : art.verificationStatus === 'multiple_sources' || art.verificationStatus === 'approved'
                        ? 'text-emerald-600 dark:text-emerald-400 font-medium'
                        : 'text-slate-500'
                    }
                  >
                    {labelVerification(art.verificationStatus)}
                  </span>
                  <span className="text-slate-400 capitalize">{art.editorialStatus}</span>
                </div>
                <div className="mt-1.5 text-[11px] flex items-center justify-between gap-2">
                  <span className={getImageStatusInfo(art).className}>{getImageStatusInfo(art).label}</span>
                </div>
              </button>
            ))
          )}
        </div>

        {/* Review Detail Panel */}
        <div className="lg:col-span-7 rounded-xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] overflow-hidden">
          {selected ? (
            <div>
              {selected.imageUrl ? (
                <div className="relative h-56 w-full overflow-hidden border-b border-slate-200 dark:border-[#1F2A40]">
                  <img
                    src={selected.imageUrl}
                    alt={selected.title}
                    referrerPolicy="no-referrer"
                    className="w-full h-full object-cover"
                  />
                  <div className="absolute inset-0 bg-gradient-to-t from-black/75 via-transparent to-transparent" />
                  <div className="absolute bottom-3 left-5 right-5 flex items-center justify-between gap-3">
                    <p className="text-[11px] text-slate-200 truncate">
                      {selected.imageLicense || 'Verify source image rights'}
                    </p>
                    <span className={`text-[11px] font-medium shrink-0 ${getImageStatusInfo(selected).className}`}>
                      {getImageStatusInfo(selected).label}
                    </span>
                  </div>
                </div>
              ) : (
                <div className="px-6 py-4 border-b border-slate-200 dark:border-[#1F2A40] bg-slate-50 dark:bg-[#090D16] space-y-2.5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2 text-xs">
                      <ImageOff className="w-4 h-4 text-amber-500 shrink-0" />
                      <span className={`font-medium ${getImageStatusInfo(selected).className}`}>
                        {getImageStatusInfo(selected).label}
                      </span>
                    </div>
                    {!isDemoMode && (
                      <button
                        disabled={busyAction !== null}
                        onClick={() => void handleRetryImage(false)}
                        className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md border border-slate-300 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] text-[11px] font-medium hover:bg-slate-100 dark:hover:bg-[#151E30] disabled:opacity-50"
                      >
                        <RefreshCw className={`w-3 h-3 ${busyAction === 'retry-image' ? 'animate-spin' : ''}`} />
                        <span>{busyAction === 'retry-image' ? 'Retrying…' : 'Retry image'}</span>
                      </button>
                    )}
                  </div>
                  {selected.imageError && (
                    <p className="text-[11px] text-slate-500 dark:text-slate-400">{selected.imageError}</p>
                  )}
                  {!isDemoMode && (
                    <div className="flex items-center gap-2">
                      <input
                        value={manualPublisherUrl}
                        onChange={(e) => setManualPublisherUrl(e.target.value)}
                        placeholder="Optional: paste direct HTTPS publisher article URL..."
                        className="flex-1 rounded-md border border-slate-300 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] px-2.5 py-1.5 text-[11px] focus:outline-none focus:ring-2 focus:ring-[#3B82F6]"
                      />
                      <button
                        disabled={busyAction !== null || !manualPublisherUrl.trim()}
                        onClick={() => void handleRetryImage(true)}
                        className="px-2.5 py-1.5 rounded-md bg-[#3B82F6] text-white text-[11px] font-medium disabled:opacity-50"
                      >
                        Resolve & fetch
                      </button>
                    </div>
                  )}
                </div>
              )}

              <ImageRightsPanel
                article={selected}
                isDemoMode={isDemoMode}
                onArticleUpdated={(updated) => upsertArticle(updated)}
              />

              <div className="p-6 space-y-6">
                <div className="space-y-2">
                  <p className="text-xs text-slate-500">
                    {selected.publisher} · {selected.corroboratingSources.length} corroborating source(s) ·{' '}
                    {labelVerification(selected.verificationStatus)}
                  </p>
                  {editingTitle ? (
                    <div className="flex items-center gap-2">
                      <input
                        value={draftTitle}
                        onChange={(e) => setDraftTitle(e.target.value)}
                        className="flex-1 rounded-lg border border-slate-300 dark:border-[#1F2A40] bg-transparent px-3 py-2 text-sm font-semibold"
                      />
                      <button
                        disabled={busyAction === 'title'}
                        onClick={() => void handleSaveTitle()}
                        className="px-3 py-2 rounded-lg bg-[#3B82F6] text-white text-xs font-semibold disabled:opacity-60"
                      >
                        {busyAction === 'title' ? 'Saving…' : 'Save'}
                      </button>
                      <button
                        onClick={() => setEditingTitle(false)}
                        className="px-2.5 py-2 rounded-lg border border-slate-200 dark:border-[#1F2A40] text-xs"
                      >
                        Cancel
                      </button>
                    </div>
                  ) : (
                    <div className="flex items-start justify-between gap-4">
                      <h2 className="font-display text-xl font-bold leading-snug">{selected.title}</h2>
                      <button
                        onClick={() => {
                          setDraftTitle(selected.title);
                          setEditingTitle(true);
                        }}
                        className="text-xs text-[#3B82F6] hover:underline shrink-0"
                      >
                        Edit headline
                      </button>
                    </div>
                  )}
                  <p className="text-sm text-slate-600 dark:text-slate-400 leading-relaxed">{selected.excerpt}</p>
                </div>

                {selected.isSensitive && (
                  <div className="rounded-lg border border-amber-500/30 bg-amber-50 dark:bg-amber-500/10 p-4 text-xs text-amber-800 dark:text-amber-200">
                    Sensitive topic detected ({selected.sensitiveReasons?.join(', ') || 'editorial policy'}). Automatic publishing is blocked until a human editor approves multi-source verification.
                  </div>
                )}

                {/* Multilingual AI Summary Tabs */}
                <div className="space-y-3 pt-4 border-t border-slate-200 dark:border-[#1F2A40]">
                  <div className="flex items-center justify-between gap-4">
                    <h3 className="text-sm font-semibold">Structured editorial summary</h3>
                    <div className="flex items-center gap-1 p-1 rounded-lg bg-slate-100 dark:bg-[#090D16]">
                      {(['en', 'ta', 'hi'] as LanguageCode[]).map((lang) => (
                        <button
                          key={lang}
                          onClick={() => setSummaryLang(lang)}
                          className={`px-2.5 py-1 rounded text-xs font-medium uppercase ${
                            summaryLang === lang
                              ? 'bg-white dark:bg-[#151E30] text-slate-900 dark:text-white shadow-sm'
                              : 'text-slate-500'
                          }`}
                        >
                          {lang}
                        </button>
                      ))}
                    </div>
                  </div>
                  {activeSummary ? (
                    <div className="space-y-2 text-sm">
                      <p className="font-semibold text-slate-900 dark:text-slate-100">{activeSummary.headline}</p>
                      <p className="text-slate-600 dark:text-slate-400 leading-relaxed">{activeSummary.summary}</p>
                      {activeSummary.keyFacts.length > 0 && (
                        <ul className="list-disc pl-5 text-xs text-slate-500 space-y-1 pt-1">
                          {activeSummary.keyFacts.map((fact) => (
                            <li key={fact}>{fact}</li>
                          ))}
                        </ul>
                      )}
                      {activeSummary.caption && (
                        <div className="mt-2 p-3 rounded-lg bg-slate-50 dark:bg-[#090D16] border border-slate-200 dark:border-[#1F2A40] text-xs space-y-1">
                          <p className="font-semibold text-slate-500">Saved Instagram caption</p>
                          <p className="text-slate-700 dark:text-slate-300">{activeSummary.caption}</p>
                          {activeSummary.hashtags.length > 0 && (
                            <p className="font-mono text-[#3B82F6]">{activeSummary.hashtags.join(' ')}</p>
                          )}
                        </div>
                      )}
                    </div>
                  ) : (
                    <div className="rounded-lg border border-dashed border-slate-300 dark:border-[#1F2A40] p-4 flex flex-wrap items-center justify-between gap-3 text-xs text-slate-500">
                      <span>No {summaryLang.toUpperCase()} summary saved yet for this story.</span>
                      <button
                        disabled={busyAction === 'summarize' || isDemoMode}
                        onClick={() => void handleGenerateSummary(summaryLang)}
                        className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[#3B82F6] text-white font-semibold disabled:opacity-50"
                      >
                        <Sparkles className="w-3.5 h-3.5" />
                        <span>{busyAction === 'summarize' ? 'Generating…' : `Generate ${summaryLang.toUpperCase()} summary`}</span>
                      </button>
                    </div>
                  )}
                </div>

                {/* Corroborating Sources */}
                <div className="space-y-2 pt-4 border-t border-slate-200 dark:border-[#1F2A40]">
                  <div className="flex items-center justify-between">
                    <h3 className="text-xs font-semibold text-slate-500">Corroborating sources</h3>
                    {!isDemoMode && (
                      <button
                        disabled={busyAction === 'verify'}
                        onClick={() => void handleVerify()}
                        className="inline-flex items-center gap-1 text-xs text-[#3B82F6] hover:underline disabled:opacity-50"
                      >
                        <ShieldCheck className="w-3.5 h-3.5" />
                        <span>{busyAction === 'verify' ? 'Verifying…' : 'Run verification'}</span>
                      </button>
                    )}
                  </div>
                  <div className="space-y-1.5">
                    {selected.corroboratingSources.length === 0 ? (
                      <a
                        href={selected.url}
                        target="_blank"
                        rel="noreferrer"
                        className="flex items-center justify-between text-xs text-[#3B82F6] hover:underline"
                      >
                        <span>Primary source: {selected.publisher}</span>
                        <ExternalLink className="w-3.5 h-3.5" />
                      </a>
                    ) : (
                      selected.corroboratingSources.map((src, i) => (
                        <a
                          key={`${src.url}-${i}`}
                          href={src.url}
                          target="_blank"
                          rel="noreferrer"
                          className="flex items-center justify-between text-xs text-[#3B82F6] hover:underline"
                        >
                          <span>{src.publisher}</span>
                          <ExternalLink className="w-3.5 h-3.5" />
                        </a>
                      ))
                    )}
                  </div>
                </div>

                {/* Actions */}
                <div className="flex flex-wrap items-center gap-3 pt-4 border-t border-slate-200 dark:border-[#1F2A40]">
                  <button
                    disabled={busyAction !== null}
                    onClick={() => void handleApprove()}
                    className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-emerald-600 text-white text-xs font-semibold hover:bg-emerald-700 transition-colors disabled:opacity-60"
                  >
                    <CheckCircle2 className="w-3.5 h-3.5" />
                    <span>{busyAction === 'approve' ? 'Approving…' : 'Approve'}</span>
                  </button>
                  <button
                    disabled={busyAction !== null}
                    onClick={() => void handleReject()}
                    className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg border border-red-500/30 text-red-600 dark:text-red-400 text-xs font-semibold hover:bg-red-500/10 transition-colors disabled:opacity-60"
                  >
                    <XCircle className="w-3.5 h-3.5" />
                    <span>{busyAction === 'reject' ? 'Rejecting…' : 'Reject'}</span>
                  </button>
                  <button
                    onClick={() => navigate(`/app/templates?articleId=${encodeURIComponent(selected.id)}&lang=${summaryLang}`)}
                    className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg border border-slate-200 dark:border-[#1F2A40] text-xs font-medium hover:bg-slate-100 dark:hover:bg-[#151E30]"
                  >
                    <Layers className="w-3.5 h-3.5" />
                    <span>Generate graphic</span>
                  </button>
                  <button
                    disabled={busyAction !== null}
                    onClick={() => void handleGenerateReel()}
                    title={
                      selected.editorialStatus === 'approved'
                        ? 'Create a Reel project in Django and open Video Studio'
                        : 'Approve this article first to generate a Reel'
                    }
                    className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg border border-slate-200 dark:border-[#1F2A40] text-xs font-medium hover:bg-slate-100 dark:hover:bg-[#151E30] disabled:opacity-60"
                  >
                    <Film className="w-3.5 h-3.5" />
                    <span>{busyAction === 'reel' ? 'Creating Reel…' : 'Generate Reel'}</span>
                  </button>
                </div>
              </div>
            </div>
          ) : (
            <div className="p-12 text-center text-sm text-slate-500">Select an article to review.</div>
          )}
        </div>
      </div>
    </div>
  );
}
