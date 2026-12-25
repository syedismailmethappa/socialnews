# Security & Editorial Policy — NewsPilot AI

## Security Controls
- JWT access tokens (30 min) + rotating refresh tokens with blacklisting (7 days).
- Strict workspace-level authorization on every API queryset and mutation.
- Fernet symmetric encryption for Instagram access tokens via `FIELD_ENCRYPTION_KEY`.
- Single-use hashed expiring OAuth CSRF state validation (`OAuthState`).
- SSRF guard blocking HTTP (where disallowed), loopback, link-local, and private IP ranges on RSS URLs.
- Constant-time HMAC verification (`hmac.compare_digest`) for internal worker endpoints.
- Untrusted article text sanitized and isolated from system instructions against prompt injection.
- Log filter redacting bearer tokens, secrets, API keys, and passwords.

## Editorial Integrity Policy
- Always preserve publisher attribution and original URLs.
- Never claim Gemini alone verified factual accuracy; multi-source corroboration is required.
- Sensitive keywords (elections, allegations, medical claims, financial fraud, disasters) trigger `needs_human_review` and block automatic publishing.
- Clearly label illustrative AI-generated visuals. Never fabricate quotes, dates, or events.
- Do not bypass paywalls or republish copyrighted video/Reels.
