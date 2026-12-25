import { useNavigate } from 'react-router-dom';
import { Info, LogIn } from 'lucide-react';
import { useAppStore } from '../../stores/useAppStore';

export function PreviewBanner() {
  const authStatus = useAppStore((s) => s.authStatus);
  const exitDemoMode = useAppStore((s) => s.exitDemoMode);
  const navigate = useNavigate();

  if (authStatus !== 'demo') return null;

  return (
    <div className="w-full border-b border-amber-500/25 bg-amber-50 dark:bg-amber-500/10 px-4 py-2">
      <div className="max-w-[1600px] mx-auto flex flex-wrap items-center justify-between gap-2 text-xs text-amber-900 dark:text-amber-200">
        <div className="flex items-center gap-2">
          <Info className="w-3.5 h-3.5 shrink-0" />
          <span>
            <strong className="font-semibold">Demo Mode</strong> — Isolated sample workspace. Real credentials, Instagram publishing, and AI execution are disabled.
          </span>
        </div>
        <button
          type="button"
          onClick={() => {
            exitDemoMode();
            navigate('/login');
          }}
          className="inline-flex items-center gap-1.5 font-semibold underline-offset-2 hover:underline whitespace-nowrap"
        >
          <LogIn className="w-3.5 h-3.5" />
          <span>Exit demo &amp; sign in</span>
        </button>
      </div>
    </div>
  );
}
