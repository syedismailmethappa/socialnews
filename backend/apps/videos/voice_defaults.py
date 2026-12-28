"""Shared voice presets and per-workspace default automation voice resolution."""
from __future__ import annotations

DEFAULT_EDGE_VOICE_PRESETS: list[dict[str, str]] = [
    {"name": "Neerja — English Female (Edge TTS)", "language": "en", "voice_id": "en-IN-NeerjaNeural", "gender": "female"},
    {"name": "Prabhat — English Male (Edge TTS)", "language": "en", "voice_id": "en-IN-PrabhatNeural", "gender": "male"},
    {"name": "Pallavi — Tamil Female (Edge TTS)", "language": "ta", "voice_id": "ta-IN-PallaviNeural", "gender": "female"},
    {"name": "Valluvar — Tamil Male (Edge TTS)", "language": "ta", "voice_id": "ta-IN-ValluvarNeural", "gender": "male"},
    {"name": "Swara — Hindi Female (Edge TTS)", "language": "hi", "voice_id": "hi-IN-SwaraNeural", "gender": "female"},
    {"name": "Madhur — Hindi Male (Edge TTS)", "language": "hi", "voice_id": "hi-IN-MadhurNeural", "gender": "male"},
]

ALLOWED_AUTOMATION_VOICES_BY_ID: dict[str, dict[str, str]] = {
    preset["voice_id"]: preset for preset in DEFAULT_EDGE_VOICE_PRESETS
}

DEFAULT_VOICE_IDS_BY_LANG: dict[str, str] = {
    "en": "en-IN-NeerjaNeural",
    "ta": "ta-IN-ValluvarNeural",
    "hi": "hi-IN-SwaraNeural",
}

ISMANEWS_DEFAULT_TAMIL_VOICE_ID = "ta-IN-ValluvarNeural"

ALLOWED_LANGUAGES: set[str] = {"en", "ta", "hi"}


def get_voice_preset_language(voice_id: str) -> str:
    """Return the language code for a built-in voice ID, or '' if unknown."""
    preset = ALLOWED_AUTOMATION_VOICES_BY_ID.get((voice_id or "").strip())
    return preset["language"] if preset else ""


def validate_workspace_automation_voice_id(workspace, voice_id: str) -> tuple[bool, str]:
    """
    Validate a requested workspace default automation voice ID.
    Accepts '' (reset to language default), any built-in Edge TTS preset ID,
    or a VoiceConfiguration belonging strictly to `workspace`.
    """
    cleaned = (voice_id or "").strip()
    if not cleaned:
        return True, ""
    if cleaned in ALLOWED_AUTOMATION_VOICES_BY_ID:
        return True, ""
    from apps.videos.models import VoiceConfiguration

    if VoiceConfiguration.objects.filter(workspace=workspace, voice_id=cleaned).exists():
        return True, ""
    return False, (
        f"Unsupported voice_id '{cleaned}'. Choose a configured workspace voice or one of: "
        f"{', '.join(ALLOWED_AUTOMATION_VOICES_BY_ID.keys())}."
    )


def ensure_workspace_default_voices(workspace) -> None:
    """Idempotently seed standard Edge TTS voice presets for a workspace."""
    from apps.videos.models import VoiceConfiguration

    existing_ids = set(
        VoiceConfiguration.objects.filter(workspace=workspace).values_list("voice_id", flat=True)
    )
    to_create = [
        VoiceConfiguration(
            workspace=workspace,
            name=preset["name"],
            provider="edge_tts",
            language=preset["language"],
            voice_id=preset["voice_id"],
            gender=preset["gender"],
            speed=1.0,
            pitch="+0Hz",
        )
        for preset in DEFAULT_EDGE_VOICE_PRESETS
        if preset["voice_id"] not in existing_ids
    ]
    if to_create:
        VoiceConfiguration.objects.bulk_create(to_create)


def resolve_workspace_default_voice_id(workspace, language: str = "ta") -> str:
    """
    Resolve the effective default voice_id for a workspace and language.
    Uses `workspace.default_automation_voice_id` when it matches the requested language;
    otherwise falls back to `DEFAULT_VOICE_IDS_BY_LANG`.
    """
    lang = (language or "ta").strip().lower()
    saved_voice_id = str(getattr(workspace, "default_automation_voice_id", "") or "").strip()
    if saved_voice_id:
        preset_lang = get_voice_preset_language(saved_voice_id)
        if preset_lang:
            if preset_lang == lang:
                return saved_voice_id
        else:
            from apps.videos.models import VoiceConfiguration

            custom_vc = VoiceConfiguration.objects.filter(
                workspace=workspace,
                voice_id=saved_voice_id,
            ).first()
            if custom_vc and (not lang or custom_vc.language == lang):
                return custom_vc.voice_id
    return DEFAULT_VOICE_IDS_BY_LANG.get(lang, "")


def pick_workspace_default_voice_config(workspace, language: str, *, ensure_seeded: bool = False):
    """
    Deterministically select the workspace's preferred VoiceConfiguration for a language,
    honoring `workspace.default_automation_voice_id` when applicable.
    """
    from apps.videos.models import VoiceConfiguration

    lang = (language or "en").strip().lower()
    if ensure_seeded:
        ensure_workspace_default_voices(workspace)

    preferred_id = resolve_workspace_default_voice_id(workspace, lang)
    if preferred_id:
        preferred = VoiceConfiguration.objects.filter(
            workspace=workspace, language=lang, voice_id=preferred_id
        ).first()
        if preferred:
            return preferred
        preset = ALLOWED_AUTOMATION_VOICES_BY_ID.get(preferred_id)
        if preset and preset["language"] == lang and ensure_seeded:
            created, _ = VoiceConfiguration.objects.get_or_create(
                workspace=workspace,
                voice_id=preset["voice_id"],
                defaults={
                    "name": preset["name"],
                    "provider": "edge_tts",
                    "language": preset["language"],
                    "gender": preset["gender"],
                    "speed": 1.0,
                    "pitch": "+0Hz",
                },
            )
            return created
    return (
        VoiceConfiguration.objects.filter(workspace=workspace, language=lang)
        .order_by("created_at", "name")
        .first()
    )
