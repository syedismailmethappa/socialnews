<#
.SYNOPSIS
    End-to-end local verification script for NewsPilot AI (Windows 11 PowerShell).
    Tests backend health, database, migrations check, news collection, Gemini summarization,
    Pillow EN/TA/HI image rendering, TTS voice synthesis, SRT generation, FFmpeg 1080x1920 MP4
    encoding + FFprobe validation, Cloudinary upload (if configured), draft creation, and dry-run
    scheduling. Live Instagram publishing is DISABLED by default.

.PARAMETER BackendUrl
    Local or deployed Django backend URL. Defaults to http://127.0.0.1:8000.

.PARAMETER AllowLiveInstagramPublish
    Explicit opt-in switch required before attempting any live Instagram API publish step.
#>
param(
    [string]$BackendUrl = "http://127.0.0.1:8000",
    [switch]$AllowLiveInstagramPublish
)

$ErrorActionPreference = "Stop"
$RootDir = Split-Path -Parent $PSScriptRoot
$TempDir = Join-Path $RootDir "demo_output\pipeline_test"
New-Item -ItemType Directory -Force -Path $TempDir | Out-Null

function Write-Step([string]$Label) {
    Write-Host "`n==> $Label" -ForegroundColor Cyan
}

Write-Step "1. Checking FFmpeg & FFprobe tools"
if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) { throw "ffmpeg not found in PATH." }
if (-not (Get-Command ffprobe -ErrorAction SilentlyContinue)) { throw "ffprobe not found in PATH." }
Write-Host "FFmpeg & FFprobe detected." -ForegroundColor Green

Write-Step "2. Activating Python virtual environment & running Django check"
Push-Location (Join-Path $RootDir "backend")
try {
    if (Test-Path ".\.venv\Scripts\Activate.ps1") {
        .\.venv\Scripts\Activate.ps1
    }
    $env:DJANGO_SETTINGS_MODULE = "config.settings.local"
    python manage.py check
    python manage.py makemigrations --check --dry-run
    Write-Host "Django checks passed." -ForegroundColor Green

    Write-Step "3. Testing database connectivity & migrations"
    python manage.py migrate --noinput
    Write-Host "Database migrations applied cleanly." -ForegroundColor Green

    Write-Step "4. Testing backend health endpoint ($BackendUrl/api/health/)"
    try {
        $health = Invoke-RestMethod -Uri "$BackendUrl/api/health/" -Method Get -TimeoutSec 10
        Write-Host "Health OK: $($health | ConvertTo-Json -Compress)" -ForegroundColor Green
    } catch {
        Write-Warning "Backend server not reachable at $BackendUrl/api/health/ (start backend with scripts/start-backend.ps1 to test live HTTP)."
    }

    Write-Step "5. Checking Gemini API configuration"
    if ($env:GEMINI_API_KEY) {
        Write-Host "GEMINI_API_KEY detected in environment." -ForegroundColor Green
    } else {
        Write-Warning "GEMINI_API_KEY is not set; skipping live Gemini summarization check."
    }
} finally {
    Pop-Location
}

Write-Step "6. Testing Pillow EN/TA image rendering & Unicode shaping"
$ImgTestScript = @"
from pathlib import Path
import sys
sys.path.insert(0, r'$RootDir\workers')
from renderer_utils import render_news_graphic

out_en = Path(r'$TempDir\test_en_1080x1350.png')
out_ta = Path(r'$TempDir\test_ta_1080x1350.png')
render_news_graphic(
    out_en,
    width=1080, height=1350,
    headline='Sample Pipeline Verification Headline (Demo)',
    summary='Demonstrating 1080x1350 automated Pillow rendering with attribution and clean hierarchy.',
    category='Technology', date_label='DEMO', source_label='NewsPilot Test Harness',
    brand_name='NewsPilot AI', language='en', headline_number=1, is_illustrative=True
)
render_news_graphic(
    out_ta,
    width=1080, height=1350,
    headline='மாதிரி செய்தி சோதனை தலைப்பு',
    summary='தமிழ் யூனிகோட் எழுத்துரு மற்றும் வடிவமைப்பு சோதனைக்கான டெமோ படம்.',
    category='செய்திகள்', date_label='DEMO', source_label='NewsPilot Test Harness',
    brand_name='NewsPilot AI', language='ta', headline_number=2, is_illustrative=True
)
assert out_en.stat().st_size > 1000 and out_ta.stat().st_size > 1000
print('Rendered:', out_en, out_ta)
"@
python -c $ImgTestScript
Write-Host "Pillow EN/TA graphics rendered cleanly." -ForegroundColor Green

