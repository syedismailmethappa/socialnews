export type SchedulerMode = "test" | "live";

export type WorkflowTarget = "publish" | "video" | "news";

export type TriggerSource = "external_schedule" | "manual";

export interface Env {
  SCHEDULER_LOCK: DurableObjectNamespace;

  // Server-side Cloudflare secrets (configured via `wrangler secret put` — never in wrangler.jsonc vars)
  WORKER_SERVICE_TOKEN?: string;
  GITHUB_ACTIONS_TOKEN?: string;

  // Mode and live-publish safety gates
  SCHEDULER_MODE?: string;
  DISPATCH_IN_TEST_MODE?: string;
  ALLOW_LIVE_PUBLISHING?: string;
  ENABLE_SCHEDULED_LIVE_PUBLISHING?: string;

  // Target backend and GitHub repository metadata (non-secret)
  BACKEND_API_URL: string;
  GITHUB_REPO_OWNER: string;
  GITHUB_REPO_NAME: string;
  GITHUB_REF?: string;

  // Optional workflow filename overrides
  WORKFLOW_PUBLISH?: string;
  WORKFLOW_VIDEO?: string;
  WORKFLOW_NEWS?: string;

  // Cooldown / reservation windows (string-encoded integers in Wrangler vars)
  PUBLISH_COOLDOWN_SECONDS?: string;
  VIDEO_COOLDOWN_SECONDS?: string;
  NEWS_COOLDOWN_SECONDS?: string;
  DISPATCH_LEASE_SECONDS?: string;
  FAILURE_BACKOFF_SECONDS?: string;
}

export interface JobQueueStatus {
  queued_ready: number;
  stale_leased: number;
  active_leased: number;
  has_work: boolean;
}

export interface PublishingQueueStatus {
  due_total: number;
  due_content_ready: number;
  due_live_ready: number;
  blocked: number;
  future: number;
  queued_ready: number;
  stale_leased: number;
  active_leased: number;
  has_due_work: boolean;
  has_live_work: boolean;
  containers_to_prepare?: number;
  due_within_window?: number;
}

export interface DailyReelsQueueStatus {
  slot_date_ist: string;
  max_auto_reels_daily?: number;
  max_auto_images_daily?: number;
  max_auto_posts_daily?: number;
  cap_max?: number;
  published_today?: number;
  published_today_ist?: number;
  reels_published_today_ist?: number;
  images_published_today_ist?: number;
  cap_remaining: number;
  containers_to_prepare?: number;
  slots_needing_prep?: number;
  upcoming_cycle_slots_needing_prep?: number;
  pending_slots?: number;
  ready_slots?: number;
  awaiting_review_slots?: number;
  rolling_24_7_active?: boolean;
}

export interface NewsQueueStatus extends JobQueueStatus {
  slot_key: string;
  slot_label: string;
  slot_ist: string;
  active_slot_key?: string;
  rolling_slot_key?: string;
  rolling_slot_ist?: string;
  rolling_slot_date_ist?: string;
  rolling_24_7_active?: boolean;
  cycle_prepare_lead_minutes?: number;
  is_prep_window?: boolean;
  eligible_workspace_count: number;
  pending_slot_workspaces: number;
  slot_needs_trigger: boolean;
}

export interface QueueReadiness {
  checked_at_utc: string;
  checked_at_ist: string;
  env_dry_run: boolean;
  allow_live_publishing: boolean;
  enable_scheduled_live_publishing: boolean;
  scheduled_live_ready: boolean;
  automation_enabled: boolean;
  max_publish_per_run: number;
  daily_news_limit: number;
  max_videos_daily: number;
  max_auto_reels_daily?: number;
  max_auto_images_daily?: number;
  max_auto_posts_daily?: number;
  publishing: PublishingQueueStatus;
  video: JobQueueStatus;
  image: JobQueueStatus;
  news: NewsQueueStatus;
  daily_reels?: DailyReelsQueueStatus;
}

export interface DirectPublishResult {
  scheduled_live_ready: boolean;
  published_count: number;
  containers_prepared: number;
  skipped_count: number;
  failed_count: number;
  uncertain_count: number;
  results: Array<{
    scheduled_post_id: string;
    action: string;
    error_class?: string;
    reason?: string;
    publish_delay_seconds?: number | null;
    retryable?: boolean;
  }>;
  reason?: string;
}

export interface DispatchDecision {
  target: WorkflowTarget;
  workflowFile: string;
  shouldDispatch: boolean;
  dryRun: boolean;
  triggerSource: TriggerSource;
  cooldownSeconds: number;
  /** Optional IST slot key used to suppress duplicate dispatches for the same 06:00/18:00 IST occurrence. */
  slotKey?: string;
  reason: string;
  /** When true, only log decision without calling GitHub API (used when SCHEDULER_MODE=test and DISPATCH_IN_TEST_MODE=false). */
  simulateOnly: boolean;
}

export interface LockRecord {
  target: WorkflowTarget;
  state: "idle" | "in_flight" | "dispatched";
  reservationId?: string;
  leaseExpiresAtMs?: number;
  cooldownUntilMs?: number;
  lastSlotKey?: string;
  lastSlotDispatchedAtMs?: number;
  lastDispatchedAtMs?: number;
  lastError?: string;
  updatedAtMs: number;
}

export interface LockReserveRequest {
  target: WorkflowTarget;
  nowMs: number;
  leaseSeconds: number;
  slotKey?: string;
  slotCooldownSeconds?: number;
  reservationId: string;
}

export interface LockReserveResponse {
  allowed: boolean;
  reason:
    | "reserved"
    | "in_flight_lease"
    | "cooldown_active"
    | "slot_cooldown_active";
  record: LockRecord;
}

export interface LockConfirmRequest {
  target: WorkflowTarget;
  reservationId: string;
  nowMs: number;
  cooldownSeconds: number;
  slotKey?: string;
}

export interface LockReleaseRequest {
  target: WorkflowTarget;
  reservationId: string;
  nowMs: number;
  backoffSeconds: number;
  error?: string;
}

export interface TickTargetResult {
  target: WorkflowTarget;
  workflowFile: string;
  action:
    | "skipped_empty"
    | "skipped_gate"
    | "simulated"
    | "skipped_locked"
    | "executed_direct"
    | "dispatched"
    | "dispatch_failed";
  dryRun: boolean;
  triggerSource: TriggerSource;
  reason: string;
  httpStatus?: number;
  directSummary?: {
    publishedCount: number;
    containersPrepared: number;
    skippedCount: number;
    failedCount: number;
    uncertainCount: number;
  };
}

export interface ScheduledTickSummary {
  cron: string;
  scheduledTimeIso: string;
  mode: SchedulerMode;
  ok: boolean;
  results: TickTargetResult[];
  error?: string;
}
