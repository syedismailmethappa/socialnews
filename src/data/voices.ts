import type { LanguageCode } from '../types';

export interface VoiceOption {
  id: string;
  name: string;
  provider: string;
  language: LanguageCode;
  voice_id: string;
  gender?: string;
}

export const DEFAULT_VOICE_OPTIONS: VoiceOption[] = [
  { id: 'edge-en-f', name: 'Neerja — English Female (Edge TTS)', provider: 'edge_tts', language: 'en', voice_id: 'en-IN-NeerjaNeural', gender: 'female' },
  { id: 'edge-en-m', name: 'Prabhat — English Male (Edge TTS)', provider: 'edge_tts', language: 'en', voice_id: 'en-IN-PrabhatNeural', gender: 'male' },
  { id: 'edge-ta-f', name: 'Pallavi — Tamil Female (Edge TTS)', provider: 'edge_tts', language: 'ta', voice_id: 'ta-IN-PallaviNeural', gender: 'female' },
  { id: 'edge-ta-m', name: 'Valluvar — Tamil Male (Edge TTS)', provider: 'edge_tts', language: 'ta', voice_id: 'ta-IN-ValluvarNeural', gender: 'male' },
  { id: 'edge-hi-f', name: 'Swara — Hindi Female (Edge TTS)', provider: 'edge_tts', language: 'hi', voice_id: 'hi-IN-SwaraNeural', gender: 'female' },
  { id: 'edge-hi-m', name: 'Madhur — Hindi Male (Edge TTS)', provider: 'edge_tts', language: 'hi', voice_id: 'hi-IN-MadhurNeural', gender: 'male' },
];

export const DEFAULT_VOICE_ID_BY_LANGUAGE: Record<LanguageCode, string> = {
  en: 'en-IN-NeerjaNeural',
  ta: 'ta-IN-PallaviNeural',
  hi: 'hi-IN-SwaraNeural',
};

/**
 * Pick the preferred voice option for a language:
 * 1. Workspace's persisted `defaultAutomationVoiceId` (when matching `language`)
 * 2. Language default voice ID
 * 3. First available voice for `language`, or first voice overall
 */
export function pickPreferredVoiceForLanguage(
  voices: VoiceOption[],
  language: LanguageCode,
  defaultAutomationVoiceId?: string
): VoiceOption | undefined {
  if (!voices.length) return undefined;
  const savedId = (defaultAutomationVoiceId || '').trim();
  if (savedId) {
    const savedMatch = voices.find((v) => v.voice_id === savedId && v.language === language);
    if (savedMatch) return savedMatch;
  }
  const fallbackVoiceId = DEFAULT_VOICE_ID_BY_LANGUAGE[language];
  if (fallbackVoiceId) {
    const fallbackMatch = voices.find((v) => v.voice_id === fallbackVoiceId && v.language === language);
    if (fallbackMatch) return fallbackMatch;
  }
  return voices.find((v) => v.language === language) ?? voices[0];
}

export function getVoiceLabelById(voices: VoiceOption[], voiceId?: string): string {
  const cleaned = (voiceId || '').trim();
  if (!cleaned) return 'Language default (Pallavi for Tamil)';
  const match = voices.find((v) => v.voice_id === cleaned) ?? DEFAULT_VOICE_OPTIONS.find((v) => v.voice_id === cleaned);
  return match ? `${match.name} (${match.voice_id})` : cleaned;
}
