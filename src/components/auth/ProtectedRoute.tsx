import { Navigate, Outlet, useLocation } from 'react-router-dom';
import { Loader2 } from 'lucide-react';
import { useAppStore } from '../../stores/useAppStore';

function AuthLoadingScreen({ label = 'Verifying session…' }: { label?: string }) {
  return (
    <div className="min-h-screen flex items-center justify-center bg-[#F8FAFC] dark:bg-[#090D16] text-slate-600 dark:text-slate-300">
      <div className="flex items-center gap-3 text-sm font-medium">
        <Loader2 className="w-4 h-4 animate-spin text-[#3B82F6]" />
        <span>{label}</span>
      </div>
    </div>
  );
}

/**
 * Protects all routes under /app.
 * Waits for authentication initialization AND workspace data hydration before rendering.
 * Allows entry only for genuinely authenticated Django users or users who explicitly selected Demo Mode.
 */
export function ProtectedRoute() {
  const authStatus = useAppStore((s) => s.authStatus);
  const dataHydrated = useAppStore((s) => s.dataHydrated);
  const location = useLocation();

  if (authStatus === 'initializing') {
    return <AuthLoadingScreen label="Verifying session…" />;
  }

  if (authStatus === 'unauthenticated') {
    return <Navigate to="/login" state={{ from: location }} replace />;
  }

  if (authStatus === 'authenticated' && !dataHydrated) {
    return <AuthLoadingScreen label="Loading workspace data…" />;
  }

  return <Outlet />;
}


/**
 * Prevents authenticated users from landing back on /login or /signup.
 */
export function PublicAuthRoute({ children }: { children: React.ReactNode }) {
  const authStatus = useAppStore((s) => s.authStatus);
  const location = useLocation();

  if (authStatus === 'initializing') {
    return <AuthLoadingScreen />;
  }

  if (authStatus === 'authenticated') {
    const state = location.state as { from?: { pathname?: string } } | null;
    const target = state?.from?.pathname?.startsWith('/app') ? state.from.pathname : '/app';
    return <Navigate to={target} replace />;
  }

  return <>{children}</>;
}
