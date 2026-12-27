import { dispatchGitHubWorkflow, redactSecrets } from "./github.ts";
import type { GitHubDispatchParams, GitHubDispatchResult } from "./github.ts";
import type {
  DispatchDecision,
  Env,
  LockConfirmRequest,
  LockReleaseRequest,
  LockReserveRequest,
  LockReserveResponse,
  QueueReadiness,
  ScheduledTickSummary,
  SchedulerMode,
  TickTargetResult,
  WorkflowTarget,
} from "./types.ts";

export interface LockClient {
  reserve(req: LockReserveRequest): Promise<LockReserveResponse>;
  confirm(req: LockConfirmRequest): Promise<void>;
  release(req: LockReleaseRequest): Promise<void>;
}

export interface ScheduledTickEvent {
  cron: string;
  scheduledTime: number;
}

export interface SchedulerDeps {
  fetchImpl?: typeof fetch;
  lockClient?: LockClient;
  dispatchFn?: (params: GitHubDispatchParams) => Promise<GitHubDispatchResult>;
  nowMs?: () => number;
  idGenerator?: () => string;
  log?: (entry: unknown) => void;
}

export function isTrue(value: string | undefined): boolean {
  return String(value ?? "").trim().toLowerCase() === "true";
}

export function parsePositiveInt(value: string | undefined, fallback: number): number {
  const parsed = Number.parseInt(String(value ?? ""), 10);
  return Number.isFinite(parsed) && parsed > 0 ? parsed : fallback;
}

export function getSchedulerMode(env: Env): SchedulerMode {
  return String(env.SCHEDULER_MODE ?? "test").trim().toLowerCase() === "live"
    ? "live"
    : "test";
}

export function isPlaceholderValue(value: string | undefined): boolean {
  const trimmed = String(value ?? "").trim();
  return !trimmed || trimmed.includes("REPLACE_WITH_");
}

/**
 * Create a LockClient backed by the singleton SchedulerLock Durable Object.
 */
export function createDurableObjectLockClient(
  namespace: DurableObjectNamespace
): LockClient {
  const getStub = () => {
    const id = namespace.idFromName("ismanews-scheduler-global");
    return namespace.get(id);
  };

  return {
    async reserve(req: LockReserveRequest): Promise<LockReserveResponse> {
      const stub = getStub();
      const resp = await stub.fetch("https://scheduler-lock/reserve", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify(req),
      });
      return (await resp.json()) as LockReserveResponse;
    },

    async confirm(req: LockConfirmRequest): Promise<void> {
      const stub = getStub();
      await stub.fetch("https://scheduler-lock/confirm", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify(req),
      });
    },

    async release(req: LockReleaseRequest): Promise<void> {
      const stub = getStub();
      await stub.fetch("https://scheduler-lock/release", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify(req),
      });
    },
  };
}

/**
 * Query the strictly read-only Django queue-readiness endpoint using the existing
 * internal worker token. Never mutates backend state.
 */
export async function fetchQueueReadiness(
  env: Env,
  fetchImpl: typeof fetch = fetch,
  timeoutMs = 15_000
): Promise<QueueReadiness> {
  if (isPlaceholderValue(env.BACKEND_API_URL)) {
    throw new Error("BACKEND_API_URL is not configured.");
  }
  const token = String(env.WORKER_SERVICE_TOKEN ?? "").trim();
  if (!token) {
    throw new Error("WORKER_SERVICE_TOKEN secret is not configured.");
  }

  const base = env.BACKEND_API_URL.replace(/\/+$/, "");
  const url = `${base}/api/v1/automation/internal/queue-readiness/`;

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const resp = await fetchImpl(url, {
      method: "GET",
      headers: {
        Authorization: `Bearer ${token}`,
        Accept: "application/json",
        "User-Agent": "ismanews-scheduler/1.0",
      },
      signal: controller.signal,
    });

    if (!resp.ok) {
      const body = await resp.text().catch(() => "");
      throw new Error(
        redactSecrets(
          `Queue readiness endpoint returned HTTP ${resp.status}: ${body}`,
          [token]
        )
      );
    }

    const data = (await resp.json()) as QueueReadiness;
    if (!data || !data.publishing || !data.video || !data.image || !data.news) {
      throw new Error("Queue readiness response is missing required sections.");
    }
    return data;
  } finally {
    clearTimeout(timer);
  }
}

