# IsmaNEWS Production-Readiness Audit Walkthrough

# Security Summary

During this production-readiness audit, we reviewed access checks, input handling, credential storage, publishing gates, and public overlay text across the Django API, background workers, Cloudflare scheduler, and React frontend:

- **Workspace access and role checks**: Enforced `CanEditWorkspace` and write-role validation across Instagram account connect, OAuth exchange, token refresh, and disconnect endpoints so viewer-level members cannot initiate or revoke publishing credentials. Added workspace membership filtering to analytics overview queries.
- **UUID validation on request headers and query parameters**: Validated `X-Workspace-Id` and `workspace_id` with `_parse_uuid()` in `AnalyticsOverviewView`, `InstagramConnectView`, `InstagramAccountsListView`, and `top_headlines` so malformed inputs return HTTP 400 cleanly instead of unhandled server errors.
- **Publishing authorization and media safeguards preserved**: Preserved dual-gate live publishing controls (`DRY_RUN`, `ALLOW_LIVE_PUBLISHING`, `ENABLE_SCHEDULED_LIVE_PUBLISHING`, explicit `live_publish_authorized`, reconciliation locks, and `reconciliation_required` blocks), SSRF-safe media fetching, and cleared visual-rights checks across `daily_reels.py`, `scheduler.py`, `image_worker.py`, `video_worker.py`, and `publishing_worker.py`.
- **Internal editorial notes kept private**: Removed internal publisher-verification prompts from rendered graphics and video overlays while keeping internal `image_rights_status="rights_pending"` gating intact inside the database.
- **Secret and token hygiene**: Confirmed secrets (`GEMINI_API_KEY`, `INSTAGRAM_APP_SECRET`, `WORKER_SERVICE_TOKEN`, Cloudinary keys, and Cloudflare `ADMIN_SCHEDULER_TOKEN`) remain server-side, tokens stay encrypted at rest in `InstagramAccount`, and Cloudflare dispatch failure logs redact credentials before storage.
- **Known dependency/auth items documented**: Running `npm audit --audit-level=high` flagged 3 high-severity transitive findings under `fabric -> jsdom -> parse5` (resolutions would downgrade `fabric@7.4.0` to `5.5.2`); `PasswordResetRequestView` remains an unimplemented email-delivery stub requiring an email provider if user-facing password recovery is enabled commercially.

## PoC Verification

Checks executed cleanly after the final code edit in this workspace:

1. **Pure-Python runtime verification (`unittest`)**: Verified `backend/apps/videos/tamil_narration.py`, `workers/tamil_narration.py`, `backend/apps/videos/broadcast_templates.py`, and `workers/video_templates.py` — confirming Bengali/Devanagari script detection in Tamil text, strict rejection of English-only visual copy, `ta-IN-ValluvarNeural` male voice default, `"tamilnadu"`/`"tamil_nadu"` Tamil & Hindi badge localization, unified `"விளக்கப் படம்"` illustrative labels across backend and frontend catalogs, and removal of internal editorial boilerplate from rendered overlays (`4/4` tests passed).
2. **Python bytecode compilation (`python3 -m compileall -q backend workers`)**: Exited with code `0` across all Django backend modules, tests, and worker scripts.
3. **Frontend typecheck and production bundle (`tsc --noEmit` & `vite build`)**: Exited cleanly with zero TypeScript errors and compiled the production Vite bundle (`dist/`).
4. **Cloudflare scheduler tests (`node --experimental-strip-types --test cloudflare-scheduler/test/scheduler.test.ts`)**: All `15/15` tests across `3/3` suites passed, verifying IST slot deduplication, live-publish gates, backoff locking, and secret redaction.
5. **Cross-platform dependency verification (`npm ci`)**: Replaced `bun.lock` with a cross-platform `package-lock.json` containing Linux and Windows Rollup native optional bindings and verified `npm ci` succeeds cleanly.

Note: Full Django database integration tests (`pytest backend/tests`) and Pillow image rendering checks (`PIL`, `edge_tts`, `google.genai`, `requests`, `django`) could not be executed inside this container because those Python packages are not installed in the container environment; new regression coverage was added in `backend/tests/test_production_readiness_audit.py` for execution in CI/local Django environments.
