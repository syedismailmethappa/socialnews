import { useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowRight } from 'lucide-react';
import { IsmaNewsGlobe3D } from '../components/landing/IsmaNewsGlobe3D';
import { useAppStore } from '../stores/useAppStore';

const FALLBACK_LOGO_SRC = '/assets/aistudio/IsmaNEWS_global_broadcast_logo_c12937e7.png';

export function LandingPage() {
  const authStatus = useAppStore((s) => s.authStatus);
  const [webglUnavailable, setWebglUnavailable] = useState(false);

  return (
    <div className="relative h-[100dvh] min-h-[600px] w-full overflow-hidden bg-[#01021F] text-white flex flex-col">
      {/* Top broadcast accent hairline */}
      <div
        aria-hidden="true"
        className="relative z-20 h-[2px] w-full shrink-0 bg-gradient-to-r from-[#0066FF] via-[#2563EB] to-[#DC2626]"
      />

      {/* Full-viewport interactive real-world 3D Earth canvas */}
      <div className="absolute inset-0 z-0">
        {webglUnavailable ? (
          <div className="w-full h-full flex items-center justify-center p-6">
            <img
              src={FALLBACK_LOGO_SRC}
              alt="IsmaNEWS global broadcast logo"
              referrerPolicy="no-referrer"
              className="w-full max-w-[420px] aspect-square object-contain [mask-image:radial-gradient(circle_at_center,black_58%,transparent_94%)]"
            />
          </div>
        ) : (
          <IsmaNewsGlobe3D
            onUnavailable={() => setWebglUnavailable(true)}
            className="w-full h-full cursor-grab active:cursor-grabbing"
          />
        )}
      </div>

      {/* Centered semantic DOM broadcast wordmark floating over the live 3D globe */}
      {!webglUnavailable && (
        <div
          aria-hidden="false"
          className="pointer-events-none relative z-10 flex-1 flex flex-col items-center justify-center px-6"
        >
          <div className="flex flex-col items-center select-none drop-shadow-[0_14px_34px_rgba(0,0,0,0.72)]">
            <h1 className="font-display italic font-extrabold text-[clamp(3.25rem,8vw,6.25rem)] leading-[0.86] tracking-[-0.04em] text-white">
              Isma
            </h1>
            <div className="relative mt-1.5 sm:mt-2 -skew-x-[14deg] bg-gradient-to-r from-[#E11D2E] via-[#DC2626] to-[#B91C1C] px-6 sm:px-9 py-1 sm:py-1.5 shadow-[0_12px_32px_-6px_rgba(220,38,38,0.72)] border-t border-white/25">
              {/* Crisp red speed-cut triangle matching the logo silhouette */}
              <span
                aria-hidden="true"
                className="absolute -left-2.5 sm:-left-3 top-0 w-3 sm:w-4 h-[72%] bg-[#EF4444] -skew-x-[16deg] origin-top"
              />
              <span className="relative block font-display italic font-extrabold text-[clamp(2.35rem,6vw,4.5rem)] leading-[0.9] tracking-[0.02em] text-white">
                NEWS
              </span>
            </div>
          </div>
        </div>
      )}

      {webglUnavailable && <div className="flex-1" />}

      {/* Bottom Sign In / Sign Up controls (solid/rgba surfaces, zero backdrop-filter over WebGL) */}
      <div className="relative z-20 shrink-0 px-6 pb-5 pt-2 flex flex-col items-center gap-3 pointer-events-none">
        <div className="pointer-events-auto w-full max-w-[360px]">
          {authStatus === 'authenticated' ? (
            <Link
              to="/app"
              className="w-full min-h-[48px] inline-flex items-center justify-center gap-2 rounded-xl bg-[#DC2626] hover:bg-[#B91C1C] px-7 py-3 text-sm font-semibold text-white shadow-[0_10px_28px_-8px_rgba(220,38,38,0.7)] transition-colors duration-150 whitespace-nowrap focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-white/80"
            >
              <span>Open Dashboard</span>
              <ArrowRight className="w-4 h-4 shrink-0" />
            </Link>
          ) : (
            <div className="grid grid-cols-2 gap-3.5">
              <Link
                to="/login"
                className="min-h-[48px] inline-flex items-center justify-center rounded-xl bg-[#DC2626] hover:bg-[#B91C1C] px-6 py-3 text-sm font-semibold text-white shadow-[0_10px_28px_-8px_rgba(220,38,38,0.7)] transition-colors duration-150 whitespace-nowrap focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-white/80"
              >
                Sign In
              </Link>
              <Link
                to="/signup"
                className="min-h-[48px] inline-flex items-center justify-center rounded-xl border border-white/25 bg-[rgba(8,14,42,0.86)] hover:bg-[rgba(22,34,78,0.92)] hover:border-white/45 px-6 py-3 text-sm font-semibold text-white transition-colors duration-150 whitespace-nowrap focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-white/80"
              >
                Sign Up
              </Link>
            </div>
          )}
        </div>

        {!webglUnavailable && (
          <p className="text-[11px] text-slate-400/90 tracking-wide select-none">
            Drag to rotate globe
          </p>
        )}
      </div>

      {/* Quiet minimal legal footer */}
      <footer className="relative z-20 shrink-0 border-t border-white/[0.08] bg-[rgba(1,2,31,0.88)] py-3.5 px-6">
        <div className="max-w-5xl mx-auto flex flex-wrap items-center justify-center sm:justify-between gap-x-6 gap-y-1.5 text-xs text-slate-400">
          <span className="whitespace-nowrap">IsmaNews</span>
          <div className="flex flex-wrap items-center justify-center gap-x-5 gap-y-1">
            <Link to="/privacy" className="hover:text-white transition-colors duration-150 whitespace-nowrap">
              Privacy Policy
            </Link>
            <Link to="/terms" className="hover:text-white transition-colors duration-150 whitespace-nowrap">
              Terms of Service
            </Link>
            <Link to="/data-deletion" className="hover:text-white transition-colors duration-150 whitespace-nowrap">
              Data Deletion
            </Link>
            <Link to="/contact" className="hover:text-white transition-colors duration-150 whitespace-nowrap">
              Contact
            </Link>
          </div>
        </div>
      </footer>
    </div>
  );
}
