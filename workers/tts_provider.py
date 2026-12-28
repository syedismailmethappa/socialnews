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


TAMIL_FEMALE_EDGE_VOICE = "ta-IN-PallaviNeural"
TAMIL_MALE_EDGE_VOICE = "ta-IN-ValluvarNeural"

DEFAULT_EDGE_VOICES = {
    "en": "en-IN-NeerjaNeural",
    "ta": TAMIL_MALE_EDGE_VOICE,
    "hi": "hi-IN-SwaraNeural",
}

DEFAULT_GOOGLE_VOICES = {
    "en": ("en-IN", "en-IN-Wavenet-D"),
    "ta": ("ta-IN", "ta-IN-Wavenet-B"),
    "hi": ("hi-IN", "hi-IN-Wavenet-D"),
}


def resolve_edge_voice_for_language(language: str, voice_id: str | None = None) -> str:
    """Resolve an Edge TTS voice strictly matching the requested language (never fall back to English for Tamil)."""
    lang = (language or "en").strip().lower()
    requested = str(voice_id or "").strip()
    if lang == "ta":
        if requested:
            if not requested.lower().startswith(("ta-", "ta_")):
                raise TTSProviderError(
                    f"Refusing non-Tamil Edge TTS voice '{requested}' for Tamil Reel narration."
                )
            return requested
        return DEFAULT_EDGE_VOICES["ta"]
    return requested or DEFAULT_EDGE_VOICES.get(lang, DEFAULT_EDGE_VOICES["en"])


def resolve_google_voice_for_language(language: str, voice_id: str | None = None) -> tuple[str, str]:
    """Resolve a Google Cloud TTS (language_code, voice_name) pair without English fallback for Tamil."""
    lang = (language or "en").strip().lower()
    lang_code, default_name = DEFAULT_GOOGLE_VOICES.get(lang, DEFAULT_GOOGLE_VOICES["en"])
    requested = str(voice_id or "").strip()
    if lang == "ta":
        if requested:
            if not requested.lower().startswith(("ta-", "ta_")):
                raise TTSProviderError(
                    f"Refusing non-Tamil Google TTS voice '{requested}' for Tamil Reel narration."
                )
            return ("ta-IN", requested)
        return ("ta-IN", default_name)
    return (lang_code, requested or default_name)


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
    start_offset_seconds: float = 0.0,
) -> tuple[str, str]:
    """
    Generate synchronized SRT subtitles.
    Uses real WordBoundary timestamps when provided; otherwise uses a clearly labeled
    proportional character-weighted alignment method across total FFprobe duration.
    """
    offset = max(0.0, float(start_offset_seconds or 0.0))
    cues: list[tuple[float, float, str]] = []
    if word_timings:
        method = "word_boundary"
        for i in range(0, len(word_timings), words_per_cue):
            chunk = word_timings[i:i + words_per_cue]
            start = chunk[0].start_sec
            end = max(chunk[-1].end_sec, start + 0.4)
            cues.append((start + offset, end + offset, " ".join(w.text for w in chunk)))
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
            cues.append((cursor + offset, end + offset, chunk_text))
            cursor = end

    srt_lines = []
    for idx, (start, end, line) in enumerate(cues, start=1):
        srt_lines.append(f"{idx}\n{format_srt_timestamp(start)} --> {format_srt_timestamp(end)}\n{line}\n")
    return "\n".join(srt_lines), method


def format_ass_timestamp(seconds: float) -> str:
    cs_total = max(0, int(round(seconds * 100)))
    hours, rem = divmod(cs_total, 360_000)
    minutes, rem = divmod(rem, 6_000)
    secs, cs = divmod(rem, 100)
    return f"{hours}:{minutes:02d}:{secs:02d}.{cs:02d}"


def _escape_ass_text(raw: str) -> str:
    return (
        (raw or "")
        .replace("\\", "")
        .replace("{", "(")
        .replace("}", ")")
        .replace("\r", " ")
        .replace("\n", " ")
        .strip()
    )


