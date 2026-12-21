import { QwenIcon } from '../../components/Icons/ProviderIcons';
import { wholeUnitOf } from '../../lib/plan/wholeUnit';
import { identityWire } from '../../lib/language/wire';
import type { Provider } from '../../lib/provider/types';
import { Provider as ProviderId } from '../../types/Provider';
import { ASR_MODEL, TTS_MODEL, TRANSLATION_MODEL, checkBailian, startBailian, type BailianKey } from './session';
import { MANDARIN, CANTONESE, ENGLISH, DEFAULT_MEETING_PAIR } from './meetingDefaults';
import { BailianVoiceOptions, BailianVoiceSummary } from './BailianVoiceSettings';
import { BAILIAN_VOICE_DEFAULTS, bailianVoice, type BailianVoiceSettings } from './voices';
import { SP } from '../../lib/lineup/types';
import { allCustom } from './custom';

type Config = { target: string; voice: string };
const mandarin = { value: MANDARIN };
const remoteLanguages = [{ value: CANTONESE }, { value: ENGLISH }];

export const bailianProvider: Provider<BailianVoiceSettings, BailianKey, Config> & { id: ProviderId.BAILIAN } = {
  id: ProviderId.BAILIAN,
  kind: 'own-key',
  platforms: ['extension'],
  icon: QwenIcon,
  guideUrl: 'https://help.aliyun.com/zh/model-studio/get-api-key',
  settings: { key: 'bailian', defaults: BAILIAN_VOICE_DEFAULTS },
  Settings: BailianVoiceOptions,
  settingsStages: [SP],
  VoiceSummary: BailianVoiceSummary,
  credentials: {
    keys: ['apiKey'],
    fields: () => allCustom() ? [] : [{ key: 'apiKey', labelKey: 'setup.credentials.apiKey', secret: true }],
    read: ({ apiKey }) => apiKey?.trim() || allCustom()
      ? { apiKey: apiKey?.trim() ?? '' }
      : { missing: 'Enter your Alibaba Cloud Model Studio API key.' },
  },
  check: ({ apiKey }, _settings, { signal }) => checkBailian(apiKey, signal),
  checkReads: [],
  languages: {
    sources: () => [mandarin, ...remoteLanguages],
    targets: (source) => source === MANDARIN ? remoteLanguages : [mandarin],
    initial: () => DEFAULT_MEETING_PAIR,
    wire: identityWire(),
  },
  units: [wholeUnitOf<BailianVoiceSettings, BailianKey, Config>({
    speech: 'optional',
    textInput: () => false,
    boundaries: () => 'provider',
    turns: () => ['auto'],
    build: ({ direction: { target } }, settings) => ({ target, voice: bailianVoice(settings, target) }),
    describe: () => ({ asrModel: ASR_MODEL, translationModel: TRANSLATION_MODEL, ttsModel: TTS_MODEL }),
    start: startBailian,
  })],
};
