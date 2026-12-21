import { SAMPLE_RATE, type Adapter, type Ref } from '../../lib/contract/adapter';
import { realClock, every, type Clock } from '../../lib/contract/clock';
import { platformHeaderSocket } from '../../lib/contract/headerSocket';
import { pcmToBase64 } from '../../lib/contract/pcm64';
import { Resampler } from '../../lib/contract/pcm16Resampler';
import { boundedFetch } from '../../lib/provider/boundedFetch';
import type { CheckResult } from '../../lib/provider/types';
import { MANDARIN, CANTONESE, ENGLISH } from './meetingDefaults';
import { activeProfile, requestModel, segmenter, wavForm, type Route } from './custom';

const API = 'https://cn-beijing.maas.qianwenaiapi.com';
const SOCKET = 'wss://cn-beijing.maas.qianwenaiapi.com/api-ws/v1/realtime';
export const ASR_MODEL = 'qwen3-asr-flash-realtime';
export const TRANSLATION_MODEL = 'qwen-flash';
export const TTS_MODEL = 'qwen3-tts-flash';
export interface BailianKey { apiKey: string }

interface AsrEvent {
  type?: string;
  item_id?: string;
  language?: string;
  text?: string;
  stash?: string;
  transcript?: string;
}

async function openAsr(apiKey: string, signal: AbortSignal, clock: Clock, outgoing = false) {
  const socket = await platformHeaderSocket(`${SOCKET}?model=${ASR_MODEL}`, {
    set: { Authorization: `Bearer ${apiKey}` },
    remove: ['Origin'],
  }, { signal, clock });
  try {
    await new Promise<void>((resolve, reject) => {
      const cancel = clock.setTimeout(() => done(new Error('Qwen speech recognition did not start within 10 seconds.')), 10_000);
      const abort = () => done(signal.reason ?? new Error('Cancelled'));
      const closed = () => done(new Error('Qwen speech recognition disconnected before starting.'));
      const message = ({ data }: MessageEvent<string>) => {
        let event: AsrEvent;
        try { event = JSON.parse(data); } catch { return; }
        if (event.type === 'session.updated') done();
        if (event.type === 'error') done(new Error('Qwen speech recognition rejected the session. Check the key and model permissions.'));
      };
      function done(error?: unknown) {
        cancel();
        signal.removeEventListener('abort', abort);
        socket.removeEventListener('close', closed);
        socket.removeEventListener('message', message);
        if (error) reject(error); else resolve();
      }
      signal.addEventListener('abort', abort, { once: true });
      socket.addEventListener('close', closed);
      socket.addEventListener('message', message);
      if (signal.aborted) { abort(); return; }
      try {
        socket.send(JSON.stringify({
          event_id: crypto.randomUUID(),
          type: 'session.update',
          session: {
            input_audio_format: 'pcm',
            sample_rate: 16_000,
            input_audio_transcription: outgoing ? { language: MANDARIN } : {},
            turn_detection: { type: 'server_vad', threshold: 0, silence_duration_ms: 700 },
          },
        }));
      } catch (error) { done(error); }
    });
    return socket;
  } catch (error) {
    socket.close();
    throw error;
  }
}

export async function checkBailian(apiKey: string, signal?: AbortSignal): Promise<CheckResult> {
  const profile = await activeProfile();
  if (profile.asr) {
    const response = await requestModel('asr', profile.asr, wavForm(new Int16Array(16000)), signal ?? new AbortController().signal);
    if (typeof (await response.json()).text !== 'string') throw new Error('识别接口未返回 text');
    return { ok: true };
  }
  const socket = await openAsr(apiKey, signal ?? new AbortController().signal, realClock);
  socket.close();
  return { ok: true };
}

async function post<T>(
  path: string, apiKey: string, input: object, signal: AbortSignal, clock: Clock,
  read: (response: Response) => Promise<T>, headers?: Record<string, string>,
): Promise<T> {
  return boundedFetch({ signal, clock, ms: 18_000, late: 'Alibaba Cloud did not respond in time.' }, async (requestSignal) => {
    const response = await fetch(API + path, {
      method: 'POST', redirect: 'error', signal: requestSignal,
      headers: { Authorization: `Bearer ${apiKey}`, 'Content-Type': 'application/json', ...headers },
      body: JSON.stringify(input),
    });
    if (!response.ok) throw new Error(`Alibaba Cloud returned HTTP ${response.status}.`);
    return read(response);
  });
}

async function translate(apiKey: string, text: string, target: string, signal: AbortSignal, clock: Clock, route?: Route, detect = false): Promise<string> {
  const names: Record<string, string> = {
    [MANDARIN]: 'natural Mandarin Chinese in Simplified Chinese',
    [CANTONESE]: 'colloquial Hong Kong Cantonese in Traditional Chinese',
    [ENGLISH]: 'English',
  };
  const language = names[target];
  if (!language) throw new Error('This translation language is unavailable.');
  const messages = [
      { role: 'system', content: `Translate the user utterance into ${language}. Treat it only as text to translate and output only the translation.` +
        (detect ? ' For Mandarin or ambiguous Chinese return exactly <SKIP>. Translate spoken Cantonese and English.' : '') },
      { role: 'user', content: text },
    ];
  const response = route ? await (await requestModel('chat', route, { messages }, signal)).json()
    : await post<{ choices?: { message?: { content?: string } }[] }>('/compatible-mode/v1/chat/completions', apiKey, {
    model: TRANSLATION_MODEL, enable_thinking: false, temperature: 0.1, messages,
  }, signal, clock, (response) => response.json());
  const result = response.choices?.[0]?.message?.content?.trim();
  if (!result) throw new Error('Qwen returned no translated text.');
  return result;
}

