# System Architecture — NewsPilot AI

1. **Client Layer**: React + TypeScript SPA served on Cloudflare Pages (`VITE_API_ORIGIN` points to Render Django API). No private API keys or secrets exist in client bundles.
2. **API & Domain Layer**: Django 5.2 LTS + DRF with strict workspace isolation (`WorkspaceScopedQuerySetMixin`), Simple JWT rotation + blacklist, OpenAPI schema at `/api/schema/`, Swagger UI at `/api/docs/`.
3. **Database Layer**: Neon PostgreSQL (SSL required in production) with SQLite fallback for local development. Job queue uses `select_for_update(skip_locked=True)` to prevent double claims across concurrent workers.
4. **AI Agent Pipeline (`backend/apps/ai_agents/services.py`)**: Research (SSRF-safe RSS), Verification (multi-source & sensitive-topic blocking), Ranking, Editorial Summary (Gemini structured JSON + Pydantic), Template Design (Pillow), Video Script, Voice (provider-abstracted), Video Production (FFmpeg + FFprobe), Captions, and Instagram Publishing (official Graph API).
5. **External Workers (`workers/`)**: GitHub Actions runners wake Render (`/api/health/`), authenticate with `WORKER_SERVICE_TOKEN` via constant-time HMAC check, claim jobs, send heartbeats, and report results.
