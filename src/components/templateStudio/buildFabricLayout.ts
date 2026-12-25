import { Circle, FabricImage, Gradient, Line, Polygon, Rect, Textbox, type Canvas, type FabricObject } from 'fabric';
import { FORMAT_DIMENSIONS, SAFE_MARGIN_PX, isLightHex } from '../../data/newsTemplates';
import type { ContentTemplate, LanguageCode } from '../../types';

export interface StudioGraphicContent {
  headline: string;
  summary: string;
  category: string;
  region?: string;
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
  bgGradientEnd?: string;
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

const DEFAULT_GRADIENT_ENDS: Record<string, string> = {
  breaking: '#1F0A10',
  daily_brief: '#12213F',
  world: '#0F2942',
  india: '#1A192D',
  tamil_nadu: '#0B2F35',
  technology: '#1A1336',
  business: '#E8EEF7',
  sports: '#211014',
  science: '#0A283A',
  minimal_editorial: '#F3EEE4',
};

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
  const gridColor = light ? 'rgba(15,23,42,0.06)' : 'rgba(226,232,240,0.065)';

  // Subtle ambient glow in top-right quadrant
  canvas.add(
    tagObject(
      new Circle({
        left: width - 460,
        top: -220,
        radius: 360,
        fill: accentColor,
        opacity: light ? 0.08 : 0.11,
      }),
      'chrome',
      false
    )
  );

