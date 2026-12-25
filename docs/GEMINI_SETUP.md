# Gemini AI Setup Guide

1. Generate an API key in Google AI Studio and add it to `backend/.env` as `GEMINI_API_KEY` (never in frontend `VITE_*`).
2. Default model: `GEMINI_DEFAULT_MODEL=gemini-2.5-flash` (configurable).
3. All prompts pass through `apps/ai_agents/services.py` using `google-genai` structured JSON output validated with Pydantic schemas (`EditorialSummarySchema`, `VideoScriptSchema`).
4. Article excerpts are sanitized and explicitly marked as untrusted data to resist prompt injection.
5. Daily free-tier caps are enforced via `MAX_AI_REQUESTS_DAILY` (`AIUsageLog`).
