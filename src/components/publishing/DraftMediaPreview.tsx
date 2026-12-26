import { useState } from 'react';
import { Film, Image as ImageIcon, Layers, AlertCircle } from 'lucide-react';
import type { PostType, PublishingMediaItem } from '../../types';

interface DraftMediaPreviewProps {
  mediaItems?: PublishingMediaItem[];
  postType: PostType;
  fallbackUrl?: string;
  compact?: boolean;
}

export function DraftMediaPreview({ mediaItems = [], postType, fallbackUrl, compact = false }: DraftMediaPreviewProps) {
  const [activeIndex, setActiveIndex] = useState(0);
  const [loadError, setLoadError] = useState(false);

  const items = mediaItems.length > 0
    ? mediaItems
    : fallbackUrl
    ? [{ id: 'fallback', title: 'Preview', assetType: postType === 'reel' ? 'video' : 'image', url: fallbackUrl, mimeType: '' }]
    : [];

  const current = items[Math.min(activeIndex, Math.max(0, items.length - 1))];
  const isVideo = current
    ? current.assetType === 'video' || current.mimeType.startsWith('video/') || /\.mp4(\?|$)/i.test(current.url)
    : false;

  if (compact) {
    if (!current?.url || loadError) {
      return (
        <div className="w-12 h-16 rounded-lg bg-slate-100 dark:bg-[#151E30] border border-slate-200 dark:border-[#1F2A40] flex items-center justify-center shrink-0 text-slate-400">
          {postType === 'reel' ? <Film className="w-4 h-4" /> : postType === 'carousel' ? <Layers className="w-4 h-4" /> : <ImageIcon className="w-4 h-4" />}
        </div>
      );
    }
    return (
      <div className="w-12 h-16 rounded-lg overflow-hidden bg-slate-950 border border-slate-200 dark:border-[#1F2A40] shrink-0 relative">
        {isVideo ? (
          <>
            <video
              src={current.url}
              muted
              playsInline
              preload="metadata"
              onError={() => setLoadError(true)}
              className="w-full h-full object-cover"
            />
            <span className="absolute bottom-1 right-1 rounded bg-black/75 p-0.5 text-white">
              <Film className="w-2.5 h-2.5" />
            </span>
          </>
        ) : (
          <img
            src={current.url}
            alt={current.title || 'Draft media'}
            onError={() => setLoadError(true)}
            className="w-full h-full object-cover"
          />
        )}
      </div>
    );
  }

  if (!current?.url || loadError) {
    return (
      <div className="rounded-xl border border-dashed border-slate-300 dark:border-[#24324D] bg-slate-50 dark:bg-[#0B1120] p-6 flex flex-col items-center justify-center text-center min-h-[220px]">
        <AlertCircle className="w-6 h-6 text-amber-500 mb-2" />
        <p className="text-sm font-medium text-slate-700 dark:text-slate-200">
          {loadError ? 'Media preview failed to load' : 'No media attached to this draft'}
        </p>
        <p className="text-xs text-slate-500 mt-1 max-w-xs">
          {loadError
            ? 'Verify that the Cloudinary URL is public and reachable via HTTPS.'
            : 'Attach a rendered Reel MP4 or news graphic before live publishing.'}
        </p>
      </div>
    );
  }

  return (
    <div className="space-y-2">
      <div className="rounded-xl overflow-hidden bg-slate-950 border border-slate-200 dark:border-[#1F2A40] flex items-center justify-center max-h-[380px]">
        {isVideo ? (
          <video
            key={current.url}
            src={current.url}
            controls
            playsInline
            preload="metadata"
            onError={() => setLoadError(true)}
            className="max-h-[380px] w-full object-contain bg-black"
          />
        ) : (
          <img
            key={current.url}
            src={current.url}
            alt={current.title || 'Content preview'}
            onError={() => setLoadError(true)}
            className="max-h-[380px] w-full object-contain"
          />
        )}
      </div>

      {items.length > 1 && (
        <div className="flex items-center gap-2 overflow-x-auto pb-1">
          {items.map((item, idx) => (
            <button
              key={item.id || idx}
              type="button"
              onClick={() => {
                setLoadError(false);
                setActiveIndex(idx);
              }}
              className={`px-2.5 py-1 rounded-md text-xs border transition shrink-0 ${
                idx === activeIndex
                  ? 'border-[#3B82F6] bg-[#3B82F6]/10 text-[#3B82F6] font-medium'
                  : 'border-slate-200 dark:border-[#1F2A40] text-slate-500 hover:text-slate-800 dark:hover:text-slate-200'
              }`}
            >
              Slide {idx + 1}
            </button>
          ))}
        </div>
      )}

      <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-500">
        <span className="truncate">{current.title || (isVideo ? 'Video asset' : 'Image asset')}</span>
        <span>
          {current.width && current.height ? `${current.width}×${current.height}` : current.assetType}
          {current.durationSeconds ? ` · ${Math.round(current.durationSeconds)}s` : ''}
        </span>
      </div>
    </div>
  );
}
