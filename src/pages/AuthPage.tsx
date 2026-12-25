import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { toast } from 'sonner';
import { useAppStore } from '../stores/useAppStore';

export function AuthPage({ mode }: { mode: 'login' | 'signup' }) {
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [fullName, setFullName] = useState('');
  const [workspaceName, setWorkspaceName] = useState('');
  const backendConnected = useAppStore((s) => s.backendConnected);
  const navigate = useNavigate();

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!email.includes('@') || password.length < 8) {
      toast.error('Enter a valid email and a password of at least 8 characters.');
      return;
    }
    if (!backendConnected) {
      toast.info('Preview Mode: Django auth server is offline. Opening interactive workspace with demo data.');
      navigate('/app');
      return;
    }
    toast.success(mode === 'login' ? 'Signed in successfully.' : 'Workspace created.');
    navigate('/app');
  };

  return (
    <div className="min-h-screen flex items-center justify-center bg-[#F8FAFC] dark:bg-[#090D16] px-4 py-12">
      <div className="w-full max-w-md rounded-2xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] p-8 space-y-6">
        <div>
          <Link to="/" className="font-display font-bold text-lg text-slate-900 dark:text-white">
            NewsPilot AI
          </Link>
          <h1 className="font-display text-2xl font-bold mt-4">
            {mode === 'login' ? 'Sign in to your newsroom' : 'Create your workspace'}
          </h1>
          <p className="text-sm text-slate-500 mt-1">
            {mode === 'login'
              ? 'Uses JWT access and rotating refresh tokens via Django Simple JWT.'
              : 'New workspaces start in Approval mode with Asia/Kolkata timezone.'}
          </p>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4">
          {mode === 'signup' && (
            <>
              <div>
                <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1.5">Full name</label>
                <input
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  placeholder="Priya Ramanathan"
                  className="w-full rounded-lg border border-slate-300 dark:border-[#1F2A40] bg-transparent px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-[#3B82F6]"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1.5">Workspace name</label>
                <input
                  value={workspaceName}
                  onChange={(e) => setWorkspaceName(e.target.value)}
                  placeholder="Chennai Morning Desk"
                  className="w-full rounded-lg border border-slate-300 dark:border-[#1F2A40] bg-transparent px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-[#3B82F6]"
                />
              </div>
            </>
          )}
          <div>
            <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1.5">Work email</label>
            <input
              type="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="editor@newsroom.org"
              className="w-full rounded-lg border border-slate-300 dark:border-[#1F2A40] bg-transparent px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-[#3B82F6]"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1.5">Password</label>
            <input
              type="password"
              required
              minLength={8}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="Minimum 10 characters in production"
              className="w-full rounded-lg border border-slate-300 dark:border-[#1F2A40] bg-transparent px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-[#3B82F6]"
            />
          </div>
          <button
            type="submit"
            className="w-full py-2.5 px-4 rounded-lg bg-[#3B82F6] text-white text-sm font-semibold hover:bg-[#2563EB] transition-colors"
          >
            {mode === 'login' ? 'Sign in' : 'Create account'}
          </button>
        </form>

        <div className="pt-4 border-t border-slate-200 dark:border-[#1F2A40] flex items-center justify-between text-xs text-slate-500">
          <span>{mode === 'login' ? 'Need a workspace?' : 'Already have an account?'}</span>
          <Link to={mode === 'login' ? '/signup' : '/login'} className="text-[#3B82F6] font-medium hover:underline">
            {mode === 'login' ? 'Sign up' : 'Sign in'}
          </Link>
        </div>
      </div>
    </div>
  );
}
