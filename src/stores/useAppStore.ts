import { create } from 'zustand';
import {
  DEFAULT_DAILY_SCHEDULE,
  DEMO_ARTICLES,
  DEMO_BRAND_KIT,
  DEMO_MEDIA,
  DEMO_NOTIFICATIONS,
  DEMO_SCHEDULED_POSTS,
  DEMO_SOURCES,
  DEMO_TEMPLATES,
  DEMO_VIDEO_PROJECTS,
  DEMO_WORKSPACES,
} from '../data/demoData';
import { NEWS_TEMPLATES_10 } from '../data/newsTemplates';
import {
  extractApiError,
  newspilotApi,
  probeDjangoHealth,
  refreshAccessToken,
  setApiAccessToken,
  setApiDemoMode,
  setApiWorkspaceId,
  setOnSessionExpired,
  unwrapList,
  type ParsedApiError,
} from '../services/api';
import type {
  AnalyticsOverview,
  AuthStatus,
  AuthUser,
  AutomationMode,
  AutomationWorkflow,
  BrandKit,
  ContentDraft,
  ContentTemplate,
  DailyScheduleSlot,
  DuplicateArticleWarning,
  InstagramAccount,
  LanguageCode,
  MediaAsset,
  NewsArticle,
  NewsSource,
  NewsSummary,
  NotificationItem,
  PostStatus,
  PostType,
  PublishedRecordSummary,
  PublishingArticleItem,
  PublishingMediaItem,
  ScheduledPost,
  VideoProject,
  VideoScene,
  Workspace,
} from '../types';

const LAST_WORKSPACE_KEY = 'np_last_workspace_id';

function readLastWorkspaceId(): string {
  try {
    return typeof window !== 'undefined' ? window.localStorage.getItem(LAST_WORKSPACE_KEY) || '' : '';
  } catch {
    return '';
  }
}

function saveLastWorkspaceId(workspaceId: string) {
  try {
    if (typeof window === 'undefined') return;
    if (workspaceId) {
      window.localStorage.setItem(LAST_WORKSPACE_KEY, workspaceId);
    } else {
      window.localStorage.removeItem(LAST_WORKSPACE_KEY);
    }
  } catch {
    // Ignore storage quota/privacy mode errors
  }
}

const EMPTY_BRAND_KIT: BrandKit = {
  brandName: 'My Newsroom',
  instagramUsername: '',
  logoUrl: '',
  watermarkUrl: '',
  primaryColor: '#090D16',
  secondaryColor: '#151E30',
  accentColor: '#3B82F6',
  backgroundColor: '#0F1624',
  headlineFont: 'Plus Jakarta Sans',
  bodyFont: 'DM Sans',
  defaultHashtags: [],
  introAnimation: 'slide_up',
  outroAnimation: 'fade_brand',
};

