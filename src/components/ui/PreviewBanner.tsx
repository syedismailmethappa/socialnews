import { Info } from 'lucide-react';
import { useAppStore } from '../../stores/useAppStore';

export function PreviewBanner() {
  const backendConnected = useAppStore((s) => s.backendConnected);
  if (backendConnected) return null;

  return (
    <div className="w-full border-b border-amber-500/25 bg-amber-50 dark:bg-amber-500/10 px-4 py-2">
      <div className="max-w-[1600px] mx-auto flex flex-wrap items-center justify-between gap-2 text-xs text-amber-900 dark:text-amber-200">
        <div className="flex items-center gap-2">
          <Info className="w-3.5 h-3.5 shrink-0" />
          <span>
            <strong className="font-semibold">Preview Mode</strong> — Showing clearly labeled demo data. Live Instagram publishing, OAuth, and FFmpeg video rendering require connecting the Django backend.
          </span>
        </div>
        <span className="font-mono text-[11px] opacity-80 whitespace-nowrap">
          Django 5.2 + Neon PostgreSQL + GitHub Actions
        </span>
      </div>
    </div>
  );
}
