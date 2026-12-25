# Deployment Guides (Neon, Render, Cloudflare Pages, GitHub Actions)

## 1. Neon PostgreSQL
1. Create a free project at neon.tech.
2. Copy the pooled/direct `DATABASE_URL` string (`postgres://...`).
3. Set `DATABASE_URL` and `DB_SSL_REQUIRE=True` in Render and locally to run `python manage.py migrate` without needing Render Shell.

## 2. Render Backend (`render.yaml`)
1. Connect this repository in Render → **New Blueprint** (reads `render.yaml`).
2. Populate required `sync: false` secrets: `DATABASE_URL`, `FIELD_ENCRYPTION_KEY`, `GEMINI_API_KEY`, `WORKER_SERVICE_TOKEN`, `CORS_ALLOWED_ORIGINS`, `CSRF_TRUSTED_ORIGINS`, `FRONTEND_URL`.
3. Health check uses `/api/health/`.

## 3. Cloudflare Pages Frontend
1. Connect repository in Cloudflare Pages.
2. Build command: `npm ci && npm run build`.
3. Build output directory: `dist`.
4. Environment variable: `VITE_API_ORIGIN=https://<your-render-service>.onrender.com`.
5. SPA fallback is configured via `frontend/public/_redirects` (`/* /index.html 200`).

## 4. GitHub Actions Workers
Add repository secrets: `BACKEND_API_URL`, `WORKER_SERVICE_TOKEN`, `GEMINI_API_KEY`, `CLOUDINARY_CLOUD_NAME`, `CLOUDINARY_API_KEY`, `CLOUDINARY_API_SECRET`.
Note: Free-tier cron schedules run on best-effort timing and may be delayed several minutes.
