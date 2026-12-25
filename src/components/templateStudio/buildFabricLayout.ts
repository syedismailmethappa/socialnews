import { Circle, FabricImage, Line, Polygon, Rect, Textbox, type Canvas, type FabricObject } from 'fabric';
import { FORMAT_DIMENSIONS, SAFE_MARGIN_PX, isLightHex } from '../../data/newsTemplates';
import type { ContentTemplate, LanguageCode } from '../../types';

export interface StudioGraphicContent {
  headline: string;
  summary: string;
  category: string;
  badge: string;
  kicker: string;
  date: string;
  source: string;
  brandName: string;
  logoUrl: string;
}

export interface StudioStyleState {
  layoutVariant: string;
  format: ContentTemplate['format'];
  language: LanguageCode;
  bgColor: string;
  accentColor: string;
  secondaryColor: string;
  textColor: string;
  mutedColor: string;
  headlineFontSize: number;
  summaryFontSize: number;
  showLogo: boolean;
  showDate: boolean;
  showSource: boolean;
}

export interface LayoutBuildResult {
  width: number;
  height: number;
  usedHeadlineFontSize: number;
  usedSummaryFontSize: number;
  headlineOverflow: boolean;
  summaryOverflow: boolean;
  logoLoaded: boolean;
  safeGuideRect: Rect;
}

const FONT_STACK_HEADLINE = '"Plus Jakarta Sans", "Noto Sans Tamil", "Noto Sans Devanagari", sans-serif';
const FONT_STACK_BODY = '"DM Sans", "Noto Sans Tamil", "Noto Sans Devanagari", sans-serif';

function fitTextboxToHeight(
  tb: Textbox,
  maxHeight: number,
  startSize: number,
  minSize: number
): { fontSize: number; overflow: boolean } {
  let size = startSize;
  tb.set('fontSize', size);
  tb.initDimensions();
  while (size > minSize && (tb.height ?? 0) > maxHeight) {
    size -= 2;
    tb.set('fontSize', size);
    tb.initDimensions();
  }
  const overflow = (tb.height ?? 0) > maxHeight + 4;
  return { fontSize: size, overflow };
}

function tagObject(obj: FabricObject, name: string, selectable = true) {
  (obj as unknown as Record<string, unknown>).data = { role: name };
  obj.set({
    selectable,
    evented: selectable,
  });
  return obj;
}

function makeLine(x1: number, y1: number, x2: number, y2: number, stroke: string, strokeWidth: number): Line {
  return new Line([x1, y1, x2, y2], {
    stroke,
    strokeWidth,
    selectable: false,
    evented: false,
  });
}

