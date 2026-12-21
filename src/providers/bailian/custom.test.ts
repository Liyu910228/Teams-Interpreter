import { afterEach, expect, it, vi } from 'vitest';
import { activeProfile, allCustom, endpoint, loadModels, requestModel, segmenter, STORAGE, wavForm } from './custom';
import { startBailian } from './session';
import { eventsFrom } from '../../lib/contract/events';
import { realClock } from '../../lib/contract/clock';

const base = {url:'https://example.org/v1/', key:'test', model:'demo'};
afterEach(() => vi.unstubAllGlobals());
it('checks destinations before using credentials', () => {
  expect(endpoint('chat', base)).toBe('https://example.org/v1/chat/completions');
  expect(endpoint('tts',{...base,url:'http://localhost:8080/v1/audio/speech'})).toBe('http://localhost:8080/v1/audio/speech');
  for (const url of ['http://example.org','file:///tmp','https://user@example.org','https://host/?x=y','http://localhost.example.org'])
    expect(() => endpoint('chat',{...base,url})).toThrow();
});
it('uses only the selected route and rejects redirects', async () => {
  const mock = vi.fn().mockResolvedValue(Response.json({}));
  vi.stubGlobal('fetch',mock);
  await requestModel('chat',base,{messages:[]},new AbortController().signal);
  expect(mock).toHaveBeenCalledWith('https://example.org/v1/chat/completions',expect.objectContaining({
    redirect:'error', credentials:'omit', headers:expect.objectContaining({Authorization:'Bearer test'}),
  }));
});
it('segments without uploading silence', () => {
  const emit = vi.fn();
  const push = segmenter(emit);
  push(new Int16Array(200000));
  expect(emit).not.toHaveBeenCalled();
  push(new Int16Array(1600).fill(500));
  push(new Int16Array(8000));
  expect(emit).toHaveBeenCalledTimes(1);
  const pcm = emit.mock.calls[0][0];
  expect((wavForm(pcm).get('file') as File).size).toBe(44 + pcm.byteLength);
});
it('runs a complete custom profile without a built-in key or websocket',async () => {
  const profile = {asr:{...base,key:'one'},chat:{...base,key:'two'},tts:{...base,key:'three',yue:'sample'}};
  const contains = vi.fn().mockResolvedValue(true);
  vi.stubGlobal('chrome',{runtime:{id:'test'},permissions:{contains},storage:{local:{get:async()=>({
    [STORAGE]:{active:'a',profiles:{a:profile}},
  })}}});
  await loadModels();
  expect(allCustom()).toBe(true);
  const fetch = vi.fn().mockResolvedValueOnce(Response.json({text:'下午好'}))
    .mockResolvedValueOnce(Response.json({choices:[{message:{content:'下晝好'}}]}))
    .mockResolvedValueOnce(new Response(new Uint8Array([1,2])));
  vi.stubGlobal('fetch',fetch);
  vi.stubGlobal('OfflineAudioContext',class {async decodeAudioData(){return {getChannelData:()=>Float32Array.of(.25)};}});
  const observe = vi.fn();
  const session = await startBailian({
    context:{direction:{source:'zh',target:'yue'},speech:true,turns:'auto'},
    config:{target:'yue',voice:'Rocky'},credentials:{apiKey:''},
    clock:realClock,signal:new AbortController().signal,
  },eventsFrom(observe));
  try {
    session.appendAudio(new Int16Array(2400).fill(1000));
    session.appendAudio(new Int16Array(14400));
    await vi.waitFor(()=>expect(observe.mock.calls.some(([e])=>e.kind==='audio')).toBe(true));
    expect(fetch.mock.calls.map(([,req])=>req.headers.Authorization)).toEqual(['Bearer one','Bearer two','Bearer three']);
    expect(JSON.parse(fetch.mock.calls[2][1].body)).toMatchObject({voice:'sample',input:'下晝好'});
    contains.mockResolvedValue(false);
    await expect(activeProfile()).rejects.toThrow();
    contains.mockResolvedValue(true);
    vi.stubGlobal('chrome',{runtime:{id:'test'},permissions:{contains},storage:{local:{get:async()=>({})}}});
    await expect(activeProfile()).rejects.toThrow('模型设置已更改');
    await loadModels();
  } finally { await session.stop(); }
});
