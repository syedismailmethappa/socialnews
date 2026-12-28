import { useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { AlertCircle, ArrowRight, Eye, Loader2, Radio, ShieldCheck, Sparkles } from 'lucide-react';
import { toast } from 'sonner';
import { useAppStore } from '../stores/useAppStore';
import { playNewsBroadcastIntro, unlockBroadcastAudio } from '../utils/broadcastAudio';

const LOGO_SRC = '/assets/aistudio/IsmaNEWS_global_broadcast_logo_c12937e7.png';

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
    <div className="min-h-screen flex flex-col bg-[#F8FAFC] dark:bg-[#081225]">
      <div aria-hidden="true" className="h-[3px] w-full ismanews-hairline shrink-0" />

      <div className="flex-1 grid lg:grid-cols-12">
        {/* Left Editorial Broadcast Identity Panel */}
        <section className="hidden lg:flex lg:col-span-5 xl:col-span-6 relative flex-col justify-between p-12 bg-[#081225] text-[#F8FAFC] overflow-hidden border-r border-[#1E325C]">
          <div
            aria-hidden="true"
            className="pointer-events-none absolute -top-32 -right-32 w-[460px] h-[460px] rounded-full bg-[#1259E8]/20 blur-[120px]"
          />
          <div
            aria-hidden="true"
            className="pointer-events-none absolute -bottom-28 -left-20 w-[340px] h-[340px] rounded-full bg-[#F01832]/14 blur-[110px]"
          />

          <div className="relative z-10 flex items-center justify-between">
            <Link to="/" className="inline-flex items-center gap-3 group">
              <img
                src={LOGO_SRC}
                alt="IsmaNEWS"
                referrerPolicy="no-referrer"
                className="w-10 h-10 rounded-xl object-cover ring-1 ring-white/20 shrink-0"
              />
              <div className="leading-tight">
                <span className="block font-display text-xl font-extrabold tracking-[-0.03em] text-white">
                  Isma<span className="text-[#F01832]">NEWS</span>
                </span>
                <span className="block font-tamil text-[11px] text-slate-300">
                  டிஜிட்டல் தமிழ் செய்தி அறை
                </span>
              </div>
            </Link>
          </div>

          <div className="relative z-10 max-w-lg space-y-6">
            <p className="text-[11px] font-semibold uppercase tracking-[0.14em] text-[#60A5FA]">
              24/7 Tamil Digital Newsroom
            </p>
            <h2 className="font-display text-3xl xl:text-4xl font-extrabold leading-[1.12] tracking-[-0.03em] text-white text-balance">
              Verified journalism, broadcast-grade Tamil visuals, automated around the clock.
            </h2>
            <p className="font-tamil text-[15px] leading-relaxed text-slate-300">
              சரிபார்க்கப்பட்ட செய்திகள், உரிமம் பெற்ற புகைப்படங்கள் மற்றும் துல்லியமான தமிழ்
              வடிவமைப்புடன் 24 மணி நேரமும் தானியங்கி ஒளிபரப்பு.
            </p>

            <dl className="grid grid-cols-3 gap-5 pt-6 border-t border-[#1E325C]">
              <div>
                <dt className="text-[11px] font-medium text-slate-400">Daily Reels</dt>
                <dd className="font-mono text-2xl font-bold text-white tabular-nums mt-1">12</dd>
              </div>
              <div>
                <dt className="text-[11px] font-medium text-slate-400">Daily Images</dt>
                <dd className="font-mono text-2xl font-bold text-white tabular-nums mt-1">24</dd>
              </div>
              <div>
                <dt className="text-[11px] font-medium text-slate-400">Cadence</dt>
                <dd className="font-mono text-2xl font-bold text-white tabular-nums mt-1">2h</dd>
              </div>
            </dl>
          </div>

          <div className="relative z-10 flex flex-wrap items-center gap-x-6 gap-y-2 text-xs text-slate-400">
            <span className="inline-flex items-center gap-1.5">
              <ShieldCheck className="w-3.5 h-3.5 text-[#60A5FA]" />
              Rights-verified media
            </span>
            <span className="inline-flex items-center gap-1.5">
              <Radio className="w-3.5 h-3.5 text-[#F01832]" />
              IST scheduled cycles
            </span>
            <span className="inline-flex items-center gap-1.5">
              <Sparkles className="w-3.5 h-3.5 text-slate-300" />
              Editorial safeguards
            </span>
          </div>
        </section>

        {/* Right Form Panel */}
        <section className="lg:col-span-7 xl:col-span-6 flex flex-col justify-center items-center px-5 py-10 sm:px-10">
          <div className="w-full max-w-[440px] space-y-6">
            <div className="lg:hidden flex items-center gap-3">
              <Link to="/" className="inline-flex items-center gap-2.5">
                <img
                  src={LOGO_SRC}
                  alt="IsmaNEWS"
                  referrerPolicy="no-referrer"
                  className="w-9 h-9 rounded-xl object-cover ring-1 ring-slate-200 dark:ring-white/15 shrink-0"
                />
                <span className="font-display text-lg font-extrabold tracking-[-0.025em] text-[#081225] dark:text-[#F8FAFC]">
                  Isma<span className="text-[#F01832]">NEWS</span>
                </span>
              </Link>
            </div>

            <div className="rounded-2xl border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] p-7 sm:p-8 shadow-sm shadow-[#081225]/5 dark:shadow-none space-y-6">
              <div>
                <h1 className="font-display text-2xl font-bold tracking-[-0.025em] text-[#081225] dark:text-[#F8FAFC]">
                  {mode === 'login' ? 'Sign in to your newsroom' : 'Create your workspace'}
                </h1>
                <p className="text-sm text-slate-500 dark:text-slate-400 mt-1.5">
                  {mode === 'login'
                    ? 'Secured with short-lived access tokens and rotating HttpOnly refresh cookies.'
                    : 'New workspaces begin in Approval mode with Asia/Kolkata timezone.'}
                </p>
              </div>

              {!backendConnected && (
                <div className="rounded-xl border border-amber-500/30 bg-amber-50 dark:bg-amber-500/10 px-3.5 py-2.5 text-xs text-amber-900 dark:text-amber-200 flex items-start gap-2.5">
                  <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
                  <span>
                    Django authentication backend is currently unreachable. Real sign-in requires{' '}
                    <code className="font-mono">VITE_API_ORIGIN</code> to be configured.
                  </span>
                </div>
              )}

              {formError && (
                <div
                  role="alert"
                  className="rounded-xl border border-[#F01832]/30 bg-[#F01832]/[0.06] dark:bg-[#F01832]/15 px-3.5 py-2.5 text-xs text-[#C81028] dark:text-[#FF8A98] flex items-start gap-2.5"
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
                        className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1.5"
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
                        className="w-full min-h-[42px] rounded-xl border border-slate-300 dark:border-[#1E325C] bg-[#F8FAFC] dark:bg-[#081225] px-3.5 py-2 text-sm text-[#081225] dark:text-[#F8FAFC] placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-[#1259E8]/35 focus:border-[#1259E8] disabled:opacity-60"
                      />
                      {fieldErrors.full_name && (
                        <p className="text-xs text-[#F01832] dark:text-[#FF5B6E] mt-1">
                          {fieldErrors.full_name}
                        </p>
                      )}
                    </div>
                    <div>
                      <label
                        htmlFor="auth-workspace-name"
                        className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1.5"
                      >
                        Workspace name
                      </label>
                      <input
                        id="auth-workspace-name"
                        type="text"
                        disabled={submitting}
                        value={workspaceName}
                        onChange={(e) => setWorkspaceName(e.target.value)}
                        placeholder="e.g. IsmaNEWS Editorial Desk"
                        className="w-full min-h-[42px] rounded-xl border border-slate-300 dark:border-[#1E325C] bg-[#F8FAFC] dark:bg-[#081225] px-3.5 py-2 text-sm text-[#081225] dark:text-[#F8FAFC] placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-[#1259E8]/35 focus:border-[#1259E8] disabled:opacity-60"
                      />
                      {fieldErrors.workspace_name && (
                        <p className="text-xs text-[#F01832] dark:text-[#FF5B6E] mt-1">
                          {fieldErrors.workspace_name}
                        </p>
                      )}
                    </div>
                  </>
                )}

                <div>
                  <label
                    htmlFor="auth-email"
                    className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1.5"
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
                    className="w-full min-h-[42px] rounded-xl border border-slate-300 dark:border-[#1E325C] bg-[#F8FAFC] dark:bg-[#081225] px-3.5 py-2 text-sm text-[#081225] dark:text-[#F8FAFC] placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-[#1259E8]/35 focus:border-[#1259E8] disabled:opacity-60"
                  />
                  {fieldErrors.email && (
                    <p className="text-xs text-[#F01832] dark:text-[#FF5B6E] mt-1">
                      {fieldErrors.email}
                    </p>
                  )}
                </div>

                <div>
                  <label
                    htmlFor="auth-password"
                    className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1.5"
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
                    className="w-full min-h-[42px] rounded-xl border border-slate-300 dark:border-[#1E325C] bg-[#F8FAFC] dark:bg-[#081225] px-3.5 py-2 text-sm text-[#081225] dark:text-[#F8FAFC] placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-[#1259E8]/35 focus:border-[#1259E8] disabled:opacity-60"
                  />
                  {fieldErrors.password && (
                    <p className="text-xs text-[#F01832] dark:text-[#FF5B6E] mt-1">
                      {fieldErrors.password}
                    </p>
                  )}
                </div>

                <button
                  type="submit"
                  disabled={submitting}
                  className="w-full min-h-[44px] inline-flex items-center justify-center gap-2 py-2.5 px-4 rounded-xl bg-[#1259E8] hover:bg-[#0F49BD] text-white text-sm font-semibold transition-colors disabled:opacity-60 disabled:cursor-not-allowed"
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

              <div className="pt-4 border-t border-slate-200 dark:border-[#1E325C] space-y-3">
                <button
                  type="button"
                  onClick={handleExploreDemo}
                  disabled={submitting}
                  className="w-full min-h-[40px] inline-flex items-center justify-center gap-2 py-2 px-4 rounded-xl border border-slate-200 dark:border-[#1E325C] text-xs font-semibold text-slate-700 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-[#132548] transition-colors disabled:opacity-60"
                >
                  <Eye className="w-3.5 h-3.5" />
                  <span>Explore Demo (isolated sample data)</span>
                </button>

                <div className="flex items-center justify-between text-xs text-slate-500 dark:text-slate-400">
                  <span>
                    {mode === 'login' ? 'Need a workspace?' : 'Already have an account?'}
                  </span>
                  <Link
                    to={mode === 'login' ? '/signup' : '/login'}
                    onClick={() => {
                      setFormError(null);
                      setFieldErrors({});
                    }}
                    className="text-[#1259E8] dark:text-[#60A5FA] font-semibold hover:underline"
                  >
                    {mode === 'login' ? 'Sign up' : 'Sign in'}
                  </Link>
                </div>
              </div>
            </div>

            <div className="flex items-center justify-center gap-5 text-[11px] text-slate-500 dark:text-slate-400">
              <Link to="/privacy" className="hover:text-[#081225] dark:hover:text-white transition-colors">
                Privacy
              </Link>
              <Link to="/terms" className="hover:text-[#081225] dark:hover:text-white transition-colors">
                Terms
              </Link>
              <Link to="/contact" className="hover:text-[#081225] dark:hover:text-white transition-colors">
                Contact
              </Link>
            </div>
          </div>
        </section>
      </div>
    </div>
  );
}