  if (variant === 'breaking') {
    canvas.add(
      tagObject(new Rect({ left: 0, top: 0, width, height: 24, fill: accentColor }), 'chrome', false),
      tagObject(new Rect({ left: 0, top: 24, width, height: 8, fill: secondaryColor }), 'chrome', false),
      tagObject(new Rect({ left: 0, top: 32, width: 16, height: height - 32, fill: accentColor, opacity: 0.85 }), 'chrome', false),
      tagObject(new Rect({ left: 0, top: height - 18, width, height: 18, fill: accentColor }), 'chrome', false)
    );
  } else if (variant === 'india') {
    const third = width / 3;
    canvas.add(
      tagObject(new Rect({ left: 0, top: 0, width: third, height: 20, fill: '#F97316' }), 'chrome', false),
      tagObject(new Rect({ left: third, top: 0, width: third, height: 20, fill: '#F8FAFC' }), 'chrome', false),
      tagObject(new Rect({ left: third * 2, top: 0, width: third + 1, height: 20, fill: '#16A34A' }), 'chrome', false),
      makeLine(margin, 152, width - margin, 152, 'rgba(249,115,22,0.45)', 2),
      tagObject(
        new Circle({ left: width - 340, top: -140, radius: 240, fill: 'transparent', stroke: '#F97316', strokeWidth: 3, opacity: 0.2 }),
        'chrome',
        false
      )
    );
  } else if (variant === 'tamil_nadu') {
    canvas.add(
      tagObject(new Rect({ left: 0, top: 0, width: 22, height, fill: accentColor }), 'chrome', false),
      tagObject(new Rect({ left: 22, top: 0, width: 10, height, fill: secondaryColor }), 'chrome', false),
      tagObject(new Rect({ left: 32, top: 0, width: width - 32, height: 12, fill: accentColor, opacity: 0.85 }), 'chrome', false),
      tagObject(
        new Circle({ left: width - 360, top: height - 420, radius: 240, fill: 'transparent', stroke: accentColor, strokeWidth: 3, opacity: 0.2 }),
        'chrome',
        false
      )
    );
  } else if (variant === 'world') {
    for (let x = 120; x < width; x += 150) {
      canvas.add(makeLine(x, 0, x, height, gridColor, 1));
    }
    for (let y = 120; y < height; y += 150) {
      canvas.add(makeLine(0, y, width, y, gridColor, 1));
    }
    canvas.add(
      tagObject(new Circle({ left: width - 420, top: -190, radius: 290, fill: 'transparent', stroke: accentColor, strokeWidth: 3, opacity: 0.28 }), 'chrome', false),
      tagObject(new Circle({ left: width - 330, top: -120, radius: 220, fill: 'transparent', stroke: accentColor, strokeWidth: 2, opacity: 0.18 }), 'chrome', false),
      tagObject(new Rect({ left: 0, top: 0, width, height: 18, fill: accentColor }), 'chrome', false)
    );
  } else if (variant === 'technology') {
    for (let x = 0; x < width; x += 84) {
      canvas.add(makeLine(x, 0, x, height, 'rgba(226,232,240,0.045)', 1));
    }
    for (let y = 0; y < height; y += 84) {
      canvas.add(makeLine(0, y, width, y, 'rgba(226,232,240,0.045)', 1));
    }
    canvas.add(
      tagObject(new Rect({ left: 0, top: 0, width: width * 0.65, height: 14, fill: accentColor }), 'chrome', false),
      tagObject(new Rect({ left: width * 0.65, top: 0, width: width * 0.35, height: 14, fill: secondaryColor }), 'chrome', false)
    );
    const len = 56;
    const o = 40;
    canvas.add(
      makeLine(o, o, o + len, o, accentColor, 4),
      makeLine(o, o, o, o + len, accentColor, 4),
      makeLine(width - o - len, o, width - o, o, accentColor, 4),
      makeLine(width - o, o, width - o, o + len, accentColor, 4),
      makeLine(o, height - o, o + len, height - o, accentColor, 4),
      makeLine(o, height - o - len, o, height - o, accentColor, 4),
      makeLine(width - o - len, height - o, width - o, height - o, accentColor, 4),
      makeLine(width - o, height - o - len, width - o, height - o, accentColor, 4)
    );
  } else if (variant === 'business') {
    canvas.add(
      tagObject(new Rect({ left: 0, top: 0, width, height: 22, fill: accentColor }), 'chrome', false),
      makeLine(margin, 152, width - margin, 152, secondaryColor, 5),
      makeLine(margin, 164, width - margin, 164, accentColor, 2)
    );
    const bars = [110, 150, 130, 190, 230, 210, 275];
    const bw = 46;
    const gap = 18;
    const startX = width - margin - bars.length * (bw + gap);
    const baseY = height - 188;
    bars.forEach((bh, i) => {
      canvas.add(
        tagObject(
          new Rect({ left: startX + i * (bw + gap), top: baseY - bh, width: bw, height: bh, fill: accentColor, opacity: 0.065 }),
          'chrome',
          false
        )
      );
    });
  } else if (variant === 'sports') {
    canvas.add(
      tagObject(
        new Polygon(
          [
            { x: width - 420, y: 0 },
            { x: width, y: 0 },
            { x: width, y: 320 },
            { x: width - 130, y: 320 },
          ],
          { fill: accentColor, opacity: 0.9 }
        ),
        'chrome',
        false
      ),
      tagObject(
        new Polygon(
          [
            { x: width - 490, y: 0 },
            { x: width - 440, y: 0 },
            { x: width - 150, y: 320 },
            { x: width - 200, y: 320 },
          ],
          { fill: secondaryColor, opacity: 0.9 }
        ),
        'chrome',
        false
      ),
      tagObject(new Rect({ left: 0, top: 0, width: 20, height, fill: accentColor }), 'chrome', false),
      tagObject(new Rect({ left: 0, top: height - 16, width, height: 16, fill: secondaryColor }), 'chrome', false)
    );
  } else if (variant === 'science') {
    canvas.add(
      tagObject(new Circle({ left: width - 560, top: -260, radius: 400, fill: 'transparent', stroke: accentColor, strokeWidth: 3, opacity: 0.3 }), 'chrome', false),
      tagObject(new Circle({ left: width - 430, top: -140, radius: 280, fill: 'transparent', stroke: secondaryColor, strokeWidth: 2, opacity: 0.25 }), 'chrome', false),
      tagObject(new Circle({ left: -260, top: height - 420, radius: 300, fill: 'transparent', stroke: accentColor, strokeWidth: 2, opacity: 0.2 }), 'chrome', false),
      tagObject(new Rect({ left: 0, top: 0, width, height: 14, fill: accentColor }), 'chrome', false)
    );
  } else if (variant === 'minimal_editorial') {
    canvas.add(
      tagObject(new Rect({ left: 38, top: 38, width: width - 76, height: height - 76, fill: 'transparent', stroke: '#0F172A', strokeWidth: 4 }), 'chrome', false),
      tagObject(new Rect({ left: 50, top: 50, width: width - 100, height: height - 100, fill: 'transparent', stroke: '#78716C', strokeWidth: 1 }), 'chrome', false),
      makeLine(margin, 152, width - margin, 152, 'rgba(15,23,42,0.7)', 2)
    );
  } else {
    // daily_brief
    canvas.add(
      tagObject(new Rect({ left: 0, top: 0, width, height: 18, fill: accentColor }), 'chrome', false),
      tagObject(new Rect({ left: 42, top: 42, width: width - 84, height: height - 84, fill: 'transparent', stroke: 'rgba(148,163,184,0.2)', strokeWidth: 2 }), 'chrome', false)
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
      // Proceed cleanly
    }
  }

