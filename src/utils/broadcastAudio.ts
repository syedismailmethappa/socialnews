/**
 * Original 6-second TV newsroom broadcast intro sting synthesized via the Web Audio API.
 * Uses zero external or copyrighted audio files.
 */

export const INTRO_DURATION_SECONDS = 6.0;

let sharedCtx: AudioContext | null = null;
let activeMasterGain: GainNode | null = null;
let activeStopTimer: number | null = null;
const stateListeners = new Set<(playing: boolean) => void>();
let playing = false;

function notifyListeners(nextPlaying: boolean): void {
  playing = nextPlaying;
  for (const listener of stateListeners) {
    listener(nextPlaying);
  }
}

export function subscribeBroadcastIntroState(listener: (isPlaying: boolean) => void): () => void {
  stateListeners.add(listener);
  return () => {
    stateListeners.delete(listener);
  };
}

function getAudioContext(): AudioContext | null {
  if (typeof window === 'undefined') return null;
  const AudioCtx =
    window.AudioContext ||
    (window as typeof window & { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
  if (!AudioCtx) return null;
  if (!sharedCtx || sharedCtx.state === 'closed') {
    sharedCtx = new AudioCtx();
  }
  return sharedCtx;
}

/**
 * Call synchronously inside a user-gesture handler (e.g., Sign In submit) so
 * browsers permit playback immediately after the async login request resolves.
 */
export function unlockBroadcastAudio(): void {
  try {
    const ctx = getAudioContext();
    if (!ctx) return;
    if (ctx.state === 'suspended') {
      void ctx.resume();
    }
  } catch {
    // Ignore audio initialization restrictions cleanly.
  }
}

export function isBroadcastIntroPlaying(): boolean {
  return playing;
}

export function stopNewsBroadcastIntro(): void {
  if (activeStopTimer !== null) {
    window.clearTimeout(activeStopTimer);
    activeStopTimer = null;
  }
  if (activeMasterGain && sharedCtx) {
    try {
      const now = sharedCtx.currentTime;
      activeMasterGain.gain.cancelScheduledValues(now);
      activeMasterGain.gain.setValueAtTime(Math.max(activeMasterGain.gain.value, 0.0001), now);
      activeMasterGain.gain.exponentialRampToValueAtTime(0.0001, now + 0.12);
    } catch {
      // Ignore already-disconnected nodes.
    }
    activeMasterGain = null;
  }
  if (playing) {
    notifyListeners(false);
  }
}

function createStudioReverbBuffer(ctx: AudioContext, duration = 1.6, decay = 2.6): AudioBuffer {
  const length = Math.floor(ctx.sampleRate * duration);
  const impulse = ctx.createBuffer(2, length, ctx.sampleRate);
  for (let ch = 0; ch < 2; ch++) {
    const data = impulse.getChannelData(ch);
    for (let i = 0; i < length; i++) {
      const t = i / length;
      data[i] = (Math.random() * 2 - 1) * Math.pow(1 - t, decay);
    }
  }
  return impulse;
}

function createNoiseBuffer(ctx: AudioContext, duration = 0.25): AudioBuffer {
  const length = Math.floor(ctx.sampleRate * duration);
  const buffer = ctx.createBuffer(1, length, ctx.sampleRate);
  const data = buffer.getChannelData(0);
  for (let i = 0; i < length; i++) {
    data[i] = Math.random() * 2 - 1;
  }
  return buffer;
}

/**
 * Plays an original 6.0-second broadcast news intro stinger with:
 * - Opening timpani/sub-bass hit
 * - Crisp live-newsroom telemetry pulse ticks
 * - Rising orchestral-style synth swell
 * - Bold 4-note brassy news fanfare motif (D minor / bright fifths)
 * - Clean stereo hall tail ending right at 6.0s
 */
export function playNewsBroadcastIntro(): boolean {
  try {
    stopNewsBroadcastIntro();

    const ctx = getAudioContext();
    if (!ctx) return false;
    if (ctx.state === 'suspended') {
      void ctx.resume();
    }

    const start = ctx.currentTime + 0.03;
    const end = start + INTRO_DURATION_SECONDS;

    // Master bus with gentle compression for punchy broadcast loudness
    const compressor = ctx.createDynamicsCompressor();
    compressor.threshold.setValueAtTime(-16, start);
    compressor.knee.setValueAtTime(14, start);
    compressor.ratio.setValueAtTime(4, start);
    compressor.attack.setValueAtTime(0.005, start);
    compressor.release.setValueAtTime(0.18, start);

    const masterGain = ctx.createGain();
    masterGain.gain.setValueAtTime(0.001, start);
    masterGain.gain.linearRampToValueAtTime(0.68, start + 0.08);
    masterGain.gain.setValueAtTime(0.68, end - 1.15);
    masterGain.gain.exponentialRampToValueAtTime(0.0001, end);

    const reverb = ctx.createConvolver();
    reverb.buffer = createStudioReverbBuffer(ctx, 1.5, 2.8);
    const reverbWet = ctx.createGain();
    reverbWet.gain.setValueAtTime(0.24, start);

    compressor.connect(masterGain);
    compressor.connect(reverb);
    reverb.connect(reverbWet);
    reverbWet.connect(masterGain);
    masterGain.connect(ctx.destination);

    // 1. Opening sub-bass impact & timpani accents
    const hits = [
      { time: 0.0, freq: 73.42, gain: 0.72, dur: 0.9 },
      { time: 1.5, freq: 110.0, gain: 0.55, dur: 0.7 },
      { time: 2.75, freq: 98.0, gain: 0.52, dur: 0.65 },
      { time: 3.55, freq: 73.42, gain: 0.78, dur: 1.85 },
    ];
    for (const hit of hits) {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = 'triangle';
      osc.frequency.setValueAtTime(hit.freq * 1.45, start + hit.time);
      osc.frequency.exponentialRampToValueAtTime(hit.freq * 0.72, start + hit.time + 0.14);
      gain.gain.setValueAtTime(0.001, start + hit.time);
      gain.gain.linearRampToValueAtTime(hit.gain, start + hit.time + 0.012);
      gain.gain.exponentialRampToValueAtTime(0.0001, start + hit.time + hit.dur);
      osc.connect(gain);
      gain.connect(compressor);
      osc.start(start + hit.time);
      osc.stop(start + hit.time + hit.dur + 0.05);
    }

    // 2. Crisp newsroom ticker pulse (subtle broadcast bed 0.0s -> 4.8s)
    const noiseBuf = createNoiseBuffer(ctx, 0.06);
    const step = 0.125;
    for (let t = 0.125; t < 4.7; t += step) {
      const isAccent = Math.round(t / step) % 4 === 0;
      const src = ctx.createBufferSource();
      src.buffer = noiseBuf;
      const bp = ctx.createBiquadFilter();
      bp.type = 'bandpass';
      bp.frequency.setValueAtTime(isAccent ? 3800 : 2750, start + t);
      bp.Q.setValueAtTime(4.2, start + t);
      const tickGain = ctx.createGain();
      const level = (isAccent ? 0.11 : 0.05) * (t < 3.5 ? 1 : Math.max(0.15, (4.7 - t) / 1.2));
      tickGain.gain.setValueAtTime(level, start + t);
      tickGain.gain.exponentialRampToValueAtTime(0.0001, start + t + 0.038);
      src.connect(bp);
      bp.connect(tickGain);
      tickGain.connect(compressor);
      src.start(start + t);
      src.stop(start + t + 0.045);
    }

    // 3. Rising tension swell leading into the headline chord
    const riserNoise = ctx.createBufferSource();
    riserNoise.buffer = createNoiseBuffer(ctx, 1.5);
    const riserFilter = ctx.createBiquadFilter();
    riserFilter.type = 'bandpass';
    riserFilter.frequency.setValueAtTime(420, start + 0.15);
    riserFilter.frequency.exponentialRampToValueAtTime(3400, start + 1.48);
    riserFilter.Q.setValueAtTime(1.8, start + 0.15);
    const riserGain = ctx.createGain();
    riserGain.gain.setValueAtTime(0.001, start + 0.15);
    riserGain.gain.exponentialRampToValueAtTime(0.24, start + 1.46);
    riserGain.gain.exponentialRampToValueAtTime(0.0001, start + 1.62);
    riserNoise.connect(riserFilter);
    riserFilter.connect(riserGain);
    riserGain.connect(compressor);
    riserNoise.start(start + 0.15);
    riserNoise.stop(start + 1.65);

    // 4. Bold original brassy broadcast fanfare motif (D - A - G - A -> D5 power resolve)
    const playBrassNote = (freq: number, offset: number, dur: number, vol: number, detune = 0) => {
      const oscA = ctx.createOscillator();
      const oscB = ctx.createOscillator();
      const lp = ctx.createBiquadFilter();
      const env = ctx.createGain();

      oscA.type = 'sawtooth';
      oscB.type = 'sawtooth';
      oscA.frequency.setValueAtTime(freq, start + offset);
      oscB.frequency.setValueAtTime(freq, start + offset);
      oscA.detune.setValueAtTime(-6 + detune, start + offset);
      oscB.detune.setValueAtTime(6 + detune, start + offset);

      lp.type = 'lowpass';
      lp.frequency.setValueAtTime(freq * 2.2, start + offset);
      lp.frequency.exponentialRampToValueAtTime(Math.min(freq * 6.5, 4800), start + offset + 0.08);
      lp.frequency.exponentialRampToValueAtTime(freq * 2.4, start + offset + dur);
      lp.Q.setValueAtTime(1.2, start + offset);

      env.gain.setValueAtTime(0.0001, start + offset);
      env.gain.linearRampToValueAtTime(vol, start + offset + 0.035);
      env.gain.setValueAtTime(vol * 0.82, start + offset + dur * 0.65);
      env.gain.exponentialRampToValueAtTime(0.0001, start + offset + dur);

      oscA.connect(lp);
      oscB.connect(lp);
      lp.connect(env);
      env.connect(compressor);
      oscA.start(start + offset);
      oscB.start(start + offset);
      oscA.stop(start + offset + dur + 0.05);
      oscB.stop(start + offset + dur + 0.05);
    };

    // Rapid energetic news sting lead
    const motif = [
      { freq: 293.66, t: 0.25, d: 0.34, v: 0.14 }, // D4
      { freq: 440.0, t: 0.6, d: 0.32, v: 0.15 },  // A4
      { freq: 392.0, t: 0.94, d: 0.28, v: 0.15 },  // G4
      { freq: 440.0, t: 1.24, d: 0.26, v: 0.17 },  // A4
    ];
    for (const n of motif) {
      playBrassNote(n.freq, n.t, n.d, n.v);
    }

    // Power chord swell (1.5s -> 2.75s: A major/fifth broadcast lift)
    playBrassNote(146.83, 1.5, 1.2, 0.14); // D3
    playBrassNote(220.0, 1.5, 1.2, 0.14);  // A3
    playBrassNote(293.66, 1.5, 1.2, 0.15); // D4
    playBrassNote(440.0, 1.5, 1.2, 0.13);  // A4

    // Anticipation step (2.75s -> 3.55s: G / C energy lift)
    playBrassNote(196.0, 2.75, 0.78, 0.14); // G3
    playBrassNote(293.66, 2.75, 0.78, 0.14); // D4
    playBrassNote(392.0, 2.75, 0.78, 0.15); // G4
    playBrassNote(523.25, 2.75, 0.78, 0.12); // C5

    // Final iconic broadcast chord resolve (3.55s -> 5.95s: D power + bright octave)
    playBrassNote(146.83, 3.55, 2.38, 0.16); // D3
    playBrassNote(220.0, 3.55, 2.38, 0.14);  // A3
    playBrassNote(293.66, 3.55, 2.38, 0.16); // D4
    playBrassNote(440.0, 3.55, 2.38, 0.13);  // A4
    playBrassNote(587.33, 3.55, 2.35, 0.11); // D5

    // 5. Crisp broadcast chime accent on resolve (3.55s)
    const chime = ctx.createOscillator();
    const chimeGain = ctx.createGain();
    chime.type = 'sine';
    chime.frequency.setValueAtTime(1174.66, start + 3.55); // D6
    chimeGain.gain.setValueAtTime(0.001, start + 3.55);
    chimeGain.gain.linearRampToValueAtTime(0.11, start + 3.57);
    chimeGain.gain.exponentialRampToValueAtTime(0.0001, start + 5.75);
    chime.connect(chimeGain);
    chimeGain.connect(reverb);
    chimeGain.connect(compressor);
    chime.start(start + 3.55);
    chime.stop(start + 5.8);

    activeMasterGain = masterGain;
    notifyListeners(true);

    activeStopTimer = window.setTimeout(() => {
      activeMasterGain = null;
      activeStopTimer = null;
      notifyListeners(false);
    }, Math.ceil(INTRO_DURATION_SECONDS * 1000) + 120);

    return true;
  } catch {
    notifyListeners(false);
    return false;
  }
}
