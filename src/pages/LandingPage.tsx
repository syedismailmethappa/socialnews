import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { motion } from 'framer-motion';
import { ArrowRight, Check, ChevronDown, Menu, X } from 'lucide-react';
import { DEMO_IMAGES, DEMO_TEMPLATES } from '../data/demoData';
import { useAppStore } from '../stores/useAppStore';

const WORKFLOW_STEPS = [
  {
    id: 'collect',
    title: '01. Collect & Deduplicate',
    summary: 'Pull RSS feeds and official press releases on IST schedules while stripping duplicates and outdated items.',
    output: '4 active feeds · 120 daily cap · SSRF-guarded parser',
  },
  {
    id: 'verify',
    title: '02. Corroborate & Flag',
    summary: 'Compare independent reliable sources. Sensitive elections, allegations, and medical claims pause for human review.',
    output: 'Multi-source check · Election & safety gate enabled',
  },
  {
    id: 'produce',
    title: '03. Design, Narrate & Caption',
    summary: 'Render multilingual EN / TA / HI summaries, Pillow graphics, Top 10 carousels, and 9:16 H.264 Reels with subtitles.',
    output: '1080×1350 Portrait · 1080×1920 Reel · Noto Tamil & Devanagari',
  },
  {
    id: 'publish',
    title: '04. Official Graph API Publishing',
    summary: 'Publish approved posts via official Meta endpoints with idempotency keys, polling, retries, and instant emergency pause.',
    output: 'Approval mode default · Official Meta OAuth only',
  },
];

const FAQS = [
  {
    q: 'Does NewsPilot AI require paid Redis, Celery, or OpenAI subscriptions?',
    a: 'No. The architecture uses Django 5.2 LTS, Neon PostgreSQL job locking, GitHub Actions free-tier cron/video workers, Cloudinary media storage, and Google Gemini.',
  },
  {
    q: 'Will it automatically publish unverified or disputed news?',
    a: 'No. Every new workspace defaults to Approval mode. Even in Fully automatic mode (which requires explicit confirmation), conflicting or sensitive stories are blocked for human review.',
  },
  {
    q: 'Which Instagram integration methods are supported?',
    a: 'Only official Meta Instagram Login and Facebook Login Graph API flows with Fernet-encrypted tokens and single-use OAuth state verification. No unofficial scraping or password storage.',
  },
  {
    q: 'How are Tamil and Hindi typography handled inside generated images and videos?',
    a: 'Server-side Pillow rendering selects Noto Sans Tamil and Noto Sans Devanagari with HarfBuzz/Raqm complex text shaping so vowel signs and ligatures render cleanly.',
  },
];