function buildPublishDecision(readiness: QueueReadiness, env: Env): DispatchDecision {
  const mode = getSchedulerMode(env);
  const isLiveMode = mode === "live";
  const dispatchInTest = isTrue(env.DISPATCH_IN_TEST_MODE);
  const workflowFile = env.WORKFLOW_PUBLISH?.trim() || "scheduled-publish.yml";
  const cooldownSeconds = parsePositiveInt(env.PUBLISH_COOLDOWN_SECONDS, 240);

  if (!readiness.publishing.has_due_work) {
    return {
      target: "publish",
      workflowFile,
      shouldDispatch: false,
      dryRun: true,
      triggerSource: "external_schedule",
      cooldownSeconds,
      simulateOnly: false,
      reason: "No due publishing posts or queued publish jobs.",
    };
  }

  if (!isLiveMode) {
    return {
      target: "publish",
      workflowFile,
      shouldDispatch: true,
      dryRun: true,
      triggerSource: "external_schedule",
      cooldownSeconds,
      simulateOnly: !dispatchInTest,
      reason: dispatchInTest
        ? "Test mode: dispatching dry-run publish check for due work."
        : "Test mode: would dispatch dry-run publish check (DISPATCH_IN_TEST_MODE=false).",
    };
  }

  // Dual-gate live publishing enforcement: BOTH Worker env gates AND backend live readiness must be true.
  const workerAllowLive = isTrue(env.ALLOW_LIVE_PUBLISHING);
  const workerAllowScheduledLive = isTrue(env.ENABLE_SCHEDULED_LIVE_PUBLISHING);
  if (!workerAllowLive || !workerAllowScheduledLive) {
    return {
      target: "publish",
      workflowFile,
      shouldDispatch: false,
      dryRun: true,
      triggerSource: "external_schedule",
      cooldownSeconds,
      simulateOnly: false,
      reason:
        "Live publishing blocked: both ALLOW_LIVE_PUBLISHING and ENABLE_SCHEDULED_LIVE_PUBLISHING must be true on scheduler.",
    };
  }

  if (!readiness.scheduled_live_ready) {
    return {
      target: "publish",
      workflowFile,
      shouldDispatch: false,
      dryRun: true,
      triggerSource: "external_schedule",
      cooldownSeconds,
      simulateOnly: false,
      reason: "Live publishing blocked: backend reported scheduled_live_ready=false.",
    };
  }

  if (readiness.publishing.due_live_ready <= 0) {
    return {
      target: "publish",
      workflowFile,
      shouldDispatch: false,
      dryRun: true,
      triggerSource: "external_schedule",
      cooldownSeconds,
      simulateOnly: false,
      reason: "Due publishing items exist, but none are eligible for live publishing (editorial/rights/account safeguards).",
    };
  }

  return {
    target: "publish",
    workflowFile,
    shouldDispatch: true,
    dryRun: false,
    triggerSource: "external_schedule",
    cooldownSeconds,
    simulateOnly: false,
    reason: `Dispatching scheduled live publish for ${readiness.publishing.due_live_ready} eligible post(s).`,
  };
}

function buildVideoDecision(readiness: QueueReadiness, env: Env): DispatchDecision {
  const mode = getSchedulerMode(env);
  const isLiveMode = mode === "live";
  const dispatchInTest = isTrue(env.DISPATCH_IN_TEST_MODE);
  const workflowFile = env.WORKFLOW_VIDEO?.trim() || "video-render.yml";
  const cooldownSeconds = parsePositiveInt(env.VIDEO_COOLDOWN_SECONDS, 840);

  if (!readiness.video.has_work) {
    return {
      target: "video",
      workflowFile,
      shouldDispatch: false,
      dryRun: true,
      triggerSource: "external_schedule",
      cooldownSeconds,
      simulateOnly: false,
      reason: "No queued or stale-leased video render jobs.",
    };
  }

  const readyCount = readiness.video.queued_ready + readiness.video.stale_leased;
  return {
    target: "video",
    workflowFile,
    shouldDispatch: true,
    dryRun: !isLiveMode,
    triggerSource: "external_schedule",
    cooldownSeconds,
    simulateOnly: !isLiveMode && !dispatchInTest,
    reason: isLiveMode
      ? `Dispatching video render worker for ${readyCount} pending job(s).`
      : dispatchInTest
        ? `Test mode: dispatching dry-run video render check for ${readyCount} pending job(s).`
        : `Test mode: would dispatch video render worker for ${readyCount} pending job(s).`,
  };
}

