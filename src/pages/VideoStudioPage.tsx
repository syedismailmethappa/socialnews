import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import {
  AlertTriangle,
  CheckCircle2,
  Cpu,
  Download,
  ExternalLink,
  Film,
  Globe,
  HeartPulse,
  Image as ImageIcon,
  Landmark,
  Loader2,
  Music,
  Newspaper,
  Palette,
  Pause,
  Play,
  Plus,
  RefreshCw,
  RotateCcw,
  Save,
  Sliders,
  Subtitles,
  Trash2,
  TrendingUp,
  Trophy,
  Upload,
} from 'lucide-react';
import { toast } from 'sonner';
import {
  mapApiDraft,
  mapApiMediaAsset,
  mapApiVideoProject,
  useAppStore,
} from '../stores/useAppStore';
import { extractApiError, newspilotApi, unwrapList } from '../services/api';
import type {
  LanguageCode,
  VideoBroadcastTemplate,
  VideoDesignSettings,
  VideoProject,
  VideoScene,
} from '../types';
import {
  DEFAULT_VOICE_OPTIONS,
  getVoiceLabelById,
  pickPreferredVoiceForLanguage,
  type VoiceOption,
} from '../data/voices';

const FALLBACK_VOICES: VoiceOption[] = DEFAULT_VOICE_OPTIONS;

const FALLBACK_TEMPLATES: VideoBroadcastTemplate[] = [
  {
    id: 'breaking_news',
    name: 'Breaking News',
    description: 'Urgent red, white & obsidian broadcast style.',
    primary_color: '#0B0D12',
    secondary_color: '#230A0D',
    accent_color: '#DC2626',
    text_color: '#FFFFFF',
    muted_color: '#E2E8F0',
    badge_text_color: '#FFFFFF',
    subtitle_bg_color: '#090A0F',
    gradient_style: 'diagonal',
    default_badge: 'BREAKING NEWS',
    headline_font_size: 70,
    scene_title_font_size: 54,
    supporting_font_size: 36,
    subtitle_font_size: 48,
    badge_font_size: 28,
  },
  {
    id: 'modern_news',
    name: 'Modern News',
    description: 'Navy blue, white & electric blue broadcast look.',
    primary_color: '#0B1933',
    secondary_color: '#071022',
    accent_color: '#3B82F6',
    text_color: '#F8FAFC',
    muted_color: '#CBD5E1',
    badge_text_color: '#FFFFFF',
    subtitle_bg_color: '#060D1B',
    gradient_style: 'vertical',
    default_badge: 'NEWS BRIEFING',
    headline_font_size: 68,
    scene_title_font_size: 52,
    supporting_font_size: 36,
    subtitle_font_size: 46,
    badge_font_size: 26,
  },
  {
    id: 'tamil_news',
    name: 'Tamil News',
    description: 'Deep blue & gold tuned for Tamil Unicode.',
    primary_color: '#0A1E3F',
    secondary_color: '#051126',
    accent_color: '#F59E0B',
    text_color: '#FFFBEB',
    muted_color: '#FDE68A',
    badge_text_color: '#0A1E3F',
    subtitle_bg_color: '#050F21',
    gradient_style: 'editorial',
    default_badge: 'தமிழ் செய்தி',
    headline_font_size: 62,
    scene_title_font_size: 48,
    supporting_font_size: 34,
    subtitle_font_size: 44,
    badge_font_size: 26,
  },
  {
    id: 'cinematic_news',
    name: 'Cinematic News',
    description: 'Charcoal & white editorial documentary look.',
    primary_color: '#141619',
    secondary_color: '#0B0C0E',
    accent_color: '#E2E8F0',
    text_color: '#FFFFFF',
    muted_color: '#94A3B8',
    badge_text_color: '#0F1115',
    subtitle_bg_color: '#0C0D10',
    gradient_style: 'vignette',
    default_badge: 'SPECIAL REPORT',
    headline_font_size: 68,
    scene_title_font_size: 52,
    supporting_font_size: 36,
    subtitle_font_size: 46,
    badge_font_size: 26,
  },
  {
    id: 'technology_news',
    name: 'Technology News',
    description: 'Dark blue & cyan framing with grid accents.',
    primary_color: '#061426',
    secondary_color: '#030A14',
    accent_color: '#06B6D4',
    text_color: '#F0F9FF',
    muted_color: '#7DD3FC',
    badge_text_color: '#041322',
    subtitle_bg_color: '#030A16',
    gradient_style: 'tech_grid',
    default_badge: 'TECH UPDATE',
    headline_font_size: 66,
    scene_title_font_size: 50,
    supporting_font_size: 36,
    subtitle_font_size: 46,
    badge_font_size: 26,
  },
  {
    id: 'business_news',
    name: 'Business News',
    description: 'Executive navy & emerald green market desk.',
    primary_color: '#071A24',
    secondary_color: '#041016',
    accent_color: '#10B981',
    text_color: '#F8FAFC',
    muted_color: '#A7F3D0',
    badge_text_color: '#041712',
    subtitle_bg_color: '#040E13',
    gradient_style: 'finance',
    default_badge: 'MARKETS & BUSINESS',
    headline_font_size: 66,
    scene_title_font_size: 50,
    supporting_font_size: 36,
    subtitle_font_size: 46,
    badge_font_size: 26,
  },
  // --- IsmaNEWS Broadcast v2 (6 category-matched TV-style designs) ---
  {
    id: 'ismanews_breaking',
    name: 'IsmaNEWS Breaking News',
    description: 'TV-style alert design strictly for genuinely breaking stories.',
    primary_color: '#081225',
    secondary_color: '#1A0912',
    accent_color: '#F01832',
    text_color: '#F8FAFC',
    muted_color: '#CBD5E1',
    badge_text_color: '#FFFFFF',
    subtitle_bg_color: '#081225',
    gradient_style: 'diagonal',
    default_badge: 'BREAKING NEWS',
    headline_font_size: 64,
    scene_title_font_size: 50,
    supporting_font_size: 34,
    subtitle_font_size: 44,
    badge_font_size: 26,
    is_broadcast_v2: true,
  },
  {
    id: 'ismanews_tamil_nadu',
    name: 'IsmaNEWS Tamil Nadu',
    description: 'Midnight navy & news blue style for Tamil Nadu coverage.',
    primary_color: '#081225',
    secondary_color: '#0B1D3E',
    accent_color: '#1259E8',
    text_color: '#F8FAFC',
    muted_color: '#CBD5E1',
    badge_text_color: '#FFFFFF',
    subtitle_bg_color: '#081225',
    gradient_style: 'editorial',
    default_badge: 'தமிழ்நாடு',
    headline_font_size: 62,
    scene_title_font_size: 48,
    supporting_font_size: 34,
    subtitle_font_size: 44,
    badge_font_size: 26,
    is_broadcast_v2: true,
  },
  {
    id: 'ismanews_india',
    name: 'IsmaNEWS India',
    description: 'Balanced national newsroom styling for India stories.',
    primary_color: '#081225',
    secondary_color: '#0D1E3F',
    accent_color: '#1259E8',
    text_color: '#F8FAFC',
    muted_color: '#CBD5E1',
    badge_text_color: '#FFFFFF',
    subtitle_bg_color: '#081225',
    gradient_style: 'vertical',
    default_badge: 'இந்தியச் செய்திகள்',
    headline_font_size: 62,
    scene_title_font_size: 48,
    supporting_font_size: 34,
    subtitle_font_size: 44,
    badge_font_size: 26,
    is_broadcast_v2: true,
  },
  {
    id: 'ismanews_world',
    name: 'IsmaNEWS World',
    description: 'Global news desk layout with animated globe opening.',
    primary_color: '#081225',
    secondary_color: '#092149',
    accent_color: '#1259E8',
    text_color: '#F8FAFC',
    muted_color: '#BFDBFE',
    badge_text_color: '#FFFFFF',
    subtitle_bg_color: '#081225',
    gradient_style: 'vignette',
    default_badge: 'உலக செய்திகள்',
    headline_font_size: 62,
    scene_title_font_size: 48,
    supporting_font_size: 34,
    subtitle_font_size: 44,
    badge_font_size: 26,
    is_broadcast_v2: true,
  },
  {
    id: 'ismanews_tech_business',
    name: 'IsmaNEWS Tech & Business',
    description: 'Precision navy & blue grid frame for tech and markets.',
    primary_color: '#081225',
    secondary_color: '#081C3A',
    accent_color: '#1259E8',
    text_color: '#F8FAFC',
    muted_color: '#CBD5E1',
    badge_text_color: '#FFFFFF',
    subtitle_bg_color: '#081225',
    gradient_style: 'tech_grid',
    default_badge: 'தொழில்நுட்பம் & வணிகம்',
    headline_font_size: 62,
    scene_title_font_size: 48,
    supporting_font_size: 34,
    subtitle_font_size: 44,
    badge_font_size: 26,
    is_broadcast_v2: true,
  },
  {
    id: 'ismanews_sports',
    name: 'IsmaNEWS Sports',
    description: 'High-energy sports broadcast frame in navy & red.',
    primary_color: '#081225',
    secondary_color: '#111C38',
    accent_color: '#F01832',
    text_color: '#F8FAFC',
    muted_color: '#E2E8F0',
    badge_text_color: '#FFFFFF',
    subtitle_bg_color: '#081225',
    gradient_style: 'diagonal',
    default_badge: 'விளையாட்டு',
    headline_font_size: 64,
    scene_title_font_size: 50,
    supporting_font_size: 34,
    subtitle_font_size: 44,
    badge_font_size: 26,
    is_broadcast_v2: true,
  },
];

const DEFAULT_BRAND_NAME = 'ISMA TAMIL NEWS';

const DEFAULT_CLOSING_CTA: Record<LanguageCode, string> = {
  en: 'Follow for daily news updates',
  ta: 'தினசரி செய்தி புதுப்பிப்புகளுக்கு பின்தொடரவும்',
  hi: 'दैनिक समाचार अपडेट के लिए फ़ॉलो करें',
};

const BADGE_DEFAULT_BY_LANG: Record<LanguageCode, string> = {
  en: 'VERIFIED UPDATE',
  ta: 'சரிபார்க்கப்பட்ட செய்தி',
  hi: 'सत्यापित समाचार',
};

const BREAKING_BADGE_BY_LANG: Record<LanguageCode, string> = {
  en: 'BREAKING NEWS',
  ta: 'முக்கிய செய்தி',
  hi: 'ब्रेकिंग न्यूज़',
};

const CATEGORY_BADGES_BY_LANG: Record<string, Record<LanguageCode, string>> = {
  breaking: { en: 'BREAKING NEWS', ta: 'முக்கிய செய்தி', hi: 'ब्रेकिंग न्यूज़' },
  news: { en: 'NEWS UPDATE', ta: 'செய்தி புதுப்பிப்பு', hi: 'समाचार अपडेट' },
  daily_recap: { en: 'DAILY RECAP', ta: 'இன்றைய முக்கிய செய்திகள்', hi: 'दैनिक समाचार सार' },
  general: { en: 'TOP STORY', ta: 'முதன்மைச் செய்தி', hi: 'प्रमुख खबर' },
  technology: { en: 'TECH UPDATE', ta: 'தொழில்நுட்பம்', hi: 'टेक अपडेट' },
  tech: { en: 'TECH UPDATE', ta: 'தொழில்நுட்பம்', hi: 'टेक अपडेट' },
  ai: { en: 'AI & TECH', ta: 'செயற்கை நுண்ணறிவு', hi: 'एआई और टेक' },
  science: { en: 'SCIENCE', ta: 'அறிவியல்', hi: 'विज्ञान' },
  business: { en: 'BUSINESS', ta: 'வணிகம்', hi: 'व्यापार' },
  finance: { en: 'FINANCE', ta: 'நிதிச் செய்திகள்', hi: 'वित्त समाचार' },
  economy: { en: 'ECONOMY', ta: 'பொருளாதாரம்', hi: 'अर्थव्यवस्था' },
  markets: { en: 'MARKETS', ta: 'பங்குச் சந்தை', hi: 'बाज़ार' },
  politics: { en: 'POLITICS', ta: 'அரசியல்', hi: 'राजनीति' },
  world: { en: 'WORLD NEWS', ta: 'உலக செய்திகள்', hi: 'विश्व समाचार' },
  international: { en: 'WORLD NEWS', ta: 'உலக செய்திகள்', hi: 'विश्व समाचार' },
  india: { en: 'INDIA NEWS', ta: 'இந்தியச் செய்திகள்', hi: 'भारत समाचार' },
  national: { en: 'NATIONAL', ta: 'தேசியச் செய்திகள்', hi: 'राष्ट्रीय' },
  tamil_nadu: { en: 'TAMIL NADU', ta: 'தமிழ்நாடு', hi: 'तमिलनाडु' },
  regional: { en: 'REGIONAL', ta: 'மாநிலச் செய்திகள்', hi: 'क्षेत्रीय' },
  sports: { en: 'SPORTS', ta: 'விளையாட்டு', hi: 'खेल' },
  entertainment: { en: 'ENTERTAINMENT', ta: 'பொழுதுபோக்கு', hi: 'मनोरंजन' },
  health: { en: 'HEALTH', ta: 'சுகாதாரம்', hi: 'स्वास्थ्य' },
  education: { en: 'EDUCATION', ta: 'கல்வி', hi: 'शिक्षा' },
  weather: { en: 'WEATHER', ta: 'வானிலை', hi: 'मौसम' },
  environment: { en: 'CLIMATE', ta: 'சுற்றுச்சூழல்', hi: 'पर्यावरण' },
  crime: { en: 'CRIME', ta: 'குற்றச் செய்தி', hi: 'अपराध' },
  auto: { en: 'AUTO', ta: 'ஆட்டோமொபைல்', hi: 'ऑटो' },
  lifestyle: { en: 'LIFESTYLE', ta: 'வாழ்க்கை முறை', hi: 'लाइफस्टाइल' },
};

function localizeCategoryBadge(category: string | undefined, language: LanguageCode, templateId: string): string {
  const raw = (category || '').trim();
  const key = raw.toLowerCase().replace(/-/g, '_').replace(/&/g, '').replace(/\s+/g, '_');
  if (templateId === 'breaking_news' && (!key || key === 'news' || key === 'general' || key === 'daily_recap' || key === 'top_story')) {
    return BREAKING_BADGE_BY_LANG[language];
  }
  if (CATEGORY_BADGES_BY_LANG[key]) {
    return CATEGORY_BADGES_BY_LANG[key][language];
  }
  for (const [dictKey, labels] of Object.entries(CATEGORY_BADGES_BY_LANG)) {
    if (dictKey.length >= 4 && key.includes(dictKey)) {
      return labels[language];
    }
  }
  if (raw) {
    if (language === 'en') return raw.replace(/_/g, ' ').toUpperCase();
    // Never show raw English category slugs inside Tamil or Hindi Reels
    if (/[^\x00-\x7F]/.test(raw)) return raw.replace(/_/g, ' ');
  }
  if (templateId === 'breaking_news') return BREAKING_BADGE_BY_LANG[language];
  if (templateId === 'tamil_news' && language === 'ta') return 'தமிழ் செய்தி';
  return BADGE_DEFAULT_BY_LANG[language];
}

const SOURCE_LABEL_BY_LANG: Record<LanguageCode, string> = {
  en: 'SOURCE',
  ta: 'ஆதாரம்',
  hi: 'स्रोत',
};

