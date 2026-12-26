export type LanguageCode = 'en' | 'ta' | 'hi';

export type VerificationStatus =
  | 'unverified'
  | 'single_source'
  | 'multiple_sources'
  | 'conflicting_reports'
  | 'needs_human_review'
  | 'approved';

export type EditorialStatus = 'pending' | 'approved' | 'rejected' | 'flagged';

export type AutomationMode = 'manual' | 'approval' | 'automatic';

export type PostType = 'image' | 'carousel' | 'reel' | 'story';

export type PostStatus =
  | 'draft'
  | 'awaiting_review'
  | 'approved'
  | 'scheduled'
  | 'processing'
  | 'published'
  | 'failed'
  | 'cancelled';

export type AuthStatus = 'initializing' | 'authenticated' | 'demo' | 'unauthenticated';

export interface AuthUserProfile {
  avatarUrl: string;
  jobTitle: string;
  preferredLanguage: LanguageCode;
  timezone: string;
  theme: 'dark' | 'light';
}

export interface AuthUser {
  id: string;
  email: string;
  fullName: string;
  dateJoined?: string;
  profile: AuthUserProfile;
}

export interface Workspace {
  id: string;
  name: string;
  timezone: string;
  automationMode: AutomationMode;
  automationPaused: boolean;
  dailyNewsLimit: number;
  region: string;
  preferredLanguages?: LanguageCode[];
  preferredCategories?: string[];
  role: 'owner' | 'admin' | 'editor' | 'viewer';
}

export interface BrandKit {
  id?: string;
  brandName: string;
  instagramUsername: string;
  logoUrl?: string;
  watermarkUrl?: string;
  primaryColor: string;
  secondaryColor: string;
  accentColor: string;
  backgroundColor: string;
  headlineFont: string;
  bodyFont: string;
  defaultHashtags: string[];
  introAnimation: string;
  outroAnimation: string;
}


export interface NewsSource {
  id: string;
  name: string;
  type: 'rss' | 'official' | 'news_api' | 'gnews';
  url: string;
  category: string;
  region: string;
  language: LanguageCode;
  reliabilityTier: 1 | 2 | 3;
  enabled: boolean;
  lastFetchedAt: string;
  lastError?: string;
  articlesCollected: number;
  licenseNote: string;
}

export interface NewsSummary {
  language: LanguageCode;
  headline: string;
  summary: string;
  keyFacts: string[];
  caption: string;
  hashtags: string[];
}

export interface NewsArticle {
  id: string;
  title: string;
  excerpt: string;
  publisher: string;
  url: string;
  corroboratingSources: { publisher: string; url: string; supports: boolean }[];
  category: string;
  region: string;
  language: LanguageCode;
  publishedAt: string;
  imageUrl?: string;
  imageLicense: string;
  verificationStatus: VerificationStatus;
  editorialStatus: EditorialStatus;
  isDuplicate: boolean;
  isSensitive: boolean;
  sensitiveReasons?: string[];
  rankScore: number;
  inTopTen: boolean;
  summaries: Partial<Record<LanguageCode, NewsSummary>>;
}

export interface ContentTemplate {
  id: string;
  name: string;
  category: string;
  format: '1080x1080' | '1080x1350' | '1080x1920';
  language: LanguageCode;
  layoutVariant?: string;
  badgeText?: string;
  accentColor: string;
  secondaryColor?: string;
  bgColor: string;
  bgGradientEnd?: string;
  textColor: string;
  mutedColor?: string;
  headlineFontSize?: number;
  summaryFontSize?: number;
  showLogo?: boolean;
  showDate?: boolean;
  showSource?: boolean;
  brandLogoUrl?: string;
  kickerText: string;
  headlineSample: string;
  summarySample: string;
  isSystemPreset: boolean;
  version: number;
  canvasObjectsJson?: Record<string, unknown> | null;
}

