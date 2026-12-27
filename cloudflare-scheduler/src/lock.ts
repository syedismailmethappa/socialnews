import type {
  LockConfirmRequest,
  LockRecord,
  LockReleaseRequest,
  LockReserveRequest,
  LockReserveResponse,
  WorkflowTarget,
} from "./types.ts";

export interface KeyValueStore {
  get<T>(key: string): Promise<T | undefined>;
  put<T>(key: string, value: T): Promise<void>;
}

const VALID_TARGETS = new Set<WorkflowTarget>(["publish", "video", "news"]);

function keyFor(target: WorkflowTarget): string {
  return `lock:${target}`;
}

function emptyRecord(target: WorkflowTarget, nowMs: number): LockRecord {
  return {
    target,
    state: "idle",
    updatedAtMs: nowMs,
  };
}

/**
 * Pure atomic state machine for workflow dispatch reservations and cooldowns.
 * Inside a Cloudflare Durable Object, single-threaded execution guarantees
 * concurrent cron ticks cannot both acquire the same reservation.
 */
export class SchedulerLockManager {
  private readonly store: KeyValueStore;

  constructor(store: KeyValueStore) {
    this.store = store;
  }

  async getStatus(target: WorkflowTarget): Promise<LockRecord | null> {
    return (await this.store.get<LockRecord>(keyFor(target))) ?? null;
  }

  async reserve(req: LockReserveRequest): Promise<LockReserveResponse> {
    const existing =
      (await this.store.get<LockRecord>(keyFor(req.target))) ??
      emptyRecord(req.target, req.nowMs);

    // 1. Active in-flight lease prevents overlapping dispatches while GitHub API call is running.
    if (
      existing.state === "in_flight" &&
      typeof existing.leaseExpiresAtMs === "number" &&
      existing.leaseExpiresAtMs > req.nowMs
    ) {
      return { allowed: false, reason: "in_flight_lease", record: existing };
    }

    // 2. Standard per-workflow cooldown prevents repeated triggers within window.
    if (
      typeof existing.cooldownUntilMs === "number" &&
      existing.cooldownUntilMs > req.nowMs
    ) {
      return { allowed: false, reason: "cooldown_active", record: existing };
    }

    // 3. Optional IST slot cooldown prevents duplicate daily-news triggers for the same 06:00/18:00 IST slot.
    if (
      req.slotKey &&
      existing.lastSlotKey === req.slotKey &&
      typeof existing.lastSlotDispatchedAtMs === "number"
    ) {
      const slotCooldownMs = Math.max(0, (req.slotCooldownSeconds ?? 1800) * 1000);
      if (existing.lastSlotDispatchedAtMs + slotCooldownMs > req.nowMs) {
        return {
          allowed: false,
          reason: "slot_cooldown_active",
          record: existing,
        };
      }
    }

    const updated: LockRecord = {
      ...existing,
      state: "in_flight",
      reservationId: req.reservationId,
      leaseExpiresAtMs: req.nowMs + Math.max(15, req.leaseSeconds) * 1000,
      updatedAtMs: req.nowMs,
    };
    await this.store.put(keyFor(req.target), updated);
    return { allowed: true, reason: "reserved", record: updated };
  }

  async confirm(req: LockConfirmRequest): Promise<LockRecord> {
    const existing =
      (await this.store.get<LockRecord>(keyFor(req.target))) ??
      emptyRecord(req.target, req.nowMs);

    // Ignore stale confirmations from an expired/replaced reservation.
    if (
      existing.reservationId &&
      existing.reservationId !== req.reservationId
    ) {
      return existing;
    }

    const updated: LockRecord = {
      target: req.target,
      state: "dispatched",
      reservationId: undefined,
      leaseExpiresAtMs: undefined,
      cooldownUntilMs: req.nowMs + Math.max(0, req.cooldownSeconds) * 1000,
      lastDispatchedAtMs: req.nowMs,
      lastSlotKey: req.slotKey ?? existing.lastSlotKey,
      lastSlotDispatchedAtMs: req.slotKey
        ? req.nowMs
        : existing.lastSlotDispatchedAtMs,
      lastError: undefined,
      updatedAtMs: req.nowMs,
    };
    await this.store.put(keyFor(req.target), updated);
    return updated;
  }

  async release(req: LockReleaseRequest): Promise<LockRecord> {
    const existing =
      (await this.store.get<LockRecord>(keyFor(req.target))) ??
      emptyRecord(req.target, req.nowMs);

    if (
      existing.reservationId &&
      existing.reservationId !== req.reservationId
    ) {
      return existing;
    }

    const backoffMs = Math.max(0, req.backoffSeconds) * 1000;
    const updated: LockRecord = {
      ...existing,
      state: "idle",
      reservationId: undefined,
      leaseExpiresAtMs: undefined,
      cooldownUntilMs: backoffMs > 0 ? req.nowMs + backoffMs : existing.cooldownUntilMs,
      lastError: req.error ? req.error.slice(0, 300) : undefined,
      updatedAtMs: req.nowMs,
    };
    await this.store.put(keyFor(req.target), updated);
    return updated;
  }
}

function isValidTarget(value: unknown): value is WorkflowTarget {
  return typeof value === "string" && VALID_TARGETS.has(value as WorkflowTarget);
}

function jsonResponse(payload: unknown, status = 200): Response {
  return new Response(JSON.stringify(payload), {
    status,
    headers: { "content-type": "application/json; charset=utf-8" },
  });
}

/**
 * Cloudflare Durable Object providing strongly consistent dispatch locks
 * backed by SQLite storage (available on Free & Paid Workers plans).
 */
export class SchedulerLock implements DurableObject {
  private readonly manager: SchedulerLockManager;

  constructor(ctx: DurableObjectState) {
    this.manager = new SchedulerLockManager({
      get: async <T>(key: string) => ctx.storage.get<T>(key),
      put: async <T>(key: string, value: T) => {
        await ctx.storage.put(key, value);
      },
    });
  }

  async fetch(request: Request): Promise<Response> {
    const url = new URL(request.url);

    if (request.method === "GET" && url.pathname === "/status") {
      const target = url.searchParams.get("target");
      if (!isValidTarget(target)) {
        return jsonResponse({ error: "Invalid target" }, 400);
      }
      const record = await this.manager.getStatus(target);
      return jsonResponse({ record });
    }

    if (request.method !== "POST") {
      return jsonResponse({ error: "Method not allowed" }, 405);
    }

    let body: Record<string, unknown>;
    try {
      body = (await request.json()) as Record<string, unknown>;
    } catch {
      return jsonResponse({ error: "Invalid JSON body" }, 400);
    }

    if (!isValidTarget(body.target)) {
      return jsonResponse({ error: "Invalid target" }, 400);
    }

    if (url.pathname === "/reserve") {
      const result = await this.manager.reserve(body as unknown as LockReserveRequest);
      return jsonResponse(result, result.allowed ? 200 : 409);
    }

    if (url.pathname === "/confirm") {
      const record = await this.manager.confirm(body as unknown as LockConfirmRequest);
      return jsonResponse({ record });
    }

    if (url.pathname === "/release") {
      const record = await this.manager.release(body as unknown as LockReleaseRequest);
      return jsonResponse({ record });
    }

    return jsonResponse({ error: "Not found" }, 404);
  }
}
