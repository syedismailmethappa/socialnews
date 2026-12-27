import { useEffect, useRef, useState } from 'react';
import {
  CheckCircle2,
  ExternalLink,
  FileCheck2,
  FileText,
  History,
  ImagePlus,
  Loader2,
  Search,
  ShieldAlert,
  ShieldCheck,
  Upload,
  XCircle,
} from 'lucide-react';
import { toast } from 'sonner';
import { extractApiError, newspilotApi } from '../../services/api';
import { mapApiArticle } from '../../stores/useAppStore';
import type { NewsArticle } from '../../types';
import { formatIstTime } from '../../utils/cn';

const LICENSE_OPTIONS: Array<{ value: string; label: string }> = [
  { value: 'owned', label: 'Owned / Original photograph' },
  { value: 'licensed_agency', label: 'Licensed agency / stock' },
  { value: 'publisher_permission', label: 'Written publisher permission' },
  { value: 'cc_by', label: 'Creative Commons CC-BY' },
  { value: 'cc_by_sa', label: 'Creative Commons CC-BY-SA' },
  { value: 'cc0', label: 'CC0 / Public domain dedication' },
  { value: 'public_domain', label: 'Public domain' },
  { value: 'editorial_handout', label: 'Official press / handout' },
];

const AUDIT_ACTION_LABELS: Record<string, string> = {
  news_image_uploaded: 'Uploaded photo',
  news_image_replaced: 'Replaced photo',
  news_image_rights_invalidated: 'Prior rights cleared on photo change',
  news_image_rights_approved: 'Approved image rights',
  news_image_rights_rejected: 'Rejected image rights',
  news_text_only_approved: 'Approved text-only coverage',
  news_text_only_cleared: 'Cleared text-only approval',
  news_image_discovered_wikimedia: 'Found Wikimedia Commons photo (pending review)',
  news_image_auto_approved_licensed: 'Auto-approved verified open-license photo',
};

function isSafeHttpUrl(raw?: string): boolean {
  if (!raw) return false;
  try {
    const u = new URL(raw.trim());
    return u.protocol === 'https:' || u.protocol === 'http:';
  } catch {
    return false;
  }
}

function getRightsDisplay(article: NewsArticle): {
  status: string;
  label: string;
  tone: string;
  icon: 'ok' | 'warn' | 'err';
} {
  const rawStatus = article.imageRightsStatus;
  if (rawStatus === 'authorized') {
    return {
      status: 'authorized',
      label: article.imageRightsLabel || 'Rights approved',
      tone: 'text-emerald-700 dark:text-emerald-400 bg-emerald-500/10 border-emerald-500/25',
      icon: 'ok',
    };
  }
  if (rawStatus === 'text_only_approved' || (!article.imageUrl && article.textOnlyApproved)) {
    return {
      status: 'text_only_approved',
      label: article.imageRightsLabel || 'Text-only approved',
      tone: 'text-sky-700 dark:text-sky-400 bg-sky-500/10 border-sky-500/25',
      icon: 'ok',
    };
  }
  if (rawStatus === 'rejected') {
    return {
      status: 'rejected',
      label: article.imageRightsLabel || 'Rights rejected',
      tone: 'text-red-700 dark:text-red-400 bg-red-500/10 border-red-500/25',
      icon: 'err',
    };
  }
  if (!article.imageUrl || rawStatus === 'missing') {
    return {
      status: 'missing',
      label: article.imageRightsLabel || 'Missing photo',
      tone: 'text-slate-600 dark:text-slate-300 bg-slate-500/10 border-slate-400/25',
      icon: 'warn',
    };
  }
  return {
    status: 'rights_pending',
    label: article.imageRightsLabel || 'Rights pending approval',
    tone: 'text-amber-700 dark:text-amber-400 bg-amber-500/10 border-amber-500/25',
    icon: 'warn',
  };
}

interface ImageRightsPanelProps {
  article: NewsArticle;
  isDemoMode: boolean;
  onArticleUpdated: (updated: NewsArticle) => void;
}

