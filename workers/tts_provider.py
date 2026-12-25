"""
Configurable Text-to-Speech provider interface for NewsPilot AI workers.
Supports:
  - EdgeTTSProvider (development/testing only — captures real WordBoundary timings)
  - GoogleCloudTTSProvider (optional licensed production provider)
Measures actual audio duration with FFprobe and builds synchronized SRT subtitles.
Never silently returns empty audio when narration is required.
"""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class WordTiming:
    text: str
    start_sec: float
    end_sec: float


@dataclass
class TTSResult:
    audio_path: Path
    duration_seconds: float
    word_timings: list[WordTiming] = field(default_factory=list)
    alignment_method: str = "word_boundary"  # "word_boundary" | "proportional_estimate"
    provider_name: str = ""
    voice_id: str = ""


class TTSProviderError(RuntimeError):
    """Raised when audio synthesis or FFprobe duration measurement fails."""


DEFAULT_EDGE_VOICES = {
    "en": "en-IN-NeerjaNeural",
    "ta": "ta-IN-PallaviNeural",
    "hi": "hi-IN-SwaraNeural",
}

DEFAULT_GOOGLE_VOICES = {
    "en": ("en-IN", "en-IN-Wavenet-D"),
    "ta": ("ta-IN", "ta-IN-Wavenet-A"),
    "hi": ("hi-IN", "hi-IN-Wavenet-D"),
}


def measure_audio_duration(audio_path: Path) -> float:
    """Measure real audio duration via FFprobe (safe subprocess execution)."""
    if not audio_path.exists() or audio_path.stat().st_size == 0:
        raise TTSProviderError(f"Generated audio file is missing or empty: {audio_path}")
    cmd = [
        "ffprobe",
        "-v", "error",
        "-print_format", "json",
        "-show_format",
        str(audio_path),
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, check=True, shell=False)
        data = json.loads(res.stdout)
        duration = float(data.get("format", {}).get("duration", 0.0))
        if duration <= 0.0:
            raise TTSProviderError("FFprobe reported zero audio duration.")
        return duration
    except Exception as exc:
        raise TTSProviderError(f"Failed to measure audio duration with FFprobe: {exc}") from exc


