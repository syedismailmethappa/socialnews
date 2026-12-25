import { useEffect, useRef, useState } from 'react';
import { Canvas, Rect, Textbox } from 'fabric';
import { Download, Save, Trash2, Type } from 'lucide-react';
import { toast } from 'sonner';
import { useAppStore, mapApiTemplate } from '../stores/useAppStore';
import { extractApiError, newspilotApi } from '../services/api';
import type { ContentTemplate } from '../types';

const FALLBACK_TEMPLATE: ContentTemplate = {
  id: 'blank-portrait',
  name: 'Blank News Card',
  category: 'daily_headline',
  format: '1080x1350',
  language: 'en',
  accentColor: '#3B82F6',
  bgColor: '#090D16',
  textColor: '#F8FAFC',
  kickerText: 'DAILY BRIEF',
  headlineSample: 'Enter your headline here',
  summarySample: 'Connect or select a news story to populate this branded graphic.',
  isSystemPreset: false,
  version: 1,
};

export function TemplateStudioPage() {
  const { templates, saveTemplate, upsertTemplate, removeTemplateLocal, brandKit, isDemoMode } = useAppStore();
  const [selectedId, setSelectedId] = useState<string>(templates[0]?.id ?? FALLBACK_TEMPLATE.id);
  const activeTemplate: ContentTemplate =
    templates.find((t) => t.id === selectedId) ?? templates[0] ?? FALLBACK_TEMPLATE;

  const [templateName, setTemplateName] = useState(activeTemplate.name);
  const [headlineText, setHeadlineText] = useState(activeTemplate.headlineSample);
  const [summaryText, setSummaryText] = useState(activeTemplate.summarySample);
  const [accentColor, setAccentColor] = useState(activeTemplate.accentColor);
  const [bgColor, setBgColor] = useState(activeTemplate.bgColor);
  const [kickerText, setKickerText] = useState(activeTemplate.kickerText);
  const [saving, setSaving] = useState(false);

  const canvasElRef = useRef<HTMLCanvasElement | null>(null);
  const fabricRef = useRef<Canvas | null>(null);

  const displayDims =
    activeTemplate.format === '1080x1080'
      ? { width: 420, height: 420 }
      : activeTemplate.format === '1080x1920'
      ? { width: 320, height: 568 }
      : { width: 390, height: 488 };

  useEffect(() => {
    setTemplateName(activeTemplate.name);
    setHeadlineText(activeTemplate.headlineSample);
    setSummaryText(activeTemplate.summarySample);
    setAccentColor(activeTemplate.accentColor);
    setBgColor(activeTemplate.bgColor);
    setKickerText(activeTemplate.kickerText);
  }, [activeTemplate]);

  useEffect(() => {
    if (!canvasElRef.current) return;
    if (fabricRef.current) {
      fabricRef.current.dispose();
    }
    const canvas = new Canvas(canvasElRef.current, {
      width: displayDims.width,
      height: displayDims.height,
      backgroundColor: bgColor,
    });
    fabricRef.current = canvas;

    const accentBar = new Rect({
      left: 32,
      top: 34,
      width: 56,
      height: 5,
      fill: accentColor,
      rx: 2,
      ry: 2,
    });

    const kicker = new Textbox(kickerText, {
      left: 32,
      top: 52,
      width: displayDims.width - 64,
      fontSize: 12,
      fontFamily: 'Plus Jakarta Sans, Noto Sans Tamil, Noto Sans Devanagari, sans-serif',
      fill: '#94A3B8',
      fontWeight: 600,
    });

    const headline = new Textbox(headlineText, {
      left: 32,
      top: 90,
      width: displayDims.width - 64,
      fontSize: activeTemplate.format === '1080x1080' ? 24 : 27,
      fontFamily: 'Plus Jakarta Sans, Noto Sans Tamil, Noto Sans Devanagari, sans-serif',
      fill: activeTemplate.textColor,
      fontWeight: 700,
      lineHeight: 1.2,
    });

    const summary = new Textbox(summaryText, {
      left: 32,
      top: activeTemplate.format === '1080x1920' ? 265 : 230,
      width: displayDims.width - 64,
      fontSize: 14,
      fontFamily: 'DM Sans, Noto Sans Tamil, Noto Sans Devanagari, sans-serif',
      fill: activeTemplate.textColor === '#0F172A' ? '#475569' : '#CBD5E1',
      lineHeight: 1.45,
    });

    const footer = new Textbox(`Source: ${brandKit.brandName}`, {
      left: 32,
      top: displayDims.height - 46,
      width: displayDims.width - 64,
      fontSize: 11,
      fontFamily: 'DM Sans, sans-serif',
      fill: accentColor,
      fontWeight: 600,
    });

    canvas.add(accentBar, kicker, headline, summary, footer);
    canvas.renderAll();

    return () => {
      canvas.dispose();
      fabricRef.current = null;
    };
  }, [activeTemplate, accentColor, bgColor, kickerText, headlineText, summaryText, brandKit.brandName, displayDims.width, displayDims.height]);

  const handleAddText = () => {
    const canvas = fabricRef.current;
    if (!canvas) return;
    const tb = new Textbox('{{source}}', {
      left: 40,
      top: displayDims.height - 96,
      width: 220,
      fontSize: 14,
      fill: '#E2E8F0',
      fontFamily: 'DM Sans, sans-serif',
    });
    canvas.add(tb);
    canvas.setActiveObject(tb);
    canvas.renderAll();
    toast.success('Added draggable text layer.');
  };

  const handleExportPng = () => {
    const canvas = fabricRef.current;
    if (!canvas) return;
    const dataUrl = canvas.toDataURL({ format: 'png', multiplier: 2 });
    const a = document.createElement('a');
    a.href = dataUrl;
    a.download = `${templateName.toLowerCase().replace(/\s+/g, '-')}.png`;
    a.click();
    toast.success('Exported PNG graphic.');
  };

  const handleSave = async () => {
    const payload = {
      name: templateName.trim() || activeTemplate.name,
      category: activeTemplate.category,
      format: activeTemplate.format,
      language: activeTemplate.language,
      canvas_json: {
        accentColor,
        bgColor,
        textColor: activeTemplate.textColor,
        kickerText,
        headlineSample: headlineText,
        summarySample: summaryText,
      },
    };

    if (isDemoMode) {
      saveTemplate({
        ...activeTemplate,
        name: payload.name,
        kickerText,
        headlineSample: headlineText,
        summarySample: summaryText,
        accentColor,
        bgColor,
      });
      toast.message(`Saved "${payload.name}" in Demo Mode.`);
      return;
    }

    setSaving(true);
    try {
      const canUpdateExisting =
        activeTemplate.id !== FALLBACK_TEMPLATE.id && !activeTemplate.isSystemPreset;
      const resp = canUpdateExisting
        ? await newspilotApi.templates.update(activeTemplate.id, payload)
        : await newspilotApi.templates.create(payload);
      const saved = mapApiTemplate(resp.data as Record<string, unknown>);
      upsertTemplate(saved);
      setSelectedId(saved.id);
      toast.success(`Saved "${saved.name}" (v${saved.version}) to database.`);
    } catch (err) {
      toast.error(extractApiError(err, 'Failed to save template.').message);
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async () => {
    if (isDemoMode || activeTemplate.isSystemPreset || activeTemplate.id === FALLBACK_TEMPLATE.id) return;
    setSaving(true);
    try {
      await newspilotApi.templates.remove(activeTemplate.id);
      removeTemplateLocal(activeTemplate.id);
      setSelectedId(templates.find((t) => t.id !== activeTemplate.id)?.id ?? FALLBACK_TEMPLATE.id);
      toast.success('Template deleted.');
    } catch (err) {
      toast.error(extractApiError(err, 'Failed to delete template.').message);
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-display text-2xl font-bold tracking-tight">Template Studio</h1>
          <p className="text-sm text-slate-500 mt-1">
            Interactive Fabric.js canvas editor with multilingual Unicode support, dynamic placeholders, and PNG export.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            onClick={handleAddText}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] text-xs font-medium hover:bg-slate-100 dark:hover:bg-[#151E30]"
          >
            <Type className="w-3.5 h-3.5" />
            <span>Add text</span>
          </button>
          {!isDemoMode && !activeTemplate.isSystemPreset && activeTemplate.id !== FALLBACK_TEMPLATE.id && (
            <button
              disabled={saving}
              onClick={() => void handleDelete()}
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-red-500/25 text-red-600 dark:text-red-400 text-xs font-medium hover:bg-red-500/10 disabled:opacity-60"
            >
              <Trash2 className="w-3.5 h-3.5" />
              <span>Delete</span>
            </button>
          )}
          <button
            disabled={saving}
            onClick={() => void handleSave()}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] text-xs font-medium hover:bg-slate-100 dark:hover:bg-[#151E30] disabled:opacity-60"
          >
            <Save className="w-3.5 h-3.5" />
            <span>{saving ? 'Saving…' : activeTemplate.isSystemPreset || activeTemplate.id === FALLBACK_TEMPLATE.id ? 'Save copy' : 'Save version'}</span>
          </button>
          <button
            onClick={handleExportPng}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-[#3B82F6] text-white text-xs font-semibold hover:bg-[#2563EB]"
          >
            <Download className="w-3.5 h-3.5" />
            <span>Export PNG</span>
          </button>
        </div>
      </div>

      <div className="grid lg:grid-cols-12 gap-6 items-start">
        <div className="lg:col-span-3 rounded-xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] p-3 max-h-[640px] overflow-y-auto space-y-1.5">
          <p className="px-2 py-1 text-xs font-semibold text-slate-500">Templates ({templates.length})</p>
          {templates.length === 0 && (
            <p className="px-2 py-3 text-xs text-slate-500">
              No saved templates yet. Customize the blank card and click Save copy.
            </p>
          )}
          {templates.map((tpl) => (
            <button
              key={tpl.id}
              onClick={() => setSelectedId(tpl.id)}
              className={`w-full text-left px-3 py-2.5 rounded-lg text-xs transition-colors ${
                tpl.id === selectedId
                  ? 'bg-[#3B82F6]/12 text-[#1D4ED8] dark:text-[#60A5FA] font-semibold'
                  : 'text-slate-700 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-[#151E30]'
              }`}
            >
              <div>{tpl.name}</div>
              <div className="text-[11px] opacity-65 mt-0.5 font-mono">
                {tpl.format} · {tpl.language.toUpperCase()} · v{tpl.version}
                {tpl.isSystemPreset ? ' · preset' : ''}
              </div>
            </button>
          ))}
        </div>

        <div className="lg:col-span-5 rounded-xl border border-slate-200 dark:border-[#1F2A40] bg-slate-100 dark:bg-[#0B101B] p-6 flex items-center justify-center min-h-[560px]">
          <div className="shadow-2xl rounded-lg overflow-hidden border border-white/10">
            <canvas ref={canvasElRef} />
          </div>
        </div>

        <div className="lg:col-span-4 rounded-xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] p-5 space-y-4">
          <h2 className="font-display font-semibold text-sm">Layer properties</h2>
          <div>
            <label className="block text-xs text-slate-500 mb-1">Template name</label>
            <input
              value={templateName}
              onChange={(e) => setTemplateName(e.target.value)}
              className="w-full rounded-lg border border-slate-300 dark:border-[#1F2A40] bg-transparent px-3 py-2 text-xs"
            />
          </div>
          <div>
            <label className="block text-xs text-slate-500 mb-1">Kicker / Category</label>
            <input
              value={kickerText}
              onChange={(e) => setKickerText(e.target.value)}
              className="w-full rounded-lg border border-slate-300 dark:border-[#1F2A40] bg-transparent px-3 py-2 text-xs"
            />
          </div>
          <div>
            <label className="block text-xs text-slate-500 mb-1">Headline text (supports EN / TA / HI)</label>
            <textarea
              rows={3}
              value={headlineText}
              onChange={(e) => setHeadlineText(e.target.value)}
              className="w-full rounded-lg border border-slate-300 dark:border-[#1F2A40] bg-transparent px-3 py-2 text-xs"
            />
          </div>
          <div>
            <label className="block text-xs text-slate-500 mb-1">Summary text</label>
            <textarea
              rows={3}
              value={summaryText}
              onChange={(e) => setSummaryText(e.target.value)}
              className="w-full rounded-lg border border-slate-300 dark:border-[#1F2A40] bg-transparent px-3 py-2 text-xs"
            />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-xs text-slate-500 mb-1">Accent color</label>
              <input
                type="color"
                value={accentColor}
                onChange={(e) => setAccentColor(e.target.value)}
                className="w-full h-9 rounded border border-slate-300 dark:border-[#1F2A40] bg-transparent"
              />
            </div>
            <div>
              <label className="block text-xs text-slate-500 mb-1">Background</label>
              <input
                type="color"
                value={bgColor}
                onChange={(e) => setBgColor(e.target.value)}
                className="w-full h-9 rounded border border-slate-300 dark:border-[#1F2A40] bg-transparent"
              />
            </div>
          </div>
          <div className="pt-3 border-t border-slate-200 dark:border-[#1F2A40]">
            <p className="text-[11px] font-medium text-slate-500 mb-2">Dynamic server-side placeholders</p>
            <p className="font-mono text-[11px] text-slate-600 dark:text-slate-400 leading-relaxed">
              {'{{headline}}'} · {'{{summary}}'} · {'{{category}}'} · {'{{date}}'} · {'{{source}}'} · {'{{brand_name}}'} · {'{{headline_number}}'}
            </p>
          </div>
        </div>
      </div>
    </div>
  );
}
