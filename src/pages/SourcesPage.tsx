import { useState } from 'react';
import { Pencil, Plus, Trash2, Wifi, X, Check } from 'lucide-react';
import { toast } from 'sonner';
import { useAppStore, mapApiSource } from '../stores/useAppStore';
import { extractApiError, newspilotApi } from '../services/api';
import type { LanguageCode, NewsSource } from '../types';
import { formatIstTime } from '../utils/cn';

export function SourcesPage() {
  const {
    sources,
    createSource,
    updateSource,
    deleteSource,
    toggleSourceEnabled,
    addSource,
    isDemoMode,
    authStatus,
  } = useAppStore();

  const [name, setName] = useState('');
  const [url, setUrl] = useState('');
  const [category, setCategory] = useState('world');
  const [language, setLanguage] = useState<LanguageCode>('en');
  const [region, setRegion] = useState('Global');
  const [submitting, setSubmitting] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);

  // Inline editing state
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editName, setEditName] = useState('');
  const [editUrl, setEditUrl] = useState('');
  const [editCategory, setEditCategory] = useState('world');
  const [editRegion, setEditRegion] = useState('Global');
  const [editLanguage, setEditLanguage] = useState<LanguageCode>('en');

  const isAuth = authStatus === 'authenticated';

  const handleAdd = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmedName = name.trim();
    const trimmedUrl = url.trim();
    if (!trimmedName) {
      toast.error('Enter a source name.');
      return;
    }
    if (!trimmedUrl.startsWith('https://')) {
      toast.error('Only HTTPS RSS feed URLs are allowed for SSRF protection.');
      return;
    }

    if (isDemoMode) {
      addSource({
        name: trimmedName,
        url: trimmedUrl,
        type: 'rss',
        category,
        region,
        language,
        reliabilityTier: 2,
        enabled: true,
        licenseNote: 'Demo sample source (not saved to database).',
      });
      setName('');
      setUrl('');
      toast.message('Added to isolated Demo Mode state.');
      return;
    }

    if (!isAuth) {
      toast.error('Sign in to save news sources.');
      return;
    }

    setSubmitting(true);
    try {
      const res = await createSource({
        name: trimmedName,
        url: trimmedUrl,
        source_type: 'rss',
        category,
        region: region.trim() || 'Global',
        language,
        reliability_tier: 2,
        enabled: true,
        license_note: 'Verify publisher copyright terms before enabling auto-publish.',
      });
      if (!res.ok) {
        toast.error(res.error?.message || 'Failed to add news source.');
        return;
      }
      setName('');
      setUrl('');
      toast.success(`Saved "${res.data?.name || trimmedName}" to database.`);
    } finally {
      setSubmitting(false);
    }
  };

  const startEdit = (src: NewsSource) => {
    setEditingId(src.id);
    setEditName(src.name);
    setEditUrl(src.url);
    setEditCategory(src.category);
    setEditRegion(src.region || 'Global');
    setEditLanguage(src.language);
  };

  const handleSaveEdit = async (src: NewsSource) => {
    if (!editName.trim()) {
      toast.error('Source name cannot be empty.');
      return;
    }
    if (!editUrl.trim().startsWith('https://')) {
      toast.error('Only HTTPS RSS feed URLs are allowed.');
      return;
    }
    if (isDemoMode) {
      toast.info('Edits in Demo Mode are not persisted to Django.');
      setEditingId(null);
      return;
    }
    setBusyId(src.id);
    try {
      const res = await updateSource(src.id, {
        name: editName.trim(),
        url: editUrl.trim(),
        category: editCategory,
        region: editRegion.trim() || 'Global',
        language: editLanguage,
      });
      if (!res.ok) {
        toast.error(res.error?.message || 'Failed to update source.');
        return;
      }
      setEditingId(null);
      toast.success('Source updated.');
    } finally {
      setBusyId(null);
    }
  };

  const handleToggleEnabled = async (src: NewsSource) => {
    if (isDemoMode) {
      toggleSourceEnabled(src.id);
      toast.message(`${src.name} ${src.enabled ? 'paused' : 'enabled'} (demo state).`);
      return;
    }
    setBusyId(src.id);
    try {
      const res = await updateSource(src.id, { enabled: !src.enabled });
      if (!res.ok) {
        toast.error(res.error?.message || 'Failed to update source status.');
        return;
      }
      toast.success(`${src.name} ${!src.enabled ? 'enabled' : 'paused'}.`);
    } finally {
      setBusyId(null);
    }
  };

  const handleTest = async (src: NewsSource) => {
    if (isDemoMode) {
      toast.info('Live RSS connectivity test runs against Django when signed in.');
      return;
    }
    setBusyId(src.id);
    try {
      const resp = await newspilotApi.sources.testConnectivity(src.id);
      if (resp.data?.source) {
        const updated = mapApiSource(resp.data.source as Record<string, unknown>);
        useAppStore.getState().setSources(
          useAppStore.getState().sources.map((s) => (s.id === src.id ? updated : s))
        );
      }
      const stats = resp.data?.stats as { collected?: number; duplicates?: number } | undefined;
      toast.success(
        `Connected to ${src.name} — collected ${stats?.collected ?? 0}, skipped ${stats?.duplicates ?? 0} duplicates.`
      );
      await useAppStore.getState().hydrateWorkspaceData();
    } catch (err) {
      const parsed = extractApiError(err, `Connectivity check failed for ${src.name}.`);
      toast.error(parsed.message);
    } finally {
      setBusyId(null);
    }
  };

  const handleDelete = async (src: NewsSource) => {
    if (isDemoMode) {
      useAppStore.getState().setSources(sources.filter((s) => s.id !== src.id));
      toast.message(`Removed ${src.name} from demo state.`);
      return;
    }
    setBusyId(src.id);
    try {
      const res = await deleteSource(src.id);
      if (!res.ok) {
        toast.error(res.error?.message || 'Failed to delete news source.');
        return;
      }
      toast.success(`Deleted "${src.name}".`);
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div className="space-y-8">
      <div>
        <h1 className="font-display text-2xl font-bold tracking-tight">News Sources</h1>
        <p className="text-sm text-slate-500 mt-1">
          Configure trusted RSS feeds and official government press release channels. Every URL enforces HTTPS and SSRF IP validation on Django.
        </p>
      </div>

      {/* Add Source Form */}
      <form
        onSubmit={handleAdd}
        className="rounded-xl border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] p-6 grid md:grid-cols-12 gap-4 items-end"
      >
        <div className="md:col-span-3">
          <label className="block text-xs font-medium text-slate-500 mb-1.5">Source name</label>
          <input
            required
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="ISRO Press Feed"
            disabled={submitting}
            className="w-full rounded-lg border border-slate-300 dark:border-[#1E325C] bg-transparent px-3 py-2 text-sm"
          />
        </div>
        <div className="md:col-span-3">
          <label className="block text-xs font-medium text-slate-500 mb-1.5">HTTPS RSS feed URL</label>
          <input
            required
            type="url"
            value={url}
            onChange={(e) => {
              const nextUrl = e.target.value;
              setUrl(nextUrl);
              if (/world|bbc\.co|bbci\.co|reuters\.com\/world|aljazeera/i.test(nextUrl) && region === 'India') {
                setRegion('Global');
                setCategory('world');
              }
            }}
            placeholder="https://feeds.bbci.co.uk/news/world/rss.xml"
            disabled={submitting}
            className="w-full rounded-lg border border-slate-300 dark:border-[#1E325C] bg-transparent px-3 py-2 font-mono text-xs"
          />
        </div>
        <div className="md:col-span-2">
          <label className="block text-xs font-medium text-slate-500 mb-1.5">Category</label>
          <select
            value={category}
            onChange={(e) => setCategory(e.target.value)}
            disabled={submitting}
            className="w-full rounded-lg border border-slate-300 dark:border-[#1E325C] bg-white dark:bg-[#081225] px-2.5 py-2 text-sm"
          >
            <option value="world">World</option>
            <option value="breaking">Breaking</option>
            <option value="india">India</option>
            <option value="tamil_nadu">Tamil Nadu</option>
            <option value="technology">AI & Tech</option>
            <option value="business">Business</option>
            <option value="science">Science</option>
            <option value="sports">Sports</option>
            <option value="editorial">Editorial</option>
          </select>
        </div>
        <div className="md:col-span-1">
          <label className="block text-xs font-medium text-slate-500 mb-1.5">Region</label>
          <input
            value={region}
            onChange={(e) => setRegion(e.target.value)}
            placeholder="Global"
            disabled={submitting}
            className="w-full rounded-lg border border-slate-300 dark:border-[#1E325C] bg-transparent px-2 py-2 text-xs"
          />
        </div>
        <div className="md:col-span-1">
          <label className="block text-xs font-medium text-slate-500 mb-1.5">Lang</label>
          <select
            value={language}
            onChange={(e) => setLanguage(e.target.value as LanguageCode)}
            disabled={submitting}
            className="w-full rounded-lg border border-slate-300 dark:border-[#1E325C] bg-white dark:bg-[#081225] px-2 py-2 text-sm"
          >
            <option value="en">EN</option>
            <option value="ta">TA</option>
            <option value="hi">HI</option>
          </select>
        </div>
        <div className="md:col-span-2">
          <button
            type="submit"
            disabled={submitting}
            className="w-full inline-flex items-center justify-center gap-1.5 py-2.5 px-4 rounded-lg bg-[#1259E8] text-white text-xs font-semibold hover:bg-[#0F49BD] transition-colors disabled:opacity-60"
          >
            <Plus className="w-4 h-4" />
            <span>{submitting ? 'Saving…' : 'Add source'}</span>
          </button>
        </div>
      </form>

      {/* Sources Table */}
      <div className="rounded-xl border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-slate-200 dark:border-[#1E325C] text-left text-xs text-slate-500">
                <th className="py-3 px-6 font-medium">Publisher</th>
                <th className="py-3 px-4 font-medium">Region / Lang</th>
                <th className="py-3 px-4 font-medium">Last fetch (IST)</th>
                <th className="py-3 px-4 font-medium text-right">Articles</th>
                <th className="py-3 px-6 font-medium text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-[#1E325C]">
              {sources.length === 0 ? (
                <tr>
                  <td colSpan={5} className="py-10 px-6 text-center text-sm text-slate-500">
                    No RSS sources configured for this workspace yet. Add an HTTPS RSS feed above.
                  </td>
                </tr>
              ) : (
                sources.map((src) => {
                  const isEditing = editingId === src.id;
                  const isBusy = busyId === src.id;
                  return (
                    <tr key={src.id} className="hover:bg-slate-50 dark:hover:bg-[#132548]/50">
                      <td className="py-4 px-6">
                        {isEditing ? (
                          <div className="space-y-2 max-w-md">
                            <input
                              value={editName}
                              onChange={(e) => setEditName(e.target.value)}
                              className="w-full rounded border border-slate-300 dark:border-[#1E325C] bg-transparent px-2.5 py-1.5 text-xs font-medium"
                            />
                            <input
                              value={editUrl}
                              onChange={(e) => setEditUrl(e.target.value)}
                              className="w-full rounded border border-slate-300 dark:border-[#1E325C] bg-transparent px-2.5 py-1.5 font-mono text-[11px]"
                            />
                          </div>
                        ) : (
                          <>
                            <div className="font-medium text-slate-900 dark:text-slate-100">{src.name}</div>
                            <div className="text-[11px] font-mono text-slate-400 truncate max-w-md">{src.url}</div>
                            {src.lastError && <div className="text-xs text-red-500 mt-1">{src.lastError}</div>}
                          </>
                        )}
                      </td>
                      <td className="py-4 px-4 text-xs text-slate-600 dark:text-slate-400">
                        {isEditing ? (
                          <div className="flex flex-wrap gap-1.5">
                            <select
                              value={editCategory}
                              onChange={(e) => setEditCategory(e.target.value)}
                              className="rounded border border-slate-300 dark:border-[#1E325C] bg-white dark:bg-[#081225] px-1.5 py-1 text-xs"
                            >
                              <option value="world">World</option>
                              <option value="breaking">Breaking</option>
                              <option value="india">India</option>
                              <option value="tamil_nadu">Tamil Nadu</option>
                              <option value="technology">AI & Tech</option>
                              <option value="business">Business</option>
                              <option value="science">Science</option>
                              <option value="sports">Sports</option>
                              <option value="editorial">Editorial</option>
                            </select>
                            <input
                              value={editRegion}
                              onChange={(e) => setEditRegion(e.target.value)}
                              placeholder="Region"
                              className="w-24 rounded border border-slate-300 dark:border-[#1E325C] bg-transparent px-1.5 py-1 text-xs"
                            />
                            <select
                              value={editLanguage}
                              onChange={(e) => setEditLanguage(e.target.value as LanguageCode)}
                              className="rounded border border-slate-300 dark:border-[#1E325C] bg-white dark:bg-[#081225] px-1.5 py-1 text-xs"
                            >
                              <option value="en">EN</option>
                              <option value="ta">TA</option>
                              <option value="hi">HI</option>
                            </select>
                          </div>
                        ) : (
                          <>
                            {src.region} · {src.category} · {src.language.toUpperCase()} · Tier {src.reliabilityTier}
                          </>
                        )}
                      </td>
                      <td className="py-4 px-4 font-mono text-xs tabular-nums text-slate-500 whitespace-nowrap">
                        {src.lastFetchedAt ? formatIstTime(src.lastFetchedAt) : 'Never fetched'}
                      </td>
                      <td className="py-4 px-4 text-right font-mono text-xs tabular-nums">{src.articlesCollected}</td>
                      <td className="py-4 px-6 text-right space-x-1.5 whitespace-nowrap">
                        {isEditing ? (
                          <>
                            <button
                              disabled={isBusy}
                              onClick={() => void handleSaveEdit(src)}
                              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md bg-[#1259E8] text-white text-xs font-medium disabled:opacity-60"
                            >
                              <Check className="w-3.5 h-3.5" />
                              <span>Save</span>
                            </button>
                            <button
                              onClick={() => setEditingId(null)}
                              className="inline-flex items-center gap-1 px-2 py-1.5 rounded-md border border-slate-200 dark:border-[#1E325C] text-xs"
                            >
                              <X className="w-3.5 h-3.5" />
                            </button>
                          </>
                        ) : (
                          <>
                            <button
                              disabled={isBusy}
                              onClick={() => void handleTest(src)}
                              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border border-slate-200 dark:border-[#1E325C] text-xs hover:bg-slate-100 dark:hover:bg-[#132548] disabled:opacity-60"
                            >
                              <Wifi className="w-3.5 h-3.5" />
                              <span>Test</span>
                            </button>
                            <button
                              disabled={isBusy}
                              onClick={() => startEdit(src)}
                              className="inline-flex items-center gap-1 px-2 py-1.5 rounded-md border border-slate-200 dark:border-[#1E325C] text-xs hover:bg-slate-100 dark:hover:bg-[#132548] disabled:opacity-60"
                              title="Edit source"
                            >
                              <Pencil className="w-3.5 h-3.5" />
                            </button>
                            <button
                              disabled={isBusy}
                              onClick={() => void handleToggleEnabled(src)}
                              className={`px-2.5 py-1.5 rounded-md text-xs font-medium disabled:opacity-60 ${
                                src.enabled
                                  ? 'bg-emerald-500/10 text-emerald-600 dark:text-emerald-400'
                                  : 'bg-slate-200 dark:bg-[#132548] text-slate-500'
                              }`}
                            >
                              {src.enabled ? 'Active' : 'Paused'}
                            </button>
                            <button
                              disabled={isBusy}
                              onClick={() => void handleDelete(src)}
                              className="inline-flex items-center gap-1 px-2 py-1.5 rounded-md border border-red-500/25 text-red-600 dark:text-red-400 text-xs hover:bg-red-500/10 disabled:opacity-60"
                              title="Delete source"
                            >
                              <Trash2 className="w-3.5 h-3.5" />
                            </button>
                          </>
                        )}
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
