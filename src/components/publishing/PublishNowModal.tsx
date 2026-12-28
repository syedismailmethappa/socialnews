import { useCallback, useEffect, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  ExternalLink,
  Loader2,
  RefreshCw,
  Send,
  ShieldCheck,
  X,
  XCircle,
} from 'lucide-react';
import type { ContentDraft, InstagramAccount, PreflightReport } from '../../types';
import { extractApiError, newspilotApi } from '../../services/api';
import { DraftMediaPreview } from './DraftMediaPreview';

interface PublishNowModalProps {
  draft: ContentDraft;
  accounts: InstagramAccount[];
  existingScheduleId?: string;
  initialAccountId?: string;
  isDemoMode: boolean;
  onClose: () => void;
  onPublishedOrUpdated: (message: string, kind: 'success' | 'info') => Promise<void>;
}

interface CheckRow {
  label: string;
  ok: boolean;
  detail: string;
  blocking?: boolean;
}

export function PublishNowModal({
  draft,
  accounts,
  existingScheduleId,
  initialAccountId,
  isDemoMode,
  onClose,
  onPublishedOrUpdated,
}: PublishNowModalProps) {
  const usableAccounts = accounts.filter((a) => a.status === 'connected' || a.status === 'expiring');
  const selectableAccounts = usableAccounts.length > 0 ? usableAccounts : accounts;

  const [accountId, setAccountId] = useState(
    initialAccountId ||
      draft.activeSchedule?.instagramAccountId ||
      selectableAccounts.find((a) => a.canPublish)?.id ||
      selectableAccounts[0]?.id ||
      ''
  );
  const [preflight, setPreflight] = useState<PreflightReport | null>(null);
  const [loadingPreflight, setLoadingPreflight] = useState(false);
  const [preflightError, setPreflightError] = useState('');
  const [confirmLive, setConfirmLive] = useState(false);
  const [publishing, setPublishing] = useState(false);
  const [actionError, setActionError] = useState('');
  const [actionResult, setActionResult] = useState<{
    mode: 'dry_run' | 'published';
    message: string;
    permalink?: string;
    igMediaId?: string;
  } | null>(null);

  const runPreflight = useCallback(async () => {
    if (isDemoMode) {
      setPreflightError('Live preflight validation requires a connected Django backend.');
      return;
    }
    setLoadingPreflight(true);
    setPreflightError('');
    setConfirmLive(false);
    try {
      const resp = existingScheduleId && accountId === initialAccountId
        ? await newspilotApi.publishing.schedulePreflight(existingScheduleId, {
            dry_run: false,
            live_publish_authorized: true,
          })
        : await newspilotApi.publishing.draftPreflight(draft.id, {
            instagram_account_id: accountId || undefined,
            dry_run: false,
            live_publish_authorized: true,
          });
      setPreflight(resp.data as PreflightReport);
    } catch (err) {
      setPreflight(null);
      setPreflightError(extractApiError(err, 'Failed to run backend preflight checks.').message);
    } finally {
      setLoadingPreflight(false);
    }
  }, [accountId, draft.id, existingScheduleId, initialAccountId, isDemoMode]);

  useEffect(() => {
    void runPreflight();
  }, [runPreflight]);

  const envDryRun = preflight ? preflight.env_dry_run : true;
  const allowLiveEnv = preflight ? preflight.allow_live_publishing_env : false;
  const livePermittedByEnv = Boolean(preflight && !envDryRun && allowLiveEnv);
  const canLivePublish = Boolean(livePermittedByEnv && preflight?.ready_for_live_publish && confirmLive);

  const checks: CheckRow[] = preflight
    ? [
        {
          label: 'Editorial approval',
          ok: preflight.explicitly_approved,
          detail: preflight.explicitly_approved ? 'Approved for publishing' : 'Explicit approval required',
          blocking: true,
        },
        {
          label: 'Instagram account & permissions',
          ok:
            (preflight.account_status === 'connected' || preflight.account_status === 'expiring') &&
            preflight.can_publish &&
            (preflight.granted_scopes || []).some((s) =>
              ['instagram_content_publish', 'instagram_business_content_publish'].includes(s)
            ),
          detail: preflight.account_username
            ? `@${preflight.account_username.replace(/^@/, '')} · ${preflight.account_status} · ${
                preflight.can_publish ? 'can_publish' : 'publish disabled'
              }`
            : 'No connected account',
          blocking: true,
        },
        {
          label: 'Media URL availability',
          ok: preflight.media_url_valid,
          detail: preflight.media_url_valid
            ? 'Public HTTPS Cloudinary media URL validated'
            : 'Missing or invalid public media URL',
          blocking: true,
        },
        {
          label: 'Workspace automation status',
          ok: !preflight.workspace_paused,
          detail: preflight.workspace_paused ? 'Automation is paused' : 'Active',
          blocking: true,
        },
        {
          label: 'Reconciliation state',
          ok: !preflight.reconciliation_required,
          detail: preflight.reconciliation_required
            ? 'Uncertain previous attempt — reconcile before retrying'
            : 'Clean (no pending uncertain attempt)',
          blocking: true,
        },
        {
          label: 'Backend DRY_RUN setting',
          ok: !preflight.env_dry_run,
          detail: preflight.env_dry_run ? 'DRY_RUN=True (live publishing disabled)' : 'DRY_RUN=False',
          blocking: true,
        },
        {
          label: 'Backend ALLOW_LIVE_PUBLISHING',
          ok: preflight.allow_live_publishing_env,
          detail: preflight.allow_live_publishing_env
            ? 'ALLOW_LIVE_PUBLISHING=True'
            : 'ALLOW_LIVE_PUBLISHING=False',
          blocking: true,
        },
      ]
    : [];

  const duplicateWarnings = preflight?.duplicate_article_warnings?.length
    ? preflight.duplicate_article_warnings
    : (draft.duplicateArticleWarnings || []).map((w) => ({
        article_id: w.articleId,
        title: w.title,
        other_draft_id: w.otherDraftId,
        other_draft_title: w.otherDraftTitle,
        other_status: w.otherStatus,
        permalink: w.permalink,
      }));

  const ensureScheduleId = async (): Promise<string> => {
    if (existingScheduleId && accountId === initialAccountId) {
      return existingScheduleId;
    }
    if (preflight?.scheduled_post_id) {
      return preflight.scheduled_post_id;
    }
    if (draft.activeSchedule && ['scheduled', 'failed'].includes(draft.activeSchedule.status)) {
      if (draft.activeSchedule.instagramAccountId && draft.activeSchedule.instagramAccountId !== accountId) {
        await newspilotApi.publishing.updateSchedule(draft.activeSchedule.id, {
          instagram_account: accountId,
        });
      }
      return draft.activeSchedule.id;
    }
    const resp = await newspilotApi.publishing.createSchedule({
      draft: draft.id,
      instagram_account: accountId,
      scheduled_for: new Date().toISOString(),
    });
    return String((resp.data as Record<string, unknown>).id);
  };

  const handleAction = async (mode: 'dry_run' | 'live') => {
    setActionError('');
    setActionResult(null);
    if (!accountId) {
      setActionError('Select an Instagram account first.');
      return;
    }
    if (mode === 'live' && !canLivePublish) {
      setActionError('Complete all preflight checks and confirm live publishing first.');
      return;
    }
    setPublishing(true);
    try {
      const targetScheduleId = await ensureScheduleId();
      const resp = await newspilotApi.publishing.publishNow(targetScheduleId, {
        dry_run: mode === 'dry_run',
        live_publish_authorized: mode === 'live',
      });
      const data = resp.data as Record<string, unknown>;
      if (data.dry_run || data.skipped_publish) {
        const msg = String(data.reason || 'Dry-run check passed. No live Instagram post was submitted.');
        setActionResult({ mode: 'dry_run', message: msg });
        await onPublishedOrUpdated(msg, 'info');
      } else {
        const permalink = data.permalink ? String(data.permalink) : undefined;
        const igMediaId = data.ig_media_id ? String(data.ig_media_id) : undefined;
        const msg = 'Published live to Instagram.';
        setActionResult({ mode: 'published', message: msg, permalink, igMediaId });
        await onPublishedOrUpdated(msg, 'success');
      }
    } catch (err) {
      setActionError(extractApiError(err, 'Publish request was blocked or failed.').message);
      void runPreflight();
    } finally {
      setPublishing(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/70 backdrop-blur-xs p-4">
      <div className="w-full max-w-3xl max-h-[92vh] overflow-y-auto rounded-2xl border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] shadow-2xl">
        <div className="flex items-center justify-between gap-4 border-b border-slate-200 dark:border-[#1E325C] px-6 py-4">
          <div className="flex items-center gap-2.5">
            <ShieldCheck className="w-5 h-5 text-[#1259E8]" />
            <div>
              <h2 className="font-display text-lg font-semibold text-slate-900 dark:text-slate-100">
                Publish Now
              </h2>
              <p className="text-xs text-slate-500">
                Backend preflight runs before publishing and enforces DRY_RUN & ALLOW_LIVE_PUBLISHING.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            disabled={publishing}
            className="rounded-lg p-1.5 text-slate-400 hover:text-slate-700 dark:hover:text-slate-200 hover:bg-slate-100 dark:hover:bg-[#132548]"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="p-6 space-y-5">
          {duplicateWarnings.length > 0 && (
            <div className="rounded-xl border border-amber-500/40 bg-amber-500/10 p-3.5 text-xs text-amber-800 dark:text-amber-200 flex gap-2.5">
              <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5 text-amber-500" />
              <div>
                <p className="font-semibold">Repeated news article warning</p>
                <p className="mt-0.5">
                  Shared article found in: {duplicateWarnings.map((w) => `"${w.other_draft_title}" (${w.other_status})`).join(', ')}.
                </p>
              </div>
            </div>
          )}

          <div className="grid grid-cols-1 md:grid-cols-5 gap-6">
            <div className="md:col-span-2 space-y-3">
              <DraftMediaPreview mediaItems={draft.mediaItems} postType={draft.postType} />
              <div className="text-xs">
                <p className="font-medium text-slate-900 dark:text-slate-100">{draft.title}</p>
                <p className="text-slate-500 mt-1 line-clamp-3">{draft.caption}</p>
              </div>
            </div>

            <div className="md:col-span-3 space-y-4">
              <div className="flex items-end gap-2">
                <div className="flex-1">
                  <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1.5">
                    Target Instagram account
                  </label>
                  <select
                    value={accountId}
                    onChange={(e) => setAccountId(e.target.value)}
                    disabled={publishing || Boolean(existingScheduleId)}
                    className="w-full rounded-lg border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0B1120] px-3 py-2 text-sm disabled:opacity-60"
                  >
                    {selectableAccounts.length === 0 && <option value="">No account connected</option>}
                    {selectableAccounts.map((acc) => (
                      <option key={acc.id} value={acc.id}>
                        @{acc.username.replace(/^@/, '')} ({acc.loginMode || acc.status})
                      </option>
                    ))}
                  </select>
                </div>
                <button
                  type="button"
                  onClick={() => void runPreflight()}
                  disabled={loadingPreflight || publishing}
                  className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-200 dark:border-[#1E325C] text-xs font-medium hover:bg-slate-50 dark:hover:bg-[#132548] disabled:opacity-50"
                >
                  <RefreshCw className={`w-3.5 h-3.5 ${loadingPreflight ? 'animate-spin' : ''}`} />
                  <span>Recheck</span>
                </button>
              </div>

              <div className="rounded-xl border border-slate-200 dark:border-[#1E325C] bg-slate-50 dark:bg-[#0B1120] p-4 space-y-2.5">
                <div className="flex items-center justify-between">
                  <p className="text-xs font-semibold text-slate-700 dark:text-slate-200">
                    Backend preflight validation
                  </p>
                  {preflight && (
                    <span
                      className={`text-[11px] font-medium ${
                        preflight.ready_for_live_publish
                          ? 'text-emerald-600 dark:text-emerald-400'
                          : envDryRun
                          ? 'text-amber-600 dark:text-amber-400'
                          : 'text-red-600 dark:text-red-400'
                      }`}
                    >
                      {preflight.ready_for_live_publish
                        ? 'Ready for live publish'
                        : envDryRun
                        ? 'Dry-Run mode active'
                        : 'Blocked'}
                    </span>
                  )}
                </div>

                {loadingPreflight && (
                  <div className="flex items-center gap-2 text-xs text-slate-500 py-3">
                    <Loader2 className="w-3.5 h-3.5 animate-spin" />
                    <span>Running read-only preflight check…</span>
                  </div>
                )}

                {!loadingPreflight && preflightError && (
                  <p className="text-xs text-red-600 dark:text-red-400">{preflightError}</p>
                )}

                {!loadingPreflight && preflight && (
                  <ul className="space-y-2">
                    {checks.map((item) => (
                      <li key={item.label} className="flex items-start gap-2 text-xs">
                        {item.ok ? (
                          <CheckCircle2 className="w-3.5 h-3.5 text-emerald-500 shrink-0 mt-0.5" />
                        ) : (
                          <XCircle className="w-3.5 h-3.5 text-amber-500 shrink-0 mt-0.5" />
                        )}
                        <div className="min-w-0">
                          <span className="font-medium text-slate-800 dark:text-slate-100">{item.label}</span>
                          <span className="text-slate-500"> — {item.detail}</span>
                        </div>
                      </li>
                    ))}
                  </ul>
                )}

                {!loadingPreflight && preflight && preflight.blockers.length > 0 && (
                  <div className="pt-2 border-t border-slate-200 dark:border-[#1E325C] space-y-1">
                    <p className="text-[11px] font-semibold text-slate-600 dark:text-slate-300">Active blockers:</p>
                    {preflight.blockers.map((blocker, i) => (
                      <p key={i} className="text-[11px] text-amber-700 dark:text-amber-300">
                        • {blocker}
                      </p>
                    ))}
                  </div>
                )}
              </div>

              {preflight && livePermittedByEnv && preflight.ready_for_live_publish && (
                <label className="flex items-start gap-2.5 rounded-xl border border-red-500/30 bg-red-500/5 p-3 cursor-pointer text-xs">
                  <input
                    type="checkbox"
                    checked={confirmLive}
                    onChange={(e) => setConfirmLive(e.target.checked)}
                    disabled={publishing}
                    className="mt-0.5"
                  />
                  <span className="text-slate-700 dark:text-slate-200">
                    I confirm I want to publish this approved <strong>{draft.postType}</strong> live to{' '}
                    <strong>@{preflight.account_username.replace(/^@/, '')}</strong> now.
                  </span>
                </label>
              )}

              {actionError && (
                <div className="rounded-lg border border-red-500/30 bg-red-500/10 px-3 py-2 text-xs text-red-600 dark:text-red-400">
                  {actionError}
                </div>
              )}

              {actionResult && (
                <div
                  className={`rounded-lg border px-3 py-2.5 text-xs ${
                    actionResult.mode === 'published'
                      ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300'
                      : 'border-blue-500/30 bg-blue-500/10 text-blue-700 dark:text-blue-300'
                  }`}
                >
                  <p className="font-medium">{actionResult.message}</p>
                  {actionResult.permalink && (
                    <a
                      href={actionResult.permalink}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="mt-1 inline-flex items-center gap-1 underline font-medium"
                    >
                      <span>View on Instagram</span>
                      <ExternalLink className="w-3 h-3" />
                    </a>
                  )}
                </div>
              )}
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-end gap-2.5 border-t border-slate-200 dark:border-[#1E325C] pt-4">
            <button
              type="button"
              onClick={onClose}
              disabled={publishing}
              className="px-4 py-2 rounded-lg border border-slate-200 dark:border-[#1E325C] text-xs font-medium hover:bg-slate-50 dark:hover:bg-[#132548]"
            >
              Close
            </button>
            <button
              type="button"
              disabled={publishing || isDemoMode || !accountId || Boolean(actionResult?.mode === 'published')}
              onClick={() => void handleAction('dry_run')}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg border border-[#1259E8]/40 bg-[#1259E8]/10 text-[#1259E8] text-xs font-semibold hover:bg-[#1259E8]/20 disabled:opacity-50"
            >
              {publishing && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
              <span>Run Dry-Run Check</span>
            </button>
            <button
              type="button"
              disabled={publishing || !canLivePublish || Boolean(actionResult?.mode === 'published')}
              onClick={() => void handleAction('live')}
              title={
                livePermittedByEnv
                  ? 'Requires all preflight checks and explicit confirmation'
                  : 'Disabled because DRY_RUN=True or ALLOW_LIVE_PUBLISHING=False on backend'
              }
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-[#1259E8] text-white text-xs font-semibold hover:bg-blue-600 disabled:opacity-40 disabled:cursor-not-allowed"
            >
              {publishing ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Send className="w-3.5 h-3.5" />}
              <span>Publish Live</span>
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
