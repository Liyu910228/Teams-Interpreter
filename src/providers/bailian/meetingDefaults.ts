import { Provider } from '../../types/Provider';

export const MANDARIN = 'zh';
export const CANTONESE = 'yue';
export const ENGLISH = 'en';
export const DEFAULT_MEETING_PAIR = { source: MANDARIN, target: CANTONESE };

const SOURCE = 'settings.common.sourceLanguage';
const TARGET = 'settings.common.targetLanguage';
const PROVIDER = 'settings.common.provider';
const TWO_WAY = 'settings.bailian.twoWayCantoneseV2';

/** Replace the old receive-only preset once. Later manual changes take priority. */
export function legacyMeetingUpdate(values: Record<string, unknown>): Record<string, unknown> | null {
  if (values[PROVIDER] == null && values[TWO_WAY] !== true) return { [TWO_WAY]: true };
  if (values[PROVIDER] !== Provider.BAILIAN || values[TWO_WAY] === true) return null;
  return {
    [SOURCE]: MANDARIN,
    [TARGET]: CANTONESE,
    [TWO_WAY]: true,
    'audio.mode': 'both',
    'audio.isParticipantMuted': false,
    'audio.isMonitorMuted': true,
    'audio.otherSide': 'meeting',
    'audio.bothPopoverSeen': true,
    'audio.isRealVoicePassthroughEnabled': false,
    'settings.routing.meeting': true,
    'settings.routing.participantSpeech': true,
    'settings.common.textOnly': false,
    'settings.common.participantDisplayMode': 'both',
    'settings.common.subtitle.participantDisplayMode': 'both',
  };
}

/** Run before the full page reads the audio and provider stores. */
export function upgradeLegacyBailianMeeting(): Promise<void> {
  const extension = typeof chrome === 'undefined' ? undefined : chrome;
  const sync = extension?.runtime?.id ? extension.storage?.sync : undefined;
  if (!sync) return Promise.resolve();
  return new Promise((resolve, reject) => {
    const lastError = () => extension?.runtime.lastError?.message;
    sync.get([PROVIDER, TWO_WAY], (values: Record<string, unknown>) => {
      const readError = lastError();
      if (readError) { reject(new Error(readError)); return; }
      const patch = legacyMeetingUpdate(values);
      if (!patch) { resolve(); return; }
      sync.set(patch, () => {
        const writeError = lastError();
        if (writeError) reject(new Error(writeError));
        else resolve();
      });
    });
  });
}
