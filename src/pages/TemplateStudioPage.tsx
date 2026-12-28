import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { Canvas, Textbox, type FabricObject } from 'fabric';
import {
  AlertTriangle,
  AlignCenter,
  AlignLeft,
  AlignRight,
  ArrowDownToLine,
  ArrowUpToLine,
  ChevronDown,
  ChevronUp,
  CloudUpload,
  Download,
  Eye,
  Grid,
  History,
  Image as ImageIcon,
  Maximize2,
  Newspaper,
  Redo2,
  RotateCcw,
  Save,
  Trash2,
  Type,
  Undo2,
  X,
  ZoomIn,
  ZoomOut,
} from 'lucide-react';
import { toast } from 'sonner';
import {
  buildNewsGraphicCanvas,
  type StudioGraphicContent,
  type StudioStyleState,
} from '../components/templateStudio/buildFabricLayout';
import {
  FORMAT_DIMENSIONS,
  ISMANEWS_V2_TEMPLATES,
  NEWS_TEMPLATES_10,
  isLightHex,
  selectTemplateForCategory,
} from '../data/newsTemplates';
import { extractApiError, newspilotApi, unwrapList } from '../services/api';
import { mapApiArticle, mapApiMediaAsset, mapApiTemplate, useAppStore } from '../stores/useAppStore';
import type { ContentTemplate, LanguageCode, NewsArticle } from '../types';

interface TemplateVersionItem {
  id: string;
  version_number: number;
  change_note: string;
  created_by_email: string;
  created_at: string;
  canvas_json: Record<string, unknown>;
}

const MAX_HISTORY = 25;

function formatIstDateOnly(iso?: string): string {
  const date = iso ? new Date(iso) : new Date();
  if (Number.isNaN(date.getTime())) return '';
  return new Intl.DateTimeFormat('en-IN', {
    day: '2-digit',
    month: 'short',
    year: 'numeric',
    timeZone: 'Asia/Kolkata',
  }).format(date);
}

function getHonestKicker(article: NewsArticle): string {
  const isVerified =
    (article.editorialStatus === 'approved' && !article.isSensitive) ||
    (article.verificationStatus === 'multiple_sources' &&
      !article.isSensitive &&
      article.corroboratingSources.filter((s) => s.supports).length >= 2);
  if (isVerified) return 'VERIFIED BRIEF';
  if (article.isSensitive && article.editorialStatus !== 'approved') return 'NEEDS REVIEW';
  if (article.verificationStatus === 'conflicting_reports') return 'DEVELOPING · CONFLICTING';
  if (article.verificationStatus === 'needs_human_review') return 'NEEDS REVIEW';
  if (article.verificationStatus === 'single_source') return 'SINGLE SOURCE';
  return 'EDITORIAL DRAFT';
}

function buildContentFromArticle(
  article: NewsArticle,
  lang: LanguageCode,
  brandName: string,
  logoUrl: string
): { content: StudioGraphicContent; warning: string | null } {
  const chosenSummary = article.summaries[lang] ?? article.summaries.en;
  let warning: string | null = null;
  if (!article.summaries[lang] && article.summaries.en && lang !== 'en') {
    warning = `No saved ${lang.toUpperCase()} AI summary found; using saved EN summary.`;
  } else if (!chosenSummary) {
    warning = `No saved ${lang.toUpperCase()} AI summary yet; populated directly from article title and excerpt.`;
  }
  const catLabel = (article.category || 'world').replace(/_/g, ' ');
  return {
    content: {
      headline: chosenSummary?.headline?.trim() || article.title,
      summary: chosenSummary?.summary?.trim() || article.excerpt,
      category: catLabel,
      region: article.region || 'Global',
      badge: catLabel.toUpperCase(),
      kicker: getHonestKicker(article),
      date: formatIstDateOnly(article.publishedAt),
      source: article.publisher || 'Source',
      brandName: brandName || 'IsmaNews',
      logoUrl: logoUrl || '',
    },
    warning,
  };
}

