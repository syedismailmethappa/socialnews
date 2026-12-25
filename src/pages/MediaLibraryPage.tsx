import { useState } from 'react';
import { Trash2, Upload } from 'lucide-react';
import { toast } from 'sonner';
import { useAppStore } from '../stores/useAppStore';

export function MediaLibraryPage() {
  const { mediaAssets, deleteMediaAsset, backendConnected } = useAppStore();
  const [filter, setFilter] = useState<'all' | 'image' | 'video' | 'audio'>('all');

  const items = mediaAssets.filter((m) => filter === 'all' || m.assetType === filter);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-display text-2xl font-bold tracking-tight">Media Library</h1>
          <p className="text-sm text-slate-500 mt-1">
            Centralized Cloudinary-backed assets with license and attribution tracking.
          </p>
        </div>
        <button
          onClick={() =>
            toast.info(
              backendConnected
                ? 'Select a file to upload to Cloudinary.'
                : 'Uploads to Cloudinary require connecting the Django backend (Preview Mode).'
            )
          }
          className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-[#3B82F6] text-white text-xs font-semibold hover:bg-[#2563EB]"
        >
          <Upload className="w-3.5 h-3.5" />
          <span>Upload media</span>
        </button>
      </div>

      <div className="flex items-center gap-1 p-1 w-fit rounded-lg bg-slate-100 dark:bg-[#0F1624] border border-slate-200 dark:border-[#1F2A40]">
        {(['all', 'image', 'video', 'audio'] as const).map((t) => (
          <button
            key={t}
            onClick={() => setFilter(t)}
            className={`px-3 py-1.5 rounded-md text-xs font-medium capitalize ${
              filter === t ? 'bg-white dark:bg-[#151E30] text-slate-900 dark:text-white shadow-sm' : 'text-slate-500'
            }`}
          >
            {t}
          </button>
        ))}
      </div>

      <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-5">
        {items.map((item) => (
          <div key={item.id} className="rounded-xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] overflow-hidden flex flex-col">
            {item.url ? (
              <div className="h-44 bg-slate-900 overflow-hidden">
                <img src={item.url} alt={item.title} referrerPolicy="no-referrer" className="w-full h-full object-cover" />
              </div>
            ) : (
              <div className="h-44 bg-slate-100 dark:bg-[#090D16] flex items-center justify-center text-xs font-mono text-slate-500 uppercase">
                {item.assetType} · {item.duration || item.dimensions}
              </div>
            )}
            <div className="p-4 flex-1 flex flex-col justify-between space-y-3">
              <div>
                <h3 className="font-medium text-sm text-slate-900 dark:text-slate-100">{item.title}</h3>
                <p className="text-xs text-slate-500 mt-1">
                  {item.dimensions} · {item.fileSize} · {item.isAiGenerated ? 'AI-generated' : 'Uploaded'}
                </p>
                <p className="text-[11px] text-slate-400 mt-1">{item.license}</p>
              </div>
              <div className="flex items-center justify-end">
                <button
                  onClick={() => {
                    deleteMediaAsset(item.id);
                    toast.message('Removed asset from preview library.');
                  }}
                  className="inline-flex items-center gap-1 text-xs text-red-500 hover:underline"
                >
                  <Trash2 className="w-3.5 h-3.5" />
                  <span>Delete</span>
                </button>
              </div>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
