# News Sources, Cloudinary, Neon, Render, Video & GitHub Actions Setup

## News Sources (`docs/NEWS_SOURCES_SETUP.md` equivalent)
- RSS feeds are the primary free-tier collection mechanism (`feedparser`).
- Every URL must use `https://` and pass per-hop SSRF validation (`safe_http_get`), blocking localhost, loopback, link-local, and private IP ranges.
- Respect publisher copyright and terms: collect only headlines, metadata, URLs, and permitted excerpts. Never bypass paywalls.

## Cloudinary Setup
- Sign up for a free Cloudinary tier and copy `CLOUDINARY_CLOUD_NAME`, `CLOUDINARY_API_KEY`, and `CLOUDINARY_API_SECRET` into `backend/.env` and GitHub Actions secrets.
- Uploads enforce MIME prefix, file extension allowlist, and 100 MB size caps.

## Video Generation & Fonts
- Requires `ffmpeg`, `ffprobe`, and Noto fonts (`NotoSansTamil-Bold.ttf`, `NotoSansDevanagari-Bold.ttf`, `DejaVuSans-Bold.ttf`).
- Windows 11 install: `winget install Gyan.FFmpeg`.
- Ubuntu / GitHub Actions install: `sudo apt-get install -y ffmpeg fonts-noto-core fonts-dejavu-core`.
- Output spec: MP4, H.264 (`yuv420p`), AAC audio, `1080×1920`, 30 FPS, `+faststart`. Validate every file with `ffprobe` prior to upload.
- `edge-tts` is provided strictly for development/testing preview; use licensed Google Cloud TTS for production.

## Neon PostgreSQL & Running Migrations Without Paid Render Shell
1. Create a free Neon project at `neon.tech` and copy the TLS `DATABASE_URL`.
2. From your local Windows terminal (no paid Render Shell required):
   ```powershell
   cd backend
   .\.venv\Scripts\Activate.ps1
   $env:DATABASE_URL="postgres://<user>:<pass>@<host>/<db>?sslmode=require"
   $env:DB_SSL_REQUIRE="True"
   python manage.py makemigrations
   python manage.py migrate
   ```
3. Verify connectivity with `python manage.py check --database default`.

## Render Backend Deployment
- Connect the repo using `render.yaml` (free web service plan).
- Note: Render free web services sleep when idle; GitHub Actions workers call `GET /api/health/` with a 60s timeout to wake the service first.

## GitHub Actions Scheduling (IST → UTC)
- `daily-news.yml`: `30 0 * * *` (06:00 AM IST) and `30 12 * * *` (06:00 PM IST).
- `video-render.yml`: `15 1 * * *` (06:45 AM IST) and `15 14 * * *` (07:45 PM IST).
- `scheduled-publish.yml`: `*/15 * * * *` (every 15 minutes; free-tier cron can experience delays).
- Concurrency groups prevent overlapping worker executions.
