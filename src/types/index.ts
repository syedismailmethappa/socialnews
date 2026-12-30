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
  autoDiscoverLicensedImages?: boolean;
  autoApproveVerifiedCcImages?: boolean;
  enableWikimediaCommons?: boolean;
  enablePexels?: boolean;
  enableUnsplash?: boolean;
  enableNasaMedia?: boolean;
  enableStockVideoFallback?: boolean;
  enableIllustrativePhotoFallback?: boolean;
  enableAiIllustrationFallback?: boolean;
  enableTextOnlyFallback?: boolean;
  scheduleMode?: 'rolling_24_7' | 'fixed_batches';
  cycleIntervalMinutes?: number;
  cycleStartTimeIst?: string;
  imagePostOffset1Minutes?: number;
  imagePostOffset2Minutes?: number;
  dailyReelTarget?: number;
  dailyImageTarget?: number;
  dailyBatchSize?: number;
  morningReelSlots?: string[];
  eveningReelSlots?: string[];
  autoReelPipelineEnabled?: boolean;
  auto247Enabled?: boolean;
  autoApproveVerifiedContent?: boolean;
  autoPrepareIgContainers?: boolean;
  maxMissedCyclesPerTick?: number;
  defaultAutomationVoiceId?: string;
  role: 'owner' | 'admin' | 'editor' | 'viewer';
}

export interface MediaProviderStatusItem {
  id: string;
  name: string;
  enabled: boolean;
  configured: boolean;
  available: boolean;
  requires_key: boolean;
  required_env: string[];
  visual_kind: 'actual' | 'illustrative' | 'ai_illustration';
  license_summary: string;
  attribution_required: boolean;
}

