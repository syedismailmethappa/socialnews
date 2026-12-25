# Complete Environment Variable Checklist

## Backend (`backend/.env` or Render Environment Variables)
| Variable | Required | Purpose | Notes |
| --- | --- | --- | --- |
| `DJANGO_SECRET_KEY` | Prod | Django signing key | Auto-generated in `render.yaml` |
| `DJANGO_DEBUG` | Yes | Debug mode | `True` local, `False` prod |
| `DJANGO_ALLOWED_HOSTS` | Yes | Host header allowlist | Comma-separated hostnames |
| `DATABASE_URL` | Prod | Neon PostgreSQL DSN | Leave empty for local SQLite |
| `DB_SSL_REQUIRE` | Prod | Require TLS to DB | `False` local, `True` Neon prod |
| `FRONTEND_URL` | Yes | Deployed SPA origin | e.g. `https://newspilot.pages.dev` |
| `CORS_ALLOWED_ORIGINS` | Yes | Allowed CORS origins | Explicit allowlist only |
| `CSRF_TRUSTED_ORIGINS` | Yes | Trusted CSRF origins | Explicit allowlist only |
| `FIELD_ENCRYPTION_KEY` | Prod | Fernet token key | `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` |
| `GEMINI_API_KEY` | For AI | Server-side Gemini API key | Never expose in `VITE_*` |
| `GEMINI_DEFAULT_MODEL` | No | Default Gemini model | Default: `gemini-2.5-flash` |
| `INSTAGRAM_APP_ID` | For IG | Meta App ID | Official Meta app |
| `INSTAGRAM_APP_SECRET` | For IG | Meta App Secret | Server-side only |
| `INSTAGRAM_REDIRECT_URI` | For IG | OAuth callback URL | Must match Meta console verbatim |
| `INSTAGRAM_GRAPH_API_VERSION` | No | Graph API version | Default: `v22.0` |
| `INSTAGRAM_LOGIN_MODE` | For IG | `instagram_login` or `facebook_login` | Never mix scopes across modes |
| `INSTAGRAM_OAUTH_SCOPES` | For IG | Comma-separated scopes | Match `INSTAGRAM_LOGIN_MODE` |
| `CLOUDINARY_CLOUD_NAME` | For media | Cloudinary cloud name | Required for uploads & Reels |
| `CLOUDINARY_API_KEY` | For media | Cloudinary API key | Server-side only |
| `CLOUDINARY_API_SECRET` | For media | Cloudinary API secret | Server-side only |
| `TTS_PROVIDER` | No | `edge_tts` or `google_cloud_tts` | `edge_tts` for dev/testing only |
| `GOOGLE_TTS_CREDENTIALS_JSON` | Optional | Google Cloud TTS credentials | JSON string for prod TTS |
| `NEWS_API_KEY` / `GNEWS_API_KEY` | Optional | Supplemental news APIs | RSS is primary free source |
| `PEXELS_API_KEY` | Optional | Licensed stock imagery | Optional |
| `WORKER_SERVICE_TOKEN` | Prod | Shared bearer secret | GitHub Actions → Django internal API |
| `AUTOMATION_ENABLED` | No | Global feature switch | Default: `False` |
| `DEFAULT_TIMEZONE` | No | Workspace timezone | Default: `Asia/Kolkata` |
| `DAILY_NEWS_LIMIT` | No | Top headlines cap | Default: `10` |

## Frontend (Cloudflare Pages / root `.env`)
- `VITE_API_ORIGIN` — e.g. `http://localhost:8000` (local) or `https://<render-app>.onrender.com` (prod).
- `VITE_APP_NAME` — `NewsPilot AI`.
*(Never place private keys, OAuth secrets, database URLs, or Cloudinary secrets in `VITE_*` variables.)*

## GitHub Actions Secrets
- `BACKEND_API_URL`, `WORKER_SERVICE_TOKEN`, `GEMINI_API_KEY`, `CLOUDINARY_CLOUD_NAME`, `CLOUDINARY_API_KEY`, `CLOUDINARY_API_SECRET`.
