# Meta & Instagram Official Graph API Setup

NewsPilot AI exclusively uses official Meta OAuth and Graph API endpoints. Never use Selenium, browser automation, or password scraping.

## Configuration Modes
- **Instagram Login (`INSTAGRAM_LOGIN_MODE=instagram_login`)**: Scopes `instagram_business_basic,instagram_business_content_publish`. Host: `graph.instagram.com`.
- **Facebook Login (`INSTAGRAM_LOGIN_MODE=facebook_login`)**: Requires connected Facebook Page + Instagram Professional account. Host: `graph.facebook.com`.
- Do **not** mix scopes or tokens between login modes.

## Environment Variables (`backend/.env`)
- `INSTAGRAM_APP_ID`
- `INSTAGRAM_APP_SECRET`
- `INSTAGRAM_REDIRECT_URI` (e.g., `https://your-backend.onrender.com/api/v1/instagram/callback/`)
- `INSTAGRAM_GRAPH_API_VERSION=v22.0`
- `FIELD_ENCRYPTION_KEY` (Fernet key encrypting access tokens at rest)

## App Review & Development Mode
- While in Meta Development Mode, add your Instagram Professional account under **App Roles → Instagram Testers**.
- Production publishing to external users requires Meta App Review and Business Verification.
