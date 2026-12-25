import { useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { CheckCircle2, ExternalLink, Film, Layers, Search, XCircle } from 'lucide-react';
import { toast } from 'sonner';
import { useAppStore } from '../stores/useAppStore';
import type { LanguageCode, NewsArticle } from '../types';
import { formatIstTime, labelVerification } from '../utils/cn';

export function NewsEditorialPage() {
  const { articles, approveArticle, rejectArticle, updateArticleHeadline } = useAppStore();
  const [search, setSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState<'all' | 'approved' | 'pending' | 'needs_review'>('all');
  const [selectedId, setSelectedId] = useState<string>(articles[0]?.id ?? '');
  const [summaryLang, setSummaryLang] = useState<LanguageCode>('en');
  const [editingTitle, setEditingTitle] = useState(false);
  const [draftTitle, setDraftTitle] = useState('');
  const navigate = useNavigate();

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
        </div>
      </div>

      <div className="grid lg:grid-cols-12 gap-6 items-start">
        {/* Articles List */}
        <div className="lg:col-span-5 space-y-3">
          {filtered.length === 0 ? (
            <div className="rounded-xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] p-8 text-center text-sm text-slate-500">
              No stories match this filter.
            </div>
          ) : (
            filtered.map((art) => (
              <button
                key={art.id}
                onClick={() => {
                  setSelectedId(art.id);
                  setEditingTitle(false);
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
              </button>
            ))
          )}
        </div>

        {/* Review Detail Panel */}
        <div className="lg:col-span-7 rounded-xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] overflow-hidden">
          {selected ? (
            <div>
              {selected.imageUrl && (
                <div className="relative h-56 w-full overflow-hidden border-b border-slate-200 dark:border-[#1F2A40]">
                  <img
                    src={selected.imageUrl}
                    alt={selected.title}
                    referrerPolicy="no-referrer"
                    className="w-full h-full object-cover"
                  />
                  <div className="absolute inset-0 bg-gradient-to-t from-black/75 via-transparent to-transparent" />
                  <p className="absolute bottom-3 left-5 text-[11px] text-slate-200">
                    {selected.imageLicense}
                  </p>
                </div>
              )}

              <div className="p-6 space-y-6">
                <div className="space-y-2">
                  <p className="text-xs text-slate-500">
                    {selected.publisher} · {selected.corroboratingSources.length} source(s) ·{' '}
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
                        onClick={() => {
                          updateArticleHeadline(selected.id, draftTitle);
                          setEditingTitle(false);
                          toast.success('Headline updated.');
                        }}
                        className="px-3 py-2 rounded-lg bg-[#3B82F6] text-white text-xs font-semibold"
                      >
                        Save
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
                    Sensitive topic detected ({selected.sensitiveReasons?.join(', ')}). Automatic publishing is blocked until a human editor approves multi-source verification.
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
                  <div className="space-y-2 text-sm">
                    <p className="font-semibold text-slate-900 dark:text-slate-100">
                      {selected.summaries[summaryLang].headline}
                    </p>
                    <p className="text-slate-600 dark:text-slate-400 leading-relaxed">
                      {selected.summaries[summaryLang].summary}
                    </p>
                    <ul className="list-disc pl-5 text-xs text-slate-500 space-y-1 pt-1">
                      {selected.summaries[summaryLang].keyFacts.map((fact) => (
                        <li key={fact}>{fact}</li>
                      ))}
                    </ul>
                  </div>
                </div>

                {/* Corroborating Sources */}
                <div className="space-y-2 pt-4 border-t border-slate-200 dark:border-[#1F2A40]">
                  <h3 className="text-xs font-semibold text-slate-500">Corroborating sources</h3>
                  <div className="space-y-1.5">
                    {selected.corroboratingSources.map((src, i) => (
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
                    ))}
                  </div>
                </div>

                {/* Actions */}
                <div className="flex flex-wrap items-center gap-3 pt-4 border-t border-slate-200 dark:border-[#1F2A40]">
                  <button
                    onClick={() => {
                      approveArticle(selected.id);
                      toast.success('Story approved for publishing.');
                    }}
                    className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-emerald-600 text-white text-xs font-semibold hover:bg-emerald-700 transition-colors"
                  >
                    <CheckCircle2 className="w-3.5 h-3.5" />
                    <span>Approve</span>
                  </button>
                  <button
                    onClick={() => {
                      rejectArticle(selected.id);
                      toast.message('Story rejected.');
                    }}
                    className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg border border-red-500/30 text-red-600 dark:text-red-400 text-xs font-semibold hover:bg-red-500/10 transition-colors"
                  >
                    <XCircle className="w-3.5 h-3.5" />
                    <span>Reject</span>
                  </button>
                  <button
                    onClick={() => navigate('/app/templates')}
                    className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg border border-slate-200 dark:border-[#1F2A40] text-xs font-medium hover:bg-slate-100 dark:hover:bg-[#151E30]"
                  >
                    <Layers className="w-3.5 h-3.5" />
                    <span>Generate graphic</span>
                  </button>
                  <button
                    onClick={() => navigate('/app/videos')}
                    className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg border border-slate-200 dark:border-[#1F2A40] text-xs font-medium hover:bg-slate-100 dark:hover:bg-[#151E30]"
                  >
                    <Film className="w-3.5 h-3.5" />
                    <span>Generate Reel</span>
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
