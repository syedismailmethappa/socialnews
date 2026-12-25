import { useEffect, useState } from 'react';
import { Film, Play, Pause, Save } from 'lucide-react';
import { toast } from 'sonner';
import { useAppStore } from '../stores/useAppStore';
import { extractApiError, newspilotApi } from '../services/api';
import { DEMO_IMAGES } from '../data/demoData';

const VOICE_OPTIONS = [
  'en-IN-NeerjaNeural (English Female · Edge TTS dev)',
  'en-IN-PrabhatNeural (English Male · Edge TTS dev)',
  'ta-IN-PallaviNeural (Tamil Female · Edge TTS dev)',
  'ta-IN-ValluvarNeural (Tamil Male · Edge TTS dev)',
  'hi-IN-SwaraNeural (Hindi Female · Edge TTS dev)',
  'hi-IN-MadhurNeural (Hindi Male · Edge TTS dev)',
];

export function VideoStudioPage() {
  const { videoProjects, brandKit, backendConnected, isDemoMode, upsertVideoProject } = useAppStore();
  const project = videoProjects[0];

  const [scenes, setScenes] = useState(project?.scenes ?? []);
  const [activeSceneIndex, setActiveSceneIndex] = useState(0);
  const [selectedVoice, setSelectedVoice] = useState(VOICE_OPTIONS[0]);
  const [isPlayingPreview, setIsPlayingPreview] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    setScenes(project?.scenes ?? []);
    setActiveSceneIndex(0);
  }, [project?.id, project?.scenes]);

  if (!project || scenes.length === 0) {
    return (
      <div className="space-y-6">
        <div>
          <h1 className="font-display text-2xl font-bold tracking-tight">Video Studio</h1>
          <p className="text-sm text-slate-500 mt-1">
            Compose 9:16 H.264/AAC vertical news Reels with synchronized subtitles, lower-third credits, and multilingual voice-over.
          </p>
        </div>
        <div className="rounded-xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] p-10 text-center space-y-2">
          <Film className="w-8 h-8 mx-auto text-slate-400" />
          <p className="text-sm font-semibold">No video projects yet</p>
          <p className="text-xs text-slate-500 max-w-md mx-auto">
            {isDemoMode
              ? 'Switch back to Demo Mode sample data or sign in to create a real Reel project.'
              : 'Approve daily news stories to generate a narrated 9:16 recap Reel via your Django backend and FFmpeg worker.'}
          </p>
        </div>
      </div>
    );
  }

  const activeScene = scenes[activeSceneIndex] ?? scenes[0];
  const totalSeconds = scenes.reduce((sum, s) => sum + s.durationSeconds, 0);

  const updateNarration = (id: string, narrationText: string) => {
    setScenes((prev) => prev.map((s) => (s.id === id ? { ...s, narrationText } : s)));
  };

  const handleSaveScene = async (sceneId: string, narrationText: string) => {
    if (isDemoMode) {
      toast.message('Scene edited in Demo Mode.');
      return;
    }
    setBusy(true);
    try {
      await newspilotApi.videos.updateScene(sceneId, { narration_text: narrationText });
      upsertVideoProject({ ...project, scenes });
      toast.success('Scene narration saved to database.');
    } catch (err) {
      toast.error(extractApiError(err, 'Failed to save scene narration.').message);
    } finally {
      setBusy(false);
    }
  };

  const handleQueueRender = async () => {
    if (isDemoMode) {
      toast.info('MP4 rendering requires signing in to Django with the FFmpeg worker.');
      return;
    }
    setBusy(true);
    try {
      const resp = await newspilotApi.videos.render(project.id);
      upsertVideoProject({ ...project, status: (resp.data?.project_status as typeof project.status) || 'queued' });
      toast.success(`Queued FFmpeg render job (${resp.data?.job_id || 'queued'}).`);
    } catch (err) {
      toast.error(extractApiError(err, 'Failed to queue render job.').message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-display text-2xl font-bold tracking-tight">Video Studio</h1>
          <p className="text-sm text-slate-500 mt-1">
            Compose 9:16 H.264/AAC vertical news Reels with synchronized subtitles, lower-third credits, and multilingual voice-over.
          </p>
          {project.errorMessage && (
            <p className="text-xs text-red-500 mt-1">{project.errorMessage}</p>
          )}
        </div>
        <button
          disabled={!backendConnected || isDemoMode || busy}
          onClick={() => void handleQueueRender()}
          title={backendConnected && !isDemoMode ? 'Render MP4 via Django worker queue' : 'Requires connected Django & FFmpeg worker'}
          className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-[#3B82F6] text-white text-xs font-semibold disabled:opacity-45 disabled:cursor-not-allowed"
        >
          <Film className="w-4 h-4" />
          <span>{isDemoMode ? 'Render disabled (Demo Mode)' : `Render MP4 (${project.status})`}</span>
        </button>
      </div>

      <div className="grid lg:grid-cols-12 gap-6 items-start">
        {/* Vertical 9:16 Preview */}
        <div className="lg:col-span-4 rounded-xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] p-5 flex flex-col items-center space-y-4">
          <div className="relative w-full max-w-[290px] aspect-[9/16] rounded-xl overflow-hidden border border-slate-200 dark:border-[#1F2A40] bg-[#090D16]">
            {project.outputMediaUrl ? (
              <video src={project.outputMediaUrl} controls className="w-full h-full object-cover" />
            ) : (
              <>
                <img
                  src={DEMO_IMAGES.reelPreview}
                  alt="Vertical Reel background preview"
                  referrerPolicy="no-referrer"
                  className="w-full h-full object-cover"
                />
                <div className="absolute inset-0 bg-gradient-to-t from-black/92 via-black/30 to-black/35 p-4 flex flex-col justify-between text-white">
                  <div className="flex items-center justify-between text-[10px] font-mono">
                    <span>{brandKit.brandName}</span>
                    <span>1080×1920 · 30fps</span>
                  </div>
                  <div className="space-y-3">
                    <div className="space-y-1">
                      <p className="text-[10px] font-semibold text-[#60A5FA]">{activeScene.onScreenText}</p>
                      <p className="font-display font-bold text-base leading-snug">{activeScene.headline}</p>
                    </div>
                    <div className="rounded bg-black/75 border border-white/10 p-2.5 text-[11px] leading-relaxed">
                      {activeScene.narrationText}
                    </div>
                    <div className="flex items-center justify-between text-[10px] text-slate-300 border-t border-white/15 pt-2">
                      <span>Source: {activeScene.sourceCredit}</span>
                      <span className="font-mono tabular-nums">{activeScene.durationSeconds}s</span>
                    </div>
                  </div>
                </div>
              </>
            )}
          </div>
          <div className="w-full flex items-center justify-between text-xs text-slate-500">
            <button
              onClick={() => {
                setIsPlayingPreview((p) => !p);
                if (!isPlayingPreview) {
                  toast.message('Previewing scene captions (real audio/MP4 synthesis requires worker).');
                }
              }}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-slate-200 dark:border-[#1F2A40] hover:bg-slate-100 dark:hover:bg-[#151E30]"
            >
              {isPlayingPreview ? <Pause className="w-3.5 h-3.5" /> : <Play className="w-3.5 h-3.5" />}
              <span>{isPlayingPreview ? 'Pause preview' : 'Preview scene'}</span>
            </button>
            <span className="font-mono tabular-nums">Total: {totalSeconds}s</span>
          </div>
        </div>

        {/* Scene List & Script Editor */}
        <div className="lg:col-span-8 space-y-5">
          <div className="rounded-xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] p-5 grid sm:grid-cols-2 gap-4">
            <div>
              <label className="block text-xs font-medium text-slate-500 mb-1.5">Voice provider & speaker</label>
              <select
                value={selectedVoice}
                onChange={(e) => setSelectedVoice(e.target.value)}
                className="w-full rounded-lg border border-slate-300 dark:border-[#1F2A40] bg-white dark:bg-[#090D16] px-3 py-2 text-xs"
              >
                {VOICE_OPTIONS.map((v) => (
                  <option key={v} value={v}>{v}</option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-500 mb-1.5">Output specification</label>
              <div className="rounded-lg border border-slate-200 dark:border-[#1F2A40] bg-slate-50 dark:bg-[#090D16] px-3 py-2 text-xs font-mono text-slate-600 dark:text-slate-300">
                MP4 · H.264 / AAC · 1080×1920 · {project.progressPercent}% complete
              </div>
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] divide-y divide-slate-200 dark:divide-[#1F2A40]">
            {scenes.map((scene, idx) => (
              <div
                key={scene.id}
                onClick={() => setActiveSceneIndex(idx)}
                className={`p-5 cursor-pointer transition-colors ${
                  idx === activeSceneIndex ? 'bg-[#3B82F6]/5' : 'hover:bg-slate-50 dark:hover:bg-[#151E30]/50'
                }`}
              >
                <div className="flex items-center justify-between gap-4 mb-2">
                  <span className="text-xs font-semibold">
                    Scene {scene.order} · {scene.headline}
                  </span>
                  <span className="font-mono text-xs tabular-nums text-slate-500">
                    {scene.durationSeconds}s · {scene.transition}
                  </span>
                </div>
                <textarea
                  rows={2}
                  value={scene.narrationText}
                  onChange={(e) => updateNarration(scene.id, e.target.value)}
                  className="w-full rounded-lg border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#090D16] px-3 py-2 text-xs leading-relaxed"
                />
                <div className="flex items-center justify-between mt-1.5">
                  <p className="text-[11px] text-slate-500">Source credit: {scene.sourceCredit}</p>
                  {!isDemoMode && (
                    <button
                      disabled={busy}
                      onClick={(e) => {
                        e.stopPropagation();
                        void handleSaveScene(scene.id, scene.narrationText);
                      }}
                      className="inline-flex items-center gap-1 text-[11px] text-[#3B82F6] hover:underline disabled:opacity-50"
                    >
                      <Save className="w-3 h-3" />
                      <span>Save scene</span>
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
