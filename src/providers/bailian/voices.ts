import { CANTONESE, ENGLISH } from './meetingDefaults';

interface Voice {
  id: string;
  gender: 'female' | 'male';
}

const sharedVoices: readonly Voice[] = [
  { id: 'Cherry', gender: 'female' },
  { id: 'Serena', gender: 'female' },
  { id: 'Maia', gender: 'female' },
  { id: 'Ethan', gender: 'male' },
  { id: 'Kai', gender: 'male' },
  { id: 'Neil', gender: 'male' },
];

const cantoneseVoices: readonly Voice[] = [
  { id: 'Kiki', gender: 'female' },
  { id: 'Rocky', gender: 'male' },
];

const englishVoices: readonly Voice[] = [
  ...sharedVoices,
  { id: 'Jennifer', gender: 'female' },
  { id: 'Aiden', gender: 'male' },
];

export const BAILIAN_VOICE_DEFAULTS = {
  mandarinVoice: 'Ethan',
  cantoneseVoice: 'Rocky',
  englishVoice: 'Cherry',
};

export type BailianVoiceSettings = typeof BAILIAN_VOICE_DEFAULTS;

export function voiceSetting(language: string): keyof BailianVoiceSettings {
  if (language === CANTONESE) return 'cantoneseVoice';
  if (language === ENGLISH) return 'englishVoice';
  return 'mandarinVoice';
}

export function voicesFor(language: string): readonly Voice[] {
  if (language === CANTONESE) return cantoneseVoices;
  if (language === ENGLISH) return englishVoices;
  return sharedVoices;
}

export function bailianVoice(settings: Partial<BailianVoiceSettings> | undefined, language: string): string {
  const field = voiceSetting(language);
  const selected = settings?.[field];
  return typeof selected === 'string' && voicesFor(language).some(({ id }) => id === selected)
    ? selected
    : BAILIAN_VOICE_DEFAULTS[field];
}