export function TemplateStudioPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const {
    templates,
    articles,
    brandKit,
    isDemoMode,
    saveTemplate,
    upsertTemplate,
    removeTemplateLocal,
    upsertArticle,
    workspaces,
    activeWorkspaceId,
    addMediaAsset,
  } = useAppStore();

  const activeWorkspace = workspaces.find((w) => w.id === activeWorkspaceId) ?? workspaces[0];
  const canManageActivation =
    !isDemoMode &&
    Boolean(
      activeWorkspace &&
        (activeWorkspace.role?.toLowerCase() === 'owner' ||
          activeWorkspace.role?.toLowerCase() === 'admin')
    );

  const availableTemplates = useMemo(() => {
    const base = templates.length > 0 ? templates : NEWS_TEMPLATES_10;
    const seenNames = new Set(base.map((t) => t.name.toLowerCase()));
    const missingV2 = ISMANEWS_V2_TEMPLATES.filter((t) => !seenNames.has(t.name.toLowerCase()));
    return [...base, ...missingV2];
  }, [templates]);

  const queryArticleId = searchParams.get('articleId') || '';
  const queryLang = (searchParams.get('lang') as LanguageCode) || '';
  const initialLang: LanguageCode = ['en', 'ta', 'hi'].includes(queryLang) ? queryLang : 'en';

  const [selectedTemplateId, setSelectedTemplateId] = useState<string>(availableTemplates[0]?.id || NEWS_TEMPLATES_10[0].id);
  const [selectedArticleId, setSelectedArticleId] = useState<string>(queryArticleId);
  const [language, setLanguage] = useState<LanguageCode>(initialLang);
  const [articleLoading, setArticleLoading] = useState(false);
  const [articleWarning, setArticleWarning] = useState<string | null>(null);
  const [loadedArticle, setLoadedArticle] = useState<NewsArticle | null>(null);

  const activeTemplate: ContentTemplate =
    availableTemplates.find((t) => t.id === selectedTemplateId) ?? availableTemplates[0] ?? NEWS_TEMPLATES_10[0];

  const [templateName, setTemplateName] = useState(activeTemplate.name);
  const [format, setFormat] = useState<ContentTemplate['format']>(activeTemplate.format);
  const [layoutVariant, setLayoutVariant] = useState(activeTemplate.layoutVariant || 'daily_brief');
  const [badgeText, setBadgeText] = useState(activeTemplate.badgeText || activeTemplate.category.replace(/_/g, ' ').toUpperCase());
  const [kickerText, setKickerText] = useState(activeTemplate.kickerText);
  const [headlineText, setHeadlineText] = useState(queryArticleId ? '' : activeTemplate.headlineSample);
  const [summaryText, setSummaryText] = useState(queryArticleId ? '' : activeTemplate.summarySample);
  const [dateText, setDateText] = useState(formatIstDateOnly());
  const [sourceText, setSourceText] = useState(brandKit.brandName || 'Verified Source');
  const [brandNameText, setBrandNameText] = useState(brandKit.brandName || 'IsmaNews');
  const [logoUrl, setLogoUrl] = useState(brandKit.logoUrl || '');
  const [accentColor, setAccentColor] = useState(activeTemplate.accentColor);
  const [secondaryColor, setSecondaryColor] = useState(activeTemplate.secondaryColor || activeTemplate.accentColor);
  const [bgColor, setBgColor] = useState(activeTemplate.bgColor);
  const [bgGradientEnd, setBgGradientEnd] = useState(activeTemplate.bgGradientEnd || '');
  const [textColor, setTextColor] = useState(activeTemplate.textColor);
  const [mutedColor, setMutedColor] = useState(activeTemplate.mutedColor || (isLightHex(activeTemplate.bgColor) ? '#475569' : '#94A3B8'));
  const [headlineFontSize, setHeadlineFontSize] = useState(activeTemplate.headlineFontSize || 80);
  const [summaryFontSize, setSummaryFontSize] = useState(activeTemplate.summaryFontSize || 36);
  const [regionText, setRegionText] = useState('');
  const [showLogo, setShowLogo] = useState(activeTemplate.showLogo ?? true);
  const [showDate, setShowDate] = useState(activeTemplate.showDate ?? true);
  const [showSource, setShowSource] = useState(activeTemplate.showSource ?? true);
  const [showBreakingLabel, setShowBreakingLabel] = useState(
    activeTemplate.showBreakingLabel ?? activeTemplate.category === 'breaking'
  );
  const [logoPlacement, setLogoPlacement] = useState<'top_left' | 'top_right' | 'top_center'>(
    activeTemplate.logoPlacement || 'top_left'
  );
  const [photoCrop, setPhotoCrop] = useState<'center' | 'top' | 'bottom' | 'face_bias'>(
    activeTemplate.photoCrop || 'center'
  );
  const [subtitleStyle, setSubtitleStyle] = useState<'clean_box' | 'minimal_shadow' | 'high_contrast'>(
    activeTemplate.subtitleStyle || 'clean_box'
  );
  const [transitionStyle, setTransitionStyle] = useState<'crossfade' | 'slide' | 'fade' | 'cut'>(
    activeTemplate.transitionStyle || 'crossfade'
  );
  const [introOutroStyle, setIntroOutroStyle] = useState<'broadcast_sting' | 'minimal_fade' | 'none'>(
    activeTemplate.introOutroStyle || 'broadcast_sting'
  );
  const [footerAttribution, setFooterAttribution] = useState(
    activeTemplate.footerAttribution || 'IsmaNEWS · Verified Source'
  );
  const [activating, setActivating] = useState(false);
  const [rollingBackVersion, setRollingBackVersion] = useState<number | null>(null);
  const [showSafeGuides, setShowSafeGuides] = useState(false);

  // Canvas viewport & zoom state (scales CSS wrapper ONLY — never mutates Fabric object coordinates)
  const viewportRef = useRef<HTMLDivElement | null>(null);
  const canvasElRef = useRef<HTMLCanvasElement | null>(null);
  const fabricRef = useRef<Canvas | null>(null);
  const safeGuideRef = useRef<FabricObject | null>(null);
  const [fitScale, setFitScale] = useState(0.42);
  const [zoomFactor, setZoomFactor] = useState(1);

  // Overflow & fitted font metadata
  const [fitInfo, setFitInfo] = useState<{
    headlineSize: number;
    summarySize: number;
    headlineOverflow: boolean;
    summaryOverflow: boolean;
  }>({ headlineSize: 60, summarySize: 32, headlineOverflow: false, summaryOverflow: false });

  // Active selected Fabric object & history
  const [hasSelection, setHasSelection] = useState(false);
  const [isTextSelected, setIsTextSelected] = useState(false);
  const [activeTextFontSize, setActiveTextFontSize] = useState(32);
  const [activeTextColor, setActiveTextColor] = useState('#FFFFFF');
  const [activeTextBold, setActiveTextBold] = useState(false);
  const historyRef = useRef<string[]>([]);
  const historyIndexRef = useRef(-1);
  const restoringHistoryRef = useRef(false);
  const [historyMeta, setHistoryMeta] = useState({ canUndo: false, canRedo: false });

  // Async actions & modals
  const [saving, setSaving] = useState(false);
  const [generating, setGenerating] = useState(false);
  const [renderingPreview, setRenderingPreview] = useState(false);
  const [serverPreview, setServerPreview] = useState<{ url: string; width: string; height: string; overflow: boolean } | null>(null);
  const [lastGeneratedAssetId, setLastGeneratedAssetId] = useState<string | null>(null);
  const [versionsOpen, setVersionsOpen] = useState(false);
  const [versions, setVersions] = useState<TemplateVersionItem[]>([]);
  const [versionsLoading, setVersionsLoading] = useState(false);
  const [autoMatchedArticleId, setAutoMatchedArticleId] = useState<string>('');

  const logicalDims = FORMAT_DIMENSIONS[format] ?? FORMAT_DIMENSIONS['1080x1350'];
  const effectiveScale = Math.max(0.2, Math.min(1.5, fitScale * zoomFactor));

  const sensitiveBlocked = Boolean(
    loadedArticle && loadedArticle.isSensitive && loadedArticle.editorialStatus !== 'approved'
  );

  // Measure preview container to compute CSS fitScale
  useEffect(() => {
    const el = viewportRef.current;
    if (!el) return;
    const measure = () => {
      const availW = Math.max(240, el.clientWidth - 40);
      const availH = Math.max(320, Math.min(720, window.innerHeight - 250));
      const scale = Math.min(availW / logicalDims.width, availH / logicalDims.height, 0.72);
      setFitScale(scale);
    };
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, [logicalDims.width, logicalDims.height]);

  // Apply template visual settings (without wiping real article text when an article is loaded!)
  const applyTemplateToStyle = useCallback(
    (tpl: ContentTemplate, preserveArticleText: boolean) => {
      setTemplateName(tpl.name);
      setFormat(tpl.format);
      setLayoutVariant(tpl.layoutVariant || 'daily_brief');
      setAccentColor(tpl.accentColor);
      setSecondaryColor(tpl.secondaryColor || tpl.accentColor);
      setBgColor(tpl.bgColor);
      setBgGradientEnd(tpl.bgGradientEnd || '');
      setTextColor(tpl.textColor);
      setMutedColor(tpl.mutedColor || (isLightHex(tpl.bgColor) ? '#475569' : '#94A3B8'));
      setHeadlineFontSize(tpl.headlineFontSize || 80);
      setSummaryFontSize(tpl.summaryFontSize || 36);
      setShowLogo(tpl.showLogo ?? true);
      setShowDate(tpl.showDate ?? true);
      setShowSource(tpl.showSource ?? true);
      setShowBreakingLabel(tpl.showBreakingLabel ?? tpl.category === 'breaking');
      setLogoPlacement(tpl.logoPlacement || 'top_left');
      setPhotoCrop(tpl.photoCrop || 'center');
      setSubtitleStyle(tpl.subtitleStyle || 'clean_box');
      setTransitionStyle(tpl.transitionStyle || 'crossfade');
      setIntroOutroStyle(tpl.introOutroStyle || 'broadcast_sting');
      setFooterAttribution(tpl.footerAttribution || 'IsmaNEWS · Verified Source');
      if (!preserveArticleText) {
        setBadgeText(tpl.badgeText || tpl.category.replace(/_/g, ' ').toUpperCase());
        setKickerText(tpl.kickerText);
        setHeadlineText(tpl.headlineSample);
        setSummaryText(tpl.summarySample);
        setLanguage(tpl.language);
      }
    },
    []
  );

  // Sync query param changes when navigating from News Editorial or Media Library
  useEffect(() => {
    const qId = searchParams.get('articleId') || '';
    const qLang = (searchParams.get('lang') as LanguageCode) || '';
    if (qId && qId !== selectedArticleId) {
      setSelectedArticleId(qId);
    }
    if (qLang && ['en', 'ta', 'hi'].includes(qLang) && qLang !== language) {
      setLanguage(qLang);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchParams]);

  // Fetch real article + AI summaries whenever selectedArticleId changes
  useEffect(() => {
    let cancelled = false;
    if (!selectedArticleId) {
      setLoadedArticle(null);
      setArticleWarning(null);
      return;
    }

    const applyArticle = (art: NewsArticle, targetLang: LanguageCode) => {
      if (cancelled) return;
      setLoadedArticle(art);
      const populated = buildContentFromArticle(
        art,
        targetLang,
        brandKit.brandName || 'IsmaNews',
        brandKit.logoUrl || ''
      );
      setHeadlineText(populated.content.headline);
      setSummaryText(populated.content.summary);
      setBadgeText(populated.content.badge);
      setKickerText(populated.content.kicker);
      setRegionText(populated.content.region || '');
      setDateText(populated.content.date);
      setSourceText(populated.content.source);
      setBrandNameText(populated.content.brandName);
      setLogoUrl(populated.content.logoUrl);
      setArticleWarning(populated.warning);

      // Auto-select matching template ONCE per article load
      if (autoMatchedArticleId !== art.id) {
        const matched = selectTemplateForCategory(art.category, availableTemplates);
        if (matched) {
          setSelectedTemplateId(matched.id);
          applyTemplateToStyle(matched, true);
        }
        setAutoMatchedArticleId(art.id);
      }
    };

    const existing = articles.find((a) => a.id === selectedArticleId);
    if (isDemoMode) {
      if (existing) {
        applyArticle(existing, language);
      } else {
        setArticleWarning('Selected article was not found in Demo Mode.');
      }
      return;
    }

    setArticleLoading(true);
    setArticleWarning(null);
    newspilotApi.news
      .detail(selectedArticleId)
      .then((resp) => {
        const mapped = mapApiArticle(resp.data as Record<string, unknown>);
        upsertArticle(mapped);
        applyArticle(mapped, language);
      })
      .catch((err) => {
        if (cancelled) return;
        if (existing) {
          applyArticle(existing, language);
          setArticleWarning('Could not refresh latest summary from Django; showing loaded article data.');
        } else {
          toast.error(extractApiError(err, 'Failed to load article from Django.').message);
          setArticleWarning('Could not load this article from Django.');
        }
      })
      .finally(() => {
        if (!cancelled) setArticleLoading(false);
      });

    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedArticleId, isDemoMode]);

  // Re-populate headline/summary when switching EN / TA / HI for an active article
  useEffect(() => {
    if (!loadedArticle) return;
    const populated = buildContentFromArticle(
      loadedArticle,
      language,
      brandKit.brandName || brandNameText || 'IsmaNews',
      brandKit.logoUrl || logoUrl || ''
    );
    setHeadlineText(populated.content.headline);
    setSummaryText(populated.content.summary);
    setArticleWarning(populated.warning);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [language]);

  // Push snapshot to Undo/Redo stack
  const pushHistory = useCallback(() => {
    const canvas = fabricRef.current;
    if (!canvas || restoringHistoryRef.current) return;
    const snapshot = JSON.stringify(canvas.toJSON());
    const trimmed = historyRef.current.slice(0, historyIndexRef.current + 1);
    if (trimmed[trimmed.length - 1] === snapshot) return;
    trimmed.push(snapshot);
    if (trimmed.length > MAX_HISTORY) trimmed.shift();
    historyRef.current = trimmed;
    historyIndexRef.current = trimmed.length - 1;
    setHistoryMeta({
      canUndo: historyIndexRef.current > 0,
      canRedo: false,
    });
  }, []);

  const syncSelectionInspector = useCallback(() => {
    const canvas = fabricRef.current;
    if (!canvas) {
      setHasSelection(false);
      setIsTextSelected(false);
      return;
    }
    const active = canvas.getActiveObject();
    if (!active) {
      setHasSelection(false);
      setIsTextSelected(false);
      return;
    }
    setHasSelection(true);
    if (active instanceof Textbox || active.type === 'textbox' || active.type === 'i-text') {
      const tb = active as Textbox;
      setIsTextSelected(true);
      setActiveTextFontSize(Math.round(tb.fontSize || 32));
      setActiveTextColor(typeof tb.fill === 'string' ? tb.fill : '#FFFFFF');
      setActiveTextBold(tb.fontWeight === 'bold' || Number(tb.fontWeight) >= 700);
    } else {
      setIsTextSelected(false);
    }
  }, []);

  // Initialize Fabric.js canvas once
  useEffect(() => {
    if (!canvasElRef.current) return;
    const canvas = new Canvas(canvasElRef.current, {
      width: 1080,
      height: 1350,
      preserveObjectStacking: true,
      backgroundColor: '#0F1624',
    });
    fabricRef.current = canvas;

    canvas.on('selection:created', syncSelectionInspector);
    canvas.on('selection:updated', syncSelectionInspector);
    canvas.on('selection:cleared', syncSelectionInspector);
    canvas.on('object:modified', pushHistory);
    canvas.on('text:changed', pushHistory);

    return () => {
      canvas.dispose();
      fabricRef.current = null;
    };
  }, [pushHistory, syncSelectionInspector]);

  // Rebuild canvas layout cleanly whenever content or style properties change
  useEffect(() => {
    const canvas = fabricRef.current;
    if (!canvas) return;
    let cancelled = false;

    const content: StudioGraphicContent = {
      headline: headlineText,
      summary: summaryText,
      category: activeTemplate.category,
      region: regionText,
      badge: badgeText,
      kicker: kickerText,
      date: dateText,
      source: sourceText,
      brandName: brandNameText || brandKit.brandName || 'IsmaNews',
      logoUrl: logoUrl || brandKit.logoUrl || '',
    };
    const style: StudioStyleState = {
      layoutVariant,
      format,
      language,
      bgColor,
      bgGradientEnd: bgGradientEnd || undefined,
      accentColor,
      secondaryColor,
      textColor,
      mutedColor,
      headlineFontSize,
      summaryFontSize,
      showLogo,
      showDate,
      showSource,
    };

    void buildNewsGraphicCanvas(canvas, content, style, showSafeGuides).then((result) => {
      if (cancelled) return;
      safeGuideRef.current = result.safeGuideRect;
      setFitInfo({
        headlineSize: result.usedHeadlineFontSize,
        summarySize: result.usedSummaryFontSize,
        headlineOverflow: result.headlineOverflow,
        summaryOverflow: result.summaryOverflow,
      });
      // Reset history cleanly to the freshly built base state
      const baseJson = JSON.stringify(canvas.toJSON());
      historyRef.current = [baseJson];
      historyIndexRef.current = 0;
      setHistoryMeta({ canUndo: false, canRedo: false });
      setHasSelection(false);
      setIsTextSelected(false);
    });

    return () => {
      cancelled = true;
    };
  }, [
    headlineText,
    summaryText,
    badgeText,
    kickerText,
    dateText,
    sourceText,
    brandNameText,
    logoUrl,
    brandKit.brandName,
    brandKit.logoUrl,
    activeTemplate.category,
    layoutVariant,
    format,
    language,
    bgColor,
    bgGradientEnd,
    regionText,
    accentColor,
    secondaryColor,
    textColor,
    mutedColor,
    headlineFontSize,
    summaryFontSize,
    showLogo,
    showDate,
    showSource,
    showSafeGuides,
  ]);

  // Toggle safe guide visibility without triggering full canvas rebuild
  useEffect(() => {
    const guide = safeGuideRef.current;
    const canvas = fabricRef.current;
    if (guide && canvas) {
      guide.set('visible', showSafeGuides);
      canvas.renderAll();
    }
  }, [showSafeGuides]);

  const handleUndo = async () => {
    const canvas = fabricRef.current;
    if (!canvas || historyIndexRef.current <= 0) return;
    historyIndexRef.current -= 1;
    restoringHistoryRef.current = true;
    try {
      await canvas.loadFromJSON(JSON.parse(historyRef.current[historyIndexRef.current]));
      canvas.renderAll();
    } finally {
      restoringHistoryRef.current = false;
      setHistoryMeta({
        canUndo: historyIndexRef.current > 0,
        canRedo: historyIndexRef.current < historyRef.current.length - 1,
      });
      syncSelectionInspector();
    }
  };

  const handleRedo = async () => {
    const canvas = fabricRef.current;
    if (!canvas || historyIndexRef.current >= historyRef.current.length - 1) return;
    historyIndexRef.current += 1;
    restoringHistoryRef.current = true;
    try {
      await canvas.loadFromJSON(JSON.parse(historyRef.current[historyIndexRef.current]));
      canvas.renderAll();
    } finally {
      restoringHistoryRef.current = false;
      setHistoryMeta({
        canUndo: historyIndexRef.current > 0,
        canRedo: historyIndexRef.current < historyRef.current.length - 1,
      });
      syncSelectionInspector();
    }
  };

  const handleAlign = (mode: 'left' | 'center' | 'right' | 'top' | 'middle' | 'bottom') => {
    const canvas = fabricRef.current;
    const obj = canvas?.getActiveObject();
    if (!canvas || !obj) return;
    const w = logicalDims.width;
    const h = logicalDims.height;
    const objW = obj.getScaledWidth();
    const objH = obj.getScaledHeight();
    if (mode === 'left') obj.set('left', 72);
    if (mode === 'center') obj.set('left', (w - objW) / 2);
    if (mode === 'right') obj.set('left', w - 72 - objW);
    if (mode === 'top') obj.set('top', 72);
    if (mode === 'middle') obj.set('top', (h - objH) / 2);
    if (mode === 'bottom') obj.set('top', h - 72 - objH);
    obj.setCoords();
    canvas.renderAll();
    pushHistory();
  };

  const handleLayerOrder = (dir: 'forward' | 'backward' | 'front' | 'back') => {
    const canvas = fabricRef.current;
    const obj = canvas?.getActiveObject();
    if (!canvas || !obj) return;
    if (dir === 'forward') canvas.bringObjectForward(obj);
    if (dir === 'backward') canvas.sendObjectBackwards(obj);
    if (dir === 'front') canvas.bringObjectToFront(obj);
    if (dir === 'back') canvas.sendObjectToBack(obj);
    canvas.renderAll();
    pushHistory();
  };

  const handleAddText = () => {
    const canvas = fabricRef.current;
    if (!canvas) return;
    const tb = new Textbox('Editable note', {
      left: 72,
      top: logicalDims.height - 260,
      width: 420,
      fontSize: 30,
      fill: textColor,
      fontFamily: '"DM Sans", "Noto Sans Tamil", "Noto Sans Devanagari", sans-serif',
      fontWeight: 600,
    });
    canvas.add(tb);
    canvas.setActiveObject(tb);
    canvas.renderAll();
    pushHistory();
    syncSelectionInspector();
  };

  const handleDeleteSelected = () => {
    const canvas = fabricRef.current;
    const obj = canvas?.getActiveObject();
    if (!canvas || !obj) return;
    canvas.remove(obj);
    canvas.discardActiveObject();
    canvas.renderAll();
    pushHistory();
    syncSelectionInspector();
  };

  const updateActiveTextProp = (patch: Partial<{ fontSize: number; fill: string; fontWeight: number | string; textAlign: string }>) => {
    const canvas = fabricRef.current;
    const obj = canvas?.getActiveObject();
    if (!canvas || !obj) return;
    obj.set(patch as Record<string, unknown>);
    canvas.renderAll();
    pushHistory();
    syncSelectionInspector();
  };

  const handleApplyBrandColors = () => {
    setAccentColor(brandKit.accentColor || '#3B82F6');
    setBgColor(brandKit.backgroundColor || '#0F1624');
    setSecondaryColor(brandKit.secondaryColor || '#151E30');
    setTextColor(isLightHex(brandKit.backgroundColor || '#0F1624') ? '#0F172A' : '#F8FAFC');
    setMutedColor(isLightHex(brandKit.backgroundColor || '#0F1624') ? '#475569' : '#94A3B8');
    setBrandNameText(brandKit.brandName || 'IsmaNews');
    setLogoUrl(brandKit.logoUrl || '');
    toast.success('Applied workspace Brand Kit styling.');
  };

  const handleExportClientPng = () => {
    const canvas = fabricRef.current;
    if (!canvas) return;
    const guide = safeGuideRef.current;
    const prevGuideVis = guide?.visible;
    if (guide) guide.set('visible', false);
    canvas.discardActiveObject();
    canvas.renderAll();
    // multiplier: 1 guarantees exact logical resolution (1080×1350, 1080×1080, or 1080×1920)
    const dataUrl = canvas.toDataURL({ format: 'png', multiplier: 1 });
    if (guide && prevGuideVis) {
      guide.set('visible', true);
      canvas.renderAll();
    }
    const a = document.createElement('a');
    a.href = dataUrl;
    const slug = (loadedArticle ? loadedArticle.title : templateName)
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, '-')
      .replace(/^-|-$/g, '')
      .slice(0, 48);
    a.download = `${slug || 'ismanews-graphic'}-${logicalDims.width}x${logicalDims.height}.png`;
    a.click();
    toast.success(`Downloaded exact ${logicalDims.width}×${logicalDims.height} PNG.`);
  };

  const buildCanvasJsonPayload = () => ({
    layoutVariant,
    badgeText,
    kickerText,
    accentColor,
    secondaryColor,
    bgColor,
    bgGradientEnd: bgGradientEnd || undefined,
    textColor,
    mutedColor,
    headlineFontSize,
    summaryFontSize,
    showLogo,
    showDate,
    showSource,
    brandLogoUrl: logoUrl,
    safeMargin: 72,
    headlineSample: headlineText,
    summarySample: summaryText,
    showBreakingLabel,
    logoPlacement,
    photoCrop,
    subtitleStyle,
    transitionStyle,
    introOutroStyle,
    footerAttribution,
    fabricObjects: fabricRef.current ? fabricRef.current.toJSON() : undefined,
  });

  const handleSaveTemplate = async () => {
    const payload = {
      name: templateName.trim() || activeTemplate.name,
      category: activeTemplate.category,
      format,
      language,
      canvas_json: buildCanvasJsonPayload(),
    };

    if (isDemoMode) {
      saveTemplate({
        ...activeTemplate,
        name: payload.name,
        format,
        language,
        layoutVariant,
        badgeText,
        kickerText,
        accentColor,
        secondaryColor,
        bgColor,
        bgGradientEnd: bgGradientEnd || undefined,
        textColor,
        mutedColor,
        headlineFontSize,
        summaryFontSize,
        showLogo,
        showDate,
        showSource,
        brandLogoUrl: logoUrl,
        headlineSample: headlineText,
        summarySample: summaryText,
      });
      toast.message(`Saved "${payload.name}" in Demo Mode.`);
      return;
    }

    setSaving(true);
    try {
      const canUpdate = !activeTemplate.isSystemPreset && !activeTemplate.id.startsWith('preset-');
      const resp = canUpdate
        ? await newspilotApi.templates.update(activeTemplate.id, payload)
        : await newspilotApi.templates.create(payload);
      const saved = mapApiTemplate(resp.data as Record<string, unknown>);
      upsertTemplate(saved);
      setSelectedTemplateId(saved.id);
      toast.success(`Saved "${saved.name}" (v${saved.version}) to Django.`);
    } catch (err) {
      toast.error(extractApiError(err, 'Failed to save template.').message);
    } finally {
      setSaving(false);
    }
  };

  const handleDeleteTemplate = async () => {
    if (isDemoMode || activeTemplate.isSystemPreset || activeTemplate.id.startsWith('preset-')) return;
    setSaving(true);
    try {
      await newspilotApi.templates.remove(activeTemplate.id);
      removeTemplateLocal(activeTemplate.id);
      const nextTpl = availableTemplates.find((t) => t.id !== activeTemplate.id) ?? NEWS_TEMPLATES_10[0];
      setSelectedTemplateId(nextTpl.id);
      applyTemplateToStyle(nextTpl, Boolean(loadedArticle));
      toast.success('Template deleted.');
    } catch (err) {
      toast.error(extractApiError(err, 'Failed to delete template.').message);
    } finally {
      setSaving(false);
    }
  };

  const handleLoadVersions = async () => {
    if (isDemoMode || activeTemplate.isSystemPreset || activeTemplate.id.startsWith('preset-')) {
      toast.info('Save a workspace copy of this preset to track version history.');
      return;
    }
    setVersionsOpen(true);
    setVersionsLoading(true);
    try {
      const resp = await newspilotApi.templates.versions(activeTemplate.id);
      setVersions(unwrapList<TemplateVersionItem>(resp.data));
    } catch (err) {
      toast.error(extractApiError(err, 'Failed to load version history.').message);
    } finally {
      setVersionsLoading(false);
    }
  };

  const handleToggleActivateTemplate = async () => {
    const nextActive = !(activeTemplate.isActive ?? !activeTemplate.templateSuite);
    if (isDemoMode || activeTemplate.id.startsWith('preset-') || activeTemplate.id.startsWith('v2-')) {
      toast.info('Save or load this template from a connected Django workspace to activate it for future posts.');
      return;
    }
    if (!canManageActivation) {
      toast.error('Only Workspace Owners and Admins can activate or deactivate broadcast templates.');
      return;
    }
    setActivating(true);
    try {
      const resp = await newspilotApi.templates.activate(activeTemplate.id, nextActive);
      const data = resp.data as { is_active?: boolean };
      upsertTemplate({ ...activeTemplate, isActive: Boolean(data?.is_active ?? nextActive) });
      toast.success(
        nextActive
          ? `"${activeTemplate.name}" activated for future content only.`
          : `"${activeTemplate.name}" set inactive. Published content is unchanged.`
      );
    } catch (err) {
      toast.error(extractApiError(err, 'Failed to update template activation status.').message);
    } finally {
      setActivating(false);
    }
  };

  const handleRollbackVersion = async (versionNumber: number) => {
    if (isDemoMode || activeTemplate.isSystemPreset || activeTemplate.id.startsWith('preset-') || activeTemplate.id.startsWith('v2-')) {
      toast.info('Rollback requires a saved workspace template.');
      return;
    }
    if (!canManageActivation) {
      toast.error('Only Workspace Owners and Admins can roll back templates.');
      return;
    }
    setRollingBackVersion(versionNumber);
    try {
      const resp = await newspilotApi.templates.rollback(activeTemplate.id, versionNumber);
      const data = resp.data as { template?: Record<string, unknown>; new_version?: number };
      if (data.template) {
        const mapped = mapApiTemplate(data.template);
        upsertTemplate(mapped);
        applyTemplateToStyle(mapped, Boolean(loadedArticle));
      }
      setVersionsOpen(false);
      toast.success(`Rolled back to v${versionNumber} (saved as v${data.new_version ?? '?'} for future content only).`);
    } catch (err) {
      toast.error(extractApiError(err, 'Failed to roll back template version.').message);
    } finally {
      setRollingBackVersion(null);
    }
  };

  const handleServerRenderPreview = async () => {
    if (isDemoMode) {
      toast.info('Server Pillow rendering requires signing in to Django.');
      return;
    }
    setRenderingPreview(true);
    try {
      const resp = await newspilotApi.templates.renderPng(activeTemplate.id, {
        format,
        language,
        brand_accent: accentColor,
        canvas_json: buildCanvasJsonPayload(),
        context: {
          headline: headlineText,
          summary: summaryText,
          category: activeTemplate.category,
          region: regionText,
          badge: badgeText,
          kicker: kickerText,
          date: dateText,
          source: sourceText,
          brand_name: brandNameText,
          logo_url: logoUrl,
        },
        brand_kit: {
          brand_name: brandKit.brandName,
          accent_color: brandKit.accentColor,
          secondary_color: brandKit.secondaryColor,
          logo_url: brandKit.logoUrl,
        },
      });
      const blob = resp.data as Blob;
      const url = URL.createObjectURL(blob);
      const width = String(resp.headers['x-image-width'] || logicalDims.width);
      const height = String(resp.headers['x-image-height'] || logicalDims.height);
      const overflow = String(resp.headers['x-overflow-warning'] || 'false') === 'true';
      setServerPreview((prev) => {
        if (prev?.url) URL.revokeObjectURL(prev.url);
        return { url, width, height, overflow };
      });
    } catch (err) {
      toast.error(extractApiError(err, 'Server Pillow preview failed.').message);
    } finally {
      setRenderingPreview(false);
    }
  };

  const handleGenerateAndSaveToMedia = async () => {
    if (!loadedArticle) {
      toast.error('Select a real news article first to generate and save a graphic.');
      return;
    }
    if (sensitiveBlocked) {
      toast.error('Sensitive story must be approved by a human editor in Editorial Newsroom before generation.');
      return;
    }
    if (isDemoMode) {
      toast.info('Cloudinary upload and database persistence require signing in to Django.');
      return;
    }
    setGenerating(true);
    try {
      const payload = {
        article_id: loadedArticle.id,
        language,
        format,
        template_id: activeTemplate.id,
        canvas_json: buildCanvasJsonPayload(),
        overrides: {
          headline: headlineText,
          summary: summaryText,
          badge: badgeText,
          region: regionText,
          kicker: kickerText,
          date: dateText,
          source: sourceText,
          brand_name: brandNameText,
          logo_url: logoUrl,
        },
        upload_to_cloudinary: true,
      };
      const resp = await newspilotApi.templates.generate(payload);
      const data = resp.data as {
        media_asset: Record<string, unknown>;
        template_name: string;
        dimensions: { width: number; height: number };
        warnings?: string[];
      };
      const savedAsset = mapApiMediaAsset(data.media_asset);
      addMediaAsset(savedAsset);
      setLastGeneratedAssetId(savedAsset.id);
      toast.success(
        `Rendered ${data.dimensions.width}×${data.dimensions.height} PNG with "${data.template_name}" and saved as draft in Media Library.`
      );
      if (data.warnings?.length) {
        toast.info(data.warnings[0]);
      }
    } catch (err) {
      toast.error(extractApiError(err, 'Graphic generation failed.').message);
    } finally {
      setGenerating(false);
    }
  };

  const handleSelectArticle = (articleId: string) => {
    setSelectedArticleId(articleId);
    setAutoMatchedArticleId('');
    const next = new URLSearchParams(searchParams);
    if (articleId) {
      next.set('articleId', articleId);
      next.set('lang', language);
    } else {
      next.delete('articleId');
    }
    setSearchParams(next, { replace: true });
  };

  const handleSelectTemplate = (tpl: ContentTemplate) => {
    setSelectedTemplateId(tpl.id);
    applyTemplateToStyle(tpl, Boolean(loadedArticle));
  };

  return (
    <div className="space-y-5">
      {/* Header */}
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-display text-2xl font-bold tracking-tight">Template Studio</h1>
          <p className="text-sm text-slate-500 mt-1">
            True 1080×1350 Fabric.js editor with 10 news layouts, EN/TA/HI shaping, safe margins, and Pillow + Cloudinary generation.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            onClick={handleLoadVersions}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] text-xs font-medium hover:bg-slate-100 dark:hover:bg-[#132548]"
          >
            <History className="w-3.5 h-3.5" />
            <span>Versions</span>
          </button>
          {canManageActivation && !activeTemplate.id.startsWith('preset-') && !activeTemplate.id.startsWith('v2-') && (
            <button
              disabled={activating}
              onClick={() => void handleToggleActivateTemplate()}
              className={`inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border text-xs font-semibold disabled:opacity-60 ${
                activeTemplate.isActive === false
                  ? 'border-emerald-500/40 bg-emerald-600 text-white hover:bg-emerald-700'
                  : 'border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] text-slate-700 dark:text-slate-200 hover:bg-slate-100 dark:hover:bg-[#132548]'
              }`}
              title="Applies to future content only. Never alters published posts."
            >
              <span>
                {activating
                  ? 'Updating…'
                  : activeTemplate.isActive === false
                  ? 'Activate (future posts)'
                  : 'Set Inactive'}
              </span>
            </button>
          )}
          {!isDemoMode && !activeTemplate.isSystemPreset && !activeTemplate.id.startsWith('preset-') && !activeTemplate.id.startsWith('v2-') && (
            <button
              disabled={saving}
              onClick={() => void handleDeleteTemplate()}
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-[#F01832]/30 text-[#F01832] dark:text-[#FF5B6E] text-xs font-medium hover:bg-[#F01832]/10 disabled:opacity-60"
            >
              <Trash2 className="w-3.5 h-3.5" />
              <span>Delete</span>
            </button>
          )}
          <button
            disabled={saving}
            onClick={() => void handleSaveTemplate()}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] text-xs font-medium hover:bg-slate-100 dark:hover:bg-[#132548] disabled:opacity-60"
          >
            <Save className="w-3.5 h-3.5" />
            <span>
              {saving
                ? 'Saving…'
                : activeTemplate.isSystemPreset || activeTemplate.id.startsWith('preset-')
                ? 'Save copy'
                : 'Save version'}
            </span>
          </button>
          <button
            disabled={renderingPreview}
            onClick={() => void handleServerRenderPreview()}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] text-xs font-medium hover:bg-slate-100 dark:hover:bg-[#132548] disabled:opacity-60"
          >
            <Eye className="w-3.5 h-3.5" />
            <span>{renderingPreview ? 'Rendering…' : 'Server PNG'}</span>
          </button>
          <button
            onClick={handleExportClientPng}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] text-xs font-medium hover:bg-slate-100 dark:hover:bg-[#132548]"
          >
            <Download className="w-3.5 h-3.5" />
            <span>Export PNG</span>
          </button>
          <button
            disabled={generating || !loadedArticle || sensitiveBlocked}
            onClick={() => void handleGenerateAndSaveToMedia()}
            title={
              !loadedArticle
                ? 'Select a news article first'
                : sensitiveBlocked
                ? 'Approve sensitive article in Editorial Newsroom first'
                : 'Render via Django Pillow and upload to Cloudinary as a draft'
            }
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-[#1259E8] text-white text-xs font-semibold hover:bg-[#0F49BD] disabled:opacity-50"
          >
            <CloudUpload className="w-3.5 h-3.5" />
            <span>{generating ? 'Generating…' : 'Generate & Save'}</span>
          </button>
        </div>
      </div>

      {/* Article source bar */}
      <div className="rounded-xl border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] p-3.5 flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2.5 flex-1 min-w-[260px]">
          <Newspaper className="w-4 h-4 text-[#1259E8] shrink-0" />
          <select
            value={selectedArticleId}
            onChange={(e) => handleSelectArticle(e.target.value)}
            className="flex-1 min-w-[200px] max-w-md rounded-lg border border-slate-300 dark:border-[#1E325C] bg-transparent px-3 py-1.5 text-xs focus:outline-none focus:ring-2 focus:ring-[#1259E8]"
          >
            <option value="">Template preview (no article linked)</option>
            {articles.map((art) => (
              <option key={art.id} value={art.id}>
                [{art.category.replace(/_/g, ' ')}] {art.title}
              </option>
            ))}
          </select>

          <div className="flex items-center gap-1 p-0.5 rounded-lg bg-slate-100 dark:bg-[#081225] border border-slate-200 dark:border-[#1E325C]">
            {(['en', 'ta', 'hi'] as LanguageCode[]).map((lang) => (
              <button
                key={lang}
                onClick={() => setLanguage(lang)}
                className={`px-2.5 py-1 rounded text-[11px] font-semibold uppercase ${
                  language === lang
                    ? 'bg-white dark:bg-[#132548] text-slate-900 dark:text-white shadow-sm'
                    : 'text-slate-500'
                }`}
              >
                {lang}
              </button>
            ))}
          </div>

          {articleLoading && <span className="text-xs text-slate-500">Loading article…</span>}
        </div>

        <div className="flex items-center gap-3 text-xs">
          {lastGeneratedAssetId && (
            <Link to="/app/media" className="text-[#1259E8] hover:underline font-medium">
              View in Media Library →
            </Link>
          )}
          <span className="font-mono text-[11px] text-slate-500">
            Export: {logicalDims.width}×{logicalDims.height}px
          </span>
        </div>
      </div>

      {/* Editorial Safety / Summary Warnings */}
      {sensitiveBlocked && (
        <div className="rounded-xl border border-amber-500/40 bg-amber-50 dark:bg-amber-500/10 p-3.5 flex items-start gap-2.5 text-xs text-amber-800 dark:text-amber-200">
          <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" />
          <div>
            <p className="font-semibold">Human approval required before generating</p>
            <p className="mt-0.5">
              This article is flagged as sensitive and has not been approved yet. Review and approve it in{' '}
              <Link to="/app/news" className="underline font-medium">Editorial Newsroom</Link> before generating or saving graphics. Graphics are never auto-published.
            </p>
          </div>
        </div>
      )}

      {articleWarning && !sensitiveBlocked && (
        <div className="rounded-xl border border-blue-500/30 bg-blue-50 dark:bg-blue-500/10 px-3.5 py-2.5 text-xs text-blue-800 dark:text-blue-200">
          {articleWarning}
        </div>
      )}

      {/* Main 3-Column Studio Workspace */}
      <div className="grid lg:grid-cols-12 gap-5 items-start">
        {/* Left: Template Library (10 presets + workspace copies) */}
        <div className="lg:col-span-3 rounded-xl border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] p-3 max-h-[760px] overflow-y-auto space-y-1.5">
          <p className="px-2 py-1 text-xs font-semibold text-slate-500">
            News templates ({availableTemplates.length})
          </p>
          {availableTemplates.map((tpl) => {
            const active = tpl.id === selectedTemplateId;
            return (
              <button
                key={tpl.id}
                onClick={() => handleSelectTemplate(tpl)}
                className={`w-full text-left px-3 py-2.5 rounded-lg text-xs transition-colors border ${
                  active
                    ? 'border-[#1259E8]/50 bg-[#1259E8]/10 text-[#1D4ED8] dark:text-[#60A5FA] font-semibold'
                    : 'border-transparent text-slate-700 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-[#132548]'
                }`}
              >
                <div className="flex items-center gap-2">
                  <span
                    className="w-2.5 h-2.5 rounded-full shrink-0 border border-black/15"
                    style={{ backgroundColor: tpl.accentColor }}
                  />
                  <span className="truncate">{tpl.name}</span>
                </div>
                <div className="text-[11px] opacity-65 mt-0.5 font-mono pl-4">
                  {tpl.format} · {tpl.language.toUpperCase()} · v{tpl.version}
                  {tpl.isSystemPreset ? ' · preset' : ''}
                  {tpl.isActive === false ? ' · inactive' : ''}
                </div>
              </button>
            );
          })}
        </div>

        {/* Center: Toolbar + Exact 1080×1350 Scaled Fabric.js Preview */}
        <div className="lg:col-span-6 space-y-3">
          {/* Canvas Toolbar */}
          <div className="rounded-xl border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] px-3 py-2 flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-1">
              <button
                title="Undo"
                disabled={!historyMeta.canUndo}
                onClick={() => void handleUndo()}
                className="p-1.5 rounded hover:bg-slate-100 dark:hover:bg-[#132548] disabled:opacity-35"
              >
                <Undo2 className="w-3.5 h-3.5" />
              </button>
              <button
                title="Redo"
                disabled={!historyMeta.canRedo}
                onClick={() => void handleRedo()}
                className="p-1.5 rounded hover:bg-slate-100 dark:hover:bg-[#132548] disabled:opacity-35"
              >
                <Redo2 className="w-3.5 h-3.5" />
              </button>
              <span className="w-px h-4 bg-slate-200 dark:bg-[#1E325C] mx-1" />
              <button
                title="Add editable text layer"
                onClick={handleAddText}
                className="inline-flex items-center gap-1 px-2 py-1 rounded text-[11px] font-medium hover:bg-slate-100 dark:hover:bg-[#132548]"
              >
                <Type className="w-3.5 h-3.5" />
                <span>Text</span>
              </button>
              <button
                title="Toggle safe margin guides (excluded from export)"
                onClick={() => setShowSafeGuides((v) => !v)}
                className={`inline-flex items-center gap-1 px-2 py-1 rounded text-[11px] font-medium ${
                  showSafeGuides
                    ? 'bg-[#1259E8]/15 text-[#1259E8]'
                    : 'hover:bg-slate-100 dark:hover:bg-[#132548]'
                }`}
              >
                <Grid className="w-3.5 h-3.5" />
                <span>Safe area</span>
              </button>
              {hasSelection && (
                <>
                  <span className="w-px h-4 bg-slate-200 dark:bg-[#1E325C] mx-1" />
                  <button title="Align left" onClick={() => handleAlign('left')} className="p-1.5 rounded hover:bg-slate-100 dark:hover:bg-[#132548]">
                    <AlignLeft className="w-3.5 h-3.5" />
                  </button>
                  <button title="Align center" onClick={() => handleAlign('center')} className="p-1.5 rounded hover:bg-slate-100 dark:hover:bg-[#132548]">
                    <AlignCenter className="w-3.5 h-3.5" />
                  </button>
                  <button title="Align right" onClick={() => handleAlign('right')} className="p-1.5 rounded hover:bg-slate-100 dark:hover:bg-[#132548]">
                    <AlignRight className="w-3.5 h-3.5" />
                  </button>
                  <button title="Bring forward" onClick={() => handleLayerOrder('forward')} className="p-1.5 rounded hover:bg-slate-100 dark:hover:bg-[#132548]">
                    <ChevronUp className="w-3.5 h-3.5" />
                  </button>
                  <button title="Send backward" onClick={() => handleLayerOrder('backward')} className="p-1.5 rounded hover:bg-slate-100 dark:hover:bg-[#132548]">
                    <ChevronDown className="w-3.5 h-3.5" />
                  </button>
                  <button title="Bring to front" onClick={() => handleLayerOrder('front')} className="p-1.5 rounded hover:bg-slate-100 dark:hover:bg-[#132548]">
                    <ArrowUpToLine className="w-3.5 h-3.5" />
                  </button>
                  <button title="Send to back" onClick={() => handleLayerOrder('back')} className="p-1.5 rounded hover:bg-slate-100 dark:hover:bg-[#132548]">
                    <ArrowDownToLine className="w-3.5 h-3.5" />
                  </button>
                  <button title="Delete selected layer" onClick={handleDeleteSelected} className="p-1.5 rounded text-red-500 hover:bg-red-500/10">
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </>
              )}
            </div>

            <div className="flex items-center gap-1">
              <button title="Zoom out" onClick={() => setZoomFactor((z) => Math.max(0.5, Number((z - 0.15).toFixed(2))))} className="p-1.5 rounded hover:bg-slate-100 dark:hover:bg-[#132548]">
                <ZoomOut className="w-3.5 h-3.5" />
              </button>
              <span className="font-mono text-[11px] w-11 text-center tabular-nums">
                {Math.round(effectiveScale * 100)}%
              </span>
              <button title="Zoom in" onClick={() => setZoomFactor((z) => Math.min(2, Number((z + 0.15).toFixed(2))))} className="p-1.5 rounded hover:bg-slate-100 dark:hover:bg-[#132548]">
                <ZoomIn className="w-3.5 h-3.5" />
              </button>
              <button title="Fit to viewport" onClick={() => setZoomFactor(1)} className="p-1.5 rounded hover:bg-slate-100 dark:hover:bg-[#132548]">
                <Maximize2 className="w-3.5 h-3.5" />
              </button>
            </div>
          </div>

          {/* Overflow & Auto-fit Status Strip */}
          <div className="flex flex-wrap items-center justify-between gap-2 px-1 text-[11px]">
            <span className="font-mono text-slate-500">
              Auto-fit font sizes: Headline {fitInfo.headlineSize}px · Summary {fitInfo.summarySize}px
            </span>
            {fitInfo.headlineOverflow || fitInfo.summaryOverflow ? (
              <span className="inline-flex items-center gap-1 text-amber-600 dark:text-amber-400 font-medium">
                <AlertTriangle className="w-3.5 h-3.5" />
                <span>
                  Overflow detected ({[fitInfo.headlineOverflow && 'headline', fitInfo.summaryOverflow && 'summary'].filter(Boolean).join(', ')}) — shorten text or reduce font size
                </span>
              </span>
            ) : (
              <span className="text-emerald-600 dark:text-emerald-400 font-medium">Fits cleanly inside safe margins</span>
            )}
          </div>

          {/* CSS-Scaled Canvas Container (Fabric internal coords remain 1080×1350!) */}
          <div
            ref={viewportRef}
            className="rounded-xl border border-slate-200 dark:border-[#1E325C] bg-slate-100 dark:bg-[#0D1B36] p-5 flex items-center justify-center overflow-auto min-h-[540px]"
          >
            <div
              style={{
                width: Math.round(logicalDims.width * effectiveScale),
                height: Math.round(logicalDims.height * effectiveScale),
              }}
              className="relative shadow-2xl rounded-lg overflow-hidden border border-white/10 shrink-0"
            >
              <div
                style={{
                  width: logicalDims.width,
                  height: logicalDims.height,
                  transform: `scale(${effectiveScale})`,
                  transformOrigin: 'top left',
                }}
              >
                <canvas ref={canvasElRef} />
              </div>
            </div>
          </div>
        </div>

        {/* Right: Content, Brand, Typography & Selected Layer Inspector */}
        <div className="lg:col-span-3 rounded-xl border border-slate-200 dark:border-[#1E325C] bg-white dark:bg-[#0D1B36] p-4 max-h-[760px] overflow-y-auto space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="font-display font-semibold text-sm">Properties</h2>
            <button
              onClick={handleApplyBrandColors}
              className="inline-flex items-center gap-1 text-[11px] text-[#1259E8] hover:underline font-medium"
            >
              <RotateCcw className="w-3 h-3" />
              <span>Apply Brand Kit</span>
            </button>
          </div>

          {isTextSelected && (
            <div className="rounded-lg border border-[#1259E8]/30 bg-[#1259E8]/5 p-3 space-y-2.5">
              <p className="text-[11px] font-semibold text-[#1259E8]">Selected text layer</p>
              <div className="grid grid-cols-3 gap-2 items-center">
                <input
                  type="number"
                  min={14}
                  max={110}
                  value={activeTextFontSize}
                  onChange={(e) => updateActiveTextProp({ fontSize: Number(e.target.value) || 24 })}
                  className="rounded border border-slate-300 dark:border-[#1E325C] bg-transparent px-2 py-1 text-xs font-mono"
                />
                <input
                  type="color"
                  value={activeTextColor}
                  onChange={(e) => updateActiveTextProp({ fill: e.target.value })}
                  className="h-7 w-full rounded border border-slate-300 dark:border-[#1E325C] bg-transparent"
                />
                <button
                  onClick={() => updateActiveTextProp({ fontWeight: activeTextBold ? 400 : 700 })}
                  className={`py-1 rounded border text-xs font-bold ${
                    activeTextBold
                      ? 'bg-[#1259E8] text-white border-[#1259E8]'
                      : 'border-slate-300 dark:border-[#1E325C]'
                  }`}
                >
                  B
                </button>
              </div>
              <div className="flex items-center gap-1">
                {(['left', 'center', 'right'] as const).map((al) => (
                  <button
                    key={al}
                    onClick={() => updateActiveTextProp({ textAlign: al })}
                    className="flex-1 py-1 rounded border border-slate-200 dark:border-[#1E325C] text-[11px] capitalize hover:bg-slate-100 dark:hover:bg-[#132548]"
                  >
                    {al}
                  </button>
                ))}
              </div>
            </div>
          )}

          <div className="space-y-3">
            <div>
              <label className="block text-[11px] text-slate-500 mb-1">Template name</label>
              <input
                value={templateName}
                onChange={(e) => setTemplateName(e.target.value)}
                className="w-full rounded-lg border border-slate-300 dark:border-[#1E325C] bg-transparent px-2.5 py-1.5 text-xs"
              />
            </div>
            <div className="grid grid-cols-2 gap-2">
              <div>
                <label className="block text-[11px] text-slate-500 mb-1">Format</label>
                <select
                  value={format}
                  onChange={(e) => setFormat(e.target.value as ContentTemplate['format'])}
                  className="w-full rounded-lg border border-slate-300 dark:border-[#1E325C] bg-transparent px-2 py-1.5 text-xs font-mono"
                >
                  <option value="1080x1350">1080×1350</option>
                  <option value="1080x1080">1080×1080</option>
                  <option value="1080x1920">1080×1920</option>
                </select>
              </div>
              <div>
                <label className="block text-[11px] text-slate-500 mb-1">Category badge</label>
                <input
                  value={badgeText}
                  onChange={(e) => setBadgeText(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 dark:border-[#1E325C] bg-transparent px-2.5 py-1.5 text-xs"
                />
              </div>
            </div>
            <div>
              <label className="block text-[11px] text-slate-500 mb-1">Kicker</label>
              <input
                value={kickerText}
                onChange={(e) => setKickerText(e.target.value)}
                className="w-full rounded-lg border border-slate-300 dark:border-[#1E325C] bg-transparent px-2.5 py-1.5 text-xs"
              />
            </div>
            <div>
              <label className="block text-[11px] text-slate-500 mb-1">Headline (EN / TA / HI)</label>
              <textarea
                rows={3}
                value={headlineText}
                onChange={(e) => setHeadlineText(e.target.value)}
                className="w-full rounded-lg border border-slate-300 dark:border-[#1E325C] bg-transparent px-2.5 py-1.5 text-xs"
              />
            </div>
            <div>
              <label className="block text-[11px] text-slate-500 mb-1">Summary</label>
              <textarea
                rows={3}
                value={summaryText}
                onChange={(e) => setSummaryText(e.target.value)}
                className="w-full rounded-lg border border-slate-300 dark:border-[#1E325C] bg-transparent px-2.5 py-1.5 text-xs"
              />
            </div>
            <div className="grid grid-cols-2 gap-2">
              <div>
                <label className="block text-[11px] text-slate-500 mb-1">Date</label>
                <input
                  value={dateText}
                  onChange={(e) => setDateText(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 dark:border-[#1E325C] bg-transparent px-2.5 py-1.5 text-xs"
                />
              </div>
              <div>
                <label className="block text-[11px] text-slate-500 mb-1">Source attribution</label>
                <input
                  value={sourceText}
                  onChange={(e) => setSourceText(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 dark:border-[#1E325C] bg-transparent px-2.5 py-1.5 text-xs"
                />
              </div>
            </div>
            <div>
              <label className="block text-[11px] text-slate-500 mb-1">Brand name</label>
              <input
                value={brandNameText}
                onChange={(e) => setBrandNameText(e.target.value)}
                className="w-full rounded-lg border border-slate-300 dark:border-[#1E325C] bg-transparent px-2.5 py-1.5 text-xs"
              />
            </div>
            <div>
              <label className="block text-[11px] text-slate-500 mb-1 flex items-center gap-1">
                <ImageIcon className="w-3 h-3" />
                <span>Brand logo URL (HTTPS)</span>
              </label>
              <input
                value={logoUrl}
                onChange={(e) => setLogoUrl(e.target.value)}
                placeholder="https://..."
                className="w-full rounded-lg border border-slate-300 dark:border-[#1E325C] bg-transparent px-2.5 py-1.5 text-xs"
              />
            </div>

            <div className="grid grid-cols-2 gap-2 pt-2 border-t border-slate-200 dark:border-[#1E325C]">
              <div>
                <label className="block text-[11px] text-slate-500 mb-1">Headline size (px)</label>
                <input
                  type="number"
                  min={34}
                  max={84}
                  value={headlineFontSize}
                  onChange={(e) => setHeadlineFontSize(Number(e.target.value) || 60)}
                  className="w-full rounded-lg border border-slate-300 dark:border-[#1E325C] bg-transparent px-2.5 py-1.5 text-xs font-mono"
                />
              </div>
              <div>
                <label className="block text-[11px] text-slate-500 mb-1">Summary size (px)</label>
                <input
                  type="number"
                  min={22}
                  max={48}
                  value={summaryFontSize}
                  onChange={(e) => setSummaryFontSize(Number(e.target.value) || 32)}
                  className="w-full rounded-lg border border-slate-300 dark:border-[#1E325C] bg-transparent px-2.5 py-1.5 text-xs font-mono"
                />
              </div>
            </div>

            <div className="grid grid-cols-3 gap-2">
              <div>
                <label className="block text-[10px] text-slate-500 mb-1">Accent</label>
                <input type="color" value={accentColor} onChange={(e) => setAccentColor(e.target.value)} className="w-full h-8 rounded border border-slate-300 dark:border-[#1E325C] bg-transparent" />
              </div>
              <div>
                <label className="block text-[10px] text-slate-500 mb-1">Background</label>
                <input type="color" value={bgColor} onChange={(e) => setBgColor(e.target.value)} className="w-full h-8 rounded border border-slate-300 dark:border-[#1E325C] bg-transparent" />
              </div>
              <div>
                <label className="block text-[10px] text-slate-500 mb-1">Text</label>
                <input type="color" value={textColor} onChange={(e) => setTextColor(e.target.value)} className="w-full h-8 rounded border border-slate-300 dark:border-[#1E325C] bg-transparent" />
              </div>
            </div>

            <div className="flex flex-wrap gap-3 pt-2 text-[11px] text-slate-600 dark:text-slate-400">
              <label className="inline-flex items-center gap-1.5">
                <input type="checkbox" checked={showLogo} onChange={(e) => setShowLogo(e.target.checked)} />
                <span>Logo</span>
              </label>
              <label className="inline-flex items-center gap-1.5">
                <input type="checkbox" checked={showDate} onChange={(e) => setShowDate(e.target.checked)} />
                <span>Date</span>
              </label>
              <label className="inline-flex items-center gap-1.5">
                <input type="checkbox" checked={showSource} onChange={(e) => setShowSource(e.target.checked)} />
                <span>Source</span>
              </label>
              <label className="inline-flex items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={showBreakingLabel}
                  onChange={(e) => setShowBreakingLabel(e.target.checked)}
                />
                <span>Breaking label</span>
              </label>
            </div>

            {/* IsmaNEWS Broadcast Controls */}
            <div className="space-y-3 pt-3 border-t border-slate-200 dark:border-[#1E325C]">
              <p className="text-[11px] font-semibold uppercase tracking-[0.06em] text-slate-500 dark:text-slate-400">
                Broadcast &amp; Reel Options (Future Posts)
              </p>
              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label className="block text-[11px] text-slate-500 mb-1">Logo placement</label>
                  <select
                    value={logoPlacement}
                    onChange={(e) => setLogoPlacement(e.target.value as 'top_left' | 'top_right' | 'top_center')}
                    className="w-full rounded-lg border border-slate-300 dark:border-[#1E325C] bg-transparent px-2 py-1.5 text-xs"
                  >
                    <option value="top_left">Top Left</option>
                    <option value="top_center">Top Center</option>
                    <option value="top_right">Top Right</option>
                  </select>
                </div>
                <div>
                  <label className="block text-[11px] text-slate-500 mb-1">Photo crop</label>
                  <select
                    value={photoCrop}
                    onChange={(e) => setPhotoCrop(e.target.value as 'center' | 'top' | 'bottom' | 'face_bias')}
                    className="w-full rounded-lg border border-slate-300 dark:border-[#1E325C] bg-transparent px-2 py-1.5 text-xs"
                  >
                    <option value="center">Center</option>
                    <option value="face_bias">Face bias (upper)</option>
                    <option value="top">Top</option>
                    <option value="bottom">Bottom</option>
                  </select>
                </div>
              </div>

              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label className="block text-[11px] text-slate-500 mb-1">Subtitle style</label>
                  <select
                    value={subtitleStyle}
                    onChange={(e) => setSubtitleStyle(e.target.value as 'clean_box' | 'minimal_shadow' | 'high_contrast')}
                    className="w-full rounded-lg border border-slate-300 dark:border-[#1E325C] bg-transparent px-2 py-1.5 text-xs"
                  >
                    <option value="clean_box">Clean box</option>
                    <option value="high_contrast">High contrast</option>
                    <option value="minimal_shadow">Minimal shadow</option>
                  </select>
                </div>
                <div>
                  <label className="block text-[11px] text-slate-500 mb-1">Transition</label>
                  <select
                    value={transitionStyle}
                    onChange={(e) => setTransitionStyle(e.target.value as 'crossfade' | 'slide' | 'fade' | 'cut')}
                    className="w-full rounded-lg border border-slate-300 dark:border-[#1E325C] bg-transparent px-2 py-1.5 text-xs"
                  >
                    <option value="crossfade">Crossfade</option>
                    <option value="slide">Slide</option>
                    <option value="fade">Fade</option>
                    <option value="cut">Cut</option>
                  </select>
                </div>
              </div>

              <div>
                <label className="block text-[11px] text-slate-500 mb-1">Intro / Outro style</label>
                <select
                  value={introOutroStyle}
                  onChange={(e) => setIntroOutroStyle(e.target.value as 'broadcast_sting' | 'minimal_fade' | 'none')}
                  className="w-full rounded-lg border border-slate-300 dark:border-[#1E325C] bg-transparent px-2 py-1.5 text-xs"
                >
                  <option value="broadcast_sting">IsmaNEWS broadcast sting</option>
                  <option value="minimal_fade">Minimal fade</option>
                  <option value="none">No outro card</option>
                </select>
              </div>

              <div>
                <label className="block text-[11px] text-slate-500 mb-1">Footer attribution</label>
                <input
                  value={footerAttribution}
                  onChange={(e) => setFooterAttribution(e.target.value)}
                  placeholder="IsmaNEWS · Verified Source"
                  className="w-full rounded-lg border border-slate-300 dark:border-[#1E325C] bg-transparent px-2.5 py-1.5 text-xs"
                />
              </div>
            </div>
          </div>
        </div>
      </div>

      {/* Server-side Pillow PNG Preview Modal */}
      {serverPreview && (
        <div className="fixed inset-0 z-50 bg-black/70 flex items-center justify-center p-4">
          <div className="bg-white dark:bg-[#0D1B36] border border-slate-200 dark:border-[#1E325C] rounded-2xl max-w-lg w-full overflow-hidden shadow-2xl">
            <div className="px-4 py-3 border-b border-slate-200 dark:border-[#1E325C] flex items-center justify-between">
              <div>
                <h3 className="text-sm font-semibold">Django Pillow PNG Preview</h3>
                <p className="text-[11px] text-slate-500 font-mono">
                  {serverPreview.width}×{serverPreview.height}px ·{' '}
                  {serverPreview.overflow ? 'Auto-fitted with overflow warning' : 'Clean safe-margin fit'}
                </p>
              </div>
              <button
                onClick={() => {
                  URL.revokeObjectURL(serverPreview.url);
                  setServerPreview(null);
                }}
                className="p-1.5 rounded hover:bg-slate-100 dark:hover:bg-[#132548]"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="p-4 flex justify-center bg-slate-100 dark:bg-[#081225] max-h-[70vh] overflow-auto">
              <img src={serverPreview.url} alt="Server rendered PNG" className="max-h-[60vh] w-auto rounded shadow-lg" />
            </div>
            <div className="px-4 py-3 border-t border-slate-200 dark:border-[#1E325C] flex justify-end gap-2">
              <a
                href={serverPreview.url}
                download={`ismanews-server-${serverPreview.width}x${serverPreview.height}.png`}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[#1259E8] text-white text-xs font-semibold hover:bg-[#0F49BD]"
              >
                <Download className="w-3.5 h-3.5" />
                <span>Download PNG</span>
              </a>
            </div>
          </div>
        </div>
      )}

      {/* Template Version History Modal */}
      {versionsOpen && (
        <div className="fixed inset-0 z-50 bg-black/70 flex items-center justify-center p-4">
          <div className="bg-white dark:bg-[#0D1B36] border border-slate-200 dark:border-[#1E325C] rounded-2xl max-w-md w-full overflow-hidden shadow-2xl">
            <div className="px-4 py-3 border-b border-slate-200 dark:border-[#1E325C] flex items-center justify-between">
              <h3 className="text-sm font-semibold">Saved Versions — {activeTemplate.name}</h3>
              <button onClick={() => setVersionsOpen(false)} className="p-1 rounded hover:bg-slate-100 dark:hover:bg-[#132548]">
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="p-4 max-h-80 overflow-y-auto space-y-2 text-xs">
              {versionsLoading ? (
                <p className="text-slate-500">Loading versions…</p>
              ) : versions.length === 0 ? (
                <p className="text-slate-500">No saved versions recorded yet.</p>
              ) : (
                versions.map((v) => (
                  <div
                    key={v.id}
                    className="rounded-lg border border-slate-200 dark:border-[#1E325C] p-3 flex items-start justify-between gap-3"
                  >
                    <div>
                      <p className="font-mono font-semibold">v{v.version_number}</p>
                      <p className="text-slate-500 mt-0.5">{v.change_note}</p>
                      <p className="text-[11px] text-slate-400 mt-1">
                        {v.created_by_email || 'Editor'} · {formatIstDateOnly(v.created_at)}
                      </p>
                    </div>
                    <div className="flex flex-col items-end gap-1.5 shrink-0">
                      <button
                        onClick={() => {
                          const cj = v.canvas_json || {};
                          if (typeof cj.accentColor === 'string') setAccentColor(cj.accentColor);
                          if (typeof cj.bgColor === 'string') setBgColor(cj.bgColor);
                          if (typeof cj.textColor === 'string') setTextColor(cj.textColor);
                          if (typeof cj.kickerText === 'string') setKickerText(cj.kickerText);
                          if (typeof cj.badgeText === 'string') setBadgeText(cj.badgeText);
                          if (typeof cj.headlineFontSize === 'number') setHeadlineFontSize(cj.headlineFontSize);
                          if (typeof cj.summaryFontSize === 'number') setSummaryFontSize(cj.summaryFontSize);
                          if (typeof cj.logoPlacement === 'string') setLogoPlacement(cj.logoPlacement as 'top_left' | 'top_right' | 'top_center');
                          if (typeof cj.photoCrop === 'string') setPhotoCrop(cj.photoCrop as 'center' | 'top' | 'bottom' | 'face_bias');
                          if (typeof cj.subtitleStyle === 'string') setSubtitleStyle(cj.subtitleStyle as 'clean_box' | 'minimal_shadow' | 'high_contrast');
                          if (typeof cj.transitionStyle === 'string') setTransitionStyle(cj.transitionStyle as 'crossfade' | 'slide' | 'fade' | 'cut');
                          if (typeof cj.introOutroStyle === 'string') setIntroOutroStyle(cj.introOutroStyle as 'broadcast_sting' | 'minimal_fade' | 'none');
                          if (typeof cj.footerAttribution === 'string') setFooterAttribution(cj.footerAttribution);
                          setVersionsOpen(false);
                          toast.success(`Loaded v${v.version_number} into editor draft.`);
                        }}
                        className="text-[#1259E8] dark:text-[#60A5FA] hover:underline font-medium"
                      >
                        Load draft
                      </button>
                      {canManageActivation && !activeTemplate.isSystemPreset && (
                        <button
                          disabled={rollingBackVersion === v.version_number}
                          onClick={() => void handleRollbackVersion(v.version_number)}
                          className="text-[#F01832] dark:text-[#FF5B6E] hover:underline font-semibold disabled:opacity-50"
                        >
                          {rollingBackVersion === v.version_number ? 'Rolling back…' : 'Rollback'}
                        </button>
                      )}
                    </div>
                  </div>
                ))
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
