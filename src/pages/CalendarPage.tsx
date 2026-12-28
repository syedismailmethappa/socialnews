import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  CalendarClock,
  CheckCircle2,
  ExternalLink,
  Eye,
  FileEdit,
  Info,
  Instagram,
  RefreshCw,
  Send,
  ShieldAlert,
  XCircle,
} from 'lucide-react';
import { toast } from 'sonner';
import { useAppStore, mapApiDraft, mapApiInstagramAccount, mapApiScheduledPost } from '../stores/useAppStore';
import { extractApiError, newspilotApi, unwrapList } from '../services/api';
import { formatIstTime } from '../utils/cn';
import type { ContentDraft, PostStatus, PostType, ScheduledPost } from '../types';
import { DraftMediaPreview } from '../components/publishing/DraftMediaPreview';
import { SchedulePostModal } from '../components/publishing/SchedulePostModal';
import { PublishNowModal } from '../components/publishing/PublishNowModal';
import { DraftDetailsModal, type DraftModalTab } from '../components/publishing/DraftDetailsModal';

function statusTone(status: PostStatus): string {
  switch (status) {
    case 'published':
      return 'text-emerald-600 dark:text-emerald-400';
    case 'failed':
      return 'text-red-600 dark:text-red-400';
    case 'awaiting_review':
      return 'text-amber-600 dark:text-amber-400';
    case 'cancelled':
      return 'text-slate-400 dark:text-slate-500';
    case 'approved':
      return 'text-emerald-600 dark:text-emerald-400';
    case 'processing':
      return 'text-indigo-500 dark:text-indigo-400';
    default:
      return 'text-[#1259E8]';
  }
}

function draftFromScheduled(post: ScheduledPost, drafts: ContentDraft[]): ContentDraft {
  const existing = post.draftId ? drafts.find((d) => d.id === post.draftId) : undefined;
  if (existing) return existing;
  return {
    id: post.draftId || post.id,
    title: post.title,
    postType: post.postType,
    language: post.language,
    caption: post.caption,
    hashtags: post.hashtags,
    sourceAttribution: post.sourceAttribution || '',
    status: post.draftStatus || post.status,
    approvedAt: post.approvedAt,
    mediaItems:
      post.mediaItems && post.mediaItems.length > 0
        ? post.mediaItems
        : post.mediaThumbnailUrl
        ? [
            {
              id: `sched-media-${post.id}`,
              title: post.title,
              assetType: post.mediaType || (post.postType === 'reel' ? 'video' : 'image'),
              url: post.mediaThumbnailUrl,
              mimeType: '',
            },
          ]
        : [],
    activeSchedule: {
      id: post.id,
      status: post.status,
      scheduledFor: post.scheduledFor,
      instagramAccountId: post.instagramAccountId,
      accountHandle: post.accountHandle,
      lastError: post.errorMessage,
      reconciliationRequired: post.reconciliationRequired,
      igContainerId: post.igContainerId,
      containerStatus: post.containerStatus,
    },
    publishedRecord:
      post.permalink || post.igMediaId
        ? {
            id: post.igMediaId || post.id,
            igMediaId: post.igMediaId || '',
            permalink: post.permalink,
            publishedAt: post.publishedAt,
            accountHandle: post.accountHandle,
          }
        : null,
    duplicateArticleWarnings: post.duplicateArticleWarnings,
    createdAt: post.scheduledFor,
  };
}

