import { useId } from 'react';
import { useTranslation } from 'react-i18next';
import { StagePart } from '../../components/providers/stageParts';
import { SP } from '../../lib/lineup/types';
import { useLanguageLabel } from '../../lib/language/useLanguageLabel';
import type { SettingsProps, VoiceSummaryProps } from '../../lib/provider/types';
import { MANDARIN, CANTONESE, ENGLISH, DEFAULT_MEETING_PAIR } from './meetingDefaults';
import { bailianVoice, voiceSetting, voicesFor, type BailianVoiceSettings } from './voices';

export function BailianVoiceOptions({ settings, update, disabled }: SettingsProps<BailianVoiceSettings>) {
  const { t } = useTranslation();
  const languageLabel = useLanguageLabel();
  const id = useId();
  const rows = [
    { key: 'incoming', title: t('settings.voiceIHear', 'Voice I hear'), language: MANDARIN },
    ...[CANTONESE, ENGLISH].map(language => ({ key: language, title: t('settings.voiceTheyHear', 'Voice they hear'), language })),
  ];

  return (
    <StagePart stages={SP}>
      <div className="settings-section voice-settings-section" id="voice-settings-section">
        <h2>{t('settings.voiceSettings', 'Voice settings')}</h2>
        <button type="button" disabled={disabled} onClick={() => chrome?.runtime.openOptionsPage()}>自定义模型、地址和 Key</button>
        <p className="setting-description">启用自定义配音时使用方案内的音色。改动后请重新打开侧边栏。</p>
        {rows.map(({ key, title, language }) => (
          <div className="setting-item" key={key}>
            <label className="setting-label" htmlFor={`${id}-${key}`}>{title} · {languageLabel(language)}</label>
            <select
              className="select-dropdown"
              id={`${id}-${key}`}
              value={bailianVoice(settings, language)}
              onChange={(event) => update({ [voiceSetting(language)]: event.target.value })}
              disabled={disabled}
            >
              {voicesFor(language).map(({ id: voice, gender }) => (
                <option value={voice} key={voice}>
                  {voice} · {gender === 'female' ? t('providers.bailian.voiceFemale', 'Female') : t('providers.bailian.voiceMale', 'Male')}
                </option>
              ))}
            </select>
          </div>
        ))}
        <p className="setting-description">{t('providers.bailian.voiceHint', 'Your voice choice takes effect the next time you start a session.')}</p>
      </div>
    </StagePart>
  );
}

export function BailianVoiceSummary({ settings, leg, pair = DEFAULT_MEETING_PAIR }: VoiceSummaryProps<BailianVoiceSettings>) {
  const language = leg === 'participant' ? pair.source : pair.target;
  return <>{bailianVoice(settings, language)}</>;
}