  const { width, height } = FORMAT_DIMENSIONS[style.format] ?? FORMAT_DIMENSIONS['1080x1350'];
  const margin = SAFE_MARGIN_PX;
  const light = isLightHex(style.bgColor);
  const bgEnd = style.bgGradientEnd || DEFAULT_GRADIENT_ENDS[style.layoutVariant] || style.bgColor;
  const summaryFill = light ? '#334155' : '#E2E8F0';
  const cardFill = light ? 'rgba(15,23,42,0.055)' : 'rgba(255,255,255,0.06)';
  const footerBg = light ? 'rgba(241,245,249,0.92)' : 'rgba(6,10,20,0.78)';
  const dividerFill = light ? '#CBD5E1' : 'rgba(100,116,139,0.45)';
  const badgeTextFill = isLightHex(style.accentColor) ? '#0F172A' : '#FFFFFF';

  canvas.clear();
  canvas.setDimensions({ width, height });

  // Multi-stop vertical editorial gradient background
  canvas.backgroundColor = new Gradient({
    type: 'linear',
    coords: { x1: 0, y1: 0, x2: 0, y2: height },
    colorStops: [
      { offset: 0, color: style.bgColor },
      { offset: 1, color: bgEnd },
    ],
  });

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

  const contentLeft = margin + (style.layoutVariant === 'tamil_nadu' || style.layoutVariant === 'sports' || style.layoutVariant === 'breaking' ? 18 : 0);
  const contentRight = width - margin;
  const contentWidth = contentRight - contentLeft;
  const topY = 74;

  // Prominent Category Badge Pill
  const badgeText = (content.badge || content.category || 'WORLD NEWS').toUpperCase().trim();
  const extraDot = style.layoutVariant === 'breaking' ? 24 : 0;
  const badgeLabel = new Textbox(badgeText, {
    left: contentLeft + 26 + extraDot,
    top: topY + 14,
    width: Math.max(140, Math.min(540, badgeText.length * 21 + 24)),
    fontSize: 25,
    fontFamily: FONT_STACK_HEADLINE,
    fontWeight: 700,
    fill: badgeTextFill,
  });
  badgeLabel.initDimensions();
  const badgeRectWidth = Math.max(140, Math.min(580, Math.ceil(badgeLabel.getScaledWidth()) + 52 + extraDot));
  canvas.add(
    tagObject(new Rect({ left: contentLeft, top: topY, width: badgeRectWidth, height: 56, rx: 10, ry: 10, fill: style.accentColor }), 'badge_bg', true)
  );
  if (style.layoutVariant === 'breaking') {
    canvas.add(
      tagObject(new Circle({ left: contentLeft + 20, top: topY + 20, radius: 8, fill: badgeTextFill }), 'badge_dot', false)
    );
  }
  canvas.add(tagObject(badgeLabel, 'badge_text', true));