export function CalendarPage() {
  const {
    activeWorkspaceId,
    scheduledPosts,
    contentDrafts,
    instagramAccounts,
    setContentDrafts,
    setInstagramAccounts,
    upsertScheduledPost,
    updatePostStatus,
    reschedulePost,
    backendConnected,
    isDemoMode,
  } = useAppStore();

  const [statusFilter, setStatusFilter] = useState('all');
  const [draftFilter, setDraftFilter] = useState<'all' | 'approved' | 'awaiting_review' | 'scheduled' | 'published'>('all');
  const [busyId, setBusyId] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);

  const [scheduleTarget, setScheduleTarget] = useState<{
    draft: ContentDraft;
    mode: 'schedule' | 'reschedule';
    existingScheduleId?: string;
    initialScheduledFor?: string;
    initialAccountId?: string;
  } | null>(null);

  const [publishTarget, setPublishTarget] = useState<{
    draft: ContentDraft;
    existingScheduleId?: string;
    initialAccountId?: string;
  } | null>(null);

  const [detailsTarget, setDetailsTarget] = useState<{
    draft: ContentDraft;
    tab: DraftModalTab;
  } | null>(null);

  const [cancelConfirmId, setCancelConfirmId] = useState<string | null>(null);

  const refreshPublishing = useCallback(async (silent = false) => {
    if (isDemoMode || !backendConnected) return;
    if (!silent) setRefreshing(true);
    try {
      const requests: Promise<unknown>[] = [
        newspilotApi.publishing.drafts(),
        newspilotApi.publishing.schedule(),
      ];
      if (activeWorkspaceId) {
        requests.push(newspilotApi.instagram.accounts(activeWorkspaceId));
      }
      const [draftsRes, schedRes, igRes] = await Promise.all(requests) as Array<{ data: unknown } | undefined>;
      if (draftsRes) {
        setContentDrafts(unwrapList<Record<string, unknown>>(draftsRes.data).map(mapApiDraft));
      }
      if (schedRes) {
        const mapped = unwrapList<Record<string, unknown>>(schedRes.data).map(mapApiScheduledPost);
        useAppStore.setState({ scheduledPosts: mapped });
      }
      if (igRes) {
        setInstagramAccounts(unwrapList<Record<string, unknown>>(igRes.data).map(mapApiInstagramAccount));
      }
    } catch (err) {
      if (!silent) {
        toast.error(extractApiError(err, 'Failed to refresh publishing data.').message);
      }
    } finally {
      if (!silent) setRefreshing(false);
    }
  }, [activeWorkspaceId, backendConnected, isDemoMode, setContentDrafts, setInstagramAccounts]);

  useEffect(() => {
    void refreshPublishing(true);
  }, [refreshPublishing]);

  const connectedAccounts = useMemo(
    () => instagramAccounts.filter((a) => a.status === 'connected' || a.status === 'expiring'),
    [instagramAccounts]
  );

  const filteredPosts = scheduledPosts.filter((p) => statusFilter === 'all' || p.status === statusFilter);
  const filteredDrafts = contentDrafts.filter((d) => draftFilter === 'all' || d.status === draftFilter);

  const approvedCount = contentDrafts.filter((d) => d.status === 'approved').length;

  const findActiveScheduleForDraft = (draft: ContentDraft): ScheduledPost | undefined =>
    scheduledPosts.find(
      (p) => p.draftId === draft.id && (p.status === 'scheduled' || p.status === 'processing')
    );

  const handleApproveDraft = async (draftId: string) => {
    if (isDemoMode) {
      setContentDrafts(
        contentDrafts.map((d) =>
          d.id === draftId ? { ...d, status: 'approved', approvedAt: new Date().toISOString() } : d
        )
      );
      toast.message('Draft approved in Demo Mode.');
      return;
    }
    setBusyId(draftId);
    try {
      const resp = await newspilotApi.publishing.approveDraft(draftId);
      const updated = mapApiDraft(resp.data as Record<string, unknown>);
      setContentDrafts(contentDrafts.map((d) => (d.id === draftId ? updated : d)));
      toast.success('Draft approved and ready to schedule or publish.');
    } catch (err) {
      toast.error(extractApiError(err, 'Failed to approve draft.').message);
    } finally {
      setBusyId(null);
    }
  };

  const handleSaveCaption = async (payload: {
    caption: string;
    hashtags: string[];
    postType: PostType;
    title: string;
  }) => {
    if (!detailsTarget) return;
    const draftId = detailsTarget.draft.id;
    if (isDemoMode) {
      setContentDrafts(
        contentDrafts.map((d) => (d.id === draftId ? { ...d, ...payload } : d))
      );
      toast.message('Updated in Demo Mode.');
      setDetailsTarget(null);
      return;
    }
    setBusyId(draftId);
    try {
      const resp = await newspilotApi.publishing.updateDraft(draftId, {
        title: payload.title,
        caption: payload.caption,
        hashtags: payload.hashtags,
        post_type: payload.postType,
      });
      const updated = mapApiDraft(resp.data as Record<string, unknown>);
      setContentDrafts(contentDrafts.map((d) => (d.id === draftId ? updated : d)));
      await refreshPublishing(true);
      toast.success('Draft caption and format saved.');
      setDetailsTarget(null);
    } catch (err) {
      toast.error(extractApiError(err, 'Failed to save draft changes.').message);
    } finally {
      setBusyId(null);
    }
  };

  const handleConfirmSchedule = async (payload: {
    draftId: string;
    existingScheduleId?: string;
    instagramAccountId: string;
    scheduledForUtc: string;
    caption: string;
    hashtags: string[];
    postType: PostType;
    captionChanged: boolean;
  }) => {
    if (isDemoMode) {
      if (payload.existingScheduleId) {
        reschedulePost(payload.existingScheduleId, payload.scheduledForUtc);
        toast.message('Rescheduled in Demo Mode.');
      } else {
        toast.message('Scheduling requires a connected Django backend.');
      }
      setScheduleTarget(null);
      return;
    }
    setBusyId(payload.existingScheduleId || payload.draftId);
    try {
      if (payload.captionChanged) {
        await newspilotApi.publishing.updateDraft(payload.draftId, {
          caption: payload.caption,
          hashtags: payload.hashtags,
          post_type: payload.postType,
        });
      }
      if (payload.existingScheduleId) {
        const resp = await newspilotApi.publishing.updateSchedule(payload.existingScheduleId, {
          instagram_account: payload.instagramAccountId,
          scheduled_for: payload.scheduledForUtc,
        });
        upsertScheduledPost(mapApiScheduledPost(resp.data as Record<string, unknown>));
        toast.success('Post rescheduled (saved in UTC, displayed in IST).');
      } else {
        const resp = await newspilotApi.publishing.createSchedule({
          draft: payload.draftId,
          instagram_account: payload.instagramAccountId,
          scheduled_for: payload.scheduledForUtc,
        });
        upsertScheduledPost(mapApiScheduledPost(resp.data as Record<string, unknown>));
        toast.success('Post scheduled in database.');
      }
      await refreshPublishing(true);
      setScheduleTarget(null);
    } catch (err) {
      toast.error(extractApiError(err, 'Failed to save schedule.').message);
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
      await refreshPublishing(true);
      toast.success('Post re-queued for retry.');
    } catch (err) {
      toast.error(extractApiError(err, 'Failed to retry post.').message);
    } finally {
      setBusyId(null);
    }
  };

  const handleReconcile = async (id: string) => {
    if (isDemoMode) return;
    setBusyId(id);
    try {
      const resp = await newspilotApi.publishing.reconcile(id);
      const data = resp.data as Record<string, unknown>;
      await refreshPublishing(true);
      if (data.published) {
        toast.success('Reconciled: post is confirmed live on Instagram.');
      } else {
        toast.info(String(data.detail || 'Reconciliation checked; no matching live post found yet.'));
      }
    } catch (err) {
      toast.error(extractApiError(err, 'Failed to reconcile post.').message);
    } finally {
      setBusyId(null);
    }
  };

  const handleCancelSchedule = async (id: string) => {
    if (isDemoMode) {
      updatePostStatus(id, 'cancelled');
      setCancelConfirmId(null);
      toast.message('Cancelled in Demo Mode.');
      return;
    }
    setBusyId(id);
    try {
      const resp = await newspilotApi.publishing.cancelSchedule(id);
      upsertScheduledPost(mapApiScheduledPost(resp.data as Record<string, unknown>));
      await refreshPublishing(true);
      toast.success('Scheduled post cancelled. Draft is back to approved.');
    } catch (err) {
      toast.error(extractApiError(err, 'Failed to cancel scheduled post.').message);
    } finally {
      setCancelConfirmId(null);
      setBusyId(null);
    }
  };

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-display text-2xl font-bold tracking-tight">Content Calendar</h1>
          <p className="text-sm text-slate-500 mt-1">
            All timestamps are stored in UTC on Django and displayed in Asia/Kolkata (IST).
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <div className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] px-3 py-2 text-xs">
            <Instagram className="w-3.5 h-3.5 text-[#1259E8]" />
            {connectedAccounts.length > 0 ? (
              <span className="font-medium text-slate-800 dark:text-slate-100">
                @{connectedAccounts[0].username.replace(/^@/, '')}
                {connectedAccounts.length > 1 ? ` +${connectedAccounts.length - 1}` : ''}
              </span>
            ) : (
              <span className="text-slate-500">No Instagram account connected</span>
            )}
          </div>

          <button
            type="button"
            onClick={() => void refreshPublishing(false)}
            disabled={refreshing || isDemoMode || !backendConnected}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] px-3 py-2 text-xs font-medium hover:bg-slate-50 dark:hover:bg-[#132548] disabled:opacity-50"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${refreshing ? 'animate-spin' : ''}`} />
            <span>Refresh</span>
          </button>
        </div>
      </div>

      {/* Content drafts section — prominently shows actions for approved drafts */}
      <div className="rounded-xl border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 dark:border-[#1E325C] px-6 py-4">
          <div>
            <h2 className="font-display font-semibold text-base text-slate-900 dark:text-slate-100">
              Content drafts ({contentDrafts.length})
            </h2>
            <p className="text-xs text-slate-500 mt-0.5">
              {approvedCount > 0
                ? `${approvedCount} approved draft${approvedCount > 1 ? 's' : ''} ready to schedule or publish.`
                : 'Approve drafts to unlock Schedule Post and Publish Now controls.'}
            </p>
          </div>
          <select
            value={draftFilter}
            onChange={(e) => setDraftFilter(e.target.value as typeof draftFilter)}
            className="rounded-lg border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0B1120] px-3 py-1.5 text-xs font-medium"
          >
            <option value="all">All drafts</option>
            <option value="approved">Approved ({approvedCount})</option>
            <option value="awaiting_review">Awaiting review</option>
            <option value="scheduled">Scheduled</option>
            <option value="published">Published</option>
          </select>
        </div>

        {filteredDrafts.length === 0 ? (
          <div className="py-8 px-6 text-center text-sm text-slate-500">
            No content drafts match this filter.
          </div>
        ) : (
          <div className="divide-y divide-slate-100 dark:divide-[#1E325C]">
            {filteredDrafts.map((draft) => {
              const activeSched = findActiveScheduleForDraft(draft);
              const isPublished = draft.status === 'published' || Boolean(draft.publishedRecord);
              const isApproved = draft.status === 'approved';
              const isScheduled = draft.status === 'scheduled' || Boolean(activeSched);
              const duplicateWarnings = draft.duplicateArticleWarnings || [];
              const previewLabel = draft.postType === 'reel' ? 'Preview Reel' : 'Preview';
              const primaryMediaUrl = draft.mediaItems?.[0]?.url;

              return (
                <div
                  key={draft.id}
                  className="px-6 py-4 flex flex-col lg:flex-row lg:items-center justify-between gap-4 hover:bg-slate-50/70 dark:hover:bg-[#132548]/30"
                >
                  <div className="flex items-start gap-3.5 min-w-0 flex-1">
                    <DraftMediaPreview
                      mediaItems={draft.mediaItems}
                      fallbackUrl={primaryMediaUrl}
                      postType={draft.postType}
                      compact
                    />
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <p className="text-sm font-semibold text-slate-900 dark:text-slate-100 truncate">
                          {draft.title}
                        </p>
                        <span className={`text-[11px] font-medium capitalize ${statusTone(draft.status)}`}>
                          {draft.status.replace('_', ' ')}
                        </span>
                        <span className="text-[11px] text-slate-400 uppercase">
                          {draft.postType} · {draft.language}
                        </span>
                      </div>
                      <p className="text-xs text-slate-500 line-clamp-2 mt-0.5">{draft.caption}</p>

                      {duplicateWarnings.length > 0 && (
                        <p className="mt-1.5 inline-flex items-center gap-1 text-[11px] text-amber-600 dark:text-amber-400 font-medium">
                          <AlertTriangle className="w-3 h-3 shrink-0" />
                          <span>
                            Repeated article used in {duplicateWarnings.length} other draft
                            {duplicateWarnings.length > 1 ? 's' : ''}
                          </span>
                        </p>
                      )}

                      {activeSched && (
                        <p className="mt-1 text-[11px] text-[#1259E8]">
                          Scheduled for {formatIstTime(activeSched.scheduledFor)} on {activeSched.accountHandle}
                        </p>
                      )}

                      {draft.publishedRecord?.permalink && (
                        <a
                          href={draft.publishedRecord.permalink}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="mt-1 inline-flex items-center gap-1 text-[11px] text-emerald-600 dark:text-emerald-400 underline font-medium"
                        >
                          <span>View published Instagram post</span>
                          <ExternalLink className="w-3 h-3" />
                        </a>
                      )}
                    </div>
                  </div>

                  <div className="flex flex-wrap items-center gap-2 shrink-0">
                    <button
                      type="button"
                      onClick={() => setDetailsTarget({ draft, tab: 'preview' })}
                      className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-slate-200 dark:border-[#1E325C] text-xs font-medium hover:bg-slate-100 dark:hover:bg-[#132548]"
                    >
                      <Eye className="w-3.5 h-3.5" />
                      <span>{previewLabel}</span>
                    </button>

                    {!isPublished && (
                      <button
                        type="button"
                        onClick={() => setDetailsTarget({ draft, tab: 'edit' })}
                        className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-slate-200 dark:border-[#1E325C] text-xs font-medium hover:bg-slate-100 dark:hover:bg-[#132548]"
                      >
                        <FileEdit className="w-3.5 h-3.5" />
                        <span>Edit Caption</span>
                      </button>
                    )}

                    {!isApproved && !isScheduled && !isPublished && draft.status !== 'cancelled' && (
                      <button
                        type="button"
                        disabled={busyId === draft.id}
                        onClick={() => void handleApproveDraft(draft.id)}
                        className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-emerald-600 text-white text-xs font-semibold hover:bg-emerald-700 disabled:opacity-60"
                      >
                        <CheckCircle2 className="w-3.5 h-3.5" />
                        <span>Approve</span>
                      </button>
                    )}

                    {(isApproved || isScheduled) && !isPublished && (
                      <>
                        <button
                          type="button"
                          disabled={busyId === draft.id || (!isDemoMode && connectedAccounts.length === 0)}
                          onClick={() => {
                            if (activeSched) {
                              setScheduleTarget({
                                draft,
                                mode: 'reschedule',
                                existingScheduleId: activeSched.id,
                                initialScheduledFor: activeSched.scheduledFor,
                                initialAccountId: activeSched.instagramAccountId,
                              });
                            } else {
                              setScheduleTarget({ draft, mode: 'schedule' });
                            }
                          }}
                          title={
                            activeSched
                              ? 'This draft already has an active schedule — click to reschedule'
                              : connectedAccounts.length === 0 && !isDemoMode
                              ? 'Connect an Instagram account first'
                              : 'Schedule this draft'
                          }
                          className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg border border-[#1259E8]/40 bg-[#1259E8]/10 text-[#1259E8] text-xs font-semibold hover:bg-[#1259E8]/20 disabled:opacity-40 disabled:cursor-not-allowed"
                        >
                          <CalendarClock className="w-3.5 h-3.5" />
                          <span>{activeSched ? 'Reschedule' : 'Schedule Post'}</span>
                        </button>

                        <button
                          type="button"
                          disabled={!backendConnected || isDemoMode || busyId === draft.id}
                          onClick={() =>
                            setPublishTarget({
                              draft,
                              existingScheduleId: activeSched?.id,
                              initialAccountId: activeSched?.instagramAccountId,
                            })
                          }
                          title={
                            backendConnected && !isDemoMode
                              ? 'Run preflight checks and publish'
                              : 'Requires connected Django backend'
                          }
                          className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-[#1259E8] text-white text-xs font-semibold hover:bg-blue-600 disabled:opacity-40 disabled:cursor-not-allowed"
                        >
                          <Send className="w-3.5 h-3.5" />
                          <span>Publish Now</span>
                        </button>
                      </>
                    )}

                    <button
                      type="button"
                      onClick={() => setDetailsTarget({ draft, tab: 'details' })}
                      className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-slate-200 dark:border-[#1E325C] text-xs font-medium hover:bg-slate-100 dark:hover:bg-[#132548]"
                    >
                      <Info className="w-3.5 h-3.5" />
                      <span>View Details</span>
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* Scheduled posts table */}
      <div className="rounded-xl border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 dark:border-[#1E325C] px-6 py-4">
          <h2 className="font-display font-semibold text-base text-slate-900 dark:text-slate-100">
            Scheduled & published posts ({filteredPosts.length})
          </h2>

          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="rounded-lg border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0B1120] px-3 py-1.5 text-xs font-medium"
          >
            <option value="all">All statuses</option>
            <option value="scheduled">Scheduled</option>
            <option value="processing">Processing</option>
            <option value="awaiting_review">Awaiting review</option>
            <option value="published">Published</option>
            <option value="failed">Failed</option>
            <option value="cancelled">Cancelled</option>
          </select>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-slate-200 dark:border-[#1E325C] text-left text-xs text-slate-500">
                <th className="py-3 px-6 font-medium">Content</th>
                <th className="py-3 px-4 font-medium">Account</th>
                <th className="py-3 px-4 font-medium">Scheduled (IST)</th>
                <th className="py-3 px-4 font-medium">Status</th>
                <th className="py-3 px-6 font-medium text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-[#1E325C]">
              {filteredPosts.length === 0 ? (
                <tr>
                  <td colSpan={5} className="py-10 px-6 text-center text-sm text-slate-500">
                    No scheduled posts found for this workspace.
                  </td>
                </tr>
              ) : (
                filteredPosts.map((post) => {
                  const linkedDraft = draftFromScheduled(post, contentDrafts);
                  const canModify =
                    post.status !== 'published' && post.status !== 'processing' && post.status !== 'cancelled';

                  return (
                    <tr key={post.id} className="hover:bg-slate-50 dark:hover:bg-[#132548]/40 align-top">
                      <td className="py-4 px-6 max-w-md">
                        <div className="flex items-start gap-3">
                          <DraftMediaPreview
                            mediaItems={post.mediaItems}
                            fallbackUrl={post.mediaThumbnailUrl}
                            postType={post.postType}
                            compact
                          />
                          <div className="min-w-0">
                            <p className="font-medium text-slate-900 dark:text-slate-100 truncate">
                              {post.title}
                            </p>
                            <p className="text-[11px] text-slate-400 uppercase mt-0.5">
                              {post.postType} · {post.language}
                            </p>
                            <p className="text-xs text-slate-500 mt-1 line-clamp-1">{post.caption}</p>

                            {post.duplicateArticleWarnings && post.duplicateArticleWarnings.length > 0 && (
                              <p className="mt-1 inline-flex items-center gap-1 text-[11px] text-amber-600 dark:text-amber-400">
                                <AlertTriangle className="w-3 h-3 shrink-0" />
                                <span>Repeated news article warning</span>
                              </p>
                            )}

                            {post.reconciliationRequired && (
                              <p className="mt-1 inline-flex items-center gap-1 text-[11px] text-amber-600 dark:text-amber-400 font-medium">
                                <ShieldAlert className="w-3 h-3 shrink-0" />
                                <span>Uncertain publish status — reconcile before retrying</span>
                              </p>
                            )}

                            {post.errorMessage && (
                              <p className="mt-1 text-xs text-red-500 break-words">{post.errorMessage}</p>
                            )}

                            {post.permalink && (
                              <a
                                href={post.permalink}
                                target="_blank"
                                rel="noopener noreferrer"
                                className="mt-1.5 inline-flex items-center gap-1 text-xs text-emerald-600 dark:text-emerald-400 underline font-medium"
                              >
                                <span>Instagram post</span>
                                <ExternalLink className="w-3 h-3" />
                              </a>
                            )}
                          </div>
                        </div>
                      </td>

                      <td className="py-4 px-4 text-xs font-medium text-slate-700 dark:text-slate-200 whitespace-nowrap">
                        {post.accountHandle}
                      </td>

                      <td className="py-4 px-4 whitespace-nowrap">
                        <div className="font-mono text-xs tabular-nums text-slate-800 dark:text-slate-100">
                          {formatIstTime(post.scheduledFor)}
                        </div>
                        {post.publishedAt && (
                          <div className="text-[11px] text-emerald-600 dark:text-emerald-400 font-mono mt-0.5">
                            Live: {formatIstTime(post.publishedAt)}
                          </div>
                        )}
                      </td>

                      <td className="py-4 px-4 text-xs font-medium capitalize whitespace-nowrap">
                        <span className={statusTone(post.status)}>
                          {post.status.replace('_', ' ')}
                        </span>
                        {post.containerStatus && post.status !== 'published' && (
                          <div className="text-[10px] font-mono text-slate-400 mt-0.5">
                            {post.containerStatus}
                          </div>
                        )}
                      </td>

                      <td className="py-4 px-6 text-right whitespace-nowrap">
                        <div className="inline-flex flex-wrap justify-end gap-1.5">
                          <button
                            type="button"
                            onClick={() => setDetailsTarget({ draft: linkedDraft, tab: 'preview' })}
                            className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border border-slate-200 dark:border-[#1E325C] text-xs hover:bg-slate-100 dark:hover:bg-[#132548]"
                          >
                            <Eye className="w-3 h-3" />
                            <span>Preview</span>
                          </button>

                          {canModify && (
                            <button
                              type="button"
                              disabled={busyId === post.id}
                              onClick={() =>
                                setScheduleTarget({
                                  draft: linkedDraft,
                                  mode: 'reschedule',
                                  existingScheduleId: post.id,
                                  initialScheduledFor: post.scheduledFor,
                                  initialAccountId: post.instagramAccountId,
                                })
                              }
                              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border border-slate-200 dark:border-[#1E325C] text-xs hover:bg-slate-100 dark:hover:bg-[#132548] disabled:opacity-50"
                            >
                              <CalendarClock className="w-3 h-3" />
                              <span>Reschedule</span>
                            </button>
                          )}

                          {post.reconciliationRequired && (
                            <button
                              type="button"
                              disabled={busyId === post.id || isDemoMode}
                              onClick={() => void handleReconcile(post.id)}
                              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border border-amber-500/40 bg-amber-500/10 text-amber-700 dark:text-amber-300 text-xs font-medium disabled:opacity-50"
                            >
                              <ShieldAlert className="w-3 h-3" />
                              <span>Reconcile</span>
                            </button>
                          )}

                          {post.status === 'failed' && !post.reconciliationRequired && (
                            <button
                              type="button"
                              disabled={busyId === post.id}
                              onClick={() => void handleRetry(post.id)}
                              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border border-slate-200 dark:border-[#1E325C] text-xs disabled:opacity-60"
                            >
                              <RefreshCw className="w-3 h-3" />
                              <span>Retry</span>
                            </button>
                          )}

                          {canModify && (
                            <button
                              type="button"
                              disabled={!backendConnected || isDemoMode || busyId === post.id}
                              onClick={() =>
                                setPublishTarget({
                                  draft: linkedDraft,
                                  existingScheduleId: post.id,
                                  initialAccountId: post.instagramAccountId,
                                })
                              }
                              className="inline-flex items-center gap-1 px-3 py-1.5 rounded-md bg-[#1259E8] text-white text-xs font-medium disabled:opacity-40 disabled:cursor-not-allowed"
                            >
                              <Send className="w-3 h-3" />
                              <span>Publish Now</span>
                            </button>
                          )}

                          {canModify && !post.reconciliationRequired && (
                            cancelConfirmId === post.id ? (
                              <span className="inline-flex items-center gap-1">
                                <button
                                  type="button"
                                  disabled={busyId === post.id}
                                  onClick={() => void handleCancelSchedule(post.id)}
                                  className="px-2 py-1.5 rounded-md bg-red-600 text-white text-xs font-medium disabled:opacity-50"
                                >
                                  Confirm
                                </button>
                                <button
                                  type="button"
                                  onClick={() => setCancelConfirmId(null)}
                                  className="px-2 py-1.5 rounded-md border border-slate-200 dark:border-[#1E325C] text-xs"
                                >
                                  Keep
                                </button>
                              </span>
                            ) : (
                              <button
                                type="button"
                                disabled={busyId === post.id}
                                onClick={() => setCancelConfirmId(post.id)}
                                className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border border-red-500/30 text-red-600 dark:text-red-400 text-xs hover:bg-red-500/10 disabled:opacity-50"
                              >
                                <XCircle className="w-3 h-3" />
                                <span>Cancel</span>
                              </button>
                            )
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Dialogs */}
      {scheduleTarget && (
        <SchedulePostModal
          draft={scheduleTarget.draft}
          accounts={instagramAccounts}
          mode={scheduleTarget.mode}
          existingScheduleId={scheduleTarget.existingScheduleId}
          initialScheduledFor={scheduleTarget.initialScheduledFor}
          initialAccountId={scheduleTarget.initialAccountId}
          submitting={Boolean(busyId)}
          onClose={() => setScheduleTarget(null)}
          onConfirm={handleConfirmSchedule}
        />
      )}

      {publishTarget && (
        <PublishNowModal
          draft={publishTarget.draft}
          accounts={instagramAccounts}
          existingScheduleId={publishTarget.existingScheduleId}
          initialAccountId={publishTarget.initialAccountId}
          isDemoMode={isDemoMode}
          onClose={() => setPublishTarget(null)}
          onPublishedOrUpdated={async (message, kind) => {
            if (kind === 'success') {
              toast.success(message);
            } else {
              toast.info(message);
            }
            await refreshPublishing(true);
          }}
        />
      )}

      {detailsTarget && (
        <DraftDetailsModal
          draft={detailsTarget.draft}
          initialTab={detailsTarget.tab}
          saving={Boolean(busyId)}
          onClose={() => setDetailsTarget(null)}
          onSaveCaption={handleSaveCaption}
        />
      )}
    </div>
  );
}
