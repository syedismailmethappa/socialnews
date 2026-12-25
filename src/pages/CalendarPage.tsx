import { useState } from 'react';
import { RefreshCw, Send, CheckCircle2 } from 'lucide-react';
import { toast } from 'sonner';
import { useAppStore, mapApiDraft, mapApiScheduledPost } from '../stores/useAppStore';
import { extractApiError, newspilotApi } from '../services/api';
import { formatIstTime } from '../utils/cn';

export function CalendarPage() {
  const {
    scheduledPosts,
    contentDrafts,
    setContentDrafts,
    upsertScheduledPost,
    updatePostStatus,
    reschedulePost,
    backendConnected,
    isDemoMode,
  } = useAppStore();
  const [statusFilter, setStatusFilter] = useState('all');
  const [busyId, setBusyId] = useState<string | null>(null);

  const filtered = scheduledPosts.filter((p) => statusFilter === 'all' || p.status === statusFilter);

  const handleReschedule = async (id: string, isoDate: string) => {
    if (isDemoMode) {
      reschedulePost(id, isoDate);
      toast.message('Rescheduled in Demo Mode.');
      return;
    }
    setBusyId(id);
    try {
      const resp = await newspilotApi.publishing.updateSchedule(id, { scheduled_for: isoDate });
      upsertScheduledPost(mapApiScheduledPost(resp.data as Record<string, unknown>));
      toast.success('Schedule updated and saved.');
    } catch (err) {
      toast.error(extractApiError(err, 'Failed to reschedule post.').message);
    } finally {
      setBusyId(null);
    }
  };

  const handleRetry = async (id: string) => {
    if (isDemoMode) {
      updatePostStatus(id, 'scheduled');
      toast.message('Re-queued in Demo Mode.');
      return;
    }
    setBusyId(id);
    try {
      const resp = await newspilotApi.publishing.retry(id);
      upsertScheduledPost(mapApiScheduledPost(resp.data as Record<string, unknown>));
      toast.success('Post re-queued for retry.');
    } catch (err) {
      toast.error(extractApiError(err, 'Failed to retry post.').message);
    } finally {
      setBusyId(null);
    }
  };

  const handlePublishNow = async (id: string) => {
    if (isDemoMode) {
      toast.info('Publishing requires a connected Django backend and Meta OAuth.');
      return;
    }
    setBusyId(id);
    try {
      await newspilotApi.publishing.publishNow(id);
      updatePostStatus(id, 'published');
      toast.success('Published to Instagram.');
    } catch (err) {
      toast.error(extractApiError(err, 'Failed to publish post.').message);
    } finally {
      setBusyId(null);
    }
  };

  const handleApproveDraft = async (draftId: string) => {
    if (isDemoMode) return;
    setBusyId(draftId);
    try {
      const resp = await newspilotApi.publishing.approveDraft(draftId);
      const updated = mapApiDraft(resp.data as Record<string, unknown>);
      setContentDrafts(contentDrafts.map((d) => (d.id === draftId ? updated : d)));
      toast.success('Draft approved.');
    } catch (err) {
      toast.error(extractApiError(err, 'Failed to approve draft.').message);
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-display text-2xl font-bold tracking-tight">Content Calendar</h1>
          <p className="text-sm text-slate-500 mt-1">
            All timestamps are stored in UTC on the database and displayed in Asia/Kolkata (IST).
          </p>
        </div>

        <select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="rounded-lg border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] px-3 py-2 text-xs font-medium"
        >
          <option value="all">All statuses</option>
          <option value="scheduled">Scheduled</option>
          <option value="awaiting_review">Awaiting review</option>
          <option value="published">Published</option>
          <option value="failed">Failed</option>
        </select>
      </div>

      <div className="rounded-xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-slate-200 dark:border-[#1F2A40] text-left text-xs text-slate-500">
                <th className="py-3 px-6 font-medium">Content</th>
                <th className="py-3 px-4 font-medium">Format</th>
                <th className="py-3 px-4 font-medium">Scheduled (IST)</th>
                <th className="py-3 px-4 font-medium">Status</th>
                <th className="py-3 px-6 font-medium text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-[#1F2A40]">
              {filtered.length === 0 ? (
                <tr>
                  <td colSpan={5} className="py-10 px-6 text-center text-sm text-slate-500">
                    No scheduled posts found for this workspace.
                  </td>
                </tr>
              ) : (
                filtered.map((post) => (
                  <tr key={post.id} className="hover:bg-slate-50 dark:hover:bg-[#151E30]/40">
                    <td className="py-4 px-6">
                      <p className="font-medium text-slate-900 dark:text-slate-100">{post.title}</p>
                      <p className="text-xs text-slate-500 mt-0.5 line-clamp-1">{post.caption}</p>
                      {post.errorMessage && <p className="text-xs text-red-500 mt-1">{post.errorMessage}</p>}
                    </td>
                    <td className="py-4 px-4 text-xs capitalize text-slate-500">
                      {post.postType} · {post.language.toUpperCase()}
                    </td>
                    <td className="py-4 px-4">
                      <div className="font-mono text-xs tabular-nums">{formatIstTime(post.scheduledFor)}</div>
                      <input
                        type="datetime-local"
                        disabled={busyId === post.id}
                        onChange={(e) => {
                          if (e.target.value) {
                            void handleReschedule(post.id, new Date(e.target.value).toISOString());
                          }
                        }}
                        className="mt-1 text-[11px] bg-transparent border border-slate-200 dark:border-[#1F2A40] rounded px-1.5 py-0.5 text-slate-500"
                      />
                    </td>
                    <td className="py-4 px-4 text-xs font-medium capitalize">
                      <span
                        className={
                          post.status === 'published'
                            ? 'text-emerald-600 dark:text-emerald-400'
                            : post.status === 'failed'
                            ? 'text-red-600 dark:text-red-400'
                            : post.status === 'awaiting_review'
                            ? 'text-amber-600 dark:text-amber-400'
                            : 'text-[#3B82F6]'
                        }
                      >
                        {post.status.replace('_', ' ')}
                      </span>
                    </td>
                    <td className="py-4 px-6 text-right space-x-2 whitespace-nowrap">
                      {post.status === 'failed' && (
                        <button
                          disabled={busyId === post.id}
                          onClick={() => void handleRetry(post.id)}
                          className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border border-slate-200 dark:border-[#1F2A40] text-xs disabled:opacity-60"
                        >
                          <RefreshCw className="w-3 h-3" />
                          <span>Retry</span>
                        </button>
                      )}
                      {post.status !== 'published' && (
                        <button
                          disabled={!backendConnected || isDemoMode || busyId === post.id}
                          onClick={() => void handlePublishNow(post.id)}
                          title={backendConnected && !isDemoMode ? 'Publish immediately' : 'Requires connected Django & Meta OAuth'}
                          className="inline-flex items-center gap-1 px-3 py-1.5 rounded-md bg-[#3B82F6] text-white text-xs font-medium disabled:opacity-40 disabled:cursor-not-allowed"
                        >
                          <Send className="w-3 h-3" />
                          <span>Publish now</span>
                        </button>
                      )}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      {contentDrafts.length > 0 && (
        <div className="rounded-xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] p-6 space-y-4">
          <h2 className="font-display font-semibold text-base">Content drafts ({contentDrafts.length})</h2>
          <div className="divide-y divide-slate-100 dark:divide-[#1F2A40]">
            {contentDrafts.map((draft) => (
              <div key={draft.id} className="py-3 flex flex-wrap items-center justify-between gap-4">
                <div className="min-w-0 flex-1">
                  <p className="text-sm font-medium text-slate-900 dark:text-slate-100">{draft.title}</p>
                  <p className="text-xs text-slate-500 line-clamp-1 mt-0.5">{draft.caption}</p>
                </div>
                <div className="flex items-center gap-3">
                  <span className="text-xs capitalize text-slate-500">{draft.status.replace('_', ' ')}</span>
                  {draft.status !== 'approved' && draft.status !== 'published' && (
                    <button
                      disabled={busyId === draft.id}
                      onClick={() => void handleApproveDraft(draft.id)}
                      className="inline-flex items-center gap-1 px-3 py-1.5 rounded-md bg-emerald-600 text-white text-xs font-semibold disabled:opacity-60"
                    >
                      <CheckCircle2 className="w-3 h-3" />
                      <span>Approve</span>
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