  // Optional logo
  let logoLoaded = false;
  if (style.showLogo && content.logoUrl && /^https?:\/\//i.test(content.logoUrl)) {
    try {
      const img = await FabricImage.fromURL(content.logoUrl, { crossOrigin: 'anonymous' });
      const scale = Math.min(165 / (img.width || 165), 58 / (img.height || 58), 1);
      img.scale(scale);
      img.set({
        left: contentRight - (img.width || 0) * scale,
        top: topY + Math.max(0, (56 - (img.height || 0) * scale) / 2),
      });
      canvas.add(tagObject(img, 'logo', true));
      logoLoaded = true;
    } catch {
      // Skip logo if CORS blocks anonymous canvas loading
    }
  }

  // Date text
  if (style.showDate && content.date) {
    const dateTb = new Textbox(content.date, {
      left: logoLoaded ? contentLeft + badgeRectWidth + 22 : contentRight - 280,
      top: topY + 15,
      width: 280,
      fontSize: 24,
      fontFamily: FONT_STACK_BODY,
      fontWeight: 500,
      fill: style.mutedColor,
      textAlign: logoLoaded ? 'left' : 'right',
    });
    canvas.add(tagObject(dateTb, 'date', true));
  }

  // Measure & optically center main hero block (eliminates excessive empty space!)
  const zoneTop = 186;
  const footerTopY = height - 188;
  const zoneBottom = footerTopY - 38;
  const zoneHeight = zoneBottom - zoneTop;

  const isIndic = style.language === 'ta' || style.language === 'hi';
  const baseHeadlineSize = isIndic ? Math.min(style.headlineFontSize, 70) : style.headlineFontSize;
  const baseSummarySize = isIndic ? Math.min(style.summaryFontSize, 34) : style.summaryFontSize;

  const kickerBlockH = content.kicker.trim() ? 54 : 0;
  const dividerGapH = 68;
  const summaryPad = content.summary.trim() ? 30 : 0;

  const headlineTb = new Textbox(content.headline || 'Headline', {
    left: contentLeft,
    top: zoneTop,
    width: contentWidth,
    fontSize: baseHeadlineSize,
    fontFamily: FONT_STACK_HEADLINE,
    fontWeight: 700,
    fill: style.textColor,
    lineHeight: isIndic ? 1.28 : 1.15,
  });
  const headlineFit = fitTextboxToHeight(
    headlineTb,
    Math.round((zoneHeight - kickerBlockH - dividerGapH) * 0.56),
    baseHeadlineSize,
    38
  );
  const headlineBlockH = Math.ceil(headlineTb.height ?? 140);

  const summaryTb = new Textbox(content.summary || '', {
    left: contentLeft + 30,
    top: zoneTop,
    width: contentWidth - 48,
    fontSize: baseSummarySize,
    fontFamily: FONT_STACK_BODY,
    fontWeight: 400,
    fill: summaryFill,
    lineHeight: isIndic ? 1.44 : 1.38,
  });
  const remainingSummaryH = Math.max(140, zoneHeight - kickerBlockH - headlineBlockH - dividerGapH - summaryPad * 2);
  const summaryFit = fitTextboxToHeight(summaryTb, remainingSummaryH, baseSummarySize, 24);
  const summaryBlockH = content.summary.trim() ? Math.ceil(summaryTb.height ?? 90) + summaryPad * 2 : 0;

  const totalContentH = kickerBlockH + headlineBlockH + dividerGapH + summaryBlockH;
  const slack = Math.max(0, zoneHeight - totalContentH);
  let cursorY = zoneTop + Math.round(slack * 0.36);

