import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { dispatchGitHubWorkflow, redactSecrets } from "../src/github.ts";
import { SchedulerLockManager } from "../src/lock.ts";
import type { KeyValueStore } from "../src/lock.ts";
import { evaluateDecisions, getUtcScheduleFlags, runScheduledTick } from "../src/scheduler.ts";
import type { LockClient } from "../src/scheduler.ts";
import type { Env, QueueReadiness } from "../src/types.ts";

function makeInMemoryStore(): KeyValueStore {
  const map = new Map<string, unknown>();
  return {
    async get<T>(key: string): Promise<T | undefined> {
      const value = map.get(key);
      return value === undefined ? undefined : (structuredClone(value) as T);
    },
    async put<T>(key: string, value: T): Promise<void> {
      map.set(key, structuredClone(value));
    },
  };
}

function makeLockClient(manager: SchedulerLockManager): LockClient {
  return {
    reserve: (req) => manager.reserve(req),
    confirm: async (req) => {
      await manager.confirm(req);
    },
    release: async (req) => {
      await manager.release(req);
    },
  };
}

function makeBaseEnv(overrides: Partial<Env> = {}): Env {
  return {
    SCHEDULER_LOCK: {} as DurableObjectNamespace,
    WORKER_SERVICE_TOKEN: "worker-secret-token-value",
    GITHUB_ACTIONS_TOKEN: "github_pat_secret_token_1234567890",
    SCHEDULER_MODE: "test",
    DISPATCH_IN_TEST_MODE: "false",
    ALLOW_LIVE_PUBLISHING: "false",
    ENABLE_SCHEDULED_LIVE_PUBLISHING: "false",
    BACKEND_API_URL: "https://api.ismanews.example",
    GITHUB_REPO_OWNER: "example-org",
    GITHUB_REPO_NAME: "ismanews",
    GITHUB_REF: "main",
    PUBLISH_COOLDOWN_SECONDS: "240",
    VIDEO_COOLDOWN_SECONDS: "840",
    NEWS_COOLDOWN_SECONDS: "1800",
    DISPATCH_LEASE_SECONDS: "120",
    FAILURE_BACKOFF_SECONDS: "120",
    ...overrides,
  };
}

function makeReadiness(overrides: {
  publishing?: Partial<QueueReadiness["publishing"]>;
  video?: Partial<QueueReadiness["video"]>;
  image?: Partial<QueueReadiness["image"]>;
  news?: Partial<QueueReadiness["news"]>;
  root?: Partial<QueueReadiness>;
} = {}): QueueReadiness {
  return {
    checked_at_utc: "2026-12-27T00:35:00Z",
    checked_at_ist: "2026-12-27 06:05 IST",
    env_dry_run: true,
    allow_live_publishing: false,
    enable_scheduled_live_publishing: false,
    scheduled_live_ready: false,
    automation_enabled: true,
    max_publish_per_run: 2,
    daily_news_limit: 10,
    max_videos_daily: 5,
    ...overrides.root,
    publishing: {
      due_total: 0,
      due_content_ready: 0,
      due_live_ready: 0,
      blocked: 0,
      future: 0,
      queued_ready: 0,
      stale_leased: 0,
      active_leased: 0,
      has_due_work: false,
      has_live_work: false,
      ...overrides.publishing,
    },
    video: {
      queued_ready: 0,
      stale_leased: 0,
      active_leased: 0,
      has_work: false,
      ...overrides.video,
    },
    image: {
      queued_ready: 0,
      stale_leased: 0,
      active_leased: 0,
      has_work: false,
      ...overrides.image,
    },
    news: {
      queued_ready: 0,
      stale_leased: 0,
      active_leased: 0,
      has_work: false,
      slot_key: "2026-12-27-0600_ist",
      slot_label: "0600_ist",
      slot_ist: "2026-12-27 06:00 IST",
      eligible_workspace_count: 1,
      pending_slot_workspaces: 0,
      slot_needs_trigger: false,
      ...overrides.news,
    },
  };
}

function makeReadinessFetch(readiness: QueueReadiness): typeof fetch {
  return async () =>
    new Response(JSON.stringify(readiness), {
      status: 200,
      headers: { "content-type": "application/json" },
    });
}

