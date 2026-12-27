import { useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { AlertCircle, ArrowRight, Eye, Loader2 } from 'lucide-react';
import { toast } from 'sonner';
import { useAppStore } from '../stores/useAppStore';
import { playNewsBroadcastIntro, unlockBroadcastAudio } from '../utils/broadcastAudio';

export function AuthPage({ mode }: { mode: 'login' | 'signup' }) {
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [fullName, setFullName] = useState('');
  const [workspaceName, setWorkspaceName] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});

  const backendConnected = useAppStore((s) => s.backendConnected);
  const login = useAppStore((s) => s.login);
  const register = useAppStore((s) => s.register);
  const enterDemoMode = useAppStore((s) => s.enterDemoMode);
  const navigate = useNavigate();
  const location = useLocation();

  const redirectTarget = (() => {
    const state = location.state as { from?: { pathname?: string } } | null;
    return state?.from?.pathname?.startsWith('/app') ? state.from.pathname : '/app';
  })();

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (submitting) return;
    // Unlock audio context synchronously inside the user submit gesture.
    unlockBroadcastAudio();

    setFormError(null);
    setFieldErrors({});

    const cleanedEmail = email.trim().toLowerCase();
    const localErrors: Record<string, string> = {};
    if (!cleanedEmail || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(cleanedEmail)) {
      localErrors.email = 'Enter a valid email address.';
    }
    if (mode === 'signup') {
      if (password.length < 10) {
        localErrors.password = 'Password must be at least 10 characters long.';
      }
      if (!fullName.trim()) {
        localErrors.full_name = 'Enter your full name.';
      }
    } else if (!password) {
      localErrors.password = 'Enter your password.';
    }

    if (Object.keys(localErrors).length > 0) {
      setFieldErrors(localErrors);
      setFormError(Object.values(localErrors)[0]);
      return;
    }

    setSubmitting(true);
    try {
      const result =
        mode === 'login'
          ? await login(cleanedEmail, password)
          : await register({
              email: cleanedEmail,
              password,
              fullName: fullName.trim(),
              workspaceName: workspaceName.trim(),
            });

      if (!result.ok) {
        const msg = result.error?.message || 'Authentication failed. Please check your credentials.';
        setFormError(msg);
        setFieldErrors(result.error?.fieldErrors || {});
        toast.error(msg);
        return;
      }

      playNewsBroadcastIntro();
      navigate(redirectTarget, { replace: true });
    } finally {
      setSubmitting(false);
    }
  };

  const handleExploreDemo = () => {
    enterDemoMode();
    navigate('/app', { replace: true });
  };

  return (
    <div className="min-h-screen flex items-center justify-center bg-[#F8FAFC] dark:bg-[#090D16] px-4 py-12">
      <div className="w-full max-w-md rounded-2xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] p-8 space-y-6">
        <div>
          <Link to="/" className="inline-flex items-center gap-2.5 group">
            <img
              src="/assets/aistudio/IsmaNEWS_global_broadcast_logo_c12937e7.png"
              alt="IsmaNEWS"
              referrerPolicy="no-referrer"
              className="w-8 h-8 rounded-lg object-cover ring-1 ring-slate-200 dark:ring-white/15 shrink-0"
            />
            <span className="font-display font-bold text-lg tracking-tight text-slate-900 dark:text-white group-hover:text-blue-600 dark:group-hover:text-blue-400 transition-colors">
              IsmaNews
            </span>
          </Link>
          <h1 className="font-display text-2xl font-bold mt-4 text-slate-900 dark:text-white">
            {mode === 'login' ? 'Sign in to your newsroom' : 'Create your workspace'}
          </h1>
          <p className="text-sm text-slate-500 mt-1">
            {mode === 'login'
              ? 'Authenticates with short-lived access tokens and HttpOnly rotating refresh cookies.'
              : 'New workspaces start in Approval mode with Asia/Kolkata timezone.'}
          </p>
        </div>

        {!backendConnected && (
          <div className="rounded-lg border border-amber-500/30 bg-amber-50 dark:bg-amber-500/10 px-3.5 py-2.5 text-xs text-amber-900 dark:text-amber-200 flex items-start gap-2.5">
            <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
            <span>
              Django authentication backend is currently unreachable. Real sign-in requires the backend to be running with{' '}
              <code className="font-mono">VITE_API_ORIGIN</code> configured.
            </span>
          </div>
        )}

        {formError && (
          <div
            role="alert"
            className="rounded-lg border border-red-500/30 bg-red-50 dark:bg-red-500/10 px-3.5 py-2.5 text-xs text-red-700 dark:text-red-300 flex items-start gap-2.5"
          >
            <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
            <span>{formError}</span>
          </div>
        )}

        <form onSubmit={handleSubmit} noValidate className="space-y-4">
          {mode === 'signup' && (
            <>
              <div>
                <label
                  htmlFor="auth-full-name"
                  className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1.5"
                >
                  Full name
                </label>
                <input
                  id="auth-full-name"
                  type="text"
                  autoComplete="name"
                  disabled={submitting}
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  placeholder="Your full name"
                  className="w-full rounded-lg border border-slate-300 dark:border-[#1F2A40] bg-transparent px-3 py-2 text-sm text-slate-900 dark:text-slate-100 focus:outline-none focus:ring-2 focus:ring-[#3B82F6] disabled:opacity-60"
                />
                {fieldErrors.full_name && (
                  <p className="text-xs text-red-600 dark:text-red-400 mt-1">{fieldErrors.full_name}</p>
                )}
              </div>
              <div>
                <label
                  htmlFor="auth-workspace-name"
                  className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1.5"
                >
                  Workspace name
                </label>
                <input
                  id="auth-workspace-name"
                  type="text"
                  disabled={submitting}
                  value={workspaceName}
                  onChange={(e) => setWorkspaceName(e.target.value)}
                  placeholder="e.g. Morning Editorial Desk"
                  className="w-full rounded-lg border border-slate-300 dark:border-[#1F2A40] bg-transparent px-3 py-2 text-sm text-slate-900 dark:text-slate-100 focus:outline-none focus:ring-2 focus:ring-[#3B82F6] disabled:opacity-60"
                />
                {fieldErrors.workspace_name && (
                  <p className="text-xs text-red-600 dark:text-red-400 mt-1">{fieldErrors.workspace_name}</p>
                )}
              </div>
            </>
          )}

          <div>
            <label
              htmlFor="auth-email"
              className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1.5"
            >
              Work email
            </label>
            <input
              id="auth-email"
              type="email"
              autoComplete="email"
              required
              disabled={submitting}
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="editor@newsroom.org"
              className="w-full rounded-lg border border-slate-300 dark:border-[#1F2A40] bg-transparent px-3 py-2 text-sm text-slate-900 dark:text-slate-100 focus:outline-none focus:ring-2 focus:ring-[#3B82F6] disabled:opacity-60"
            />
            {fieldErrors.email && (
              <p className="text-xs text-red-600 dark:text-red-400 mt-1">{fieldErrors.email}</p>
            )}
          </div>

          <div>
            <label
              htmlFor="auth-password"
              className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1.5"
            >
              Password
            </label>
            <input
              id="auth-password"
              type="password"
              autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
              required
              minLength={mode === 'signup' ? 10 : undefined}
              disabled={submitting}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder={mode === 'signup' ? 'Minimum 10 characters' : 'Enter your password'}
              className="w-full rounded-lg border border-slate-300 dark:border-[#1F2A40] bg-transparent px-3 py-2 text-sm text-slate-900 dark:text-slate-100 focus:outline-none focus:ring-2 focus:ring-[#3B82F6] disabled:opacity-60"
            />
            {fieldErrors.password && (
              <p className="text-xs text-red-600 dark:text-red-400 mt-1">{fieldErrors.password}</p>
            )}
          </div>

          <button
            type="submit"
            disabled={submitting}
            className="w-full inline-flex items-center justify-center gap-2 py-2.5 px-4 rounded-lg bg-[#3B82F6] text-white text-sm font-semibold hover:bg-[#2563EB] transition-colors disabled:opacity-60 disabled:cursor-not-allowed"
          >
            {submitting ? (
              <>
                <Loader2 className="w-4 h-4 animate-spin" />
                <span>{mode === 'login' ? 'Signing in…' : 'Creating workspace…'}</span>
              </>
            ) : (
              <>
                <span>{mode === 'login' ? 'Sign in' : 'Create account'}</span>
                <ArrowRight className="w-4 h-4" />
              </>
            )}
          </button>
        </form>

        <div className="pt-4 border-t border-slate-200 dark:border-[#1F2A40] space-y-3">
          <button
            type="button"
            onClick={handleExploreDemo}
            disabled={submitting}
            className="w-full inline-flex items-center justify-center gap-2 py-2 px-4 rounded-lg border border-slate-300 dark:border-[#1F2A40] text-xs font-medium text-slate-700 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-[#151E30] transition-colors disabled:opacity-60"
          >
            <Eye className="w-3.5 h-3.5" />
            <span>Explore Demo (isolated sample data)</span>
          </button>

          <div className="flex items-center justify-between text-xs text-slate-500">
            <span>{mode === 'login' ? 'Need a workspace?' : 'Already have an account?'}</span>
            <Link
              to={mode === 'login' ? '/signup' : '/login'}
              onClick={() => {
                setFormError(null);
                setFieldErrors({});
              }}
              className="text-[#3B82F6] font-medium hover:underline"
            >
              {mode === 'login' ? 'Sign up' : 'Sign in'}
            </Link>
          </div>
        </div>
      </div>
    </div>
  );
}
