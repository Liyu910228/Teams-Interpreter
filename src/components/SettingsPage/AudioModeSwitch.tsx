// src/components/SettingsPage/AudioModeSwitch.tsx
//
// The audio page's mode switch (owner, 2026-11-15): the drawing, the devices and which switches can be used all follow
// the mode, which was only chosen in the session's corner picker. The same three modes here, so how the sound goes in
// each can be seen at once. Like that picker, it switches only while no session runs.
import { useTranslation } from 'react-i18next';
import useAudioStore, { useMode, type AudioMode } from '../../stores/audioStore';
import { isExtension } from '../../utils/environment';

import { useProviderStore } from '../../stores/providerStore';
import { useRoutingStore } from '../../stores/routingStore';
import { useSetTextOnly } from '../../stores/settingsStore';
import { bailianProvider } from '../../providers/bailian/provider';
import { MANDARIN, CANTONESE, ENGLISH } from '../../providers/bailian/meetingDefaults';

function MeetingOutput({ locked }: { locked: boolean }) {
  const mode = useMode();
  const pair = useProviderStore(s => s.entries[bailianProvider.id]?.pair);
  const setTextOnly = useSetTextOnly();
  const translated = mode === 'both';
  function select(target: string) {
    if (locked || !pair) return;
    const audio = useAudioStore.getState();
    const send = target !== MANDARIN;
    if (send) {
      useProviderStore.getState().setPair(bailianProvider, { source: MANDARIN, target });
      setTextOnly(false);
      audio.setMonitorMuted(true);
      if (audio.isRealVoicePassthroughEnabled) audio.toggleRealVoicePassthrough();
    }
    useRoutingStore.getState().setMeeting(send);
    const next = send ? 'both' : 'participant';
    if (audio.mode !== next) audio.setMode(next);
  }
  return (
    <div className="settings-field">
      <label className="settings-field__label" htmlFor="meeting-output">我说普通话，对方听到</label>
      <select className="select-dropdown" id="meeting-output" disabled={locked || !pair}
        value={translated ? pair?.target : MANDARIN} onChange={e => select(e.target.value)}>
        <option value={MANDARIN}>普通话原声</option>
        <option value={CANTONESE}>粤语译音</option>
        <option value={ENGLISH}>英语译音</option>
      </select>
      <p className="setting-description">{translated
        ? '扩展选实体麦克风，Teams 网页版的麦克风选 Sokuji Virtual Microphone，开启「对方听到」。'
        : 'Teams 选实体麦克风。扩展只处理对方的语音。'}
        {locked && ' 停止声译后可更改。'}</p>
    </div>
  );
}

const MODES: readonly AudioMode[] = ['speaker', 'participant', 'both'];

export function AudioModeSwitch({ locked }: { locked: boolean }) {
  const { t } = useTranslation();
  const mode = useMode();
  if (isExtension()) return <MeetingOutput locked={locked} />;
  const label = (m: AudioMode) => (m === 'speaker' ? t('modePicker.modeYou', 'Me')
    : m === 'participant' ? t('modePicker.modeParticipants', 'Other') : t('modePicker.modeBoth', 'Both'));
  const help = (m: AudioMode) => (m === 'speaker' ? t('modePicker.descYou', 'Your speech → translated for others.')
    : m === 'participant' ? t('modePicker.descOthers', "Others' speech → translated for you.") : t('modePicker.descBoth', 'Both directions.'));
  const name = t('modePicker.groupLabel', 'Translation mode');
  return (
    <div className="settings-field audio-mode-switch">
      <span className="settings-field__label">{name}</span>
      <span className="settings-seg" role="group" aria-label={name}>
        {MODES.map((m) => (
          <button key={m} type="button" className={mode === m ? 'active' : undefined} aria-pressed={mode === m}
            title={help(m)} disabled={locked} onClick={() => { if (!locked && m !== mode) useAudioStore.getState().setMode(m); }}>
            {label(m)}
          </button>
        ))}
      </span>
      {locked && <span className="setting-description">{t('modePicker.switchDisabled', 'Mode is locked during a session.')}</span>}
    </div>
  );
}
