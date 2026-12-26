import { useState } from 'react';
import { AlertTriangle, ExternalLink, Film, FileEdit, Info, Loader2, X } from 'lucide-react';
import type { ContentDraft, PostType } from '../../types';
import { formatIstTime } from '../../utils/cn';
import { DraftMediaPreview } from './DraftMediaPreview';

export type DraftModalTab = 'preview' | 'edit' | 'details';

interface DraftDetailsModalProps {
  draft: ContentDraft;
  initialTab: DraftModalTab;
  saving: boolean;
  onClose: () => void;
  onSaveCaption: (payload: { caption: string; hashtags: string[]; postType: PostType; title: string }) => Promise<void>;
}

function parseHashtagsInput(raw: string): string[] {
  return raw
    .split(/[\s,]+/)
    .map((t) => t.trim())
    .filter(Boolean)
    .map((t) => (t.startsWith('#') ? t : `#${t}`))
    .slice(0, 15);
}

export function DraftDetailsModal({
  draft,
  initialTab,
  saving,
  onClose,
  onSaveCaption,
}: DraftDetailsModalProps) {
  const [tab, setTab] = useState<DraftModalTab>(initialTab);
  const [title, setTitle] = useState(draft.title);
  const [caption, setCaption] = useState(draft.caption);
  const [hashtagsText, setHashtagsText] = useState(draft.hashtags.join(' '));
  const [postType, setPostType] = useState<PostType>(draft.postType);
  const [err, setErr] = useState('');

  const isPublished = draft.status === 'published' || Boolean(draft.publishedRecord);
  const duplicateWarnings = draft.duplicateArticleWarnings || [];

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setErr('');
    if (!caption.trim()) {
      setErr('Caption cannot be empty.');
      return;
    }
    await onSaveCaption({
      title: title.trim() || draft.title,
      caption: caption.trim(),
      hashtags: parseHashtagsInput(hashtagsText),
      postType,
    });
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/70 backdrop-blur-xs p-4">
      <div className="w-full max-w-2xl max-h-[90vh] overflow-y-auto rounded-2xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] shadow-2xl">
        <div className="flex items-center justify-between gap-4 border-b border-slate-200 dark:border-[#1F2A40] px-6 py-4">
          <div className="min-w-0">
            <h2 className="font-display text-lg font-semibold text-slate-900 dark:text-slate-100 truncate">
              {draft.title}
            </h2>
            <p className="text-xs text-slate-500 capitalize">
              {draft.postType} · {draft.language.toUpperCase()} · {draft.status.replace('_', ' ')}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            disabled={saving}
            className="rounded-lg p-1.5 text-slate-400 hover:text-slate-700 dark:hover:text-slate-200 hover:bg-slate-100 dark:hover:bg-[#151E30]"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="flex items-center gap-1 px-6 pt-3 border-b border-slate-200 dark:border-[#1F2A40]">
          {(
            [
              { id: 'preview', label: 'Preview', icon: Film },
              { id: 'edit', label: 'Edit Caption', icon: FileEdit },
              { id: 'details', label: 'Details', icon: Info },
            ] as const
          ).map((item) => {
            const Icon = item.icon;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => setTab(item.id)}
                className={`inline-flex items-center gap-1.5 px-3 py-2 text-xs font-medium border-b-2 transition ${
                  tab === item.id
                    ? 'border-[#3B82F6] text-[#3B82F6]'
                    : 'border-transparent text-slate-500 hover:text-slate-800 dark:hover:text-slate-200'
                }`}
              >
                <Icon className="w-3.5 h-3.5" />
                <span>{item.label}</span>
              </button>
            );
          })}
        </div>

        <div className="p-6 space-y-4">
          {duplicateWarnings.length > 0 && (
            <div className="rounded-xl border border-amber-500/40 bg-amber-500/10 p-3 text-xs text-amber-800 dark:text-amber-200 flex gap-2">
              <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5 text-amber-500" />
              <div>
                <p className="font-semibold">Repeated article warning</p>
                <p className="mt-0.5">
                  Also used in: {duplicateWarnings.map((w) => `"${w.otherDraftTitle}" (${w.otherStatus})`).join(', ')}
                </p>
              </div>
            </div>
          )}

          {tab === 'preview' && (
            <div className="space-y-4">
              <DraftMediaPreview mediaItems={draft.mediaItems} postType={draft.postType} />
              <div className="rounded-xl bg-slate-50 dark:bg-[#0B1120] border border-slate-200 dark:border-[#1F2A40] p-4 space-y-2">
                <p className="text-sm whitespace-pre-wrap text-slate-800 dark:text-slate-100">{draft.caption}</p>
                {draft.hashtags.length > 0 && (
                  <p className="text-xs text-[#3B82F6] break-words">{draft.hashtags.join(' ')}</p>
                )}
              </div>
            </div>
          )}

          {tab === 'edit' && (
            <form onSubmit={(e) => void handleSave(e)} className="space-y-4">
              {isPublished && (
                <p className="text-xs text-amber-600 dark:text-amber-400">
                  This draft has already been published and cannot be edited.
                </p>
              )}
              <div>
                <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">Title</label>
                <input
                  type="text"
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                  disabled={saving || isPublished}
                  className="w-full rounded-lg border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0B1120] px-3 py-2 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">Format</label>
                <select
                  value={postType}
                  onChange={(e) => setPostType(e.target.value as PostType)}
                  disabled={saving || isPublished}
                  className="w-full rounded-lg border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0B1120] px-3 py-2 text-sm"
                >
                  <option value="reel">Reel</option>
                  <option value="image">Image</option>
                  <option value="carousel">Carousel</option>
                </select>
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">Caption</label>
                <textarea
                  rows={5}
                  value={caption}
                  onChange={(e) => setCaption(e.target.value)}
                  disabled={saving || isPublished}
                  className="w-full rounded-lg border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0B1120] px-3 py-2 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">
                  Hashtags (space or comma separated)
                </label>
                <input
                  type="text"
                  value={hashtagsText}
                  onChange={(e) => setHashtagsText(e.target.value)}
                  disabled={saving || isPublished}
                  className="w-full rounded-lg border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0B1120] px-3 py-2 text-sm"
                />
              </div>
              {err && <p className="text-xs text-red-500">{err}</p>}
              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={onClose}
                  className="px-4 py-2 rounded-lg border border-slate-200 dark:border-[#1F2A40] text-xs font-medium"
                >
                  Close
                </button>
                <button
                  type="submit"
                  disabled={saving || isPublished}
                  className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-[#3B82F6] text-white text-xs font-semibold disabled:opacity-50"
                >
                  {saving && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                  <span>Save Changes</span>
                </button>
              </div>
            </form>
          )}

          {tab === 'details' && (
            <div className="space-y-4 text-xs">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 rounded-xl border border-slate-200 dark:border-[#1F2A40] bg-slate-50 dark:bg-[#0B1120] p-4">
                <div>
                  <span className="text-slate-500 block">Status</span>
                  <span className="font-medium capitalize">{draft.status.replace('_', ' ')}</span>
                </div>
                <div>
                  <span className="text-slate-500 block">Created (IST)</span>
                  <span className="font-mono">{formatIstTime(draft.createdAt)}</span>
                </div>
                <div>
                  <span className="text-slate-500 block">Approved by</span>
                  <span>{draft.approvedByEmail || (draft.approvedAt ? 'Editor' : 'Not yet approved')}</span>
                </div>
                <div>
                  <span className="text-slate-500 block">Approved at (IST)</span>
                  <span className="font-mono">{draft.approvedAt ? formatIstTime(draft.approvedAt) : '—'}</span>
                </div>
                <div className="sm:col-span-2">
                  <span className="text-slate-500 block">Source attribution</span>
                  <span>{draft.sourceAttribution || '—'}</span>
                </div>
              </div>

              {draft.publishedRecord?.permalink && (
                <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 p-3 flex items-center justify-between gap-3">
                  <div>
                    <p className="font-medium text-emerald-700 dark:text-emerald-300">Published on Instagram</p>
                    {draft.publishedRecord.publishedAt && (
                      <p className="text-[11px] text-emerald-700/80 dark:text-emerald-300/80 font-mono">
                        {formatIstTime(draft.publishedRecord.publishedAt)}
                      </p>
                    )}
                  </div>
                  <a
                    href={draft.publishedRecord.permalink}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1 text-emerald-700 dark:text-emerald-300 underline font-medium"
                  >
                    <span>Open Post</span>
                    <ExternalLink className="w-3 h-3" />
                  </a>
                </div>
              )}

              <div>
                <h3 className="font-semibold text-slate-700 dark:text-slate-200 mb-2">
                  Linked news articles ({draft.articleItems?.length || 0})
                </h3>
                {!draft.articleItems || draft.articleItems.length === 0 ? (
                  <p className="text-slate-500">No linked news articles recorded.</p>
                ) : (
                  <ul className="space-y-2">
                    {draft.articleItems.map((art) => (
                      <li
                        key={art.id}
                        className="rounded-lg border border-slate-200 dark:border-[#1F2A40] px-3 py-2 flex items-start justify-between gap-3"
                      >
                        <div>
                          <p className="font-medium text-slate-800 dark:text-slate-100">{art.title}</p>
                          <p className="text-[11px] text-slate-500">
                            {art.publisherName || 'Unknown source'} · {art.verificationStatus.replace('_', ' ')}
                          </p>
                        </div>
                        {art.isSensitive && (
                          <span className="text-[10px] font-medium text-amber-600 dark:text-amber-400 shrink-0">
                            Sensitive
                          </span>
                        )}
                      </li>
                    ))}
                  </ul>
                )}
              </div>

              <div>
                <h3 className="font-semibold text-slate-700 dark:text-slate-200 mb-2">
                  Attached media assets ({draft.mediaItems?.length || 0})
                </h3>
                {!draft.mediaItems || draft.mediaItems.length === 0 ? (
                  <p className="text-slate-500">No media assets attached.</p>
                ) : (
                  <ul className="space-y-1.5">
                    {draft.mediaItems.map((m) => (
                      <li
                        key={m.id}
                        className="rounded-lg border border-slate-200 dark:border-[#1F2A40] px-3 py-2 flex items-center justify-between gap-3"
                      >
                        <div className="min-w-0">
                          <p className="font-medium truncate">{m.title}</p>
                          <p className="text-[11px] text-slate-500 truncate">{m.url}</p>
                        </div>
                        <span className="text-[11px] text-slate-500 uppercase shrink-0">{m.assetType}</span>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