function buildNewsDecision(readiness: QueueReadiness, env: Env): DispatchDecision {
  const mode = getSchedulerMode(env);
  const isLiveMode = mode === "live";
  const dispatchInTest = isTrue(env.DISPATCH_IN_TEST_MODE);
  const workflowFile = env.WORKFLOW_NEWS?.trim() || "daily-news.yml";
  const cooldownSeconds = parsePositiveInt(env.NEWS_COOLDOWN_SECONDS, 1800);

  const hasNewsJobs =
    readiness.news.queued_ready > 0 || readiness.news.stale_leased > 0;
  const hasImageJobs = readiness.image.has_work;
  const slotNeedsTrigger =
    readiness.automation_enabled && readiness.news.slot_needs_trigger;

  if (!hasNewsJobs && !hasImageJobs && !slotNeedsTrigger) {
    return {
      target: "news",
      workflowFile,
      shouldDispatch: false,
      dryRun: true,
      triggerSource: "external_schedule",
      cooldownSeconds,
      simulateOnly: false,
      reason: readiness.automation_enabled
        ? `No pending news/image jobs and slot ${readiness.news.slot_key} already handled or has no eligible workspaces.`
        : "Backend AUTOMATION_ENABLED is false and no news/image jobs are queued.",
    };
  }

  // Only enforce IST slot dedupe when triggering solely for the scheduled slot (so retries of queued/stale jobs use standard cooldown).
  const slotKey =
    slotNeedsTrigger && !hasNewsJobs && !hasImageJobs
      ? readiness.news.slot_key
      : undefined;

  const summaryParts: string[] = [];
  if (slotNeedsTrigger) {
    summaryParts.push(
      `slot ${readiness.news.slot_key} (${readiness.news.pending_slot_workspaces} workspace(s))`
    );
  }
  if (hasNewsJobs) {
    summaryParts.push(
      `${readiness.news.queued_ready + readiness.news.stale_leased} news job(s)`
    );
  }
  if (hasImageJobs) {
    summaryParts.push(
      `${readiness.image.queued_ready + readiness.image.stale_leased} image job(s)`
    );
  }

  return {
    target: "news",
    workflowFile,
    shouldDispatch: true,
    dryRun: !isLiveMode,
    triggerSource: "external_schedule",
    cooldownSeconds,
    slotKey,
    simulateOnly: !isLiveMode && !dispatchInTest,
    reason: isLiveMode
      ? `Dispatching daily news/image worker for ${summaryParts.join(", ")}.`
      : dispatchInTest
        ? `Test mode: dispatching dry-run daily news/image check for ${summaryParts.join(", ")}.`
        : `Test mode: would dispatch daily news/image worker for ${summaryParts.join(", ")}.`,
  };
}

/**
 * Pure decision function mapping a Cloudflare cron expression + queue readiness
 * snapshot to workflow dispatch decisions.
 */
export function evaluateDecisions(
  cron: string,
  readiness: QueueReadiness,
  env: Env
): DispatchDecision[] {
  const normalizedCron = cron.trim();
  const decisions: DispatchDecision[] = [];

  if (normalizedCron === "*/5 * * * *") {
    decisions.push(buildPublishDecision(readiness, env));
    return decisions;
  }

  if (normalizedCron === "*/15 * * * *") {
    decisions.push(buildVideoDecision(readiness, env));
    // Also act as a reliable recovery sweep for missed twice-daily news slots or queued image jobs.
    const newsDecision = buildNewsDecision(readiness, env);
    if (newsDecision.shouldDispatch) {
      decisions.push(newsDecision);
    }
    return decisions;
  }

  if (normalizedCron === "30 0,12 * * *") {
    decisions.push(buildNewsDecision(readiness, env));
    return decisions;
  }

  // Fallback for unexpected/manual wrangler --test-scheduled cron strings: evaluate all three safely.
  decisions.push(buildPublishDecision(readiness, env));
  decisions.push(buildVideoDecision(readiness, env));
  decisions.push(buildNewsDecision(readiness, env));
  return decisions;
}

function classifySkippedAction(decision: DispatchDecision): TickTargetResult["action"] {
  if (
    decision.reason.startsWith("Live publishing blocked") ||
    decision.reason.includes("none are eligible for live publishing")
  ) {
    return "skipped_gate";
  }
  return "skipped_empty";
}

function generateReservationId(target: WorkflowTarget, nowMs: number): string {
  const rand =
    typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
      ? crypto.randomUUID()
      : Math.random().toString(36).slice(2);
  return `${target}:${nowMs}:${rand}`;
}

/**
 * Main cron tick handler executed by the Cloudflare Worker.
 */
