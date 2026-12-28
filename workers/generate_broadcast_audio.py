"""
Deterministic procedural audio generator for IsmaNEWS broadcast Reels.

Generates 100% original, royalty-free, non-imitative broadcast sound design assets
using only the Python standard library (zero external samples or copyrighted music).

Run:
    python3 workers/generate_broadcast_audio.py

Outputs (44.1 kHz, 16-bit PCM stereo WAV) into workers/assets/audio/:
  - opening_sting.wav     (2.00s) Energetic news opening pulse + logo reveal chime
  - headline_impact.wav   (0.55s) Crisp subtle impact for headline banner reveal
  - transition_whoosh.wav (0.35s) Smooth stereo-panned scene transition whoosh
  - news_bed_loop.wav     (12.0s) Seamless subtle newsroom pulse bed for 5-9% mix
  - closing_sting.wav     (2.00s) Warm resolving closing sting with smooth fade-out
"""
from __future__ import annotations

import math
import random
import struct
import wave
from pathlib import Path

SAMPLE_RATE = 44100
CHANNELS = 2
SAMPLE_WIDTH = 2  # 16-bit PCM
TWO_PI = 2.0 * math.pi

AUDIO_DIR = Path(__file__).resolve().parent / "assets" / "audio"


def _clamp(val: float, lo: float = -1.0, hi: float = 1.0) -> float:
    return lo if val < lo else (hi if val > hi else val)


def _normalize_stereo(
    left: list[float], right: list[float], target_peak: float = 0.85
) -> tuple[list[float], list[float]]:
    peak = 0.0
    for a, b in zip(left, right):
        aa = abs(a)
        bb = abs(b)
        if aa > peak:
            peak = aa
        if bb > peak:
            peak = bb
    if peak < 1e-6:
        return left, right
    gain = target_peak / peak
    return [x * gain for x in left], [x * gain for x in right]