function buildBackgroundChrome(
  canvas: Canvas,
  variant: string,
  width: number,
  height: number,
  bgColor: string,
  accentColor: string,
  secondaryColor: string,
  margin: number
) {
  const light = isLightHex(bgColor);
  const borderColor = light ? '#CBD5E1' : '#1F2A40';
  const gridColor = light ? 'rgba(15,23,42,0.06)' : 'rgba(148,163,184,0.09)';

  if (variant === 'breaking') {
    canvas.add(
      tagObject(new Rect({ left: 0, top: 0, width, height: 24, fill: accentColor }), 'chrome', false),
      tagObject(new Rect({ left: 0, top: 24, width, height: 6, fill: secondaryColor }), 'chrome', false),
      tagObject(
        new Rect({
          left: margin - 24,
          top: margin - 12,
          width: width - (margin - 24) * 2,
          height: height - (margin - 12) * 2,
          fill: 'transparent',
          stroke: accentColor,
          strokeWidth: 2,
          opacity: 0.45,
        }),
        'chrome',
        false
      ),
      tagObject(new Rect({ left: 0, top: height - 18, width, height: 18, fill: accentColor }), 'chrome', false)
    );
  } else if (variant === 'india') {
    const third = width / 3;
    canvas.add(
      tagObject(new Rect({ left: 0, top: 0, width: third, height: 18, fill: '#F97316' }), 'chrome', false),
      tagObject(new Rect({ left: third, top: 0, width: third, height: 18, fill: '#F8FAFC' }), 'chrome', false),
      tagObject(new Rect({ left: third * 2, top: 0, width: third + 1, height: 18, fill: '#16A34A' }), 'chrome', false),
      tagObject(
        new Rect({
          left: margin - 24,
          top: 52,
          width: width - (margin - 24) * 2,
          height: height - 104,
          fill: 'transparent',
          stroke: borderColor,
          strokeWidth: 2,
        }),
        'chrome',
        false
      )
    );
  } else if (variant === 'tamil_nadu') {
    canvas.add(
      tagObject(new Rect({ left: 0, top: 0, width: 22, height, fill: accentColor }), 'chrome', false),
      tagObject(new Rect({ left: 22, top: 0, width: 8, height, fill: secondaryColor }), 'chrome', false),
      tagObject(
        new Rect({
          left: margin,
          top: 56,
          width: width - margin * 2,
          height: height - 112,
          fill: 'transparent',
          stroke: accentColor,
          strokeWidth: 2,
          opacity: 0.35,
        }),
        'chrome',
        false
      )
    );
  } else if (variant === 'world') {
    for (let x = 120; x < width; x += 160) {
      canvas.add(makeLine(x, 0, x, height, gridColor, 1));
    }
    for (let y = 120; y < height; y += 160) {
      canvas.add(makeLine(0, y, width, y, gridColor, 1));
    }
    canvas.add(
      tagObject(new Rect({ left: 0, top: 0, width, height: 16, fill: accentColor }), 'chrome', false),
      tagObject(
        new Rect({
          left: margin - 20,
          top: 56,
          width: width - (margin - 20) * 2,
          height: height - 112,
          fill: 'transparent',
          stroke: accentColor,
          strokeWidth: 2,
          opacity: 0.3,
        }),
        'chrome',
        false
      )
    );
  } else if (variant === 'technology') {
    for (let y = 90; y < height; y += 90) {
      canvas.add(makeLine(0, y, width, y, gridColor, 1));
    }
    canvas.add(
      tagObject(new Rect({ left: 0, top: 0, width, height: 12, fill: accentColor }), 'chrome', false),
      tagObject(new Rect({ left: width - 170, top: 0, width: 170, height: 12, fill: secondaryColor }), 'chrome', false)
    );
    const len = 56;
    const o = 48;
    const stroke = accentColor;
    canvas.add(
      makeLine(o, o, o + len, o, stroke, 4),
      makeLine(o, o, o, o + len, stroke, 4),
      makeLine(width - o - len, o, width - o, o, stroke, 4),
      makeLine(width - o, o, width - o, o + len, stroke, 4),
      makeLine(o, height - o, o + len, height - o, stroke, 4),
      makeLine(o, height - o - len, o, height - o, stroke, 4),
      makeLine(width - o - len, height - o, width - o, height - o, stroke, 4),
      makeLine(width - o, height - o - len, width - o, height - o, stroke, 4)
    );
  } else if (variant === 'business') {
    canvas.add(
      tagObject(new Rect({ left: 0, top: 0, width, height: 20, fill: accentColor }), 'chrome', false),
      makeLine(margin, 152, width - margin, 152, secondaryColor, 4),
      makeLine(margin, 162, width - margin, 162, accentColor, 2)
    );
  } else if (variant === 'sports') {
    canvas.add(
      tagObject(
        new Polygon(
          [
            { x: width - 360, y: 0 },
            { x: width, y: 0 },
            { x: width, y: 280 },
            { x: width - 120, y: 280 },
          ],
          { fill: accentColor, opacity: 0.9 }
        ),
        'chrome',
        false
      ),
      tagObject(
        new Polygon(
          [
            { x: width - 420, y: 0 },
            { x: width - 375, y: 0 },
            { x: width - 135, y: 280 },
            { x: width - 180, y: 280 },
          ],
          { fill: secondaryColor, opacity: 0.85 }
        ),
        'chrome',
        false
      ),
      tagObject(new Rect({ left: 0, top: 0, width: 20, height, fill: accentColor }), 'chrome', false)
    );
  } else if (variant === 'science') {
    canvas.add(
      tagObject(
        new Circle({
          left: width - 520,
          top: -260,
          radius: 390,
          fill: 'transparent',
          stroke: accentColor,
          strokeWidth: 3,
          opacity: 0.3,
        }),
        'chrome',
        false
      ),
      tagObject(
        new Circle({
          left: width - 410,
          top: -150,
          radius: 280,
          fill: 'transparent',
          stroke: secondaryColor,
          strokeWidth: 2,
          opacity: 0.25,
        }),
        'chrome',
        false
      ),
      tagObject(
        new Circle({
          left: -260,
          top: height - 420,
          radius: 290,
          fill: 'transparent',
          stroke: accentColor,
          strokeWidth: 2,
          opacity: 0.2,
        }),
        'chrome',
        false
      ),
      tagObject(new Rect({ left: 0, top: 0, width, height: 12, fill: accentColor }), 'chrome', false)
    );
  } else if (variant === 'minimal_editorial') {
    canvas.add(
      tagObject(
        new Rect({
          left: 40,
          top: 40,
          width: width - 80,
          height: height - 80,
          fill: 'transparent',
          stroke: '#0F172A',
          strokeWidth: 3,
        }),
        'chrome',
        false
      ),
      tagObject(
        new Rect({
          left: 50,
          top: 50,
          width: width - 100,
          height: height - 100,
          fill: 'transparent',
          stroke: '#94A3B8',
          strokeWidth: 1,
        }),
        'chrome',
        false
      )
    );
  } else {
    // daily_brief
    canvas.add(
      tagObject(new Rect({ left: 0, top: 0, width, height: 14, fill: accentColor }), 'chrome', false),
      tagObject(
        new Rect({
          left: 48,
          top: 48,
          width: width - 96,
          height: height - 96,
          fill: 'transparent',
          stroke: borderColor,
          strokeWidth: 2,
        }),
        'chrome',
        false
      ),
      tagObject(new Rect({ left: margin, top: 96, width: 124, height: 8, fill: accentColor }), 'chrome', false)
    );
  }
}

