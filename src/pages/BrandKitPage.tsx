import { useState } from 'react';
import { toast } from 'sonner';
import { useAppStore } from '../stores/useAppStore';

export function BrandKitPage() {
  const { brandKit, updateBrandKit, saveBrandKit, isDemoMode } = useAppStore();
  const [saving, setSaving] = useState(false);

  const handleSave = async () => {
    if (isDemoMode) {
      toast.message('Brand kit changes are local only in Demo Mode.');
      return;
    }
    setSaving(true);
    try {
      const res = await saveBrandKit(brandKit);
      if (!res.ok) {
        toast.error(res.error?.message || 'Failed to save brand kit.');
        return;
      }
      toast.success('Brand kit saved to database.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="font-display text-2xl font-bold tracking-tight">Brand Kit</h1>
        <p className="text-sm text-slate-500 mt-1">
          Applied automatically to generated Pillow graphics, carousels, and vertical news videos.
        </p>
      </div>

      <div className="grid lg:grid-cols-12 gap-6 items-start">
        <div className="lg:col-span-7 rounded-xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] p-6 space-y-4">
          <div className="grid sm:grid-cols-2 gap-4">
            <div>
              <label className="block text-xs text-slate-500 mb-1">Brand name</label>
              <input
                value={brandKit.brandName}
                onChange={(e) => updateBrandKit({ brandName: e.target.value })}
                className="w-full rounded-lg border border-slate-300 dark:border-[#1F2A40] bg-transparent px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs text-slate-500 mb-1">Instagram username</label>
              <input
                value={brandKit.instagramUsername}
                onChange={(e) => updateBrandKit({ instagramUsername: e.target.value })}
                placeholder="@yournewsroom"
                className="w-full rounded-lg border border-slate-300 dark:border-[#1F2A40] bg-transparent px-3 py-2 text-sm font-mono"
              />
            </div>
          </div>

          <div className="grid grid-cols-2 sm:grid-cols-4 gap-4">
            {(
              [
                ['primaryColor', 'Primary'],
                ['secondaryColor', 'Secondary'],
                ['accentColor', 'Accent'],
                ['backgroundColor', 'Background'],
              ] as const
            ).map(([key, label]) => (
              <div key={key}>
                <label className="block text-xs text-slate-500 mb-1">{label}</label>
                <input
                  type="color"
                  value={brandKit[key]}
                  onChange={(e) => updateBrandKit({ [key]: e.target.value })}
                  className="w-full h-10 rounded border border-slate-300 dark:border-[#1F2A40] bg-transparent"
                />
              </div>
            ))}
          </div>

          <div>
            <label className="block text-xs text-slate-500 mb-1">Default hashtags (comma separated)</label>
            <input
              value={brandKit.defaultHashtags.join(', ')}
              onChange={(e) =>
                updateBrandKit({
                  defaultHashtags: e.target.value
                    .split(',')
                    .map((s) => s.trim())
                    .filter(Boolean),
                })
              }
              placeholder="#IndiaNews, #DailyBrief"
              className="w-full rounded-lg border border-slate-300 dark:border-[#1F2A40] bg-transparent px-3 py-2 text-xs font-mono"
            />
          </div>

          <button
            disabled={saving}
            onClick={() => void handleSave()}
            className="px-4 py-2 rounded-lg bg-[#3B82F6] text-white text-xs font-semibold hover:bg-[#2563EB] disabled:opacity-60"
          >
            {saving ? 'Saving…' : 'Save brand kit'}
          </button>
        </div>

        {/* Live Brand Preview Card */}
        <div
          className="lg:col-span-5 rounded-xl border border-slate-200 dark:border-[#1F2A40] p-8 text-white space-y-4"
          style={{ backgroundColor: brandKit.primaryColor }}
        >
          <div className="h-1.5 w-14 rounded" style={{ backgroundColor: brandKit.accentColor }} />
          <p className="text-xs opacity-75">LIVE TEMPLATE PREVIEW · {brandKit.instagramUsername || '@handle'}</p>
          <h2 className="font-display text-2xl font-bold leading-snug">
            Chennai Metro Phase 2 opens elevated trial stretch
          </h2>
          <p className="text-sm opacity-75 leading-relaxed">
            Automated brand colors, font pairing, watermark, and default hashtags apply across all daily posts.
          </p>
          <div className="pt-4 border-t border-white/10 text-xs font-mono" style={{ color: brandKit.accentColor }}>
            {brandKit.brandName} · {brandKit.defaultHashtags.slice(0, 3).join(' ')}
          </div>
        </div>
      </div>
    </div>
  );
}