export interface MediaProviderStatusResponse {
  workspace_id: string;
  auto_discover_licensed_images: boolean;
  auto_approve_verified_cc_images: boolean;
  fallbacks: {
    enable_illustrative_photo_fallback: boolean;
    enable_stock_video_fallback: boolean;
    enable_ai_illustration_fallback: boolean;
    enable_text_only_fallback: boolean;
  };
  gemini_search_metadata_available: boolean;
  providers: MediaProviderStatusItem[];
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
  imageSource?: string;
  imageCredit?: string;
  imageLicenseType?: string;
  imagePermissionEvidence?: string;
  imageRightsStatus?: 'authorized' | 'rights_pending' | 'text_only_approved' | 'rejected' | 'missing';
  imageRightsLabel?: string;
  imageRightsNote?: string;
  imageRightsApprovedByEmail?: string;
  imageRightsApprovedAt?: string;
  imageSourcePageUrl?: string;
  imageLicenseUrl?: string;
  imageAutoApproved?: boolean;
  imageVerificationEvidence?: Record<string, unknown>;
  textOnlyApproved?: boolean;
  textOnlyApprovedByEmail?: string;
  textOnlyApprovedAt?: string;
  textOnlyReason?: string;
  imageUpdatedAt?: string;
  imageRightsAudit?: Array<{
    id: string;
    action: string;
    actor_email: string;
    details: Record<string, unknown>;
    created_at: string | null;
  }>;
  aggregatorUrl?: string;
  imageStatus?: string;
  imageStatusLabel?: string;
  imageError?: string;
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
  isActive?: boolean;
  templateSuite?: string;
  showBreakingLabel?: boolean;
  scrimStrength?: number;
  logoPlacement?: 'top_left' | 'top_right' | 'top_center';
  photoCrop?: 'center' | 'top' | 'bottom' | 'face_bias';
  subtitleStyle?: 'clean_box' | 'minimal_shadow' | 'high_contrast';
  transitionStyle?: 'crossfade' | 'slide' | 'fade' | 'cut';
  introOutroStyle?: 'broadcast_sting' | 'minimal_fade' | 'none';
  illustrativeLabelTa?: string;
  footerAttribution?: string;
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
  sourceArticleId?: string;
  sourceArticleTitle?: string;
  sourceArticlePublisher?: string;
  sourceArticleCategory?: string;
  sourceArticleImageUrl?: string;
  sourceArticleImageSource?: string;
  sourceArticleImageCredit?: string;
  sourceArticleImageLicense?: string;
  sourceArticleImageLicenseType?: string;
  sourceArticleImageRights?: 'authorized' | 'rights_pending' | 'text_only_approved' | 'rejected' | 'missing' | 'restricted';
  sourceArticleImageRightsLabel?: string;
  sourceArticleTextOnlyApproved?: boolean;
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

export interface VideoBroadcastTemplate {
  id: string;
  name: string;
  description: string;
  primary_color: string;
  secondary_color: string;
  accent_color: string;
  text_color: string;
  muted_color: string;
  badge_text_color: string;
  subtitle_bg_color: string;
  gradient_style: string;
  default_badge: string;
  headline_font_size: number;
  scene_title_font_size: number;
  supporting_font_size: number;
  subtitle_font_size: number;
  badge_font_size: number;
  is_broadcast_v2?: boolean;
}

export interface VideoDesignSettings {
  primary_color?: string;
  secondary_color?: string;
  accent_color?: string;
  text_color?: string;
  muted_color?: string;
  brand_name?: string;
  instagram_handle?: string;
  brand_logo_url?: string;
  headline_font_size?: number;
  scene_title_font_size?: number;
  supporting_font_size?: number;
  subtitle_font_size?: number;
  badge_font_size?: number;
  subtitle_position?: 'upper_safe' | 'middle_safe' | 'lower_safe';
  subtitle_margin_v?: number;
  subtitle_highlight_enabled?: boolean;
  transition_style?: 'crossfade' | 'slide' | 'fade' | 'cut';
  narration_speed?: number;
  background_music_url?: string;
  background_music_volume?: number;
  background_image_url?: string;
  include_closing_card?: boolean;
  closing_cta_text?: string;
  broadcast_sequence_enabled?: boolean;
  intro_enabled?: boolean;
  intro_sound_enabled?: boolean;
  background_audio_enabled?: boolean;
  outro_enabled?: boolean;
  ticker_enabled?: boolean;
  intro_duration_seconds?: number;
  outro_duration_seconds?: number;
  is_breaking_story?: boolean;
  text_only_approved?: boolean;
  requires_rerender?: boolean;
  rerender_reason?: string;
  image_changed_at?: string;
  scene_image_overrides?: Record<string, string>;
}

export interface ArticleImageOption {
  article_id: string;
  url: string;
  title: string;
  publisher: string;
  image_source?: string;
  image_credit?: string;
  license: string;
  license_type?: string;
  rights_status?: 'authorized' | 'rights_pending' | 'text_only_approved' | 'rejected' | 'missing' | 'restricted';
  rights_label?: string;
}

export interface ArticleImageStatus {
  article_id: string;
  title: string;
  publisher: string;
  has_image: boolean;
  image_url: string;
  image_source?: string;
  image_credit?: string;
  image_license: string;
  image_license_type?: string;
  rights_status?: 'authorized' | 'rights_pending' | 'text_only_approved' | 'rejected' | 'missing' | 'restricted';
  rights_label?: string;
  text_only_approved?: boolean;
  status: 'available' | 'missing' | 'insecure_url' | 'restricted' | 'text_only_approved' | 'rights_rejected';
  diagnostic_status?: 'found' | 'missing' | 'download_failed' | 'rights_pending' | 'restricted' | 'rendered' | 'text_only_approved' | 'rights_rejected';
  rendered?: boolean;
  any_download_failed?: boolean;
  reason: string;
}

export interface VideoImageDiagnostic {
  scene_id: string;
  scene_index: number;
  source_article_id?: string;
  origin: string;
  source_url: string;
  status: string;
  rendered?: boolean;
  downloaded?: boolean;
  rights_status?: 'authorized' | 'rights_pending' | 'text_only_approved' | 'rejected' | 'missing' | 'restricted';
  reason: string;
  photo_credit: string;
  file_bytes: number;
  dimensions: string;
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
  templateId?: string;
  designSettings?: VideoDesignSettings;
  requiresRerender?: boolean;
  rerenderReason?: string;
  imageChangedAt?: string;
  textOnlyApproved?: boolean;
  availableArticleImages?: ArticleImageOption[];
  articleImageStatus?: ArticleImageStatus[];
  imageDiagnostics?: VideoImageDiagnostic[];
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

export interface PublishingMediaItem {
  id: string;
  title: string;
  assetType: string;
  url: string;
  mimeType: string;
  width?: number | null;
  height?: number | null;
  durationSeconds?: number | null;
  licenseName?: string;
  attributionText?: string;
}

export interface PublishingArticleItem {
  id: string;
  title: string;
  publisherName: string;
  category: string;
  verificationStatus: string;
  isSensitive: boolean;
}

export interface DuplicateArticleWarning {
  articleId: string;
  title: string;
  otherDraftId: string;
  otherDraftTitle: string;
  otherStatus: string;
  permalink?: string;
}

export interface PublishedRecordSummary {
  id: string;
  igMediaId: string;
  igContainerId?: string;
  permalink?: string;
  publishedAt?: string | null;
  reconciledAt?: string | null;
  accountHandle?: string;
}

export interface DraftScheduleSummary {
  id: string;
  status: PostStatus;
  scheduledFor?: string | null;
  instagramAccountId?: string;
  accountHandle?: string;
  lastError?: string;
  reconciliationRequired?: boolean;
  igContainerId?: string;
  containerStatus?: string;
}

export interface PreflightReport {
  draft_id?: string;
  scheduled_post_id?: string | null;
  ready_for_live_publish: boolean;
  env_dry_run: boolean;
  allow_live_publishing_env: boolean;
  live_publish_authorized: boolean;
  workspace_paused: boolean;
  automation_mode: string;
  explicitly_approved: boolean;
  account_username: string;
  account_login_mode: string;
  account_status: string;
  can_publish: boolean;
  granted_scopes: string[];
  token_expires_at: string | null;
  post_type: string;
  media_url_valid: boolean;
  ig_container_id: string;
  container_status: string;
  reconciliation_required: boolean;
  duplicate_article_warnings?: Array<{
    article_id: string;
    title: string;
    other_draft_id: string;
    other_draft_title: string;
    other_status: string;
    permalink?: string;
  }>;
  blockers: string[];
}

export interface ScheduledPost {
  id: string;
  draftId?: string;
  instagramAccountId?: string;
  title: string;
  postType: PostType;
  language: LanguageCode;
  status: PostStatus;
  draftStatus?: PostStatus;
  scheduledFor: string; // ISO UTC
  accountHandle: string;
  category: string;
  caption: string;
  hashtags: string[];
  sourceAttribution?: string;
  approvedAt?: string | null;
  errorMessage?: string;
  mediaItems?: PublishingMediaItem[];
  mediaThumbnailUrl?: string;
  mediaType?: string;
  igContainerId?: string;
  containerStatus?: string;
  reconciliationRequired?: boolean;
  permalink?: string;
  igMediaId?: string;
  publishedAt?: string | null;
  actualPublishedAt?: string | null;
  publishDelaySeconds?: number | null;
  duplicateArticleWarnings?: DuplicateArticleWarning[];
  retryCount?: number;
  maxRetries?: number;
}

export interface DailyReelSlotItem {
  id: string;
  batch: 'morning' | 'evening' | 'rolling';
  post_type?: 'reel' | 'image';
  cycle_index?: number;
  slot_index: number;
  slot_time_ist: string;
  scheduled_for: string | null;
  scheduled_for_ist: string;
  status:
    | 'pending'
    | 'preparing'
    | 'rendering'
    | 'awaiting_review'
    | 'ready'
    | 'container_ready'
    | 'publishing'
    | 'published'
    | 'skipped'
    | 'failed';
  article_id: string | null;
  article_title: string;
  video_project_id: string | null;
  draft_id: string | null;
  scheduled_post_id: string | null;
  ig_container_ready: boolean;
  actual_published_at: string | null;
  publish_delay_seconds: number | null;
  reason: string;
}

export interface DailyQuotaUsage {
  ig_quota_used: number;
  ig_quota_limit: number;
  ig_quota_remaining: number;
  ig_quota_source: string;
  videos_created_today: number;
  max_videos_daily: number;
  images_created_today: number;
  max_images_daily: number;
  video_renders_remaining?: number;
  video_failed_today?: number;
  image_renders_remaining?: number;
  image_failed_today?: number;
  articles_collected_today: number;
  max_articles_daily: number;
}

export interface DashboardWorkerHealth {
  status: 'healthy' | 'degraded' | 'idle';
  last_heartbeat_at: string | null;
  last_heartbeat_age_seconds: number | null;
  last_worker_id: string;
  active_leased_jobs: number;
  stale_leased_jobs: number;
}

export interface DashboardSourceHealthItem {
  id: string;
  name: string;
  enabled: boolean;
  language: string;
  status: 'healthy' | 'quota_limited' | 'error' | 'never_fetched' | 'disabled';
  last_fetched_at: string | null;
  last_error: string;
  total_articles_collected: number;
}

export interface DashboardSourceHealth {
  total: number;
  enabled: number;
  healthy: number;
  failing: number;
  sources: DashboardSourceHealthItem[];
}

export interface DashboardGeminiQuota {
  requests_used_today: number;
  requests_limit: number;
  requests_remaining: number;
  in_flight_reserved_today?: number;
  limit_source?: string;
  ai_visual_metadata_enabled?: boolean;
  visual_metadata_limit?: number;
  visual_metadata_used?: number;
  by_agent?: Record<string, number>;
  reserved_for_reels?: number;
  reserved_for_scheduled_content?: number;
  next_reset_at_utc?: string;
  next_reset_at_ist?: string;
  failed_today: number;
  quota_errors_today: number;
  service_unavailable_errors_today?: number;
  cooldown_active?: boolean;
  cooldown_kind?: string;
  cooldown_reason?: string;
  cooldown_until?: string | null;
  quota_exhausted: boolean;
}

export interface DashboardJobFailure {
  id: string;
  job_type: string;
  error: string;
  attempts: number;
  max_attempts: number;
  updated_at: string | null;
}

export interface DashboardJobsSummary {
  pending_jobs: number;
  queued_jobs: number;
  leased_jobs: number;
  stale_jobs: number;
  failed_jobs_today: number;
  recent_failures: DashboardJobFailure[];
}

export interface DashboardSkippedReason {
  reason: string;
  count: number;
  status: string;
}

export interface DailyReelDashboard {
  workspace_id: string;
  slot_date_ist: string;
  timezone: string;
  schedule_mode?: 'rolling_24_7' | 'fixed_batches';
  cycle_interval_minutes?: number;
  cycle_start_time_ist?: string;
  image_post_offset_1_minutes?: number;
  image_post_offset_2_minutes?: number;
  daily_target: number;
  daily_reel_target?: number;
  daily_image_target?: number;
  daily_total_target?: number;
  daily_cap_max: number;
  daily_cap_remaining: number;
  max_videos_daily: number;
  videos_created_today: number;
  news_collected: number;
  reels_rendering: number;
  reels_ready: number;
  reels_container_ready: number;
  reels_awaiting_review: number;
  reels_published: number;
  images_published?: number;
  total_published?: number;
  pending_slots?: number;
  blocked_slots?: number;
  remaining_slots: number;
  failed_slots: number;
  skipped_slots: number;
  next_scheduled_at_utc: string | null;
  next_scheduled_at_ist: string;
  next_slot_time_ist: string;
  next_slot_post_type?: 'reel' | 'image' | '';
  avg_publish_delay_seconds: number | null;
  latest_publish_delay_seconds: number | null;
  automation_paused: boolean;
  automation_mode: string;
  auto_reel_pipeline_enabled: boolean;
  auto_24_7_enabled?: boolean;
  auto_approve_verified_content: boolean;
  auto_prepare_ig_containers: boolean;
  max_missed_cycles_per_tick?: number;
  quota?: DailyQuotaUsage;
  worker_health?: DashboardWorkerHealth;
  source_health?: DashboardSourceHealth;
  gemini_quota?: DashboardGeminiQuota;
  jobs_summary?: DashboardJobsSummary;
  skipped_reasons?: DashboardSkippedReason[];
  instagram_health?: {
    connected: boolean;
    status: string;
    username: string;
    can_publish: boolean;
    token_expires_at: string | null;
    last_verified_at: string | null;
  };
  morning_reel_slots: string[];
  evening_reel_slots: string[];
  slots: DailyReelSlotItem[];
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
  approvedByEmail?: string;
  approvedAt?: string | null;
  mediaItems?: PublishingMediaItem[];
  articleItems?: PublishingArticleItem[];
  activeSchedule?: DraftScheduleSummary | null;
  publishedRecord?: PublishedRecordSummary | null;
  duplicateArticleWarnings?: DuplicateArticleWarning[];
  createdAt: string;
}

export interface InstagramAccount {
  id: string;
  igUserId: string;
  username: string;
  loginMode: string;
  status: 'connected' | 'expiring' | 'expired' | 'disconnected' | 'error';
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
  reach: number | null;
  views: number | null;
  likes: number | null;
  comments: number | null;
  shares: number | null;
  saves: number | null;
  followersCount: number | null;
}

export interface AnalyticsPermissions {
  accountConnected: boolean;
  loginMode: string;
  grantedScopes: string[];
  requiredInsightsScope: string;
  missingScopes: string[];
  hasInsightsPermission: boolean;
  reauthRequired: boolean;
  recommendedScopes: string[];
  preservedPublishingScopes: string[];
  reason: string;
}

export interface AnalyticsAccountInsights {
  snapshotDate: string | null;
  updatedAt: string | null;
  reach: number | null;
  views: number | null;
  followersCount: number | null;
  unavailableReason: string;
}

export interface AnalyticsSummary {
  totalViews: number | null;
  reelViews: number | null;
  totalReach: number | null;
  totalLikes: number | null;
  totalComments: number | null;
  totalSaves: number | null;
  totalShares: number | null;
  totalEngagement: number | null;
  engagementRate: number | null;
  postsInRange: number;
  postsWithInsights: number;
}

export interface MediaPerformanceItem {
  publishedPostId: string;
  draftId: string | null;
  title: string;
  postType: string;
  igMediaId: string;
  permalink: string;
  publishedAt: string | null;
  snapshotDate: string | null;
  syncedAt: string | null;
  views: number | null;
  reach: number | null;
  likes: number | null;
  comments: number | null;
  saves: number | null;
  shares: number | null;
  engagementTotal: number | null;
  engagementRate: number | null;
  unavailableMetrics: string[];
  status: 'available' | 'partial' | 'unavailable' | 'missing_media_id';
  reason: string;
}

export interface AnalyticsDateFilter {
  days: number | null;
  startDate: string | null;
  endDate: string | null;
  postType: string;
}

export interface AnalyticsSyncResult {
  synced: boolean;
  cached: boolean;
  status: string;
  reason: string;
  mediaSynced: number;
  mediaFailed: number;
  accountSynced: boolean;
  rateLimited: boolean;
  reauthRequired: boolean;
  permissions: AnalyticsPermissions;
  lastSyncedAt: string | null;
}

export interface AnalyticsOverview {
  publishedPosts: number;
  publishedReelsCount: number;
  publishedImagesCount: number;
  publishedWithMediaIdCount: number;
  failedPosts: number;
  collectedArticles: number;
  collectedTodayIst: number;
  insightsAvailable: boolean;
  insightsStatus: string;
  insightsReason: string;
  rateLimited: boolean;
  lastSyncedAt: string | null;
  cached: boolean;
  accountConnected: boolean;
  accountUsername: string;
  accountLoginMode: string;
  accountStatus: string;
  permissions: AnalyticsPermissions | null;
  accountInsights: AnalyticsAccountInsights | null;
  summary: AnalyticsSummary | null;
  topReels: MediaPerformanceItem[];
  mediaPerformance: MediaPerformanceItem[];
  snapshots: AnalyticsSnapshot[];
  dateFilter: AnalyticsDateFilter | null;
  syncResult?: AnalyticsSyncResult | null;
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

