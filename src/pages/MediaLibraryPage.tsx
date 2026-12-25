import { useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Download, Eye, Layers, RefreshCw, Trash2, Upload, X } from 'lucide-react';
import { toast } from 'sonner';
import { useAppStore, mapApiMediaAsset } from '../stores/useAppStore';
import { extractApiError, newspilotApi } from '../services/api';
import type { LanguageCode, MediaAsset } from '../types';

function extractLanguageFromAttribution(attribution: string): LanguageCode {
  const match = attribution.match(/Lang:\s*(EN|TA|HI)/i);
  if (match) return match[1].toLowerCase() as LanguageCode;
  return 'en';
}

function extractArticleIdFromAttribution(attribution: string): string | null {
  const match = attribution.match(/Article:\s*([0-9a-f-]{8,})/i);
  return match ? match[1] : null;
}

export function MediaLibraryPage() {
  const navigate = useNavigate();
  const { mediaAssets, addMediaAsset, deleteMediaAsset, isDemoMode, authStatus } = useAppStore();
  const [filter, setFilter] = useState<'all' | 'image' | 'video' | 'audio'>('all');
  const [uploading, setUploading] = useState(false);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [regeneratingId, setRegeneratingId] = useState<string | null>(null);
  const [previewItem, setPreviewItem] = useState<MediaAsset | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const items = mediaAssets.filter((m) => filter === 'all' || m.assetType === filter);

  const handleFileSelected = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file) return;
    if (isDemoMode || authStatus !== 'authenticated') {
      toast.info('Uploads to Cloudinary require signing in to Django.');
      return;
    }
    const formData = new FormData();
    formData.append('file', file);
    formData.append('title', file.name);
    const kind = file.type.startsWith('video/')
      ? 'video'
      : file.type.startsWith('audio/')
      ? 'audio'
      : 'image';
    formData.append('asset_type', kind);

    setUploading(true);
    try {
      const resp = await newspilotApi.media.upload(formData);
      addMediaAsset(mapApiMediaAsset(resp.data as Record<string, unknown>));
      toast.success(`Uploaded "${file.name}" to Cloudinary and saved.`);
    } catch (err) {
      toast.error(extractApiError(err, 'Failed to upload media file.').message);
    } finally {
      setUploading(false);
    }
  };

  const handleDelete = async (id: string, title: string) => {
    if (isDemoMode) {
      deleteMediaAsset(id);
      toast.message('Removed asset from Demo Mode state.');
      return;
    }
    setDeletingId(id);
    try {
      await newspilotApi.media.remove(id);
      deleteMediaAsset(id);
      toast.success(`Deleted "${title}".`);
    } catch (err) {
      toast.error(extractApiError(err, 'Failed to delete media asset.').message);
    } finally {
      setDeletingId(null);
    }
  };

  const handleRegenerate = async (item: MediaAsset, articleId: string) => {
    if (isDemoMode) {
      toast.info('Graphic regeneration runs via Django Pillow and Cloudinary when signed in.');
      return;
    }
    const lang = extractLanguageFromAttribution(item.attribution || '');
    setRegeneratingId(item.id);
    try {
      const resp = await newspilotApi.templates.generate({
        article_id: articleId,
        language: lang,
        upload_to_cloudinary: true,
      });
      const data = resp.data as {
        media_asset: Record<string, unknown>;
        template_name: string;
        dimensions: { width: number; height: number };
      };
      addMediaAsset(mapApiMediaAsset(data.media_asset));
      toast.success(`Regenerated ${data.dimensions.width}×${data.dimensions.height} graphic using "${data.template_name}".`);
    } catch (err) {
      toast.error(extractApiError(err, 'Failed to regenerate graphic.').message);
    } finally {
      setRegeneratingId(null);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-display text-2xl font-bold tracking-tight">Media Library</h1>
          <p className="text-sm text-slate-500 mt-1">
            Centralized Cloudinary-backed assets with source attribution, template editing, regeneration, and PNG download.
          </p>
        </div>
        <input
          ref={fileInputRef}
          type="file"
          accept="image/*,video/*,audio/*"
          onChange={(e) => void handleFileSelected(e)}
          className="hidden"
        />
        <button
          disabled={uploading}
          onClick={() => {
            if (isDemoMode) {
              toast.info('Uploads to Cloudinary require signing in to Django.');
              return;
            }
            fileInputRef.current?.click();
          }}
          className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-[#3B82F6] text-white text-xs font-semibold hover:bg-[#2563EB] disabled:opacity-60"
        >
          <Upload className="w-3.5 h-3.5" />
          <span>{uploading ? 'Uploading…' : 'Upload media'}</span>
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

      {items.length === 0 ? (
        <div className="rounded-xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] p-10 text-center text-sm text-slate-500">
          No media assets stored in this workspace yet. Generate a news graphic in Template Studio or upload media above.
        </div>
      ) : (
        <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-5">
          {items.map((item) => {
            const linkedArticleId =
              item.linkedArticleIds?.[0] || extractArticleIdFromAttribution(item.attribution || '');
            const lang = extractLanguageFromAttribution(item.attribution || '');

            return (
              <div
                key={item.id}
                className="rounded-xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] overflow-hidden flex flex-col"
              >
                {item.url && item.assetType === 'image' ? (
                  <button
                    onClick={() => setPreviewItem(item)}
                    className="h-52 bg-slate-900 overflow-hidden group relative text-left"
                  >
                    <img
                      src={item.url}
                      alt={item.title}
                      referrerPolicy="no-referrer"
                      className="w-full h-full object-contain bg-slate-950"
                    />
                    <span className="opacity-0 group-hover:opacity-100 transition-opacity absolute inset-0 bg-black/40 flex items-center justify-center text-white text-xs font-medium gap-1.5">
                      <Eye className="w-4 h-4" /> Preview
                    </span>
                  </button>
                ) : item.url && item.assetType === 'video' ? (
                  <div className="h-52 bg-slate-900 overflow-hidden">
                    <video src={item.url} controls className="w-full h-full object-cover" />
                  </div>
                ) : (
                  <div className="h-52 bg-slate-100 dark:bg-[#090D16] flex items-center justify-center text-xs font-mono text-slate-500 uppercase">
                    {item.assetType} · {item.duration || item.dimensions}
                  </div>
                )}

                <div className="p-4 flex-1 flex flex-col justify-between space-y-3">
                  <div>
                    <h3 className="font-medium text-sm text-slate-900 dark:text-slate-100 line-clamp-2">
                      {item.title}
                    </h3>
                    <p className="text-xs text-slate-500 mt-1 font-mono">
                      {item.dimensions} · {item.fileSize} · {item.isAiGenerated ? 'Generated' : 'Uploaded'}
                    </p>
                    <p className="text-[11px] text-slate-400 mt-1">{item.license}</p>
                    {(item.sourceAttribution || item.attribution) && (
                      <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-1 line-clamp-2">
                        {item.sourceAttribution || item.attribution}
                      </p>
                    )}
                  </div>

                  <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-slate-100 dark:border-[#1F2A40]">
                    <div className="flex flex-wrap items-center gap-2">
                      {item.url && item.assetType === 'image' && (
                        <a
                          href={item.url}
                          download={`${item.title.toLowerCase().replace(/[^a-z0-9]+/g, '-').slice(0, 40)}.png`}
                          target="_blank"
                          rel="noreferrer"
                          className="inline-flex items-center gap-1 text-xs text-slate-600 dark:text-slate-300 hover:text-[#3B82F6]"
                        >
                          <Download className="w-3.5 h-3.5" />
                          <span>PNG</span>
                        </a>
                      )}
                      {linkedArticleId && (
                        <>
                          <button
                            onClick={() =>
                              navigate(`/app/templates?articleId=${encodeURIComponent(linkedArticleId)}&lang=${lang}`)
                            }
                            className="inline-flex items-center gap-1 text-xs text-[#3B82F6] hover:underline"
                          >
                            <Layers className="w-3.5 h-3.5" />
                            <span>Edit</span>
                          </button>
                          <button
                            disabled={regeneratingId === item.id}
                            onClick={() => void handleRegenerate(item, linkedArticleId)}
                            className="inline-flex items-center gap-1 text-xs text-emerald-600 dark:text-emerald-400 hover:underline disabled:opacity-50"
                          >
                            <RefreshCw className={`w-3.5 h-3.5 ${regeneratingId === item.id ? 'animate-spin' : ''}`} />
                            <span>{regeneratingId === item.id ? 'Working…' : 'Regenerate'}</span>
                          </button>
                        </>
                      )}
                    </div>

                    <button
                      disabled={deletingId === item.id}
                      onClick={() => void handleDelete(item.id, item.title)}
                      className="inline-flex items-center gap-1 text-xs text-red-500 hover:underline disabled:opacity-50"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                      <span>{deletingId === item.id ? 'Deleting…' : 'Delete'}</span>
                    </button>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* Fullscreen Preview Modal */}
      {previewItem && previewItem.url && (
        <div className="fixed inset-0 z-50 bg-black/75 flex items-center justify-center p-4">
          <div className="bg-white dark:bg-[#0F1624] border border-slate-200 dark:border-[#1F2A40] rounded-2xl max-w-2xl w-full overflow-hidden shadow-2xl">
            <div className="px-4 py-3 border-b border-slate-200 dark:border-[#1F2A40] flex items-center justify-between gap-4">
              <div className="min-w-0">
                <h3 className="text-sm font-semibold truncate">{previewItem.title}</h3>
                <p className="text-[11px] text-slate-500 font-mono">{previewItem.dimensions} · {previewItem.fileSize}</p>
              </div>
              <button
                onClick={() => setPreviewItem(null)}
                className="p-1.5 rounded hover:bg-slate-100 dark:hover:bg-[#151E30]"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="p-4 bg-slate-950 flex items-center justify-center max-h-[70vh] overflow-auto">
              <img
                src={previewItem.url}
                alt={previewItem.title}
                referrerPolicy="no-referrer"
                className="max-h-[65vh] w-auto rounded"
              />
            </div>
            <div className="px-4 py-3 border-t border-slate-200 dark:border-[#1F2A40] flex flex-wrap items-center justify-between gap-2 text-xs">
              <span className="text-slate-500 truncate">{previewItem.attribution || previewItem.license}</span>
              <a
                href={previewItem.url}
                download={`${previewItem.title.toLowerCase().replace(/[^a-z0-9]+/g, '-').slice(0, 40)}.png`}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[#3B82F6] text-white font-semibold hover:bg-[#2563EB]"
              >
                <Download className="w-3.5 h-3.5" />
                <span>Download PNG</span>
              </a>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