describe("evaluateDecisions", () => {
  it("never dispatches when queues are empty", () => {
    const env = makeBaseEnv({
      SCHEDULER_MODE: "live",
      ALLOW_LIVE_PUBLISHING: "true",
      ENABLE_SCHEDULED_LIVE_PUBLISHING: "true",
    });
    const empty = makeReadiness({ root: { scheduled_live_ready: true } });

    assert.equal(evaluateDecisions("* * * * *", empty, env)[0].shouldDispatch, false);
    assert.equal(evaluateDecisions("*/5 * * * *", empty, env).length, 1);
    assert.equal(evaluateDecisions("*/5 * * * *", empty, env)[0].shouldDispatch, false);
    assert.equal(evaluateDecisions("*/15 * * * *", empty, env).length, 1);
    assert.equal(evaluateDecisions("*/15 * * * *", empty, env)[0].shouldDispatch, false);
    assert.equal(evaluateDecisions("30 0,12 * * *", empty, env)[0].shouldDispatch, false);
  });

  it("enforces safe test mode defaults and dry-run dispatch opt-in", () => {
    const readiness = makeReadiness({
      publishing: { due_total: 1, due_content_ready: 1, due_live_ready: 1, has_due_work: true, has_live_work: true },
      root: { scheduled_live_ready: true },
    });

    const observeEnv = makeBaseEnv({ SCHEDULER_MODE: "test", DISPATCH_IN_TEST_MODE: "false" });
    const observe = evaluateDecisions("* * * * *", readiness, observeEnv)[0];
    assert.equal(observe.shouldDispatch, true);
    assert.equal(observe.simulateOnly, true);
    assert.equal(observe.dryRun, true);
    assert.equal(observe.triggerSource, "external_schedule");

    const testDispatchEnv = makeBaseEnv({ SCHEDULER_MODE: "test", DISPATCH_IN_TEST_MODE: "true" });
    const testDispatch = evaluateDecisions("* * * * *", readiness, testDispatchEnv)[0];
    assert.equal(testDispatch.shouldDispatch, true);
    assert.equal(testDispatch.simulateOnly, false);
    assert.equal(testDispatch.dryRun, true);
    assert.equal(testDispatch.triggerSource, "external_schedule");
  });

  it("enforces dual-gate live publishing authorization", () => {
    const readiness = makeReadiness({
      publishing: { due_total: 1, due_content_ready: 1, due_live_ready: 1, has_due_work: true, has_live_work: true },
      root: { scheduled_live_ready: true, env_dry_run: false, allow_live_publishing: true, enable_scheduled_live_publishing: true },
    });

    // Missing ENABLE_SCHEDULED_LIVE_PUBLISHING
    const d1 = evaluateDecisions(
      "* * * * *",
      readiness,
      makeBaseEnv({ SCHEDULER_MODE: "live", ALLOW_LIVE_PUBLISHING: "true", ENABLE_SCHEDULED_LIVE_PUBLISHING: "false" })
    )[0];
    assert.equal(d1.shouldDispatch, false);
    assert.equal(d1.dryRun, true);

    // Missing ALLOW_LIVE_PUBLISHING
    const d2 = evaluateDecisions(
      "* * * * *",
      readiness,
      makeBaseEnv({ SCHEDULER_MODE: "live", ALLOW_LIVE_PUBLISHING: "false", ENABLE_SCHEDULED_LIVE_PUBLISHING: "true" })
    )[0];
    assert.equal(d2.shouldDispatch, false);
    assert.equal(d2.dryRun, true);

    // Backend scheduled_live_ready=false blocks live dispatch even when Worker flags are true
    const backendBlocked = makeReadiness({
      publishing: { due_total: 1, due_content_ready: 1, due_live_ready: 1, has_due_work: true, has_live_work: true },
      root: { scheduled_live_ready: false },
    });
    const d3 = evaluateDecisions(
      "* * * * *",
      backendBlocked,
      makeBaseEnv({ SCHEDULER_MODE: "live", ALLOW_LIVE_PUBLISHING: "true", ENABLE_SCHEDULED_LIVE_PUBLISHING: "true" })
    )[0];
    assert.equal(d3.shouldDispatch, false);

    // Blocked content (zero due_live_ready) blocks dispatch
    const contentBlocked = makeReadiness({
      publishing: { due_total: 1, due_content_ready: 0, due_live_ready: 0, blocked: 1, has_due_work: true, has_live_work: false },
      root: { scheduled_live_ready: true },
    });
    const d4 = evaluateDecisions(
      "* * * * *",
      contentBlocked,
      makeBaseEnv({ SCHEDULER_MODE: "live", ALLOW_LIVE_PUBLISHING: "true", ENABLE_SCHEDULED_LIVE_PUBLISHING: "true" })
    )[0];
    assert.equal(d4.shouldDispatch, false);

    // All gates enabled + eligible due post => live external_schedule execution
    const d5 = evaluateDecisions(
      "* * * * *",
      readiness,
      makeBaseEnv({ SCHEDULER_MODE: "live", ALLOW_LIVE_PUBLISHING: "true", ENABLE_SCHEDULED_LIVE_PUBLISHING: "true" })
    )[0];
    assert.equal(d5.shouldDispatch, true);
    assert.equal(d5.dryRun, false);
    assert.equal(d5.triggerSource, "external_schedule");
  });

  it("skips live publish when daily 10-Reel cap is reached and triggers for container prep", () => {
    const env = makeBaseEnv({
      SCHEDULER_MODE: "live",
      ALLOW_LIVE_PUBLISHING: "true",
      ENABLE_SCHEDULED_LIVE_PUBLISHING: "true",
    });

    const capReached = makeReadiness({
      publishing: { due_total: 1, due_content_ready: 1, due_live_ready: 1, has_due_work: true, has_live_work: true, containers_to_prepare: 0 },
      root: {
        scheduled_live_ready: true,
        daily_reels: {
          slot_date_ist: "2026-12-27",
          published_today: 10,
          cap_max: 10,
          cap_remaining: 0,
          pending_slots: 0,
          ready_slots: 1,
          awaiting_review_slots: 0,
        },
      },
    });
    const dCap = evaluateDecisions("* * * * *", capReached, env)[0];
    assert.equal(dCap.shouldDispatch, false);
    assert.equal(dCap.reason.includes("cap reached"), true);

    const prepOnly = makeReadiness({
      publishing: { due_total: 0, due_content_ready: 0, due_live_ready: 0, has_due_work: false, has_live_work: false, containers_to_prepare: 1 },
      root: { scheduled_live_ready: true },
    });
    const dPrep = evaluateDecisions("* * * * *", prepOnly, env)[0];
    assert.equal(dPrep.shouldDispatch, true);
    assert.equal(dPrep.dryRun, false);
    assert.equal(dPrep.reason.includes("container"), true);
  });

  it("sweeps missed daily news slot and queued image jobs on 5-minute video cron", () => {
    const env = makeBaseEnv({ SCHEDULER_MODE: "live" });
    const readiness = makeReadiness({
      video: { queued_ready: 1, has_work: true },
      news: {
        slot_key: "2026-12-27-0600_ist",
        pending_slot_workspaces: 1,
        slot_needs_trigger: true,
        has_work: true,
      },
    });
    const decisions = evaluateDecisions("*/5 * * * *", readiness, env);
    assert.equal(decisions.length, 2);
    assert.equal(decisions[0].target, "video");
    assert.equal(decisions[1].target, "news");
    assert.equal(decisions[1].slotKey, "2026-12-27-0600_ist");
  });

  it("does not lock on slot_key when retrying queued/stale news jobs", () => {
    const env = makeBaseEnv({ SCHEDULER_MODE: "live" });
    const readiness = makeReadiness({
      news: {
        queued_ready: 1,
        slot_needs_trigger: true,
        pending_slot_workspaces: 1,
        has_work: true,
      },
    });
    const d = evaluateDecisions("30 0,12 * * *", readiness, env)[0];
    assert.equal(d.shouldDispatch, true);
    assert.equal(d.slotKey, undefined);
  });

  it("handles 30 */2 * * * rolling 24/7 news cron with rolling_slot_key and 36-post cap", () => {
    const env = makeBaseEnv({
      SCHEDULER_MODE: "live",
      ALLOW_LIVE_PUBLISHING: "true",
      ENABLE_SCHEDULED_LIVE_PUBLISHING: "true",
    });

    const rollingNews = makeReadiness({
      news: {
        slot_key: "2026-12-27-0600_ist",
        active_slot_key: "2026-12-27-r0400_ist",
        rolling_slot_key: "2026-12-27-r0400_ist",
        rolling_slot_ist: "2026-12-27 04:00 IST",
        rolling_slot_date_ist: "2026-12-27",
        rolling_24_7_active: true,
        cycle_prepare_lead_minutes: 35,
        is_prep_window: true,
        pending_slot_workspaces: 1,
        slot_needs_trigger: true,
        has_work: true,
      },
    });
    const dNews = evaluateDecisions("30 */2 * * *", rollingNews, env)[0];
    assert.equal(dNews.shouldDispatch, true);
    assert.equal(dNews.target, "news");
    assert.equal(dNews.slotKey, "2026-12-27-r0400_ist");

    // 5-minute sweep also triggers upcoming cycle preparation inside lead window.
    const dSweep = evaluateDecisions("*/5 * * * *", rollingNews, env);
    assert.equal(dSweep.length, 2);
    assert.equal(dSweep[1].target, "news");
    assert.equal(dSweep[1].slotKey, "2026-12-27-r0400_ist");

    const emptyRolling = makeReadiness({
      news: { rolling_24_7_active: true, slot_needs_trigger: false, has_work: false },
    });
    assert.equal(evaluateDecisions("30 */2 * * *", emptyRolling, env)[0].shouldDispatch, false);

    const cap36 = makeReadiness({
      publishing: { due_total: 1, due_content_ready: 1, due_live_ready: 1, has_due_work: true, has_live_work: true },
      root: {
        scheduled_live_ready: true,
        max_auto_posts_daily: 36,
        daily_reels: {
          slot_date_ist: "2026-12-27",
          published_today: 36,
          cap_max: 36,
          cap_remaining: 0,
          pending_slots: 0,
          ready_slots: 1,
          awaiting_review_slots: 0,
        },
      },
    });
    const dCap = evaluateDecisions("* * * * *", cap36, env)[0];
    assert.equal(dCap.shouldDispatch, false);
    assert.equal(dCap.reason.includes("36-post"), true);
    assert.equal(dCap.reason.includes("cap reached"), true);
  });
});

