import { afterEach, expect, it, vi } from 'vitest';
import { realClock } from '../../lib/contract/clock';
import { eventsFrom } from '../../lib/contract/events';
import { platformHeaderSocket } from '../../lib/contract/headerSocket';
import { startBailian } from './session';

vi.mock('../../lib/contract/headerSocket', () => ({ platformHeaderSocket: vi.fn() }));
afterEach(() => vi.unstubAllGlobals());

it.each([
  ['zh', 'Cherry', 'Chinese'],
  ['yue', 'Kiki', 'Chinese'],
  ['en', 'Jennifer', 'English'],
])('handles Mandarin input for target %s', async (target, voice, languageType) => {
  const incoming = target === 'zh';
  const socket = Object.assign(new EventTarget(), {
    readyState: WebSocket.OPEN, close: vi.fn(), bufferedAmount: 0,
    send: vi.fn((json: string) => {
      if (JSON.parse(json).type === 'session.update') receive({ type: 'session.updated' });
    }),
  });
  function receive(event: object) {
    socket.dispatchEvent(new MessageEvent('message', { data: JSON.stringify(event) }));
  }
  vi.mocked(platformHeaderSocket).mockResolvedValue(socket as unknown as WebSocket);
  const fetch = vi.fn()
    .mockImplementation((url: string) => url.endsWith('/chat/completions')
      ? Promise.resolve(Response.json({ choices: [{ message: { content: '你好' } }] }))
      : Promise.resolve(new Response('data: {"output":{"audio":{"data":"AQACAA=="},"finish_reason":"stop"}}\n')));
  vi.stubGlobal('fetch', fetch);
  const observe = vi.fn();
  const session = await startBailian({
    context: { direction: { source: incoming ? 'en' : 'zh', target }, speech: true, turns: 'auto' },
    config: { target, voice }, credentials: { apiKey: 'fixture' },
    clock: realClock, signal: new AbortController().signal,
  }, eventsFrom(observe));
  try {
    const update = JSON.parse(socket.send.mock.calls[0][0]);
    expect(update.session.sample_rate).toBe(16_000);
    expect(update.session.input_audio_transcription).toEqual(incoming ? {} : { language: 'zh' });
    session.appendAudio(Int16Array.of(1, 2, 4));
    expect(JSON.parse(socket.send.mock.calls[1][0])).toEqual({ type: 'input_audio_buffer.append', audio: 'AQADAA==' });

    receive({ type: 'conversation.item.input_audio_transcription.text', item_id: 'mandarin', language: 'yue', stash: '今' });
    const completed = 'conversation.item.input_audio_transcription.completed';
    receive({ type: completed, item_id: 'mandarin', language: 'zh', transcript: '今天天气很好' });
    expect(observe).toHaveBeenCalledWith(expect.objectContaining({
      kind: 'segmentText', payload: { ref: 1, text: '今天天气很好', language: 'zh' },
    }));
    if (!incoming) {
      await vi.waitFor(() => expect(observe.mock.calls.filter(([event]) => event.kind === 'audio')).toHaveLength(1));
      expect(fetch).toHaveBeenCalledTimes(2);
      expect(JSON.parse(fetch.mock.calls[0][1].body).messages[0].content).toContain(target === 'en' ? 'English' : 'Cantonese');
      expect(JSON.parse(fetch.mock.calls[1][1].body).input).toMatchObject({ voice, language_type: languageType });
      return;
    }
    await Promise.resolve();
    expect(fetch).not.toHaveBeenCalled();

    receive({ type: completed, item_id: 'cantonese', language: 'yue', transcript: '你好呀' });
    receive({ type: completed, item_id: 'english', language: 'en', transcript: 'Hello' });
    await vi.waitFor(() => expect(observe.mock.calls.filter(([event]) => event.kind === 'audio')).toHaveLength(2));
    expect(fetch.mock.calls.filter(([url]) => url.endsWith('/chat/completions'))).toHaveLength(2);
    expect(fetch.mock.calls.filter(([url]) => url.endsWith('/generation'))).toHaveLength(2);
  } finally {
    await session.stop();
  }
});
