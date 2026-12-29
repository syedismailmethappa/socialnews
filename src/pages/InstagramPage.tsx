import { useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { Instagram, RefreshCw, ShieldCheck, Unplug } from 'lucide-react';
import { toast } from 'sonner';
import { useAppStore, mapApiInstagramAccount } from '../stores/useAppStore';
import { extractApiError, newspilotApi } from '../services/api';
import { formatIstTime } from '../utils/cn';

const OAUTH_ERROR_MESSAGES: Record<string, string> = {
  access_denied: 'Instagram authorization was cancelled or denied.',
  missing_params: 'Instagram callback was missing required parameters.',
  invalid_state: 'Instagram OAuth session was invalid, expired, or already used. Please try again.',
  state_replayed: 'Instagram OAuth session was already used. Please try again.',
  forbidden: 'Your workspace role does not have permission to connect Instagram.',
  exchange_failed: 'Failed to complete Instagram token exchange. Existing connection was preserved.',
  no_business_account: 'No Instagram Professional account is linked to your accessible Facebook Page.',
  missing_publish_permission:
    'Publishing permission was not granted during reauthorization. Existing connection and token were preserved.',
  missing_insights_permission:
    'Insights permission (instagram_manage_insights) was not verified for this Instagram account. Existing connection and token were preserved.',
  invalid_token:
    'Returned Meta token was invalid. Existing connection and token were preserved.',
  app_mismatch:
    'Returned Meta token does not belong to this app. Existing connection and token were preserved.',
  token_verification_failed:
    'Unable to verify the Meta Unified Login token. Existing connection and token were preserved.',
  account_mismatch:
    'The authorized Instagram account does not match your connected workspace account. Existing connection and token were preserved.',
  permissions_unverified:
    'Meta permissions could not be verified. Existing connection and token were preserved.',
  token_persistence_failed:
    'Unable to securely save the new Instagram token. Existing connection and token were preserved.',
};

export function InstagramPage() {
  const {
    backendConnected,
    isDemoMode,
    activeWorkspaceId,
    instagramAccounts,
    setInstagramAccounts,
  } = useAppStore();
  const [searchParams, setSearchParams] = useSearchParams();
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const oauthStatus = searchParams.get('instagram');
    if (!oauthStatus) return;

    const insights = searchParams.get('insights');
    const reason = searchParams.get('reason') || '';
    const nextParams = new URLSearchParams(searchParams);
    ['instagram', 'insights', 'permissions_verified', 'account_id', 'reason'].forEach((k) =>
      nextParams.delete(k)
    );
    setSearchParams(nextParams, { replace: true });

    if (oauthStatus === 'connected') {
      if (insights === 'granted') {
        toast.success('Instagram account connected with publishing and insights permissions.');
      } else {
        toast.warning(
          'Instagram account connected. Insights permission is still missing — reauthorize from Analytics to enable real insights.'
        );
      }
      if (!isDemoMode && activeWorkspaceId) {
        void newspilotApi.instagram
          .accounts(activeWorkspaceId)
          .then((resp) => {
            const rows = Array.isArray(resp.data) ? resp.data : [];
            setInstagramAccounts(rows.map((r) => mapApiInstagramAccount(r as Record<string, unknown>)));
          })
          .catch(() => {
            toast.error('Connected successfully, but failed to refresh account list.');
          });
      }
    } else if (oauthStatus === 'error') {
      toast.error(OAUTH_ERROR_MESSAGES[reason] || 'Instagram authorization failed. Please try again.');
    }
  }, [activeWorkspaceId, isDemoMode, searchParams, setInstagramAccounts, setSearchParams]);

  const handleConnect = async () => {
    if (isDemoMode || !activeWorkspaceId) {
      toast.info('Sign in to a workspace to connect an Instagram Professional account.');
      return;
    }
    setBusy(true);
    try {
      const resp = await newspilotApi.instagram.connect(activeWorkspaceId);
      const authUrl = resp.data?.authorization_url as string | undefined;
      if (!authUrl) {
        toast.error('Backend did not return an authorization URL.');
        return;
      }
      window.location.assign(authUrl);
    } catch (err) {
      toast.error(extractApiError(err, 'Failed to start Instagram OAuth flow.').message);
    } finally {
      setBusy(false);
    }
  };

  const handleRefresh = async (id: string) => {
    setBusy(true);
    try {
      const resp = await newspilotApi.instagram.refreshToken(id);
      const updated = mapApiInstagramAccount(resp.data as Record<string, unknown>);
      setInstagramAccounts(instagramAccounts.map((a) => (a.id === id ? updated : a)));
      toast.success('Instagram token refreshed.');
    } catch (err) {
      toast.error(extractApiError(err, 'Failed to refresh token.').message);
    } finally {
      setBusy(false);
    }
  };

  const handleDisconnect = async (id: string) => {
    setBusy(true);
    try {
      await newspilotApi.instagram.disconnect(id);
      setInstagramAccounts(
        instagramAccounts.map((a) => (a.id === id ? { ...a, status: 'disconnected', canPublish: false } : a))
      );
      toast.success('Instagram account disconnected.');
    } catch (err) {
      toast.error(extractApiError(err, 'Failed to disconnect account.').message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-6 max-w-4xl">
      <div>
        <h1 className="font-display text-2xl font-bold tracking-tight">Instagram Integration</h1>
        <p className="text-sm text-slate-500 mt-1">
          Official Meta Graph API OAuth flow for Instagram Professional accounts. Tokens are Fernet-encrypted server-side.
        </p>
      </div>

      <div className="rounded-xl border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] p-6 space-y-5">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-lg bg-[#1259E8]/10 text-[#1259E8] flex items-center justify-center">
              <Instagram className="w-5 h-5" />
            </div>
            <div>
              <h2 className="font-display font-semibold text-base">Connect Instagram Account</h2>
              <p className="text-xs text-slate-500">
                Status:{' '}
                {isDemoMode
                  ? 'Disabled in Demo Mode'
                  : backendConnected
                  ? `${instagramAccounts.filter((a) => a.status === 'connected').length} connected account(s)`
                  : 'Backend OAuth unreachable'}
              </p>
            </div>
          </div>
          <button
            disabled={!backendConnected || isDemoMode || busy}
            onClick={() => void handleConnect()}
            className="px-4 py-2 rounded-lg bg-[#1259E8] text-white text-xs font-semibold disabled:opacity-45 disabled:cursor-not-allowed"
          >
            {busy ? 'Starting OAuth…' : 'Connect with Meta'}
          </button>
        </div>

        {instagramAccounts.length > 0 && (
          <div className="divide-y divide-slate-100 dark:divide-[#1E325C] pt-4 border-t border-slate-200 dark:border-[#1E325C]">
            {instagramAccounts.map((acc) => (
              <div key={acc.id} className="py-3 flex flex-wrap items-center justify-between gap-3">
                <div>
                  <p className="text-sm font-semibold text-slate-900 dark:text-slate-100">@{acc.username}</p>
                  <p className="text-xs text-slate-500 font-mono">
                    {acc.status} · {acc.loginMode}
                    {acc.tokenExpiresAt ? ` · Expires ${formatIstTime(acc.tokenExpiresAt)}` : ''}
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  {acc.status === 'connected' && (
                    <>
                      <button
                        disabled={busy}
                        onClick={() => void handleRefresh(acc.id)}
                        className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border border-slate-200 dark:border-[#1E325C] text-xs disabled:opacity-50"
                      >
                        <RefreshCw className="w-3 h-3" />
                        <span>Refresh</span>
                      </button>
                      <button
                        disabled={busy}
                        onClick={() => void handleDisconnect(acc.id)}
                        className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border border-red-500/25 text-red-600 dark:text-red-400 text-xs disabled:opacity-50"
                      >
                        <Unplug className="w-3 h-3" />
                        <span>Disconnect</span>
                      </button>
                    </>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}

        <div className="grid sm:grid-cols-2 gap-4 pt-4 border-t border-slate-200 dark:border-[#1E325C] text-xs">
          <div className="space-y-1">
            <p className="font-semibold text-slate-900 dark:text-slate-100">Instagram Login Scopes</p>
            <p className="font-mono text-slate-500">instagram_business_basic</p>
            <p className="font-mono text-slate-500">instagram_business_content_publish</p>
          </div>
          <div className="space-y-1">
            <p className="font-semibold text-slate-900 dark:text-slate-100">Security Controls</p>
            <p className="text-slate-500 flex items-center gap-1.5">
              <ShieldCheck className="w-3.5 h-3.5 text-emerald-500 shrink-0" />
              <span>Single-use expiring CSRF state hash</span>
            </p>
            <p className="text-slate-500 flex items-center gap-1.5">
              <ShieldCheck className="w-3.5 h-3.5 text-emerald-500 shrink-0" />
              <span>Fernet encryption via FIELD_ENCRYPTION_KEY</span>
            </p>
          </div>
        </div>
      </div>

      <div className="rounded-xl border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] p-6 space-y-2 text-xs text-slate-600 dark:text-slate-400 leading-relaxed">
        <p className="font-semibold text-slate-900 dark:text-slate-100">Meta App Review Checklist</p>
        <p>1. Configure INSTAGRAM_APP_ID, INSTAGRAM_APP_SECRET, and INSTAGRAM_REDIRECT_URI in backend/.env.</p>
        <p>2. Keep INSTAGRAM_LOGIN_MODE consistent with your selected scopes (never mix Facebook Page and Instagram Login token types).</p>
        <p>3. In Meta Development Mode, add your Instagram Professional account as an App Tester before submitting for App Review.</p>
      </div>
    </div>
  );
}
