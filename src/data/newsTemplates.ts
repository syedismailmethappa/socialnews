import type { ContentTemplate } from '../types';

export type TemplateLayoutVariant =
  | 'breaking'
  | 'daily_brief'
  | 'world'
  | 'india'
  | 'tamil_nadu'
  | 'technology'
  | 'business'
  | 'sports'
  | 'science'
  | 'minimal_editorial';

export const SAFE_MARGIN_PX = 68;

export const FORMAT_DIMENSIONS: Record<ContentTemplate['format'], { width: number; height: number }> = {
  '1080x1350': { width: 1080, height: 1350 },
  '1080x1080': { width: 1080, height: 1080 },
  '1080x1920': { width: 1080, height: 1920 },
};

export const NEWS_TEMPLATES_10: ContentTemplate[] = [
  {
    id: 'preset-breaking-news',
    name: 'Breaking News',
    category: 'breaking',
    format: '1080x1350',
    language: 'en',
    layoutVariant: 'breaking',
    badgeText: 'BREAKING NEWS',
    kickerText: 'DEVELOPING STORY',
    accentColor: '#EF4444',
    secondaryColor: '#7F1D1D',
    bgColor: '#090D16',
    bgGradientEnd: '#1F0A10',
    textColor: '#FFFFFF',
    mutedColor: '#FECACA',
    headlineFontSize: 84,
    summaryFontSize: 38,
    showLogo: true,
    showDate: true,
    showSource: true,
    headlineSample: 'Major development confirmed across multiple verified sources',
    summarySample: 'Key verified facts, official statement details, and regional impact summarized clearly for readers.',
    isSystemPreset: true,
    version: 1,
  },
  {
    id: 'preset-daily-news-brief',
    name: 'Daily News Brief',
    category: 'daily_headline',
    format: '1080x1350',
    language: 'en',
    layoutVariant: 'daily_brief',
    badgeText: 'DAILY BRIEF',
    kickerText: 'TOP HEADLINE',
    accentColor: '#3B82F6',
    secondaryColor: '#1E3A8A',
    bgColor: '#0A1020',
    bgGradientEnd: '#12213F',
    textColor: '#F8FAFC',
    mutedColor: '#CBD5E1',
    headlineFontSize: 80,
    summaryFontSize: 37,
    showLogo: true,
    showDate: true,
    showSource: true,
    headlineSample: "Today's top briefing across policy, economy, and technology",
    summarySample: 'Concise editorial context drawn from primary reporting and corroborated news sources.',
    isSystemPreset: true,
    version: 1,
  },
  {
    id: 'preset-world-news',
    name: 'World News',
    category: 'world',
    format: '1080x1350',
    language: 'en',
    layoutVariant: 'world',
    badgeText: 'WORLD NEWS',
    kickerText: 'GLOBAL AFFAIRS',
    accentColor: '#0EA5E9',
    secondaryColor: '#0C4A6E',
    bgColor: '#071324',
    bgGradientEnd: '#0F2942',
    textColor: '#F8FAFC',
    mutedColor: '#BAE6FD',
    headlineFontSize: 80,
    summaryFontSize: 37,
    showLogo: true,
    showDate: true,
    showSource: true,
    headlineSample: 'Global leaders outline joint framework on energy and trade resilience',
    summarySample: 'International correspondents report on policy commitments and timelines announced at the summit.',
    isSystemPreset: true,
    version: 1,
  },
  {
    id: 'preset-india-news',
    name: 'India News',
    category: 'india',
    format: '1080x1350',
    language: 'en',
    layoutVariant: 'india',
    badgeText: 'INDIA NEWS',
    kickerText: 'NATIONAL DESK',
    accentColor: '#F97316',
    secondaryColor: '#16A34A',
    bgColor: '#0B1120',
    bgGradientEnd: '#1A192D',
    textColor: '#FFFFFF',
    mutedColor: '#FED7AA',
    headlineFontSize: 80,
    summaryFontSize: 37,
    showLogo: true,
    showDate: true,
    showSource: true,
    headlineSample: 'National infrastructure update announced for rail and digital corridors',
    summarySample: 'Key ministry highlights, state allocations, and implementation milestones explained clearly.',
    isSystemPreset: true,
    version: 1,
  },
  {
    id: 'preset-tamil-nadu-news',
    name: 'Tamil Nadu News',
    category: 'tamil_nadu',
    format: '1080x1350',
    language: 'ta',
    layoutVariant: 'tamil_nadu',
    badgeText: 'TAMIL NADU',
    kickerText: 'STATE DESK',
    accentColor: '#14B8A6',
    secondaryColor: '#0F766E',
    bgColor: '#05191F',
    bgGradientEnd: '#0B2F35',
    textColor: '#F0FDFA',
    mutedColor: '#99F6E4',
    headlineFontSize: 70,
    summaryFontSize: 35,
    showLogo: true,
    showDate: true,
    showSource: true,
    headlineSample: 'தமிழ்நாடு செய்தி சுருக்கம்: முக்கிய அறிவிப்புகள் மற்றும் திட்டங்கள்',
    summarySample: 'மாநிலத்தின் முக்கிய வளர்ச்சிப் பணிகள், அதிகாரப்பூர்வ தகவல்கள் மற்றும் மக்களுக்கான பயன்கள்.',
    isSystemPreset: true,
    version: 1,
  },
  {
    id: 'preset-technology-ai',
    name: 'Technology and AI',
    category: 'technology',
    format: '1080x1350',
    language: 'en',
    layoutVariant: 'technology',
    badgeText: 'TECH & AI',
    kickerText: 'INNOVATION DESK',
    accentColor: '#8B5CF6',
    secondaryColor: '#3B82F6',
    bgColor: '#0A0B1A',
    bgGradientEnd: '#1A1336',
    textColor: '#F5F3FF',
    mutedColor: '#DDD6FE',
    headlineFontSize: 80,
    summaryFontSize: 37,
    showLogo: true,
    showDate: true,
    showSource: true,
    headlineSample: 'Next-generation AI systems set new benchmarks in safety and speed',
    summarySample: 'What researchers and engineering teams announced, and how it changes real-world workflows.',
    isSystemPreset: true,
    version: 1,
  },
  {
    id: 'preset-business-news',
    name: 'Business News',
    category: 'business',
    format: '1080x1350',
    language: 'en',
    layoutVariant: 'business',
    badgeText: 'BUSINESS',
    kickerText: 'MARKETS & ECONOMY',
    accentColor: '#1D4ED8',
    secondaryColor: '#0F172A',
    bgColor: '#FFFFFF',
    bgGradientEnd: '#E8EEF7',
    textColor: '#0F172A',
    mutedColor: '#475569',
    headlineFontSize: 78,
    summaryFontSize: 36,
    showLogo: true,
    showDate: true,
    showSource: true,
    headlineSample: 'Markets respond to quarterly earnings guidance and rate outlook',
    summarySample: 'Key sector movements, verified figures, and commentary from institutional analysts.',
    isSystemPreset: true,
    version: 1,
  },
  {
    id: 'preset-sports-news',
    name: 'Sports News',
    category: 'sports',
    format: '1080x1350',
    language: 'en',
    layoutVariant: 'sports',
    badgeText: 'SPORTS',
    kickerText: 'MATCH REPORT',
    accentColor: '#DC2626',
    secondaryColor: '#F59E0B',
    bgColor: '#0F1218',
    bgGradientEnd: '#211014',
    textColor: '#FFFFFF',
    mutedColor: '#FDE68A',
    headlineFontSize: 84,
    summaryFontSize: 37,
    showLogo: true,
    showDate: true,
    showSource: true,
    headlineSample: 'Thrilling final over seals decisive series victory before packed crowd',
    summarySample: 'Standout performances, turning points, and updated tournament standings.',
    isSystemPreset: true,
    version: 1,
  },
  {
    id: 'preset-science-news',
    name: 'Science News',
    category: 'science',
    format: '1080x1350',
    language: 'en',
    layoutVariant: 'science',
    badgeText: 'SCIENCE',
    kickerText: 'RESEARCH & SPACE',
    accentColor: '#06B6D4',
    secondaryColor: '#0E7490',
    bgColor: '#06101E',
    bgGradientEnd: '#0A283A',
    textColor: '#ECFEFF',
    mutedColor: '#A5F3FC',
    headlineFontSize: 78,
    summaryFontSize: 37,
    showLogo: true,
    showDate: true,
    showSource: true,
    headlineSample: 'Mission team confirms key orbital milestone for deep-space observatory',
    summarySample: 'Instrument calibration details, data schedule, and scientific goals outlined.',
    isSystemPreset: true,
    version: 1,
  },
  {
    id: 'preset-minimal-editorial',
    name: 'Minimal Editorial',
    category: 'editorial',
    format: '1080x1350',
    language: 'en',
    layoutVariant: 'minimal_editorial',
    badgeText: 'EDITORIAL',
    kickerText: 'NEWSROOM NOTE',
    accentColor: '#18181B',
    secondaryColor: '#52525B',
    bgColor: '#FDFBF7',
    bgGradientEnd: '#F3EEE4',
    textColor: '#0F172A',
    mutedColor: '#475569',
    headlineFontSize: 76,
    summaryFontSize: 35,
    showLogo: true,
    showDate: true,
    showSource: true,
    headlineSample: 'Clarity over noise: why multi-source reporting matters more today',
    summarySample: 'A calm editorial format built for analysis, explainers, and long-form headlines.',
    isSystemPreset: true,
    version: 1,
  },
];