def _write_wav(path: Path, left: list[float], right: list[float]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    frames = bytearray()
    for l_val, r_val in zip(left, right):
        li = int(round(_clamp(l_val) * 32767.0))
        ri = int(round(_clamp(r_val) * 32767.0))
        frames.extend(struct.pack("<hh", li, ri))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(CHANNELS)
        wf.setsampwidth(SAMPLE_WIDTH)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(bytes(frames))


def _env_ad(t: float, attack: float, decay: float) -> float:
    if t < 0.0:
        return 0.0
    if t < attack:
        return t / max(1e-5, attack)
    return math.exp(-(t - attack) / max(1e-5, decay))


def _soft_clip(x: float) -> float:
    return math.tanh(x)


def generate_opening_sting(duration: float = 2.0) -> tuple[list[float], list[float]]:
    """Original 2-second newsroom opening sting: crisp pulse + bright harmonic swell + resolve."""
    n = int(round(duration * SAMPLE_RATE))
    left = [0.0] * n
    right = [0.0] * n
    rng = random.Random(202601)

    # Original neutral newsroom motif: G3 -> D4 -> A4 -> D5 -> E5 (bright suspended modern tone)
    notes = [
        (0.00, 196.00, 0.36, 0.30, -0.15),
        (0.14, 293.66, 0.34, 0.34, 0.18),
        (0.28, 440.00, 0.32, 0.38, -0.22),
        (0.42, 587.33, 0.42, 0.55, 0.20),
        (0.56, 659.25, 0.32, 0.72, 0.0),
    ]
    # Sub-bass punch hits at 0.0s and 0.56s (logo lock)
    sub_hits = [0.0, 0.56]

    lp_noise = 0.0
    hp_prev = 0.0
    for i in range(n):
        t = i / SAMPLE_RATE
        l_acc = 0.0
        r_acc = 0.0

        # Rhythmic news pulse bed under the sting
        for hit_t in sub_hits:
            dt = t - hit_t
            if 0.0 <= dt < 0.7:
                freq = 58.0 + 72.0 * math.exp(-dt * 18.0)
                phase = TWO_PI * (58.0 * dt + (72.0 / 18.0) * (1.0 - math.exp(-dt * 18.0)))
                env = _env_ad(dt, 0.006, 0.19)
                sub = _soft_clip(math.sin(phase) * 1.25) * env * 0.58
                l_acc += sub
                r_acc += sub

        # Bright brass/marimba-like original chimes (FM-tinted sine + soft 2nd harmonic)
        for start, freq, amp, decay, pan in notes:
            dt = t - start
            if dt >= 0.0:
                env = _env_ad(dt, 0.008, decay)
                mod = math.sin(TWO_PI * freq * 2.0 * dt) * math.exp(-dt * 9.0) * 0.55
                tone = math.sin(TWO_PI * freq * dt + mod) + 0.28 * math.sin(TWO_PI * freq * 2.0 * dt)
                tone *= env * amp
                lg = math.sqrt(0.5 * (1.0 - pan))
                rg = math.sqrt(0.5 * (1.0 + pan))
                l_acc += tone * lg
                r_acc += tone * rg

        # Shimmering logo lock chord from 0.56s to end (D major 9 open voicing, airy and clean)
        dt_ch = t - 0.56
        if dt_ch >= 0.0:
            ch_env = _env_ad(dt_ch, 0.035, 0.62)
            chord_freqs = (146.83, 293.66, 440.00, 659.25)
            for idx, cf in enumerate(chord_freqs):
                detune = 1.0 + (idx - 1.5) * 0.0012
                w = (math.sin(TWO_PI * cf * detune * dt_ch) * 0.095) * ch_env
                if idx % 2 == 0:
                    l_acc += w * 1.1
                    r_acc += w * 0.85
                else:
                    l_acc += w * 0.85
                    r_acc += w * 1.1

        # Airy filtered sweep riser peaking right at 0.56s logo lock
        raw_n = rng.uniform(-1.0, 1.0)
        sweep_pos = min(1.0, t / 0.56) if t <= 0.56 else max(0.0, 1.0 - (t - 0.56) / 0.65)
        alpha = 0.04 + 0.28 * sweep_pos
        lp_noise = lp_noise + alpha * (raw_n - lp_noise)
        hp = lp_noise - hp_prev
        hp_prev = lp_noise * 0.92
        riser_env = (sweep_pos ** 1.6) * 0.28
        pan_r = 0.6 * math.sin(TWO_PI * 0.7 * t)
        l_acc += hp * riser_env * (1.0 - max(0.0, pan_r))
        r_acc += hp * riser_env * (1.0 + min(0.0, pan_r))

        # Clean tail fade-out over final 220ms
        tail = 1.0
        if t > duration - 0.22:
            tail = max(0.0, (duration - t) / 0.22)
        left[i] = _soft_clip(l_acc * tail)
        right[i] = _soft_clip(r_acc * tail)

    return _normalize_stereo(left, right, target_peak=0.84)


def generate_headline_impact(duration: float = 0.55) -> tuple[list[float], list[float]]:
    """Crisp, restrained broadcast impact hit for Scene 2 headline reveal."""
    n = int(round(duration * SAMPLE_RATE))
    left = [0.0] * n
    right = [0.0] * n
    rng = random.Random(202602)

    lp = 0.0
    for i in range(n):
        t = i / SAMPLE_RATE
        # Punchy low sine drop (135Hz -> 50Hz)
        phase = TWO_PI * (50.0 * t + (85.0 / 22.0) * (1.0 - math.exp(-t * 22.0)))
        sub = math.sin(phase) * _env_ad(t, 0.004, 0.14) * 0.85

        # Crisp short click/metallic ping
        ping = (
            math.sin(TWO_PI * 880.0 * t) * 0.22
            + math.sin(TWO_PI * 1318.5 * t) * 0.14
        ) * _env_ad(t, 0.002, 0.08)

        # Short filtered burst
        raw_n = rng.uniform(-1.0, 1.0)
        lp = lp + 0.22 * (raw_n - lp)
        burst = lp * _env_ad(t, 0.003, 0.05) * 0.30

        tail = max(0.0, (duration - t) / 0.08) if t > duration - 0.08 else 1.0
        left[i] = _soft_clip((sub + ping * 1.05 + burst * 0.9) * tail)
        right[i] = _soft_clip((sub + ping * 0.95 + burst * 1.1) * tail)

    return _normalize_stereo(left, right, target_peak=0.78)


def generate_transition_whoosh(duration: float = 0.35) -> tuple[list[float], list[float]]:
    """Smooth stereo-swept transition whoosh between main news scenes."""
    n = int(round(duration * SAMPLE_RATE))
    left = [0.0] * n
    right = [0.0] * n
    rng = random.Random(202603)

    lp = 0.0
    bp_prev = 0.0
    for i in range(n):
        t = i / SAMPLE_RATE
        u = t / duration
        # Smooth bell envelope peaking slightly before center
        env = math.sin(math.pi * (u ** 0.85)) ** 1.6
        raw_n = rng.uniform(-1.0, 1.0)
        cutoff_alpha = 0.05 + 0.30 * math.sin(math.pi * u)
        lp = lp + cutoff_alpha * (raw_n - lp)
        bp = lp - bp_prev * 0.86
        bp_prev = lp

        # Subtle airy sine glide
        glide = math.sin(TWO_PI * (180.0 * t + 260.0 * (t * t) / duration)) * 0.08 * env
        sig = bp * env * 0.9 + glide

        # Pan gently left -> right
        pan = -0.65 + 1.3 * u
        lg = math.sqrt(0.5 * (1.0 - pan))
        rg = math.sqrt(0.5 * (1.0 + pan))
        left[i] = sig * lg
        right[i] = sig * rg

    return _normalize_stereo(left, right, target_peak=0.55)


def generate_news_bed_loop(duration: float = 12.0) -> tuple[list[float], list[float]]:
    """
    Seamless 12-second modern digital newsroom background bed (120 BPM = 2 beats/sec).
    Warm low pulse + muted rhythmic marimba-synth tick designed to sit unobtrusively
    at 5-9% volume beneath Tamil voiceover with automatic sidechain ducking.
    """
    n = int(round(duration * SAMPLE_RATE))
    left = [0.0] * n
    right = [0.0] * n
    rng = random.Random(202604)

    # 120 BPM: quarter note = 0.5s, eighth note = 0.25s -> 24 beats, 48 eighths in 12s
    beat_sec = 0.5
    eighth_sec = 0.25
    # Subtle 4-chord progression cycling smoothly every 3.0s (4 chords = 12.0s exact loop)
    pad_chords = [
        (146.83, 220.00, 293.66),  # D5 open neutral
        (116.54, 174.61, 261.63),  # Bb maj feel
        (130.81, 196.00, 261.63),  # C5 open
        (146.83, 220.00, 261.63),  # Dsus/7 resolving back to D5
    ]
    arp_pattern = (293.66, 329.63, 440.00, 329.63, 293.66, 440.00, 392.00, 329.63)

    shaker_lp = 0.0
    for i in range(n):
        t = i / SAMPLE_RATE
        # Smooth cyclic chord index with gentle 0.35s crossfade at boundaries
        chord_pos = (t / 3.0) % 4.0
        c_idx = int(chord_pos)
        c_frac = chord_pos - c_idx
        next_idx = (c_idx + 1) % 4
        xfade = 0.0
        if c_frac > 0.88:
            xfade = (c_frac - 0.88) / 0.12

        pad_l = 0.0
        pad_r = 0.0
        for tone_idx, (f0, f1) in enumerate(zip(pad_chords[c_idx], pad_chords[next_idx])):
            # Keep phase continuous by blending amplitude envelopes cleanly
            w0 = math.sin(TWO_PI * f0 * t) * (1.0 - xfade)
            w1 = math.sin(TWO_PI * f1 * t) * xfade
            amp = 0.13 if tone_idx == 0 else 0.065
            val = (w0 + w1) * amp
            if tone_idx % 2 == 0:
                pad_l += val * 1.05
                pad_r += val * 0.90
            else:
                pad_l += val * 0.90
                pad_r += val * 1.05

        # Soft muted low pulse every beat (0.5s)
        bt = t % beat_sec
        beat_env = _env_ad(bt, 0.012, 0.13)
        pulse = math.sin(TWO_PI * 73.42 * bt) * beat_env * 0.24

        # Subtle muted electronic tick/pluck every eighth note (0.25s)
        et_idx = int(t / eighth_sec)
        et = t - et_idx * eighth_sec
        arp_freq = arp_pattern[et_idx % len(arp_pattern)]
        arp_env = _env_ad(et, 0.005, 0.085)
        arp_accent = 0.11 if (et_idx % 2 == 0) else 0.065
        arp_val = math.sin(TWO_PI * arp_freq * et) * arp_env * arp_accent
        arp_pan = -0.35 if (et_idx % 2 == 0) else 0.35
        arp_l = arp_val * math.sqrt(0.5 * (1.0 - arp_pan))
        arp_r = arp_val * math.sqrt(0.5 * (1.0 + arp_pan))

        # Very delicate soft off-beat shaker texture
        raw_n = rng.uniform(-1.0, 1.0)
        shaker_lp = shaker_lp + 0.35 * (raw_n - shaker_lp)
        sh_env = _env_ad(et, 0.002, 0.022) if (et_idx % 2 == 1) else 0.0
        shaker = (raw_n - shaker_lp) * sh_env * 0.05

        left[i] = _soft_clip(pad_l + pulse + arp_l + shaker * 0.9)
        right[i] = _soft_clip(pad_r + pulse + arp_r + shaker * 1.1)

    # Seamless loop crossfade over 0.25s tail -> start
    fade_samples = int(0.25 * SAMPLE_RATE)
    for j in range(fade_samples):
        w = j / fade_samples
        tail_idx = n - fade_samples + j
        left[j] = left[j] * w + left[tail_idx] * (1.0 - w)
        right[j] = right[j] * w + right[tail_idx] * (1.0 - w)

    return _normalize_stereo(left, right, target_peak=0.72)


def generate_closing_sting(duration: float = 2.0) -> tuple[list[float], list[float]]:
    """Warm, crisp original closing broadcast sting resolving cleanly to fade-out."""
    n = int(round(duration * SAMPLE_RATE))
    left = [0.0] * n
    right = [0.0] * n

    # Descending warm resolution: E5 -> D5 -> A4 -> D4 chord
    notes = [
        (0.00, 659.25, 0.28, 0.36, -0.20),
        (0.16, 587.33, 0.30, 0.42, 0.20),
        (0.32, 440.00, 0.32, 0.56, -0.10),
        (0.46, 293.66, 0.38, 0.85, 0.0),
    ]
    for i in range(n):
        t = i / SAMPLE_RATE
        l_acc = 0.0
        r_acc = 0.0

        # Subtle warm bass resolve at 0.46s
        dt_b = t - 0.46
        if dt_b >= 0.0:
            sub = math.sin(TWO_PI * 73.42 * dt_b) * _env_ad(dt_b, 0.015, 0.55) * 0.42
            l_acc += sub
            r_acc += sub

        for start, freq, amp, decay, pan in notes:
            dt = t - start
            if dt >= 0.0:
                env = _env_ad(dt, 0.010, decay)
                tone = math.sin(TWO_PI * freq * dt) + 0.20 * math.sin(TWO_PI * freq * 2.0 * dt)
                tone *= env * amp
                l_acc += tone * math.sqrt(0.5 * (1.0 - pan))
                r_acc += tone * math.sqrt(0.5 * (1.0 + pan))

        # Smooth airy pad shimmer resolving cleanly to silence
        dt_p = t - 0.32
        if dt_p >= 0.0:
            p_env = _env_ad(dt_p, 0.06, 0.72)
            p_l = (math.sin(TWO_PI * 146.83 * dt_p) + 0.5 * math.sin(TWO_PI * 440.0 * dt_p)) * p_env * 0.14
            p_r = (math.sin(TWO_PI * 146.83 * dt_p) + 0.5 * math.sin(TWO_PI * 293.66 * dt_p)) * p_env * 0.14
            l_acc += p_l
            r_acc += p_r

        tail = max(0.0, (duration - t) / 0.35) if t > duration - 0.35 else 1.0
        left[i] = _soft_clip(l_acc * tail)
        right[i] = _soft_clip(r_acc * tail)

    return _normalize_stereo(left, right, target_peak=0.78)


def generate_all(output_dir: Path = AUDIO_DIR) -> dict[str, Path]:
    generators = {
        "opening_sting.wav": generate_opening_sting,
        "headline_impact.wav": generate_headline_impact,
        "transition_whoosh.wav": generate_transition_whoosh,
        "news_bed_loop.wav": generate_news_bed_loop,
        "closing_sting.wav": generate_closing_sting,
    }
    outputs: dict[str, Path] = {}
    for filename, fn in generators.items():
        left, right = fn()
        out_path = output_dir / filename
        _write_wav(out_path, left, right)
        outputs[filename] = out_path
    return outputs


if __name__ == "__main__":
    written = generate_all()
    for name, path in written.items():
        size = path.stat().st_size
        print(f"Generated {name}: {path} ({size:,} bytes)")