const PIPELINE_STEPS: { status: VideoProject['status']; label: string }[] = [
  { status: 'queued', label: 'Queued' },
  { status: 'preparing_assets', label: 'Preparing scenes' },
  { status: 'generating_voice', label: 'Generating narration' },
  { status: 'generating_subtitles', label: 'Generating subtitles' },
  { status: 'rendering', label: 'Rendering video' },
  { status: 'validating', label: 'Validating MP4' },
  { status: 'uploading', label: 'Uploading to Cloudinary' },
  { status: 'completed', label: 'Completed' },
];

const ACTIVE_RENDER_STATUSES = new Set<string>([
  'preparing_assets',
  'generating_voice',
  'generating_subtitles',
  'rendering',
  'validating',
  'uploading',
]);

export function VideoStudioPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const {
    workspaces,
    activeWorkspaceId,
    videoProjects,
    articles,
    brandKit,
    backendConnected,
    isDemoMode,
    upsertVideoProject,
    syncWorkspaceFromApi,
    setDefaultAutomationVoice,
  } = useAppStore();
  const activeWorkspace = workspaces.find((w) => w.id === activeWorkspaceId) ?? workspaces[0];
  const canSetDefaultAutomationVoice =
    !activeWorkspace || activeWorkspace.role === 'owner' || activeWorkspace.role === 'admin' || isDemoMode;

  const requestedProjectId = searchParams.get('projectId') || '';
  const requestedArticleId = searchParams.get('articleId') || '';
  const requestedLang = (searchParams.get('lang') as LanguageCode | null) || null;

  const [selectedProjectId, setSelectedProjectId] = useState<string>(
    requestedProjectId || videoProjects[0]?.id || ''
  );
  const [templates, setTemplates] = useState<VideoBroadcastTemplate[]>(FALLBACK_TEMPLATES);
  const [voices, setVoices] = useState<VoiceOption[]>(FALLBACK_VOICES);
  const [scenes, setScenes] = useState<VideoScene[]>([]);
  const [narrationScript, setNarrationScript] = useState('');
  const [language, setLanguage] = useState<LanguageCode>(requestedLang || 'en');
  const [selectedVoiceId, setSelectedVoiceId] = useState('');
  const [templateId, setTemplateId] = useState<string>('modern_news');
  const [design, setDesign] = useState<VideoDesignSettings>({});
  const [dryRun, setDryRun] = useState(true);
  const [activeSceneIndex, setActiveSceneIndex] = useState(0);
  const [previewMode, setPreviewMode] = useState<'opening' | 'headline' | 'scene' | 'closing' | 'video'>('scene');
  const [activeTab, setActiveTab] = useState<'design' | 'script' | 'audio'>('design');
  const [isPlayingPreview, setIsPlayingPreview] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [newArticleId, setNewArticleId] = useState(requestedArticleId || '');
  const [newLang, setNewLang] = useState<LanguageCode>(requestedLang || 'en');
  const [uploadLicense, setUploadLicense] = useState('Licensed / Owned');
  const [uploadCredit, setUploadCredit] = useState('');

  const pollTimerRef = useRef<number | null>(null);
  const lastFetchedMediaForRef = useRef<string | null>(null);

  const project = useMemo(
    () => videoProjects.find((p) => p.id === selectedProjectId) ?? videoProjects[0],
    [videoProjects, selectedProjectId]
  );

  const approvedArticles = useMemo(
    () => articles.filter((a) => a.editorialStatus === 'approved'),
    [articles]
  );

  const activeTemplate = useMemo(
    () => templates.find((t) => t.id === templateId) ?? templates[1] ?? FALLBACK_TEMPLATES[1],
    [templates, templateId]
  );

  // Sync URL query param -> selected project
  useEffect(() => {
    if (requestedProjectId) {
      setSelectedProjectId(requestedProjectId);
      if (!isDemoMode && backendConnected && !videoProjects.some((p) => p.id === requestedProjectId)) {
        void newspilotApi.videos
          .detail(requestedProjectId)
          .then((resp) => {
            upsertVideoProject(mapApiVideoProject(resp.data as Record<string, unknown>));
          })
          .catch((err) => {
            toast.error(extractApiError(err, 'Could not load requested video project.').message);
          });
      }
    } else if (!selectedProjectId && videoProjects[0]?.id) {
      setSelectedProjectId(videoProjects[0].id);
    }
  }, [requestedProjectId, backendConnected, isDemoMode, upsertVideoProject, videoProjects, selectedProjectId]);

  // Load real broadcast video templates + voices from Django
  useEffect(() => {
    if (isDemoMode || !backendConnected) {
      setVoices(FALLBACK_VOICES);
      setTemplates(FALLBACK_TEMPLATES);
      return;
    }
    let cancelled = false;
    void newspilotApi.videos
      .templates()
      .then((resp) => {
        if (cancelled) return;
        const list = unwrapList<VideoBroadcastTemplate>(resp.data);
        if (list.length > 0) setTemplates(list);
      })
      .catch(() => {
        if (!cancelled) setTemplates(FALLBACK_TEMPLATES);
      });
    void newspilotApi.videos
      .voices()
      .then((resp) => {
        if (cancelled) return;
        const list = unwrapList<Record<string, unknown>>(resp.data).map((v) => ({
          id: String(v.id || ''),
          name: String(v.name || v.voice_id || 'Voice'),
          provider: String(v.provider || 'edge_tts'),
          language: String(v.language || 'en') as LanguageCode,
          voice_id: String(v.voice_id || ''),
          gender: v.gender ? String(v.gender) : undefined,
        }));
        if (list.length > 0) setVoices(list);
      })
      .catch(() => {
        if (!cancelled) setVoices(FALLBACK_VOICES);
      });
    return () => {
      cancelled = true;
    };
  }, [backendConnected, isDemoMode]);

  // Sync active project state into editable form controls
  useEffect(() => {
    if (!project) {
      setScenes([]);
      setNarrationScript('');
      return;
    }
    setScenes(project.scenes ?? []);
    setNarrationScript(
      project.narrationScript ||
        (project.scenes ?? []).map((s) => s.narrationText).filter(Boolean).join(' ')
    );
    setLanguage(project.language || 'en');
    setSelectedVoiceId(project.voiceConfigId || '');
    setTemplateId(project.templateId || (project.language === 'ta' ? 'tamil_news' : 'modern_news'));
    setDesign(project.designSettings || {});
    setPreviewMode(project.outputMediaUrl ? 'video' : 'scene');
    setActiveSceneIndex((prev) => (prev < (project.scenes?.length || 0) ? prev : 0));
  }, [
    project?.id,
    project?.language,
    project?.voiceConfigId,
    project?.voiceId,
    project?.narrationScript,
    project?.scenes,
    project?.templateId,
    project?.designSettings,
    project?.outputMediaUrl,
  ]);

  // Remap fallback edge-* IDs to real persisted VoiceConfiguration UUIDs once voices load,
  // and default to workspace automation voice when project has no saved voiceConfigId.
  useEffect(() => {
    if (voices.length === 0) return;
    if (selectedVoiceId && selectedVoiceId.startsWith('edge-')) {
      const fallback = FALLBACK_VOICES.find((v) => v.id === selectedVoiceId);
      const realMatch = fallback
        ? voices.find((v) => v.voice_id === fallback.voice_id && !v.id.startsWith('edge-'))
        : undefined;
      if (realMatch) {
        setSelectedVoiceId(realMatch.id);
        return;
      }
    }
    if (!selectedVoiceId) {
      const projectVoiceMatch = project?.voiceId
        ? voices.find((v) => v.voice_id === project.voiceId)
        : undefined;
      const match =
        projectVoiceMatch ??
        pickPreferredVoiceForLanguage(voices, language, activeWorkspace?.defaultAutomationVoiceId);
      if (match) setSelectedVoiceId(match.id);
    }
  }, [language, voices, selectedVoiceId, project?.voiceId, activeWorkspace?.defaultAutomationVoiceId]);

  // Cycle broadcast sequence (Headline -> News scenes -> Outro; Opening only when intro_enabled)
  useEffect(() => {
    if (!isPlayingPreview) return;
    const seqEnabled = design.broadcast_sequence_enabled ?? templateId.startsWith('ismanews_');
    const introEnabled = Boolean(seqEnabled && design.intro_enabled);
    const outroEnabled = design.outro_enabled ?? design.include_closing_card ?? true;
    const introMs = Math.round((design.intro_duration_seconds ?? 2.0) * 1000);
    const headlineMs = 2600;
    const outroMs = Math.round((design.outro_duration_seconds ?? 2.0) * 1000);

    let stepDelay = 3200;
    if (previewMode === 'opening') stepDelay = Math.max(1200, introMs);
    else if (previewMode === 'headline') stepDelay = headlineMs;
    else if (previewMode === 'closing') stepDelay = Math.max(1400, outroMs);

    const timer = window.setTimeout(() => {
      if (previewMode === 'opening') {
        setPreviewMode('headline');
      } else if (previewMode === 'headline') {
        setActiveSceneIndex(0);
        setPreviewMode(scenes.length > 0 ? 'scene' : outroEnabled ? 'closing' : 'headline');
      } else if (previewMode === 'scene') {
        if (activeSceneIndex + 1 < scenes.length) {
          setActiveSceneIndex(activeSceneIndex + 1);
        } else if (outroEnabled) {
          setPreviewMode('closing');
        } else if (seqEnabled) {
          setActiveSceneIndex(0);
          setPreviewMode(introEnabled ? 'opening' : 'headline');
        } else {
          setActiveSceneIndex(0);
        }
      } else {
        setIsPlayingPreview(false);
        setActiveSceneIndex(0);
        setPreviewMode(seqEnabled ? (introEnabled ? 'opening' : 'headline') : 'scene');
      }
    }, stepDelay);
    return () => window.clearTimeout(timer);
  }, [
    isPlayingPreview,
    previewMode,
    activeSceneIndex,
    scenes.length,
    templateId,
    design.broadcast_sequence_enabled,
    design.intro_enabled,
    design.outro_enabled,
    design.include_closing_card,
    design.intro_duration_seconds,
    design.outro_duration_seconds,
  ]);

  const refreshMediaAndDrafts = useCallback(async () => {
    if (isDemoMode || !backendConnected) return;
    try {
      const [mediaRes, draftRes] = await Promise.allSettled([
        newspilotApi.media.list(),
        newspilotApi.publishing.drafts(),
      ]);
      useAppStore.setState((state) => ({
        mediaAssets:
          mediaRes.status === 'fulfilled'
            ? unwrapList<Record<string, unknown>>(mediaRes.value.data).map(mapApiMediaAsset)
            : state.mediaAssets,
        contentDrafts:
          draftRes.status === 'fulfilled'
            ? unwrapList<Record<string, unknown>>(draftRes.value.data).map(mapApiDraft)
            : state.contentDrafts,
      }));
    } catch {
      // Non-fatal secondary refresh
    }
  }, [backendConnected, isDemoMode]);

  const pollStatus = useCallback(async (projectId: string) => {
    if (isDemoMode || !backendConnected) return;
    try {
      const resp = await newspilotApi.videos.status(projectId);
      const data = resp.data as Record<string, unknown>;
      const rawJob = data.active_job && typeof data.active_job === 'object' ? (data.active_job as Record<string, unknown>) : null;
      const current = useAppStore.getState().videoProjects.find((p) => p.id === projectId);
      if (!current) return;

      const nextStatus = (data.status as VideoProject['status']) || current.status;
      const nextProgress = Number(data.progress_percent ?? current.progressPercent ?? 0);
      const nextUrl = data.output_media_url ? String(data.output_media_url) : current.outputMediaUrl;

      upsertVideoProject({
        ...current,
        status: nextStatus,
        progressPercent: nextProgress,
        errorMessage: data.error_message ? String(data.error_message) : undefined,
        outputMediaUrl: nextUrl || undefined,
        actualDurationSeconds:
          data.actual_duration_seconds != null ? Number(data.actual_duration_seconds) : current.actualDurationSeconds,
        subtitlesSrt: typeof data.subtitles_srt === 'string' ? data.subtitles_srt : current.subtitlesSrt,
        ffprobeReport:
          data.ffprobe_report && typeof data.ffprobe_report === 'object'
            ? (data.ffprobe_report as Record<string, unknown>)
            : current.ffprobeReport,
        imageDiagnostics: Array.isArray(data.image_diagnostics)
          ? (data.image_diagnostics as VideoProject['imageDiagnostics'])
          : current.imageDiagnostics,
        articleImageStatus: Array.isArray(data.article_image_status)
          ? (data.article_image_status as VideoProject['articleImageStatus'])
          : current.articleImageStatus,
        requiresRerender:
          data.requires_rerender != null ? Boolean(data.requires_rerender) : current.requiresRerender,
        rerenderReason:
          typeof data.rerender_reason === 'string' ? data.rerender_reason : current.rerenderReason,
        imageChangedAt:
          typeof data.image_changed_at === 'string' ? data.image_changed_at : current.imageChangedAt,
        textOnlyApproved:
          data.text_only_approved != null ? Boolean(data.text_only_approved) : current.textOnlyApproved,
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
          : current.activeJob,
      });

      if (nextStatus === 'completed' && nextUrl && lastFetchedMediaForRef.current !== projectId) {
        lastFetchedMediaForRef.current = projectId;
        setPreviewMode('video');
        toast.success('Broadcast Reel rendered and registered in Media Library.');
        void refreshMediaAndDrafts();
      }
    } catch {
      // Avoid toast spam during background polling
    }
  }, [backendConnected, isDemoMode, refreshMediaAndDrafts, upsertVideoProject]);

  const shouldPoll = Boolean(
    !isDemoMode &&
      backendConnected &&
      project &&
      ((project.activeJob && (project.activeJob.status === 'queued' || project.activeJob.status === 'leased')) ||
        ACTIVE_RENDER_STATUSES.has(project.status))
  );

  useEffect(() => {
    if (pollTimerRef.current) {
      window.clearInterval(pollTimerRef.current);
      pollTimerRef.current = null;
    }
    if (!shouldPoll || !project?.id) return;
    pollTimerRef.current = window.setInterval(() => {
      void pollStatus(project.id);
    }, 3000);
    return () => {
      if (pollTimerRef.current) {
        window.clearInterval(pollTimerRef.current);
        pollTimerRef.current = null;
      }
    };
  }, [shouldPoll, project?.id, pollStatus]);

  const handleApplyTemplate = (tpl: VideoBroadcastTemplate) => {
    setTemplateId(tpl.id);
    setDesign((prev) => ({
      ...prev,
      primary_color: tpl.primary_color,
      secondary_color: tpl.secondary_color,
      accent_color: tpl.accent_color,
      headline_font_size: tpl.headline_font_size,
      scene_title_font_size: tpl.scene_title_font_size,
      supporting_font_size: tpl.supporting_font_size,
      subtitle_font_size: tpl.subtitle_font_size,
      badge_font_size: tpl.badge_font_size,
    }));
  };

  const handleCreateFromArticle = async () => {
    if (!newArticleId) {
      toast.error('Select an approved article first.');
      return;
    }
    if (isDemoMode) {
      toast.info('Sign in to Django to generate a persisted Reel project.');
      return;
    }
    setBusy('create');
    try {
      const resp = await newspilotApi.videos.generate({
        article_ids: [newArticleId],
        language: newLang,
        template_id: newLang === 'ta' ? 'tamil_news' : 'modern_news',
        video_type: 'single',
        target_duration_seconds: 30,
      });
      const raw = resp.data as Record<string, unknown>;
      const created = mapApiVideoProject(raw);
      upsertVideoProject(created);
      setSelectedProjectId(created.id);
      setSearchParams({ projectId: created.id, articleId: newArticleId, lang: newLang });
      if (typeof raw.script_notice === 'string' && raw.script_notice) {
        toast.info(raw.script_notice);
      } else {
        toast.success('Created new broadcast Reel project.');
      }
    } catch (err) {
      toast.error(extractApiError(err, 'Failed to create Reel project.').message);
    } finally {
      setBusy(null);
    }
  };

  const resolveSelectedVoiceOption = (): VoiceOption | undefined => {
    if (!selectedVoiceId) return undefined;
    const direct = voices.find((v) => v.id === selectedVoiceId);
    if (direct) return direct;
    const fallback = FALLBACK_VOICES.find((v) => v.id === selectedVoiceId);
    if (fallback) {
      return voices.find((v) => v.voice_id === fallback.voice_id) ?? fallback;
    }
    return voices.find((v) => v.voice_id === selectedVoiceId);
  };

  const handleSetAsDefaultAutomationVoice = async () => {
    if (!activeWorkspace) return;
    const chosen = resolveSelectedVoiceOption();
    if (!chosen?.voice_id) {
      toast.error('Select a voice first.');
      return;
    }
    if (isDemoMode || !backendConnected) {
      setDefaultAutomationVoice(chosen.voice_id);
      toast.success(`Default automation voice set to ${chosen.name} (demo mode).`);
      return;
    }
    setBusy('default-voice');
    try {
      const resp = await newspilotApi.workspaces.setDefaultAutomationVoice(activeWorkspace.id, chosen.voice_id);
      if (resp.data && typeof resp.data === 'object' && 'id' in (resp.data as Record<string, unknown>)) {
        syncWorkspaceFromApi(resp.data as Record<string, unknown>);
      }
      toast.success(`Default automation voice saved: ${chosen.name}. Applies to future automated Reels only.`);
    } catch (err) {
      toast.error(extractApiError(err, 'Failed to update default automation voice.').message);
    } finally {
      setBusy(null);
    }
  };

  const handleSaveProjectSettings = async () => {
    if (!project) return;
    if (isDemoMode) {
      toast.message('Design settings previewed in Demo Mode.');
      return;
    }
    setBusy('project');
    try {
      const payload: Record<string, unknown> = {
        language,
        narration_script: narrationScript,
        template_id: templateId,
        design_settings: design,
      };
      const chosenVoice = resolveSelectedVoiceOption();
      if (chosenVoice && !chosenVoice.id.startsWith('edge-')) {
        payload.voice_config = chosenVoice.id;
      }
      const resp = await newspilotApi.videos.update(project.id, payload);
      const saved = mapApiVideoProject(resp.data as Record<string, unknown>);
      upsertVideoProject(saved);
      if (saved.voiceConfigId) {
        setSelectedVoiceId(saved.voiceConfigId);
      }
      toast.success('Broadcast template, design settings, and script saved.');
    } catch (err) {
      toast.error(extractApiError(err, 'Failed to save design settings.').message);
    } finally {
      setBusy(null);
    }
  };

  const handleSaveScene = async (scene: VideoScene) => {
    if (!project) return;
    if (isDemoMode) {
      toast.message('Scene edited in Demo Mode.');
      return;
    }
    setBusy(`scene-${scene.id}`);
    try {
      await newspilotApi.videos.updateScene(scene.id, {
        headline: scene.headline,
        on_screen_text: scene.onScreenText,
        narration_text: scene.narrationText,
        duration_seconds: scene.durationSeconds,
        source_credit: scene.sourceCredit,
      });
      upsertVideoProject({ ...project, scenes });
      toast.success(`Scene ${scene.order} saved.`);
    } catch (err) {
      toast.error(extractApiError(err, 'Failed to save scene.').message);
    } finally {
      setBusy(null);
    }
  };

  const handleAddScene = async () => {
    if (!project) return;
    if (isDemoMode) {
      toast.info('Adding scenes requires signing in to Django.');
      return;
    }
    setBusy('add-scene');
    try {
      const nextOrder = scenes.length + 1;
      await newspilotApi.videos.createScene({
        project: project.id,
        order_index: nextOrder,
        headline: `Scene ${nextOrder}`,
        on_screen_text: 'Add key verified detail',
        narration_text: 'Enter narration text for this scene.',
        duration_seconds: 5,
        source_credit: scenes[0]?.sourceCredit || brandKit.brandName,
      });
      const detail = await newspilotApi.videos.detail(project.id);
      upsertVideoProject(mapApiVideoProject(detail.data as Record<string, unknown>));
      setActiveSceneIndex(nextOrder - 1);
      toast.success(`Added Scene ${nextOrder}.`);
    } catch (err) {
      toast.error(extractApiError(err, 'Failed to add scene.').message);
    } finally {
      setBusy(null);
    }
  };

  const handleDeleteScene = async (sceneId: string) => {
    if (!project || scenes.length <= 1) {
      toast.error('A Reel needs at least one scene.');
      return;
    }
    if (isDemoMode) return;
    setBusy(`del-${sceneId}`);
    try {
      await newspilotApi.videos.deleteScene(sceneId);
      const detail = await newspilotApi.videos.detail(project.id);
      upsertVideoProject(mapApiVideoProject(detail.data as Record<string, unknown>));
      toast.success('Scene deleted.');
    } catch (err) {
      toast.error(extractApiError(err, 'Failed to delete scene.').message);
    } finally {
      setBusy(null);
    }
  };

  const handleGenerateDraftSubtitles = async () => {
    if (!project || isDemoMode) return;
    setBusy('subtitles');
    try {
      const resp = await newspilotApi.videos.generateSubtitles(project.id);
      const srt = String((resp.data as Record<string, unknown>).subtitles_srt || '');
      upsertVideoProject({ ...project, subtitlesSrt: srt });
      toast.success('Updated draft SRT subtitle preview.');
    } catch (err) {
      toast.error(extractApiError(err, 'Failed to generate subtitle draft.').message);
    } finally {
      setBusy(null);
    }
  };

  const handleQueueRender = async (isRetry = false) => {
    if (!project) return;
    if (isDemoMode) {
      toast.info('MP4 rendering requires signing in to Django with the FFmpeg worker.');
      return;
    }
    setBusy('render');
    try {
      // Auto-persist latest design settings right before queueing render so MP4 matches preview
      const chosenVoice = resolveSelectedVoiceOption();
      const updateResp = await newspilotApi.videos.update(project.id, {
        language,
        narration_script: narrationScript,
        template_id: templateId,
        design_settings: design,
        ...(chosenVoice && !chosenVoice.id.startsWith('edge-') ? { voice_config: chosenVoice.id } : {}),
      });
      const updatedProj = mapApiVideoProject(updateResp.data as Record<string, unknown>);

      const resp = isRetry
        ? await newspilotApi.videos.retry(project.id, { dry_run: dryRun })
        : await newspilotApi.videos.render(project.id, { dry_run: dryRun });
      const data = resp.data as Record<string, unknown>;
      const rawJob = data.job && typeof data.job === 'object' ? (data.job as Record<string, unknown>) : null;
      lastFetchedMediaForRef.current = null;
      upsertVideoProject({
        ...updatedProj,
        templateId,
        designSettings: design,
        language,
        narrationScript,
        status: (data.project_status as VideoProject['status']) || 'queued',
        progressPercent: Number(data.progress_percent ?? 0),
        errorMessage: undefined,
        activeJob: rawJob
          ? {
              id: String(rawJob.id || data.job_id || ''),
              status: (rawJob.status as NonNullable<VideoProject['activeJob']>['status']) || 'queued',
              attempts: Number(rawJob.attempts || 0),
              maxAttempts: Number(rawJob.max_attempts || 3),
              dryRun: Boolean(rawJob.dry_run ?? dryRun),
              schedule: false,
            }
          : {
              id: String(data.job_id || ''),
              status: 'queued',
              attempts: 0,
              maxAttempts: 3,
              dryRun,
              schedule: false,
            },
      });
      toast.success(`Saved design & queued render job (${String(data.job_id || '').slice(0, 8)}).`);
      void pollStatus(project.id);
    } catch (err) {
      toast.error(extractApiError(err, 'Failed to queue render job.').message);
    } finally {
      setBusy(null);
    }
  };

  const updateLocalScene = (id: string, patch: Partial<VideoScene>) => {
    setScenes((prev) => prev.map((s) => (s.id === id ? { ...s, ...patch } : s)));
  };

  const updateDesign = (patch: Partial<VideoDesignSettings>) => {
    setDesign((prev) => ({ ...prev, ...patch }));
  };

  const handleUploadImage = async (file: File | null | undefined, target: 'scene' | 'background' | 'logo', sceneId?: string) => {
    if (!file || !project) return;
    if (isDemoMode) {
      toast.info('Manual image uploads require signing in to Django with Cloudinary configured.');
      return;
    }
    const allowedTypes = ['image/png', 'image/jpeg', 'image/webp'];
    if (!allowedTypes.includes(file.type)) {
      toast.error('Upload a PNG, JPEG, or WebP image file.');
      return;
    }
    if (file.size > 15 * 1024 * 1024) {
      toast.error('Image exceeds the 15 MB limit.');
      return;
    }
    const key = target === 'scene' ? `upload-scene-${sceneId}` : `upload-${target}`;
    setBusy(key);
    try {
      const formData = new FormData();
      formData.append('file', file);
      formData.append('target', target);
      if (target === 'scene' && sceneId) {
        formData.append('scene_id', sceneId);
        const targetScene = scenes.find((s) => s.id === sceneId);
        if (targetScene?.sourceArticleId) {
          formData.append('article_id', targetScene.sourceArticleId);
        }
      }
      formData.append('license_name', uploadLicense.trim());
      formData.append('attribution_text', uploadCredit.trim());
      const resp = await newspilotApi.videos.uploadImage(project.id, formData);
      const data = resp.data as Record<string, unknown>;
      const uploadedUrl = String(data.url || '');
      if (data.project && typeof data.project === 'object') {
        const updatedProj = mapApiVideoProject(data.project as Record<string, unknown>);
        upsertVideoProject(updatedProj);
        setDesign(updatedProj.designSettings || {});
      } else if (uploadedUrl) {
        if (target === 'logo') updateDesign({ brand_logo_url: uploadedUrl });
        else if (target === 'background') updateDesign({ background_image_url: uploadedUrl });
        else if (target === 'scene' && sceneId) {
          updateDesign({
            scene_image_overrides: { ...(design.scene_image_overrides || {}), [sceneId]: uploadedUrl },
          });
        }
      }
      toast.success(
        target === 'logo'
          ? 'Channel logo uploaded and saved.'
          : target === 'scene'
          ? 'Scene photo uploaded and linked.'
          : 'Default Reel background photo uploaded and saved.'
      );
      void refreshMediaAndDrafts();
    } catch (err) {
      toast.error(extractApiError(err, 'Image upload failed.').message);
    } finally {
      setBusy(null);
    }
  };

  const handleRefreshArticleImages = async () => {
    if (!project || isDemoMode) return;
    setBusy('refresh-images');
    try {
      const resp = await newspilotApi.videos.refreshImages(project.id);
      const data = resp.data as Record<string, unknown>;
      const updatedCount = Number(data.updated_count || 0);
      if (data.project && typeof data.project === 'object') {
        upsertVideoProject(mapApiVideoProject(data.project as Record<string, unknown>));
      }
      if (updatedCount > 0) {
        toast.success(`Fetched ${updatedCount} verified article photo${updatedCount === 1 ? '' : 's'}.`);
      } else {
        const resList = Array.isArray(data.results) ? (data.results as Array<{ status?: string }>) : [];
        const hasRestricted = resList.some((r) => r.status === 'restricted');
        toast.info(
          hasRestricted
            ? 'Linked aggregator URLs restrict publisher metadata. Upload a licensed photo manually.'
            : 'No additional photos were found on the linked article pages.'
        );
      }
    } catch (err) {
      toast.error(extractApiError(err, 'Could not fetch article Open Graph photos.').message);
    } finally {
      setBusy(null);
    }
  };

  // Resolved effective preview colors/typography (mirrors workers/video_templates.py)
  const effPrimary = design.primary_color || activeTemplate.primary_color;
  const effSecondary = design.secondary_color || activeTemplate.secondary_color;
  const effAccent = design.accent_color || activeTemplate.accent_color;
  const effText = design.text_color || activeTemplate.text_color;
  const effMuted = design.muted_color || activeTemplate.muted_color;
  const normalizedBkName =
    brandKit.brandName && !['my newsroom', 'newspilot ai', 'isma news'].includes(brandKit.brandName.trim().toLowerCase())
      ? brandKit.brandName.trim()
      : '';
  const effBrandName = (design.brand_name ?? '').trim() || normalizedBkName || DEFAULT_BRAND_NAME;
  const brandWords = effBrandName.split(/\s+/).filter(Boolean);
  const brandMonogram =
    (brandWords.length >= 3 ? brandWords.slice(0, 3) : brandWords.slice(0, 2))
      .map((p) => p[0])
      .join('')
      .toUpperCase() || 'ITN';
  const effHandle = (design.instagram_handle || brandKit.instagramUsername || '').replace(/^@?/, (m) =>
    m || design.instagram_handle || brandKit.instagramUsername ? '@' : ''
  );
  const effLogoUrl = design.brand_logo_url || brandKit.logoUrl || '';
  const effSubPos = design.subtitle_position || 'middle_safe';
  const effHeadlinePx = design.headline_font_size ?? activeTemplate.headline_font_size;
  const effSubPx = design.subtitle_font_size ?? activeTemplate.subtitle_font_size;
  const effCtaText = design.closing_cta_text || DEFAULT_CLOSING_CTA[language];
  const effHighlight = design.subtitle_highlight_enabled ?? true;
  const availableImages = project?.availableArticleImages || [];
  const activeScene = scenes[activeSceneIndex] ?? scenes[0];
  const linkedArticleCategory = useMemo(() => {
    if (activeScene?.sourceArticleCategory) return activeScene.sourceArticleCategory;
    const firstId = activeScene?.sourceArticleId || project?.sourceArticleIds?.[0];
    return articles.find((a) => a.id === firstId)?.category || project?.videoType || 'news';
  }, [activeScene?.sourceArticleCategory, activeScene?.sourceArticleId, articles, project?.sourceArticleIds, project?.videoType]);
  const effBadgeLabel = localizeCategoryBadge(linkedArticleCategory, language, templateId);
  const activeImgOption = activeScene?.sourceArticleId
    ? availableImages.find((img) => img.article_id === activeScene.sourceArticleId)
    : availableImages.length === 1
      ? availableImages[0]
      : undefined;
  const sceneImageUrl =
    (activeScene && design.scene_image_overrides?.[activeScene.id]) ||
    activeScene?.sourceArticleImageUrl ||
    activeImgOption?.url ||
    (!activeScene?.sourceArticleId && availableImages.length === 0 ? design.background_image_url : '') ||
    '';
  const activePhotoCredit =
    (activeScene && design.scene_image_overrides?.[activeScene.id] && uploadCredit) ||
    activeScene?.sourceArticlePublisher ||
    activeImgOption?.publisher ||
    activeScene?.sourceCredit ||
    '';
  const articleImgStatus = project?.articleImageStatus || [];
  const imageDiags = project?.imageDiagnostics || [];
  const needsPhotoOrRightsApproval = useMemo(() => {
    const missingArticle = articleImgStatus.some(
      (item) =>
        !item.text_only_approved &&
        (!item.has_image ||
          item.diagnostic_status === 'missing' ||
          item.diagnostic_status === 'restricted' ||
          item.rights_status === 'rejected')
    );
    const pendingArticle = articleImgStatus.some(
      (item) =>
        !item.text_only_approved &&
        (item.rights_status === 'rights_pending' || item.diagnostic_status === 'rights_pending')
    );
    const pendingDiag = imageDiags.some((d) => d.rights_status === 'rights_pending' || d.rights_status === 'rejected');
    const missingScenePhoto = scenes.some(
      (sc) =>
        sc.sourceArticleId &&
        !sc.sourceArticleTextOnlyApproved &&
        !design.scene_image_overrides?.[sc.id] &&
        !sc.sourceArticleImageUrl &&
        !availableImages.some((img) => img.article_id === sc.sourceArticleId)
    );
    const anyFailedDiag = imageDiags.some(
      (d) =>
        !d.rendered &&
        d.status !== 'downloaded' &&
        d.status !== 'rendered' &&
        d.status !== 'text_only_approved' &&
        d.rights_status !== 'text_only_approved'
    );
    return missingArticle || pendingArticle || pendingDiag || missingScenePhoto || anyFailedDiag;
  }, [articleImgStatus, availableImages, design.scene_image_overrides, imageDiags, scenes]);

  const formatImageDiagnosticBadge = (rawStatus: string, rendered?: boolean): { label: string; tone: string } => {
    const st = (rawStatus || '').toLowerCase();
    if (st === 'text_only_approved') {
      return { label: 'Text-only approved', tone: 'bg-sky-500/15 text-sky-600 dark:text-sky-400' };
    }
    if (st === 'rights_rejected' || st === 'rejected') {
      return { label: 'Rights rejected', tone: 'bg-red-500/15 text-red-600 dark:text-red-400' };
    }
    if (rendered || st === 'rendered' || st === 'downloaded') {
      return { label: 'Image rendered successfully', tone: 'bg-emerald-500/15 text-emerald-600 dark:text-emerald-400' };
    }
    if (st === 'rights_pending') {
      return { label: 'Image rights pending', tone: 'bg-amber-500/15 text-amber-600 dark:text-amber-400' };
    }
    if (st === 'authorized') {
      return { label: 'Rights approved', tone: 'bg-emerald-500/15 text-emerald-600 dark:text-emerald-400' };
    }
    if (st === 'found' || st === 'available') {
      return { label: 'Image found', tone: 'bg-blue-500/15 text-blue-600 dark:text-blue-400' };
    }
    if (
      st === 'download_failed' ||
      st === 'insecure_url' ||
      st === 'fallback_timeout' ||
      st === 'fallback_download_failed' ||
      st === 'fallback_invalid_format' ||
      st === 'fallback_ineligible_url' ||
      st.startsWith('fallback_http_')
    ) {
      return { label: 'Image download failed', tone: 'bg-red-500/15 text-red-600 dark:text-red-400' };
    }
    return { label: 'Image missing', tone: 'bg-amber-500/15 text-amber-600 dark:text-amber-400' };
  };

  const isJobActive = Boolean(
    project?.activeJob && (project.activeJob.status === 'queued' || project.activeJob.status === 'leased')
  );
  const currentStepIndex = project
    ? Math.max(0, PIPELINE_STEPS.findIndex((s) => s.status === project.status))
    : 0;
  const totalSeconds = scenes.reduce((sum, s) => sum + Number(s.durationSeconds || 0), 0);
  const ffprobe = project?.ffprobeReport || {};
  const sortedVoices = useMemo(
    () =>
      [...voices].sort((a, b) => {
        if (a.language === language && b.language !== language) return -1;
        if (b.language === language && a.language !== language) return 1;
        return a.name.localeCompare(b.name);
      }),
    [voices, language]
  );

  // Split sample subtitle phrase to illustrate active-word accent highlight cleanly
  const sampleSubWords = (activeScene?.narrationText || '')
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, language === 'en' ? 6 : 4);
  // Exact 1080x1920 MarginV parity with workers/video_templates.py SUBTITLE_POSITION_MARGIN_V
  const subtitleBottomPx =
    effSubPos === 'upper_safe' ? '26.6%' : effSubPos === 'lower_safe' ? '19.1%' : '23.2%';
  const previewProgressPct = Math.round(((activeSceneIndex + 1) / Math.max(1, scenes.length + 1)) * 100);

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-display text-2xl font-bold tracking-tight">Broadcast Video Studio</h1>
          <p className="text-sm text-slate-500 mt-1">
            Design 1080×1920 vertical 30 FPS H.264/AAC news Reels with 6 broadcast templates, Ken Burns visuals, and safe-area ASS subtitles.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          {project && (
            <>
              <label className="inline-flex items-center gap-2 text-xs text-slate-600 dark:text-slate-300 border border-slate-200 dark:border-[#1E325C] rounded-lg px-3 py-2 bg-white dark:bg-[#0D1B36]">
                <input
                  type="checkbox"
                  checked={dryRun}
                  onChange={(e) => setDryRun(e.target.checked)}
                  className="rounded border-slate-300"
                />
                <span>Dry-run (draft only)</span>
              </label>
              <button
                disabled={!backendConnected || isDemoMode || busy !== null}
                onClick={() => void handleSaveProjectSettings()}
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-200 dark:border-[#1E325C] text-xs font-medium hover:bg-slate-100 dark:hover:bg-[#132548] disabled:opacity-45"
              >
                <Save className="w-3.5 h-3.5" />
                <span>{busy === 'project' ? 'Saving…' : 'Save Design'}</span>
              </button>
              <button
                disabled={!backendConnected || isDemoMode || busy !== null}
                onClick={() => void pollStatus(project.id)}
                title="Refresh render status from Django"
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-200 dark:border-[#1E325C] text-xs hover:bg-slate-100 dark:hover:bg-[#132548] disabled:opacity-45"
              >
                <RefreshCw className="w-3.5 h-3.5" />
                <span>Refresh</span>
              </button>
              {project.status === 'failed' ? (
                <button
                  disabled={!backendConnected || isDemoMode || busy !== null}
                  onClick={() => void handleQueueRender(true)}
                  className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-amber-600 text-white text-xs font-semibold hover:bg-amber-700 disabled:opacity-45"
                >
                  <RotateCcw className="w-4 h-4" />
                  <span>{busy === 'render' ? 'Retrying…' : 'Retry Render'}</span>
                </button>
              ) : (
                <button
                  disabled={!backendConnected || isDemoMode || busy !== null || isJobActive}
                  onClick={() => void handleQueueRender(false)}
                  className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-[#1259E8] text-white text-xs font-semibold disabled:opacity-45 disabled:cursor-not-allowed"
                >
                  {isJobActive || busy === 'render' ? (
                    <Loader2 className="w-4 h-4 animate-spin" />
                  ) : (
                    <Film className="w-4 h-4" />
                  )}
                  <span>
                    {isDemoMode
                      ? 'Render disabled (Demo Mode)'
                      : isJobActive
                      ? `${project.activeJob?.status === 'leased' ? 'Rendering' : 'Queued'} (${project.progressPercent}%)`
                      : 'Render Video'}
                  </span>
                </button>
              )}
            </>
          )}
        </div>
      </div>

      {/* Project Selector & New Reel from Approved Article */}
      <div className="rounded-xl border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] p-4 grid md:grid-cols-12 gap-4 items-end">
        <div className="md:col-span-5">
          <label className="block text-[11px] font-medium text-slate-500 mb-1">Active Reel project</label>
          <select
            value={project?.id || ''}
            onChange={(e) => {
              const id = e.target.value;
              setSelectedProjectId(id);
              setSearchParams(id ? { projectId: id } : {});
            }}
            className="w-full rounded-lg border border-slate-300 dark:border-[#1E325C] bg-white dark:bg-[#081225] px-3 py-2 text-xs"
          >
            {videoProjects.length === 0 ? (
              <option value="">No video projects yet</option>
            ) : (
              videoProjects.map((p) => (
                <option key={p.id} value={p.id}>
                  [{p.language.toUpperCase()}] {p.title} ({p.status})
                </option>
              ))
            )}
          </select>
        </div>

        <div className="md:col-span-4">
          <label className="block text-[11px] font-medium text-slate-500 mb-1">New Reel from approved article</label>
          <select
            value={newArticleId}
            onChange={(e) => setNewArticleId(e.target.value)}
            className="w-full rounded-lg border border-slate-300 dark:border-[#1E325C] bg-white dark:bg-[#081225] px-3 py-2 text-xs"
          >
            <option value="">Select approved article…</option>
            {approvedArticles.map((art) => (
              <option key={art.id} value={art.id}>
                {art.title}
              </option>
            ))}
          </select>
        </div>

        <div className="md:col-span-1">
          <label className="block text-[11px] font-medium text-slate-500 mb-1">Lang</label>
          <select
            value={newLang}
            onChange={(e) => setNewLang(e.target.value as LanguageCode)}
            className="w-full rounded-lg border border-slate-300 dark:border-[#1E325C] bg-white dark:bg-[#081225] px-2 py-2 text-xs"
          >
            <option value="en">EN</option>
            <option value="ta">TA</option>
            <option value="hi">HI</option>
          </select>
        </div>

        <div className="md:col-span-2">
          <button
            disabled={isDemoMode || !newArticleId || busy !== null}
            onClick={() => void handleCreateFromArticle()}
            className="w-full inline-flex items-center justify-center gap-1.5 px-3 py-2 rounded-lg border border-[#1259E8]/40 text-[#1259E8] text-xs font-semibold hover:bg-[#1259E8]/10 disabled:opacity-45"
          >
            <Plus className="w-3.5 h-3.5" />
            <span>{busy === 'create' ? 'Creating…' : 'Create Reel'}</span>
          </button>
        </div>
      </div>

      {!project ? (
        <div className="rounded-xl border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] p-12 text-center space-y-3">
          <Film className="w-9 h-9 mx-auto text-slate-400" />
          <p className="text-sm font-semibold">No video projects yet</p>
          <p className="text-xs text-slate-500 max-w-md mx-auto">
            Approve an article in Editorial Newsroom and click <strong>Generate Reel</strong>, or choose an approved article above to create a 9:16 vertical broadcast Reel.
          </p>
          <Link
            to="/app/news"
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-[#1259E8] text-white text-xs font-semibold"
          >
            <span>Open Editorial Newsroom</span>
          </Link>
        </div>
      ) : (
        <>
          {(project.requiresRerender || Boolean(design.requires_rerender)) && (
            <div className="rounded-xl border border-amber-500/40 bg-amber-500/10 px-4 py-3 flex flex-wrap items-center justify-between gap-3 text-xs text-amber-800 dark:text-amber-200">
              <div className="flex items-start gap-2">
                <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5 text-amber-500" />
                <div>
                  <p className="font-semibold">Re-render required before publishing</p>
                  <p className="text-[11px] opacity-90">
                    {project.rerenderReason ||
                      design.rerender_reason ||
                      'A source article photo or approval changed after the last render. Re-render to sync the updated photo and refresh rights diagnostics.'}
                  </p>
                </div>
              </div>
              {!isDemoMode && (
                <button
                  type="button"
                  disabled={!backendConnected || busy !== null || isJobActive}
                  onClick={() => void handleQueueRender(false)}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-amber-600 text-white text-[11px] font-semibold hover:bg-amber-700 disabled:opacity-45"
                >
                  <RefreshCw className="w-3.5 h-3.5" />
                  <span>Re-render Video</span>
                </button>
              )}
            </div>
          )}

          {/* Real Backend Render Progress & Status Banner */}
          <div className="rounded-xl border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] p-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
              <div className="flex items-center gap-2 font-semibold">
                {project.status === 'completed' ? (
                  <CheckCircle2 className="w-4 h-4 text-emerald-500" />
                ) : project.status === 'failed' ? (
                  <AlertTriangle className="w-4 h-4 text-red-500" />
                ) : isJobActive ? (
                  <Loader2 className="w-4 h-4 text-[#1259E8] animate-spin" />
                ) : (
                  <Film className="w-4 h-4 text-slate-400" />
                )}
                <span>
                  Status: <span className="uppercase">{project.status.replace(/_/g, ' ')}</span>
                </span>
                <span className="font-mono text-[11px] px-2 py-0.5 rounded border border-slate-200 dark:border-[#1E325C] text-slate-500">
                  {activeTemplate.name}
                </span>
                {project.activeJob?.id && (
                  <span className="font-mono text-[11px] text-slate-500">
                    Job {project.activeJob.id.slice(0, 8)} · Attempt {project.activeJob.attempts}/{project.activeJob.maxAttempts}
                  </span>
                )}
              </div>
              <span className="font-mono tabular-nums text-slate-500">
                {project.progressPercent}% · 1080×1920 · {project.fps || 30} FPS · H.264/AAC
              </span>
            </div>

            <div className="w-full h-2 rounded-full bg-slate-100 dark:bg-[#132548] overflow-hidden">
              <div
                className={`h-full transition-all duration-500 ${
                  project.status === 'failed'
                    ? 'bg-red-500'
                    : project.status === 'completed'
                    ? 'bg-emerald-500'
                    : 'bg-[#1259E8]'
                }`}
                style={{ width: `${Math.max(0, Math.min(100, project.progressPercent))}%` }}
              />
            </div>

            <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-8 gap-2 text-[10px]">
              {PIPELINE_STEPS.map((step, idx) => {
                const done = project.status === 'completed' || (project.status !== 'failed' && idx < currentStepIndex && isJobActive);
                const current = project.status === step.status;
                return (
                  <div
                    key={step.status}
                    className={`rounded border px-2 py-1 text-center ${
                      current
                        ? 'border-[#1259E8] bg-[#1259E8]/10 text-[#1259E8] font-semibold'
                        : done
                        ? 'border-emerald-500/30 text-emerald-600 dark:text-emerald-400'
                        : 'border-slate-200 dark:border-[#1E325C] text-slate-500'
                    }`}
                  >
                    {step.label}
                  </div>
                );
              })}
            </div>

            {project.status === 'queued' && project.activeJob?.status === 'queued' && (
              <p className="text-[11px] text-amber-600 dark:text-amber-400">
                Job is queued in Django and waiting for <code>workers/video_worker.py</code> to render the MP4. Polling every 3s.
              </p>
            )}
            {(project.errorMessage || project.activeJob?.lastError) && (
              <div className="rounded-lg border border-red-500/30 bg-red-500/5 p-3 text-xs text-red-600 dark:text-red-400 flex items-start gap-2">
                <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" />
                <span>{project.errorMessage || project.activeJob?.lastError}</span>
              </div>
            )}
          </div>

          <div className="grid lg:grid-cols-12 gap-6 items-start">
            {/* Live 9:16 Broadcast Preview */}
            <div className="lg:col-span-4 rounded-xl border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] p-4 flex flex-col items-center space-y-3">
              {/* Preview mode switcher (4-scene broadcast sequence + rendered MP4) */}
              <div className="w-full flex flex-wrap items-center gap-1 p-1 rounded-lg bg-slate-100 dark:bg-[#081225] border border-slate-200 dark:border-[#1E325C] text-[10px]">
                {design.intro_enabled && (
                  <button
                    onClick={() => setPreviewMode('opening')}
                    className={`flex-1 min-w-[46px] py-1 rounded ${previewMode === 'opening' ? 'bg-white dark:bg-[#132548] font-semibold shadow-sm' : 'text-slate-500'}`}
                  >
                    Open
                  </button>
                )}
                <button
                  onClick={() => setPreviewMode('headline')}
                  className={`flex-1 min-w-[54px] py-1 rounded ${previewMode === 'headline' ? 'bg-white dark:bg-[#132548] font-semibold shadow-sm' : 'text-slate-500'}`}
                >
                  Headline
                </button>
                <button
                  onClick={() => setPreviewMode('scene')}
                  className={`flex-1 min-w-[50px] py-1 rounded ${previewMode === 'scene' ? 'bg-white dark:bg-[#132548] font-semibold shadow-sm' : 'text-slate-500'}`}
                >
                  News {activeSceneIndex + 1}
                </button>
                <button
                  onClick={() => setPreviewMode('closing')}
                  className={`flex-1 min-w-[46px] py-1 rounded ${previewMode === 'closing' ? 'bg-white dark:bg-[#132548] font-semibold shadow-sm' : 'text-slate-500'}`}
                >
                  Outro
                </button>
                {project.outputMediaUrl && (
                  <button
                    onClick={() => setPreviewMode('video')}
                    className={`flex-1 min-w-[44px] py-1 rounded ${previewMode === 'video' ? 'bg-emerald-600 text-white font-semibold' : 'text-slate-500'}`}
                  >
                    MP4
                  </button>
                )}
              </div>

              <div
                className="relative w-full max-w-[300px] aspect-[9/16] rounded-xl overflow-hidden border border-slate-200 dark:border-[#1E325C] select-none"
                style={{
                  background: `linear-gradient(180deg, ${effPrimary} 0%, ${effSecondary} 100%)`,
                }}
              >
                {previewMode === 'video' && project.outputMediaUrl ? (
                  <video src={project.outputMediaUrl} controls className="w-full h-full object-cover" />
                ) : previewMode === 'opening' ? (
                  <div
                    className="relative w-full h-full flex flex-col items-center justify-center overflow-hidden text-center px-5"
                    style={{
                      background:
                        'radial-gradient(circle at 50% 42%, rgba(18,89,232,0.34) 0%, rgba(240,24,50,0.12) 45%, #081225 78%)',
                    }}
                  >
                    <div className="absolute top-0 left-0 right-0 h-1.5 bg-[#F01832]" />
                    <div className="absolute bottom-0 left-0 right-0 h-1.5 bg-[#1259E8]" />
                    {/* Subtle animated light streaks */}
                    <div
                      className="absolute -left-12 top-[30%] w-[150%] h-1.5 -rotate-12 opacity-60 animate-pulse"
                      style={{ background: 'linear-gradient(90deg, transparent, #1259E8, transparent)' }}
                    />
                    <div
                      className="absolute -left-12 top-[62%] w-[150%] h-1 -rotate-12 opacity-70 animate-pulse"
                      style={{ background: 'linear-gradient(90deg, transparent, #F01832, transparent)' }}
                    />
                    {/* Rotating digital globe wireframe */}
                    <div className="relative w-40 h-40 mb-4 flex items-center justify-center">
                      <div className="absolute inset-0 rounded-full border-2 border-[#1259E8]/70 animate-[spin_10s_linear_infinite]">
                        <div className="absolute inset-x-4 inset-y-0 rounded-full border border-[#1259E8]/45" />
                        <div className="absolute inset-y-5 inset-x-0 rounded-full border border-sky-300/35" />
                        <div className="absolute -top-1 left-1/2 -translate-x-1/2 w-2.5 h-2.5 rounded-full bg-[#F01832]" />
                      </div>
                      <div className="absolute -inset-2 rounded-full border border-[#F01832]/40 animate-[spin_16s_linear_infinite_reverse]" />
                      <img
                        src="/assets/aistudio/IsmaNEWS_global_broadcast_logo_c12937e7.png"
                        alt="IsmaNEWS"
                        className="relative w-20 h-20 rounded-2xl object-contain bg-[#081225]/85 p-1.5 border border-white/20 shadow-xl"
                      />
                    </div>
                    <p className="font-display font-black text-2xl tracking-tight text-[#F8FAFC]">
                      {effBrandName}
                    </p>
                    <div className="flex w-20 h-1 rounded overflow-hidden my-2.5">
                      <span className="flex-1 bg-[#1259E8]" />
                      <span className="flex-1 bg-[#F01832]" />
                    </div>
                    <p className="text-[11px] font-semibold text-slate-200">
                      {language === 'ta' ? 'தமிழ் செய்திகள்' : 'TAMIL DIGITAL NEWSROOM'}
                    </p>
                    <span className="absolute bottom-3 text-[9px] font-mono text-slate-400">
                      Scene 1 · Opening (0–{(design.intro_duration_seconds ?? 2).toFixed(1)}s)
                    </span>
                  </div>
                ) : previewMode === 'headline' ? (
                  <div
                    className="relative w-full h-full flex flex-col justify-between p-5 overflow-hidden"
                    style={{
                      background: `radial-gradient(circle at 80% 20%, ${effAccent}26 0%, transparent 50%), linear-gradient(180deg, #081225 0%, ${effSecondary} 100%)`,
                    }}
                  >
                    <div
                      className="absolute top-0 left-0 right-0 h-1.5"
                      style={{ backgroundColor: design.is_breaking_story ? '#F01832' : effAccent }}
                    />
                    <div className="flex items-center justify-between pt-2">
                      <div className="flex items-center gap-2">
                        <img
                          src="/assets/aistudio/IsmaNEWS_global_broadcast_logo_c12937e7.png"
                          alt="IsmaNEWS"
                          className="w-7 h-7 rounded-lg object-contain bg-white/10 p-0.5"
                        />
                        <span className="font-display font-bold text-xs text-white">IsmaNEWS</span>
                      </div>
                      <span className="text-[9px] font-mono text-slate-300">2–5s</span>
                    </div>
                    <div className="space-y-3 my-auto">
                      <div
                        className="inline-flex items-center gap-1.5 px-3 py-1 rounded-md text-[10px] font-extrabold text-white tracking-wider shadow"
                        style={{ backgroundColor: design.is_breaking_story ? '#F01832' : '#1259E8' }}
                      >
                        <span className="w-2 h-2 rounded-full bg-white animate-pulse" />
                        <span>
                          {design.is_breaking_story
                            ? language === 'ta'
                              ? 'முக்கிய செய்தி'
                              : 'BREAKING NEWS'
                            : effBadgeLabel}
                        </span>
                      </div>
                      <div
                        className="rounded-xl p-4 border-l-4 bg-[#081225]/90 border border-white/10 shadow-xl"
                        style={{ borderLeftColor: design.is_breaking_story ? '#F01832' : '#1259E8' }}
                      >
                        <p className="text-[15px] font-bold leading-snug text-[#F8FAFC]">
                          {activeScene?.headline || project.title}
                        </p>
                      </div>
                    </div>
                    <span className="text-[9px] font-mono text-slate-400 text-center">
                      Scene 2 · Headline + Narration Start
                    </span>
                  </div>
                ) : previewMode === 'closing' ? (
                  <div
                    className="relative w-full h-full flex flex-col items-center justify-center px-5 text-center overflow-hidden"
                    style={{
                      background: `radial-gradient(circle at 50% 42%, ${effAccent}30 0%, transparent 55%), linear-gradient(180deg, ${effPrimary} 0%, ${effSecondary} 100%)`,
                    }}
                  >
                    <div className="absolute top-0 left-0 right-0 h-1.5" style={{ backgroundColor: effAccent }} />
                    {/* Broadcast signal halo rings */}
                    <div
                      className="relative flex items-center justify-center mb-4"
                      style={{ width: '96px', height: '96px' }}
                    >
                      <div
                        className="absolute inset-0 rounded-full opacity-25"
                        style={{ border: `1.5px solid ${effAccent}` }}
                      />
                      <div
                        className="absolute inset-2 rounded-full opacity-45"
                        style={{ border: `1.5px solid ${effAccent}` }}
                      />
                      {effLogoUrl ? (
                        <img
                          src={effLogoUrl}
                          alt={effBrandName}
                          referrerPolicy="no-referrer"
                          className="relative w-14 h-14 rounded-xl object-contain bg-white/95 p-1.5 shadow-lg"
                        />
                      ) : (
                        <img
                          src="/assets/aistudio/IsmaNEWS_global_broadcast_logo_c12937e7.png"
                          alt={effBrandName}
                          className="relative w-14 h-14 rounded-xl object-contain bg-[#081225]/90 p-1 shadow-lg border border-white/20"
                        />
                      )}
                    </div>
                    <p className="font-display font-extrabold text-xl tracking-wide" style={{ color: effText }}>
                      {effBrandName}
                    </p>
                    <div className="w-12 h-0.5 rounded my-3" style={{ backgroundColor: effAccent }} />
                    <p className="text-xs font-semibold leading-snug max-w-[215px]" style={{ color: effText }}>
                      {templateId.startsWith('ismanews_') && !design.closing_cta_text
                        ? 'மேலும் செய்திகளுக்கு'
                        : effCtaText}
                    </p>
                    <div className="mt-3 px-4 py-1.5 rounded-full bg-[#1259E8] text-white text-[11px] font-bold shadow">
                      Follow {effHandle || '@news.isma'}
                    </div>
                    <p
                      className="absolute left-[5.9%] right-[5.9%] text-[9px] truncate"
                      style={{ top: '82.9%', color: effMuted }}
                    >
                      {SOURCE_LABEL_BY_LANG[language]}: {scenes[0]?.sourceCredit || 'Verified Source'}
                    </p>
                    <div
                      className="absolute left-[5.9%] right-[5.9%] rounded-full overflow-hidden"
                      style={{ top: '89.2%', height: '0.52%', backgroundColor: 'rgba(255,255,255,0.22)' }}
                    >
                      <div className="h-full w-full" style={{ backgroundColor: effAccent }} />
                    </div>
                  </div>
                ) : (
                  <>
                    {/* Ambient blurred-photo aura backdrop matching render_scene_background */}
                    {sceneImageUrl && (
                      <img
                        src={sceneImageUrl}
                        alt=""
                        aria-hidden="true"
                        referrerPolicy="no-referrer"
                        className="absolute inset-0 w-full h-full object-cover blur-md scale-110 opacity-40"
                      />
                    )}
                    <div
                      className="absolute inset-0"
                      style={{
                        background: sceneImageUrl
                          ? `linear-gradient(180deg, ${effPrimary}EE 0%, ${effPrimary}C4 22%, ${effPrimary}D4 50%, ${effPrimary}F0 72%, ${effSecondary}FA 100%)`
                          : `radial-gradient(circle at ${activeSceneIndex % 2 === 0 ? '25% 24%' : '75% 24%'}, ${effAccent}30 0%, transparent 55%), linear-gradient(180deg, ${effPrimary} 0%, ${effSecondary} 100%)`,
                      }}
                    />

                    {/* Top Accent Hairline */}
                    <div className="absolute top-0 left-0 right-0 h-1.5" style={{ backgroundColor: effAccent }} />

                    {/* Top Channel Header (y=76..176 -> 4.0%..9.2%) */}
                    <div
                      className="absolute left-[5.9%] right-[5.9%] flex items-center justify-between gap-2"
                      style={{ top: '4.0%', height: '5.2%' }}
                    >
                      <div className="flex items-center gap-2.5 min-w-0">
                        {effLogoUrl ? (
                          <img
                            src={effLogoUrl}
                            alt={effBrandName}
                            referrerPolicy="no-referrer"
                            className="w-7 h-7 rounded-md bg-white/95 object-contain p-0.5 shrink-0 ring-1 ring-white/30"
                          />
                        ) : (
                          <div
                            className="relative w-7 h-7 rounded-md flex items-center justify-center font-display font-black text-[8.5px] text-white shrink-0 border"
                            style={{ backgroundColor: effAccent, borderColor: 'rgba(255,255,255,0.45)' }}
                          >
                            {brandMonogram}
                            <span className="absolute top-0.5 right-0.5 w-1 h-1 rounded-full bg-white" />
                          </div>
                        )}
                        <div className="min-w-0 leading-tight">
                          <p className="text-[11.5px] font-extrabold tracking-wide truncate" style={{ color: effText }}>
                            {effBrandName}
                          </p>
                          {effHandle && (
                            <p className="text-[7px] font-mono truncate opacity-85" style={{ color: effMuted }}>
                              {effHandle}
                            </p>
                          )}
                        </div>
                      </div>
                      <span
                        className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded text-[7px] font-bold uppercase tracking-wider shrink-0 border"
                        style={{
                          backgroundColor: templateId === 'breaking_news' ? `${effAccent}EE` : 'rgba(255,255,255,0.12)',
                          borderColor: templateId === 'breaking_news' ? effAccent : 'rgba(255,255,255,0.22)',
                          color: '#FFFFFF',
                        }}
                      >
                        <span
                          className="w-1 h-1 rounded-full"
                          style={{ backgroundColor: templateId === 'breaking_news' ? '#FFFFFF' : effAccent }}
                        />
                        {templateId === 'breaking_news' ? 'LIVE' : 'HD'}
                      </span>
                    </div>

                    {/* Localized EN/TA/HI Category Badge + Date (y=194..252 -> 10.1%..13.1%) */}
                    <div
                      className="absolute left-[5.9%] right-[5.9%] flex items-center gap-2"
                      style={{ top: '10.1%', height: '3.0%' }}
                    >
                      <span
                        className="inline-flex items-center gap-1 px-2 py-0.5 rounded text-[7.5px] font-bold tracking-wide truncate max-w-[68%]"
                        style={{ backgroundColor: effAccent, color: activeTemplate.badge_text_color }}
                      >
                        <span
                          className="w-1.5 h-1.5 rounded-full shrink-0"
                          style={{ backgroundColor: activeTemplate.badge_text_color }}
                        />
                        <span className="truncate">{effBadgeLabel}</span>
                      </span>
                      <span className="text-[7.5px] font-medium shrink-0" style={{ color: effMuted }}>
                        {new Date().toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' })}
                      </span>
                    </div>

                    {/* Dedicated 35.9% Broadcast Media Stage (y=268..958 -> top 14.0%, height 35.9%) */}
                    <div
                      className="absolute left-[5.9%] right-[5.9%] rounded-lg overflow-hidden"
                      style={{
                        top: '14.0%',
                        height: '35.9%',
                        border: `1.5px solid ${effAccent}99`,
                        background: sceneImageUrl
                          ? '#05080F'
                          : 'radial-gradient(circle at 50% 48%, rgba(59,130,246,0.22) 0%, transparent 58%), linear-gradient(160deg, #0C1B33 0%, #071122 100%)',
                      }}
                    >
                      {sceneImageUrl ? (
                        <img
                          src={sceneImageUrl}
                          alt={activeScene?.headline || 'Scene visual'}
                          referrerPolicy="no-referrer"
                          className="w-full h-full object-cover object-top"
                        />
                      ) : (
                        <div className="w-full h-full flex items-center justify-center relative">
                          {/* Subtle editorial grid + corner marks matching rendered MP4 fallback (no repeated text) */}
                          <div
                            className="absolute inset-0 opacity-20"
                            style={{
                              backgroundImage:
                                'linear-gradient(rgba(255,255,255,0.18) 1px, transparent 1px), linear-gradient(90deg, rgba(255,255,255,0.18) 1px, transparent 1px)',
                              backgroundSize: '28px 28px',
                            }}
                          />
                          <div
                            className="relative w-20 h-20 rounded-full border flex items-center justify-center"
                            style={{ borderColor: 'rgba(148,163,184,0.45)', backgroundColor: 'rgba(15,23,42,0.55)' }}
                          >
                            {(() => {
                              const cat = (linkedArticleCategory || '').toLowerCase();
                              if (cat.includes('world') || cat.includes('international') || cat.includes('india') || cat.includes('national')) {
                                return <Globe className="w-10 h-10 text-sky-300" strokeWidth={1.6} />;
                              }
                              if (cat.includes('politic') || cat.includes('government')) {
                                return <Landmark className="w-10 h-10 text-slate-200" strokeWidth={1.6} />;
                              }
                              if (cat.includes('tech') || cat.includes('ai') || cat.includes('science')) {
                                return <Cpu className="w-10 h-10 text-cyan-300" strokeWidth={1.6} />;
                              }
                              if (cat.includes('business') || cat.includes('finance') || cat.includes('econom') || cat.includes('market')) {
                                return <TrendingUp className="w-10 h-10 text-emerald-300" strokeWidth={1.6} />;
                              }
                              if (cat.includes('sport') || cat.includes('cricket')) {
                                return <Trophy className="w-10 h-10 text-green-300" strokeWidth={1.6} />;
                              }
                              if (cat.includes('entertain') || cat.includes('cinema')) {
                                return <Film className="w-10 h-10 text-amber-300" strokeWidth={1.6} />;
                              }
                              if (cat.includes('health') || cat.includes('medical')) {
                                return <HeartPulse className="w-10 h-10 text-teal-300" strokeWidth={1.6} />;
                              }
                              return <Newspaper className="w-10 h-10 text-slate-200" strokeWidth={1.6} />;
                            })()}
                          </div>
                          {activeScene?.sourceArticleId && (
                            <div className="absolute bottom-1.5 inset-x-2 flex justify-center">
                              <span className="inline-flex items-center gap-1 rounded bg-amber-500/20 border border-amber-400/40 px-1.5 py-0.5 text-[6.5px] font-semibold text-amber-200">
                                <AlertTriangle className="w-2.5 h-2.5 shrink-0" />
                                Missing article photo
                              </span>
                            </div>
                          )}
                        </div>
                      )}
                      {sceneImageUrl && activePhotoCredit && (
                        <div className="absolute bottom-0 inset-x-0 bg-gradient-to-t from-black/80 via-black/35 to-transparent px-2 py-1 flex items-center justify-end">
                          <span className="text-[6.5px] font-medium text-white/90 truncate">
                            Photo: {activePhotoCredit}
                          </span>
                        </div>
                      )}
                    </div>

                    {/* Headline & Supporting Zone tightly anchored beneath media stage (y=986..1278 -> 51.4%..66.6%) */}
                    {activeScene && (
                      <div
                        className="absolute left-[5.9%] right-[5.9%] overflow-hidden"
                        style={{ top: '51.4%', maxHeight: '15.2%' }}
                      >
                        <div className="flex items-stretch gap-2">
                          <div className="w-1 rounded shrink-0" style={{ backgroundColor: effAccent }} />
                          <div className="min-w-0 space-y-1">
                            <p
                              className="font-display font-bold leading-tight line-clamp-3"
                              style={{
                                color: effText,
                                fontSize: `${Math.round(effHeadlinePx * 0.21)}px`,
                                textShadow: '0 1px 6px rgba(0,0,0,0.65)',
                              }}
                            >
                              {activeScene.headline}
                            </p>
                            {activeScene.onScreenText && activeScene.onScreenText !== activeScene.headline && (
                              <p
                                className="leading-snug line-clamp-1"
                                style={{
                                  color: effMuted,
                                  fontSize: `${Math.round((design.supporting_font_size ?? activeTemplate.supporting_font_size) * 0.23)}px`,
                                }}
                              >
                                {activeScene.onScreenText}
                              </p>
                            )}
                          </div>
                        </div>
                      </div>
                    )}

                    {/* Dedicated Lower-Middle Subtitle Safe Zone (exact MarginV % match!) */}
                    {sampleSubWords.length > 0 && (
                      <div
                        className="absolute left-[5.9%] right-[12.2%] flex justify-center pointer-events-none"
                        style={{ bottom: subtitleBottomPx }}
                      >
                        <div
                          className="rounded px-2 py-1 text-center font-bold leading-snug"
                          style={{
                            backgroundColor: `${activeTemplate.subtitle_bg_color}D4`,
                            fontSize: `${Math.round(effSubPx * 0.22)}px`,
                            color: '#FFFFFF',
                          }}
                        >
                          {sampleSubWords.map((w, i) => (
                            <span
                              key={`${w}-${i}`}
                              style={effHighlight && i === 1 ? { color: effAccent } : undefined}
                            >
                              {w}{i < sampleSubWords.length - 1 ? ' ' : ''}
                            </span>
                          ))}
                        </div>
                      </div>
                    )}

                    {/* High-Contrast Lower-Third Source Attribution (y=1592..1686 -> 82.9%..87.8%) */}
                    <div
                      className="absolute left-[5.9%] right-[12.2%] rounded border px-2 flex items-center justify-between text-[7.5px]"
                      style={{
                        top: '82.9%',
                        height: '4.9%',
                        backgroundColor: `${effPrimary}E8`,
                        borderColor: `${effAccent}75`,
                        borderLeftWidth: '3px',
                        borderLeftColor: effAccent,
                      }}
                    >
                      <span className="truncate pr-2 font-medium" style={{ color: effText }}>
                        {SOURCE_LABEL_BY_LANG[language]}: {activeScene?.sourceCredit || 'Verified Source'}
                      </span>
                      <span className="font-mono font-bold shrink-0" style={{ color: effAccent }}>
                        {String(activeSceneIndex + 1).padStart(2, '0')} / {String(Math.max(1, scenes.length)).padStart(2, '0')}
                      </span>
                    </div>

                    {/* Optional lower-third news ticker strip (v2) */}
                    {(design.ticker_enabled ?? templateId.startsWith('ismanews_')) && (
                      <div
                        className="absolute left-[5.9%] right-[5.9%] flex items-center rounded overflow-hidden border border-[#1259E8]/60 bg-[#081225]/95 text-[8px] text-white"
                        style={{ top: '88.1%', height: '2.3%' }}
                      >
                        <span
                          className="px-1.5 h-full flex items-center font-extrabold shrink-0"
                          style={{ backgroundColor: design.is_breaking_story ? '#F01832' : '#1259E8' }}
                        >
                          {design.is_breaking_story ? 'BREAKING' : 'NEWS'}
                        </span>
                        <span className="px-1.5 truncate">{activeScene?.headline || project.title}</span>
                      </div>
                    )}

                    {/* Animated Progress Bar Track */}
                    <div
                      className="absolute left-[5.9%] right-[5.9%] rounded-full overflow-hidden"
                      style={{
                        top: (design.ticker_enabled ?? templateId.startsWith('ismanews_')) ? '90.8%' : '89.2%',
                        height: '0.52%',
                        backgroundColor: 'rgba(255,255,255,0.24)',
                      }}
                    >
                      <div
                        className="h-full transition-all duration-500"
                        style={{ width: `${previewProgressPct}%`, backgroundColor: effAccent }}
                      />
                    </div>
                  </>
                )}
              </div>

              <div className="w-full flex flex-wrap items-center justify-between gap-2 text-xs text-slate-500">
                <button
                  onClick={() => {
                    if (isPlayingPreview) {
                      setIsPlayingPreview(false);
                    } else {
                      const seqEnabled = design.broadcast_sequence_enabled ?? templateId.startsWith('ismanews_');
                      const introEnabled = Boolean(seqEnabled && design.intro_enabled);
                      setActiveSceneIndex(0);
                      setPreviewMode(seqEnabled ? (introEnabled ? 'opening' : 'headline') : 'scene');
                      setIsPlayingPreview(true);
                    }
                  }}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-slate-200 dark:border-[#1E325C] hover:bg-slate-100 dark:hover:bg-[#132548]"
                >
                  {isPlayingPreview ? <Pause className="w-3.5 h-3.5" /> : <Play className="w-3.5 h-3.5" />}
                  <span>
                    {isPlayingPreview
                      ? 'Stop sequence'
                      : (design.broadcast_sequence_enabled ?? templateId.startsWith('ismanews_'))
                        ? design.intro_enabled
                          ? 'Preview 4-scene'
                          : 'Preview sequence'
                        : 'Preview scenes'}
                  </span>
                </button>
                <span className="font-mono tabular-nums">
                  {project.actualDurationSeconds
                    ? `Actual: ${project.actualDurationSeconds.toFixed(1)}s`
                    : `Est: ${(
                        totalSeconds +
                        ((design.broadcast_sequence_enabled ?? templateId.startsWith('ismanews_')) && design.intro_enabled
                          ? design.intro_duration_seconds ?? 2.0
                          : 0) +
                        ((design.outro_enabled ?? design.include_closing_card ?? true)
                          ? (design.broadcast_sequence_enabled ?? templateId.startsWith('ismanews_'))
                            ? design.outro_duration_seconds ?? 2.0
                            : 2.8
                          : 0)
                      ).toFixed(1)}s`}
                </span>
              </div>

              {project.outputMediaUrl && (
                <div className="w-full space-y-2 pt-2 border-t border-slate-200 dark:border-[#1E325C]">
                  <div className="flex items-center gap-2">
                    <a
                      href={project.outputMediaUrl}
                      download={`ismanews-reel-${project.id}.mp4`}
                      target="_blank"
                      rel="noreferrer"
                      className="flex-1 inline-flex items-center justify-center gap-1.5 px-3 py-2 rounded-lg bg-emerald-600 text-white text-xs font-semibold hover:bg-emerald-700"
                    >
                      <Download className="w-3.5 h-3.5" />
                      <span>Download MP4</span>
                    </a>
                    <Link
                      to="/app/media"
                      className="inline-flex items-center gap-1 px-3 py-2 rounded-lg border border-slate-200 dark:border-[#1E325C] text-xs hover:bg-slate-100 dark:hover:bg-[#132548]"
                    >
                      <ExternalLink className="w-3.5 h-3.5" />
                      <span>Library</span>
                    </Link>
                  </div>
                  {Boolean(ffprobe.width && ffprobe.height) && (
                    <p className="text-[11px] font-mono text-slate-500 text-center">
                      {String(ffprobe.width)}×{String(ffprobe.height)} · {String(ffprobe.fps || 30)}fps · {String(ffprobe.video_codec || 'h264')}/{String(ffprobe.audio_codec || 'aac')} · {Number(ffprobe.duration || 0).toFixed(1)}s
                    </p>
                  )}
                </div>
              )}
            </div>

            {/* Right Workspace Tabs: Design / Script & Scenes / Audio & Subtitles */}
            <div className="lg:col-span-8 space-y-4">
              <div className="flex items-center gap-1 p-1 rounded-xl bg-slate-100 dark:bg-[#0D1B36] border border-slate-200 dark:border-[#1E325C] text-xs">
                <button
                  onClick={() => setActiveTab('design')}
                  className={`flex-1 inline-flex items-center justify-center gap-1.5 py-2 rounded-lg ${activeTab === 'design' ? 'bg-white dark:bg-[#132548] font-semibold shadow-sm' : 'text-slate-500'}`}
                >
                  <Palette className="w-3.5 h-3.5" />
                  <span>Templates & Design</span>
                </button>
                <button
                  onClick={() => setActiveTab('script')}
                  className={`flex-1 inline-flex items-center justify-center gap-1.5 py-2 rounded-lg ${activeTab === 'script' ? 'bg-white dark:bg-[#132548] font-semibold shadow-sm' : 'text-slate-500'}`}
                >
                  <Sliders className="w-3.5 h-3.5" />
                  <span>Script & Scenes ({scenes.length})</span>
                </button>
                <button
                  onClick={() => setActiveTab('audio')}
                  className={`flex-1 inline-flex items-center justify-center gap-1.5 py-2 rounded-lg ${activeTab === 'audio' ? 'bg-white dark:bg-[#132548] font-semibold shadow-sm' : 'text-slate-500'}`}
                >
                  <Music className="w-3.5 h-3.5" />
                  <span>Audio & Subtitles</span>
                </button>
              </div>

              {activeTab === 'design' && (
                <div className="space-y-4">
                  {/* 6 Broadcast Video Templates */}
                  <div className="rounded-xl border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] p-5 space-y-3">
                    <div className="flex items-center justify-between">
                      <h2 className="text-xs font-semibold">Broadcast Video Templates</h2>
                      <span className="text-[11px] text-slate-500">Applied directly to rendered MP4</span>
                    </div>
                    <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-3">
                      {templates.map((tpl) => {
                        const active = templateId === tpl.id;
                        return (
                          <button
                            key={tpl.id}
                            onClick={() => handleApplyTemplate(tpl)}
                            className={`text-left rounded-lg border p-3 transition-all ${
                              active
                                ? 'border-[#1259E8] ring-2 ring-[#1259E8]/25 bg-[#1259E8]/5'
                                : 'border-slate-200 dark:border-[#1E325C] hover:border-slate-400 dark:hover:border-slate-600'
                            }`}
                          >
                            <div className="flex items-center gap-1.5 mb-2">
                              <span className="w-5 h-5 rounded border border-white/15" style={{ backgroundColor: tpl.primary_color }} />
                              <span className="w-5 h-5 rounded border border-white/15" style={{ backgroundColor: tpl.accent_color }} />
                              <span className="w-5 h-5 rounded border border-slate-300/30" style={{ backgroundColor: tpl.text_color }} />
                            </div>
                            <p className="text-xs font-semibold">{tpl.name}</p>
                            <p className="text-[11px] text-slate-500 mt-0.5 line-clamp-2">{tpl.description}</p>
                          </button>
                        );
                      })}
                    </div>
                  </div>

                  {/* Brand, Colors & Typography */}
                  <div className="rounded-xl border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] p-5 grid sm:grid-cols-2 gap-4">
                    <div>
                      <label className="block text-[11px] font-medium text-slate-500 mb-1">Channel brand name</label>
                      <input
                        value={design.brand_name ?? normalizedBkName ?? ''}
                        onChange={(e) => updateDesign({ brand_name: e.target.value })}
                        placeholder={DEFAULT_BRAND_NAME}
                        className="w-full rounded-lg border border-slate-300 dark:border-[#1E325C] bg-white dark:bg-[#081225] px-3 py-2 text-xs"
                      />
                    </div>
                    <div>
                      <label className="block text-[11px] font-medium text-slate-500 mb-1">Instagram handle</label>
                      <input
                        value={design.instagram_handle ?? brandKit.instagramUsername ?? ''}
                        onChange={(e) => updateDesign({ instagram_handle: e.target.value })}
                        placeholder="@ismatamilnews"
                        className="w-full rounded-lg border border-slate-300 dark:border-[#1E325C] bg-white dark:bg-[#081225] px-3 py-2 text-xs"
                      />
                    </div>
                    <div className="sm:col-span-2 space-y-1.5">
                      <label className="block text-[11px] font-medium text-slate-500">Brand logo HTTPS URL or Upload (PNG / JPG / WebP)</label>
                      <div className="flex items-center gap-2">
                        <input
                          value={design.brand_logo_url ?? brandKit.logoUrl ?? ''}
                          onChange={(e) => updateDesign({ brand_logo_url: e.target.value })}
                          placeholder="https://res.cloudinary.com/.../logo.png (optional — uses geometric emblem if blank)"
                          className="flex-1 rounded-lg border border-slate-300 dark:border-[#1E325C] bg-white dark:bg-[#081225] px-3 py-2 text-xs font-mono"
                        />
                        <label
                          className={`inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-300 dark:border-[#1E325C] text-xs font-medium cursor-pointer hover:bg-slate-100 dark:hover:bg-[#132548] shrink-0 ${
                            busy === 'upload-logo' || isDemoMode ? 'opacity-50 pointer-events-none' : ''
                          }`}
                        >
                          {busy === 'upload-logo' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Upload className="w-3.5 h-3.5" />}
                          <span>Upload Logo</span>
                          <input
                            type="file"
                            accept="image/png,image/jpeg,image/webp"
                            className="hidden"
                            onChange={(e) => {
                              const file = e.target.files?.[0];
                              e.target.value = '';
                              void handleUploadImage(file, 'logo');
                            }}
                          />
                        </label>
                      </div>
                    </div>
                    <div className="sm:col-span-2 grid grid-cols-3 gap-3">
                      <label className="space-y-1 text-[11px] text-slate-500">
                        <span>Primary</span>
                        <input
                          type="color"
                          value={effPrimary}
                          onChange={(e) => updateDesign({ primary_color: e.target.value })}
                          className="w-full h-9 rounded border border-slate-300 dark:border-[#1E325C] bg-transparent cursor-pointer"
                        />
                      </label>
                      <label className="space-y-1 text-[11px] text-slate-500">
                        <span>Secondary</span>
                        <input
                          type="color"
                          value={effSecondary}
                          onChange={(e) => updateDesign({ secondary_color: e.target.value })}
                          className="w-full h-9 rounded border border-slate-300 dark:border-[#1E325C] bg-transparent cursor-pointer"
                        />
                      </label>
                      <label className="space-y-1 text-[11px] text-slate-500">
                        <span>Accent</span>
                        <input
                          type="color"
                          value={effAccent}
                          onChange={(e) => updateDesign({ accent_color: e.target.value })}
                          className="w-full h-9 rounded border border-slate-300 dark:border-[#1E325C] bg-transparent cursor-pointer"
                        />
                      </label>
                    </div>
                    <div>
                      <label className="block text-[11px] font-medium text-slate-500 mb-1">
                        Headline font size ({effHeadlinePx}px)
                      </label>
                      <input
                        type="range"
                        min={52}
                        max={76}
                        value={effHeadlinePx}
                        onChange={(e) => updateDesign({ headline_font_size: Number(e.target.value) })}
                        className="w-full"
                      />
                    </div>
                    <div>
                      <label className="block text-[11px] font-medium text-slate-500 mb-1">
                        Supporting text size ({design.supporting_font_size ?? activeTemplate.supporting_font_size}px)
                      </label>
                      <input
                        type="range"
                        min={30}
                        max={44}
                        value={design.supporting_font_size ?? activeTemplate.supporting_font_size}
                        onChange={(e) => updateDesign({ supporting_font_size: Number(e.target.value) })}
                        className="w-full"
                      />
                    </div>
                    <div>
                      <label className="block text-[11px] font-medium text-slate-500 mb-1">Scene transition style</label>
                      <select
                        value={design.transition_style || 'crossfade'}
                        onChange={(e) =>
                          updateDesign({ transition_style: e.target.value as VideoDesignSettings['transition_style'] })
                        }
                        className="w-full rounded-lg border border-slate-300 dark:border-[#1E325C] bg-white dark:bg-[#081225] px-3 py-2 text-xs"
                      >
                        <option value="crossfade">Smooth Crossfade</option>
                        <option value="slide">Broadcast Slide Left</option>
                        <option value="fade">Fade to Dark</option>
                        <option value="cut">Clean Cut</option>
                      </select>
                    </div>
                    <div className="flex items-end">
                      <label className="inline-flex items-center gap-2 text-xs pb-2">
                        <input
                          type="checkbox"
                          checked={design.outro_enabled ?? design.include_closing_card ?? true}
                          onChange={(e) =>
                            updateDesign({ outro_enabled: e.target.checked, include_closing_card: e.target.checked })
                          }
                          className="rounded border-slate-300"
                        />
                        <span>Enable outro card (2s)</span>
                      </label>
                    </div>
                    <div className="sm:col-span-2 flex flex-wrap gap-x-5 gap-y-2 pt-1">
                      <label className="inline-flex items-center gap-2 text-xs">
                        <input
                          type="checkbox"
                          checked={design.broadcast_sequence_enabled ?? templateId.startsWith('ismanews_')}
                          onChange={(e) => updateDesign({ broadcast_sequence_enabled: e.target.checked })}
                          className="rounded border-slate-300"
                        />
                        <span>4-scene TV sequence (Open → Headline → News → Outro)</span>
                      </label>
                      <label className="inline-flex items-center gap-2 text-xs">
                        <input
                          type="checkbox"
                          checked={design.ticker_enabled ?? templateId.startsWith('ismanews_')}
                          onChange={(e) => updateDesign({ ticker_enabled: e.target.checked })}
                          className="rounded border-slate-300"
                        />
                        <span>Lower-third news ticker</span>
                      </label>
                      <label className="inline-flex items-center gap-2 text-xs">
                        <input
                          type="checkbox"
                          checked={design.is_breaking_story ?? false}
                          onChange={(e) => updateDesign({ is_breaking_story: e.target.checked })}
                          className="rounded border-slate-300"
                        />
                        <span>Mark as genuinely Breaking News</span>
                      </label>
                    </div>
                    <div className="sm:col-span-2">
                      <label className="block text-[11px] font-medium text-slate-500 mb-1">Closing card message</label>
                      <input
                        value={design.closing_cta_text ?? DEFAULT_CLOSING_CTA[language]}
                        onChange={(e) => updateDesign({ closing_cta_text: e.target.value })}
                        placeholder="மேலும் செய்திகளுக்கு"
                        className="w-full rounded-lg border border-slate-300 dark:border-[#1E325C] bg-white dark:bg-[#081225] px-3 py-2 text-xs"
                      />
                    </div>
                  </div>

                  {/* Background News Imagery, Manual Upload & Availability Diagnostics */}
                  <div className="rounded-xl border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] p-5 space-y-4">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2 text-xs font-semibold">
                        <ImageIcon className="w-4 h-4 text-[#1259E8]" />
                        <span>News Media Stage Imagery (35.9% Canvas) & Diagnostics</span>
                      </div>
                      <label
                        className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[#1259E8] text-white text-xs font-semibold cursor-pointer hover:bg-blue-600 ${
                          busy === 'upload-background' || isDemoMode ? 'opacity-50 pointer-events-none' : ''
                        }`}
                      >
                        {busy === 'upload-background' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Upload className="w-3.5 h-3.5" />}
                        <span>Upload Licensed Photo</span>
                        <input
                          type="file"
                          accept="image/png,image/jpeg,image/webp"
                          className="hidden"
                          onChange={(e) => {
                            const file = e.target.files?.[0];
                            e.target.value = '';
                            void handleUploadImage(file, 'background');
                          }}
                        />
                      </label>
                    </div>

                    <div className="grid sm:grid-cols-2 gap-2.5">
                      <input
                        value={uploadLicense}
                        onChange={(e) => setUploadLicense(e.target.value)}
                        placeholder="License (e.g. CC-BY 4.0 / Owned / Reuters)"
                        className="rounded-lg border border-slate-300 dark:border-[#1E325C] bg-white dark:bg-[#081225] px-3 py-1.5 text-xs"
                      />
                      <input
                        value={uploadCredit}
                        onChange={(e) => setUploadCredit(e.target.value)}
                        placeholder="Source / Photographer attribution credit"
                        className="rounded-lg border border-slate-300 dark:border-[#1E325C] bg-white dark:bg-[#081225] px-3 py-1.5 text-xs"
                      />
                    </div>
                    {!uploadLicense.trim() && (
                      <p className="text-[10px] text-amber-600 dark:text-amber-400">
                        Leave license blank only for review — images without verified licensing are marked as &ldquo;Image rights pending&rdquo; and block automatic publishing.
                      </p>
                    )}

                    {availableImages.length > 0 && (
                      <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
                        {availableImages.map((img) => {
                          const selectedBg = design.background_image_url === img.url;
                          return (
                            <button
                              key={`${img.article_id}-${img.url}`}
                              onClick={() => updateDesign({ background_image_url: selectedBg ? '' : img.url })}
                              className={`relative rounded-lg overflow-hidden border h-20 ${selectedBg ? 'border-[#1259E8] ring-2 ring-[#1259E8]/30' : 'border-slate-200 dark:border-[#1E325C]'}`}
                            >
                              <img
                                src={img.url}
                                alt={img.title}
                                referrerPolicy="no-referrer"
                                className="w-full h-full object-cover"
                              />
                              <span className="absolute bottom-0 inset-x-0 bg-black/70 text-white text-[9px] px-1.5 py-0.5 truncate">
                                {img.publisher}{img.license ? ` · ${img.license}` : ''}
                              </span>
                            </button>
                          );
                        })}
                      </div>
                    )}

                    <input
                      value={design.background_image_url || ''}
                      onChange={(e) => updateDesign({ background_image_url: e.target.value })}
                      placeholder="Optional default licensed HTTPS image URL (or upload above)"
                      className="w-full rounded-lg border border-slate-300 dark:border-[#1E325C] bg-white dark:bg-[#081225] px-3 py-2 text-xs font-mono"
                    />

                    {/* Article Image Availability Diagnostics */}
                    {articleImgStatus.length > 0 && (
                      <div className="rounded-lg border border-slate-200 dark:border-[#1E325C] bg-slate-50 dark:bg-[#081225] p-3 space-y-2">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <p className="text-[11px] font-semibold text-slate-600 dark:text-slate-300">
                            Article Photo Availability
                          </p>
                          {!isDemoMode && articleImgStatus.some((item) => !item.has_image) && (
                            <button
                              type="button"
                              disabled={busy !== null}
                              onClick={() => void handleRefreshArticleImages()}
                              className="inline-flex items-center gap-1 text-[10px] font-semibold text-[#1259E8] hover:underline disabled:opacity-45"
                            >
                              {busy === 'refresh-images' ? (
                                <Loader2 className="w-3 h-3 animate-spin" />
                              ) : (
                                <RefreshCw className="w-3 h-3" />
                              )}
                              <span>Fetch Open Graph Photos</span>
                            </button>
                          )}
                        </div>
                        {articleImgStatus.map((item) => {
                          const badge = formatImageDiagnosticBadge(
                            item.diagnostic_status || (item.has_image ? 'found' : item.status),
                            item.rendered
                          );
                          return (
                            <div key={item.article_id} className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
                              <span className="truncate max-w-[260px] text-slate-600 dark:text-slate-300">{item.title}</span>
                              <span className={`font-mono text-[10px] px-2 py-0.5 rounded ${badge.tone}`}>
                                {badge.label}
                              </span>
                              {(item.image_credit || item.image_license) && (
                                <p className="w-full text-[10px] text-slate-500">
                                  Rights / License: {item.rights_label ? `${item.rights_label} · ` : ''}
                                  {item.image_credit ? `Credit: ${item.image_credit} · ` : ''}
                                  {item.image_license}
                                  {item.image_source ? ` (${item.image_source})` : ''}
                                </p>
                              )}
                              {item.reason && <p className="w-full text-[10px] text-slate-500">{item.reason}</p>}
                            </div>
                          );
                        })}
                      </div>
                    )}

                    {/* Per-Scene Worker Render Image Diagnostics */}
                    {imageDiags.length > 0 && (
                      <div className="rounded-lg border border-slate-200 dark:border-[#1E325C] bg-slate-50 dark:bg-[#081225] p-3 space-y-1.5">
                        <p className="text-[11px] font-semibold text-slate-600 dark:text-slate-300">
                          Last Render Photo Diagnostics
                        </p>
                        {imageDiags.map((d) => {
                          const badge = formatImageDiagnosticBadge(
                            d.status,
                            Boolean(d.rendered || d.status === 'rendered' || d.status === 'downloaded')
                          );
                          return (
                            <div key={`${d.scene_id}-${d.scene_index}`} className="text-[11px] space-y-0.5 border-b last:border-b-0 border-slate-200/70 dark:border-[#1E325C] pb-1.5 last:pb-0">
                              <div className="flex flex-wrap items-center justify-between gap-2">
                                <span className="font-medium">
                                  Scene {d.scene_index} · {d.origin || 'none'}
                                </span>
                                <div className="flex items-center gap-1.5">
                                  {d.rights_status === 'rights_pending' && (
                                    <span className="font-mono text-[10px] px-2 py-0.5 rounded bg-amber-500/15 text-amber-600 dark:text-amber-400">
                                      Image rights pending
                                    </span>
                                  )}
                                  <span className={`font-mono text-[10px] px-2 py-0.5 rounded ${badge.tone}`}>
                                    {badge.label}{d.dimensions ? ` · ${d.dimensions}` : ''}
                                  </span>
                                </div>
                              </div>
                              {d.reason && <p className="text-[10px] text-slate-500">Diagnostic: {d.reason}</p>}
                              {d.photo_credit && <p className="text-[10px] text-slate-500">Credit: {d.photo_credit}</p>}
                            </div>
                          );
                        })}
                      </div>
                    )}

                    {/* Auto-publish Image & Rights Safety Guard */}
                    {needsPhotoOrRightsApproval && (
                      <div className="rounded-lg border border-amber-500/35 bg-amber-500/10 p-3 space-y-2">
                        <div className="flex items-start gap-2 text-[11px] text-amber-700 dark:text-amber-300">
                          <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" />
                          <span>
                            Automatic publishing is paused when required news photos are missing or rights are pending.
                            Select or upload a licensed photo above, or explicitly approve a text-only design below (click Save Settings to persist).
                          </span>
                        </div>
                        <label className="inline-flex items-center gap-2 text-[11px] font-medium text-slate-700 dark:text-slate-200 cursor-pointer">
                          <input
                            type="checkbox"
                            checked={Boolean(design.text_only_approved)}
                            onChange={(e) => updateDesign({ text_only_approved: e.target.checked })}
                            className="rounded border-amber-500"
                          />
                          <span>Approve text-only design (allow publishing without news photo)</span>
                        </label>
                      </div>
                    )}
                  </div>
                </div>
              )}

              {activeTab === 'script' && (
                <div className="space-y-4">
                  <div className="rounded-xl border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] p-5 space-y-3">
                    <div className="flex items-center justify-between">
                      <label className="text-xs font-semibold">Full narration script</label>
                      <button
                        disabled={isDemoMode || busy !== null}
                        onClick={() => void handleSaveProjectSettings()}
                        className="inline-flex items-center gap-1 text-xs font-medium text-[#1259E8] hover:underline disabled:opacity-45"
                      >
                        <Save className="w-3.5 h-3.5" />
                        <span>{busy === 'project' ? 'Saving…' : 'Save script'}</span>
                      </button>
                    </div>
                    <textarea
                      rows={4}
                      value={narrationScript}
                      onChange={(e) => setNarrationScript(e.target.value)}
                      placeholder="Narration text spoken in the vertical Reel..."
                      className="w-full rounded-lg border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#081225] px-3 py-2 text-xs leading-relaxed"
                    />
                  </div>

                  {/* Editable Scenes */}
                  <div className="rounded-xl border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] overflow-hidden">
                    <div className="px-5 py-3 border-b border-slate-200 dark:border-[#1E325C] flex items-center justify-between">
                      <h2 className="text-xs font-semibold">Editable Scenes ({scenes.length})</h2>
                      {!isDemoMode && (
                        <button
                          disabled={busy !== null}
                          onClick={() => void handleAddScene()}
                          className="inline-flex items-center gap-1 text-xs text-[#1259E8] hover:underline disabled:opacity-45"
                        >
                          <Plus className="w-3.5 h-3.5" />
                          <span>Add scene</span>
                        </button>
                      )}
                    </div>

                    <div className="divide-y divide-slate-200 dark:divide-[#1E325C]">
                      {scenes.map((scene, idx) => (
                        <div
                          key={scene.id}
                          onClick={() => {
                            setActiveSceneIndex(idx);
                            setPreviewMode('scene');
                          }}
                          className={`p-5 space-y-2.5 cursor-pointer transition-colors ${
                            idx === activeSceneIndex ? 'bg-[#1259E8]/5' : 'hover:bg-slate-50 dark:hover:bg-[#132548]/50'
                          }`}
                        >
                          <div className="flex flex-wrap items-center justify-between gap-3">
                            <span className="text-xs font-semibold inline-flex flex-wrap items-center gap-1.5">
                              <span>Scene {scene.order} {idx === 0 ? '· Opening Hook' : ''}</span>
                              {(() => {
                                const hasExactPhoto = Boolean(
                                  design.scene_image_overrides?.[scene.id] ||
                                    scene.sourceArticleImageUrl ||
                                    (scene.sourceArticleId && availableImages.some((img) => img.article_id === scene.sourceArticleId))
                                );
                                if (scene.sourceArticleTextOnlyApproved) {
                                  return (
                                    <span className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[10px] font-medium bg-sky-500/15 text-sky-600 dark:text-sky-400">
                                      Text-only approved
                                    </span>
                                  );
                                }
                                if (scene.sourceArticleId && !hasExactPhoto) {
                                  return (
                                    <span className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[10px] font-medium bg-amber-500/15 text-amber-600 dark:text-amber-400">
                                      <AlertTriangle className="w-2.5 h-2.5" />
                                      Missing exact article photo
                                    </span>
                                  );
                                }
                                if (scene.sourceArticleImageRights === 'rejected') {
                                  return (
                                    <span className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[10px] font-medium bg-red-500/15 text-red-600 dark:text-red-400">
                                      Rights rejected
                                    </span>
                                  );
                                }
                                if (scene.sourceArticleImageRights === 'rights_pending' && !design.scene_image_overrides?.[scene.id]) {
                                  return (
                                    <span className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[10px] font-medium bg-amber-500/15 text-amber-600 dark:text-amber-400">
                                      Rights pending
                                    </span>
                                  );
                                }
                                if (scene.sourceArticleImageRights === 'authorized') {
                                  return (
                                    <span className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[10px] font-medium bg-emerald-500/15 text-emerald-600 dark:text-emerald-400">
                                      Rights approved{scene.sourceArticleImageCredit ? ` · ${scene.sourceArticleImageCredit}` : ''}
                                    </span>
                                  );
                                }
                                return null;
                              })()}
                            </span>
                            <div className="flex items-center gap-2 text-[11px]">
                              <label className="text-slate-500">Duration (s)</label>
                              <input
                                type="number"
                                min={2}
                                max={60}
                                step={0.5}
                                value={scene.durationSeconds}
                                onClick={(e) => e.stopPropagation()}
                                onChange={(e) =>
                                  updateLocalScene(scene.id, { durationSeconds: Number(e.target.value) || 5 })
                                }
                                className="w-16 rounded border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#081225] px-2 py-1 text-xs font-mono"
                              />
                              {!isDemoMode && (
                                <>
                                  <button
                                    disabled={busy !== null}
                                    onClick={(e) => {
                                      e.stopPropagation();
                                      void handleSaveScene(scene);
                                    }}
                                    className="inline-flex items-center gap-1 text-[#1259E8] hover:underline disabled:opacity-45"
                                  >
                                    <Save className="w-3 h-3" />
                                    <span>Save</span>
                                  </button>
                                  <button
                                    disabled={busy !== null || scenes.length <= 1}
                                    onClick={(e) => {
                                      e.stopPropagation();
                                      void handleDeleteScene(scene.id);
                                    }}
                                    className="inline-flex items-center gap-1 text-red-500 hover:underline disabled:opacity-35"
                                  >
                                    <Trash2 className="w-3 h-3" />
                                  </button>
                                </>
                              )}
                            </div>
                          </div>

                          <div className="grid sm:grid-cols-2 gap-2.5">
                            <input
                              value={scene.headline}
                              onClick={(e) => e.stopPropagation()}
                              onChange={(e) => updateLocalScene(scene.id, { headline: e.target.value })}
                              placeholder="Scene headline"
                              className="rounded-lg border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#081225] px-3 py-1.5 text-xs font-medium"
                            />
                            <input
                              value={scene.sourceCredit}
                              onClick={(e) => e.stopPropagation()}
                              onChange={(e) => updateLocalScene(scene.id, { sourceCredit: e.target.value })}
                              placeholder="Source credit"
                              className="rounded-lg border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#081225] px-3 py-1.5 text-xs"
                            />
                          </div>

                          <input
                            value={scene.onScreenText}
                            onClick={(e) => e.stopPropagation()}
                            onChange={(e) => updateLocalScene(scene.id, { onScreenText: e.target.value })}
                            placeholder="Supporting on-screen text (kept separate from subtitles)"
                            className="w-full rounded-lg border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#081225] px-3 py-1.5 text-xs"
                          />

                          <textarea
                            rows={2}
                            value={scene.narrationText}
                            onClick={(e) => e.stopPropagation()}
                            onChange={(e) => updateLocalScene(scene.id, { narrationText: e.target.value })}
                            placeholder="Spoken narration for this scene"
                            className="w-full rounded-lg border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#081225] px-3 py-2 text-xs leading-relaxed"
                          />

                          <div className="flex items-center gap-2" onClick={(e) => e.stopPropagation()}>
                            <input
                              value={design.scene_image_overrides?.[scene.id] || ''}
                              onChange={(e) =>
                                updateDesign({
                                  scene_image_overrides: {
                                    ...(design.scene_image_overrides || {}),
                                    [scene.id]: e.target.value,
                                  },
                                })
                              }
                              placeholder="Optional scene image HTTPS URL override (defaults to article photo)"
                              className="flex-1 rounded-lg border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#081225] px-3 py-1.5 text-[11px] font-mono"
                            />
                            <label
                              className={`inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-slate-200 dark:border-[#1E325C] text-[11px] font-medium cursor-pointer hover:bg-slate-100 dark:hover:bg-[#132548] shrink-0 ${
                                busy === `upload-scene-${scene.id}` || isDemoMode ? 'opacity-45 pointer-events-none' : ''
                              }`}
                            >
                              {busy === `upload-scene-${scene.id}` ? <Loader2 className="w-3 h-3 animate-spin" /> : <Upload className="w-3 h-3" />}
                              <span>Upload</span>
                              <input
                                type="file"
                                accept="image/png,image/jpeg,image/webp"
                                className="hidden"
                                onChange={(e) => {
                                  const file = e.target.files?.[0];
                                  e.target.value = '';
                                  void handleUploadImage(file, 'scene', scene.id);
                                }}
                              />
                            </label>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                </div>
              )}

              {activeTab === 'audio' && (
                <div className="space-y-4">
                  {/* Language, Voice & Audio Mastering Controls */}
                  <div className="rounded-xl border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] p-5 grid sm:grid-cols-2 gap-4">
                    <div>
                      <label className="block text-xs font-medium text-slate-500 mb-1.5">Language</label>
                      <select
                        value={language}
                        onChange={(e) => {
                          const nextLang = e.target.value as LanguageCode;
                          setLanguage(nextLang);
                          const match = pickPreferredVoiceForLanguage(
                            voices,
                            nextLang,
                            activeWorkspace?.defaultAutomationVoiceId
                          );
                          if (match) setSelectedVoiceId(match.id);
                        }}
                        className="w-full rounded-lg border border-slate-300 dark:border-[#1E325C] bg-white dark:bg-[#081225] px-3 py-2 text-xs"
                      >
                        <option value="en">English (EN — Noto Sans)</option>
                        <option value="ta">Tamil (TA — Noto Sans Tamil)</option>
                        <option value="hi">Hindi (HI — Noto Sans Devanagari)</option>
                      </select>
                    </div>
                    <div>
                      <label className="block text-xs font-medium text-slate-500 mb-1.5">AI Voice (this video)</label>
                      <select
                        value={selectedVoiceId}
                        onChange={(e) => setSelectedVoiceId(e.target.value)}
                        className="w-full rounded-lg border border-slate-300 dark:border-[#1E325C] bg-white dark:bg-[#081225] px-3 py-2 text-xs"
                      >
                        {sortedVoices.map((v) => (
                          <option key={v.id} value={v.id}>
                            [{v.language.toUpperCase()}] {v.name} ({v.voice_id})
                          </option>
                        ))}
                      </select>
                      <div className="mt-1.5 flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-500">
                        <span>
                          Workspace default:{' '}
                          <span className="font-mono text-slate-700 dark:text-slate-300">
                            {getVoiceLabelById(voices, activeWorkspace?.defaultAutomationVoiceId)}
                          </span>
                        </span>
                        {canSetDefaultAutomationVoice && (
                          <button
                            type="button"
                            disabled={busy !== null}
                            onClick={() => void handleSetAsDefaultAutomationVoice()}
                            className="text-[#1259E8] font-medium hover:underline disabled:opacity-45"
                          >
                            {busy === 'default-voice' ? 'Saving default…' : 'Set as default automation voice'}
                          </button>
                        )}
                      </div>
                    </div>
                    <div>
                      <label className="block text-[11px] font-medium text-slate-500 mb-1">
                        Narration speed ({(design.narration_speed ?? 1.0).toFixed(2)}×)
                      </label>
                      <input
                        type="range"
                        min={0.8}
                        max={1.25}
                        step={0.05}
                        value={design.narration_speed ?? 1.0}
                        onChange={(e) => updateDesign({ narration_speed: Number(e.target.value) })}
                        className="w-full"
                      />
                    </div>
                    <div className="sm:col-span-2 flex flex-wrap gap-x-5 gap-y-2 pb-1">
                      <label className="inline-flex items-center gap-2 text-xs">
                        <input
                          type="checkbox"
                          checked={design.intro_enabled ?? false}
                          onChange={(e) => updateDesign({ intro_enabled: e.target.checked })}
                          className="rounded border-slate-300"
                        />
                        <span>Opening intro clip (0–2s)</span>
                      </label>
                      <label className="inline-flex items-center gap-2 text-xs">
                        <input
                          type="checkbox"
                          checked={design.intro_sound_enabled ?? false}
                          onChange={(e) => updateDesign({ intro_sound_enabled: e.target.checked })}
                          className="rounded border-slate-300"
                        />
                        <span>Intro &amp; headline sound sting</span>
                      </label>
                      <label className="inline-flex items-center gap-2 text-xs">
                        <input
                          type="checkbox"
                          checked={design.background_audio_enabled ?? true}
                          onChange={(e) => updateDesign({ background_audio_enabled: e.target.checked })}
                          className="rounded border-slate-300"
                        />
                        <span>Background audio (auto-ducked during speech)</span>
                      </label>
                      <label className="inline-flex items-center gap-2 text-xs">
                        <input
                          type="checkbox"
                          checked={design.outro_enabled ?? design.include_closing_card ?? true}
                          onChange={(e) =>
                            updateDesign({ outro_enabled: e.target.checked, include_closing_card: e.target.checked })
                          }
                          className="rounded border-slate-300"
                        />
                        <span>Outro closing sting</span>
                      </label>
                    </div>
                    <div>
                      <label className="block text-[11px] font-medium text-slate-500 mb-1">
                        Background audio volume ({Math.round((design.background_music_volume ?? 0.07) * 100)}% — 5–9% recommended)
                      </label>
                      <input
                        type="range"
                        min={0}
                        max={0.3}
                        step={0.01}
                        disabled={design.background_audio_enabled === false}
                        value={design.background_music_volume ?? 0.07}
                        onChange={(e) => updateDesign({ background_music_volume: Number(e.target.value) })}
                        className="w-full disabled:opacity-40"
                      />
                    </div>
                    <div className="sm:col-span-2">
                      <label className="block text-[11px] font-medium text-slate-500 mb-1">
                        Optional custom licensed background audio HTTPS URL (defaults to original IsmaNEWS bed)
                      </label>
                      <input
                        value={design.background_music_url || ''}
                        onChange={(e) => updateDesign({ background_music_url: e.target.value })}
                        placeholder="https://example.com/licensed-news-bed.mp3"
                        className="w-full rounded-lg border border-slate-300 dark:border-[#1E325C] bg-white dark:bg-[#081225] px-3 py-2 text-xs font-mono"
                      />
                      <p className="text-[11px] text-slate-500 mt-1">
                        Narration is loudness-normalized (-16 LUFS) with original broadcast stings, sidechain speech ducking, fade-out, and peak limiter.
                      </p>
                    </div>
                  </div>

                  {/* Subtitle Styling & Safe Area */}
                  <div className="rounded-xl border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] p-5 space-y-4">
                    <div className="flex items-center justify-between">
                      <div className="flex items-center gap-2 text-xs font-semibold">
                        <Subtitles className="w-4 h-4 text-[#1259E8]" />
                        <span>Safe-Area ASS Subtitles (Max 2 lines)</span>
                      </div>
                      {!isDemoMode && (
                        <button
                          disabled={busy !== null}
                          onClick={() => void handleGenerateDraftSubtitles()}
                          className="text-xs text-[#1259E8] hover:underline disabled:opacity-45"
                        >
                          {busy === 'subtitles' ? 'Generating…' : 'Refresh draft SRT'}
                        </button>
                      )}
                    </div>

                    <div className="grid sm:grid-cols-3 gap-4">
                      <div>
                        <label className="block text-[11px] font-medium text-slate-500 mb-1">
                          Subtitle font size ({effSubPx}px)
                        </label>
                        <input
                          type="range"
                          min={38}
                          max={54}
                          value={effSubPx}
                          onChange={(e) => updateDesign({ subtitle_font_size: Number(e.target.value) })}
                          className="w-full"
                        />
                      </div>
                      <div>
                        <label className="block text-[11px] font-medium text-slate-500 mb-1">Safe-area position</label>
                        <select
                          value={effSubPos}
                          onChange={(e) =>
                            updateDesign({ subtitle_position: e.target.value as VideoDesignSettings['subtitle_position'] })
                          }
                          className="w-full rounded-lg border border-slate-300 dark:border-[#1E325C] bg-white dark:bg-[#081225] px-3 py-2 text-xs"
                        >
                          <option value="upper_safe">Upper safe zone</option>
                          <option value="middle_safe">Lower-middle safe zone (recommended)</option>
                          <option value="lower_safe">Lower safe zone (above attribution)</option>
                        </select>
                      </div>
                      <div className="flex items-end">
                        <label className="inline-flex items-center gap-2 text-xs pb-2">
                          <input
                            type="checkbox"
                            checked={effHighlight}
                            onChange={(e) => updateDesign({ subtitle_highlight_enabled: e.target.checked })}
                            className="rounded border-slate-300"
                          />
                          <span>Highlight active word in accent color</span>
                        </label>
                      </div>
                    </div>

                    <pre className="max-h-44 overflow-auto rounded-lg border border-slate-200 dark:border-[#1E325C] bg-slate-50 dark:bg-[#081225] p-3 text-[11px] font-mono leading-relaxed whitespace-pre-wrap text-slate-600 dark:text-slate-300">
                      {project.subtitlesSrt || 'No SRT subtitles yet. Click "Refresh draft SRT" for a pacing preview; exact WordBoundary ASS subtitles are burned in during rendering by workers/video_worker.py.'}
                    </pre>
                  </div>
                </div>
              )}
            </div>
          </div>
        </>
      )}
    </div>
  );
}