describe("SchedulerLockManager & runScheduledTick", () => {
  it("prevents concurrent duplicate dispatches and enforces cooldown", async () => {
    const manager = new SchedulerLockManager(makeInMemoryStore());
    const lockClient = makeLockClient(manager);
    const readiness = makeReadiness({
      video: { queued_ready: 2, has_work: true },
    });
    const env = makeBaseEnv({ SCHEDULER_MODE: "live", VIDEO_COOLDOWN_SECONDS: "840" });

    let dispatchCount = 0;
    const baseMs = 1_700_000_000_000;
    let releaseDispatch: (() => void) | undefined;

    const slowDispatch = () =>
      new Promise<{ ok: boolean; status: number }>((resolve) => {
        dispatchCount += 1;
        releaseDispatch = () => resolve({ ok: true, status: 204 });
      });

    // Fire two overlapping ticks simultaneously
    const p1 = runScheduledTick({ cron: "*/15 * * * *", scheduledTime: baseMs }, env, {
      fetchImpl: makeReadinessFetch(readiness),
      lockClient,
      dispatchFn: slowDispatch,
      nowMs: () => baseMs,
      log: () => {},
    });

    // Wait one microtask so p1 holds the in_flight lease
    await Promise.resolve();
    await Promise.resolve();

    const p2 = await runScheduledTick({ cron: "*/15 * * * *", scheduledTime: baseMs }, env, {
      fetchImpl: makeReadinessFetch(readiness),
      lockClient,
      dispatchFn: async () => {
        dispatchCount += 1;
        return { ok: true, status: 204 };
      },
      nowMs: () => baseMs + 1000,
      log: () => {},
    });

    assert.equal(p2.results[0].action, "skipped_locked");
    releaseDispatch?.();
    const r1 = await p1;
    assert.equal(r1.results[0].action, "dispatched");
    assert.equal(dispatchCount, 1);

    // Within cooldown window => still skipped
    const r3 = await runScheduledTick({ cron: "*/15 * * * *", scheduledTime: baseMs + 60_000 }, env, {
      fetchImpl: makeReadinessFetch(readiness),
      lockClient,
      dispatchFn: async () => {
        dispatchCount += 1;
        return { ok: true, status: 204 };
      },
      nowMs: () => baseMs + 60_000,
      log: () => {},
    });
    assert.equal(r3.results[0].action, "skipped_locked");
    assert.equal(dispatchCount, 1);

    // After cooldown expires => dispatches again
    const r4 = await runScheduledTick({ cron: "*/15 * * * *", scheduledTime: baseMs + 850_000 }, env, {
      fetchImpl: makeReadinessFetch(readiness),
      lockClient,
      dispatchFn: async () => {
        dispatchCount += 1;
        return { ok: true, status: 204 };
      },
      nowMs: () => baseMs + 850_000,
      log: () => {},
    });
    assert.equal(r4.results[0].action, "dispatched");
    assert.equal(dispatchCount, 2);
  });

  it("releases lock with backoff when GitHub dispatch fails and redacts secrets", async () => {
    const manager = new SchedulerLockManager(makeInMemoryStore());
    const lockClient = makeLockClient(manager);
    const secretToken = "github_pat_SUPERSECRET_999999";
    const env = makeBaseEnv({
      SCHEDULER_MODE: "live",
      GITHUB_ACTIONS_TOKEN: secretToken,
      FAILURE_BACKOFF_SECONDS: "120",
    });
    const readiness = makeReadiness({
      video: { queued_ready: 1, has_work: true },
    });
    const baseMs = 1_700_000_000_000;

    const failed = await runScheduledTick({ cron: "*/15 * * * *", scheduledTime: baseMs }, env, {
      fetchImpl: makeReadinessFetch(readiness),
      lockClient,
      dispatchFn: async () => ({
        ok: false,
        status: 403,
        error: redactSecrets(`Forbidden with token ${secretToken}`, [secretToken]),
      }),
      nowMs: () => baseMs,
      log: () => {},
    });

    assert.equal(failed.ok, false);
    assert.equal(failed.results[0].action, "dispatch_failed");
    assert.equal(failed.results[0].reason.includes(secretToken), false);

    // During failure backoff window, retry is skipped
    const duringBackoff = await runScheduledTick({ cron: "*/15 * * * *", scheduledTime: baseMs + 30_000 }, env, {
      fetchImpl: makeReadinessFetch(readiness),
      lockClient,
      dispatchFn: async () => ({ ok: true, status: 204 }),
      nowMs: () => baseMs + 30_000,
      log: () => {},
    });
    assert.equal(duringBackoff.results[0].action, "skipped_locked");

    // After backoff expires, retry succeeds
    const recovered = await runScheduledTick({ cron: "*/15 * * * *", scheduledTime: baseMs + 125_000 }, env, {
      fetchImpl: makeReadinessFetch(readiness),
      lockClient,
      dispatchFn: async () => ({ ok: true, status: 204 }),
      nowMs: () => baseMs + 125_000,
      log: () => {},
    });
    assert.equal(recovered.ok, true);
    assert.equal(recovered.results[0].action, "dispatched");
  });

  it("simulates without dispatching when SCHEDULER_MODE=test and DISPATCH_IN_TEST_MODE=false", async () => {
    const manager = new SchedulerLockManager(makeInMemoryStore());
    const lockClient = makeLockClient(manager);
    const readiness = makeReadiness({
      publishing: { due_total: 1, due_content_ready: 1, has_due_work: true },
    });
    let called = false;

    const result = await runScheduledTick(
      { cron: "* * * * *", scheduledTime: 1_700_000_000_000 },
      makeBaseEnv({ SCHEDULER_MODE: "test", DISPATCH_IN_TEST_MODE: "false" }),
      {
        fetchImpl: makeReadinessFetch(readiness),
        lockClient,
        dispatchFn: async () => {
          called = true;
          return { ok: true, status: 204 };
        },
        log: () => {},
      }
    );

    assert.equal(called, false);
    assert.equal(result.results[0].action, "simulated");
    assert.equal(result.results[0].dryRun, true);
  });

  it("executes direct live publish on * * * * * with cold-start retry only on GET queue-readiness", async () => {
    const manager = new SchedulerLockManager(makeInMemoryStore());
    const lockClient = makeLockClient(manager);
    const readiness = makeReadiness({
      publishing: { due_total: 1, due_content_ready: 1, due_live_ready: 1, has_due_work: true, has_live_work: true },
      root: { scheduled_live_ready: true, env_dry_run: false, allow_live_publishing: true, enable_scheduled_live_publishing: true },
    });
    const env = makeBaseEnv({
      SCHEDULER_MODE: "live",
      ALLOW_LIVE_PUBLISHING: "true",
      ENABLE_SCHEDULED_LIVE_PUBLISHING: "true",
    });

    let getCalls = 0;
    let postCalls = 0;
    let ghDispatchCalled = false;

    const result = await runScheduledTick({ cron: "* * * * *", scheduledTime: 1_700_000_000_000 }, env, {
      fetchImpl: async (url, init) => {
        const u = String(url);
        if (u.includes("queue-readiness")) {
          getCalls += 1;
          if (getCalls === 1) {
            return new Response("cold start", { status: 503 });
          }
          return new Response(JSON.stringify(readiness), {
            status: 200,
            headers: { "content-type": "application/json" },
          });
        }
        if (u.includes("execute-due-publish")) {
          postCalls += 1;
          assert.equal(init?.method, "POST");
          const body = JSON.parse(String(init?.body));
          assert.equal(body.dry_run, false);
          assert.equal(body.live_publish_authorized, true);
          return new Response(
            JSON.stringify({
              checked_at_utc: "2026-12-27T02:00:05Z",
              checked_at_ist: "2026-12-27 07:30 IST",
              env_dry_run: false,
              scheduled_live_ready: true,
              max_auto_reels_daily: 10,
              containers_prepared: 0,
              published_count: 1,
              skipped_count: 0,
              failed_count: 0,
              uncertain_count: 0,
              results: [],
            }),
            { status: 200, headers: { "content-type": "application/json" } }
          );
        }
        throw new Error(`Unexpected URL: ${u}`);
      },
      lockClient,
      dispatchFn: async () => {
        ghDispatchCalled = true;
        return { ok: true, status: 204 };
      },
      nowMs: () => 1_700_000_000_000,
      log: () => {},
    });

    assert.equal(getCalls, 2);
    assert.equal(postCalls, 1);
    assert.equal(ghDispatchCalled, false);
    assert.equal(result.ok, true);
    assert.equal(result.results[0].action, "executed_direct");
    assert.equal(result.results[0].directSummary?.publishedCount, 1);
  });

  it("never blindly retries POST execute-due-publish on timeout/error", async () => {
    const manager = new SchedulerLockManager(makeInMemoryStore());
    const lockClient = makeLockClient(manager);
    const readiness = makeReadiness({
      publishing: { due_total: 1, due_content_ready: 1, due_live_ready: 1, has_due_work: true, has_live_work: true },
      root: { scheduled_live_ready: true, env_dry_run: false, allow_live_publishing: true, enable_scheduled_live_publishing: true },
    });
    const env = makeBaseEnv({
      SCHEDULER_MODE: "live",
      ALLOW_LIVE_PUBLISHING: "true",
      ENABLE_SCHEDULED_LIVE_PUBLISHING: "true",
    });

    let postCalls = 0;
    let ghDispatchCalled = false;

    const result = await runScheduledTick({ cron: "* * * * *", scheduledTime: 1_700_000_000_000 }, env, {
      fetchImpl: async (url) => {
        const u = String(url);
        if (u.includes("queue-readiness")) {
          return new Response(JSON.stringify(readiness), {
            status: 200,
            headers: { "content-type": "application/json" },
          });
        }
        if (u.includes("execute-due-publish")) {
          postCalls += 1;
          throw new Error("AbortError: request timed out");
        }
        throw new Error(`Unexpected URL: ${u}`);
      },
      lockClient,
      dispatchFn: async () => {
        ghDispatchCalled = true;
        return { ok: true, status: 204 };
      },
      nowMs: () => 1_700_000_000_000,
      log: () => {},
    });

    assert.equal(postCalls, 1);
    assert.equal(ghDispatchCalled, false);
    assert.equal(result.ok, false);
    assert.equal(result.results[0].action, "dispatch_failed");
    assert.equal(result.results[0].reason.includes("no blind retry"), true);
  });

  it("deduplicates repeated news slot checks using IST slotKey", async () => {
    const manager = new SchedulerLockManager(makeInMemoryStore());
    const lockClient = makeLockClient(manager);
    const env = makeBaseEnv({ SCHEDULER_MODE: "live", NEWS_COOLDOWN_SECONDS: "1800" });
    const readiness = makeReadiness({
      news: {
        slot_key: "2026-12-27-0600_ist",
        pending_slot_workspaces: 1,
        slot_needs_trigger: true,
        has_work: true,
      },
    });
    const baseMs = 1_700_000_000_000;
    let dispatches = 0;

    const r1 = await runScheduledTick({ cron: "30 0,12 * * *", scheduledTime: baseMs }, env, {
      fetchImpl: makeReadinessFetch(readiness),
      lockClient,
      dispatchFn: async () => {
        dispatches += 1;
        return { ok: true, status: 204 };
      },
      nowMs: () => baseMs,
      log: () => {},
    });
    assert.equal(r1.results[0].action, "dispatched");

    // 15 minutes later (within 30 min slot cooldown) => skipped
    const r2 = await runScheduledTick({ cron: "*/5 * * * *", scheduledTime: baseMs + 900_000 }, env, {
      fetchImpl: makeReadinessFetch(readiness),
      lockClient,
      dispatchFn: async () => {
        dispatches += 1;
        return { ok: true, status: 204 };
      },
      nowMs: () => baseMs + 900_000,
      log: () => {},
    });
    assert.equal(r2.results.find((x) => x.target === "news")?.action, "skipped_locked");
    assert.equal(dispatches, 1);
  });
});