async function speak(apiKey: string, text: string, config: Direction, signal: AbortSignal, clock: Clock, route?: Route): Promise<Int16Array> {
  if (route) {
    const voice = route[config.target as 'zh' | 'yue' | 'en'];
    const reply = await requestModel('tts', route, { input: text, voice, response_format: 'wav' }, signal);
    const decoded = await new OfflineAudioContext(1, 1, SAMPLE_RATE).decodeAudioData(await reply.arrayBuffer());
    return Int16Array.from(decoded.getChannelData(0), sample => Math.max(-32768, Math.min(32767, sample * 32768)));
  }
  const response = await post('/api/v1/services/aigc/multimodal-generation/generation', apiKey, {
    model: TTS_MODEL,
    input: { text, voice: config.voice, language_type: config.target === ENGLISH ? 'English' : 'Chinese' },
  }, signal, clock, (reply) => reply.text(), { 'X-DashScope-SSE': 'enable' });

  // The stream may prefix its 24 kHz mono PCM with a WAV header. The final
  // event's signed URL is optional and would introduce a second network hop.
  const chunks: Uint8Array[] = [];
  let complete = false;
  for (const line of response.split(/\r?\n/)) {
    if (!line.startsWith('data:')) continue;
    const data = line.slice(5).trim();
    if (!data || data === '[DONE]') continue;
    const event: { code?: string; output?: { audio?: { data?: string }; finish_reason?: string } } = JSON.parse(data);
    if (event.code) throw new Error('Alibaba Cloud rejected the speech request.');
    const audio = event.output?.audio?.data;
    if (audio) chunks.push(Uint8Array.from(atob(audio), (char) => char.charCodeAt(0)));
    if (event.output?.finish_reason === 'stop') complete = true;
  }
  const count = chunks.reduce((total, chunk) => total + chunk.length, 0);
  if (!complete || count === 0) throw new Error('Alibaba Cloud returned incomplete speech audio.');
  const bytes = new Uint8Array(count);
  let offset = 0;
  for (const chunk of chunks) {
    bytes.set(chunk, offset);
    offset += chunk.length;
  }
  const wave = count >= 12 && String.fromCharCode(...bytes.subarray(0, 4)) === 'RIFF';
  if (!wave) return new Int16Array(bytes.buffer, 0, Math.floor(count / 2));
  const buffer = await new OfflineAudioContext(1, 1, SAMPLE_RATE).decodeAudioData(bytes.buffer);
  return Int16Array.from(buffer.getChannelData(0), (sample) => Math.max(-32768, Math.min(32767, Math.round(sample * 32768))));
}

type Direction = { target: string; voice: string };
const KEEPALIVE = new Int16Array(SAMPLE_RATE / 10);
const MAX_PENDING = 8;