export function ImageRightsPanel({ article, isDemoMode, onArticleUpdated }: ImageRightsPanelProps) {
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [openSection, setOpenSection] = useState<'none' | 'replace' | 'permission' | 'text_only' | 'audit'>('none');
  const [busy, setBusy] = useState<string | null>(null);

  // Replace / Upload state
  const [replaceTab, setReplaceTab] = useState<'upload' | 'url'>('upload');
  const [replaceUrl, setReplaceUrl] = useState('');
  const [replaceCredit, setReplaceCredit] = useState('');
  const [replaceNote, setReplaceNote] = useState('');

  // Permission recording state
  const [licenseType, setLicenseType] = useState(article.imageLicenseType || 'publisher_permission');
  const [attribution, setAttribution] = useState(article.imageCredit || '');
  const [evidence, setEvidence] = useState(article.imagePermissionEvidence || '');
  const [rightsNote, setRightsNote] = useState(article.imageRightsNote || '');
  const [rightsConfirmed, setRightsConfirmed] = useState(false);

  // Text-only approval state
  const [textOnlyReason, setTextOnlyReason] = useState(article.textOnlyReason || '');
  const [textOnlyConfirmed, setTextOnlyConfirmed] = useState(false);

  // Audit entries
  const [auditEntries, setAuditEntries] = useState(article.imageRightsAudit || []);
  const [auditLoading, setAuditLoading] = useState(false);

  useEffect(() => {
    setOpenSection('none');
    setReplaceUrl('');
    setReplaceCredit('');
    setReplaceNote('');
    setLicenseType(article.imageLicenseType || 'publisher_permission');
    setAttribution(article.imageCredit || '');
    setEvidence(article.imagePermissionEvidence || '');
    setRightsNote(article.imageRightsNote || '');
    setRightsConfirmed(false);
    setTextOnlyReason(article.textOnlyReason || '');
    setTextOnlyConfirmed(false);
    setAuditEntries(article.imageRightsAudit || []);
  }, [article.id, article.imageUrl, article.imageRightsStatus, article.textOnlyApproved]);

  const rights = getRightsDisplay(article);
  const hasPhoto = Boolean(article.imageUrl);

  const loadAudit = async () => {
    if (isDemoMode) return;
    setAuditLoading(true);
    try {
      const resp = await newspilotApi.news.imageRightsAudit(article.id);
      const data = resp.data as { results?: NewsArticle['imageRightsAudit'] };
      if (Array.isArray(data.results)) setAuditEntries(data.results);
    } catch {
      // Keep cached entries silently
    } finally {
      setAuditLoading(false);
    }
  };

  const applyServerArticle = (raw: Record<string, unknown> | undefined) => {
    if (raw) {
      const mapped = mapApiArticle(raw);
      onArticleUpdated(mapped);
      if (mapped.imageRightsAudit) setAuditEntries(mapped.imageRightsAudit);
    }
  };

  const handleUploadFile = async (file: File) => {
    if (isDemoMode) {
      toast.info('Photo upload requires a connected backend session.');
      return;
    }
    setBusy('upload');
    try {
      const formData = new FormData();
      formData.append('file', file);
      if (replaceCredit.trim()) formData.append('credit', replaceCredit.trim());
      if (replaceNote.trim()) formData.append('note', replaceNote.trim());
      const resp = await newspilotApi.news.uploadPhoto(article.id, formData);
      const data = resp.data as { article?: Record<string, unknown>; synced_video_projects?: number };
      applyServerArticle(data.article);
      setReplaceCredit('');
      setReplaceNote('');
      setOpenSection('permission');
      toast.success(
        data.synced_video_projects
          ? `Photo uploaded and synced to ${data.synced_video_projects} video project(s). Re-record rights approval before publishing.`
          : 'Licensed photo uploaded. Record permission details to approve image rights.'
      );
    } catch (err) {
      toast.error(extractApiError(err, 'Failed to upload photo.').message);
    } finally {
      setBusy(null);
      if (fileInputRef.current) fileInputRef.current.value = '';
    }
  };

  const handleReplaceUrl = async () => {
    if (isDemoMode) {
      toast.info('Replacing photos requires a connected backend session.');
      return;
    }
    const cleanUrl = replaceUrl.trim();
    if (!cleanUrl.startsWith('https://')) {
      toast.error('Enter a valid HTTPS image URL.');
      return;
    }
    setBusy('replace-url');
    try {
      const resp = await newspilotApi.news.replaceImage(article.id, {
        image_url: cleanUrl,
        image_source: 'manual_url',
        credit: replaceCredit.trim(),
        note: replaceNote.trim(),
      });
      const data = resp.data as { article?: Record<string, unknown>; synced_video_projects?: number };
      applyServerArticle(data.article);
      setReplaceUrl('');
      setReplaceCredit('');
      setReplaceNote('');
      setOpenSection('permission');
      toast.success(
        data.synced_video_projects
          ? `Photo replaced and ${data.synced_video_projects} video project(s) marked for re-render. Previous rights approval was cleared.`
          : 'Photo replaced. Previous rights approval was cleared — record permission before approving.'
      );
    } catch (err) {
      toast.error(extractApiError(err, 'Failed to replace photo.').message);
    } finally {
      setBusy(null);
    }
  };

  const handleDiscoverLicensed = async () => {
    if (isDemoMode) {
      toast.info('Wikimedia Commons discovery requires a connected backend session.');
      return;
    }
    setBusy('discover');
    try {
      const resp = await newspilotApi.news.discoverLicensedImage(article.id);
      const data = resp.data as {
        status?: string;
        auto_approved?: boolean;
        reason?: string;
        article?: Record<string, unknown>;
      };
      applyServerArticle(data.article);
      if (data.status === 'auto_approved') {
        toast.success('Verified Wikimedia Commons photo found and auto-approved with full attribution.');
      } else if (data.status === 'discovered_pending') {
        toast.success('Verified Wikimedia Commons photo found. Review and approve rights before publishing.');
        setOpenSection('permission');
      } else {
        toast.info(data.reason || 'No suitable licensed Wikimedia Commons photo found. You can upload one or approve text-only coverage.');
      }
    } catch (err) {
      toast.error(extractApiError(err, 'Wikimedia Commons lookup failed.').message);
    } finally {
      setBusy(null);
    }
  };

  const handleRightsDecision = async (decision: 'approve' | 'reject') => {
    if (isDemoMode) {
      toast.info('Recording image rights requires a connected backend session.');
      return;
    }
    if (decision === 'approve') {
      if (!licenseType) {
        toast.error('Select a license type before approving.');
        return;
      }
      if (!attribution.trim()) {
        toast.error('Enter photo credit / attribution before approving.');
        return;
      }
      if (!evidence.trim()) {
        toast.error('Provide permission evidence (reference or HTTPS link) before approving.');
        return;
      }
      if (!rightsConfirmed) {
        toast.error('Confirm you have verified rights before approving.');
        return;
      }
    }
    setBusy(decision);
    try {
      const resp = await newspilotApi.news.approveImageRights(article.id, {
        decision,
        license_type: licenseType,
        attribution: attribution.trim(),
        credit: attribution.trim(),
        permission_evidence: evidence.trim(),
        note: rightsNote.trim(),
        confirmed: rightsConfirmed,
      });
      const data = resp.data as { article?: Record<string, unknown> };
      applyServerArticle(data.article);
      setRightsConfirmed(false);
      setOpenSection('none');
      toast.success(
        decision === 'approve'
          ? 'Image rights approved and synced to linked video scenes.'
          : 'Image rights marked as rejected.'
      );
    } catch (err) {
      toast.error(extractApiError(err, 'Failed to save image rights decision.').message);
    } finally {
      setBusy(null);
    }
  };

  const handleTextOnly = async (enabled: boolean) => {
    if (isDemoMode) {
      toast.info('Text-only approval requires a connected backend session.');
      return;
    }
    if (enabled && (!textOnlyReason.trim() || !textOnlyConfirmed)) {
      toast.error('Provide a reason and confirm text-only news coverage.');
      return;
    }
    setBusy('text-only');
    try {
      const resp = await newspilotApi.news.approveTextOnly(article.id, {
        enabled,
        reason: textOnlyReason.trim(),
        confirmed: enabled ? textOnlyConfirmed : true,
      });
      const data = resp.data as { article?: Record<string, unknown> };
      applyServerArticle(data.article);
      setTextOnlyConfirmed(false);
      setOpenSection('none');
      toast.success(enabled ? 'Text-only coverage approved.' : 'Text-only approval cleared.');
    } catch (err) {
      toast.error(extractApiError(err, 'Failed to update text-only approval.').message);
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="px-6 py-4 border-b border-slate-200 dark:border-[#1F2A40] bg-slate-50/70 dark:bg-[#090D16] space-y-3">
      {/* Summary Row */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2 text-xs font-semibold text-slate-800 dark:text-slate-100">
          {rights.icon === 'ok' ? (
            <ShieldCheck className="w-4 h-4 text-emerald-500 shrink-0" />
          ) : rights.icon === 'err' ? (
            <ShieldAlert className="w-4 h-4 text-red-500 shrink-0" />
          ) : (
            <ShieldAlert className="w-4 h-4 text-amber-500 shrink-0" />
          )}
          <span>Image Rights</span>
          <span className={`inline-flex items-center px-2 py-0.5 rounded border text-[11px] font-medium ${rights.tone}`}>
            {rights.label}
          </span>
        </div>

        {!isDemoMode && (
          <div className="flex flex-wrap items-center gap-1.5">
            <button
              type="button"
              disabled={busy !== null}
              onClick={() => void handleDiscoverLicensed()}
              className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md border border-slate-300 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] text-[11px] font-medium hover:bg-slate-100 dark:hover:bg-[#151E30] disabled:opacity-50"
            >
              {busy === 'discover' ? (
                <Loader2 className="w-3.5 h-3.5 animate-spin text-[#3B82F6]" />
              ) : (
                <Search className="w-3.5 h-3.5 text-[#3B82F6]" />
              )}
              <span>Find Licensed Photo</span>
            </button>
            <button
              type="button"
              onClick={() => setOpenSection(openSection === 'replace' ? 'none' : 'replace')}
              className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md border border-slate-300 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] text-[11px] font-medium hover:bg-slate-100 dark:hover:bg-[#151E30]"
            >
              <ImagePlus className="w-3.5 h-3.5 text-[#3B82F6]" />
              <span>Replace Photo / Upload</span>
            </button>
            <button
              type="button"
              disabled={!hasPhoto}
              onClick={() => setOpenSection(openSection === 'permission' ? 'none' : 'permission')}
              className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md border border-slate-300 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] text-[11px] font-medium hover:bg-slate-100 dark:hover:bg-[#151E30] disabled:opacity-45"
            >
              <FileCheck2 className="w-3.5 h-3.5 text-emerald-500" />
              <span>Record Permission</span>
            </button>
            <button
              type="button"
              onClick={() => setOpenSection(openSection === 'text_only' ? 'none' : 'text_only')}
              className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md border border-slate-300 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] text-[11px] font-medium hover:bg-slate-100 dark:hover:bg-[#151E30]"
            >
              <FileText className="w-3.5 h-3.5 text-sky-500" />
              <span>{article.textOnlyApproved ? 'Text-Only Settings' : 'Text-Only Coverage'}</span>
            </button>
            <button
              type="button"
              onClick={() => {
                const next = openSection === 'audit' ? 'none' : 'audit';
                setOpenSection(next);
                if (next === 'audit') void loadAudit();
              }}
              className="inline-flex items-center gap-1 px-2 py-1 rounded-md border border-slate-200 dark:border-[#1F2A40] text-[11px] text-slate-500 hover:bg-slate-100 dark:hover:bg-[#151E30]"
              title="Image rights audit log"
            >
              <History className="w-3.5 h-3.5" />
            </button>
          </div>
        )}
      </div>

      {/* Metadata Grid */}
      <div className="grid sm:grid-cols-2 gap-x-6 gap-y-1.5 text-[11px]">
        <div className="flex items-baseline gap-1.5 min-w-0">
          <span className="text-slate-500 shrink-0">Photo source:</span>
          <span className="font-medium text-slate-700 dark:text-slate-200 truncate">
            {article.imageSource || (hasPhoto ? 'rss / publisher' : 'None')}
          </span>
        </div>
        <div className="flex items-baseline gap-1.5 min-w-0">
          <span className="text-slate-500 shrink-0">Credit / Attribution:</span>
          <span className="font-medium text-slate-700 dark:text-slate-200 truncate">
            {article.imageCredit || article.imageLicense || 'Not recorded'}
          </span>
        </div>
        <div className="sm:col-span-2 flex items-center gap-1.5 min-w-0">
          <span className="text-slate-500 shrink-0">Image URL:</span>
          {article.imageUrl ? (
            <>
              <span className="font-mono text-[10px] text-slate-600 dark:text-slate-300 truncate">{article.imageUrl}</span>
              {isSafeHttpUrl(article.imageUrl) && (
                <a
                  href={article.imageUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="text-[#3B82F6] shrink-0"
                  title="Open image URL"
                >
                  <ExternalLink className="w-3 h-3" />
                </a>
              )}
            </>
          ) : (
            <span className="text-slate-400">No photo attached</span>
          )}
        </div>
        {article.imageSourcePageUrl && isSafeHttpUrl(article.imageSourcePageUrl) && (
          <div className="sm:col-span-2 flex items-center gap-1.5 min-w-0">
            <span className="text-slate-500 shrink-0">Original source page:</span>
            <a
              href={article.imageSourcePageUrl}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1 font-mono text-[10px] text-[#3B82F6] hover:underline truncate"
            >
              <span className="truncate">{article.imageSourcePageUrl}</span>
              <ExternalLink className="w-3 h-3 shrink-0" />
            </a>
          </div>
        )}
        {article.imageLicenseUrl && isSafeHttpUrl(article.imageLicenseUrl) && (
          <div className="sm:col-span-2 flex items-center gap-1.5 min-w-0">
            <span className="text-slate-500 shrink-0">License URL:</span>
            <a
              href={article.imageLicenseUrl}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1 font-mono text-[10px] text-[#3B82F6] hover:underline truncate"
            >
              <span className="truncate">{article.imageLicenseUrl}</span>
              <ExternalLink className="w-3 h-3 shrink-0" />
            </a>
          </div>
        )}
        {article.imageAutoApproved && article.imageRightsApprovedAt && (
          <div className="sm:col-span-2 text-[10px] text-emerald-700 dark:text-emerald-400">
            Auto-approved via verified Wikimedia Commons license on {formatIstTime(article.imageRightsApprovedAt)}
            {article.imageLicenseType ? ` · ${article.imageLicenseType.replace(/_/g, ' ').toUpperCase()}` : ''}
          </div>
        )}
        {article.imageRightsApprovedByEmail && article.imageRightsApprovedAt && (
          <div className="sm:col-span-2 text-[10px] text-emerald-700 dark:text-emerald-400">
            Approved by {article.imageRightsApprovedByEmail} on {formatIstTime(article.imageRightsApprovedAt)}
            {article.imageLicenseType ? ` · ${article.imageLicenseType.replace(/_/g, ' ')}` : ''}
          </div>
        )}
        {article.textOnlyApproved && (
          <div className="sm:col-span-2 text-[10px] text-sky-700 dark:text-sky-400">
            Text-only coverage approved
            {article.textOnlyApprovedByEmail ? ` by ${article.textOnlyApprovedByEmail}` : ''}
            {article.textOnlyReason ? ` — ${article.textOnlyReason}` : ''}
          </div>
        )}
      </div>

      {/* Replace Photo / Upload Licensed Photo */}
      {openSection === 'replace' && (
        <div className="rounded-lg border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] p-3.5 space-y-3">
          <div className="flex items-center justify-between gap-2">
            <p className="text-xs font-semibold">Replace Photo / Upload Licensed Photo</p>
            <div className="inline-flex rounded-md border border-slate-200 dark:border-[#1F2A40] p-0.5 text-[11px]">
              <button
                type="button"
                onClick={() => setReplaceTab('upload')}
                className={`px-2 py-0.5 rounded ${replaceTab === 'upload' ? 'bg-[#3B82F6] text-white' : 'text-slate-500'}`}
              >
                Upload file
              </button>
              <button
                type="button"
                onClick={() => setReplaceTab('url')}
                className={`px-2 py-0.5 rounded ${replaceTab === 'url' ? 'bg-[#3B82F6] text-white' : 'text-slate-500'}`}
              >
                HTTPS URL
              </button>
            </div>
          </div>

          <p className="text-[11px] text-amber-700 dark:text-amber-400">
            Replacing the photo clears any prior rights approval and requires re-rendering linked videos before publishing.
          </p>

          <div className="grid sm:grid-cols-2 gap-2">
            <input
              value={replaceCredit}
              onChange={(e) => setReplaceCredit(e.target.value)}
              placeholder="Optional photo credit / photographer"
              className="rounded-md border border-slate-300 dark:border-[#1F2A40] bg-transparent px-2.5 py-1.5 text-[11px]"
            />
            <input
              value={replaceNote}
              onChange={(e) => setReplaceNote(e.target.value)}
              placeholder="Optional editorial note"
              className="rounded-md border border-slate-300 dark:border-[#1F2A40] bg-transparent px-2.5 py-1.5 text-[11px]"
            />
          </div>

          {replaceTab === 'upload' ? (
            <div className="flex items-center gap-2">
              <input
                ref={fileInputRef}
                type="file"
                accept="image/png,image/jpeg,image/webp"
                className="hidden"
                onChange={(e) => {
                  const file = e.target.files?.[0];
                  if (file) void handleUploadFile(file);
                }}
              />
              <button
                type="button"
                disabled={busy !== null}
                onClick={() => fileInputRef.current?.click()}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md bg-[#3B82F6] text-white text-[11px] font-medium disabled:opacity-50"
              >
                {busy === 'upload' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Upload className="w-3.5 h-3.5" />}
                <span>{busy === 'upload' ? 'Uploading…' : 'Choose PNG / JPEG / WebP'}</span>
              </button>
              <span className="text-[10px] text-slate-500">Min 200×120 px, max 15 MB</span>
            </div>
          ) : (
            <div className="flex items-center gap-2">
              <input
                value={replaceUrl}
                onChange={(e) => setReplaceUrl(e.target.value)}
                placeholder="https://example.com/licensed-news-photo.jpg"
                className="flex-1 rounded-md border border-slate-300 dark:border-[#1F2A40] bg-transparent px-2.5 py-1.5 text-[11px] font-mono"
              />
              <button
                type="button"
                disabled={busy !== null || !replaceUrl.trim()}
                onClick={() => void handleReplaceUrl()}
                className="px-3 py-1.5 rounded-md bg-[#3B82F6] text-white text-[11px] font-medium disabled:opacity-50"
              >
                {busy === 'replace-url' ? 'Saving…' : 'Replace'}
              </button>
            </div>
          )}
        </div>
      )}

      {/* Record Image Permission */}
      {openSection === 'permission' && (
        <div className="rounded-lg border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] p-3.5 space-y-3">
          <p className="text-xs font-semibold">Record Image Permission</p>
          <div className="grid sm:grid-cols-2 gap-2.5">
            <div>
              <label className="block text-[10px] text-slate-500 mb-1">License type *</label>
              <select
                value={licenseType}
                onChange={(e) => setLicenseType(e.target.value)}
                className="w-full rounded-md border border-slate-300 dark:border-[#1F2A40] bg-white dark:bg-[#090D16] px-2.5 py-1.5 text-[11px]"
              >
                {LICENSE_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-[10px] text-slate-500 mb-1">Attribution / Credit *</label>
              <input
                value={attribution}
                onChange={(e) => setAttribution(e.target.value)}
                placeholder="e.g. Photo by Jane Doe / Reuters"
                className="w-full rounded-md border border-slate-300 dark:border-[#1F2A40] bg-transparent px-2.5 py-1.5 text-[11px]"
              />
            </div>
            <div className="sm:col-span-2">
              <label className="block text-[10px] text-slate-500 mb-1">Permission evidence (reference, email ID, or license URL) *</label>
              <input
                value={evidence}
                onChange={(e) => setEvidence(e.target.value)}
                placeholder="e.g. https://commons.wikimedia.org/wiki/File:... or Email permission ref #4821"
                className="w-full rounded-md border border-slate-300 dark:border-[#1F2A40] bg-transparent px-2.5 py-1.5 text-[11px]"
              />
            </div>
            <div className="sm:col-span-2">
              <label className="block text-[10px] text-slate-500 mb-1">Editorial note (optional)</label>
              <input
                value={rightsNote}
                onChange={(e) => setRightsNote(e.target.value)}
                placeholder="Any usage restrictions or expiration notes"
                className="w-full rounded-md border border-slate-300 dark:border-[#1F2A40] bg-transparent px-2.5 py-1.5 text-[11px]"
              />
            </div>
          </div>

          <label className="inline-flex items-start gap-2 text-[11px] text-slate-700 dark:text-slate-200 cursor-pointer">
            <input
              type="checkbox"
              checked={rightsConfirmed}
              onChange={(e) => setRightsConfirmed(e.target.checked)}
              className="mt-0.5 rounded border-slate-300"
            />
            <span>I confirm this photo is licensed or permitted for publication with the attribution recorded above.</span>
          </label>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={busy !== null}
              onClick={() => void handleRightsDecision('approve')}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md bg-emerald-600 text-white text-[11px] font-semibold hover:bg-emerald-700 disabled:opacity-50"
            >
              {busy === 'approve' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <CheckCircle2 className="w-3.5 h-3.5" />}
              <span>Approve Image Rights</span>
            </button>
            <button
              type="button"
              disabled={busy !== null}
              onClick={() => void handleRightsDecision('reject')}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md border border-red-500/40 text-red-600 dark:text-red-400 text-[11px] font-medium hover:bg-red-500/10 disabled:opacity-50"
            >
              <XCircle className="w-3.5 h-3.5" />
              <span>Reject Photo Rights</span>
            </button>
          </div>
        </div>
      )}

      {/* Text-Only Coverage */}
      {openSection === 'text_only' && (
        <div className="rounded-lg border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] p-3.5 space-y-3">
          <p className="text-xs font-semibold">Text-Only News Coverage</p>
          <p className="text-[11px] text-slate-500">
            Approve text-only publishing only when an authorized photograph is unavailable for this story.
          </p>
          <input
            value={textOnlyReason}
            onChange={(e) => setTextOnlyReason(e.target.value)}
            placeholder="Reason (e.g. No licensed press photo available from official source)"
            className="w-full rounded-md border border-slate-300 dark:border-[#1F2A40] bg-transparent px-2.5 py-1.5 text-[11px]"
          />
          <label className="inline-flex items-start gap-2 text-[11px] text-slate-700 dark:text-slate-200 cursor-pointer">
            <input
              type="checkbox"
              checked={textOnlyConfirmed}
              onChange={(e) => setTextOnlyConfirmed(e.target.checked)}
              className="mt-0.5 rounded border-slate-300"
            />
            <span>I explicitly approve publishing this article as text-only coverage without a photograph.</span>
          </label>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={busy !== null}
              onClick={() => void handleTextOnly(true)}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md bg-sky-600 text-white text-[11px] font-semibold hover:bg-sky-700 disabled:opacity-50"
            >
              {busy === 'text-only' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <FileText className="w-3.5 h-3.5" />}
              <span>Approve Text-Only Coverage</span>
            </button>
            {article.textOnlyApproved && (
              <button
                type="button"
                disabled={busy !== null}
                onClick={() => void handleTextOnly(false)}
                className="px-3 py-1.5 rounded-md border border-slate-300 dark:border-[#1F2A40] text-[11px] text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-[#151E30] disabled:opacity-50"
              >
                Clear Text-Only Approval
              </button>
            )}
          </div>
        </div>
      )}

      {/* Audit History */}
      {openSection === 'audit' && (
        <div className="rounded-lg border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] p-3 space-y-2">
          <p className="text-[11px] font-semibold text-slate-700 dark:text-slate-200">Image Rights Audit History</p>
          {auditLoading ? (
            <p className="text-[11px] text-slate-500 flex items-center gap-1.5">
              <Loader2 className="w-3 h-3 animate-spin" /> Loading audit trail…
            </p>
          ) : auditEntries.length === 0 ? (
            <p className="text-[11px] text-slate-500">No image rights changes recorded yet.</p>
          ) : (
            <ul className="divide-y divide-slate-200 dark:divide-[#1F2A40] text-[11px]">
              {auditEntries.slice(0, 12).map((entry) => (
                <li key={entry.id} className="py-1.5 flex flex-wrap items-center justify-between gap-2">
                  <span className="font-medium text-slate-700 dark:text-slate-200">
                    {AUDIT_ACTION_LABELS[entry.action] || entry.action}
                  </span>
                  <span className="text-[10px] text-slate-500">
                    {entry.actor_email || 'System'} · {entry.created_at ? formatIstTime(entry.created_at) : ''}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}
