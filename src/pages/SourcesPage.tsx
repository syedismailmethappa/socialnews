import { useState } from 'react';
import { Plus, Wifi } from 'lucide-react';
import { toast } from 'sonner';
import { useAppStore } from '../stores/useAppStore';
import type { LanguageCode } from '../types';
import { formatIstTime } from '../utils/cn';

export function SourcesPage() {
  const { sources, toggleSourceEnabled, addSource, backendConnected } = useAppStore();
  const [name, setName] = useState('');
  const [url, setUrl] = useState('');
  const [category, setCategory] = useState('india');
  const [language, setLanguage] = useState<LanguageCode>('en');

  const handleAdd = (e: React.FormEvent) => {
    e.preventDefault();
    if (!url.startsWith('https://')) {
      toast.error('Only HTTPS RSS feed URLs are allowed for SSRF protection.');
      return;
    }
    addSource({
      name: name.trim(),
      url: url.trim(),
      type: 'rss',
      category,
      region: 'India',
      language,
      reliabilityTier: 2,
      enabled: true,
      licenseNote: 'Verify publisher copyright terms before enabling auto-publish.',
    });
    setName('');
    setUrl('');
    toast.success('News source added (preview state).');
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
        className="rounded-xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] p-6 grid md:grid-cols-12 gap-4 items-end"
      >
        <div className="md:col-span-3">
          <label className="block text-xs font-medium text-slate-500 mb-1.5">Source name</label>
          <input
            required
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="ISRO Press Feed"
            className="w-full rounded-lg border border-slate-300 dark:border-[#1F2A40] bg-transparent px-3 py-2 text-sm"
          />
        </div>
        <div className="md:col-span-4">
          <label className="block text-xs font-medium text-slate-500 mb-1.5">HTTPS RSS feed URL</label>
          <input
            required
            type="url"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            placeholder="https://example.org/rss.xml"
            className="w-full rounded-lg border border-slate-300 dark:border-[#1F2A40] bg-transparent px-3 py-2 text-sm font-mono text-xs"
          />
        </div>
        <div className="md:col-span-2">
          <label className="block text-xs font-medium text-slate-500 mb-1.5">Category</label>
          <select
            value={category}
            onChange={(e) => setCategory(e.target.value)}
            className="w-full rounded-lg border border-slate-300 dark:border-[#1F2A40] bg-white dark:bg-[#090D16] px-3 py-2 text-sm"
          >
            <option value="india">India</option>
            <option value="tamil_nadu">Tamil Nadu</option>
            <option value="chennai">Chennai</option>
            <option value="ai">AI & Tech</option>
            <option value="business">Business</option>
            <option value="science">Science</option>
            <option value="sports">Sports</option>
          </select>
        </div>
        <div className="md:col-span-1">
          <label className="block text-xs font-medium text-slate-500 mb-1.5">Lang</label>
          <select
            value={language}
            onChange={(e) => setLanguage(e.target.value as LanguageCode)}
            className="w-full rounded-lg border border-slate-300 dark:border-[#1F2A40] bg-white dark:bg-[#090D16] px-2 py-2 text-sm"
          >
            <option value="en">EN</option>
            <option value="ta">TA</option>
            <option value="hi">HI</option>
          </select>
        </div>
        <div className="md:col-span-2">
          <button
            type="submit"
            className="w-full inline-flex items-center justify-center gap-1.5 py-2.5 px-4 rounded-lg bg-[#3B82F6] text-white text-xs font-semibold hover:bg-[#2563EB] transition-colors"
          >
            <Plus className="w-4 h-4" />
            <span>Add source</span>
          </button>
        </div>
      </form>

      {/* Sources Table */}
      <div className="rounded-xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-slate-200 dark:border-[#1F2A40] text-left text-xs text-slate-500">
                <th className="py-3 px-6 font-medium">Publisher</th>
                <th className="py-3 px-4 font-medium">Region / Lang</th>
                <th className="py-3 px-4 font-medium">Last fetch (IST)</th>
                <th className="py-3 px-4 font-medium text-right">Articles</th>
                <th className="py-3 px-6 font-medium text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-[#1F2A40]">
              {sources.map((src) => (
                <tr key={src.id} className="hover:bg-slate-50 dark:hover:bg-[#151E30]/50">
                  <td className="py-4 px-6">
                    <div className="font-medium text-slate-900 dark:text-slate-100">{src.name}</div>
                    <div className="text-xs text-slate-500 truncate max-w-md">{src.licenseNote}</div>
                    {src.lastError && <div className="text-xs text-red-500 mt-1">{src.lastError}</div>}
                  </td>
                  <td className="py-4 px-4 text-xs text-slate-600 dark:text-slate-400">
                    {src.region} · {src.language.toUpperCase()} · Tier {src.reliabilityTier}
                  </td>
                  <td className="py-4 px-4 font-mono text-xs tabular-nums text-slate-500 whitespace-nowrap">
                    {formatIstTime(src.lastFetchedAt)}
                  </td>
                  <td className="py-4 px-4 text-right font-mono text-xs tabular-nums">{src.articlesCollected}</td>
                  <td className="py-4 px-6 text-right space-x-2 whitespace-nowrap">
                    <button
                      onClick={() =>
                        toast.info(
                          backendConnected
                            ? `Testing ${src.name}...`
                            : 'Live RSS connectivity test runs from the Django backend (Preview Mode).'
                        )
                      }
                      className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border border-slate-200 dark:border-[#1F2A40] text-xs hover:bg-slate-100 dark:hover:bg-[#151E30]"
                    >
                      <Wifi className="w-3.5 h-3.5" />
                      <span>Test</span>
                    </button>
                    <button
                      onClick={() => {
                        toggleSourceEnabled(src.id);
                        toast.message(`${src.name} ${src.enabled ? 'disabled' : 'enabled'}.`);
                      }}
                      className={`px-3 py-1.5 rounded-md text-xs font-medium ${
                        src.enabled
                          ? 'bg-emerald-500/10 text-emerald-600 dark:text-emerald-400'
                          : 'bg-slate-200 dark:bg-[#151E30] text-slate-500'
                      }`}
                    >
                      {src.enabled ? 'Active' : 'Paused'}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
