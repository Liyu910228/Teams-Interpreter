import { readModels, STORAGE, endpoint, permission, stages, type Profile, type Route, type Stage } from '../src/providers/bailian/custom';

const get = (id: string) => document.getElementById(id) as HTMLInputElement;
const list = document.querySelector<HTMLSelectElement>('#list')!;
const labels = { asr: '语音识别 · 停顿后发送 WAV', chat: '文字翻译', tts: '语音合成 · WAV' };
const ids = Object.keys(labels) as Stage[];
const fields = (stage: Stage) => stage === 'tts' ? ['url','model','key','zh','yue','en'] : ['url','model','key'];
const names: Record<string,string> = {url:'接口地址',model:'模型 ID',key:'API Key（可选）',zh:'普通话音色 ID',yue:'粤语音色 ID',en:'英语音色 ID'};
for (const stage of ids) {
  const panel = document.createElement('fieldset');
  const title = document.createElement('legend');
  title.textContent = labels[stage] + '   ' + stages[stage];
  panel.appendChild(title);
  let row = document.createElement('div');
  for (const [i,key] of fields(stage).entries()) {
    if (i % 3 === 0) {
      row = document.createElement('div');
      row.className = 'row';
      panel.appendChild(row);
    }
    const label = document.createElement('label');
    label.textContent = names[key];
    const input = document.createElement('input');
    input.type = key === 'key' ? 'password' : 'text';
    input.id = stage + key;
    input.autocomplete = 'off';
    if (key === 'url') input.oninput = () => { get(stage+'key').value = ''; };
    label.appendChild(input);
    row.appendChild(label);
  }
  get('routes').appendChild(panel);
}

async function init() {
  const data = await readModels();
  const msg = get('msg');
  function fill() {
    get('name').value = list.value;
    const saved = data.profiles[list.value];
    for (const stage of ids) for (const key of fields(stage)) {
      get(stage+key).value = saved?.[stage]?.[key as keyof Route] ?? (['zh','yue','en'].includes(key) ? 'alloy' : '');
    }
  }
  function refresh() {
    list.replaceChildren(new Option('＋ 新增方案', ''));
    for (const name of Object.keys(data.profiles)) list.add(new Option(name, name));
    list.value = data.active;
    get('active').textContent = '当前启用 · ' + (data.active || '内置百炼');
    fill();
  }
  async function commit(active: string, profiles: Record<string,Profile>) {
    try {
      if (!chrome) throw new Error();
      await chrome.storage.local.set({ [STORAGE]: {active, profiles} });
      data.active = active;
      data.profiles = profiles;
      refresh();
      msg.textContent = '已保存。请关闭再打开声译侧边栏，新方案将在下次启动时生效。';
    } catch { msg.textContent = '本机保存失败，请重试。'; }
  }
  list.onchange = fill;
  get('save').onclick = async () => {
    const name = get('name').value.trim();
    if (!name || name in Object.prototype) { msg.textContent = '请填写有效的方案名称'; return; }
    const profile: Profile = {};
    const origins = new Set<string>();
    for (const stage of ids) {
      const route = Object.fromEntries(fields(stage).map(k => [k,get(stage+k).value.trim()])) as Route;
      if (!route.url && !route.key && !route.model) continue;
      try {
        if (stage === 'tts' && !(route.zh && route.yue && route.en)) throw new Error();
        origins.add(permission(endpoint(stage, route)));
        profile[stage] = route;
      } catch { msg.textContent = labels[stage] + ' 的地址、模型、Key 或音色无效'; return; }
    }
    if (!origins.size) { msg.textContent = '请至少填写一个环节'; return; }
    try {
      if (!await chrome?.permissions.request({ origins: [...origins] })) throw new Error();
    } catch { msg.textContent = '未获得接口访问权限，原方案保持不变。'; return; }
    await commit(name, {...data.profiles, [name]: profile});
  };
  get('off').onclick = () => commit('', data.profiles);
  get('delete').onclick = () => {
    if (!list.value || !confirm('删除此方案和对应密钥？')) return;
    const profiles = {...data.profiles};
    delete profiles[list.value];
    return commit(list.value === data.active ? '' : data.active, profiles);
  };
  refresh();
}
void init();