describe("dispatchGitHubWorkflow & redactSecrets", () => {
  it("sends official workflow_dispatch payload with trigger_source=external_schedule", async () => {
    let capturedUrl = "";
    let capturedInit: RequestInit | undefined;

    const res = await dispatchGitHubWorkflow({
      owner: "my-org",
      repo: "my-repo",
      workflowFile: "scheduled-publish.yml",
      ref: "main",
      token: "github_pat_TestTokenValue123",
      dryRun: false,
      triggerSource: "external_schedule",
      fetchImpl: async (url, init) => {
        capturedUrl = String(url);
        capturedInit = init;
        return new Response(null, { status: 204 });
      },
    });

    assert.equal(res.ok, true);
    assert.equal(res.status, 204);
    assert.equal(
      capturedUrl,
      "https://api.github.com/repos/my-org/my-repo/actions/workflows/scheduled-publish.yml/dispatches"
    );
    const body = JSON.parse(String(capturedInit?.body));
    assert.deepEqual(body, {
      ref: "main",
      inputs: {
        dry_run: "false",
        trigger_source: "external_schedule",
      },
    });
  });

  it("redacts explicit secrets and PAT patterns", () => {
    const out = redactSecrets(
      "Error Authorization: Bearer abc.def.ghi and ghp_1234567890abcdef and my-secret-val",
      ["my-secret-val"]
    );
    assert.equal(out.includes("abc.def.ghi"), false);
    assert.equal(out.includes("ghp_1234567890abcdef"), false);
    assert.equal(out.includes("my-secret-val"), false);
  });
});

