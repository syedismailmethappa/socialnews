# IsmaNEWS External Scheduler (`ismanews-scheduler`)

Standalone TypeScript Cloudflare Worker powering minute-accurate **24/7 Tamil news publishing** (**12 Reels + 24 Image posts = 36 Instagram posts per IST calendar day**) without waiting on delayed GitHub Actions native crons.

This Worker is **completely separate** from the production frontend Worker (`socialnews` in repo root `/wrangler.jsonc`). It does **not** replace the React UI, Django backend, Neon database, Gemini, Cloudinary, Edge TTS, Instagram integration, or Python GitHub workers.

---

## Cron Schedule

This Worker uses **one** consolidated Cloudflare Cron trigger (`* * * * *`) to conserve account Cron capacity. On every tick, `src/scheduler.ts` fetches queue readiness **once** and routes dispatch decisions using the event's UTC `scheduledTime` (legacy Cron strings remain supported during trigger transitions, protected by `SchedulerLock`):

- **Every minute** — Checks due publishing jobs and upcoming Instagram media containers. When live gates pass, calls Django's authenticated direct publish endpoint (`POST /api/v1/automation/internal/execute-due-publish/`) for minute-level accuracy without GitHub Actions startup latency.
- **Every 5 minutes (`utcMinute % 5 === 0`)** — Checks queued video render jobs and runs a news/image recovery sweep (dispatches news only when work is pending).
- **Minute 30 of every even UTC hour (`utcHour % 2 === 0 && utcMinute === 30`)** — Fires at exact **even IST hours** (`00:00, 02:00, 04:00, 06:00, 08:00, 10:00, 12:00, 14:00, 16:00, 18:00, 20:00, 22:00 IST`) to collect fresh stories and prepare 1 Reel + 2 Image posts per cycle. When this overlaps with the 5-minute schedule, the news decision is evaluated only once.

Default **24/7 Rolling IST schedule** (all timings, intervals, and offsets editable in Settings):
- **12 Reels/day**: `00:00, 02:00, 04:00, 06:00, 08:00, 10:00, 12:00, 14:00, 16:00, 18:00, 20:00, 22:00 IST`
- **24 Image posts/day**: `+5 min` and `+10 min` after every Reel slot (e.g. `00:05`, `00:10`)
- **Total**: **36 individual posts per IST day** (each cycle selects 3 distinct, verified, non-duplicate stories).

---

## Safeguards

- Default `SCHEDULER_MODE="test"`, `DISPATCH_IN_TEST_MODE="false"`, `ALLOW_LIVE_PUBLISHING="false"`, `ENABLE_SCHEDULED_LIVE_PUBLISHING="false"`.
- Cold-start retry applies **strictly** to the read-only `GET /api/v1/automation/internal/queue-readiness/` request (HTTP 502/503/504 or abort).
- `POST /api/v1/automation/internal/execute-due-publish/` **never auto-retries** on timeout/transport failure so uncertain Instagram publish attempts are never blindly duplicated.
- Dual-gate live publishing requires **all three**:
  1. Worker `ALLOW_LIVE_PUBLISHING="true"`
  2. Worker `ENABLE_SCHEDULED_LIVE_PUBLISHING="true"`
  3. Backend `scheduled_live_ready: true` (`DRY_RUN=false`, `ALLOW_LIVE_PUBLISHING=true`, `ENABLE_SCHEDULED_LIVE_PUBLISHING=true`)
- Hard backend caps: **12 automated Reels**, **24 automated Image posts**, and **36 total automated posts per IST calendar day**.
- Real-time Instagram Graph API `content_publishing_limit` check before publishing (`ig_quota_exhausted` blocks safely without consuming retries).
- Missed-batch burst protection (`MAX_MISSED_CYCLES_PER_TICK=1` default) publishes only the newest missed cycle and skips older stale automated cycles while leaving manually scheduled posts untouched.
- SQLite-backed Durable Object (`SchedulerLock`) prevents concurrent overlapping dispatches and enforces cooldowns.
- Never publishes before the configured IST slot time; never bypasses editorial review, sensitive-story blocks, or image-rights/text-only approvals.

---