export async function buildNewsGraphicCanvas(
  canvas: Canvas,
  content: StudioGraphicContent,
  style: StudioStyleState,
  showSafeGuides: boolean
): Promise<LayoutBuildResult> {
  if (typeof document !== 'undefined' && document.fonts?.ready) {
    try {
      await document.fonts.ready;
    } catch {
      // Proceed even if font readiness fails in constrained browser contexts
    }
  }

  const { width, height } = FORMAT_DIMENSIONS[style.format] ?? FORMAT_DIMENSIONS['1080x1350'];
  const margin = SAFE_MARGIN_PX;
  const light = isLightHex(style.bgColor);
  const summaryFill = light ? '#334155' : '#CBD5E1';
  const dividerFill = light ? '#CBD5E1' : '#27334A';
  const badgeTextFill = isLightHex(style.accentColor) ? '#0F172A' : '#FFFFFF';

  canvas.clear();
  canvas.setDimensions({ width, height });
  canvas.backgroundColor = style.bgColor;

  buildBackgroundChrome(
    canvas,
    style.layoutVariant,
    width,
    height,
    style.bgColor,
    style.accentColor,
    style.secondaryColor,
    margin
  );

  const contentLeft = margin + (style.layoutVariant === 'tamil_nadu' || style.layoutVariant === 'sports' ? 12 : 0);
  const contentRight = width - margin;
  const contentWidth = contentRight - contentLeft;
  const topY = style.layoutVariant === 'daily_brief' ? 128 : 84;

  // Badge pill
  const badgeText = (content.badge || content.category || 'DAILY NEWS').toUpperCase().trim();
  const badgeLabel = new Textbox(badgeText, {
    left: contentLeft + 20,
    top: topY + 10,
    width: Math.max(120, Math.min(540, badgeText.length * 19 + 20)),
    fontSize: 22,
    fontFamily: FONT_STACK_HEADLINE,
    fontWeight: 700,
    fill: badgeTextFill,
    splitByGrapheme: false,
  });
  badgeLabel.initDimensions();
  const badgeRectWidth = Math.max(120, Math.min(560, Math.ceil((badgeLabel.getScaledWidth() || 120)) + 40));
  const badgeBg = new Rect({
    left: contentLeft,
    top: topY,
    width: badgeRectWidth,
    height: 46,
    rx: 8,
    ry: 8,
    fill: style.accentColor,
  });
  canvas.add(tagObject(badgeBg, 'badge_bg', true), tagObject(badgeLabel, 'badge_text', true));

  // Optional logo (top right)
  let logoLoaded = false;
  if (style.showLogo && content.logoUrl && /^https?:\/\//i.test(content.logoUrl)) {
    try {
      const img = await FabricImage.fromURL(content.logoUrl, { crossOrigin: 'anonymous' });
      const maxW = 160;
      const maxH = 56;
      const scale = Math.min(maxW / (img.width || maxW), maxH / (img.height || maxH), 1);
      img.scale(scale);
      img.set({
        left: contentRight - (img.width || 0) * scale,
        top: topY + Math.max(0, (46 - (img.height || 0) * scale) / 2),
      });
      canvas.add(tagObject(img, 'logo', true));
      logoLoaded = true;
    } catch {
      // Skip logo cleanly if remote CORS blocks anonymous canvas loading
    }
  }

  // Date text (top right when no logo, or beside badge)
  if (style.showDate && content.date) {
    const dateTb = new Textbox(content.date, {
      left: logoLoaded ? contentLeft + badgeRectWidth + 24 : contentRight - 280,
      top: topY + 11,
      width: 280,
      fontSize: 22,
      fontFamily: FONT_STACK_BODY,
      fontWeight: 500,
      fill: style.mutedColor,
      textAlign: logoLoaded ? 'left' : 'right',
    });
    canvas.add(tagObject(dateTb, 'date', true));
  }

  // Kicker
  let cursorY = topY + 46 + (style.layoutVariant === 'business' ? 56 : 42);
  if (content.kicker.trim()) {
    const kickerTb = new Textbox(content.kicker.toUpperCase(), {
      left: contentLeft,
      top: cursorY,
      width: contentWidth,
      fontSize: 23,
      fontFamily: FONT_STACK_HEADLINE,
      fontWeight: 700,
      fill: style.accentColor,
      charSpacing: 40,
    });
    canvas.add(tagObject(kickerTb, 'kicker', true));
    cursorY += 42;
  }

  const footerTopY = height - 156;
  const availableBodyH = Math.max(280, footerTopY - cursorY - 40);
  const isIndic = style.language === 'ta' || style.language === 'hi';
  const headlineBudgetH = Math.round(availableBodyH * 0.52);
  const baseHeadlineSize = isIndic ? Math.min(style.headlineFontSize, 56) : style.headlineFontSize;
  const baseSummarySize = isIndic ? Math.min(style.summaryFontSize, 30) : style.summaryFontSize;

  // Headline (auto-fitted)
  const headlineTb = new Textbox(content.headline || 'Headline', {
    left: contentLeft,
    top: cursorY,
    width: contentWidth,
    fontSize: baseHeadlineSize,
    fontFamily: FONT_STACK_HEADLINE,
    fontWeight: 700,
    fill: style.textColor,
    lineHeight: isIndic ? 1.32 : 1.18,
  });
  const headlineFit = fitTextboxToHeight(headlineTb, headlineBudgetH, baseHeadlineSize, 34);
  canvas.add(tagObject(headlineTb, 'headline', true));
  cursorY += Math.ceil(headlineTb.height ?? 120) + 28;

  // Accent bar divider
  const dividerBar = new Rect({
    left: contentLeft,
    top: cursorY,
    width: 112,
    height: 6,
    rx: 3,
    ry: 3,
    fill: style.accentColor,
  });
  canvas.add(tagObject(dividerBar, 'accent_divider', true));
  cursorY += 34;

  // Summary (auto-fitted inside remaining safe area above footer)
  const remainingSummaryH = Math.max(120, footerTopY - cursorY - 26);
  const summaryTb = new Textbox(content.summary || '', {
    left: contentLeft,
    top: cursorY,
    width: contentWidth,
    fontSize: baseSummarySize,
    fontFamily: FONT_STACK_BODY,
    fontWeight: 400,
    fill: summaryFill,
    lineHeight: isIndic ? 1.44 : 1.38,
  });
  const summaryFit = fitTextboxToHeight(summaryTb, remainingSummaryH, baseSummarySize, 22);
  canvas.add(tagObject(summaryTb, 'summary', true));

  // Footer rule + source attribution + brand name
  canvas.add(makeLine(contentLeft, footerTopY, contentRight, footerTopY, dividerFill, 2));

  if (style.showSource && content.source) {
    const sourceTb = new Textbox(`Source: ${content.source}`, {
      left: contentLeft,
      top: footerTopY + 34,
      width: Math.round(contentWidth * 0.62),
      fontSize: 23,
      fontFamily: FONT_STACK_BODY,
      fontWeight: 500,
      fill: style.mutedColor,
    });
    canvas.add(tagObject(sourceTb, 'source', true));
  }

  const brandTb = new Textbox(content.brandName || 'NewsPilot AI', {
    left: contentRight - Math.round(contentWidth * 0.36),
    top: footerTopY + 32,
    width: Math.round(contentWidth * 0.36),
    fontSize: 25,
    fontFamily: FONT_STACK_HEADLINE,
    fontWeight: 700,
    fill: style.accentColor,
    textAlign: 'right',
  });
  canvas.add(tagObject(brandTb, 'brand_name', true));

  const noteTb = new Textbox('Generated with NewsPilot AI · Verify source attribution before publishing', {
    left: contentLeft,
    top: height - 60,
    width: contentWidth,
    fontSize: 17,
    fontFamily: FONT_STACK_BODY,
    fill: style.mutedColor,
    opacity: 0.72,
  });
  canvas.add(tagObject(noteTb, 'editorial_note', false));

  // Safe margin guide overlay (excluded from PNG exports)
  const safeGuideRect = new Rect({
    left: margin,
    top: margin,
    width: width - margin * 2,
    height: height - margin * 2,
    fill: 'transparent',
    stroke: '#38BDF8',
    strokeWidth: 2,
    strokeDashArray: [10, 8],
    opacity: 0.65,
    visible: showSafeGuides,
    selectable: false,
    evented: false,
  });
  tagObject(safeGuideRect, 'safe_guide', false);
  canvas.add(safeGuideRect);

  canvas.renderAll();

  return {
    width,
    height,
    usedHeadlineFontSize: headlineFit.fontSize,
    usedSummaryFontSize: summaryFit.fontSize,
    headlineOverflow: headlineFit.overflow,
    summaryOverflow: summaryFit.overflow,
    logoLoaded,
    safeGuideRect,
  };
}
