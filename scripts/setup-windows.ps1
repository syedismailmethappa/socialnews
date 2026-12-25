# NewsPilot AI — Windows 11 Local Setup Script
Write-Host "Setting up NewsPilot AI local environment..." -ForegroundColor Cyan

# Check Python 3.12
if (-not (Get-Command py -ErrorAction SilentlyContinue)) {
  Write-Error "Python launcher (py) not found. Install Python 3.12 from python.org."
  exit 1
}

# Check FFmpeg
if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
  Write-Warning "FFmpeg not found in PATH. Install via: winget install Gyan.FFmpeg"
} else {
  Write-Host "FFmpeg detected." -ForegroundColor Green
}

# Backend venv & dependencies
Push-Location backend
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
if (-not (Test-Path .env)) {
  Copy-Item .env.example .env
  Write-Host "Created backend/.env from .env.example — fill in secrets before production use." -ForegroundColor Yellow
}
python manage.py makemigrations
python manage.py migrate
Write-Host "Backend migrations complete. Run 'python manage.py createsuperuser' if needed." -ForegroundColor Green
Pop-Location

# Frontend dependencies
npm install
Write-Host "Setup complete! Run scripts\start-backend.ps1 and scripts\start-frontend.ps1 in separate terminals." -ForegroundColor Cyan
