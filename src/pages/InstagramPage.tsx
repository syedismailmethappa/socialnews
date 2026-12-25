import { Instagram, ShieldCheck } from 'lucide-react';
import { toast } from 'sonner';
import { useAppStore } from '../stores/useAppStore';

export function InstagramPage() {
  const { backendConnected } = useAppStore();

  return (
    <div className="space-y-6 max-w-4xl">
      <div>
        <h1 className="font-display text-2xl font-bold tracking-tight">Instagram Integration</h1>
        <p className="text-sm text-slate-500 mt-1">
          Official Meta Graph API OAuth flow for Instagram Professional accounts. Tokens are Fernet-encrypted server-side.
        </p>
      </div>

      <div className="rounded-xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] p-6 space-y-5">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-lg bg-[#3B82F6]/10 text-[#3B82F6] flex items-center justify-center">
              <Instagram className="w-5 h-5" />
            </div>
            <div>
              <h2 className="font-display font-semibold text-base">Connect Instagram Account</h2>
              <p className="text-xs text-slate-500">
                Status: {backendConnected ? 'Ready for OAuth' : 'Backend OAuth not connected (Preview Mode)'}
              </p>
            </div>
          </div>
          <button
            disabled={!backendConnected}
            onClick={() => toast.info('Redirecting to official Meta OAuth dialog...')}
            className="px-4 py-2 rounded-lg bg-[#3B82F6] text-white text-xs font-semibold disabled:opacity-45 disabled:cursor-not-allowed"
          >
            Connect with Meta
          </button>
        </div>

        <div className="grid sm:grid-cols-2 gap-4 pt-4 border-t border-slate-200 dark:border-[#1F2A40] text-xs">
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

      <div className="rounded-xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] p-6 space-y-2 text-xs text-slate-600 dark:text-slate-400 leading-relaxed">
        <p className="font-semibold text-slate-900 dark:text-slate-100">Meta App Review Checklist</p>
        <p>1. Configure INSTAGRAM_APP_ID, INSTAGRAM_APP_SECRET, and INSTAGRAM_REDIRECT_URI in backend/.env.</p>
        <p>2. Keep INSTAGRAM_LOGIN_MODE consistent with your selected scopes (never mix Facebook Page and Instagram Login token types).</p>
        <p>3. In Meta Development Mode, add your Instagram Professional account as an App Tester before submitting for App Review.</p>
      </div>
    </div>
  );
}