export interface VideoScene {
  id: string;
  order: number;
  headline: string;
  onScreenText: string;
  narrationText: string;
  durationSeconds: number;
  transition: 'crossfade' | 'slide' | 'cut';
  sourceCredit: string;
}

export interface VideoJobInfo {
  id: string;
  status: 'queued' | 'leased' | 'completed' | 'failed' | 'cancelled';
  attempts: number;
  maxAttempts: number;
  lastError?: string;
  dryRun: boolean;
  schedule: boolean;
  createdAt?: string | null;
  updatedAt?: string | null;
}

export interface VideoProject {
  id: string;
  title: string;
  videoType: 'single' | 'top_10_recap' | 'morning_bulletin' | 'evening_bulletin' | 'breaking' | 'custom';
  language: LanguageCode;
  targetDurationSeconds: number;
  actualDurationSeconds?: number;
  aspectRatio?: string;
  fps?: number;
  voiceConfigId?: string;
  voiceId?: string;
  voiceName: string;
  status:
    | 'queued'
    | 'preparing_assets'
    | 'generating_voice'
    | 'generating_subtitles'
    | 'rendering'
    | 'validating'
    | 'uploading'
    | 'completed'
    | 'failed'
    | 'cancelled';
  progressPercent: number;
  scenes: VideoScene[];
  sourceArticleIds?: string[];
  openingHook: string;
  narrationScript?: string;
  subtitlesSrt?: string;
  outputMediaUrl?: string;
  errorMessage?: string;
  ffprobeReport?: Record<string, unknown>;
  activeJob?: VideoJobInfo | null;
  createdAt: string;
}

export interface ScheduledPost {
  id: string;
  draftId?: string;
  title: string;
  postType: PostType;
  language: LanguageCode;
  status: PostStatus;
  scheduledFor: string; // ISO UTC
  accountHandle: string;
  category: string;
  caption: string;
  hashtags: string[];
  errorMessage?: string;
}

export interface ContentDraft {
  id: string;
  title: string;
  postType: PostType;
  language: LanguageCode;
  caption: string;
  hashtags: string[];
  sourceAttribution: string;
  status: PostStatus;
  createdAt: string;
}

export interface InstagramAccount {
  id: string;
  igUserId: string;
  username: string;
  loginMode: string;
  status: 'connected' | 'expired' | 'disconnected' | 'error';
  canPublish: boolean;
  grantedScopes: string[];
  tokenExpiresAt?: string;
  lastVerifiedAt?: string;
}

export interface AutomationWorkflow {
  id: string;
  name: string;
  description: string;
  cronExpressionIst: string;
  enabled: boolean;
  nodesJson: unknown[];
  edgesJson: unknown[];
  lastRunAt?: string;
}

export interface AnalyticsSnapshot {
  snapshotDate: string;
  reach: number;
  views: number;
  likes: number;
  comments: number;
  shares: number;
  saves: number;
  followersCount: number;
}

export interface AnalyticsOverview {
  publishedPosts: number;
  failedPosts: number;
  collectedArticles: number;
  insightsAvailable: boolean;
  snapshots: AnalyticsSnapshot[];
}

export interface MediaAsset {
  id: string;
  title: string;
  assetType: 'image' | 'video' | 'audio' | 'logo' | 'carousel_slide';
  url?: string;
  dimensions: string;
  fileSize: string;
  duration?: string;
  isAiGenerated: boolean;
  license: string;
  attribution: string;
  sourceAttribution?: string;
  linkedArticleIds?: string[];
  linkedDraftIds?: string[];
  createdAt: string;
}

export interface NotificationItem {
  id: string;
  title: string;
  message: string;
  severity: 'info' | 'warning' | 'error' | 'success';
  isRead: boolean;
  timestamp: string;
}

export interface DailyScheduleSlot {
  id: string;
  timeIst: string;
  task: string;
  enabled: boolean;
  agent: string;
}

