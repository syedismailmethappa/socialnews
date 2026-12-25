import { useState } from 'react';
import { RefreshCw } from 'lucide-react';
import { toast } from 'sonner';
import { useAppStore } from '../stores/useAppStore';
import { formatIstTime } from '../utils/cn';

export function CalendarPage() {
  const { scheduledPosts, updatePostStatus, reschedulePost, backendConnected } = useAppStore();
  const [statusFilter, setStatusFilter] = useState('all');

  const filtered = scheduledPosts.filter((p) => statusFilter === 'all' || p.status === statusFilter);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-display text-2xl font-bold tracking-tight">Content Calendar</h1>
          <p className="text-sm text-slate-500 mt-1">
            All timestamps are stored in UTC on PostgreSQL and displayed in Asia/Kolkata (IST).
          </p>
        </div>

        <select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="rounded-lg border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] px-3 py-2 text-xs font-medium"
        >
          <option value="all">All statuses</option>
          <option value="scheduled">Scheduled</option>
          <option value="awaiting_review">Awaiting review</option>
          <option value="published">Published</option>
          <option value="failed">Failed</option>
        </select>
      </div>

      <div className="rounded-xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-slate-200 dark:border-[#1F2A40] text-left text-xs text-slate-500">
                <th className="py-3 px-6 font-medium">Content</th>
                <th className="py-3 px-4 font-medium">Format</th>
                <th className="py-3 px-4 font-medium">Scheduled (IST)</th>
                <th className="py-3 px-4 font-medium">Status</th>
                <th className="py-3 px-6 font-medium text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-[#1F2A40]">
              {filtered.map((post) => (
                <tr key={post.id} className="hover:bg-slate-50 dark:hover:bg-[#151E30]/40">
                  <td className="py-4 px-6">
                    <p className="font-medium text-slate-900 dark:text-slate-100">{post.title}</p>
                    <p className="text-xs text-slate-500 mt-0.5 line-clamp-1">{post.caption}</p>
                    {post.errorMessage && <p className="text-xs text-red-500 mt-1">{post.errorMessage}</p>}
                  </td>
                  <td className="py-4 px-4 text-xs capitalize text-slate-500">
                    {post.postType} · {post.language.toUpperCase()}
                  </td>
                  <td className="py-4 px-4">
                    <div className="font-mono text-xs tabular-nums">{formatIstTime(post.scheduledFor)}</div>
                    <input
                      type="datetime-local"
                      onChange={(e) => {
                        if (e.target.value) {
                          reschedulePost(post.id, new Date(e.target.value).toISOString());
                          toast.success('Rescheduled post (preview state).');
                        }
                      }}
                      className="mt-1 text-[11px] bg-transparent border border-slate-200 dark:border-[#1F2A40] rounded px-1.5 py-0.5 text-slate-500"
                    />
                  </td>
                  <td className="py-4 px-4 text-xs font-medium capitalize">
                    <span
                      className={
                        post.status === 'published'
                          ? 'text-emerald-600 dark:text-emerald-400'
                          : post.status === 'failed'
                          ? 'text-red-600 dark:text-red-400'
                          : post.status === 'awaiting_review'
                          ? 'text-amber-600 dark:text-amber-400'
                          : 'text-[#3B82F6]'
                      }
                    >
                      {post.status.replace('_', ' ')}
                    </span>
                  </td>
                  <td className="py-4 px-6 text-right space-x-2 whitespace-nowrap">
                    {post.status === 'failed' && (
                      <button
                        onClick={() => {
                          updatePostStatus(post.id, 'scheduled');
                          toast.success('Post re-queued for retry.');
                        }}
                        className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border border-slate-200 dark:border-[#1F2A40] text-xs"
                      >
                        <RefreshCw className="w-3 h-3" />
                        <span>Retry</span>
                      </button>
                    )}
                    {post.status !== 'published' && (
                      <button
                        disabled={!backendConnected}
                        onClick={() => toast.info('Submitting to Meta Graph API...')}
                        title={backendConnected ? 'Publish immediately' : 'Disabled in Preview Mode — connect Django & Meta OAuth'}
                        className="px-3 py-1.5 rounded-md bg-[#3B82F6] text-white text-xs font-medium disabled:opacity-40 disabled:cursor-not-allowed"
                      >
                        Publish now
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