def format_srt_timestamp(seconds: float) -> str:
    ms_total = max(0, int(round(seconds * 1000)))
    hours, rem = divmod(ms_total, 3600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"


def build_srt_subtitles(
    text: str,
    duration_seconds: float,
    word_timings: list[WordTiming] | None = None,
    words_per_cue: int = 8,
) -> tuple[str, str]:
    """
    Generate synchronized SRT subtitles.
    Uses real WordBoundary timestamps when provided; otherwise uses a clearly labeled
    proportional character-weighted alignment method across total FFprobe duration.
    """
    cues: list[tuple[float, float, str]] = []
    if word_timings:
        method = "word_boundary"
        for i in range(0, len(word_timings), words_per_cue):
            chunk = word_timings[i:i + words_per_cue]
            start = chunk[0].start_sec
            end = max(chunk[-1].end_sec, start + 0.4)
            cues.append((start, end, " ".join(w.text for w in chunk)))
    else:
        method = "proportional_estimate"
        words = [w for w in text.split() if w.strip()]
        if not words:
            return "", method
        chunks = [" ".join(words[i:i + words_per_cue]) for i in range(0, len(words), words_per_cue)]
        total_chars = max(1, sum(len(c) for c in chunks))
        cursor = 0.0
        for chunk_text in chunks:
            share = (len(chunk_text) / total_chars) * duration_seconds
            end = min(duration_seconds, cursor + max(0.8, share))
            cues.append((cursor, end, chunk_text))
            cursor = end

    srt_lines = []
    for idx, (start, end, line) in enumerate(cues, start=1):
        srt_lines.append(f"{idx}\n{format_srt_timestamp(start)} --> {format_srt_timestamp(end)}\n{line}\n")
    return "\n".join(srt_lines), method


class TTSProvider(ABC):
    @abstractmethod
    def synthesize(
        self,
        text: str,
        language: str,
        output_path: Path,
        voice_id: str | None = None,
        speed: float = 1.0,
        pitch: str = "+0Hz",
    ) -> TTSResult:
        """Generate narration audio file and return duration + optional word timings."""


class EdgeTTSProvider(TTSProvider):
    """Edge TTS provider strictly documented for permitted development/testing use."""

    def synthesize(
        self,
        text: str,
        language: str,
        output_path: Path,
        voice_id: str | None = None,
        speed: float = 1.0,
        pitch: str = "+0Hz",
    ) -> TTSResult:
        try:
            import edge_tts
        except ImportError as exc:
            raise TTSProviderError("edge-tts is not installed. Run pip install -r workers/requirements.txt.") from exc

        selected_voice = voice_id or DEFAULT_EDGE_VOICES.get(language, DEFAULT_EDGE_VOICES["en"])
        rate_pct = int(round((speed - 1.0) * 100))
        rate_str = f"{rate_pct:+d}%"

        async def _run() -> list[WordTiming]:
            communicate = edge_tts.Communicate(text=text, voice=selected_voice, rate=rate_str, pitch=pitch)
            timings: list[WordTiming] = []
            with open(output_path, "wb") as f:
                async for chunk in communicate.stream():
                    ctype = chunk.get("type")
                    if ctype == "audio":
                        f.write(chunk["data"])
                    elif ctype == "WordBoundary":
                        offset_sec = float(chunk.get("offset", 0)) / 10_000_000.0
                        dur_sec = float(chunk.get("duration", 0)) / 10_000_000.0
                        timings.append(WordTiming(text=str(chunk.get("text", "")), start_sec=offset_sec, end_sec=offset_sec + dur_sec))
            return timings

        try:
            timings = asyncio.run(_run())
        except Exception as exc:
            raise TTSProviderError(f"Edge TTS synthesis failed for voice '{selected_voice}': {exc}") from exc

        duration = measure_audio_duration(output_path)
        return TTSResult(
            audio_path=output_path,
            duration_seconds=duration,
            word_timings=timings,
            alignment_method="word_boundary" if timings else "proportional_estimate",
            provider_name="edge_tts",
            voice_id=selected_voice,
        )


class GoogleCloudTTSProvider(TTSProvider):
    """Optional licensed production TTS provider via Google Cloud Text-to-Speech API."""

    def synthesize(
        self,
        text: str,
        language: str,
        output_path: Path,
        voice_id: str | None = None,
        speed: float = 1.0,
        pitch: str = "+0Hz",
    ) -> TTSResult:
        creds_raw = os.getenv("GOOGLE_TTS_CREDENTIALS_JSON", "").strip()
        if not creds_raw:
            raise TTSProviderError("GOOGLE_TTS_CREDENTIALS_JSON is required for google_cloud_tts provider.")
        try:
            from google.cloud import texttospeech
            from google.oauth2 import service_account

            creds_info = json.loads(creds_raw)
            credentials = service_account.Credentials.from_service_account_info(creds_info)
            client = texttospeech.TextToSpeechClient(credentials=credentials)
            lang_code, default_name = DEFAULT_GOOGLE_VOICES.get(language, DEFAULT_GOOGLE_VOICES["en"])
            voice = texttospeech.VoiceSelectionParams(language_code=lang_code, name=voice_id or default_name)
            audio_config = texttospeech.AudioConfig(
                audio_encoding=texttospeech.AudioEncoding.MP3,
                speaking_rate=max(0.25, min(2.0, speed)),
            )
            response = client.synthesize_speech(
                input=texttospeech.SynthesisInput(text=text),
                voice=voice,
                audio_config=audio_config,
            )
            output_path.write_bytes(response.audio_content)
        except Exception as exc:
            raise TTSProviderError(f"Google Cloud TTS synthesis failed: {exc}") from exc

        duration = measure_audio_duration(output_path)
        return TTSResult(
            audio_path=output_path,
            duration_seconds=duration,
            word_timings=[],
            alignment_method="proportional_estimate",
            provider_name="google_cloud_tts",
            voice_id=voice_id or default_name,
        )


def get_tts_provider(provider_name: str | None = None) -> TTSProvider:
    selected = (provider_name or os.getenv("TTS_PROVIDER", "edge_tts")).strip().lower()
    if selected == "google_cloud_tts":
        return GoogleCloudTTSProvider()
    if selected == "edge_tts":
        return EdgeTTSProvider()
    raise TTSProviderError(f"Unsupported TTS_PROVIDER '{selected}'. Choose 'edge_tts' or 'google_cloud_tts'.")
