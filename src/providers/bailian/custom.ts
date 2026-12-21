export const stages = { asr: '/audio/transcriptions', chat: '/chat/completions', tts: '/audio/speech' };
export type Stage = keyof typeof stages;
export type Route = { url: string; model: string; key: string; zh?: string; yue?: string; en?: string };
export type Profile = Partial<Record<Stage, Route>>;
export type Models = { profiles: Record<string, Profile>; active: string };
export const STORAGE = 'teams.customModels.v1';
export function endpoint(stage: Stage, route: Route) {
  const url = new URL(route.url);
  const local = ['localhost', '127.0.0.1'].includes(url.hostname);
  if ((url.protocol !== 'https:' && !(local && url.protocol === 'http:')) ||
      url.username || url.password || /[?#\\\s]/.test(route.url) || !route.model.trim() ||
      /[^\x20-\x7e]/.test(route.key)) throw new Error('Invalid configuration');
  const base = url.href.replace(/\/+$/, '');
  return base.endsWith(stages[stage]) ? base : base + stages[stage];
}
export function permission(url: string) {
  const parsed = new URL(url);
  return parsed.protocol + '//' + parsed.hostname + '/*';
}
export async function readModels(): Promise<Models> {
  if (typeof chrome === 'undefined') throw new Error('请在扩展中打开模型配置');
  const stored = await chrome.storage.local.get(STORAGE);
  return stored[STORAGE] ?? { profiles: {}, active: '' };
}
let current: Profile = {};
let blocked = false;
export async function loadModels() {
  if (typeof chrome === 'undefined' || !chrome.runtime?.id || !chrome.storage?.local) return;
  blocked = true;
  const { profiles, active } = await readModels();
  if (active && !Object.prototype.hasOwnProperty.call(profiles, active)) throw new Error('Missing custom profile');
  current = active ? profiles[active] : {};
  for (const stage of Object.keys(current) as Stage[]) endpoint(stage, current[stage]!);
  blocked = false;
}
export function allCustom() {
  return !blocked && !!(current.asr && current.chat && current.tts);
}
export async function activeProfile() {
  if (blocked) throw new Error('无法加载模型，请重新保存方案并重开侧边栏');
  if (typeof chrome !== 'undefined' && chrome.runtime?.id && chrome.storage?.local) {
    const { profiles, active } = await readModels();
    const selected = active ? profiles[active] : {};
    if (JSON.stringify(selected) !== JSON.stringify(current)) {
      throw new Error('模型设置已更改，请关闭并重新打开声译侧边栏');
    }
  }
  const origins = Object.values(current).map(route => permission(route.url));
  if (origins.length && !await chrome?.permissions.contains({ origins })) {
    throw new Error('请在自定义模型页重新授权，并重新打开侧边栏');
  }
  return current;
}

export async function requestModel(stage: Stage, route: Route, payload: FormData | object, signal: AbortSignal) {
  const headers: Record<string, string> = {};
  if (route.key) headers.Authorization = 'Bearer ' + route.key;
  let body: FormData | string;
  if (payload instanceof FormData) {
    payload.set('model', route.model);
    body = payload;
  } else {
    headers['Content-Type'] = 'application/json';
    body = JSON.stringify({ ...payload, model: route.model });
  }
  const response = await fetch(endpoint(stage, route), {
    method: 'POST', headers, body, signal: AbortSignal.any([signal, AbortSignal.timeout(18000)]),
    redirect: 'error', credentials: 'omit', referrerPolicy: 'no-referrer', cache: 'no-store',
  });
  if (!response.ok) throw new Error('HTTP ' + response.status);
  return response;
}

export function wavForm(samples: Int16Array) {
  const buffer = new ArrayBuffer(44 + samples.byteLength);
  const view = new DataView(buffer);
  const tag = (offset: number, value: string) => new Uint8Array(buffer, offset, 4).set(new TextEncoder().encode(value));
  tag(0, 'RIFF'); tag(8, 'WAVE'); tag(12, 'fmt '); tag(36, 'data');
  for (const [offset, value] of [[4, buffer.byteLength-8], [16,16], [24,16000], [28,32000], [40,samples.byteLength]])
    view.setUint32(offset, value, true);
  for (const [offset, value] of [[20,1],[22,1],[32,2],[34,16]]) view.setUint16(offset, value, true);
  new Int16Array(buffer, 44).set(samples);
  const form = new FormData();
  form.set('file', new Blob([buffer], {type:'audio/wav'}), 'speech.wav');
  return form;
}

// 50 ms frames, 200 ms pre-roll, half a second of silence or 12 seconds per upload.
export function segmenter(emit: (samples: Int16Array) => void) {
  const buffer = new Int16Array(192000);
  let size = 0, quiet = 0, started = false;
  return (samples: Int16Array) => {
    for (const sample of samples) {
      buffer[size++] = sample;
      if (size % 800 !== 0) continue;
      let power = 0;
      for (let i = size - 800; i < size; i++) power += buffer[i] ** 2;
      if (power >= 800 * 180 ** 2) { started = true; quiet = 0; }
      else quiet += 800;
      if (!started && size > 3200) { buffer.copyWithin(0, size - 3200, size); size = 3200; }
      if (started && (quiet >= 8000 || size === buffer.length)) {
        emit(buffer.slice(0, size));
        size = quiet = 0;
        started = false;
      }
    }
  };
}