describe("consolidated single-cron UTC dispatch", () => {
  it("evaluates only publish on normal non-5-minute ticks", () => {
    const env = makeBaseEnv({ SCHEDULER_MODE: "live" });
    const readiness = makeReadiness({
      video: { queued_ready: 1, has_work: true },
      news: { queued_ready: 1, has_work: true, slot_needs_trigger: true, pending_slot_workspaces: 1 },
    });

    for (const iso of [
      "2026-12-30T02:01:00Z",
      "2026-12-30T02:13:00Z",
      "2026-12-30T02:59:00Z",
    ]) {
      const ts = Date.parse(iso);
      const flags = getUtcScheduleFlags(ts);
      assert.equal(flags.runPublish, true);
      assert.equal(flags.runVideo, false);
      assert.equal(flags.runNewsSweep, false);
      assert.equal(flags.runScheduledNews, false);

      const decisions = evaluateDecisions("* * * * *", readiness, env, ts);
      assert.deepEqual(
        decisions.map((d) => d.target),
        ["publish"]
      );
    }
  });

  it("evaluates video and conditional news sweep on 5-minute ticks (including odd UTC hour :30)", () => {
    const env = makeBaseEnv({ SCHEDULER_MODE: "live" });
    const videoOnly = makeReadiness({
      video: { queued_ready: 1, has_work: true },
    });
    const videoAndNews = makeReadiness({
      video: { queued_ready: 1, has_work: true },
      news: {
        slot_key: "2026-12-30-0600_ist",
        active_slot_key: "2026-12-30-r0600_ist",
        rolling_slot_key: "2026-12-30-r0600_ist",
        rolling_24_7_active: true,
        slot_needs_trigger: true,
        pending_slot_workspaces: 1,
        has_work: true,
      },
    });

    for (const iso of [
      "2026-12-30T02:05:00Z",
      "2026-12-30T02:35:00Z",
      "2026-12-30T01:30:00Z",
    ]) {
      const ts = Date.parse(iso);
      const flags = getUtcScheduleFlags(ts);
      assert.equal(flags.runVideo, true);
      assert.equal(flags.runNewsSweep, true);
      assert.equal(flags.runScheduledNews, false);

      // Empty news is not pushed during a 5-minute recovery sweep.
      assert.deepEqual(
        evaluateDecisions("* * * * *", videoOnly, env, ts).map((d) => d.target),
        ["publish", "video"]
      );

      // Pending news/image work IS pushed once during a 5-minute recovery sweep.
      const withNews = evaluateDecisions("* * * * *", videoAndNews, env, ts);
      assert.deepEqual(
        withNews.map((d) => d.target),
        ["publish", "video", "news"]
      );
      assert.equal(withNews[2].slotKey, "2026-12-30-r0600_ist");
    }
  });

  it("evaluates scheduled news once on overlapping even UTC hour :30 ticks and fetches readiness once", async () => {
    const manager = new SchedulerLockManager(makeInMemoryStore());
    const lockClient = makeLockClient(manager);
    const env = makeBaseEnv({ SCHEDULER_MODE: "live" });

    for (const iso of [
      "2026-12-30T00:30:00Z",
      "2026-12-30T02:30:00Z",
      "2026-12-30T22:30:00Z",
    ]) {
      const ts = Date.parse(iso);
      const empty = makeReadiness();
      const emptyDecisions = evaluateDecisions("* * * * *", empty, env, ts);
      // Matches legacy "30 */2 * * *": news decision is included even when skipped_empty.
      assert.deepEqual(
        emptyDecisions.map((d) => d.target),
        ["publish", "video", "news"]
      );
      assert.equal(emptyDecisions[2].shouldDispatch, false);
    }

    const overlapTs = Date.parse("2026-12-30T02:30:00Z");
    const busy = makeReadiness({
      video: { queued_ready: 1, has_work: true },
      news: {
        slot_key: "2026-12-30-0800_ist",
        active_slot_key: "2026-12-30-r0800_ist",
        rolling_slot_key: "2026-12-30-r0800_ist",
        rolling_24_7_active: true,
        slot_needs_trigger: true,
        pending_slot_workspaces: 1,
        has_work: true,
      },
    });

    let readinessCalls = 0;
    const dispatchedWorkflows: string[] = [];
    const summary = await runScheduledTick(
      { cron: "* * * * *", scheduledTime: overlapTs },
      env,
      {
        fetchImpl: async () => {
          readinessCalls += 1;
          return new Response(JSON.stringify(busy), {
            status: 200,
            headers: { "content-type": "application/json" },
          });
        },
        lockClient,
        dispatchFn: async (params) => {
          dispatchedWorkflows.push(params.workflowFile);
          return { ok: true, status: 204 };
        },
        nowMs: () => overlapTs,
        log: () => {},
      }
    );

    assert.equal(readinessCalls, 1);
    assert.deepEqual(
      summary.results.map((r) => r.target),
      ["publish", "video", "news"]
    );
    assert.equal(
      summary.results.filter((r) => r.target === "news").length,
      1
    );
    assert.deepEqual(dispatchedWorkflows, ["video-render.yml", "daily-news.yml"]);
  });

  it("handles UTC-to-IST midnight rollover at 18:30Z (00:00 IST)", () => {
    const env = makeBaseEnv({ SCHEDULER_MODE: "live" });
    const rolloverTs = Date.parse("2026-12-30T18:30:00Z"); // 2026-12-31 00:00 IST
    const flags = getUtcScheduleFlags(rolloverTs);
    assert.equal(flags.utcHour, 18);
    assert.equal(flags.utcMinute, 30);
    assert.equal(flags.runPublish, true);
    assert.equal(flags.runVideo, true);
    assert.equal(flags.runScheduledNews, true);

    const readiness = makeReadiness({
      video: { queued_ready: 1, has_work: true },
      news: {
        slot_key: "2026-12-31-0000_ist",
        active_slot_key: "2026-12-31-r0000_ist",
        rolling_slot_key: "2026-12-31-r0000_ist",
        rolling_24_7_active: true,
        slot_needs_trigger: true,
        pending_slot_workspaces: 1,
        has_work: true,
      },
    });
    const decisions = evaluateDecisions("* * * * *", readiness, env, rolloverTs);
    assert.deepEqual(
      decisions.map((d) => d.target),
      ["publish", "video", "news"]
    );
    assert.equal(decisions[2].slotKey, "2026-12-31-r0000_ist");
  });

  it("uses scheduledTime rather than execution time for delayed events while locks use nowMs", async () => {
    const scheduledTs = Date.parse("2026-12-30T02:30:00Z");
    const delayedExecutionTs = Date.parse("2026-12-30T02:32:15Z");
    const manager = new SchedulerLockManager(makeInMemoryStore());
    const lockClient = makeLockClient(manager);
    const seenReserveNowMs: number[] = [];
    const trackedLockClient: LockClient = {
      reserve: async (req) => {
        seenReserveNowMs.push(req.nowMs);
        return lockClient.reserve(req);
      },
      confirm: (req) => lockClient.confirm(req),
      release: (req) => lockClient.release(req),
    };

    const readiness = makeReadiness({
      video: { queued_ready: 1, has_work: true },
      news: {
        slot_key: "2026-12-30-0800_ist",
        active_slot_key: "2026-12-30-r0800_ist",
        rolling_slot_key: "2026-12-30-r0800_ist",
        rolling_24_7_active: true,
        slot_needs_trigger: true,
        pending_slot_workspaces: 1,
        has_work: true,
      },
    });

    const summary = await runScheduledTick(
      { cron: "* * * * *", scheduledTime: scheduledTs },
      makeBaseEnv({ SCHEDULER_MODE: "live" }),
      {
        fetchImpl: makeReadinessFetch(readiness),
        lockClient: trackedLockClient,
        dispatchFn: async () => ({ ok: true, status: 204 }),
        nowMs: () => delayedExecutionTs,
        log: () => {},
      }
    );

    assert.equal(summary.scheduledTimeIso, "2026-12-30T02:30:00.000Z");
    assert.deepEqual(
      summary.results.map((r) => r.target),
      ["publish", "video", "news"]
    );
    assert.equal(summary.results[1].action, "dispatched");
    assert.equal(summary.results[2].action, "dispatched");
    assert.deepEqual(seenReserveNowMs, [delayedExecutionTs, delayedExecutionTs]);
  });

  it("blocks duplicate dispatches during duplicate events and legacy-to-consolidated transition", async () => {
    const ts = Date.parse("2026-12-30T02:30:00Z");
    const manager = new SchedulerLockManager(makeInMemoryStore());
    const lockClient = makeLockClient(manager);
    const env = makeBaseEnv({ SCHEDULER_MODE: "live", NEWS_COOLDOWN_SECONDS: "1800" });
    const readiness = makeReadiness({
      video: { queued_ready: 1, has_work: true },
      news: {
        slot_key: "2026-12-30-0800_ist",
        active_slot_key: "2026-12-30-r0800_ist",
        rolling_slot_key: "2026-12-30-r0800_ist",
        rolling_24_7_active: true,
        slot_needs_trigger: true,
        pending_slot_workspaces: 1,
        has_work: true,
      },
    });

    const dispatched: string[] = [];
    const deps = {
      fetchImpl: makeReadinessFetch(readiness),
      lockClient,
      dispatchFn: async (params: { workflowFile: string }) => {
        dispatched.push(params.workflowFile);
        return { ok: true, status: 204 };
      },
      nowMs: () => ts,
      log: () => {},
    };

    const first = await runScheduledTick({ cron: "* * * * *", scheduledTime: ts }, env, deps);
    assert.equal(first.results.find((r) => r.target === "video")?.action, "dispatched");
    assert.equal(first.results.find((r) => r.target === "news")?.action, "dispatched");

    // Duplicate consolidated tick for same scheduledTime
    const dup = await runScheduledTick({ cron: "* * * * *", scheduledTime: ts }, env, {
      ...deps,
      nowMs: () => ts + 1000,
    });
    assert.equal(dup.results.find((r) => r.target === "video")?.action, "skipped_locked");
    assert.equal(dup.results.find((r) => r.target === "news")?.action, "skipped_locked");

    // Overlapping legacy 2-hour cron during deployment transition
    const legacy = await runScheduledTick({ cron: "30 */2 * * *", scheduledTime: ts }, env, {
      ...deps,
      nowMs: () => ts + 2000,
    });
    assert.equal(legacy.results[0].target, "news");
    assert.equal(legacy.results[0].action, "skipped_locked");

    assert.deepEqual(dispatched, ["video-render.yml", "daily-news.yml"]);
  });

  it("preserves live/test mode gates under consolidated single-cron ticks", async () => {
    const ts = Date.parse("2026-12-30T02:30:00Z");
    const readiness = makeReadiness({
      publishing: { due_total: 1, due_content_ready: 1, due_live_ready: 1, has_due_work: true, has_live_work: true },
      video: { queued_ready: 1, has_work: true },
      news: {
        slot_key: "2026-12-30-0800_ist",
        active_slot_key: "2026-12-30-r0800_ist",
        rolling_slot_key: "2026-12-30-r0800_ist",
        rolling_24_7_active: true,
        slot_needs_trigger: true,
        pending_slot_workspaces: 1,
        has_work: true,
      },
      root: { scheduled_live_ready: true },
    });

    // Observe-only test mode
    const observeDecisions = evaluateDecisions(
      "* * * * *",
      readiness,
      makeBaseEnv({ SCHEDULER_MODE: "test", DISPATCH_IN_TEST_MODE: "false" }),
      ts
    );
    assert.equal(observeDecisions.length, 3);
    assert.equal(observeDecisions.every((d) => d.simulateOnly && d.dryRun), true);

    // Dry-run dispatch test mode
    const dryRunDecisions = evaluateDecisions(
      "* * * * *",
      readiness,
      makeBaseEnv({ SCHEDULER_MODE: "test", DISPATCH_IN_TEST_MODE: "true" }),
      ts
    );
    assert.equal(dryRunDecisions.every((d) => !d.simulateOnly && d.dryRun && d.shouldDispatch), true);

    // Live mode without publish gates blocks only publish while allowing video/news prep
    const liveBlocked = evaluateDecisions(
      "* * * * *",
      readiness,
      makeBaseEnv({
        SCHEDULER_MODE: "live",
        ALLOW_LIVE_PUBLISHING: "false",
        ENABLE_SCHEDULED_LIVE_PUBLISHING: "false",
      }),
      ts
    );
    assert.equal(liveBlocked[0].shouldDispatch, false);
    assert.equal(liveBlocked[1].shouldDispatch, true);
    assert.equal(liveBlocked[1].dryRun, false);
    assert.equal(liveBlocked[2].shouldDispatch, true);
    assert.equal(liveBlocked[2].dryRun, false);

    // Live mode with both publish gates allows live publish
    const liveAllowed = evaluateDecisions(
      "* * * * *",
      readiness,
      makeBaseEnv({
        SCHEDULER_MODE: "live",
        ALLOW_LIVE_PUBLISHING: "true",
        ENABLE_SCHEDULED_LIVE_PUBLISHING: "true",
      }),
      ts
    );
    assert.equal(liveAllowed[0].shouldDispatch, true);
    assert.equal(liveAllowed[0].dryRun, false);
  });
});