def _split_two_lines(words: list[str], max_chars_per_line: int) -> str:
    """Wrap a short subtitle phrase cleanly into at most 2 balanced lines using ASS \\N."""
    if not words:
        return ""
    joined = " ".join(words)
    if len(joined) <= max_chars_per_line or len(words) <= 1:
        return joined
    best_split = 1
    best_diff = 10_000
    for i in range(1, len(words)):
        left = " ".join(words[:i])
        right = " ".join(words[i:])
        diff = abs(len(left) - len(right))
        if len(left) <= max_chars_per_line + 4 and len(right) <= max_chars_per_line + 4 and diff < best_diff:
            best_diff = diff
            best_split = i
    if best_diff == 10_000:
        best_split = max(1, len(words) // 2)
    return " ".join(words[:best_split]) + r"\N" + " ".join(words[best_split:])


def _hex_to_ass_rgba(hex_color: str, alpha_byte: int = 0) -> str:
    cleaned = (hex_color or "").strip().lstrip("#")
    if len(cleaned) == 3:
        cleaned = "".join(c * 2 for c in cleaned)
    if len(cleaned) != 6:
        r, g, b = (11, 25, 51)
    else:
        try:
            r, g, b = int(cleaned[0:2], 16), int(cleaned[2:4], 16), int(cleaned[4:6], 16)
        except ValueError:
            r, g, b = (11, 25, 51)
    a = max(0, min(255, int(alpha_byte)))
    return f"&H{a:02X}{b:02X}{g:02X}{r:02X}"


def _hex_to_ass_inline(hex_color: str) -> str:
    cleaned = (hex_color or "").strip().lstrip("#")
    if len(cleaned) == 3:
        cleaned = "".join(c * 2 for c in cleaned)
    if len(cleaned) != 6:
        r, g, b = (59, 130, 246)
    else:
        try:
            r, g, b = int(cleaned[0:2], 16), int(cleaned[2:4], 16), int(cleaned[4:6], 16)
        except ValueError:
            r, g, b = (59, 130, 246)
    return f"&H{b:02X}{g:02X}{r:02X}&"


def build_ass_subtitles(
    text: str,
    duration_seconds: float,
    *,
    language: str = "en",
    word_timings: list[WordTiming] | None = None,
    font_size: int = 46,
    margin_v: int = 430,
    accent_color: str = "#3B82F6",
    bg_color: str = "#060D1B",
    bg_alpha_byte: int = 90,
    highlight_active_word: bool = True,
    max_end_seconds: float | None = None,
    start_offset_seconds: float = 0.0,
) -> tuple[str, str]:
    """
    Generate pixel-exact ASS v4+ subtitles rendered on PlayRes 1080x1920.
    Guarantees:
      - Dedicated lower-middle safe zone (never overlaps headline, branding, or IG UI)
      - Max 2 balanced lines per cue
      - Short phrase chunks matched to English / Tamil / Hindi widths
      - Dark semi-transparent box behind white text (BorderStyle=3)
      - Real WordBoundary active-word highlight in brand accent color when available
      - Hard cutoff at end timestamp so closing frame remains clean and readable
    """
    lang = (language or "en").lower()
    font_name = {
        "ta": "Noto Sans Tamil",
        "hi": "Noto Sans Devanagari",
        "en": "Noto Sans",
    }.get(lang, "Noto Sans")

    offset = max(0.0, float(start_offset_seconds or 0.0))
    # Conservative character/word caps prevent overflow on 852px safe subtitle width
    words_per_cue = 6 if lang in ("ta", "hi") else 8
    max_chars_line = 22 if lang in ("ta", "hi") else 30
    cutoff = float(max_end_seconds if max_end_seconds is not None else duration_seconds)
    cutoff = max(0.5, min(cutoff, float(duration_seconds) + 0.05))

    safe_font_size = max(38, min(54, int(font_size)))
    safe_margin_v = max(330, min(620, int(margin_v)))
    accent_tag = _hex_to_ass_inline(accent_color)
    white_tag = "&HFFFFFF&"
    box_color = _hex_to_ass_rgba(bg_color, alpha_byte=max(40, min(140, int(bg_alpha_byte))))

    header = (
        "[Script Info]\n"
        "ScriptType: v4.00+\n"
        "PlayResX: 1080\n"
        "PlayResY: 1920\n"
        "WrapStyle: 2\n"
        "ScaledBorderAndShadow: yes\n"
        "YCbCr Matrix: TV.709\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: BroadcastSub,{font_name},{safe_font_size},&H00FFFFFF,{_hex_to_ass_rgba(accent_color, 0)},"
        f"{box_color},{box_color},-1,0,0,0,100,100,0,0,3,14,0,2,84,144,{safe_margin_v},1\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )

    events: list[str] = []
    if word_timings:
        method = "word_boundary_ass"
        # Group into crisp short phrases strictly respecting punctuation and max word count
        phrases: list[list[WordTiming]] = []
        current: list[WordTiming] = []
        for wt in word_timings:
            clean_w = _escape_ass_text(wt.text)
            if not clean_w:
                continue
            current.append(WordTiming(text=clean_w, start_sec=wt.start_sec, end_sec=max(wt.end_sec, wt.start_sec + 0.08)))
            ends_sentence = clean_w.endswith((".", "!", "?", "।", ",", ";"))
            char_len = sum(len(x.text) + 1 for x in current)
            if len(current) >= words_per_cue or char_len >= (max_chars_line * 2 - 4) or (ends_sentence and len(current) >= 3):
                phrases.append(current)
                current = []
        if current:
            phrases.append(current)

        for phrase in phrases:
            p_start = phrase[0].start_sec
            if p_start >= cutoff:
                break
            p_end = min(cutoff, max(phrase[-1].end_sec, p_start + 0.5))
            if highlight_active_word and len(phrase) <= 10:
                # Word-synced active highlight: highlight the currently spoken word in brand accent
                for idx, wt in enumerate(phrase):
                    ev_start = max(p_start, wt.start_sec)
                    ev_end = phrase[idx + 1].start_sec if idx + 1 < len(phrase) else p_end
                    ev_end = min(cutoff, max(ev_end, ev_start + 0.08))
                    if ev_start >= cutoff:
                        break
                    styled_words: list[str] = []
                    for j, token in enumerate(phrase):
                        if j == idx:
                            styled_words.append(rf"{{\c{accent_tag}}}{token.text}{{\c{white_tag}}}")
                        else:
                            styled_words.append(token.text)
                    # Determine line break using plain character lengths so ASS tags never bias wrapping
                    plain_words = [t.text for t in phrase]
                    split_line = _split_two_lines(plain_words, max_chars_line)
                    if r"\N" in split_line:
                        left_count = len(split_line.split(r"\N")[0].split())
                        text_line = " ".join(styled_words[:left_count]) + r"\N" + " ".join(styled_words[left_count:])
                    else:
                        text_line = " ".join(styled_words)
                    events.append(
                        f"Dialogue: 0,{format_ass_timestamp(ev_start + offset)},{format_ass_timestamp(ev_end + offset)},BroadcastSub,,0,0,0,,{text_line}"
                    )
            else:
                text_line = _split_two_lines([t.text for t in phrase], max_chars_line)
                events.append(
                    f"Dialogue: 0,{format_ass_timestamp(p_start + offset)},{format_ass_timestamp(p_end + offset)},BroadcastSub,,0,0,0,,{text_line}"
                )
    else:
        method = "proportional_estimate_ass"
        words = [_escape_ass_text(w) for w in text.split() if _escape_ass_text(w)]
        if not words:
            return header, method
        phrases_plain: list[list[str]] = []
        for i in range(0, len(words), words_per_cue):
            phrases_plain.append(words[i:i + words_per_cue])
        total_chars = max(1, sum(len(" ".join(p)) for p in phrases_plain))
        cursor = 0.0
        for p in phrases_plain:
            if cursor >= cutoff:
                break
            chunk_str = " ".join(p)
            share = (len(chunk_str) / total_chars) * cutoff
            end = min(cutoff, cursor + max(0.9, share))
            line = _split_two_lines(p, max_chars_line)
            events.append(
                f"Dialogue: 0,{format_ass_timestamp(cursor + offset)},{format_ass_timestamp(end + offset)},BroadcastSub,,0,0,0,,{line}"
            )
            cursor = end

    return header + "\n".join(events) + "\n", method


def validate_ass_subtitles(ass_text: str, *, max_lines: int = 2) -> dict[str, Any]:
    """Validate ASS subtitle cues respect the strict max-lines-per-cue safeguard."""
    cue_count = 0
    max_lines_seen = 0
    over_limit_cues = 0
    for line in (ass_text or "").splitlines():
        if not line.startswith("Dialogue:"):
            continue
        cue_count += 1
        parts = line.split(",", 9)
        if len(parts) < 10:
            continue
        body = parts[9]
        line_count = body.count(r"\N") + 1
        if line_count > max_lines_seen:
            max_lines_seen = line_count
        if line_count > max_lines:
            over_limit_cues += 1
    return {
        "cue_count": cue_count,
        "max_lines_seen": max_lines_seen,
        "over_limit_cues": over_limit_cues,
        "valid": over_limit_cues == 0,
    }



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

        selected_voice = resolve_edge_voice_for_language(language, voice_id)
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
            lang_code, selected_name = resolve_google_voice_for_language(language, voice_id)
            voice = texttospeech.VoiceSelectionParams(language_code=lang_code, name=selected_name)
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
        except TTSProviderError:
            raise
        except Exception as exc:
            raise TTSProviderError(f"Google Cloud TTS synthesis failed: {exc}") from exc

        duration = measure_audio_duration(output_path)
        return TTSResult(
            audio_path=output_path,
            duration_seconds=duration,
            word_timings=[],
            alignment_method="proportional_estimate",
            provider_name="google_cloud_tts",
            voice_id=selected_name,
        )


def get_tts_provider(provider_name: str | None = None) -> TTSProvider:
    selected = (provider_name or os.getenv("TTS_PROVIDER", "edge_tts")).strip().lower()
    if selected == "google_cloud_tts":
        return GoogleCloudTTSProvider()
    if selected == "edge_tts":
        return EdgeTTSProvider()
    raise TTSProviderError(f"Unsupported TTS_PROVIDER '{selected}'. Choose 'edge_tts' or 'google_cloud_tts'.")