function formatFileSize(bytes: number): string {
  if (!bytes || bytes <= 0) return '0 B';
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  if (bytes >= 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${bytes} B`;
}

function mapApiUser(raw: Record<string, unknown>): AuthUser {
  const profile = (raw.profile || {}) as Record<string, unknown>;
  return {
    id: String(raw.id || ''),
    email: String(raw.email || ''),
    fullName: String(raw.full_name || ''),
    dateJoined: raw.date_joined ? String(raw.date_joined) : undefined,
    profile: {
      avatarUrl: String(profile.avatar_url || ''),
      jobTitle: String(profile.job_title || ''),
      preferredLanguage: (profile.preferred_language as LanguageCode) || 'en',
      timezone: String(profile.timezone || 'Asia/Kolkata'),
      theme: (profile.theme as 'dark' | 'light') || 'dark',
    },
  };
}

export function hasCompleteWorkspacePolicyFields(raw: Record<string, unknown> | undefined): boolean {
  if (!raw || typeof raw !== 'object') return false;
  return (
    'auto_24_7_enabled' in raw &&
    'auto_approve_verified_content' in raw &&
    'auto_reel_pipeline_enabled' in raw &&
    'auto_approve_verified_cc_images' in raw
  );
}

export function mapApiWorkspace(raw: Record<string, unknown>): Workspace {
  return {
    id: String(raw.id || ''),
    name: String(raw.name || 'Newsroom'),
    timezone: String(raw.timezone || 'Asia/Kolkata'),
    automationMode: (raw.automation_mode as AutomationMode) || 'approval',
    automationPaused: Boolean(raw.automation_paused),
    dailyNewsLimit: Number(raw.daily_news_limit || 10),
    region: String(raw.default_region || 'India'),
    preferredLanguages: Array.isArray(raw.preferred_languages)
      ? (raw.preferred_languages as LanguageCode[])
      : ['en'],
    preferredCategories: Array.isArray(raw.preferred_categories)
      ? (raw.preferred_categories as string[])
      : [],
    autoDiscoverLicensedImages: raw.auto_discover_licensed_images !== undefined ? Boolean(raw.auto_discover_licensed_images) : true,
    autoApproveVerifiedCcImages: Boolean(raw.auto_approve_verified_cc_images),
    enableWikimediaCommons: raw.enable_wikimedia_commons !== undefined ? Boolean(raw.enable_wikimedia_commons) : true,
    enablePexels: Boolean(raw.enable_pexels),
    enableUnsplash: Boolean(raw.enable_unsplash),
    enableNasaMedia: Boolean(raw.enable_nasa_media),
    enableStockVideoFallback: Boolean(raw.enable_stock_video_fallback),
    enableIllustrativePhotoFallback: Boolean(raw.enable_illustrative_photo_fallback),
    enableAiIllustrationFallback: Boolean(raw.enable_ai_illustration_fallback),
    enableTextOnlyFallback: Boolean(raw.enable_text_only_fallback),
    scheduleMode: (raw.schedule_mode as 'rolling_24_7' | 'fixed_batches') || 'rolling_24_7',
    cycleIntervalMinutes: Number(raw.cycle_interval_minutes || 120),
    cycleStartTimeIst: String(raw.cycle_start_time_ist || '00:00'),
    imagePostOffset1Minutes:
      raw.image_post_offset_1_minutes !== undefined ? Number(raw.image_post_offset_1_minutes) : 5,
    imagePostOffset2Minutes:
      raw.image_post_offset_2_minutes !== undefined ? Number(raw.image_post_offset_2_minutes) : 10,
    dailyReelTarget: Number(raw.daily_reel_target || 12),
    dailyImageTarget: Number(raw.daily_image_target ?? 24),
    dailyBatchSize: Number(raw.daily_batch_size || 5),
    morningReelSlots: Array.isArray(raw.morning_reel_slots)
      ? raw.morning_reel_slots.map((t) => String(t))
      : ['07:30', '08:30', '09:30', '11:30', '13:30'],
    eveningReelSlots: Array.isArray(raw.evening_reel_slots)
      ? raw.evening_reel_slots.map((t) => String(t))
      : ['19:30', '20:15', '21:00', '21:45', '22:30'],
    autoReelPipelineEnabled: Boolean(raw.auto_reel_pipeline_enabled),
    auto247Enabled: Boolean(raw.auto_24_7_enabled),
    autoApproveVerifiedContent: Boolean(raw.auto_approve_verified_content),
    autoPrepareIgContainers: raw.auto_prepare_ig_containers !== undefined ? Boolean(raw.auto_prepare_ig_containers) : true,
    maxMissedCyclesPerTick: Number(raw.max_missed_cycles_per_tick || 1),
    defaultAutomationVoiceId: raw.default_automation_voice_id ? String(raw.default_automation_voice_id) : '',
    role: (raw.role as Workspace['role']) || 'viewer',
  };
}

function mapApiBrandKit(raw: Record<string, unknown>): BrandKit {
  return {
    id: raw.id ? String(raw.id) : undefined,
    brandName: String(raw.brand_name || 'My Newsroom'),
    instagramUsername: String(raw.instagram_username || ''),
    logoUrl: String(raw.logo_url || ''),
    watermarkUrl: String(raw.watermark_url || ''),
    primaryColor: String(raw.primary_color || '#090D16'),
    secondaryColor: String(raw.secondary_color || '#151E30'),
    accentColor: String(raw.accent_color || '#3B82F6'),
    backgroundColor: String(raw.background_color || '#0F1624'),
    headlineFont: String(raw.headline_font || 'Plus Jakarta Sans'),
    bodyFont: String(raw.body_font || 'DM Sans'),
    defaultHashtags: Array.isArray(raw.default_hashtags)
      ? raw.default_hashtags.map((h) => String(h))
      : [],
    introAnimation: String(raw.intro_animation || 'slide_up'),
    outroAnimation: String(raw.outro_animation || 'fade_brand'),
  };
}

export function mapApiSource(raw: Record<string, unknown>): NewsSource {
  return {
    id: String(raw.id || ''),
    name: String(raw.name || ''),
    type: (raw.source_type as NewsSource['type']) || 'rss',
    url: String(raw.url || ''),
    category: String(raw.category || 'india'),
    region: String(raw.region || 'Global'),
    language: (raw.language as LanguageCode) || 'en',
    reliabilityTier: (Number(raw.reliability_tier) as 1 | 2 | 3) || 2,
    enabled: Boolean(raw.enabled ?? true),
    lastFetchedAt: raw.last_fetched_at ? String(raw.last_fetched_at) : '',
    lastError: raw.last_error ? String(raw.last_error) : undefined,
    articlesCollected: Number(raw.total_articles_collected || 0),
    licenseNote: String(raw.license_note || ''),
  };
}

export function mapApiArticle(raw: Record<string, unknown>): NewsArticle {
  const rawSummaries = Array.isArray(raw.summaries) ? (raw.summaries as Record<string, unknown>[]) : [];
  const summaries: Partial<Record<LanguageCode, NewsSummary>> = {};
  for (const s of rawSummaries) {
    const lang = String(s.language || 'en') as LanguageCode;
    summaries[lang] = {
      language: lang,
      headline: String(s.headline || ''),
      summary: String(s.summary || ''),
      keyFacts: Array.isArray(s.key_facts) ? s.key_facts.map((f) => String(f)) : [],
      caption: String(s.caption || ''),
      hashtags: Array.isArray(s.hashtags) ? s.hashtags.map((h) => String(h)) : [],
    };
  }
  const rawCorrob = Array.isArray(raw.corroborating_sources)
    ? (raw.corroborating_sources as Record<string, unknown>[])
    : [];
  const verification = (raw.verification || {}) as Record<string, unknown>;
  const sensitiveReasons = Array.isArray(verification.sensitive_topic_reasons)
    ? verification.sensitive_topic_reasons.map((r) => String(r))
    : undefined;

  return {
    id: String(raw.id || ''),
    title: String(raw.title || ''),
    excerpt: String(raw.excerpt || ''),
    publisher: String(raw.publisher_name || ''),
    url: String(raw.canonical_url || ''),
    corroboratingSources: rawCorrob.map((c) => ({
      publisher: String(c.publisher_name || ''),
      url: String(c.url || ''),
      supports: Boolean(c.supports_primary_claim ?? true),
    })),
    category: String(raw.category || 'india'),
    region: String(raw.region || 'Global'),
    language: (raw.language as LanguageCode) || 'en',
    publishedAt: raw.published_at ? String(raw.published_at) : new Date().toISOString(),
    imageUrl: raw.image_url ? String(raw.image_url) : undefined,
    imageLicense: String(raw.image_license || ''),
    imageSource: raw.image_source ? String(raw.image_source) : undefined,
    imageCredit: raw.image_credit ? String(raw.image_credit) : undefined,
    imageLicenseType: raw.image_license_type ? String(raw.image_license_type) : undefined,
    imagePermissionEvidence: raw.image_permission_evidence ? String(raw.image_permission_evidence) : undefined,
    imageRightsStatus: raw.effective_image_rights_status
      ? (String(raw.effective_image_rights_status) as NewsArticle['imageRightsStatus'])
      : raw.image_rights_status
      ? (String(raw.image_rights_status) as NewsArticle['imageRightsStatus'])
      : undefined,
    imageRightsLabel: raw.image_rights_label ? String(raw.image_rights_label) : undefined,
    imageRightsNote: raw.image_rights_note ? String(raw.image_rights_note) : undefined,
    imageRightsApprovedByEmail: raw.image_rights_approved_by_email ? String(raw.image_rights_approved_by_email) : undefined,
    imageRightsApprovedAt: raw.image_rights_approved_at ? String(raw.image_rights_approved_at) : undefined,
    imageSourcePageUrl: raw.image_source_page_url ? String(raw.image_source_page_url) : undefined,
    imageLicenseUrl: raw.image_license_url ? String(raw.image_license_url) : undefined,
    imageAutoApproved: Boolean(raw.image_auto_approved),
    imageVerificationEvidence:
      raw.image_verification_evidence && typeof raw.image_verification_evidence === 'object'
        ? (raw.image_verification_evidence as Record<string, unknown>)
        : undefined,
    textOnlyApproved: Boolean(raw.text_only_approved),
    textOnlyApprovedByEmail: raw.text_only_approved_by_email ? String(raw.text_only_approved_by_email) : undefined,
    textOnlyApprovedAt: raw.text_only_approved_at ? String(raw.text_only_approved_at) : undefined,
    textOnlyReason: raw.text_only_reason ? String(raw.text_only_reason) : undefined,
    imageUpdatedAt: raw.image_updated_at ? String(raw.image_updated_at) : undefined,
    imageRightsAudit: Array.isArray(raw.image_rights_audit)
      ? (raw.image_rights_audit as Record<string, unknown>[]).map((a) => ({
          id: String(a.id || ''),
          action: String(a.action || ''),
          actor_email: String(a.actor_email || ''),
          details: a.details && typeof a.details === 'object' ? (a.details as Record<string, unknown>) : {},
          created_at: a.created_at ? String(a.created_at) : null,
        }))
      : undefined,
    aggregatorUrl: raw.aggregator_url ? String(raw.aggregator_url) : undefined,
    imageStatus: raw.effective_image_status
      ? String(raw.effective_image_status)
      : raw.image_status
      ? String(raw.image_status)
      : undefined,
    imageStatusLabel: raw.image_status_label ? String(raw.image_status_label) : undefined,
    imageError: raw.image_error ? String(raw.image_error) : undefined,
    verificationStatus: (raw.verification_status as NewsArticle['verificationStatus']) || 'unverified',
    editorialStatus: (raw.editorial_status as NewsArticle['editorialStatus']) || 'pending',
    isDuplicate: Boolean(raw.is_duplicate),
    isSensitive: Boolean(raw.is_sensitive),
    sensitiveReasons,
    rankScore: Number(raw.rank_score || 0),
    inTopTen: Number(raw.rank_score || 0) >= 60,
    summaries,
  };
}

export function mapApiTemplate(raw: Record<string, unknown>): ContentTemplate {
  const canvas = (raw.canvas_json || {}) as Record<string, unknown>;
  return {
    id: String(raw.id || ''),
    name: String(raw.name || 'Untitled Template'),
    category: String(raw.category || 'daily_headline'),
    format: (raw.format as ContentTemplate['format']) || '1080x1350',
    language: (raw.language as LanguageCode) || 'en',
    layoutVariant: canvas.layoutVariant ? String(canvas.layoutVariant) : 'daily_brief',
    badgeText: canvas.badgeText ? String(canvas.badgeText) : undefined,
    accentColor: String(canvas.accentColor || '#3B82F6'),
    secondaryColor: canvas.secondaryColor ? String(canvas.secondaryColor) : undefined,
    bgColor: String(canvas.bgColor || '#0A1020'),
    bgGradientEnd: canvas.bgGradientEnd ? String(canvas.bgGradientEnd) : undefined,
    textColor: String(canvas.textColor || '#FFFFFF'),
    mutedColor: canvas.mutedColor ? String(canvas.mutedColor) : undefined,
    headlineFontSize: canvas.headlineFontSize ? Number(canvas.headlineFontSize) : undefined,
    summaryFontSize: canvas.summaryFontSize ? Number(canvas.summaryFontSize) : undefined,
    showLogo: typeof canvas.showLogo === 'boolean' ? canvas.showLogo : true,
    showDate: typeof canvas.showDate === 'boolean' ? canvas.showDate : true,
    showSource: typeof canvas.showSource === 'boolean' ? canvas.showSource : true,
    brandLogoUrl: canvas.brandLogoUrl ? String(canvas.brandLogoUrl) : undefined,
    kickerText: String(canvas.kickerText || 'DAILY BRIEFING'),
    headlineSample: String(canvas.headlineSample || 'Top Verified News Headline'),
    summarySample: String(canvas.summarySample || 'Verified summary generated from workspace news sources.'),
    isSystemPreset: Boolean(raw.is_system_preset),
    isActive: typeof raw.is_active === 'boolean' ? raw.is_active : true,
    templateSuite: canvas.templateSuite ? String(canvas.templateSuite) : undefined,
    showBreakingLabel: typeof canvas.showBreakingLabel === 'boolean' ? canvas.showBreakingLabel : undefined,
    scrimStrength: typeof canvas.scrimStrength === 'number' ? canvas.scrimStrength : undefined,
    logoPlacement: (['top_left', 'top_right', 'top_center'].includes(String(canvas.logoPlacement))
      ? String(canvas.logoPlacement)
      : undefined) as ContentTemplate['logoPlacement'],
    photoCrop: (['center', 'top', 'bottom', 'face_bias'].includes(String(canvas.photoCrop))
      ? String(canvas.photoCrop)
      : undefined) as ContentTemplate['photoCrop'],
    subtitleStyle: (['clean_box', 'minimal_shadow', 'high_contrast'].includes(String(canvas.subtitleStyle))
      ? String(canvas.subtitleStyle)
      : undefined) as ContentTemplate['subtitleStyle'],
    transitionStyle: (['crossfade', 'slide', 'fade', 'cut'].includes(String(canvas.transitionStyle))
      ? String(canvas.transitionStyle)
      : undefined) as ContentTemplate['transitionStyle'],
    introOutroStyle: (['broadcast_sting', 'minimal_fade', 'none'].includes(String(canvas.introOutroStyle))
      ? String(canvas.introOutroStyle)
      : undefined) as ContentTemplate['introOutroStyle'],
    illustrativeLabelTa: canvas.illustrativeLabelTa ? String(canvas.illustrativeLabelTa) : undefined,
    footerAttribution: canvas.footerAttribution ? String(canvas.footerAttribution) : undefined,
    version: Number(raw.version || 1),
    canvasObjectsJson: canvas.fabricObjects ? (canvas.fabricObjects as Record<string, unknown>) : null,
  };
}

function mapApiVideoScene(raw: Record<string, unknown>): VideoScene {
  return {
    id: String(raw.id || ''),
    order: Number(raw.order_index || 1),
    headline: String(raw.headline || ''),
    onScreenText: String(raw.on_screen_text || ''),
    narrationText: String(raw.narration_text || ''),
    durationSeconds: Number(raw.duration_seconds || 5),
    transition: (raw.transition as VideoScene['transition']) || 'crossfade',
    sourceCredit: String(raw.source_credit || ''),
    sourceArticleId: raw.source_article_id ? String(raw.source_article_id) : undefined,
    sourceArticleTitle: raw.source_article_title ? String(raw.source_article_title) : undefined,
    sourceArticlePublisher: raw.source_article_publisher ? String(raw.source_article_publisher) : undefined,
    sourceArticleCategory: raw.source_article_category ? String(raw.source_article_category) : undefined,
    sourceArticleImageUrl: raw.source_article_image_url ? String(raw.source_article_image_url) : undefined,
    sourceArticleImageSource: raw.source_article_image_source ? String(raw.source_article_image_source) : undefined,
    sourceArticleImageCredit: raw.source_article_image_credit ? String(raw.source_article_image_credit) : undefined,
    sourceArticleImageLicense: raw.source_article_image_license ? String(raw.source_article_image_license) : undefined,
    sourceArticleImageLicenseType: raw.source_article_image_license_type ? String(raw.source_article_image_license_type) : undefined,
    sourceArticleImageRights: raw.source_article_image_rights
      ? (String(raw.source_article_image_rights) as VideoScene['sourceArticleImageRights'])
      : undefined,
    sourceArticleImageRightsLabel: raw.source_article_image_rights_label ? String(raw.source_article_image_rights_label) : undefined,
    sourceArticleTextOnlyApproved: Boolean(raw.source_article_text_only_approved),
  };
}

export function mapApiVideoProject(raw: Record<string, unknown>): VideoProject {
  const rawScenes = Array.isArray(raw.scenes) ? (raw.scenes as Record<string, unknown>[]) : [];
  const rawJob = raw.active_job && typeof raw.active_job === 'object' ? (raw.active_job as Record<string, unknown>) : null;
  return {
    id: String(raw.id || ''),
    title: String(raw.title || 'Untitled Video'),
    videoType: (raw.video_type as VideoProject['videoType']) || 'single',
    language: (raw.language as LanguageCode) || 'en',
    targetDurationSeconds: Number(raw.target_duration_seconds || 30),
    actualDurationSeconds: raw.actual_duration_seconds != null ? Number(raw.actual_duration_seconds) : undefined,
    aspectRatio: raw.aspect_ratio ? String(raw.aspect_ratio) : '9:16',
    fps: raw.fps != null ? Number(raw.fps) : 30,
    templateId: raw.template_id ? String(raw.template_id) : 'modern_news',
    designSettings:
      raw.design_settings && typeof raw.design_settings === 'object'
        ? (raw.design_settings as VideoProject['designSettings'])
        : {},
    requiresRerender: Boolean(
      raw.requires_rerender ??
        (raw.design_settings && typeof raw.design_settings === 'object'
          ? (raw.design_settings as Record<string, unknown>).requires_rerender
          : false)
    ),
    rerenderReason: raw.rerender_reason
      ? String(raw.rerender_reason)
      : raw.design_settings && typeof raw.design_settings === 'object' && (raw.design_settings as Record<string, unknown>).rerender_reason
      ? String((raw.design_settings as Record<string, unknown>).rerender_reason)
      : undefined,
    imageChangedAt: raw.image_changed_at
      ? String(raw.image_changed_at)
      : raw.design_settings && typeof raw.design_settings === 'object' && (raw.design_settings as Record<string, unknown>).image_changed_at
      ? String((raw.design_settings as Record<string, unknown>).image_changed_at)
      : undefined,
    textOnlyApproved: Boolean(
      raw.text_only_approved ??
        (raw.design_settings && typeof raw.design_settings === 'object'
          ? (raw.design_settings as Record<string, unknown>).text_only_approved
          : false)
    ),
    availableArticleImages: Array.isArray(raw.available_article_images)
      ? (raw.available_article_images as Record<string, unknown>[]).map((img) => ({
          article_id: String(img.article_id || ''),
          url: String(img.url || ''),
          title: String(img.title || ''),
          publisher: String(img.publisher || ''),
          image_source: img.image_source ? String(img.image_source) : undefined,
          image_credit: img.image_credit ? String(img.image_credit) : undefined,
          license: String(img.license || ''),
          license_type: img.license_type ? String(img.license_type) : undefined,
          rights_status: img.rights_status
            ? (String(img.rights_status) as 'authorized' | 'rights_pending' | 'text_only_approved' | 'rejected' | 'missing' | 'restricted')
            : undefined,
          rights_label: img.rights_label ? String(img.rights_label) : undefined,
        }))
      : [],
    articleImageStatus: Array.isArray(raw.article_image_status)
      ? (raw.article_image_status as Record<string, unknown>[]).map((item) => ({
          article_id: String(item.article_id || ''),
          title: String(item.title || ''),
          publisher: String(item.publisher || ''),
          has_image: Boolean(item.has_image),
          image_url: String(item.image_url || ''),
          image_source: item.image_source ? String(item.image_source) : undefined,
          image_credit: item.image_credit ? String(item.image_credit) : undefined,
          image_license: String(item.image_license || ''),
          image_license_type: item.image_license_type ? String(item.image_license_type) : undefined,
          rights_status: item.rights_status
            ? (String(item.rights_status) as 'authorized' | 'rights_pending' | 'text_only_approved' | 'rejected' | 'missing' | 'restricted')
            : undefined,
          rights_label: item.rights_label ? String(item.rights_label) : undefined,
          text_only_approved: item.text_only_approved != null ? Boolean(item.text_only_approved) : undefined,
          status: (item.status as 'available' | 'missing' | 'insecure_url' | 'restricted' | 'text_only_approved' | 'rights_rejected') || 'missing',
          diagnostic_status: item.diagnostic_status
            ? (String(item.diagnostic_status) as 'found' | 'missing' | 'download_failed' | 'rights_pending' | 'restricted' | 'rendered' | 'text_only_approved' | 'rights_rejected')
            : undefined,
          rendered: item.rendered != null ? Boolean(item.rendered) : undefined,
          any_download_failed: item.any_download_failed != null ? Boolean(item.any_download_failed) : undefined,
          reason: String(item.reason || ''),
        }))
      : [],
    imageDiagnostics: (() => {
      const report =
        raw.ffprobe_report && typeof raw.ffprobe_report === 'object'
          ? (raw.ffprobe_report as Record<string, unknown>)
          : {};
      const list = Array.isArray(raw.image_diagnostics)
        ? raw.image_diagnostics
        : Array.isArray(report.image_diagnostics)
        ? report.image_diagnostics
        : [];
      return (list as Record<string, unknown>[]).map((d) => ({
        scene_id: String(d.scene_id || ''),
        scene_index: Number(d.scene_index || 0),
        source_article_id: d.source_article_id ? String(d.source_article_id) : undefined,
        origin: String(d.origin || ''),
        source_url: String(d.source_url || ''),
        status: String(d.status || ''),
        rendered: d.rendered != null ? Boolean(d.rendered) : undefined,
        downloaded: d.downloaded != null ? Boolean(d.downloaded) : undefined,
        rights_status: d.rights_status
          ? (String(d.rights_status) as 'authorized' | 'rights_pending' | 'missing' | 'restricted')
          : undefined,
        reason: String(d.reason || ''),
        photo_credit: String(d.photo_credit || ''),
        file_bytes: Number(d.file_bytes || 0),
        dimensions: String(d.dimensions || ''),
      }));
    })(),
    voiceConfigId: raw.voice_config ? String(raw.voice_config) : undefined,
    voiceId: raw.voice_id ? String(raw.voice_id) : undefined,
    voiceName: String(raw.voice_name || 'Default Workspace Voice'),
    status: (raw.status as VideoProject['status']) || 'queued',
    progressPercent: Number(raw.progress_percent || 0),
    scenes: rawScenes.map(mapApiVideoScene),
    sourceArticleIds: Array.isArray(raw.source_article_ids) ? raw.source_article_ids.map((id) => String(id)) : [],
    openingHook: String(raw.opening_hook || ''),
    narrationScript: raw.narration_script ? String(raw.narration_script) : '',
    subtitlesSrt: raw.subtitles_srt ? String(raw.subtitles_srt) : '',
    outputMediaUrl: raw.output_media_url ? String(raw.output_media_url) : undefined,
    errorMessage: raw.error_message ? String(raw.error_message) : undefined,
    ffprobeReport: raw.ffprobe_report && typeof raw.ffprobe_report === 'object' ? (raw.ffprobe_report as Record<string, unknown>) : undefined,
    activeJob: rawJob
      ? {
          id: String(rawJob.id || ''),
          status: (rawJob.status as NonNullable<VideoProject['activeJob']>['status']) || 'queued',
          attempts: Number(rawJob.attempts || 0),
          maxAttempts: Number(rawJob.max_attempts || 3),
          lastError: rawJob.last_error ? String(rawJob.last_error) : undefined,
          dryRun: Boolean(rawJob.dry_run ?? true),
          schedule: Boolean(rawJob.schedule ?? false),
          createdAt: rawJob.created_at ? String(rawJob.created_at) : null,
          updatedAt: rawJob.updated_at ? String(rawJob.updated_at) : null,
        }
      : null,
    createdAt: raw.created_at ? String(raw.created_at) : new Date().toISOString(),
  };
}

export function mapApiMediaAsset(raw: Record<string, unknown>): MediaAsset {
  const w = raw.width ? Number(raw.width) : null;
  const h = raw.height ? Number(raw.height) : null;
  const dur = raw.duration_seconds ? `${Math.round(Number(raw.duration_seconds))}s` : undefined;
  return {
    id: String(raw.id || ''),
    title: String(raw.title || 'Media Asset'),
    assetType: (raw.asset_type as MediaAsset['assetType']) || 'image',
    url: raw.url ? String(raw.url) : undefined,
    dimensions: w && h ? `${w}×${h}` : String(raw.mime_type || '—'),
    fileSize: formatFileSize(Number(raw.file_size_bytes || 0)),
    duration: dur,
    isAiGenerated: Boolean(raw.is_ai_generated),
    license: String(raw.license_name || 'Workspace Upload'),
    attribution: String(raw.attribution_text || ''),
    sourceAttribution: raw.source_attribution ? String(raw.source_attribution) : undefined,
    linkedArticleIds: Array.isArray(raw.linked_article_ids) ? raw.linked_article_ids.map((v) => String(v)) : [],
    linkedDraftIds: Array.isArray(raw.linked_draft_ids) ? raw.linked_draft_ids.map((v) => String(v)) : [],
    createdAt: raw.created_at ? String(raw.created_at) : new Date().toISOString(),
  };
}

function mapPublishingMediaItems(raw: unknown): PublishingMediaItem[] {
  if (!Array.isArray(raw)) return [];
  return raw.map((item) => {
    const r = (item || {}) as Record<string, unknown>;
    return {
      id: String(r.id || ''),
      title: String(r.title || 'Media'),
      assetType: String(r.asset_type || 'image'),
      url: String(r.url || ''),
      mimeType: String(r.mime_type || ''),
      width: r.width != null ? Number(r.width) : null,
      height: r.height != null ? Number(r.height) : null,
      durationSeconds: r.duration_seconds != null ? Number(r.duration_seconds) : null,
      licenseName: r.license_name ? String(r.license_name) : undefined,
      attributionText: r.attribution_text ? String(r.attribution_text) : undefined,
    };
  });
}

function mapDuplicateWarnings(raw: unknown): DuplicateArticleWarning[] {
  if (!Array.isArray(raw)) return [];
  return raw.map((item) => {
    const r = (item || {}) as Record<string, unknown>;
    return {
      articleId: String(r.article_id || ''),
      title: String(r.title || 'Repeated article'),
      otherDraftId: String(r.other_draft_id || ''),
      otherDraftTitle: String(r.other_draft_title || ''),
      otherStatus: String(r.other_status || ''),
      permalink: r.permalink ? String(r.permalink) : undefined,
    };
  });
}

function mapPublishedRecord(raw: unknown): PublishedRecordSummary | null {
  if (!raw || typeof raw !== 'object') return null;
  const r = raw as Record<string, unknown>;
  return {
    id: String(r.id || ''),
    igMediaId: String(r.ig_media_id || ''),
    igContainerId: r.ig_container_id ? String(r.ig_container_id) : undefined,
    permalink: r.permalink ? String(r.permalink) : undefined,
    publishedAt: r.published_at ? String(r.published_at) : null,
    reconciledAt: r.reconciled_at ? String(r.reconciled_at) : null,
    accountHandle: r.account_handle ? String(r.account_handle) : undefined,
  };
}

export function mapApiDraft(raw: Record<string, unknown>): ContentDraft {
  const rawArticles = Array.isArray(raw.article_items) ? raw.article_items : [];
  const articleItems: PublishingArticleItem[] = rawArticles.map((item) => {
    const r = (item || {}) as Record<string, unknown>;
    return {
      id: String(r.id || ''),
      title: String(r.title || ''),
      publisherName: String(r.publisher_name || ''),
      category: String(r.category || ''),
      verificationStatus: String(r.verification_status || ''),
      isSensitive: Boolean(r.is_sensitive),
    };
  });
  const schedRaw = raw.active_schedule && typeof raw.active_schedule === 'object'
    ? (raw.active_schedule as Record<string, unknown>)
    : null;
  return {
    id: String(raw.id || ''),
    title: String(raw.title || 'Untitled Draft'),
    postType: (raw.post_type as PostType) || 'image',
    language: (raw.language as LanguageCode) || 'en',
    caption: String(raw.caption || ''),
    hashtags: Array.isArray(raw.hashtags) ? raw.hashtags.map((h) => String(h)) : [],
    sourceAttribution: String(raw.source_attribution || ''),
    status: (raw.status as PostStatus) || 'draft',
    approvedByEmail: raw.approved_by_email ? String(raw.approved_by_email) : undefined,
    approvedAt: raw.approved_at ? String(raw.approved_at) : null,
    mediaItems: mapPublishingMediaItems(raw.media_items),
    articleItems,
    activeSchedule: schedRaw
      ? {
          id: String(schedRaw.id || ''),
          status: (schedRaw.status as PostStatus) || 'scheduled',
          scheduledFor: schedRaw.scheduled_for ? String(schedRaw.scheduled_for) : null,
          instagramAccountId: schedRaw.instagram_account ? String(schedRaw.instagram_account) : undefined,
          accountHandle: schedRaw.account_handle ? String(schedRaw.account_handle) : undefined,
          lastError: schedRaw.last_error ? String(schedRaw.last_error) : undefined,
          reconciliationRequired: Boolean(schedRaw.reconciliation_required),
          igContainerId: schedRaw.ig_container_id ? String(schedRaw.ig_container_id) : undefined,
          containerStatus: schedRaw.container_status ? String(schedRaw.container_status) : undefined,
        }
      : null,
    publishedRecord: mapPublishedRecord(raw.published_record),
    duplicateArticleWarnings: mapDuplicateWarnings(raw.duplicate_article_warnings),
    createdAt: raw.created_at ? String(raw.created_at) : new Date().toISOString(),
  };
}

export function mapApiScheduledPost(raw: Record<string, unknown>): ScheduledPost {
  return {
    id: String(raw.id || ''),
    draftId: raw.draft ? String(raw.draft) : undefined,
    instagramAccountId: raw.instagram_account ? String(raw.instagram_account) : undefined,
    title: String(raw.draft_title || 'Scheduled Post'),
    postType: (raw.post_type as PostType) || 'image',
    language: (raw.language as LanguageCode) || 'en',
    status: (raw.status as PostStatus) || 'scheduled',
    draftStatus: raw.draft_status ? (raw.draft_status as PostStatus) : undefined,
    scheduledFor: raw.scheduled_for ? String(raw.scheduled_for) : new Date().toISOString(),
    accountHandle: raw.account_handle ? `@${String(raw.account_handle).replace(/^@/, '')}` : 'Connected Account',
    category: 'news',
    caption: String(raw.caption || ''),
    hashtags: Array.isArray(raw.hashtags) ? raw.hashtags.map((h) => String(h)) : [],
    sourceAttribution: raw.source_attribution ? String(raw.source_attribution) : undefined,
    approvedAt: raw.approved_at ? String(raw.approved_at) : null,
    errorMessage: raw.last_error ? String(raw.last_error) : undefined,
    mediaItems: mapPublishingMediaItems(raw.media_items),
    mediaThumbnailUrl: raw.media_thumbnail_url ? String(raw.media_thumbnail_url) : undefined,
    mediaType: raw.media_type ? String(raw.media_type) : undefined,
    igContainerId: raw.ig_container_id ? String(raw.ig_container_id) : undefined,
    containerStatus: raw.container_status ? String(raw.container_status) : undefined,
    reconciliationRequired: Boolean(raw.reconciliation_required),
    permalink: raw.permalink ? String(raw.permalink) : undefined,
    igMediaId: raw.ig_media_id ? String(raw.ig_media_id) : undefined,
    publishedAt: raw.published_at ? String(raw.published_at) : null,
    duplicateArticleWarnings: mapDuplicateWarnings(raw.duplicate_article_warnings),
    retryCount: raw.retry_count != null ? Number(raw.retry_count) : undefined,
    maxRetries: raw.max_retries != null ? Number(raw.max_retries) : undefined,
  };
}

export function mapApiInstagramAccount(raw: Record<string, unknown>): InstagramAccount {
  return {
    id: String(raw.id || ''),
    igUserId: String(raw.ig_user_id || ''),
    username: String(raw.username || ''),
    loginMode: String(raw.login_mode || ''),
    status: (raw.status as InstagramAccount['status']) || 'connected',
    canPublish: Boolean(raw.can_publish),
    grantedScopes: Array.isArray(raw.granted_scopes) ? raw.granted_scopes.map((s) => String(s)) : [],
    tokenExpiresAt: raw.token_expires_at ? String(raw.token_expires_at) : undefined,
    lastVerifiedAt: raw.last_verified_at ? String(raw.last_verified_at) : undefined,
  };
}

export function mapApiWorkflow(raw: Record<string, unknown>): AutomationWorkflow {
  return {
    id: String(raw.id || ''),
    name: String(raw.name || 'Daily Pipeline'),
    description: String(raw.description || ''),
    cronExpressionIst: String(raw.cron_expression_ist || '0 6 * * *'),
    enabled: Boolean(raw.enabled),
    nodesJson: Array.isArray(raw.nodes_json) ? raw.nodes_json : [],
    edgesJson: Array.isArray(raw.edges_json) ? raw.edges_json : [],
    lastRunAt: raw.last_run_at ? String(raw.last_run_at) : undefined,
  };
}

function mapApiNotification(raw: Record<string, unknown>): NotificationItem {
  return {
    id: String(raw.id || ''),
    title: String(raw.title || ''),
    message: String(raw.message || ''),
    severity: (raw.severity as NotificationItem['severity']) || 'info',
    isRead: Boolean(raw.is_read),
    timestamp: raw.created_at ? String(raw.created_at) : new Date().toISOString(),
  };
}

function toNullableNumber(value: unknown): number | null {
  if (typeof value === 'number' && Number.isFinite(value)) {
    return value;
  }
  return null;
}

function mapApiPermissions(raw: unknown): AnalyticsOverview['permissions'] {
  if (!raw || typeof raw !== 'object') return null;
  const p = raw as Record<string, unknown>;
  return {
    accountConnected: Boolean(p.account_connected),
    loginMode: String(p.login_mode || ''),
    grantedScopes: Array.isArray(p.granted_scopes) ? p.granted_scopes.map(String) : [],
    requiredInsightsScope: String(p.required_insights_scope || ''),
    missingScopes: Array.isArray(p.missing_scopes) ? p.missing_scopes.map(String) : [],
    hasInsightsPermission: Boolean(p.has_insights_permission),
    reauthRequired: Boolean(p.reauth_required),
    recommendedScopes: Array.isArray(p.recommended_scopes) ? p.recommended_scopes.map(String) : [],
    preservedPublishingScopes: Array.isArray(p.preserved_publishing_scopes)
      ? p.preserved_publishing_scopes.map(String)
      : [],
    reason: String(p.reason || ''),
  };
}

function mapApiMediaPerformanceItem(raw: Record<string, unknown>): AnalyticsOverview['mediaPerformance'][number] {
  const statusRaw = String(raw.status || 'unavailable');
  const status =
    statusRaw === 'available' ||
    statusRaw === 'partial' ||
    statusRaw === 'missing_media_id'
      ? statusRaw
      : 'unavailable';
  return {
    publishedPostId: String(raw.published_post_id || ''),
    draftId: raw.draft_id ? String(raw.draft_id) : null,
    title: String(raw.title || 'Instagram Post'),
    postType: String(raw.post_type || 'image'),
    igMediaId: String(raw.ig_media_id || ''),
    permalink: String(raw.permalink || ''),
    publishedAt: raw.published_at ? String(raw.published_at) : null,
    snapshotDate: raw.snapshot_date ? String(raw.snapshot_date) : null,
    syncedAt: raw.synced_at ? String(raw.synced_at) : null,
    views: toNullableNumber(raw.views),
    reach: toNullableNumber(raw.reach),
    likes: toNullableNumber(raw.likes),
    comments: toNullableNumber(raw.comments),
    saves: toNullableNumber(raw.saves),
    shares: toNullableNumber(raw.shares),
    engagementTotal: toNullableNumber(raw.engagement_total),
    engagementRate: toNullableNumber(raw.engagement_rate),
    unavailableMetrics: Array.isArray(raw.unavailable_metrics)
      ? raw.unavailable_metrics.map(String)
      : [],
    status,
    reason: String(raw.reason || ''),
  };
}

function mapApiAnalytics(raw: Record<string, unknown>): AnalyticsOverview {
  const snapshots = Array.isArray(raw.snapshots) ? (raw.snapshots as Record<string, unknown>[]) : [];
  const topReels = Array.isArray(raw.top_reels) ? (raw.top_reels as Record<string, unknown>[]) : [];
  const mediaPerf = Array.isArray(raw.media_performance)
    ? (raw.media_performance as Record<string, unknown>[])
    : [];
  const acctRaw =
    raw.account_insights && typeof raw.account_insights === 'object'
      ? (raw.account_insights as Record<string, unknown>)
      : null;
  const sumRaw =
    raw.summary && typeof raw.summary === 'object'
      ? (raw.summary as Record<string, unknown>)
      : null;
  const dfRaw =
    raw.date_filter && typeof raw.date_filter === 'object'
      ? (raw.date_filter as Record<string, unknown>)
      : null;
  const srRaw =
    raw.sync_result && typeof raw.sync_result === 'object'
      ? (raw.sync_result as Record<string, unknown>)
      : null;

  return {
    publishedPosts: Number(raw.published_posts || 0),
    publishedReelsCount: Number(raw.published_reels_count || 0),
    publishedImagesCount: Number(raw.published_images_count || 0),
    publishedWithMediaIdCount: Number(raw.published_with_media_id_count || 0),
    failedPosts: Number(raw.failed_posts || 0),
    collectedArticles: Number(raw.collected_articles || 0),
    collectedTodayIst: Number(raw.collected_today_ist || 0),
    insightsAvailable: Boolean(raw.insights_available),
    insightsStatus: String(raw.insights_status || 'not_synced'),
    insightsReason: String(raw.insights_reason || ''),
    rateLimited: Boolean(raw.rate_limited),
    lastSyncedAt: raw.last_synced_at ? String(raw.last_synced_at) : null,
    cached: Boolean(raw.cached),
    accountConnected: Boolean(raw.account_connected),
    accountUsername: String(raw.account_username || ''),
    accountLoginMode: String(raw.account_login_mode || ''),
    accountStatus: String(raw.account_status || 'disconnected'),
    permissions: mapApiPermissions(raw.permissions),
    accountInsights: acctRaw
      ? {
          snapshotDate: acctRaw.snapshot_date ? String(acctRaw.snapshot_date) : null,
          updatedAt: acctRaw.updated_at ? String(acctRaw.updated_at) : null,
          reach: toNullableNumber(acctRaw.reach),
          views: toNullableNumber(acctRaw.views),
          followersCount: toNullableNumber(acctRaw.followers_count),
          unavailableReason: String(acctRaw.unavailable_reason || ''),
        }
      : null,
    summary: sumRaw
      ? {
          totalViews: toNullableNumber(sumRaw.total_views),
          reelViews: toNullableNumber(sumRaw.reel_views),
          totalReach: toNullableNumber(sumRaw.total_reach),
          totalLikes: toNullableNumber(sumRaw.total_likes),
          totalComments: toNullableNumber(sumRaw.total_comments),
          totalSaves: toNullableNumber(sumRaw.total_saves),
          totalShares: toNullableNumber(sumRaw.total_shares),
          totalEngagement: toNullableNumber(sumRaw.total_engagement),
          engagementRate: toNullableNumber(sumRaw.engagement_rate),
          postsInRange: Number(sumRaw.posts_in_range || 0),
          postsWithInsights: Number(sumRaw.posts_with_insights || 0),
        }
      : null,
    topReels: topReels.map(mapApiMediaPerformanceItem),
    mediaPerformance: mediaPerf.map(mapApiMediaPerformanceItem),
    snapshots: snapshots.map((s) => ({
      snapshotDate: String(s.snapshot_date || ''),
      reach: toNullableNumber(s.reach),
      views: toNullableNumber(s.views),
      likes: toNullableNumber(s.likes),
      comments: toNullableNumber(s.comments),
      shares: toNullableNumber(s.shares),
      saves: toNullableNumber(s.saves),
      followersCount: toNullableNumber(s.followers_count),
    })),
    dateFilter: dfRaw
      ? {
          days: toNullableNumber(dfRaw.days),
          startDate: dfRaw.start_date ? String(dfRaw.start_date) : null,
          endDate: dfRaw.end_date ? String(dfRaw.end_date) : null,
          postType: String(dfRaw.post_type || 'all'),
        }
      : null,
    syncResult: srRaw
      ? {
          synced: Boolean(srRaw.synced),
          cached: Boolean(srRaw.cached),
          status: String(srRaw.status || ''),
          reason: String(srRaw.reason || ''),
          mediaSynced: Number(srRaw.media_synced || 0),
          mediaFailed: Number(srRaw.media_failed || 0),
          accountSynced: Boolean(srRaw.account_synced),
          rateLimited: Boolean(srRaw.rate_limited),
          reauthRequired: Boolean(srRaw.reauth_required),
          permissions: mapApiPermissions(srRaw.permissions) || {
            accountConnected: false,
            loginMode: '',
            grantedScopes: [],
            requiredInsightsScope: '',
            missingScopes: [],
            hasInsightsPermission: false,
            reauthRequired: false,
            recommendedScopes: [],
            preservedPublishingScopes: [],
            reason: '',
          },
          lastSyncedAt: srRaw.last_synced_at ? String(srRaw.last_synced_at) : null,
        }
      : null,
  };
}

function applyThemeClass(theme: 'dark' | 'light') {
  if (typeof document !== 'undefined') {
    document.documentElement.classList.toggle('dark', theme === 'dark');
  }
}

export interface ActionResult<T = unknown> {
  ok: boolean;
  data?: T;
  error?: ParsedApiError;
}

interface AppState {
  theme: 'dark' | 'light';
  backendConnected: boolean;
  sidebarCollapsed: boolean;
  commandPaletteOpen: boolean;

  // Real auth & explicit demo state
  authStatus: AuthStatus;
  user: AuthUser | null;
  isDemoMode: boolean;
  dataHydrated: boolean;
  dataLoading: boolean;
  dataError: string | null;

  workspaces: Workspace[];
  activeWorkspaceId: string;
  brandKit: BrandKit;
  sources: NewsSource[];
  articles: NewsArticle[];
  templates: ContentTemplate[];
  videoProjects: VideoProject[];
  contentDrafts: ContentDraft[];
  scheduledPosts: ScheduledPost[];
  instagramAccounts: InstagramAccount[];
  workflows: AutomationWorkflow[];
  analyticsOverview: AnalyticsOverview | null;
  mediaAssets: MediaAsset[];
  notifications: NotificationItem[];
  scheduleSlots: DailyScheduleSlot[];

  toggleTheme: () => Promise<void>;
  setBackendConnected: (connected: boolean) => void;
  setSidebarCollapsed: (collapsed: boolean) => void;
  setCommandPaletteOpen: (open: boolean) => void;

  // Auth & workspace hydration lifecycle
  initializeAuth: () => Promise<void>;
  hydrateWorkspaceData: (workspaceId?: string) => Promise<void>;
  login: (email: string, password: string) => Promise<ActionResult>;
  register: (payload: {
    email: string;
    password: string;
    fullName: string;
    workspaceName: string;
  }) => Promise<ActionResult>;
  logout: () => Promise<void>;
  enterDemoMode: () => void;
  exitDemoMode: () => void;
  loadUserWorkspaces: () => Promise<void>;
  syncWorkspaceFromApi: (raw: Record<string, unknown>) => Workspace;
  createWorkspace: (name: string) => Promise<ActionResult>;
  updateWorkspace: (id: string, patch: Record<string, unknown>) => Promise<ActionResult<Workspace>>;
  updateUserProfile: (payload: { full_name?: string; profile?: Record<string, unknown> }) => Promise<ActionResult<AuthUser>>;

  setActiveWorkspace: (id: string) => Promise<void>;
  toggleAutomationPaused: () => void;
  setAutomationMode: (mode: AutomationMode) => void;
  setLicensedImagePolicy: (patch: {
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
  }) => void;
  setDailyReelPolicy: (patch: {
    scheduleMode?: 'rolling_24_7' | 'fixed_batches';
    cycleIntervalMinutes?: number;
    cycleStartTimeIst?: string;
    imagePostOffset1Minutes?: number;
    imagePostOffset2Minutes?: number;
    maxMissedCyclesPerTick?: number;
    dailyReelTarget?: number;
    dailyImageTarget?: number;
    dailyBatchSize?: number;
    morningReelSlots?: string[];
    eveningReelSlots?: string[];
    autoReelPipelineEnabled?: boolean;
    auto247Enabled?: boolean;
    autoApproveVerifiedContent?: boolean;
    autoPrepareIgContainers?: boolean;
  }) => void;
  setDefaultAutomationVoice: (voiceId: string) => void;

  // Real backend-backed mutations (demo isolated)
  saveBrandKit: (patch: Partial<BrandKit>) => Promise<ActionResult<BrandKit>>;
  createSource: (payload: Record<string, unknown>) => Promise<ActionResult<NewsSource>>;
  updateSource: (id: string, payload: Record<string, unknown>) => Promise<ActionResult<NewsSource>>;
  deleteSource: (id: string) => Promise<ActionResult>;
  setSources: (sources: NewsSource[]) => void;

  updateArticleHeadline: (id: string, title: string) => void;
  approveArticle: (id: string) => void;
  rejectArticle: (id: string) => void;
  upsertArticle: (article: NewsArticle) => void;

  saveTemplate: (tpl: ContentTemplate) => void;
  upsertTemplate: (tpl: ContentTemplate) => void;
  removeTemplateLocal: (id: string) => void;

  upsertVideoProject: (project: VideoProject) => void;
  upsertWorkflow: (workflow: AutomationWorkflow) => void;
  setInstagramAccounts: (accounts: InstagramAccount[]) => void;
  setAnalyticsOverview: (overview: AnalyticsOverview | null) => void;
  fetchAnalyticsOverview: (params?: {
    days?: number;
    start_date?: string;
    end_date?: string;
    post_type?: string;
  }) => Promise<ActionResult<AnalyticsOverview>>;
  refreshAnalyticsInsights: (params?: {
    days?: number;
    limit?: number;
    force?: boolean;
    post_type?: string;
  }) => Promise<ActionResult<AnalyticsOverview>>;
  setContentDrafts: (drafts: ContentDraft[]) => void;
  upsertScheduledPost: (post: ScheduledPost) => void;
  addScheduledPost: (post: ScheduledPost) => void;
  updatePostStatus: (id: string, status: ScheduledPost['status']) => void;
  reschedulePost: (id: string, scheduledFor: string) => void;
  toggleScheduleSlot: (id: string) => void;
  markNotificationRead: (id: string) => void;
  addMediaAsset: (asset: MediaAsset) => void;
  deleteMediaAsset: (id: string) => void;
  updateBrandKit: (patch: Partial<BrandKit>) => void;
  toggleSourceEnabled: (id: string) => void;
  addSource: (source: Omit<NewsSource, 'id' | 'lastFetchedAt' | 'articlesCollected'>) => void;
}

let initPromise: Promise<void> | null = null;
let hydrateSeq = 0;
let workspaceFetchSeq = 0;
let workspaceMutationVersion = 0;

function pickActiveWorkspaceId(workspaces: Workspace[], preferredId?: string): string {
  if (preferredId && workspaces.some((w) => w.id === preferredId)) {
    return preferredId;
  }
  const saved = readLastWorkspaceId();
  if (saved && workspaces.some((w) => w.id === saved)) {
    return saved;
  }
  return workspaces[0]?.id || '';
}

function unauthenticatedReset() {
  workspaceFetchSeq += 1;
  workspaceMutationVersion += 1;
  setApiAccessToken(null);
  setApiWorkspaceId(null);
  setApiDemoMode(false);
  return {
    authStatus: 'unauthenticated' as const,
    user: null,
    isDemoMode: false,
    dataHydrated: false,
    dataLoading: false,
    dataError: null,
    workspaces: [] as Workspace[],
    activeWorkspaceId: '',
    brandKit: EMPTY_BRAND_KIT,
    sources: [] as NewsSource[],
    articles: [] as NewsArticle[],
    templates: [] as ContentTemplate[],
    videoProjects: [] as VideoProject[],
    contentDrafts: [] as ContentDraft[],
    scheduledPosts: [] as ScheduledPost[],
    instagramAccounts: [] as InstagramAccount[],
    workflows: [] as AutomationWorkflow[],
    analyticsOverview: null as AnalyticsOverview | null,
    mediaAssets: [] as MediaAsset[],
    notifications: [] as NotificationItem[],
    scheduleSlots: [] as DailyScheduleSlot[],
  };
}

export const useAppStore = create<AppState>((set, get) => {
  setOnSessionExpired(() => {
    set(unauthenticatedReset());
  });

  return {
    theme: 'dark',
    backendConnected: false,
    sidebarCollapsed: false,
    commandPaletteOpen: false,

    authStatus: 'initializing',
    user: null,
    isDemoMode: false,
    dataHydrated: false,
    dataLoading: false,
    dataError: null,

    workspaces: [],
    activeWorkspaceId: '',
    brandKit: EMPTY_BRAND_KIT,
    sources: [],
    articles: [],
    templates: [],
    videoProjects: [],
    contentDrafts: [],
    scheduledPosts: [],
    instagramAccounts: [],
    workflows: [],
    analyticsOverview: null,
    mediaAssets: [],
    notifications: [],
    scheduleSlots: [],

    toggleTheme: async () => {
      const next = get().theme === 'dark' ? 'light' : 'dark';
      applyThemeClass(next);
      set({ theme: next });
      if (get().authStatus === 'authenticated') {
        try {
          const resp = await newspilotApi.auth.updateProfile({ profile: { theme: next } });
          set({ user: mapApiUser(resp.data as Record<string, unknown>) });
        } catch {
          // Non-fatal UI theme preference sync
        }
      }
    },

    setBackendConnected: (connected) => set({ backendConnected: connected }),
    setSidebarCollapsed: (collapsed) => set({ sidebarCollapsed: collapsed }),
    setCommandPaletteOpen: (open) => set({ commandPaletteOpen: open }),

    hydrateWorkspaceData: async (explicitWorkspaceId) => {
      if (get().isDemoMode) return;
      const wsId = explicitWorkspaceId || get().activeWorkspaceId;
      if (!wsId) {
        set({
          dataHydrated: true,
          dataLoading: false,
          sources: [],
          articles: [],
          templates: [],
          videoProjects: [],
          contentDrafts: [],
          scheduledPosts: [],
          instagramAccounts: [],
          workflows: [],
          analyticsOverview: null,
          mediaAssets: [],
          notifications: [],
        });
        return;
      }

      const seq = ++hydrateSeq;
      setApiWorkspaceId(wsId);
      saveLastWorkspaceId(wsId);
      set({ dataLoading: true, dataError: null });

      const results = await Promise.allSettled([
        newspilotApi.workspaces.brandKits(),
        newspilotApi.sources.list(),
        newspilotApi.news.list(),
        newspilotApi.templates.list(),
        newspilotApi.videos.list(),
        newspilotApi.media.list(),
        newspilotApi.publishing.drafts(),
        newspilotApi.publishing.schedule(),
        newspilotApi.instagram.accounts(wsId),
        newspilotApi.automation.workflows(),
        newspilotApi.analytics.overview(wsId),
        newspilotApi.notifications.list(),
      ]);

      // Ignore stale responses if the user switched workspaces mid-flight
      if (seq !== hydrateSeq) return;

      const errors: string[] = [];
      const [
        brandRes,
        sourcesRes,
        newsRes,
        tplRes,
        videoRes,
        mediaRes,
        draftsRes,
        schedRes,
        igRes,
        wfRes,
        analyticsRes,
        notifRes,
      ] = results;

      const wsName = get().workspaces.find((w) => w.id === wsId)?.name || 'My Newsroom';

      const brandRows =
        brandRes.status === 'fulfilled' ? unwrapList<Record<string, unknown>>(brandRes.value.data) : [];
      if (brandRes.status === 'rejected') errors.push(extractApiError(brandRes.reason).message);

      const sources =
        sourcesRes.status === 'fulfilled'
          ? unwrapList<Record<string, unknown>>(sourcesRes.value.data).map(mapApiSource)
          : [];
      if (sourcesRes.status === 'rejected') errors.push(extractApiError(sourcesRes.reason).message);

      const articles =
        newsRes.status === 'fulfilled'
          ? unwrapList<Record<string, unknown>>(newsRes.value.data).map(mapApiArticle)
          : [];
      if (newsRes.status === 'rejected') errors.push(extractApiError(newsRes.reason).message);

      const templates =
        tplRes.status === 'fulfilled'
          ? unwrapList<Record<string, unknown>>(tplRes.value.data).map(mapApiTemplate)
          : [];
      if (tplRes.status === 'rejected') errors.push(extractApiError(tplRes.reason).message);

      const videoProjects =
        videoRes.status === 'fulfilled'
          ? unwrapList<Record<string, unknown>>(videoRes.value.data).map(mapApiVideoProject)
          : [];
      if (videoRes.status === 'rejected') errors.push(extractApiError(videoRes.reason).message);

      const mediaAssets =
        mediaRes.status === 'fulfilled'
          ? unwrapList<Record<string, unknown>>(mediaRes.value.data).map(mapApiMediaAsset)
          : [];
      if (mediaRes.status === 'rejected') errors.push(extractApiError(mediaRes.reason).message);

      const contentDrafts =
        draftsRes.status === 'fulfilled'
          ? unwrapList<Record<string, unknown>>(draftsRes.value.data).map(mapApiDraft)
          : [];
      if (draftsRes.status === 'rejected') errors.push(extractApiError(draftsRes.reason).message);

      const scheduledPosts =
        schedRes.status === 'fulfilled'
          ? unwrapList<Record<string, unknown>>(schedRes.value.data).map(mapApiScheduledPost)
          : [];
      if (schedRes.status === 'rejected') errors.push(extractApiError(schedRes.reason).message);

      const instagramAccounts =
        igRes.status === 'fulfilled'
          ? unwrapList<Record<string, unknown>>(igRes.value.data).map(mapApiInstagramAccount)
          : [];
      if (igRes.status === 'rejected') errors.push(extractApiError(igRes.reason).message);

      const workflows =
        wfRes.status === 'fulfilled'
          ? unwrapList<Record<string, unknown>>(wfRes.value.data).map(mapApiWorkflow)
          : [];
      if (wfRes.status === 'rejected') errors.push(extractApiError(wfRes.reason).message);

      const analyticsOverview =
        analyticsRes.status === 'fulfilled'
          ? mapApiAnalytics(analyticsRes.value.data as Record<string, unknown>)
          : null;
      if (analyticsRes.status === 'rejected') errors.push(extractApiError(analyticsRes.reason).message);

      const notifications =
        notifRes.status === 'fulfilled'
          ? unwrapList<Record<string, unknown>>(notifRes.value.data).map(mapApiNotification)
          : [];
      if (notifRes.status === 'rejected') errors.push(extractApiError(notifRes.reason).message);

      set({
        brandKit: brandRows[0] ? mapApiBrandKit(brandRows[0]) : { ...EMPTY_BRAND_KIT, brandName: wsName },
        sources,
        articles,
        templates,
        videoProjects,
        mediaAssets,
        contentDrafts,
        scheduledPosts,
        instagramAccounts,
        workflows,
        analyticsOverview,
        notifications,
        scheduleSlots: DEFAULT_DAILY_SCHEDULE,
        dataHydrated: true,
        dataLoading: false,
        dataError: errors.length > 0 ? errors[0] : null,
      });
    },

    initializeAuth: async () => {
      if (initPromise) return initPromise;
      initPromise = (async () => {
        const healthy = await probeDjangoHealth();
        set({ backendConnected: healthy });
        if (!healthy) {
          set(unauthenticatedReset());
          return;
        }
        try {
          const baseMutationVersion = workspaceMutationVersion;
          const access = await refreshAccessToken();
          if (!access) {
            set(unauthenticatedReset());
            return;
          }
          setApiDemoMode(false);
          const profileResp = await newspilotApi.auth.profile();
          const user = mapApiUser(profileResp.data as Record<string, unknown>);
          let rawWorkspaces = Array.isArray(profileResp.data?.workspaces)
            ? (profileResp.data.workspaces as Record<string, unknown>[])
            : [];
          if (
            rawWorkspaces.length === 0 ||
            rawWorkspaces.some((ws) => !hasCompleteWorkspacePolicyFields(ws))
          ) {
            const wsResp = await newspilotApi.workspaces.list();
            const fetchedRows = unwrapList<Record<string, unknown>>(wsResp.data);
            if (fetchedRows.length > 0) {
              rawWorkspaces = fetchedRows;
            }
          }
          // Never let an older initializeAuth response clobber a newer workspace policy update.
          if (workspaceMutationVersion !== baseMutationVersion) {
            set({
              authStatus: 'authenticated',
              user,
              isDemoMode: false,
              theme: user.profile.theme || 'dark',
            });
            return;
          }
          const workspaces = rawWorkspaces.map(mapApiWorkspace);
          const activeWsId = pickActiveWorkspaceId(workspaces, get().activeWorkspaceId);
          setApiWorkspaceId(activeWsId || null);
          saveLastWorkspaceId(activeWsId);
          applyThemeClass(user.profile.theme || 'dark');
          set({
            authStatus: 'authenticated',
            user,
            isDemoMode: false,
            theme: user.profile.theme || 'dark',
            workspaces,
            activeWorkspaceId: activeWsId,
            dataHydrated: false,
            dataLoading: true,
          });
          await get().hydrateWorkspaceData(activeWsId);
        } catch {
          set(unauthenticatedReset());
        }
      })();
      try {
        await initPromise;
      } finally {
        initPromise = null;
      }
    },

    login: async (email, password) => {
      try {
        setApiDemoMode(false);
        const resp = await newspilotApi.auth.login({
          email: email.trim().toLowerCase(),
          password,
        });
        const { access, user: rawUser, workspaces: rawWorkspaces } = resp.data;
        if (!access || !rawUser) {
          return {
            ok: false,
            error: { message: 'Authentication response was incomplete.', fieldErrors: {}, isNetworkError: false },
          };
        }
        setApiAccessToken(access);
        const user = mapApiUser(rawUser as Record<string, unknown>);
        const workspaces = Array.isArray(rawWorkspaces)
          ? (rawWorkspaces as Record<string, unknown>[]).map(mapApiWorkspace)
          : [];
        const activeWsId = pickActiveWorkspaceId(workspaces);
        setApiWorkspaceId(activeWsId || null);
        saveLastWorkspaceId(activeWsId);
        applyThemeClass(user.profile.theme || 'dark');
        set({
          backendConnected: true,
          authStatus: 'authenticated',
          user,
          isDemoMode: false,
          theme: user.profile.theme || 'dark',
          workspaces,
          activeWorkspaceId: activeWsId,
          dataHydrated: false,
          dataLoading: true,
        });
        await get().hydrateWorkspaceData(activeWsId);
        return { ok: true };
      } catch (err) {
        const parsed = extractApiError(err, 'Invalid email or password.');
        if (parsed.isNetworkError) {
          set({ backendConnected: false });
        }
        return { ok: false, error: parsed };
      }
    },

    register: async ({ email, password, fullName, workspaceName }) => {
      try {
        setApiDemoMode(false);
        const resp = await newspilotApi.auth.register({
          email: email.trim().toLowerCase(),
          password,
          full_name: fullName.trim(),
          workspace_name: workspaceName.trim(),
        });
        const { access, user: rawUser, workspaces: rawWorkspaces } = resp.data;
        if (!access || !rawUser) {
          return {
            ok: false,
            error: { message: 'Registration response was incomplete.', fieldErrors: {}, isNetworkError: false },
          };
        }
        setApiAccessToken(access);
        const user = mapApiUser(rawUser as Record<string, unknown>);
        const workspaces = Array.isArray(rawWorkspaces)
          ? (rawWorkspaces as Record<string, unknown>[]).map(mapApiWorkspace)
          : [];
        const activeWsId = pickActiveWorkspaceId(workspaces);
        setApiWorkspaceId(activeWsId || null);
        saveLastWorkspaceId(activeWsId);
        applyThemeClass(user.profile.theme || 'dark');
        set({
          backendConnected: true,
          authStatus: 'authenticated',
          user,
          isDemoMode: false,
          theme: user.profile.theme || 'dark',
          workspaces,
          activeWorkspaceId: activeWsId,
          dataHydrated: false,
          dataLoading: true,
        });
        await get().hydrateWorkspaceData(activeWsId);
        return { ok: true };
      } catch (err) {
        const parsed = extractApiError(err, 'Could not create your account.');
        if (parsed.isNetworkError) {
          set({ backendConnected: false });
        }
        return { ok: false, error: parsed };
      }
    },

    logout: async () => {
      const wasDemo = get().isDemoMode;
      if (!wasDemo) {
        try {
          await newspilotApi.auth.logout();
        } catch {
          // Clear client state even if network call fails or token already expired
        }
      }
      set(unauthenticatedReset());
    },

    enterDemoMode: () => {
      setApiAccessToken(null);
      setApiWorkspaceId(null);
      setApiDemoMode(true);
      set({
        authStatus: 'demo',
        user: null,
        isDemoMode: true,
        dataHydrated: true,
        dataLoading: false,
        dataError: null,
        workspaces: DEMO_WORKSPACES,
        activeWorkspaceId: DEMO_WORKSPACES[0].id,
        brandKit: DEMO_BRAND_KIT,
        sources: DEMO_SOURCES,
        articles: DEMO_ARTICLES,
        templates: NEWS_TEMPLATES_10.length > 0 ? NEWS_TEMPLATES_10 : DEMO_TEMPLATES,
        videoProjects: DEMO_VIDEO_PROJECTS,
        contentDrafts: [],
        scheduledPosts: DEMO_SCHEDULED_POSTS,
        instagramAccounts: [],
        workflows: [],
        analyticsOverview: null,
        mediaAssets: DEMO_MEDIA,
        notifications: DEMO_NOTIFICATIONS,
        scheduleSlots: DEFAULT_DAILY_SCHEDULE,
      });
    },

    exitDemoMode: () => {
      set(unauthenticatedReset());
    },

    loadUserWorkspaces: async () => {
      if (get().authStatus !== 'authenticated') return;
      const reqSeq = ++workspaceFetchSeq;
      const baselineMutationVersion = workspaceMutationVersion;
      try {
        const resp = await newspilotApi.workspaces.list();
        // Discard stale or superseded list responses so older reads cannot override newer saves.
        if (reqSeq !== workspaceFetchSeq || workspaceMutationVersion !== baselineMutationVersion) {
          return;
        }
        const rows = unwrapList<Record<string, unknown>>(resp.data);
        const workspaces = rows.map(mapApiWorkspace);
        const nextActive = pickActiveWorkspaceId(workspaces, get().activeWorkspaceId);
        setApiWorkspaceId(nextActive || null);
        saveLastWorkspaceId(nextActive);
        set({ workspaces, activeWorkspaceId: nextActive });
      } catch {
        // Handled globally by interceptor on 401
      }
    },

    syncWorkspaceFromApi: (raw) => {
      const updated = mapApiWorkspace(raw);
      workspaceMutationVersion += 1;
      set((state) => {
        const exists = state.workspaces.some((w) => w.id === updated.id);
        return {
          workspaces: exists
            ? state.workspaces.map((w) => (w.id === updated.id ? updated : w))
            : [...state.workspaces, updated],
        };
      });
      return updated;
    },

    createWorkspace: async (name) => {
      if (get().authStatus !== 'authenticated') {
        return {
          ok: false,
          error: { message: 'Sign in to create a real workspace.', fieldErrors: {}, isNetworkError: false },
        };
      }
      try {
        const resp = await newspilotApi.workspaces.create({
          name: name.trim(),
          timezone: 'Asia/Kolkata',
          automation_mode: 'approval',
        });
        const ws = mapApiWorkspace(resp.data as Record<string, unknown>);
        workspaceMutationVersion += 1;
        setApiWorkspaceId(ws.id);
        saveLastWorkspaceId(ws.id);
        set((state) => ({
          workspaces: [...state.workspaces, ws],
          activeWorkspaceId: ws.id,
        }));
        await get().hydrateWorkspaceData(ws.id);
        return { ok: true };
      } catch (err) {
        return { ok: false, error: extractApiError(err, 'Failed to create workspace.') };
      }
    },

    updateWorkspace: async (id, patch) => {
      try {
        const resp = await newspilotApi.workspaces.update(id, patch);
        const updated = get().syncWorkspaceFromApi(resp.data as Record<string, unknown>);
        return { ok: true, data: updated };
      } catch (err) {
        return { ok: false, error: extractApiError(err, 'Failed to save workspace settings.') };
      }
    },

    updateUserProfile: async (payload) => {
      try {
        const resp = await newspilotApi.auth.updateProfile(payload);
        const updated = mapApiUser(resp.data as Record<string, unknown>);
        applyThemeClass(updated.profile.theme || 'dark');
        set({ user: updated, theme: updated.profile.theme || 'dark' });
        return { ok: true, data: updated };
      } catch (err) {
        return { ok: false, error: extractApiError(err, 'Failed to save user preferences.') };
      }
    },

    setActiveWorkspace: async (activeWorkspaceId) => {
      if (get().authStatus === 'authenticated') {
        setApiWorkspaceId(activeWorkspaceId || null);
        saveLastWorkspaceId(activeWorkspaceId);
        set({ activeWorkspaceId });
        await get().hydrateWorkspaceData(activeWorkspaceId);
      } else {
        set({ activeWorkspaceId });
      }
    },

    toggleAutomationPaused: () =>
      set((state) => ({
        workspaces: state.workspaces.map((ws) =>
          ws.id === state.activeWorkspaceId ? { ...ws, automationPaused: !ws.automationPaused } : ws
        ),
      })),

    setAutomationMode: (mode) =>
      set((state) => ({
        workspaces: state.workspaces.map((ws) =>
          ws.id === state.activeWorkspaceId ? { ...ws, automationMode: mode } : ws
        ),
      })),

    setLicensedImagePolicy: (patch) =>
      set((state) => ({
        workspaces: state.workspaces.map((ws) =>
          ws.id === state.activeWorkspaceId ? { ...ws, ...patch } : ws
        ),
      })),

    setDailyReelPolicy: (patch) =>
      set((state) => ({
        workspaces: state.workspaces.map((ws) =>
          ws.id === state.activeWorkspaceId ? { ...ws, ...patch } : ws
        ),
      })),

    setDefaultAutomationVoice: (voiceId) =>
      set((state) => ({
        workspaces: state.workspaces.map((ws) =>
          ws.id === state.activeWorkspaceId ? { ...ws, defaultAutomationVoiceId: voiceId } : ws
        ),
      })),

    saveBrandKit: async (patch) => {
      const current = get().brandKit;
      const merged = { ...current, ...patch };
      const body = {
        brand_name: merged.brandName,
        instagram_username: merged.instagramUsername,
        logo_url: merged.logoUrl || '',
        watermark_url: merged.watermarkUrl || '',
        primary_color: merged.primaryColor,
        secondary_color: merged.secondaryColor,
        accent_color: merged.accentColor,
        background_color: merged.backgroundColor,
        headline_font: merged.headlineFont,
        body_font: merged.bodyFont,
        default_hashtags: merged.defaultHashtags,
        intro_animation: merged.introAnimation,
        outro_animation: merged.outroAnimation,
      };
      try {
        const resp = current.id
          ? await newspilotApi.workspaces.updateBrandKit(current.id, body)
          : await newspilotApi.workspaces.createBrandKit(body);
        const saved = mapApiBrandKit(resp.data as Record<string, unknown>);
        set({ brandKit: saved });
        return { ok: true, data: saved };
      } catch (err) {
        return { ok: false, error: extractApiError(err, 'Failed to save brand kit.') };
      }
    },

    createSource: async (payload) => {
      try {
        const resp = await newspilotApi.sources.create(payload);
        const created = mapApiSource(resp.data as Record<string, unknown>);
        set((state) => ({ sources: [created, ...state.sources] }));
        return { ok: true, data: created };
      } catch (err) {
        return { ok: false, error: extractApiError(err, 'Failed to add news source.') };
      }
    },

    updateSource: async (id, payload) => {
      try {
        const resp = await newspilotApi.sources.update(id, payload);
        const updated = mapApiSource(resp.data as Record<string, unknown>);
        set((state) => ({
          sources: state.sources.map((s) => (s.id === id ? updated : s)),
        }));
        return { ok: true, data: updated };
      } catch (err) {
        return { ok: false, error: extractApiError(err, 'Failed to update news source.') };
      }
    },

    deleteSource: async (id) => {
      try {
        await newspilotApi.sources.remove(id);
        set((state) => ({ sources: state.sources.filter((s) => s.id !== id) }));
        return { ok: true };
      } catch (err) {
        return { ok: false, error: extractApiError(err, 'Failed to delete news source.') };
      }
    },

    setSources: (sources) => set({ sources }),

    updateBrandKit: (patch) => set((state) => ({ brandKit: { ...state.brandKit, ...patch } })),

    approveArticle: (id) =>
      set((state) => ({
        articles: state.articles.map((a) =>
          a.id === id ? { ...a, editorialStatus: 'approved', verificationStatus: 'approved' } : a
        ),
      })),

    rejectArticle: (id) =>
      set((state) => ({
        articles: state.articles.map((a) => (a.id === id ? { ...a, editorialStatus: 'rejected' } : a)),
      })),

    updateArticleHeadline: (id, title) =>
      set((state) => ({
        articles: state.articles.map((a) => (a.id === id ? { ...a, title } : a)),
      })),

    upsertArticle: (article) =>
      set((state) => {
        const exists = state.articles.some((a) => a.id === article.id);
        return {
          articles: exists
            ? state.articles.map((a) => (a.id === article.id ? article : a))
            : [article, ...state.articles],
        };
      }),

    toggleSourceEnabled: (id) =>
      set((state) => ({
        sources: state.sources.map((s) => (s.id === id ? { ...s, enabled: !s.enabled } : s)),
      })),

    addSource: (src) =>
      set((state) => ({
        sources: [
          {
            ...src,
            id: `src-${Date.now()}`,
            lastFetchedAt: new Date().toISOString(),
            articlesCollected: 0,
          },
          ...state.sources,
        ],
      })),

    saveTemplate: (tpl) =>
      set((state) => {
        const exists = state.templates.some((t) => t.id === tpl.id);
        return {
          templates: exists
            ? state.templates.map((t) => (t.id === tpl.id ? { ...tpl, version: t.version + 1 } : t))
            : [tpl, ...state.templates],
        };
      }),

    upsertTemplate: (tpl) =>
      set((state) => {
        const exists = state.templates.some((t) => t.id === tpl.id);
        return {
          templates: exists
            ? state.templates.map((t) => (t.id === tpl.id ? tpl : t))
            : [tpl, ...state.templates],
        };
      }),

    removeTemplateLocal: (id) =>
      set((state) => ({ templates: state.templates.filter((t) => t.id !== id) })),

    upsertVideoProject: (project) =>
      set((state) => {
        const exists = state.videoProjects.some((p) => p.id === project.id);
        return {
          videoProjects: exists
            ? state.videoProjects.map((p) => (p.id === project.id ? project : p))
            : [project, ...state.videoProjects],
        };
      }),

    upsertWorkflow: (workflow) =>
      set((state) => {
        const exists = state.workflows.some((w) => w.id === workflow.id);
        return {
          workflows: exists
            ? state.workflows.map((w) => (w.id === workflow.id ? workflow : w))
            : [workflow, ...state.workflows],
        };
      }),

    setInstagramAccounts: (instagramAccounts) => set({ instagramAccounts }),
    setAnalyticsOverview: (analyticsOverview) => set({ analyticsOverview }),
    fetchAnalyticsOverview: async (params) => {
      const { activeWorkspaceId, isDemoMode } = get();
      if (isDemoMode || !activeWorkspaceId) {
        return {
          ok: false,
          error: {
            message: 'Connect a live workspace to load Instagram insights.',
            status: 400,
            fieldErrors: {},
            isNetworkError: false,
          },
        };
      }
      try {
        const resp = await newspilotApi.analytics.overview(activeWorkspaceId, params);
        const mapped = mapApiAnalytics(resp.data as Record<string, unknown>);
        set({ analyticsOverview: mapped });
        return { ok: true, data: mapped };
      } catch (err) {
        return { ok: false, error: extractApiError(err, 'Failed to load analytics overview.') };
      }
    },
    refreshAnalyticsInsights: async (params) => {
      const { activeWorkspaceId, isDemoMode } = get();
      if (isDemoMode || !activeWorkspaceId) {
        return {
          ok: false,
          error: {
            message: 'Connect a live workspace to refresh Instagram insights.',
            status: 400,
            fieldErrors: {},
            isNetworkError: false,
          },
        };
      }
      try {
        const resp = await newspilotApi.analytics.refresh({
          workspace_id: activeWorkspaceId,
          days: params?.days ?? 30,
          limit: params?.limit ?? 50,
          force: params?.force ?? true,
          post_type: params?.post_type ?? 'all',
        });
        const mapped = mapApiAnalytics(resp.data as Record<string, unknown>);
        set({ analyticsOverview: mapped });
        return { ok: true, data: mapped };
      } catch (err) {
        return { ok: false, error: extractApiError(err, 'Failed to refresh Instagram insights.') };
      }
    },
    setContentDrafts: (contentDrafts) => set({ contentDrafts }),

    upsertScheduledPost: (post) =>
      set((state) => {
        const exists = state.scheduledPosts.some((p) => p.id === post.id);
        return {
          scheduledPosts: exists
            ? state.scheduledPosts.map((p) => (p.id === post.id ? post : p))
            : [post, ...state.scheduledPosts],
        };
      }),

    addScheduledPost: (post) =>
      set((state) => ({ scheduledPosts: [post, ...state.scheduledPosts] })),

    updatePostStatus: (id, status) =>
      set((state) => ({
        scheduledPosts: state.scheduledPosts.map((p) => (p.id === id ? { ...p, status } : p)),
      })),

    reschedulePost: (id, scheduledFor) =>
      set((state) => ({
        scheduledPosts: state.scheduledPosts.map((p) => (p.id === id ? { ...p, scheduledFor } : p)),
      })),

    toggleScheduleSlot: (id) =>
      set((state) => ({
        scheduleSlots: state.scheduleSlots.map((slot) =>
          slot.id === id ? { ...slot, enabled: !slot.enabled } : slot
        ),
      })),

    markNotificationRead: (id) =>
      set((state) => ({
        notifications: state.notifications.map((n) => (n.id === id ? { ...n, isRead: true } : n)),
      })),

    addMediaAsset: (asset) => set((state) => ({ mediaAssets: [asset, ...state.mediaAssets] })),
    deleteMediaAsset: (id) => set((state) => ({ mediaAssets: state.mediaAssets.filter((m) => m.id !== id) })),
  };
});
