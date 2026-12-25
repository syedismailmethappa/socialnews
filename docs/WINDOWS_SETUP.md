# Windows 11 Local Setup Guide

1. Install **Python 3.12**, **Node.js 22 LTS**, and **FFmpeg** (`winget install Gyan.FFmpeg`).
2. Verify FFmpeg: `ffmpeg -version` and `ffprobe -version`.
3. Create backend virtual environment & install dependencies:
   ```powershell
   cd backend
   py -3.12 -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   copy .env.example .env
   python manage.py makemigrations
   python manage.py migrate
   python manage.py createsuperuser
   python manage.py runserver
   ```
4. Start frontend in a second terminal from the repository root:
   ```powershell
   npm install
   npm run dev
   ```
5. Run automated backend checks:
   ```powershell
   .\scripts\test-automation.ps1
   ```
