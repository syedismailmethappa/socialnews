import { useState } from 'react';
import { toast } from 'sonner';
import { useAppStore } from '../stores/useAppStore';
import type { AutomationMode } from '../types';

export function SettingsPage() {
  const { workspaces, activeWorkspaceId, setAutomationMode, backendConnected } = useAppStore();
  const activeWorkspace = workspaces.find((w) => w.id === activeWorkspaceId) ?? workspaces[0];
  const [confirmAutoOpen, setConfirmAutoOpen] = useState(false);

  const handleModeChange = (mode: AutomationMode) => {
    if (mode === 'automatic') {
      setConfirmAutoOpen(true);
      return;
    }
    setAutomationMode(mode);
    toast.success(`Switched workspace to ${mode} mode.`);
  };

  return (
    <div className="space-y-6 max-w-4xl">
      <div>
        <h1 className="font-display text-2xl font-bold tracking-tight">Workspace Settings</h1>
        <p className="text-sm text-slate-500 mt-1">
          Configure publishing mode, timezone, free-tier quotas, and data controls.
        </p>
      </div>

      {/* Automation Mode */}
      <div className="rounded-xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] p-6 space-y-4">
        <h2 className="font-display font-semibold text-base">Automation publishing mode</h2>
        <div className="grid sm:grid-cols-3 gap-3">
          {(
            [
              ['manual', 'Manual mode', 'Generate content only. You publish manually.'],
              ['approval', 'Approval mode (default)', 'Queue drafts for human review before posting.'],
              ['automatic', 'Fully automatic', 'Publish eligible verified posts automatically.'],
            ] as const
          ).map(([mode, title, desc]) => (
            <button
              key={mode}
              onClick={() => handleModeChange(mode)}
              className={`text-left p-4 rounded-xl border transition-colors ${
                activeWorkspace.automationMode === mode
                  ? 'border-[#3B82F6] bg-[#3B82F6]/8'
                  : 'border-slate-200 dark:border-[#1F2A40] hover:bg-slate-50 dark:hover:bg-[#151E30]'
              }`}
            >
              <div className="text-sm font-semibold">{title}</div>
              <p className="text-xs text-slate-500 mt-1">{desc}</p>
            </button>
          ))}
        </div>
      </div>

      {/* Free-tier daily quotas */}
      <div className="rounded-xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] p-6 space-y-3 text-sm">
        <h2 className="font-display font-semibold text-base">Free-tier daily limits</h2>
        <div className="grid sm:grid-cols-3 gap-4 text-xs pt-2">
          <div>
            <p className="text-slate-500">Max articles collected</p>
            <p className="font-mono font-semibold text-base tabular-nums mt-0.5">120 / day</p>
          </div>
          <div>
            <p className="text-slate-500">Max Gemini requests</p>
            <p className="font-mono font-semibold text-base tabular-nums mt-0.5">60 / day</p>
          </div>
          <div>
            <p className="text-slate-500">Max video renders</p>
            <p className="font-mono font-semibold text-base tabular-nums mt-0.5">3 / day</p>
          </div>
        </div>
      </div>

      {/* Integration Status */}
      <div className="rounded-xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] p-6 space-y-2 text-xs">
        <h2 className="font-display font-semibold text-base mb-2">Backend & Integration Status</h2>
        <p className="text-slate-600 dark:text-slate-400">
          Django API: <span className="font-mono">{backendConnected ? 'Connected' : 'Offline (Preview Mode)'}</span>
        </p>
        <p className="text-slate-600 dark:text-slate-400">
          Server-side credentials (GEMINI_API_KEY, FIELD_ENCRYPTION_KEY, INSTAGRAM_APP_SECRET, CLOUDINARY_API_SECRET) are configured only in backend/.env or Render environment variables — never in the browser.
        </p>
      </div>

      {/* Confirmation Dialog for Fully Automatic Mode */}
      {confirmAutoOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4">
          <div className="max-w-md w-full rounded-xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] p-6 space-y-4">
            <h3 className="font-display font-bold text-lg">Confirm Fully Automatic Mode</h3>
            <p className="text-sm text-slate-600 dark:text-slate-400">
              When enabled, verified non-sensitive stories that meet your source rules will be published automatically to connected Instagram accounts without waiting for manual click approval. Sensitive or disputed topics remain blocked.
            </p>
            <div className="flex items-center justify-end gap-3 pt-2">
              <button
                onClick={() => setConfirmAutoOpen(false)}
                className="px-4 py-2 rounded-lg border border-slate-300 dark:border-[#1F2A40] text-xs font-medium"
              >
                Cancel
              </button>
              <button
                onClick={() => {
                  setAutomationMode('automatic');
                  setConfirmAutoOpen(false);
                  toast.success('Fully automatic mode confirmed for this workspace.');
                }}
                className="px-4 py-2 rounded-lg bg-[#3B82F6] text-white text-xs font-semibold"
              >
                Enable automatic mode
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