const CATEGORY_TO_TEMPLATE_NAME: Record<string, string> = {
  breaking: 'Breaking News',
  breaking_news: 'Breaking News',
  alert: 'Breaking News',
  daily: 'Daily News Brief',
  daily_headline: 'Daily News Brief',
  top_10: 'Daily News Brief',
  general: 'Daily News Brief',
  world: 'World News',
  international: 'World News',
  global: 'World News',
  africa: 'World News',
  south_africa: 'World News',
  europe: 'World News',
  americas: 'World News',
  middle_east: 'World News',
  asia_pacific: 'World News',
  india: 'India News',
  national: 'India News',
  tamil_nadu: 'Tamil Nadu News',
  tamilnadu: 'Tamil Nadu News',
  tamil: 'Tamil Nadu News',
  chennai: 'Tamil Nadu News',
  regional: 'Tamil Nadu News',
  tech: 'Technology and AI',
  technology: 'Technology and AI',
  ai: 'Technology and AI',
  software: 'Technology and AI',
  business: 'Business News',
  economy: 'Business News',
  finance: 'Business News',
  markets: 'Business News',
  sports: 'Sports News',
  cricket: 'Sports News',
  football: 'Sports News',
  science: 'Science News',
  space: 'Science News',
  isro: 'Science News',
  health: 'Science News',
  editorial: 'Minimal Editorial',
  opinion: 'Minimal Editorial',
  explainer: 'Minimal Editorial',
};