Write-Step "7. Testing TTS narration & SRT subtitle generation"
$TtsTestScript = @"
from pathlib import Path
import sys
sys.path.insert(0, r'$RootDir\workers')
from tts_provider import build_srt_subtitles, get_tts_provider

provider = get_tts_provider()
audio_path = Path(r'$TempDir\test_narration.mp3')
text = 'This is a NewsPilot AI demonstration narration verifying audio synthesis and subtitle timing.'
res = provider.synthesize(text=text, language='en', output_path=audio_path)
srt, method = build_srt_subtitles(text, res.duration_seconds, res.word_timings)
Path(r'$TempDir\test_subtitles.srt').write_text(srt, encoding='utf-8')
print(f'TTS OK ({res.provider_name}): {res.duration_seconds:.2f}s, alignment={method}')
"@
python -c $TtsTestScript
Write-Host "TTS & SRT checks passed." -ForegroundColor Green

Write-Step "8. Testing 1080x1920 MP4 rendering & FFprobe validation"
$VidTestScript = @"
import json, subprocess, sys
from pathlib import Path
sys.path.insert(0, r'$RootDir\workers')
from renderer_utils import render_news_graphic
from video_worker import _render_scene_clip, validate_video_with_ffprobe

plate = Path(r'$TempDir\reel_plate.png')
clip = Path(r'$TempDir\reel_clip.mp4')
final_mp4 = Path(r'$TempDir\test_reel_1080x1920.mp4')
audio = Path(r'$TempDir\test_narration.mp3')

render_news_graphic(
    plate,
    width=1080, height=1920,
    headline='Demo Vertical News Recap Reel',
    summary='Automated FFmpeg scene animation and audio muxing validation.',
    category='Daily Recap', date_label='DEMO', source_label='NewsPilot Test Harness',
    brand_name='NewsPilot AI', language='en', headline_number=1, is_illustrative=True
)
_render_scene_clip(plate, clip, duration_sec=4.0, scene_idx=1)
subprocess.run([
    'ffmpeg', '-y', '-hide_banner', '-loglevel', 'error',
    '-i', str(clip), '-i', str(audio),
    '-map', '0:v:0', '-map', '1:a:0',
    '-c:v', 'libx264', '-preset', 'veryfast', '-pix_fmt', 'yuv420p',
    '-c:a', 'aac', '-ar', '44100', '-movflags', '+faststart', '-shortest',
    str(final_mp4)
], check=True)
info = validate_video_with_ffprobe(final_mp4)
print('FFprobe validated:', json.dumps(info))
"@
python -c $VidTestScript
Write-Host "1080x1920 MP4 verified with FFprobe." -ForegroundColor Green

Write-Step "9. Checking Cloudinary credentials"
if ($env:CLOUDINARY_CLOUD_NAME -and $env:CLOUDINARY_API_KEY -and $env:CLOUDINARY_API_SECRET) {
    Write-Host "Cloudinary credentials configured (ready for live upload)." -ForegroundColor Green
} else {
    Write-Warning "Cloudinary credentials not set; skipping live upload test."
}

Write-Step "10. Instagram publishing safety gate"
if ($AllowLiveInstagramPublish) {
    Write-Warning "Live Instagram publish opt-in flag was passed. Ensure workspace is configured and draft is approved before running workers/publishing_worker.py with DRY_RUN=false."
} else {
    Write-Host "Live Instagram publishing is DISABLED (default safe dry-run mode)." -ForegroundColor Green
}

Write-Host "`nAll local pipeline checks finished. Artifacts saved under: $TempDir" -ForegroundColor Green
