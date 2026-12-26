import { useMemo, useState } from 'react';
import { CalendarClock, AlertTriangle, X, Loader2 } from 'lucide-react';
import type { ContentDraft, InstagramAccount, PostType } from '../../types';
import { formatIstDateTimeInput, formatUtcTime, getDefaultIstInputValue, istInputToUtcIso } from '../../utils/cn';
import { DraftMediaPreview } from './DraftMediaPreview';

interface SchedulePostModalProps {
  draft: ContentDraft;
  accounts: InstagramAccount[];
  mode?: 'schedule' | 'reschedule';
  existingScheduleId?: string;
  initialScheduledFor?: string;
  initialAccountId?: string;
  submitting: boolean;
  onClose: () => void;
  onConfirm: (payload: {
    draftId: string;
    existingScheduleId?: string;
    instagramAccountId: string;
    scheduledForUtc: string;
    caption: string;
    hashtags: string[];
    postType: PostType;
    captionChanged: boolean;
  }) => Promise<void>;
}

function parseHashtagsInput(raw: string): string[] {
  return raw
    .split(/[\s,]+/)
    .map((tag) => tag.trim())
    .filter(Boolean)
    .map((tag) => (tag.startsWith('#') ? tag : `#${tag}`))
    .slice(0, 15);
}