  // Kicker with region tag when meaningful
  if (content.kicker.trim()) {
    let kickerDisplay = content.kicker.toUpperCase();
    const region = (content.region || '').trim();
    if (region && !['global', 'unknown'].includes(region.toLowerCase()) && !kickerDisplay.toLowerCase().includes(region.toLowerCase()) && !badgeText.toLowerCase().includes(region.toLowerCase())) {
      kickerDisplay = `${kickerDisplay}  ·  ${region.toUpperCase()}`;
    }
    canvas.add(
      tagObject(new Rect({ left: contentLeft, top: cursorY + 11, width: 32, height: 6, fill: style.accentColor }), 'kicker_bar', false),
      tagObject(
        new Textbox(kickerDisplay, {
          left: contentLeft + 46,
          top: cursorY,
          width: contentWidth - 46,
          fontSize: 23,
          fontFamily: FONT_STACK_HEADLINE,
          fontWeight: 700,
          fill: style.accentColor,
          charSpacing: 30,
        }),
        'kicker',
        true
      )
    );
    cursorY += kickerBlockH;
  }

  headlineTb.set({ top: cursorY });
  canvas.add(tagObject(headlineTb, 'headline', true));
  cursorY += headlineBlockH + 28;

  canvas.add(
    tagObject(new Rect({ left: contentLeft, top: cursorY, width: 132, height: 8, rx: 4, ry: 4, fill: style.accentColor }), 'accent_divider', true)
  );
  cursorY += 40;

  if (content.summary.trim()) {
    const cardH = Math.ceil(summaryTb.height ?? 90) + summaryPad * 2 - 8;
    canvas.add(
      tagObject(new Rect({ left: contentLeft, top: cursorY, width: contentWidth, height: cardH, rx: 16, ry: 16, fill: cardFill }), 'summary_card', false),
      tagObject(new Rect({ left: contentLeft, top: cursorY + 14, width: 7, height: Math.max(24, cardH - 28), rx: 3, ry: 3, fill: style.accentColor }), 'summary_stripe', false)
    );
    summaryTb.set({ top: cursorY + summaryPad - 4 });
    canvas.add(tagObject(summaryTb, 'summary', true));
  }

  // Elevated Footer Attribution Bar
  canvas.add(
    tagObject(new Rect({ left: 0, top: footerTopY, width, height: height - footerTopY, fill: footerBg }), 'footer_bg', false),
    makeLine(0, footerTopY, width, footerTopY, dividerFill, 2)
  );

  if (style.showSource && content.source) {
    canvas.add(
      tagObject(
        new Textbox(`Source: ${content.source}`, {
          left: contentLeft,
          top: footerTopY + 42,
          width: Math.round(contentWidth * 0.62),
          fontSize: 25,
          fontFamily: FONT_STACK_BODY,
          fontWeight: 500,
          fill: light ? '#0F172A' : '#E2E8F0',
        }),
        'source',
        true
      )
    );
  }

  canvas.add(
    tagObject(
      new Textbox(content.brandName || 'NewsPilot AI', {
        left: contentRight - Math.round(contentWidth * 0.36),
        top: footerTopY + 40,
        width: Math.round(contentWidth * 0.36),
        fontSize: 29,
        fontFamily: FONT_STACK_HEADLINE,
        fontWeight: 700,
        fill: style.accentColor,
        textAlign: 'right',
      }),
      'brand_name',
      true
    ),
    tagObject(
      new Textbox('NewsPilot AI  ·  Verify original publisher attribution before publishing', {
        left: contentLeft,
        top: height - 64,
        width: contentWidth,
        fontSize: 19,
        fontFamily: FONT_STACK_BODY,
        fill: style.mutedColor,
        opacity: 0.78,
      }),
      'editorial_note',
      false
    )
  );

  // Safe margin guide overlay (hidden on PNG export)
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
