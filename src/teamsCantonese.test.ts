import { describe, expect, it } from 'vitest';
import { deriveContentScripts, deriveEnabledSites, PLATFORMS } from '../extension/platforms';
import manifest from '../extension/manifest.json';
import { initialDraft } from './components/SetupWizard/setupDraft';
import { reverseSupported, reversedPair } from './lib/provider/languages';
import { bailianProvider } from './providers/bailian/provider';
import { legacyMeetingUpdate } from './providers/bailian/meetingDefaults';
import { bailianVoice, voicesFor } from './providers/bailian/voices';
import { Provider } from './types/Provider';

describe('Teams Cantonese extension defaults', () => {
  it('starts on the Bailian two-way voice recipe', () => {
    expect(initialDraft()).toMatchObject({
      scenario: 'two-way-voice',
      providerPath: 'own-key',
      provider: Provider.BAILIAN,
      sourceLanguage: 'zh',
      targetLanguage: 'yue',
    });
  });

  it('routes the remote language back to Mandarin in either meeting pair', () => {
    const settings = bailianProvider.settings.defaults;
    expect(bailianProvider.languages.targets('zh', settings).map(({ value }) => value)).toEqual(['yue', 'en']);
    for (const remote of ['yue', 'en']) {
      const pair = { source: 'zh', target: remote };
      expect(reverseSupported(bailianProvider, settings, pair)).toBe(true);
      expect(reversedPair(bailianProvider, settings, pair)).toEqual({ source: remote, target: 'zh' });
    }
  });

  it('does not override a new installation choosing English on its first run', () => {
    const marker = legacyMeetingUpdate({});
    expect(marker).toEqual({ 'settings.bailian.twoWayCantoneseV2': true });
    expect(legacyMeetingUpdate({ ...marker, 'settings.common.provider': Provider.BAILIAN,
      'settings.common.targetLanguage': 'en' })).toBeNull();
  });

  it('remembers voices by target language and rejects incompatible stored IDs', () => {
    const picked = { mandarinVoice: 'Ethan', cantoneseVoice: 'Rocky', englishVoice: 'Jennifer' };
    expect(bailianVoice(picked, 'zh')).toBe('Ethan');
    expect(bailianVoice(picked, 'yue')).toBe('Rocky');
    expect(bailianVoice(picked, 'en')).toBe('Jennifer');
    expect(bailianVoice({ cantoneseVoice: 'Jennifer' }, 'yue')).toBe('Rocky');
    expect(bailianVoice(undefined, 'zh')).toBe('Ethan');
    for (const language of ['zh', 'yue', 'en']) {
      expect(new Set(voicesFor(language).map(({ gender }) => gender))).toEqual(new Set(['female', 'male']));
    }
  });

  it('upgrades the receive-only preset once without changing credentials or later choices', () => {
    const old = {
      'settings.common.provider': Provider.BAILIAN,
      'settings.common.sourceLanguage': 'yue',
      'settings.common.targetLanguage': 'en',
      'audio.mode': 'participant',
      'settings.bailian.receiveOnlyV1': true,
    };
    const upgrade = legacyMeetingUpdate(old);
    expect(upgrade).toMatchObject({
      'settings.common.sourceLanguage': 'zh',
      'audio.mode': 'both',
      'audio.isRealVoicePassthroughEnabled': false,
      'settings.routing.meeting': true,
      'settings.routing.participantSpeech': true,
      'settings.common.participantDisplayMode': 'both',
      'settings.common.subtitle.participantDisplayMode': 'both',
    });
    expect(upgrade).toHaveProperty(['settings.common.targetLanguage'], 'yue');
    expect(upgrade).not.toHaveProperty(['settings.bailian.apiKey']);
    expect(legacyMeetingUpdate({ ...old, ...upgrade })).toBeNull();
    expect(legacyMeetingUpdate({ ...old, ...upgrade, 'settings.common.targetLanguage': 'en', 'audio.mode': 'participant' })).toBeNull();
    expect(legacyMeetingUpdate({ ...old, 'settings.common.provider': Provider.OPENAI })).toBeNull();
  });

  it('injects only into the three supported Teams web hosts', () => {
    expect(PLATFORMS).toHaveLength(3);
    expect(deriveEnabledSites()).toEqual([
      'teams.live.com',
      'teams.microsoft.com',
      'teams.cloud.microsoft',
    ]);
    expect(deriveContentScripts()).toHaveLength(1);
    expect(deriveContentScripts()[0]?.matches).toEqual(PLATFORMS.map(({ matchPattern }) => matchPattern));
    expect(manifest.content_scripts).toEqual(deriveContentScripts());
    expect(manifest.host_permissions).toEqual([
      'https://cn-beijing.maas.qianwenaiapi.com/*',
      'wss://cn-beijing.maas.qianwenaiapi.com/*',
      ...PLATFORMS.map(({ matchPattern }) => matchPattern),
    ]);
    expect(manifest.content_security_policy.extension_pages).not.toMatch(/soniox|openai|bytedance|bing|googleapis/);
  });
});
