import { Link } from 'react-router-dom';
import { toast } from 'sonner';
import { useState } from 'react';

const CONTENT = {
  privacy: {
    title: 'Privacy Policy',
    body: [
      'NewsPilot AI processes only the account, workspace, news source, and Meta OAuth token data required to operate editorial automation and publishing workflows.',
      'Access tokens issued by Meta are encrypted at rest with Fernet symmetric encryption using your server-side FIELD_ENCRYPTION_KEY and are never exposed in frontend bundles.',
      'Fetched RSS articles and excerpts are treated as untrusted external data and isolated per workspace. We never sell workspace data to third parties.',
    ],
  },
  terms: {
    title: 'Terms of Service',
    body: [
      'Workspace owners are responsible for reviewing editorial compliance, publisher licensing, copyright terms, and Meta Platform Policy eligibility prior to publishing.',
      'NewsPilot AI must only be used with official Meta Graph API endpoints and verified news sources. Unofficial automation, scraping, or disinformation publishing is prohibited.',
      'Free-tier deployments on Render, Neon, Cloudinary, and GitHub Actions are subject to provider rate limits and potential scheduling delays.',
    ],
  },
  deletion: {
    title: 'Data Deletion Instructions',
    body: [
      'To disconnect Instagram access immediately, open Settings → Instagram and select Disconnect. Encrypted access tokens are wiped from the database instantly.',
      'To delete your account and all workspace data (articles, templates, drafts, schedules, audit logs), open Settings → Account deletion or call DELETE /api/v1/auth/profile/.',
      'Media assets stored in your external Cloudinary account can also be removed directly from the Media Library or your Cloudinary dashboard.',
    ],
  },
};

export function LegalPage({ type }: { type: 'privacy' | 'terms' | 'deletion' | 'contact' }) {
  const [submitted, setSubmitted] = useState(false);

  return (
    <div className="min-h-screen bg-[#F8FAFC] dark:bg-[#090D16] text-slate-900 dark:text-slate-100">
      <header className="border-b border-slate-200 dark:border-[#1F2A40] h-16 px-6 flex items-center justify-between max-w-5xl mx-auto">
        <Link to="/" className="font-display font-bold">NewsPilot AI</Link>
        <Link to="/app" className="text-sm font-medium text-[#3B82F6] hover:underline">Open Newsroom</Link>
      </header>
      <main className="max-w-3xl mx-auto px-6 py-16 space-y-6">
        {type === 'contact' ? (
          <>
            <h1 className="font-display text-3xl font-bold">Contact</h1>
            <p className="text-sm text-slate-600 dark:text-slate-400">
              Reach out for editorial partnerships, Meta App Review questions, or self-hosting guidance.
            </p>
            {submitted ? (
              <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 p-6 text-sm text-emerald-700 dark:text-emerald-300">
                Message recorded in Preview Mode. Configure an SMTP or Gmail API backend endpoint to deliver live contact messages.
              </div>
            ) : (
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  setSubmitted(true);
                  toast.success('Inquiry recorded.');
                }}
                className="space-y-4 rounded-xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] p-6"
              >
                <input required placeholder="Your name" className="w-full rounded-lg border border-slate-300 dark:border-[#1F2A40] bg-transparent px-3 py-2 text-sm" />
                <input required type="email" placeholder="Email address" className="w-full rounded-lg border border-slate-300 dark:border-[#1F2A40] bg-transparent px-3 py-2 text-sm" />
                <textarea required rows={4} placeholder="How can we help?" className="w-full rounded-lg border border-slate-300 dark:border-[#1F2A40] bg-transparent px-3 py-2 text-sm" />
                <button className="px-4 py-2 rounded-lg bg-[#3B82F6] text-white text-sm font-semibold">Send message</button>
              </form>
            )}
          </>
        ) : (
          <>
            <h1 className="font-display text-3xl font-bold">{CONTENT[type].title}</h1>
            <p className="text-xs text-slate-500">Last updated: December 25, 2026</p>
            <div className="space-y-4 text-sm text-slate-600 dark:text-slate-300 leading-relaxed">
              {CONTENT[type].body.map((p) => (
                <p key={p}>{p}</p>
              ))}
            </div>
          </>
        )}
      </main>
    </div>
  );
}