## Windows PowerShell Deployment Instructions

### 1. Apply Database Migrations & Run Django Tests

```powershell
cd backend
python manage.py migrate
pytest tests/test_24_7_publishing_system.py tests/test_daily_10_reel_system.py tests/test_queue_readiness.py -v
```

### 2. Configure Render Backend Environment Variables

Set these on your Django Render service (keep live flags safely off during staging):

```text
AUTOMATION_ENABLED=true
ROLLING_24_7_NEWS=true
MAX_VIDEOS_DAILY=12
MAX_IMAGES_DAILY=24
MAX_AUTO_REELS_DAILY=12
MAX_AUTO_IMAGES_DAILY=24
MAX_AUTO_POSTS_DAILY=36
CYCLE_PREPARE_LEAD_MINUTES=35
MAX_MISSED_CYCLES_PER_TICK=1
CONTAINER_PREPARE_LEAD_MINUTES=20
WORKER_SERVICE_TOKEN=<same secret stored in GitHub & Cloudflare>

# Keep safe until ready for Stage 4 live publishing:
DRY_RUN=true
ALLOW_LIVE_PUBLISHING=false
ENABLE_SCHEDULED_LIVE_PUBLISHING=false
```

### 3. Verify GitHub Actions Secrets

Confirm your repository Actions secrets contain matching values:
- `BACKEND_API_URL`
- `WORKER_SERVICE_TOKEN`
- `GEMINI_API_KEY`
- `CLOUDINARY_URL` (or `CLOUDINARY_CLOUD_NAME`, `CLOUDINARY_API_KEY`, `CLOUDINARY_API_SECRET`)

### 4. Test, Upload Secrets & Deploy Cloudflare Worker

```powershell
cd ..\cloudflare-scheduler
npm install
npm run typecheck
npm test
npm run deploy:dry-run

# Authenticate with Cloudflare
npx wrangler login

# Upload server-side secrets (never commit these!)
npx wrangler secret put WORKER_SERVICE_TOKEN
npx wrangler secret put GITHUB_ACTIONS_TOKEN

# Deploy Worker
npm run deploy

# Verify health endpoint (confirm crons is ["* * * * *"])
Invoke-RestMethod -Uri "https://ismanews-scheduler.<your-subdomain>.workers.dev/health"
```

### 5. Monitor Logs

```powershell
cd cloudflare-scheduler
npm run tail
```

---

## Staged Rollout Checklist

1. **Observe only (default)**: `SCHEDULER_MODE="test"`, `DISPATCH_IN_TEST_MODE="false"`. Confirm `queue-readiness` returns `200 OK`.
2. **Dry-run dispatch**: Set `DISPATCH_IN_TEST_MODE="true"`, run `npm run deploy`. Confirm GitHub runs receive `dry_run="true"` and `trigger_source="external_schedule"`.
3. **Live news & 24/7 prep (no IG publish yet)**: Set `SCHEDULER_MODE="live"` while keeping `ALLOW_LIVE_PUBLISHING="false"` and `ENABLE_SCHEDULED_LIVE_PUBLISHING="false"`. In Settings → **24/7 Automated Publishing Schedule (IST)**, confirm schedule timings and explicitly opt in to **Enable 24/7 automated news pipeline (36 posts/day)**.
4. **Live minute-level publishing**: Only after confirming one rendered Reel and two image posts end-to-end, enable on **both** Render (`DRY_RUN=false`, `ALLOW_LIVE_PUBLISHING=true`, `ENABLE_SCHEDULED_LIVE_PUBLISHING=true`) **and** `cloudflare-scheduler/wrangler.jsonc` (`ALLOW_LIVE_PUBLISHING="true"`, `ENABLE_SCHEDULED_LIVE_PUBLISHING="true"`), then run `npm run deploy`.

## Rollback

To immediately pause publishing without touching the frontend or backend:
- Set `ALLOW_LIVE_PUBLISHING="false"` and `ENABLE_SCHEDULED_LIVE_PUBLISHING="false"` in `cloudflare-scheduler/wrangler.jsonc` and run `npm run deploy`, **or**
- Click **Pause** on the **24/7 News Automation Dashboard**.
