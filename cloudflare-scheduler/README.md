# IsmaNEWS External Scheduler (`ismanews-scheduler`)

Standalone TypeScript Cloudflare Worker that replaces unreliable GitHub Actions native cron timing with Cloudflare Cron Triggers.

This Worker is **completely separate** from the existing production frontend Worker (`socialnews` in the repo root `/wrangler.jsonc`). It does **not** touch the frontend build, Neon database schema, or existing Python workers.

---

## How It Works

1. **Cloudflare Cron Triggers** fire on schedule:
   - `*/5 * * * *` — checks due publishing jobs.
   - `*/15 * * * *` — checks pending video render jobs (and sweeps missed daily news slots or queued image jobs).
   - `30 0,12 * * *` — checks the 6:00 AM IST (`00:30 UTC`) and 6:00 PM IST (`12:30 UTC`) daily news collection cycle.
2. Calls the **strictly read-only** Django endpoint:
   `GET /api/v1/automation/internal/queue-readiness/`
   authenticated with the existing `WORKER_SERVICE_TOKEN` secret.
3. Dispatches GitHub Actions via the official `workflow_dispatch` REST API **only when appropriate work exists** (empty queues never trigger workflows).
4. Always sends `trigger_source: "external_schedule"` so GitHub workflows and `workers/publishing_worker.py` treat Cloudflare dispatches as scheduled automation rather than manual user dispatches.
5. Uses a SQLite-backed **Cloudflare Durable Object** (`SchedulerLock`, works on Free & Paid plans) to atomically reserve dispatches, prevent duplicate concurrent runs, enforce cooldown windows, and back off briefly on API errors.
6. Preserves all existing safeguards:
   - Default `SCHEDULER_MODE: "test"` and `DISPATCH_IN_TEST_MODE: "false"` (log-only until you opt in).
   - Dual-gate live publishing requires **all three**:
     1. Worker `ALLOW_LIVE_PUBLISHING="true"`
     2. Worker `ENABLE_SCHEDULED_LIVE_PUBLISHING="true"`
     3. Backend `scheduled_live_ready: true` (`DRY_RUN=false`, `ALLOW_LIVE_PUBLISHING=true`, `ENABLE_SCHEDULED_LIVE_PUBLISHING=true`) plus at least one post passing editorial approval, image rights, account, and schedule-time checks.
   - GitHub Actions concurrency groups (`cancel-in-progress: false`) and backend transactional idempotency remain intact.
   - Existing GitHub native `schedule:` crons remain in place as fallback until Cloudflare scheduling is verified.

---

## Prerequisites

1. **Cloudflare account** (Free plan works; Durable Objects SQLite storage is supported).
2. **Fine-grained GitHub Personal Access Token (PAT)** scoped **only** to your IsmaNEWS repository with:
   - Repository permission: **Actions: Read and write**
   - No other write permissions needed.
3. Existing Django **`WORKER_SERVICE_TOKEN`** (matching your backend environment).

---

## Configuration

Edit **non-secret** values in `cloudflare-scheduler/wrangler.jsonc` under `"vars"`:
- `BACKEND_API_URL`: your deployed Django backend base URL (no trailing slash), e.g. `https://api.example.com`
- `GITHUB_REPO_OWNER`: GitHub username or org
- `GITHUB_REPO_NAME`: repository name
- `GITHUB_REF`: branch to dispatch workflows on (default `main`)

Never put tokens in `wrangler.jsonc`.

---

## Local Verification

```bash
cd cloudflare-scheduler
npm install
npm run typecheck
npm test
npm run deploy:dry-run
```

---

## Deployment & Secrets

From inside `cloudflare-scheduler/`:

```bash
# 1. Authenticate with Cloudflare
npx wrangler login

# 2. Deploy Worker (starts safely in SCHEDULER_MODE="test", DISPATCH_IN_TEST_MODE="false")
npm run deploy

# 3. Upload server-side secrets (never committed)
npx wrangler secret put WORKER_SERVICE_TOKEN
npx wrangler secret put GITHUB_ACTIONS_TOKEN

# 4. Verify health endpoint (returns only non-sensitive booleans)
curl https://ismanews-scheduler.<your-subdomain>.workers.dev/health
```

---

## Staged Rollout (Recommended)

### Stage 1: Observe only (default)
- `SCHEDULER_MODE="test"`, `DISPATCH_IN_TEST_MODE="false"`
- Watch logs with `npm run tail` and confirm `queue-readiness` returns `200 OK` and logs `simulated` only when work exists (and `skipped_empty` when empty).

### Stage 2: Dry-run workflow dispatch
- Set `DISPATCH_IN_TEST_MODE="true"` in `wrangler.jsonc` and redeploy (`npm run deploy`).
- Confirm GitHub Actions runs are dispatched with `dry_run: "true"` and `trigger_source: "external_schedule"`, never publishing live posts.

### Stage 3: Live non-publishing automation (news & video)
- Ensure backend `AUTOMATION_ENABLED=true` (and optional `AUTOMATION_WORKSPACE_IDS`).
- Set `SCHEDULER_MODE="live"` while keeping `ENABLE_SCHEDULED_LIVE_PUBLISHING="false"` and `ALLOW_LIVE_PUBLISHING="false"`.
- Confirm twice-daily news collection and 15-minute video rendering execute cleanly and do not double-trigger.

### Stage 4: Live scheduled publishing (only when ready)
- Verify backend & GitHub secrets **and** Worker vars both explicitly enable:
  - `ALLOW_LIVE_PUBLISHING="true"`
  - `ENABLE_SCHEDULED_LIVE_PUBLISHING="true"`
  - Backend `DRY_RUN=false`
- Redeploy `ismanews-scheduler` and monitor the first due post end-to-end.

### Stage 5: Optional cleanup of GitHub native cron
- Keep the existing `schedule:` triggers in `.github/workflows/*.yml` during staging. Only remove them after 1–2 weeks of verified Cloudflare scheduling.

---

## Rollback

To immediately pause all external dispatches without touching the frontend or backend:
- Set `"SCHEDULER_MODE": "test"` and `"DISPATCH_IN_TEST_MODE": "false"` and run `npm run deploy`, **or**
- Set `"ALLOW_LIVE_PUBLISHING": "false"` / `"ENABLE_SCHEDULED_LIVE_PUBLISHING": "false"` to halt only live publishing while keeping news/video running.
- You can also delete the Worker (`npx wrangler delete ismanews-scheduler`) and GitHub native cron fallback will continue operating.