export async function runScheduledTick(
  event: ScheduledTickEvent,
  env: Env,
  deps: SchedulerDeps = {}
): Promise<ScheduledTickSummary> {
  const nowMs = (deps.nowMs ?? Date.now)();
  const mode = getSchedulerMode(env);
  const log = deps.log ?? ((entry: unknown) => console.log(JSON.stringify(entry)));
  const fetchImpl = deps.fetchImpl ?? fetch;
  const dispatchFn = deps.dispatchFn ?? dispatchGitHubWorkflow;
  const leaseSeconds = parsePositiveInt(env.DISPATCH_LEASE_SECONDS, 120);
  const backoffSeconds = parsePositiveInt(env.FAILURE_BACKOFF_SECONDS, 120);
  const slotCooldownSeconds = parsePositiveInt(env.NEWS_COOLDOWN_SECONDS, 1800);
  const ref = env.GITHUB_REF?.trim() || "main";

  const summary: ScheduledTickSummary = {
    cron: event.cron,
    scheduledTimeIso: new Date(event.scheduledTime || nowMs).toISOString(),
    mode,
    ok: true,
    results: [],
  };

  let readiness: QueueReadiness;
  try {
    readiness = await fetchQueueReadiness(env, fetchImpl);
  } catch (err) {
    const rawMsg = err instanceof Error ? err.message : String(err);
    summary.ok = false;
    summary.error = redactSecrets(rawMsg, [
      env.WORKER_SERVICE_TOKEN,
      env.GITHUB_ACTIONS_TOKEN,
    ]);
    log({ event: "ismanews_scheduler_tick", ...summary });
    return summary;
  }

  const decisions = evaluateDecisions(event.cron, readiness, env);
  const lockClient =
    deps.lockClient ?? createDurableObjectLockClient(env.SCHEDULER_LOCK);

  for (const decision of decisions) {
    if (!decision.shouldDispatch) {
      summary.results.push({
        target: decision.target,
        workflowFile: decision.workflowFile,
        action: classifySkippedAction(decision),
        dryRun: decision.dryRun,
        triggerSource: decision.triggerSource,
        reason: decision.reason,
      });
      continue;
    }

    if (decision.simulateOnly) {
      summary.results.push({
        target: decision.target,
        workflowFile: decision.workflowFile,
        action: "simulated",
        dryRun: true,
        triggerSource: decision.triggerSource,
        reason: decision.reason,
      });
      continue;
    }

    const ghToken = String(env.GITHUB_ACTIONS_TOKEN ?? "").trim();
    if (
      !ghToken ||
      isPlaceholderValue(env.GITHUB_REPO_OWNER) ||
      isPlaceholderValue(env.GITHUB_REPO_NAME)
    ) {
      summary.ok = false;
      summary.results.push({
        target: decision.target,
        workflowFile: decision.workflowFile,
        action: "dispatch_failed",
        dryRun: decision.dryRun,
        triggerSource: decision.triggerSource,
        reason:
          "Missing GITHUB_ACTIONS_TOKEN secret or GITHUB_REPO_OWNER/GITHUB_REPO_NAME vars.",
      });
      continue;
    }

    const reservationId = (deps.idGenerator ?? (() => generateReservationId(decision.target, nowMs)))();
    const reservation = await lockClient.reserve({
      target: decision.target,
      nowMs,
      leaseSeconds,
      slotKey: decision.slotKey,
      slotCooldownSeconds,
      reservationId,
    });

    if (!reservation.allowed) {
      summary.results.push({
        target: decision.target,
        workflowFile: decision.workflowFile,
        action: "skipped_locked",
        dryRun: decision.dryRun,
        triggerSource: decision.triggerSource,
        reason: `Skipped due to active lock (${reservation.reason}).`,
      });
      continue;
    }

    const dispatchResult = await dispatchFn({
      owner: env.GITHUB_REPO_OWNER,
      repo: env.GITHUB_REPO_NAME,
      workflowFile: decision.workflowFile,
      ref,
      token: ghToken,
      dryRun: decision.dryRun,
      triggerSource: decision.triggerSource,
      fetchImpl,
    });

    if (dispatchResult.ok) {
      await lockClient.confirm({
        target: decision.target,
        reservationId,
        nowMs,
        cooldownSeconds: decision.cooldownSeconds,
        slotKey: decision.slotKey,
      });
      summary.results.push({
        target: decision.target,
        workflowFile: decision.workflowFile,
        action: "dispatched",
        dryRun: decision.dryRun,
        triggerSource: decision.triggerSource,
        reason: decision.reason,
        httpStatus: dispatchResult.status,
      });
    } else {
      summary.ok = false;
      await lockClient.release({
        target: decision.target,
        reservationId,
        nowMs,
        backoffSeconds,
        error: dispatchResult.error,
      });
      summary.results.push({
        target: decision.target,
        workflowFile: decision.workflowFile,
        action: "dispatch_failed",
        dryRun: decision.dryRun,
        triggerSource: decision.triggerSource,
        reason: redactSecrets(dispatchResult.error ?? "Dispatch failed.", [
          env.WORKER_SERVICE_TOKEN,
          env.GITHUB_ACTIONS_TOKEN,
        ]),
        httpStatus: dispatchResult.status || undefined,
      });
    }
  }

  log({ event: "ismanews_scheduler_tick", ...summary });
  return summary;
}
