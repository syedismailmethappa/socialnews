import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  ExternalLink,
  Film,
  Loader2,
  Pause,
  Play,
  Plus,
  RefreshCw,
  RotateCcw,
  Save,
  Subtitles,
  Trash2,
} from 'lucide-react';
import { toast } from 'sonner';
import {
  mapApiDraft,
  mapApiMediaAsset,
  mapApiVideoProject,
  useAppStore,
} from '../stores/useAppStore';
import { extractApiError, newspilotApi, unwrapList } from '../services/api';
import { DEMO_IMAGES } from '../data/demoData';
import type { LanguageCode, VideoProject, VideoScene } from '../types';

interface VoiceOption {
  id: string;
  name: string;
  provider: string;
  language: LanguageCode;
  voice_id: string;
  gender?: string;
}

const FALLBACK_VOICES: VoiceOption[] = [
  { id: 'edge-en-f', name: 'Neerja — English Female (Edge TTS)', provider: 'edge_tts', language: 'en', voice_id: 'en-IN-NeerjaNeural' },
  { id: 'edge-en-m', name: 'Prabhat — English Male (Edge TTS)', provider: 'edge_tts', language: 'en', voice_id: 'en-IN-PrabhatNeural' },
  { id: 'edge-ta-f', name: 'Pallavi — Tamil Female (Edge TTS)', provider: 'edge_tts', language: 'ta', voice_id: 'ta-IN-PallaviNeural' },
  { id: 'edge-ta-m', name: 'Valluvar — Tamil Male (Edge TTS)', provider: 'edge_tts', language: 'ta', voice_id: 'ta-IN-ValluvarNeural' },
  { id: 'edge-hi-f', name: 'Swara — Hindi Female (Edge TTS)', provider: 'edge_tts', language: 'hi', voice_id: 'hi-IN-SwaraNeural' },
  { id: 'edge-hi-m', name: 'Madhur — Hindi Male (Edge TTS)', provider: 'edge_tts', language: 'hi', voice_id: 'hi-IN-MadhurNeural' },
];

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
    videoProjects,
    articles,
    brandKit,
    backendConnected,
    isDemoMode,
    upsertVideoProject,
  } = useAppStore();

  const requestedProjectId = searchParams.get('projectId') || '';
  const requestedArticleId = searchParams.get('articleId') || '';
  const requestedLang = (searchParams.get('lang') as LanguageCode | null) || null;

  const [selectedProjectId, setSelectedProjectId] = useState<string>(
    requestedProjectId || videoProjects[0]?.id || ''
  );
  const [voices, setVoices] = useState<VoiceOption[]>(FALLBACK_VOICES);
  const [scenes, setScenes] = useState<VideoScene[]>([]);
  const [narrationScript, setNarrationScript] = useState('');
  const [language, setLanguage] = useState<LanguageCode>(requestedLang || 'en');
  const [selectedVoiceId, setSelectedVoiceId] = useState('');
  const [dryRun, setDryRun] = useState(true);
  const [activeSceneIndex, setActiveSceneIndex] = useState(0);
  const [isPlayingPreview, setIsPlayingPreview] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [newArticleId, setNewArticleId] = useState(requestedArticleId || '');
  const [newLang, setNewLang] = useState<LanguageCode>(requestedLang || 'en');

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

  // Sync URL query param -> selected project
  useEffect(() => {
    if (requestedProjectId) {
      setSelectedProjectId(requestedProjectId);
      if (!isDemoMode && backendConnected && !videoProjects.some((p) => p.id === requestedProjectId)) {
        void newspilotApi.videos
          .detail(requestedProjectId)
          .then((resp) => {
            const loaded = mapApiVideoProject(resp.data as Record<string, unknown>);
            upsertVideoProject(loaded);
          })
          .catch((err) => {
            toast.error(extractApiError(err, 'Could not load requested video project.').message);
          });
      }
    } else if (!selectedProjectId && videoProjects[0]?.id) {
      setSelectedProjectId(videoProjects[0].id);
    }
  }, [requestedProjectId, backendConnected, isDemoMode, upsertVideoProject, videoProjects, selectedProjectId]);

  // Load real workspace voice configurations from Django
  useEffect(() => {
    if (isDemoMode || !backendConnected) {
      setVoices(FALLBACK_VOICES);
      return;
    }
    let cancelled = false;
    void newspilotApi.videos
      .voices()
      .then((resp) => {
        if (cancelled) return;
        const list = unwrapList<Record<string, unknown>>(resp.data).map((v) => ({
          id: String(v.id || ''),
          name: String(v.name || v.voice_id || 'Voice'),
          provider: String(v.provider || 'edge_tts'),
          language: (String(v.language || 'en') as LanguageCode),
          voice_id: String(v.voice_id || ''),
          gender: v.gender ? String(v.gender) : undefined,
        }));
        if (list.length > 0) {
          setVoices(list);
        }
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
    setActiveSceneIndex((prev) => (prev < (project.scenes?.length || 0) ? prev : 0));
  }, [project?.id, project?.language, project?.voiceConfigId, project?.narrationScript, project?.scenes]);

  // Ensure default voice matches active language when project has no saved voiceConfigId
  useEffect(() => {
    if (!selectedVoiceId && voices.length > 0) {
      const match = voices.find((v) => v.language === language) ?? voices[0];
      if (match) setSelectedVoiceId(match.id);
    }
  }, [language, voices, selectedVoiceId]);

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
        toast.success('Video render completed and registered in Media Library.');
        void refreshMediaAndDrafts();
      }
    } catch {
      // Avoid toast spam during background polling
    }
  }, [backendConnected, isDemoMode, refreshMediaAndDrafts, upsertVideoProject]);

  // Real backend-driven polling whenever an active render job exists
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
        toast.success('Created new Reel project.');
      }
    } catch (err) {
      toast.error(extractApiError(err, 'Failed to create Reel project.').message);
    } finally {
      setBusy(null);
    }
  };

  const handleSaveProjectSettings = async () => {
    if (!project) return;
    if (isDemoMode) {
      toast.message('Project updated locally in Demo Mode.');
      return;
    }
    setBusy('project');
    try {
      const payload: Record<string, unknown> = {
        language,
        narration_script: narrationScript,
      };
      if (selectedVoiceId && !selectedVoiceId.startsWith('edge-')) {
        payload.voice_config = selectedVoiceId;
      }
      const resp = await newspilotApi.videos.update(project.id, payload);
      upsertVideoProject(mapApiVideoProject(resp.data as Record<string, unknown>));
      toast.success('Project settings and narration script saved.');
    } catch (err) {
      toast.error(extractApiError(err, 'Failed to save project settings.').message);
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
        on_screen_text: 'Add key summary text',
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
      const resp = isRetry
        ? await newspilotApi.videos.retry(project.id, { dry_run: dryRun })
        : await newspilotApi.videos.render(project.id, { dry_run: dryRun });
      const data = resp.data as Record<string, unknown>;
      const rawJob = data.job && typeof data.job === 'object' ? (data.job as Record<string, unknown>) : null;
      lastFetchedMediaForRef.current = null;
      upsertVideoProject({
        ...project,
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
      toast.success(`Queued FFmpeg render job (${String(data.job_id || '').slice(0, 8)}).`);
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

  const isJobActive = Boolean(
    project?.activeJob && (project.activeJob.status === 'queued' || project.activeJob.status === 'leased')
  );
  const currentStepIndex = project
    ? Math.max(
        0,
        PIPELINE_STEPS.findIndex((s) => s.status === project.status)
      )
    : 0;
  const activeScene = scenes[activeSceneIndex] ?? scenes[0];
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

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-display text-2xl font-bold tracking-tight">Video Studio</h1>
          <p className="text-sm text-slate-500 mt-1">
            Compose 1080×1920 vertical 30 FPS H.264/AAC news Reels with Tamil, English, and Hindi narration, burned-in subtitles, and Cloudinary hosting.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          {project && (
            <>
              <label className="inline-flex items-center gap-2 text-xs text-slate-600 dark:text-slate-300 border border-slate-200 dark:border-[#1F2A40] rounded-lg px-3 py-2 bg-white dark:bg-[#0F1624]">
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
                onClick={() => void pollStatus(project.id)}
                title="Refresh render status from Django"
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-200 dark:border-[#1F2A40] text-xs hover:bg-slate-100 dark:hover:bg-[#151E30] disabled:opacity-45"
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
                  title={
                    isJobActive
                      ? 'A render job is already queued or running for this project'
                      : backendConnected && !isDemoMode
                      ? 'Queue MP4 render job for workers/video_worker.py'
                      : 'Requires connected Django backend'
                  }
                  className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-[#3B82F6] text-white text-xs font-semibold disabled:opacity-45 disabled:cursor-not-allowed"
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
      <div className="rounded-xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] p-4 grid md:grid-cols-12 gap-4 items-end">
        <div className="md:col-span-5">
          <label className="block text-[11px] font-medium text-slate-500 mb-1">Active Reel project</label>
          <select
            value={project?.id || ''}
            onChange={(e) => {
              const id = e.target.value;
              setSelectedProjectId(id);
              setSearchParams(id ? { projectId: id } : {});
            }}
            className="w-full rounded-lg border border-slate-300 dark:border-[#1F2A40] bg-white dark:bg-[#090D16] px-3 py-2 text-xs"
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
            className="w-full rounded-lg border border-slate-300 dark:border-[#1F2A40] bg-white dark:bg-[#090D16] px-3 py-2 text-xs"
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
            className="w-full rounded-lg border border-slate-300 dark:border-[#1F2A40] bg-white dark:bg-[#090D16] px-2 py-2 text-xs"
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
            className="w-full inline-flex items-center justify-center gap-1.5 px-3 py-2 rounded-lg border border-[#3B82F6]/40 text-[#3B82F6] text-xs font-semibold hover:bg-[#3B82F6]/10 disabled:opacity-45"
          >
            <Plus className="w-3.5 h-3.5" />
            <span>{busy === 'create' ? 'Creating…' : 'Create Reel'}</span>
          </button>
        </div>
      </div>

      {!project ? (
        <div className="rounded-xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] p-12 text-center space-y-3">
          <Film className="w-9 h-9 mx-auto text-slate-400" />
          <p className="text-sm font-semibold">No video projects yet</p>
          <p className="text-xs text-slate-500 max-w-md mx-auto">
            Approve an article in Editorial Newsroom and click <strong>Generate Reel</strong>, or choose an approved article above to create a 9:16 vertical Reel project.
          </p>
          <Link
            to="/app/news"
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-[#3B82F6] text-white text-xs font-semibold"
          >
            <span>Open Editorial Newsroom</span>
          </Link>
        </div>
      ) : (
        <>
          {/* Real Backend Render Progress & Status Banner */}
          <div className="rounded-xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] p-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
              <div className="flex items-center gap-2 font-semibold">
                {project.status === 'completed' ? (
                  <CheckCircle2 className="w-4 h-4 text-emerald-500" />
                ) : project.status === 'failed' ? (
                  <AlertTriangle className="w-4 h-4 text-red-500" />
                ) : isJobActive ? (
                  <Loader2 className="w-4 h-4 text-[#3B82F6] animate-spin" />
                ) : (
                  <Film className="w-4 h-4 text-slate-400" />
                )}
                <span>
                  Status: <span className="uppercase">{project.status.replace(/_/g, ' ')}</span>
                </span>
                {project.activeJob?.id && (
                  <span className="font-mono text-[11px] text-slate-500">
                    Job {project.activeJob.id.slice(0, 8)} · {project.activeJob.status} · Attempt {project.activeJob.attempts}/{project.activeJob.maxAttempts}
                  </span>
                )}
              </div>
              <span className="font-mono tabular-nums text-slate-500">
                {project.progressPercent}% · 1080×1920 · {project.fps || 30} FPS · H.264/AAC
              </span>
            </div>

            <div className="w-full h-2 rounded-full bg-slate-100 dark:bg-[#151E30] overflow-hidden">
              <div
                className={`h-full transition-all duration-500 ${
                  project.status === 'failed'
                    ? 'bg-red-500'
                    : project.status === 'completed'
                    ? 'bg-emerald-500'
                    : 'bg-[#3B82F6]'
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
                        ? 'border-[#3B82F6] bg-[#3B82F6]/10 text-[#3B82F6] font-semibold'
                        : done
                        ? 'border-emerald-500/30 text-emerald-600 dark:text-emerald-400'
                        : 'border-slate-200 dark:border-[#1F2A40] text-slate-500'
                    }`}
                  >
                    {step.label}
                  </div>
                );
              })}
            </div>

            {project.status === 'queued' && project.activeJob?.status === 'queued' && (
              <p className="text-[11px] text-amber-600 dark:text-amber-400">
                Job is queued in Django and waiting for <code>workers/video_worker.py</code> to claim it. Polling status every 3 seconds.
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
            {/* Vertical 9:16 Preview & Output */}
            <div className="lg:col-span-4 rounded-xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] p-5 flex flex-col items-center space-y-4">
              <div className="relative w-full max-w-[300px] aspect-[9/16] rounded-xl overflow-hidden border border-slate-200 dark:border-[#1F2A40] bg-[#090D16]">
                {project.outputMediaUrl ? (
                  <video src={project.outputMediaUrl} controls className="w-full h-full object-cover" />
                ) : (
                  <>
                    <img
                      src={DEMO_IMAGES.reelPreview}
                      alt="Vertical Reel background preview"
                      referrerPolicy="no-referrer"
                      className="w-full h-full object-cover opacity-50"
                    />
                    <div
                      className="absolute inset-0 p-4 flex flex-col justify-between text-white"
                      style={{
                        background: `linear-gradient(180deg, ${brandKit.primaryColor || '#090D16'}CC 0%, ${brandKit.primaryColor || '#090D16'}88 45%, ${brandKit.primaryColor || '#090D16'}F2 100%)`,
                      }}
                    >
                      <div className="flex items-center justify-between text-[10px] font-mono">
                        <span>{brandKit.brandName}</span>
                        <span>{language.toUpperCase()} · 1080×1920</span>
                      </div>
                      {activeScene ? (
                        <div className="space-y-3">
                          <div className="space-y-1.5">
                            <p
                              className="text-[10px] font-semibold uppercase tracking-wide"
                              style={{ color: brandKit.accentColor || '#60A5FA' }}
                            >
                              {activeScene.onScreenText}
                            </p>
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
                      ) : (
                        <p className="text-xs text-slate-300">No scenes configured.</p>
                      )}
                    </div>
                  </>
                )}
              </div>

              <div className="w-full flex flex-wrap items-center justify-between gap-2 text-xs text-slate-500">
                <button
                  onClick={() => {
                    setIsPlayingPreview((p) => !p);
                    if (!isPlayingPreview) {
                      toast.message('Previewing scene overlay (real MP4 audio/video comes from worker).');
                    }
                  }}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-slate-200 dark:border-[#1F2A40] hover:bg-slate-100 dark:hover:bg-[#151E30]"
                >
                  {isPlayingPreview ? <Pause className="w-3.5 h-3.5" /> : <Play className="w-3.5 h-3.5" />}
                  <span>{isPlayingPreview ? 'Pause overlay' : 'Preview overlay'}</span>
                </button>
                <span className="font-mono tabular-nums">
                  {project.actualDurationSeconds
                    ? `Actual: ${project.actualDurationSeconds.toFixed(1)}s`
                    : `Est: ${totalSeconds.toFixed(1)}s`}
                </span>
              </div>

              {project.outputMediaUrl && (
                <div className="w-full space-y-2 pt-2 border-t border-slate-200 dark:border-[#1F2A40]">
                  <div className="flex items-center gap-2">
                    <a
                      href={project.outputMediaUrl}
                      download={`newspilot-reel-${project.id}.mp4`}
                      target="_blank"
                      rel="noreferrer"
                      className="flex-1 inline-flex items-center justify-center gap-1.5 px-3 py-2 rounded-lg bg-emerald-600 text-white text-xs font-semibold hover:bg-emerald-700"
                    >
                      <Download className="w-3.5 h-3.5" />
                      <span>Download MP4</span>
                    </a>
                    <Link
                      to="/app/media"
                      className="inline-flex items-center gap-1 px-3 py-2 rounded-lg border border-slate-200 dark:border-[#1F2A40] text-xs hover:bg-slate-100 dark:hover:bg-[#151E30]"
                    >
                      <ExternalLink className="w-3.5 h-3.5" />
                      <span>Media Library</span>
                    </Link>
                  </div>
                  {Boolean(ffprobe.width && ffprobe.height) && (
                    <p className="text-[11px] font-mono text-slate-500 text-center">
                      FFprobe: {String(ffprobe.width)}×{String(ffprobe.height)} · {String(ffprobe.video_codec || 'h264')}/{String(ffprobe.audio_codec || 'aac')} · {Number(ffprobe.duration || 0).toFixed(1)}s
                    </p>
                  )}
                </div>
              )}

              <p className="w-full text-[11px] text-slate-500 border-t border-slate-200 dark:border-[#1F2A40] pt-3">
                Brand Kit: <strong>{brandKit.brandName}</strong> ({brandKit.instagramUsername || '@handle'}) · Dry-run saves draft only, never auto-publishes.
              </p>
            </div>

            {/* Script, Language, Voice, Scenes & Subtitles */}
            <div className="lg:col-span-8 space-y-5">
              {/* Language, Voice & Narration Script */}
              <div className="rounded-xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] p-5 space-y-4">
                <div className="grid sm:grid-cols-3 gap-4">
                  <div>
                    <label className="block text-xs font-medium text-slate-500 mb-1.5">Language</label>
                    <select
                      value={language}
                      onChange={(e) => {
                        const nextLang = e.target.value as LanguageCode;
                        setLanguage(nextLang);
                        const match = voices.find((v) => v.language === nextLang);
                        if (match) setSelectedVoiceId(match.id);
                      }}
                      className="w-full rounded-lg border border-slate-300 dark:border-[#1F2A40] bg-white dark:bg-[#090D16] px-3 py-2 text-xs"
                    >
                      <option value="en">English (EN)</option>
                      <option value="ta">Tamil (TA)</option>
                      <option value="hi">Hindi (HI)</option>
                    </select>
                  </div>

                  <div className="sm:col-span-2">
                    <label className="block text-xs font-medium text-slate-500 mb-1.5">AI Voice (Edge TTS / configured provider)</label>
                    <select
                      value={selectedVoiceId}
                      onChange={(e) => setSelectedVoiceId(e.target.value)}
                      className="w-full rounded-lg border border-slate-300 dark:border-[#1F2A40] bg-white dark:bg-[#090D16] px-3 py-2 text-xs"
                    >
                      {sortedVoices.map((v) => (
                        <option key={v.id} value={v.id}>
                          [{v.language.toUpperCase()}] {v.name} ({v.voice_id})
                        </option>
                      ))}
                    </select>
                  </div>
                </div>

                <div>
                  <div className="flex items-center justify-between mb-1.5">
                    <label className="text-xs font-medium text-slate-500">Full narration script</label>
                    <button
                      disabled={isDemoMode || busy !== null}
                      onClick={() => void handleSaveProjectSettings()}
                      className="inline-flex items-center gap-1 text-xs font-medium text-[#3B82F6] hover:underline disabled:opacity-45"
                    >
                      <Save className="w-3.5 h-3.5" />
                      <span>{busy === 'project' ? 'Saving…' : 'Save language, voice & script'}</span>
                    </button>
                  </div>
                  <textarea
                    rows={3}
                    value={narrationScript}
                    onChange={(e) => setNarrationScript(e.target.value)}
                    placeholder="Narration text spoken in the vertical Reel..."
                    className="w-full rounded-lg border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#090D16] px-3 py-2 text-xs leading-relaxed"
                  />
                </div>
              </div>

              {/* Editable Scenes */}
              <div className="rounded-xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] overflow-hidden">
                <div className="px-5 py-3 border-b border-slate-200 dark:border-[#1F2A40] flex items-center justify-between">
                  <h2 className="text-xs font-semibold">Editable Scenes ({scenes.length})</h2>
                  {!isDemoMode && (
                    <button
                      disabled={busy !== null}
                      onClick={() => void handleAddScene()}
                      className="inline-flex items-center gap-1 text-xs text-[#3B82F6] hover:underline disabled:opacity-45"
                    >
                      <Plus className="w-3.5 h-3.5" />
                      <span>Add scene</span>
                    </button>
                  )}
                </div>

                <div className="divide-y divide-slate-200 dark:divide-[#1F2A40]">
                  {scenes.map((scene, idx) => (
                    <div
                      key={scene.id}
                      onClick={() => setActiveSceneIndex(idx)}
                      className={`p-5 space-y-2.5 cursor-pointer transition-colors ${
                        idx === activeSceneIndex ? 'bg-[#3B82F6]/5' : 'hover:bg-slate-50 dark:hover:bg-[#151E30]/50'
                      }`}
                    >
                      <div className="flex flex-wrap items-center justify-between gap-3">
                        <span className="text-xs font-semibold">Scene {scene.order}</span>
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
                            className="w-16 rounded border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#090D16] px-2 py-1 text-xs font-mono"
                          />
                          {!isDemoMode && (
                            <>
                              <button
                                disabled={busy !== null}
                                onClick={(e) => {
                                  e.stopPropagation();
                                  void handleSaveScene(scene);
                                }}
                                className="inline-flex items-center gap-1 text-[#3B82F6] hover:underline disabled:opacity-45"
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
                          className="rounded-lg border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#090D16] px-3 py-1.5 text-xs font-medium"
                        />
                        <input
                          value={scene.sourceCredit}
                          onClick={(e) => e.stopPropagation()}
                          onChange={(e) => updateLocalScene(scene.id, { sourceCredit: e.target.value })}
                          placeholder="Source credit"
                          className="rounded-lg border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#090D16] px-3 py-1.5 text-xs"
                        />
                      </div>

                      <input
                        value={scene.onScreenText}
                        onClick={(e) => e.stopPropagation()}
                        onChange={(e) => updateLocalScene(scene.id, { onScreenText: e.target.value })}
                        placeholder="On-screen caption / kicker text"
                        className="w-full rounded-lg border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#090D16] px-3 py-1.5 text-xs"
                      />

                      <textarea
                        rows={2}
                        value={scene.narrationText}
                        onClick={(e) => e.stopPropagation()}
                        onChange={(e) => updateLocalScene(scene.id, { narrationText: e.target.value })}
                        placeholder="Spoken narration for this scene"
                        className="w-full rounded-lg border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#090D16] px-3 py-2 text-xs leading-relaxed"
                      />
                    </div>
                  ))}
                </div>
              </div>

              {/* Synchronized Subtitles Preview */}
              <div className="rounded-xl border border-slate-200 dark:border-[#1F2A40] bg-white dark:bg-[#0F1624] p-5 space-y-2.5">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2 text-xs font-semibold">
                    <Subtitles className="w-4 h-4 text-[#3B82F6]" />
                    <span>Synchronized SRT Subtitles</span>
                  </div>
                  {!isDemoMode && (
                    <button
                      disabled={busy !== null}
                      onClick={() => void handleGenerateDraftSubtitles()}
                      className="text-xs text-[#3B82F6] hover:underline disabled:opacity-45"
                    >
                      {busy === 'subtitles' ? 'Generating…' : 'Refresh draft SRT'}
                    </button>
                  )}
                </div>
                <pre className="max-h-44 overflow-auto rounded-lg border border-slate-200 dark:border-[#1F2A40] bg-slate-50 dark:bg-[#090D16] p-3 text-[11px] font-mono leading-relaxed whitespace-pre-wrap text-slate-600 dark:text-slate-300">
                  {project.subtitlesSrt || 'No SRT subtitles yet. Click "Refresh draft SRT" for a pacing preview; exact timestamps are generated during narration synthesis by workers/video_worker.py.'}
                </pre>
              </div>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
