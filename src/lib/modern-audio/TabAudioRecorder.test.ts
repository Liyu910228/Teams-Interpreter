import { afterEach, expect, it, vi } from 'vitest';
import { TabAudioRecorder } from './TabAudioRecorder';

afterEach(() => vi.unstubAllGlobals());

it('delivers tab PCM for recognition without routing the original to the speakers', async () => {
  const track = { stop: vi.fn() };
  const stream = { getAudioTracks: () => [track], getTracks: () => [track] };
  const destination = {};
  const node = () => ({ connect: vi.fn(), disconnect: vi.fn() });
  const source = node();
  const silence = { ...node(), gain: { value: 1 } };
  const port = {
    onmessage: (_event: { data: { type: string; pcmData: Int16Array } }) => {},
    postMessage: vi.fn(),
    close: vi.fn(),
  };
  const worklet = { ...node(), port };
  vi.stubGlobal('AudioWorkletNode', function () { return worklet; });
  vi.stubGlobal('AudioContext', function () {
    return {
      state: 'running', destination, audioWorklet: { addModule: vi.fn() },
      createMediaStreamSource: () => source, createAnalyser: node,
      createGain: () => silence, close: vi.fn(),
    };
  });
  vi.stubGlobal('MediaStream', function () { return stream; });
  vi.stubGlobal('navigator', { mediaDevices: { getUserMedia: vi.fn().mockResolvedValue(stream) } });
  vi.stubGlobal('chrome', { runtime: {
    getURL: (path: string) => path,
    sendMessage: (_message: unknown, reply: (response: unknown) => void) =>
      reply({ success: true, streamId: 'test-stream' }),
  } });

  const recorder = new TabAudioRecorder();
  expect(await recorder.begin({ tabId: 1 })).toBe(true);
  try {
    const onAudio = vi.fn();
    await recorder.record(onAudio);
    const pcmData = Int16Array.of(123);
    port.onmessage({ data: { type: 'audioData', pcmData } });

    expect(onAudio).toHaveBeenCalledWith({ mono: pcmData, raw: pcmData });
    expect(source.connect).toHaveBeenCalledWith(worklet);
    expect(source.connect).not.toHaveBeenCalledWith(destination);
    expect(worklet.connect).toHaveBeenCalledWith(silence);
    expect(silence.gain.value).toBe(0);
    expect(silence.connect).toHaveBeenCalledWith(destination);
  } finally {
    await recorder.end();
  }
  expect(track.stop).toHaveBeenCalled();
});
