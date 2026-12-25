# NewsPilot AI

Autonomous AI-powered news research, multi-source verification, multilingual graphic & vertical video production, and official Instagram Graph API publishing platform.

## Architecture

- **Frontend (`/src`, deployed via Cloudflare Pages)**: React 19, TypeScript, Vite, Tailwind CSS v4, Framer Motion, Fabric.js, React Flow, Recharts, TanStack Query, Zustand, Axios, Sonner.
- **Backend (`/backend`, deployed via Render)**: Python 3.12, Django 5.2 LTS, Django REST Framework, Simple JWT with rotation, Neon PostgreSQL, WhiteNoise, Gunicorn, DRF Spectacular (`/api/docs/`), Fernet token encryption, SSRF-safe RSS ingestion.
- **AI & Media**: Google Gemini API (structured JSON via Pydantic), Pillow + HarfBuzz/Raqm (Tamil & Hindi Unicode), FFmpeg + MoviePy, Edge TTS (dev/testing) / Google Cloud TTS (optional prod), Cloudinary.
- **Workers & Scheduling (`/workers`, `/.github/workflows`)**: GitHub Actions cron + PostgreSQL `SELECT ... FOR UPDATE SKIP LOCKED` job queue.

## Preview Mode Notice

When run inside a frontend-only preview environment (without Django, PostgreSQL, or FFmpeg running), NewsPilot AI automatically enters **Preview Mode**:
- Displays a clear banner with clearly labeled demo data.
- Disables live Instagram OAuth, publishing, and FFmpeg MP4 rendering triggers.
- Allows full exploration of the Landing Page, Editorial Newsroom, Fabric.js Template Studio (with live PNG export), Video Studio, React Flow Workflow Builder (with DAG cycle validation), Content Calendar, and Brand Kit.

## Quick Start (Windows 11)

```powershell
# Automated setup
.\scripts\setup-windows.ps1

# Terminal 1 — Django backend (port 8000)
.\scripts\start-backend.ps1

# Terminal 2 — Vite frontend
.\scripts\start-frontend.ps1
```

Generate production secrets manually:
```powershell
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

## Documentation Guides

See `/docs/` for complete setup instructions covering Architecture, Windows 11, Gemini API, Meta Instagram OAuth & App Review, News Sources, Cloudinary, Video Generation, GitHub Actions, Neon PostgreSQL, Cloudflare Pages, Render, Security, Editorial Policy, and Troubleshooting.