export function SchedulePostModal({
  draft,
  accounts,
  mode = 'schedule',
  existingScheduleId,
  initialScheduledFor,
  initialAccountId,
  submitting,
  onClose,
  onConfirm,
}: SchedulePostModalProps) {
  const usableAccounts = useMemo(
    () => accounts.filter((a) => a.status === 'connected' || a.status === 'expiring'),
    [accounts]
  );
  const selectableAccounts = usableAccounts.length > 0 ? usableAccounts : accounts;

  const [accountId, setAccountId] = useState(
    initialAccountId ||
      draft.activeSchedule?.instagramAccountId ||
      selectableAccounts.find((a) => a.canPublish)?.id ||
      selectableAccounts[0]?.id ||
      ''
  );
  const [postType, setPostType] = useState<PostType>(
    draft.postType === 'story' ? 'image' : draft.postType
  );
  const [caption, setCaption] = useState(draft.caption);
  const [hashtagsText, setHashtagsText] = useState(draft.hashtags.join(' '));
  const [istDateTime, setIstDateTime] = useState(
    initialScheduledFor ? formatIstDateTimeInput(initialScheduledFor) : getDefaultIstInputValue(30)
  );
  const [validationError, setValidationError] = useState('');

  const mediaItems = draft.mediaItems || [];
  const hasVideo = mediaItems.some((m) => m.assetType === 'video' || m.mimeType.startsWith('video/') || /\.mp4(\?|$)/i.test(m.url));
  const hasMultipleImages = mediaItems.filter((m) => m.assetType !== 'video').length >= 2;
  const hasImage = mediaItems.some((m) => m.assetType !== 'video');
  const utcPreview = istInputToUtcIso(istDateTime);
  const duplicateWarnings = draft.duplicateArticleWarnings || [];
  const selectedAccount = accounts.find((a) => a.id === accountId);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setValidationError('');
    if (!accountId) {
      setValidationError('Connect and select an Instagram account before scheduling.');
      return;
    }
    if (!utcPreview) {
      setValidationError('Choose a valid publishing date and time in Asia/Kolkata (IST).');
      return;
    }
    if (!caption.trim()) {
      setValidationError('Caption cannot be empty.');
      return;
    }
    const nextHashtags = parseHashtagsInput(hashtagsText);
    const captionChanged =
      caption.trim() !== draft.caption.trim() ||
      postType !== draft.postType ||
      nextHashtags.join(' ') !== draft.hashtags.join(' ');

    await onConfirm({
      draftId: draft.id,
      existingScheduleId,
      instagramAccountId: accountId,
      scheduledForUtc: utcPreview,
      caption: caption.trim(),
      hashtags: nextHashtags,
      postType,
      captionChanged,
    });
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/70 backdrop-blur-xs p-4">
      <div className="w-full max-w-3xl max-h-[92vh] overflow-y-auto rounded-2xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] shadow-2xl">
        <div className="flex items-center justify-between gap-4 border-b border-slate-200 dark:border-[#1F2A40] px-6 py-4">
          <div className="flex items-center gap-2.5">
            <CalendarClock className="w-5 h-5 text-[#3B82F6]" />
            <div>
              <h2 className="font-display text-lg font-semibold text-slate-900 dark:text-slate-100">
                {mode === 'reschedule' ? 'Reschedule Post' : 'Schedule Post'}
              </h2>
              <p className="text-xs text-slate-500">
                Times are entered in Asia/Kolkata (IST) and stored in UTC on Django.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            disabled={submitting}
            className="rounded-lg p-1.5 text-slate-400 hover:text-slate-700 dark:hover:text-slate-200 hover:bg-slate-100 dark:hover:bg-[#151E30]"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <form onSubmit={(e) => void handleSubmit(e)} className="p-6 space-y-5">
          {duplicateWarnings.length > 0 && (
            <div className="rounded-xl border border-amber-500/40 bg-amber-500/10 p-3.5 text-xs text-amber-800 dark:text-amber-200 flex gap-2.5">
              <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5 text-amber-500" />
              <div className="space-y-1">
                <p className="font-semibold">Repeated news article detected</p>
                <p>
                  This draft shares {duplicateWarnings.length} linked article
                  {duplicateWarnings.length > 1 ? 's' : ''} with another approved, scheduled, or published draft:{' '}
                  {duplicateWarnings.map((w) => `"${w.otherDraftTitle}" (${w.otherStatus})`).join(', ')}.
                </p>
              </div>
            </div>
          )}

          <div className="grid grid-cols-1 md:grid-cols-5 gap-6">
            <div className="md:col-span-2 space-y-3">
              <p className="text-xs font-medium text-slate-500 uppercase tracking-wide">Media preview</p>
              <DraftMediaPreview mediaItems={mediaItems} postType={postType} />
              <p className="text-xs font-medium text-slate-900 dark:text-slate-100">{draft.title}</p>
            </div>

            <div className="md:col-span-3 space-y-4">
              <div>
                <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1.5">
                  Instagram account
                </label>
                {selectableAccounts.length === 0 ? (
                  <p className="text-xs text-red-500">No Instagram account connected in this workspace.</p>
                ) : (
                  <select
                    value={accountId}
                    onChange={(e) => setAccountId(e.target.value)}
                    disabled={submitting}
                    className="w-full rounded-lg border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0B1120] px-3 py-2 text-sm"
                  >
                    {selectableAccounts.map((acc) => (
                      <option key={acc.id} value={acc.id}>
                        @{acc.username.replace(/^@/, '')} ({acc.status}
                        {acc.canPublish ? '' : ' · publish disabled'})
                      </option>
                    ))}
                  </select>
                )}
                {selectedAccount && (!selectedAccount.canPublish || selectedAccount.status !== 'connected') && (
                  <p className="text-[11px] text-amber-600 dark:text-amber-400 mt-1">
                    Note: this account currently reports status "{selectedAccount.status}" and publishing checks will block live posts until resolved.
                  </p>
                )}
              </div>

              <div>
                <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1.5">
                  Content format
                </label>
                <div className="grid grid-cols-3 gap-2">
                  {(
                    [
                      { value: 'reel', label: 'Reel', supported: hasVideo || draft.postType === 'reel', hint: 'Requires MP4' },
                      { value: 'image', label: 'Image', supported: hasImage || draft.postType === 'image', hint: 'Requires image' },
                      { value: 'carousel', label: 'Carousel', supported: hasMultipleImages || draft.postType === 'carousel', hint: '2+ images' },
                    ] as const
                  ).map((opt) => (
                    <button
                      key={opt.value}
                      type="button"
                      disabled={submitting || !opt.supported}
                      onClick={() => setPostType(opt.value)}
                      title={opt.supported ? opt.label : `${opt.hint} attached to this draft`}
                      className={`rounded-lg border px-3 py-2 text-xs font-medium transition disabled:opacity-40 disabled:cursor-not-allowed ${
                        postType === opt.value
                          ? 'border-[#3B82F6] bg-[#3B82F6]/10 text-[#3B82F6]'
                          : 'border-slate-200 dark:border-[#1F2A40] text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-[#151E30]'
                      }`}
                    >
                      <div>{opt.label}</div>
                      {!opt.supported && <div className="text-[10px] font-normal text-slate-400 mt-0.5">{opt.hint}</div>}
                    </button>
                  ))}
                </div>
              </div>

              <div>
                <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1.5">
                  Publishing date & time (Asia/Kolkata · IST)
                </label>
                <input
                  type="datetime-local"
                  value={istDateTime}
                  onChange={(e) => setIstDateTime(e.target.value)}
                  disabled={submitting}
                  required
                  className="w-full rounded-lg border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0B1120] px-3 py-2 text-sm font-mono tabular-nums"
                />
                {utcPreview && (
                  <p className="text-[11px] text-slate-500 mt-1 font-mono">
                    Stored in database as {formatUtcTime(utcPreview)}
                  </p>
                )}
              </div>

              <div>
                <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1.5">
                  Caption
                </label>
                <textarea
                  rows={4}
                  value={caption}
                  onChange={(e) => setCaption(e.target.value)}
                  disabled={submitting}
                  className="w-full rounded-lg border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0B1120] px-3 py-2 text-sm resize-y"
                />
              </div>

              <div>
                <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1.5">
                  Hashtags (space or comma separated, max 15)
                </label>
                <input
                  type="text"
                  value={hashtagsText}
                  onChange={(e) => setHashtagsText(e.target.value)}
                  disabled={submitting}
                  placeholder="#ISMANews #TamilNews"
                  className="w-full rounded-lg border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0B1120] px-3 py-2 text-sm"
                />
              </div>
            </div>
          </div>

          {validationError && (
            <p className="text-xs text-red-600 dark:text-red-400 bg-red-500/10 border border-red-500/30 rounded-lg px-3 py-2">
              {validationError}
            </p>
          )}

          <div className="flex flex-wrap items-center justify-end gap-2.5 border-t border-slate-200 dark:border-[#1F2A40] pt-4">
            <button
              type="button"
              onClick={onClose}
              disabled={submitting}
              className="px-4 py-2 rounded-lg border border-slate-200 dark:border-[#1F2A40] text-xs font-medium hover:bg-slate-50 dark:hover:bg-[#151E30]"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={submitting || selectableAccounts.length === 0}
              className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-[#3B82F6] text-white text-xs font-semibold hover:bg-blue-600 disabled:opacity-50"
            >
              {submitting && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
              <span>{mode === 'reschedule' ? 'Save New Schedule' : 'Confirm Schedule'}</span>
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