export function LandingPage() {
  const [activeStep, setActiveStep] = useState(0);
  const [openFaq, setOpenFaq] = useState<number | null>(0);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const authStatus = useAppStore((s) => s.authStatus);
  const enterDemoMode = useAppStore((s) => s.enterDemoMode);
  const navigate = useNavigate();
  const currentStep = WORKFLOW_STEPS[activeStep];

  const handleExploreDemo = () => {
    setMobileMenuOpen(false);
    enterDemoMode();
    navigate('/app');
  };

  return (
    <div className="min-h-screen bg-[#F8FAFC] dark:bg-[#090D16] text-slate-900 dark:text-slate-100">
      {/* Strict 3-zone Top Bar Contract */}
      <header className="sticky top-0 z-40 border-b border-slate-200 dark:border-[#1F2A40] bg-white/85 dark:bg-[#090D16]/85 backdrop-blur-md">
        <div className="max-w-7xl mx-auto h-16 px-6 flex items-center justify-between gap-8">
          <Link to="/" className="font-display text-lg font-bold tracking-tight whitespace-nowrap shrink-0">
            NewsPilot AI
          </Link>

          <nav className="hidden md:flex items-center gap-6 text-sm font-medium text-slate-600 dark:text-slate-300">
            <a href="#workflow" className="hover:text-slate-900 dark:hover:text-white transition-colors whitespace-nowrap shrink-0">
              Workflow
            </a>
            <a href="#templates" className="hover:text-slate-900 dark:hover:text-white transition-colors whitespace-nowrap shrink-0">
              Templates
            </a>
            <a href="#pricing" className="hover:text-slate-900 dark:hover:text-white transition-colors whitespace-nowrap shrink-0">
              Pricing
            </a>
            <a href="#faq" className="hover:text-slate-900 dark:hover:text-white transition-colors whitespace-nowrap shrink-0">
              FAQ
            </a>
          </nav>

          <div className="hidden md:flex items-center gap-3 shrink-0">
            {authStatus === 'authenticated' ? (
              <Link
                to="/app"
                className="px-4 py-2 text-xs font-semibold rounded-lg bg-[#3B82F6] text-white hover:bg-[#2563EB] transition-colors whitespace-nowrap shrink-0"
              >
                Open Dashboard
              </Link>
            ) : (
              <>
                <Link
                  to="/login"
                  className="px-3.5 py-2 text-xs font-medium rounded-lg text-slate-700 dark:text-slate-200 hover:bg-slate-100 dark:hover:bg-[#151E30] transition-colors whitespace-nowrap shrink-0"
                >
                  Sign In
                </Link>
                <Link
                  to="/signup"
                  className="px-3.5 py-2 text-xs font-medium rounded-lg border border-slate-300 dark:border-[#1F2A40] text-slate-800 dark:text-slate-100 hover:bg-slate-100 dark:hover:bg-[#151E30] transition-colors whitespace-nowrap shrink-0"
                >
                  Sign Up
                </Link>
                <Link
                  to="/signup"
                  className="px-4 py-2 text-xs font-semibold rounded-lg bg-[#3B82F6] text-white hover:bg-[#2563EB] transition-colors whitespace-nowrap shrink-0"
                >
                  Get Started
                </Link>
              </>
            )}
          </div>

          <button
            type="button"
            onClick={() => setMobileMenuOpen((v) => !v)}
            className="md:hidden p-2 rounded-lg text-slate-700 dark:text-slate-200 hover:bg-slate-100 dark:hover:bg-[#151E30]"
            aria-label={mobileMenuOpen ? 'Close navigation menu' : 'Open navigation menu'}
          >
            {mobileMenuOpen ? <X className="w-5 h-5" /> : <Menu className="w-5 h-5" />}
          </button>
        </div>

        {/* Mobile navigation drawer */}
        {mobileMenuOpen && (
          <div className="md:hidden border-t border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] px-6 py-4 space-y-4">
            <nav className="flex flex-col space-y-2.5 text-sm font-medium text-slate-700 dark:text-slate-200">
              <a href="#workflow" onClick={() => setMobileMenuOpen(false)} className="py-1">Workflow</a>
              <a href="#templates" onClick={() => setMobileMenuOpen(false)} className="py-1">Templates</a>
              <a href="#pricing" onClick={() => setMobileMenuOpen(false)} className="py-1">Pricing</a>
              <a href="#faq" onClick={() => setMobileMenuOpen(false)} className="py-1">FAQ</a>
            </nav>
            <div className="pt-3 border-t border-slate-200 dark:border-[#1F2A40] flex flex-col gap-2.5">
              {authStatus === 'authenticated' ? (
                <Link
                  to="/app"
                  onClick={() => setMobileMenuOpen(false)}
                  className="w-full text-center px-4 py-2.5 text-sm font-semibold rounded-lg bg-[#3B82F6] text-white"
                >
                  Open Dashboard
                </Link>
              ) : (
                <>
                  <Link
                    to="/signup"
                    onClick={() => setMobileMenuOpen(false)}
                    className="w-full text-center px-4 py-2.5 text-sm font-semibold rounded-lg bg-[#3B82F6] text-white"
                  >
                    Get Started
                  </Link>
                  <div className="grid grid-cols-2 gap-2.5">
                    <Link
                      to="/login"
                      onClick={() => setMobileMenuOpen(false)}
                      className="text-center px-4 py-2 text-sm font-medium rounded-lg border border-slate-300 dark:border-[#1F2A40]"
                    >
                      Sign In
                    </Link>
                    <Link
                      to="/signup"
                      onClick={() => setMobileMenuOpen(false)}
                      className="text-center px-4 py-2 text-sm font-medium rounded-lg border border-slate-300 dark:border-[#1F2A40]"
                    >
                      Sign Up
                    </Link>
                  </div>
                  <button
                    type="button"
                    onClick={handleExploreDemo}
                    className="w-full text-center px-4 py-2 text-xs font-medium text-slate-500 hover:text-slate-900 dark:hover:text-white"
                  >
                    Explore Demo (sample data)
                  </button>
                </>
              )}
            </div>
          </div>
        )}
      </header>

      {/* Hero Section */}
      <section className="max-w-7xl mx-auto px-6 pt-16 pb-20 lg:pt-24 lg:pb-24">
        <div className="grid lg:grid-cols-12 gap-12 items-stretch">
          <motion.div
            initial={{ opacity: 0, y: 12 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.4 }}
            className="lg:col-span-6 flex flex-col justify-center space-y-6"
          >
            <p className="text-xs font-medium text-[#3B82F6]">
              Autonomous news research, verification, and Instagram publishing
            </p>
            <h1 className="font-display font-bold tracking-tight text-balance leading-[1.08] text-[clamp(2.25rem,4.4vw,3.75rem)]">
              Your AI Newsroom. Running 24/7.
            </h1>
            <p className="text-base text-slate-600 dark:text-slate-400 max-w-xl leading-relaxed">
              Collect verified news from trusted RSS feeds, rank your top 10 daily headlines, design multilingual graphics in English, Tamil, and Hindi, render narrated 9:16 Reels, and publish through the official Instagram Graph API.
            </p>
            <div className="flex flex-wrap items-center gap-3 pt-2">
              <Link
                to={authStatus === 'authenticated' ? '/app' : '/signup'}
                className="inline-flex items-center gap-2 px-5 py-3 rounded-lg bg-[#3B82F6] text-white text-sm font-semibold hover:bg-[#2563EB] transition-colors whitespace-nowrap"
              >
                <span>{authStatus === 'authenticated' ? 'Open Dashboard' : 'Get Started'}</span>
                <ArrowRight className="w-4 h-4" />
              </Link>
              {authStatus !== 'authenticated' && (
                <Link
                  to="/login"
                  className="px-5 py-3 rounded-lg border border-slate-300 dark:border-[#1F2A40] text-sm font-medium hover:bg-slate-100 dark:hover:bg-[#151E30] transition-colors whitespace-nowrap"
                >
                  Sign In
                </Link>
              )}
              <button
                type="button"
                onClick={handleExploreDemo}
                className="px-4 py-3 rounded-lg text-sm font-medium text-slate-600 dark:text-slate-300 hover:text-slate-900 dark:hover:text-white hover:bg-slate-100 dark:hover:bg-[#151E30] transition-colors whitespace-nowrap"
              >
                Explore Demo
              </button>
            </div>
            <p className="text-xs text-slate-500">
              Django 5.2 LTS · Neon PostgreSQL · Google Gemini · Official Meta Graph API
            </p>
          </motion.div>

          <motion.div
            initial={{ opacity: 0, y: 12 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.45, delay: 0.08 }}
            className="lg:col-span-6 relative rounded-2xl overflow-hidden border border-slate-200 dark:border-[#1F2A40] min-h-[340px]"
          >
            <img
              src={DEMO_IMAGES.heroNewsroom}
              alt="Modern digital broadcast newsroom studio"
              referrerPolicy="no-referrer"
              className="w-full h-full object-cover"
            />
            <div className="absolute inset-0 bg-gradient-to-t from-[#090D16]/85 via-[#090D16]/25 to-transparent" />
            <div className="absolute bottom-5 left-5 right-5 flex flex-wrap items-end justify-between gap-4 text-white">
              <div>
                <p className="text-xs text-slate-300">Daily automated cadence · Asia/Kolkata</p>
                <p className="font-display font-semibold text-lg mt-0.5">
                  Top 10 carousel at 7:00 AM · Recap Reel at 9:00 AM
                </p>
              </div>
              <span className="font-mono text-xs tabular-nums text-slate-200">1080×1920 H.264</span>
            </div>
          </motion.div>
        </div>

        {/* Full-width quantitative summary strip below hero */}
        <div className="mt-12 grid grid-cols-2 md:grid-cols-4 border-y border-slate-200 dark:border-[#1F2A40] divide-y md:divide-y-0 md:divide-x divide-slate-200 dark:divide-[#1F2A40]">
          {[
            { metric: '10', label: 'Specialized AI agents' },
            { metric: '3', label: 'Languages (EN / TA / HI)' },
            { metric: '15+', label: 'Original news templates' },
            { metric: '0', label: 'Paid worker servers required' },
          ].map((stat) => (
            <div key={stat.label} className="px-6 py-5">
              <div className="font-display text-2xl font-bold tabular-nums">{stat.metric}</div>
              <div className="text-xs text-slate-500 mt-1">{stat.label}</div>
            </div>
          ))}
        </div>
      </section>

      {/* Interactive Workflow Demonstration */}
      <section id="workflow" className="border-t border-slate-200 dark:border-[#1F2A40] py-20">
        <div className="max-w-7xl mx-auto px-6">
          <div className="max-w-2xl mb-12">
            <h2 className="font-display text-3xl font-bold tracking-tight text-balance">
              From raw RSS feed to verified Instagram Reel
            </h2>
            <p className="text-sm text-slate-600 dark:text-slate-400 mt-3">
              Select a stage to inspect the real verification, rendering, and publishing safeguards built into the Django backend.
            </p>
          </div>

          <div className="grid lg:grid-cols-12 gap-8 items-stretch">
            <div className="lg:col-span-5 space-y-2">
              {WORKFLOW_STEPS.map((step, idx) => (
                <button
                  key={step.id}
                  onClick={() => setActiveStep(idx)}
                  className={`w-full text-left p-5 rounded-xl border transition-colors ${
                    activeStep === idx
                      ? 'border-[#3B82F6] bg-white dark:bg-[#0F1624]'
                      : 'border-slate-200 dark:border-[#1F2A40] hover:bg-white/60 dark:hover:bg-[#0F1624]/60'
                  }`}
                >
                  <div className="font-display font-semibold text-sm">{step.title}</div>
                  <p className="text-xs text-slate-600 dark:text-slate-400 mt-1.5 leading-relaxed">
                    {step.summary}
                  </p>
                </button>
              ))}
            </div>

            <div className="lg:col-span-7 grid sm:grid-cols-2 gap-6 rounded-2xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] p-6">
              <div className="flex flex-col justify-between space-y-6">
                <div>
                  <p className="text-xs text-[#3B82F6] font-medium">Stage preview</p>
                  <h3 className="font-display text-xl font-bold mt-2">{currentStep.title}</h3>
                  <p className="text-sm text-slate-600 dark:text-slate-400 mt-3 leading-relaxed">
                    {currentStep.summary}
                  </p>
                </div>
                <div className="pt-4 border-t border-slate-200 dark:border-[#1F2A40]">
                  <p className="text-xs text-slate-500">Pipeline guarantee</p>
                  <p className="text-xs font-mono text-slate-800 dark:text-slate-200 mt-1">{currentStep.output}</p>
                </div>
              </div>
              <div className="relative aspect-[9/16] max-h-[380px] mx-auto w-full rounded-xl overflow-hidden border border-slate-200 dark:border-[#1F2A40]">
                <img
                  src={DEMO_IMAGES.reelPreview}
                  alt="Vertical 9:16 news Reel preview"
                  referrerPolicy="no-referrer"
                  className="w-full h-full object-cover"
                />
                <div className="absolute inset-0 bg-gradient-to-t from-black/90 via-black/30 to-black/30 flex flex-col justify-between p-4 text-white">
                  <div className="flex items-center justify-between text-[10px] font-mono">
                    <span>MORNING BULLETIN</span>
                    <span>9:16</span>
                  </div>
                  <div>
                    <p className="text-[10px] text-[#60A5FA] font-semibold">CHENNAI · VERIFIED</p>
                    <p className="font-display font-bold text-base leading-snug mt-1">
                      Chennai Metro Phase 2 opens elevated trial stretch
                    </p>
                    <p className="text-[11px] text-slate-300 mt-2">
                      Sources: The Hindu · PIB Official
                    </p>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* Template Gallery */}
      <section id="templates" className="border-t border-slate-200 dark:border-[#1F2A40] py-20">
        <div className="max-w-7xl mx-auto px-6">
          <div className="flex flex-wrap items-end justify-between gap-4 mb-10">
            <div>
              <h2 className="font-display text-3xl font-bold tracking-tight">15+ reusable newsroom templates</h2>
              <p className="text-sm text-slate-600 dark:text-slate-400 mt-2">
                Edit visually in Fabric.js and render headlessly on the server with Pillow + HarfBuzz Unicode shaping.
              </p>
            </div>
            <Link to="/app/templates" className="text-sm font-semibold text-[#3B82F6] hover:underline whitespace-nowrap">
              Open Template Studio
            </Link>
          </div>
          <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-5">
            {DEMO_TEMPLATES.slice(0, 4).map((tpl) => (
              <div
                key={tpl.id}
                className="rounded-xl border border-slate-200 dark:border-[#1F2A40] overflow-hidden flex flex-col justify-between"
                style={{ backgroundColor: tpl.bgColor, color: tpl.textColor }}
              >
                <div className="p-5 space-y-3">
                  <div className="h-1 w-10 rounded" style={{ backgroundColor: tpl.accentColor }} />
                  <p className="text-[11px] opacity-75">{tpl.kickerText}</p>
                  <h3 className="font-display font-bold text-base leading-snug">{tpl.headlineSample}</h3>
                  <p className="text-xs opacity-70 line-clamp-3">{tpl.summarySample}</p>
                </div>
                <div className="px-5 py-3 border-t border-white/10 flex items-center justify-between text-[11px] opacity-75">
                  <span>{tpl.format}</span>
                  <span className="uppercase font-mono">{tpl.language}</span>
                </div>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* Pricing-Ready Section */}
      <section id="pricing" className="border-t border-slate-200 dark:border-[#1F2A40] py-20">
        <div className="max-w-7xl mx-auto px-6">
          <div className="max-w-xl mb-12">
            <h2 className="font-display text-3xl font-bold tracking-tight">Built for free-tier testing first</h2>
            <p className="text-sm text-slate-600 dark:text-slate-400 mt-2">
              Run your own self-hosted newsroom at zero infrastructure cost, or scale into multi-desk publishing.
            </p>
          </div>
          <div className="grid md:grid-cols-3 gap-6">
            {[
              {
                name: 'Self-Hosted Starter',
                price: '$0',
                cadence: 'Open stack · Free tiers',
                features: ['Up to 10 daily headlines', '1 workspace & Brand Kit', 'GitHub Actions cron scheduler', 'Approval mode by default'],
              },
              {
                name: 'Digital Newsroom',
                price: '$29',
                cadence: 'Pricing-ready tier',
                features: ['Up to 5 workspaces', 'EN / TA / HI daily bulletins', 'Multiple Instagram accounts', 'Automated analytics snapshots'],
              },
              {
                name: 'Broadcast Network',
                price: '$99',
                cadence: 'Pricing-ready tier',
                features: ['Unlimited team roles & audit logs', 'Dedicated video worker pools', 'Custom licensed TTS providers', 'Priority SLA reconciliation'],
              },
            ].map((tier) => (
              <div
                key={tier.name}
                className="rounded-xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] p-7 flex flex-col justify-between"
              >
                <div>
                  <h3 className="font-display font-semibold text-base">{tier.name}</h3>
                  <div className="mt-4 flex items-baseline gap-2">
                    <span className="font-display text-3xl font-bold tabular-nums">{tier.price}</span>
                    <span className="text-xs text-slate-500">{tier.cadence}</span>
                  </div>
                  <ul className="mt-6 space-y-2.5 text-sm text-slate-600 dark:text-slate-300">
                    {tier.features.map((f) => (
                      <li key={f} className="flex items-start gap-2.5">
                        <Check className="w-4 h-4 text-[#3B82F6] shrink-0 mt-0.5" />
                        <span>{f}</span>
                      </li>
                    ))}
                  </ul>
                </div>
                <Link
                  to="/signup"
                  className="mt-8 block text-center py-2.5 px-4 rounded-lg border border-slate-300 dark:border-[#1F2A40] text-sm font-medium hover:bg-slate-100 dark:hover:bg-[#151E30] transition-colors"
                >
                  Get started
                </Link>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* FAQ */}
      <section id="faq" className="border-t border-slate-200 dark:border-[#1F2A40] py-20">
        <div className="max-w-3xl mx-auto px-6">
          <h2 className="font-display text-3xl font-bold tracking-tight mb-8">Frequently asked questions</h2>
          <div className="divide-y divide-slate-200 dark:divide-[#1F2A40] border-y border-slate-200 dark:border-[#1F2A40]">
            {FAQS.map((item, idx) => (
              <div key={item.q}>
                <button
                  onClick={() => setOpenFaq(openFaq === idx ? null : idx)}
                  className="w-full py-5 flex items-center justify-between gap-4 text-left font-medium text-sm"
                >
                  <span>{item.q}</span>
                  <ChevronDown className={`w-4 h-4 text-slate-400 shrink-0 transition-transform ${openFaq === idx ? 'rotate-180' : ''}`} />
                </button>
                {openFaq === idx && (
                  <p className="pb-5 text-sm text-slate-600 dark:text-slate-400 leading-relaxed">{item.a}</p>
                )}
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* Quiet Footer */}
      <footer className="border-t border-slate-200 dark:border-[#1F2A40] py-10">
        <div className="max-w-7xl mx-auto px-6 flex flex-wrap items-center justify-between gap-6 text-xs text-slate-500">
          <span>NewsPilot AI · Autonomous Newsroom Platform</span>
          <div className="flex flex-wrap items-center gap-6">
            <Link to="/privacy" className="hover:text-slate-900 dark:hover:text-white">Privacy Policy</Link>
            <Link to="/terms" className="hover:text-slate-900 dark:hover:text-white">Terms of Service</Link>
            <Link to="/data-deletion" className="hover:text-slate-900 dark:hover:text-white">Data Deletion</Link>
            <Link to="/contact" className="hover:text-slate-900 dark:hover:text-white">Contact</Link>
          </div>
        </div>
      </footer>
    </div>
  );
}