export function selectTemplateForCategory(
  category: string | undefined,
  templates: ContentTemplate[]
): ContentTemplate | undefined {
  const pool = templates.length > 0 ? templates : NEWS_TEMPLATES_10;
  const normalized = (category || '').trim().toLowerCase().replace(/[-\s]+/g, '_');

  let targetName = 'World News';
  if (normalized in CATEGORY_TO_TEMPLATE_NAME) {
    targetName = CATEGORY_TO_TEMPLATE_NAME[normalized];
  } else {
    for (const [key, name] of Object.entries(CATEGORY_TO_TEMPLATE_NAME)) {
      if (normalized.includes(key)) {
        targetName = name;
        break;
      }
    }
  }

  return (
    pool.find((t) => t.name.toLowerCase() === targetName.toLowerCase()) ||
    pool.find((t) => t.category.toLowerCase() === normalized) ||
    pool.find((t) => t.name === 'Daily News Brief') ||
    pool[0]
  );
}

export function isLightHex(hex: string): boolean {
  const cleaned = hex.replace('#', '').trim();
  const full = cleaned.length === 3 ? cleaned.split('').map((c) => c + c).join('') : cleaned;
  if (full.length !== 6) return false;
  const r = parseInt(full.slice(0, 2), 16);
  const g = parseInt(full.slice(2, 4), 16);
  const b = parseInt(full.slice(4, 6), 16);
  if ([r, g, b].some(Number.isNaN)) return false;
  return 0.299 * r + 0.587 * g + 0.114 * b > 165;
}