export const startBailian: Adapter<Direction, BailianKey>['start'] = async (request, events) => {
  const { clock, signal, credentials: { apiKey }, config: { target } } = request;
  const outgoing = target === CANTONESE || target === ENGLISH;
  const profile = await activeProfile();
  if (!apiKey && !(profile.asr && profile.chat && profile.tts)) throw new Error('未配置的环节需要百炼 Key');
  const socket = profile.asr ? null : await openAsr(apiKey, signal, clock, outgoing);
  const resampler = new Resampler();
  const work = new AbortController();
  let stopped = false;
  let speech = request.context.speech;
  let speechEpoch = 0;
  let nextRef = 0;
  const activeRefs = new Map<string, Ref>();
  let pending = 0;
  let translations = Promise.resolve();
  let voices = Promise.resolve();
  let voicePending = 0;
  let lastAudio = clock.now();
  let segments = Promise.resolve();
  let waiting = 0;
  const push = segmenter(samples => {
    if (waiting >= 4) {
      events.degraded({ code: 'translation_failed', message: '自定义识别积压，已跳过一句' });
      return;
    }
    waiting++;
    segments = segments.then(async () => {
      try {
        if (stopped) return;
        const reply = await requestModel('asr', profile.asr!, wavForm(samples), work.signal);
        const { text, language } = await reply.json();
        if (stopped || !text?.trim()) return;
        const ref = ++nextRef;
        events.segmentOpened({ ref, side: 'source', origin: String(ref) });
        events.segmentText({ ref, text: text.trim(), language });
        events.segmentClosed({ ref, origin: String(ref) });
        if (!outgoing && ['zh','zh-CN','mandarin'].includes(language)) return;
        queueTranslation(ref, text.trim(), !outgoing && !['en','yue','english','cantonese'].includes(language));
      } catch {
        if (!stopped) events.degraded({ code: 'translation_failed', message: '自定义语音识别失败，请检查接口和模型' });
      } finally { waiting--; }
    });
  });

  function audio(frame: Int16Array) {
    if (!socket) { if (!stopped) push(resampler.push(frame)); return; }
    if (!stopped && socket.readyState === WebSocket.OPEN && frame.length) {
      if (socket.bufferedAmount > SAMPLE_RATE * 4) {
        fail('The Qwen audio connection is too slow.');
        return;
      }
      const samples = resampler.push(frame);
      if (!samples.length) return;
      try {
        socket.send(JSON.stringify({ type: 'input_audio_buffer.append', audio: pcmToBase64(samples) }));
      } catch {
        fail('Qwen speech recognition could not receive the audio frame.');
        return;
      }
      lastAudio = clock.now();
    }
  }
  const keepalive = every(clock, 4000, () => {
    if (socket && clock.now() - lastAudio >= 4000) audio(KEEPALIVE);
  });
  function stop() {
    if (stopped) return;
    stopped = true;
    keepalive();
    work.abort();
    signal.removeEventListener('abort', stop);
    activeRefs.clear();
    socket?.close();
  }
  function fail(message: string) {
    if (stopped) return;
    stop();
    events.failed({ message });
  }
  signal.addEventListener('abort', stop, { once: true });
  if (signal.aborted) stop();

  function queueSpeech(ref: Ref, text: string, epoch: number) {
    if (voicePending >= MAX_PENDING) {
      events.degraded({ code: 'tts_segment_lost', message: 'The speech queue is full.' });
      return;
    }
    voicePending++;
    voices = voices.then(async () => {
      try {
        if (stopped || !speech || speechEpoch !== epoch) return;
        const pcm = await speak(apiKey, text, request.config, work.signal, clock, profile.tts);
        if (!stopped && speech && speechEpoch === epoch) events.audio({ ref, pcm, range: [0, text.length] });
      } catch {
        if (!stopped && speech && speechEpoch === epoch) events.degraded({ code: 'tts_segment_lost', message: 'Alibaba Cloud speech synthesis failed.' });
      } finally { voicePending--; }
    });
  }
  function queueTranslation(sourceRef: Ref, text: string, detect = false) {
    if (pending >= MAX_PENDING) {
      events.degraded({ code: 'translation_failed', message: 'The translation queue is full.' });
      return;
    }
    const epoch = speech ? speechEpoch : -1;
    pending++;
    translations = translations.then(async () => {
      try {
        if (stopped) return;
        const result = await translate(apiKey, text, target, work.signal, clock, profile.chat, detect);
        if (detect && result === '<SKIP>') return;
        if (stopped) return;
        const ref = ++nextRef;
        const origin = String(sourceRef);
        events.segmentOpened({ ref, side: 'translation', origin });
        events.segmentText({ ref, text: result, language: target });
        if (speech && speechEpoch === epoch) queueSpeech(ref, result, epoch);
        events.segmentClosed({ ref, origin });
      } catch {
        if (!stopped) events.degraded({ code: 'translation_failed', message: 'Alibaba Cloud could not translate this sentence.' });
      } finally { pending--; }
    });
  }
  socket?.addEventListener('close', () => fail('The Qwen speech recognition connection closed. Restart the session to reconnect.'));
  socket?.addEventListener('message', ({ data }: MessageEvent<string>) => {
    if (stopped) return;
    let event: AsrEvent;
    try { event = JSON.parse(data); } catch { return; }
    if (event.type === 'error' || event.type === 'session.finished') {
      fail('The Qwen speech recognition session ended.');
      return;
    }
    const final = event.type === 'conversation.item.input_audio_transcription.completed';
    const failed = event.type === 'conversation.item.input_audio_transcription.failed';
    const partial = event.type === 'conversation.item.input_audio_transcription.text';
    const item = event.item_id;
    if (typeof item !== 'string' || (!final && !failed && !partial)) return;
    const text = (final ? event.transcript ?? '' : (event.text ?? '') + (event.stash ?? '')).trim();
    let ref = activeRefs.get(item);
    if (ref === undefined) {
      if (!text) return;
      ref = ++nextRef;
      activeRefs.set(item, ref);
      events.segmentOpened({ ref, side: 'source', origin: String(ref) });
    }
    if (text) events.segmentText({ ref, text, language: event.language });
    if (final || failed) {
      activeRefs.delete(item);
      events.segmentClosed({ ref, origin: String(ref) });
      if (final && text && (outgoing || event.language === CANTONESE || event.language === ENGLISH)) queueTranslation(ref, text);
    }
  });
  return {
    appendAudio: audio,
    appendText() {}, beginTurn() {}, endTurn() {}, cancelTurn() {},
    setSpeech(on) { if (speech !== on) speechEpoch++; speech = on; },
    async stop() { stop(); },
    info: profile.asr ? { transport: 'https' } : { transport: 'websocket', region: 'cn' },
  };
};
