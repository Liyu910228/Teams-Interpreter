import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { runInNewContext } from 'node:vm';
import { setTimeout as wait } from 'node:timers/promises';

const script = readFileSync(new URL('./content/virtual-microphone.js', import.meta.url), 'utf8');
for (const state of ['missing', 'enabled', 'muted', 'ended', 'silent']) {
  let writes = 0, closes = 0;
  const notice = { style: {} };
  const window = {
    addEventListener() {},
    AudioData: class { close() { closes++; } },
    MediaStreamTrackGenerator: class {
      writable = { getWriter: () => ({ desiredSize: 1, async write() { writes++; } }) };
    },
  };
  runInNewContext(script, {
    window, navigator: {}, performance, clearTimeout,
    document: { body: { appendChild() {} }, createElement: () => notice },
    console: { info() {}, debug() {}, warn() {}, error: console.error },
    setTimeout: (fn, ms) => ms < 2000 ? setTimeout(fn, ms) : undefined,
    MediaStream: class {
      active = true;
      clone() { return { getAudioTracks: () => [{
        enabled: true, muted: state === 'muted', readyState: state === 'ended' ? 'ended' : 'live',
      }] }; }
    },
  });
  const mic = window.sokujiVirtualMic;
  assert.ok(mic.reinitialize());
  if (state !== 'missing') mic.getVirtualStream().clone();
  mic.addAudioData(new Int16Array(2400).fill(state === 'silent' ? 0 : 2000));
  await wait(130);
  assert.equal(writes, 1);
  assert.equal(closes, 1);
  if (state === 'silent') assert.equal(notice.textContent, undefined);
  else assert.match(notice.textContent, state === 'enabled' ? /0\.1 秒/ : /未检测到/);
}
console.log('5 virtual microphone checks passed');
