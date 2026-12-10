/* ============================================================================
 * agent/instructions-voice.js — Модалки настроек/инструкций агента + выбор голоса, модели оркестратора, телефоны, toggle активности
 * Часть страницы /static/agent.html (Voicyfy Agent).
 * Классический скрипт (НЕ ES-модуль): функции и состояние — глобальные,
 * доступны между всеми файлами agent/*.js и из inline-onclick в разметке.
 * Подключается из agent.html. Документация: backend/static/agent/CLAUDE.md
 * ========================================================================== */

async function loadModels(){
  try{
    const r = await apiFetch(API + '/orchestrator-models');
    if(!r || r.status!==200) return;
    const data = await r.json();
    orchestratorModels = data.models || [];
  }catch(e){}
}

async function loadPhoneNumbers(){
  try{
    const r = await apiFetch(API + '/phone-numbers');
    if(!r || r.status!==200) return;
    const data = await r.json();
    phoneNumbers = data.phone_numbers || [];
  }catch(e){}
}
function fillCallerIdSelect(selId){
  const sel = document.getElementById(selId);
  if(!sel) return;
  sel.innerHTML = '<option value="">Автоматически</option>';
  phoneNumbers.forEach(p => {
    const o = document.createElement('option');
    o.value = p.phone_number;
    o.textContent = p.region ? `${p.phone_number} (${p.region})` : p.phone_number;
    sel.appendChild(o);
  });
  if(agentData.default_caller_id) sel.value = agentData.default_caller_id;
}

// ── РАБОЧИЕ ЧАСЫ (МСК) ──
// Бэкенд хранит часы 0–23: окно [start, end), start == end — круглосуточно,
// end = 0 — «до 24:00» (окно через полночь, см. timezone_utils.in_working_hours).
function fillWorkingHours(){
  const hh = h => String(h).padStart(2, '0') + ':00';
  const startSel = document.getElementById('i-wh-start');
  const endSel = document.getElementById('i-wh-end');
  if(!startSel || !endSel) return;
  startSel.innerHTML = Array.from({length: 24}, (_, h) => `<option value="${h}">${hh(h)}</option>`).join('');
  endSel.innerHTML = Array.from({length: 24}, (_, i) => {
    const h = i + 1;
    return `<option value="${h % 24}">${h === 24 ? '24:00' : hh(h)}</option>`;
  }).join('');
  const start = Number.isInteger(agentData.working_hours_start) ? agentData.working_hours_start : 9;
  const end = Number.isInteger(agentData.working_hours_end) ? agentData.working_hours_end : 21;
  const allDay = start === end;
  document.getElementById('i-wh-24').checked = allDay;
  startSel.value = String(allDay ? 9 : start);
  endSel.value = String(allDay ? 21 : end);
  onWorkingHours24Toggle();
}
function onWorkingHours24Toggle(){
  const allDay = document.getElementById('i-wh-24').checked;
  const range = document.getElementById('i-wh-range');
  if(range) range.style.display = allDay ? 'none' : '';
}
function readWorkingHours(){
  const startSel = document.getElementById('i-wh-start');
  if(!startSel) return {};
  if(document.getElementById('i-wh-24').checked) return { working_hours_start: 0, working_hours_end: 0 };
  return {
    working_hours_start: parseInt(startSel.value, 10),
    working_hours_end: parseInt(document.getElementById('i-wh-end').value, 10),
  };
}

// ── TOGGLE ──
async function toggleActive(e){
  const want = e.target.checked;
  const agentId = currentAgentId;
  e.target.disabled = true;
  try{
    const r = await apiFetch(API + '/', { method:'PUT', body:JSON.stringify({ is_active:want }) });
    if(agentId !== currentAgentId) return;
    if(r && r.status===200){
      const updatedAgent = await r.json();
      if(agentId !== currentAgentId) return;
      agentData = updatedAgent;
      renderAgentHeader();
      showToast(want?'Агент активирован':'Агент остановлен','success');
      loadTasks();
      loadOverdueTaskCount(want);
    }
    else { e.target.checked=!want; showToast('Не удалось изменить статус','error'); }
  }catch(err){
    if(agentId === currentAgentId){ e.target.checked=!want; showToast('Ошибка сети','error'); }
  } finally { e.target.disabled = false; }
}


// ════════════════ EDIT MODAL ════════════════
function openEditModal(tab){
  fillEditForm();
  switchTab(tab && document.querySelector(`.doc-tab[data-tab="${tab}"]`) ? tab : 'doc_who_am_i');
  document.getElementById('edit-modal-overlay').classList.remove('hidden');
}
function closeEditModal(){ document.getElementById('edit-modal-overlay').classList.add('hidden'); }
function switchTab(tab){
  document.querySelectorAll('.doc-tab').forEach(t => t.classList.toggle('active', t.dataset.tab===tab));
  document.querySelectorAll('.doc-pane').forEach(p => p.classList.toggle('active', p.dataset.pane===tab));
}
function fillEditForm(){
  ['doc_who_am_i','doc_who_we_call','doc_how_we_talk','doc_what_we_offer','doc_rules_and_goals'].forEach(f => { document.getElementById('e-'+f).value = agentData[f]||''; });
}
async function saveEdit(){
  const btn = document.getElementById('edit-save-btn');
  btn.disabled = true; btn.innerHTML = '<div class="spinner" style="width:15px;height:15px;border-width:2px"></div> Сохранение...';
  const body = {
    doc_who_am_i: document.getElementById('e-doc_who_am_i').value,
    doc_who_we_call: document.getElementById('e-doc_who_we_call').value,
    doc_how_we_talk: document.getElementById('e-doc_how_we_talk').value,
    doc_what_we_offer: document.getElementById('e-doc_what_we_offer').value,
    doc_rules_and_goals: document.getElementById('e-doc_rules_and_goals').value,
  };
  try{
    const r = await apiFetch(API + '/', { method:'PUT', body:JSON.stringify(body) });
    if(r && r.status===200){
      agentData = await r.json();
      renderAgentHeader(); renderDocsGrid();
      closeEditModal();
      showToast('Настройки сохранены','success');
    } else {
      const err = await r?.json().catch(()=>({}));
      showToast(errText(err.detail),'error');
    }
  }catch(e){ showToast('Ошибка сети','error'); }
  btn.disabled = false; btn.innerHTML = '<i class="fas fa-check"></i> Сохранить';
}

// ════════════════ VOICE SELECTION (shared) ════════════════
// Все встроенные голоса gpt-live-1 (должны совпадать с OPENAI_VOICES в backend/schemas/assistant.py).
const OPENAI_VOICES = ['alloy','echo','marin','cedar','shimmer','ash','ballad','coral','sage','verse',
  'beacon','bossa','cinder','delta','gleam','meridian','quartz','ripple','stone','tempo','vesper','willow'];
const GEMINI_VOICES = ['Zephyr','Puck','Charon','Kore','Fenrir','Leda','Orus','Aoede','Callirrhoe','Autonoe','Enceladus','Iapetus','Umbriel','Algieba','Despina','Erinome','Algenib','Rasalgethi','Laomedeia','Achernar','Alnilam','Schedar','Gacrux','Pulcherrima','Achird','Zubenelgenubi','Vindemiatrix','Sadachbia','Sadaltager','Sulafat'];
// Голоса LiveTTS (Speech Realtime Max TTS Live) — LIVE_TTS_VOICES в backend/models/yandex_assistant.py.
// Старые голоса (marina, …) бэкенд принимает, но в списке их нет: на входящих они
// заменяются голосом LiveTTS того же пола.
const YANDEX_VOICES = ['sofia','vera','irina','sergey','vasily','denis'];
const YANDEX_LEGACY_MALE = ['alexander','anton','kirill','filipp','ermil','zahar','madi_ru'];
const YANDEX_VOICE_NAMES = { sofia:'Софья', vera:'Вера', irina:'Ирина', sergey:'Сергей', vasily:'Василий', denis:'Денис' };
const VOICE_DEFAULTS = { gemini:'Kore', openai:'alloy', yandex:'sofia', cascade:'Anna' };
// Яндекс: пауза перед ответом (VAD) — YANDEX_SILENCE_PRESETS в backend/models/yandex_assistant.py
const YANDEX_SILENCE_OPTIONS = [[300,'Быстрая — 300 мс'],[500,'Сбалансированная — 500 мс'],[800,'Терпеливая — 800 мс']];
const YANDEX_SILENCE_DEFAULT = 500;
// Голоса каскада (должны совпадать с CASCADE_VOICES в backend/api/grok_assistants.py):
// Анна и Сергей — VoxTTS, остальные — Inworld (провайдер клиенту не показываем).
// [id, имя, пол, описание]
const CASCADE_VOICE_LIST = [
  ['Anna','Анна','f','Тёплый, дружелюбный'], ['Sergey','Сергей','m','Уверенный, деловой'],
  ['Galina','Галина','f','Взрослый голос'], ['Polina','Полина','f','Молодой голос'],
  ['Yulia','Юлия','f','Взрослый голос'], ['Alyona','Алёна','f','Взрослый голос'],
  ['Snezhana','Снежана','f','Молодой голос'], ['Svetlana','Светлана','f','Взрослый голос'],
  ['Elena','Елена','f','Взрослый голос'], ['Tamara','Тамара','f','Взрослый голос'],
  ['Oksana','Оксана','f','Взрослый голос'],
  ['Vadim','Вадим','m','Взрослый голос'], ['Stepan','Степан','m','Взрослый голос'],
  ['Yegor','Егор','m','Взрослый голос'], ['Ruslan','Руслан','m','Взрослый голос'],
  ['Arkady','Аркадий','m','Молодой, тёплый, естественный'], ['Nikolai','Николай','m','Взрослый голос'],
  ['Lev','Лев','m','Взрослый голос'], ['Rodion','Родион','m','Спокойный, деловой'],
  ['Dmitry','Дмитрий','m','Взрослый голос'], ['Grigory','Григорий','m','Взрослый голос'],
  ['Gleb','Глеб','m','Взрослый голос'], ['Timofey','Тимофей','m','Молодой голос'],
];
const CASCADE_VOICES = CASCADE_VOICE_LIST.map(v => v[0]);
const CASCADE_VOICE_NAMES = Object.fromEntries(CASCADE_VOICE_LIST.map(v => [v[0], v[1]]));
// Режимы синтеза Fish (должны совпадать с FISH_LATENCY_MODES в backend/models/fish_assistant.py).
const FISH_LATENCY_MODES = ['low','balanced','normal'];
const FISH_LATENCY_LABELS = { low:'Быстрый старт', balanced:'Сбалансированный', normal:'Качественный' };
// Готовые голоса Fish Audio (должны совпадать с FISH_VOICES в backend/models/fish_assistant.py).
// Первый — голос по умолчанию. Помимо них можно вписать свой reference_id (в т.ч. клон).
const FISH_VOICES = [
  { id:'1ac3ce2f7ba24e90ac2a08055c253fe7', name:'Светлана', gender:'f', desc:'Тёплый, приветливый' },
  { id:'5ddd9a81cc554841a53b75e355d52628', name:'Сергей',   gender:'m', desc:'Уверенный, деловой' },
];
const FISH_CUSTOM_VOICE = '__custom';
function fishVoicePreviewHtml(id, customId){
  const v = FISH_VOICES.find(x => x.id === id);
  if(v){
    const g = GENDER_INFO[v.gender] || GENDER_INFO.n;
    return `<span class="voice-ava ${g.cls}"><i class="fas ${g.icon}"></i></span>
      <div class="voice-pv-txt"><b>${esc(v.name)} · ${g.label} голос</b><span>${esc(v.desc)}</span></div>${sampleButtonHtml('fish', v.id)}`;
  }
  return `<span class="voice-ava g-n"><i class="fas fa-fingerprint"></i></span>
    <div class="voice-pv-txt"><b>Свой голос</b><span>${customId ? esc(customId) : 'reference_id из библиотеки fish.audio, можно свой клон'}</span></div>`;
}
// Переключение селекта голоса Fish: для «Свой ID» показываем поле ввода.
function onFishVoiceChange(sel, ids){
  const wrap = document.getElementById(ids.fvid + '-wrap');
  const inp = document.getElementById(ids.fvid);
  const custom = sel.value === FISH_CUSTOM_VOICE;
  if(wrap) wrap.style.display = custom ? '' : 'none';
  if(custom && inp) inp.focus();
  const el = document.getElementById(ids.desc);
  if(el) el.innerHTML = fishVoicePreviewHtml(sel.value, inp ? inp.value.trim() : '');
}

const LIVE_VOICE_DESC = 'Голос GPT-Live';
// Пол + краткое описание голоса: [gender('m'|'f'|'n'), описание].
const VOICE_META = {
  gemini: {
    Zephyr:['f','Яркий, живой'], Puck:['m','Бодрый, энергичный'], Charon:['m','Информативный, чёткий'],
    Kore:['f','Уверенный, ровный'], Fenrir:['m','Энергичный, напористый'], Leda:['f','Молодой, лёгкий'],
    Orus:['m','Деловой, собранный'], Aoede:['f','Воздушный, мягкий'], Callirrhoe:['f','Спокойный, расслабленный'],
    Autonoe:['f','Светлый, приветливый'], Enceladus:['m','Мягкий, с придыханием'], Iapetus:['m','Чёткий, ясный'],
    Umbriel:['m','Спокойный, ровный'], Algieba:['m','Ровный, нейтральный'], Despina:['f','Гладкий, плавный'],
    Erinome:['f','Ясный, чистый'], Algenib:['m','Низкий, с хрипотцой'], Rasalgethi:['m','Информативный, внятный'],
    Laomedeia:['f','Позитивный, бодрый'], Achernar:['f','Нежный, мягкий'], Alnilam:['m','Твёрдый, уверенный'],
    Schedar:['m','Ровный, спокойный'], Gacrux:['f','Зрелый, насыщенный'], Pulcherrima:['f','Выразительный, яркий'],
    Achird:['m','Дружелюбный, тёплый'], Zubenelgenubi:['m','Непринуждённый, лёгкий'], Vindemiatrix:['f','Мягкий, деликатный'],
    Sadachbia:['m','Живой, оживлённый'], Sadaltager:['m','Уверенный, знающий'], Sulafat:['f','Тёплый, приятный'],
  },
  openai: {
    alloy:['n','Сбалансированный, нейтральный'], echo:['m','Чёткий, ясный'], marin:['f','Тёплый, приятный'],
    cedar:['m','Глубокий, низкий'], shimmer:['f','Мягкий, светлый'], ash:['m','Спокойный, ровный'],
    ballad:['m','Выразительный, эмоциональный'], coral:['f','Дружелюбный, тёплый'], sage:['f','Спокойный, мягкий'],
    verse:['m','Живой, динамичный'],
    // Голоса GPT-Live: OpenAI не публикует их описания; пол — по высоте голоса в примерах (scripts/voice_samples.py)
    beacon:['m',LIVE_VOICE_DESC], bossa:['f',LIVE_VOICE_DESC], cinder:['m',LIVE_VOICE_DESC], delta:['f',LIVE_VOICE_DESC],
    gleam:['n',LIVE_VOICE_DESC], meridian:['m',LIVE_VOICE_DESC], quartz:['f',LIVE_VOICE_DESC], ripple:['m',LIVE_VOICE_DESC],
    stone:['m',LIVE_VOICE_DESC], tempo:['m',LIVE_VOICE_DESC], vesper:['m',LIVE_VOICE_DESC], willow:['f',LIVE_VOICE_DESC],
  },
  yandex: {
    sofia:['f','Поддержка, непринуждённо'], vera:['f','Поддержка, непринуждённо'],
    irina:['f','Нейтрально, официально, диктор, продажи'], sergey:['m','Поддержка, продажи'],
    vasily:['m','Поддержка, продажи'], denis:['m','Нейтрально, непринуждённо, официально, продажи'],
  },
  cascade: Object.fromEntries(CASCADE_VOICE_LIST.map(v => [v[0], [v[2], v[3]]])),
};
const GENDER_INFO = {
  m: { label:'Мужской',     icon:'fa-mars',             cls:'g-m' },
  f: { label:'Женский',     icon:'fa-venus',            cls:'g-f' },
  n: { label:'Нейтральный', icon:'fa-circle-half-stroke', cls:'g-n' },
};
// Подпись голоса: у каскада — русское имя вместо id.
function voiceLabel(type, id){ return (type==='cascade' && CASCADE_VOICE_NAMES[id]) || (type==='yandex' && YANDEX_VOICE_NAMES[id]) || id; }
function voiceMeta(type, name){ const m=(VOICE_META[type]||{})[name]; return m ? {gender:m[0], desc:m[1]} : {gender:'n', desc:''}; }
// Кнопка «Послушать» (js/voice-samples.js): примеры есть у OpenAI, Gemini и готовых голосов Fish
function sampleButtonHtml(type, voice){
  return window.VoiceSamples ? VoiceSamples.button(type, voice, { label:'Послушать' }) : '';
}
function voicePreviewHtml(type, name){
  const {gender, desc} = voiceMeta(type, name);
  const g = GENDER_INFO[gender] || GENDER_INFO.n;
  return `<span class="voice-ava ${g.cls}"><i class="fas ${g.icon}"></i></span>
    <div class="voice-pv-txt"><b>${esc(voiceLabel(type, name))} · ${g.label} голос</b><span>${esc(desc)}</span></div>${sampleButtonHtml(type, name)}`;
}
function updateVoicePreview(sel, descId, type){
  const el = document.getElementById(descId);
  if(el) el.innerHTML = voicePreviewHtml(type, sel.value);
}

// Рендер контрола выбора голоса по типу ассистента.
// ids: { voice, vid, spd, spdv, desc, fvid, flat } — id элементов (модалка и визард используют разные).
function voiceControlHtml(type, cur, ids){
  if(type==='fish'){
    // У Fish два готовых голоса (FISH_VOICES) плюс «Свой ID» — reference_id
    // из библиотеки fish.audio (в т.ч. свой клон). Модель синтеза не показываем:
    // пока обкатывается только одна (см. FISH_SELECTABLE_MODELS на бэке).
    const spd = (cur.voice_speed!=null) ? cur.voice_speed : 1.0;
    const lat = cur.fish_latency || 'balanced';
    const latOpts = FISH_LATENCY_MODES.map(m =>
      `<option value="${m}" ${m===lat?'selected':''}>${FISH_LATENCY_LABELS[m]||m}</option>`).join('');
    const curId = cur.fish_voice_id || FISH_VOICES[0].id;
    const isPreset = FISH_VOICES.some(x => x.id === curId);
    const selVal = isPreset ? curId : FISH_CUSTOM_VOICE;
    const customId = isPreset ? '' : curId;
    const voiceOpts = FISH_VOICES.map(x => {
      const g = GENDER_INFO[x.gender] || GENDER_INFO.n;
      return `<option value="${x.id}" ${x.id===selVal?'selected':''}>${x.name} · ${g.label.toLowerCase()}</option>`;
    }).join('') + `<option value="${FISH_CUSTOM_VOICE}" ${selVal===FISH_CUSTOM_VOICE?'selected':''}>Свой ID голоса…</option>`;
    return `<div class="form-group">
        <label class="form-label">Голос <span class="hint" tabindex="0" data-hint="Зайдите на fish.audio: можно клонировать свой голос, и агент будет разговаривать вашим голосом, или выбрать любой из сотен готовых голосов библиотеки. Достаточно вставить сюда ID голосовой модели (reference_id)."><i class="far fa-circle-question"></i></span></label>
        <select class="form-select" id="${ids.voice}" onchange="onFishVoiceChange(this, ${JSON.stringify(ids).replace(/"/g,'&quot;')})">${voiceOpts}</select>
        <div class="voice-preview" id="${ids.desc}">${fishVoicePreviewHtml(selVal, customId)}</div>
      </div>
      <div class="form-group" id="${ids.fvid}-wrap" style="${isPreset ? 'display:none' : ''}">
        <label class="form-label">Fish Voice ID</label>
        <input type="text" class="form-input" id="${ids.fvid}" value="${esc(customId)}" placeholder="e58b0d7efca34eb38d5c4985e378abcb">
        <div class="form-hint">На <a href="https://fish.audio/" target="_blank" rel="noopener">fish.audio</a> можно клонировать свой голос (агент будет говорить вашим голосом) или выбрать любой из сотен готовых. Вставьте сюда ID голосовой модели. Пустое поле — голос по умолчанию.</div>
      </div>
      <div class="form-group">
        <label class="form-label">Скорость голоса: <span id="${ids.spdv}">${spd}</span></label>
        <input type="range" id="${ids.spd}" min="0.5" max="1.5" step="0.1" value="${spd}" style="width:100%" oninput="document.getElementById('${ids.spdv}').textContent=this.value">
      </div>
      <div class="form-group">
        <label class="form-label">Режим синтеза</label>
        <select class="form-select" id="${ids.flat}">${latOpts}</select>
        <div class="form-hint">Быстрее — раньше начинает говорить, качественнее — ровнее интонация.</div>
      </div>`;
  }
  if(type==='cartesia'){
    const spd = (cur.voice_speed!=null) ? cur.voice_speed : 1.0;
    return `<div class="form-group">
        <label class="form-label">Cartesia Voice ID</label>
        <input type="text" class="form-input" id="${ids.vid}" value="${esc(cur.cartesia_voice_id||'')}" placeholder="a0e99841-438c-4a64-b679-ae501e7d6091">
        <div class="form-hint">ID голоса из <a href="https://play.cartesia.ai/" target="_blank">play.cartesia.ai</a></div>
      </div>
      <div class="form-group">
        <label class="form-label">Скорость голоса: <span id="${ids.spdv}">${spd}</span></label>
        <input type="range" id="${ids.spd}" min="0.5" max="1.5" step="0.1" value="${spd}" style="width:100%" oninput="document.getElementById('${ids.spdv}').textContent=this.value">
      </div>`;
  }
  const voices = (type==='gemini') ? GEMINI_VOICES : (type==='yandex') ? YANDEX_VOICES : (type==='cascade') ? CASCADE_VOICES : OPENAI_VOICES;
  let v = cur.voice || VOICE_DEFAULTS[type] || voices[0];
  // Старый голос Яндекса (marina, …): показываем голос LiveTTS того же пола, как и звучит во входящих
  if(type==='yandex' && !voices.includes(v)) v = YANDEX_LEGACY_MALE.includes(v) ? 'sergey' : 'sofia';
  const opts = voices.map(x=>{
    const g = GENDER_INFO[voiceMeta(type,x).gender] || GENDER_INFO.n;
    return `<option value="${x}" ${x===v?'selected':''}>${esc(voiceLabel(type, x))} · ${g.label.toLowerCase()}</option>`;
  }).join('');
  let silenceHtml = '';
  if(type==='yandex'){
    const sil = cur.silence_duration_ms || YANDEX_SILENCE_DEFAULT;
    const known = YANDEX_SILENCE_OPTIONS.some(o => o[0]===sil);
    const silOpts = YANDEX_SILENCE_OPTIONS.concat(known ? [] : [[sil, sil + ' мс']])
      .map(([ms,l]) => `<option value="${ms}" ${ms===sil?'selected':''}>${l}</option>`).join('');
    silenceHtml = `<div class="form-group">
      <label class="form-label">Пауза перед ответом</label>
      <select class="form-select" id="${ids.sil}">${silOpts}</select>
      <div class="form-hint">Сколько тишины агент ждёт после фразы собеседника, прежде чем ответить. Меньше пауза — быстрее ответ, но агент чаще перебивает, если человек задумался.</div>
    </div>`;
  }
  return `<div class="form-group">
      <label class="form-label">Голос</label>
      <select class="form-select" id="${ids.voice}" onchange="updateVoicePreview(this,'${ids.desc}','${type}')">${opts}</select>
      <div class="voice-preview" id="${ids.desc}">${voicePreviewHtml(type, v)}</div>
    </div>${silenceHtml}`;
}

// Считать выбранный голос в объект для тела запроса.
function readVoiceBody(type, ids){
  if(type==='fish'){
    const selEl = document.getElementById(ids.voice);
    const vidEl = document.getElementById(ids.fvid);
    const spdEl = document.getElementById(ids.spd);
    const latEl = document.getElementById(ids.flat);
    // Готовый голос — id из селекта; «Свой ID» — из поля (пусто → дефолт на бэке).
    const sel = selEl ? selEl.value : FISH_CUSTOM_VOICE;
    const voiceId = sel !== FISH_CUSTOM_VOICE ? sel : (vidEl ? vidEl.value.trim() : '');
    return {
      fish_voice_id: voiceId || null,
      voice_speed: spdEl ? (parseFloat(spdEl.value) || 1.0) : 1.0,
      fish_latency: latEl ? latEl.value : null,
    };
  }
  if(type==='cartesia'){
    const vidEl = document.getElementById(ids.vid);
    const spdEl = document.getElementById(ids.spd);
    return {
      cartesia_voice_id: vidEl ? (vidEl.value.trim() || null) : null,
      voice_speed: spdEl ? (parseFloat(spdEl.value) || 1.0) : 1.0,
    };
  }
  const vEl = document.getElementById(ids.voice);
  const body = { voice: vEl ? vEl.value : null };
  if(type==='yandex'){
    const sEl = document.getElementById(ids.sil);
    if(sEl) body.silence_duration_ms = parseInt(sEl.value, 10) || YANDEX_SILENCE_DEFAULT;
  }
  return body;
}

const I_VOICE_IDS = { voice:'i-voice', vid:'i-cartesia-voice-id', spd:'i-voice-speed', spdv:'i-voice-speed-val', desc:'i-voice-desc', fvid:'i-fish-voice-id', flat:'i-fish-latency', sil:'i-yandex-silence' };
const W_VOICE_IDS = { voice:'w-voice', vid:'w-cartesia-voice-id', spd:'w-voice-speed', spdv:'w-voice-speed-val', desc:'w-voice-desc', fvid:'w-fish-voice-id', flat:'w-fish-latency', sil:'w-yandex-silence' };

// ════════════════ ГОЛОСОВАЯ МОДЕЛЬ (смена типа в модалке настроек) ════════════════
// Смена типа пересоздаёт голосового ассистента на бэкенде (PUT /api/agent/ с
// assistant_type): база знаний, коннекторы, задачи и номера переносятся сами.
// TYPE_DEFS / loadWizardTariffs — из wizard.js (общее глобальное окружение).
let iSelectedType = null;
let iTariffs = null;

function iTypePriceLabel(type){
  const tf = iTariffs && iTariffs[type];
  if(!tf) return '';
  if(tf.own_key) return 'На вашем API-ключе, с кошелька не списывается';
  if(!tf.price_rub_per_min) return 'Бесплатно — платите только за связь';
  return `${tf.price_rub_per_min} ₽/мин с кошелька Voicyfy`;
}

function renderModelTypeCards(){
  const wrap = document.getElementById('i-model-type-group');
  if(!wrap) return;
  const cur = agentData.assistant_type || 'gemini';
  const defs = (typeof TYPE_DEFS !== 'undefined') ? TYPE_DEFS : [];
  wrap.innerHTML = defs.map(t => {
    const selected = iSelectedType === t.type;
    const price = iTypePriceLabel(t.type);
    const isCurrent = t.type === cur;
    const logo = (window.VF && VF.logo) ? `<div class="type-logo">${VF.logo(t.type, { size: 18 })}</div>` : '';
    return `<div class="type-card ${selected ? 'selected' : ''}" onclick="iSelectType('${t.type}')">
      <div class="type-radio"></div>${logo}
      <div class="type-info">
        <div class="type-name">${t.name}${isCurrent ? ' <span class="type-current">текущая</span>' : ''}</div>
        <div class="type-desc">${t.desc}</div>
        ${selected && price ? `<div class="type-key-status"><span class="key-pill ok"><i class="fas fa-wallet"></i> ${price}</span></div>` : ''}
      </div>
    </div>`;
  }).join('');
  const hint = document.getElementById('i-model-type-hint');
  if(hint) hint.textContent = iSelectedType && iSelectedType !== cur
    ? 'После сохранения голосовой ассистент будет пересоздан на новой модели: база знаний, коннекторы, задачи и номера перенесутся автоматически. Выберите голос ниже.'
    : 'Минуты связи при звонках оплачиваются с баланса телефонии.';
}

function iSelectType(type){
  if(iSelectedType === type) return;
  iSelectedType = type;
  renderModelTypeCards();
  const cur = agentData.assistant_type || 'gemini';
  // Голосовые настройки — текущие, если вернулись на текущую модель, иначе по умолчанию для новой
  const voiceState = type === cur
    ? { voice: agentData.voice, cartesia_voice_id: agentData.cartesia_voice_id, voice_speed: agentData.voice_speed, fish_voice_id: agentData.fish_voice_id, fish_latency: agentData.fish_latency, silence_duration_ms: agentData.silence_duration_ms }
    : {};
  document.getElementById('i-voice-group').innerHTML = voiceControlHtml(type, voiceState, I_VOICE_IDS);
}

// ════════════════ INSTRUCTIONS MODAL ════════════════
function openInstructionsModal(){
  iSelectedType = agentData.assistant_type || 'gemini';
  renderModelTypeCards();
  if(typeof loadWizardTariffs === 'function') loadWizardTariffs().then(t => { iTariffs = t || {}; renderModelTypeCards(); });
  document.getElementById('i-name').value = agentData.name || '';
  document.getElementById('i-additional_instructions').value = agentData.additional_instructions || '';
  document.getElementById('i-webhook_url').value = agentData.webhook_url || '';
  document.getElementById('i-voice_additional_instructions').value = agentData.voice_additional_instructions || '';
  document.getElementById('i-inbound_first_phrase').value = agentData.inbound_first_phrase || '';
  document.getElementById('i-voice-group').innerHTML = voiceControlHtml(
    agentData.assistant_type || 'gemini',
    {
      voice: agentData.voice,
      cartesia_voice_id: agentData.cartesia_voice_id,
      voice_speed: agentData.voice_speed,
      fish_voice_id: agentData.fish_voice_id,
      fish_latency: agentData.fish_latency,
      silence_duration_ms: agentData.silence_duration_ms,
    },
    I_VOICE_IDS
  );

  const ms = document.getElementById('i-orchestrator_model');
  ms.innerHTML = modelOptionsHtml(orchestratorModels);
  ms.value = agentData.orchestrator_model || (orchestratorModels[0]?.slug || '');
  ms.onchange = () => {
    const m = orchestratorModels.find(x => x.slug === ms.value);
    document.getElementById('i-model-desc').innerHTML = modelHintHtml(m);
  };
  ms.onchange();

  fillCallerIdSelect('i-caller-id');
  fillWorkingHours();

  // Публичный API — статус подгружаем асинхронно (не блокируем открытие модалки)
  const pubWrap = document.getElementById('i-public-access');
  if(pubWrap) pubWrap.innerHTML = '<div class="form-hint">Загрузка…</div>';
  loadPublicAccess();

  document.getElementById('instructions-modal-overlay').classList.remove('hidden');
}

function closeInstructionsModal(){
  document.getElementById('instructions-modal-overlay').classList.add('hidden');
}

async function saveInstructions(){
  const wh = readWorkingHours();
  if(!document.getElementById('i-wh-24')?.checked && wh.working_hours_start === wh.working_hours_end){
    showToast('Рабочие часы: начало и конец совпадают. Для работы без перерыва включите «Круглосуточно».', 'error');
    return;
  }
  const btn = document.getElementById('instructions-save-btn');
  btn.disabled = true;
  btn.innerHTML = '<div class="spinner" style="width:15px;height:15px;border-width:2px"></div> Сохранение...';

  const body = {
    name: document.getElementById('i-name').value || agentData.name,
    additional_instructions: document.getElementById('i-additional_instructions').value,
    webhook_url: document.getElementById('i-webhook_url').value.trim() || null,
    voice_additional_instructions: document.getElementById('i-voice_additional_instructions').value,
    inbound_first_phrase: document.getElementById('i-inbound_first_phrase').value.trim() || null,
    orchestrator_model: document.getElementById('i-orchestrator_model').value,
    default_caller_id: document.getElementById('i-caller-id').value || null,
    ...wh,
    ...readVoiceBody(iSelectedType || agentData.assistant_type || 'gemini', I_VOICE_IDS),
  };
  const curType = agentData.assistant_type || 'gemini';
  const typeChanged = !!iSelectedType && iSelectedType !== curType;
  if(typeChanged){
    const def = (typeof TYPE_DEFS !== 'undefined' && TYPE_DEFS.find(t => t.type === iSelectedType)) || { name: iSelectedType };
    const ok = confirm(`Сменить голосовую модель на «${def.name}»?\n\nГолосовой ассистент будет пересоздан на новой модели. База знаний, коннекторы, запланированные звонки и номера перепривяжутся автоматически.`);
    if(!ok){ btn.disabled = false; btn.innerHTML = '<i class="fas fa-check"></i> Сохранить'; return; }
    body.assistant_type = iSelectedType;
  }
  try {
    const r = await apiFetch(API + '/', { method: 'PUT', body: JSON.stringify(body) });
    if(r && r.status === 200){
      agentData = await r.json();
      renderAgentHeader();
      if(typeof renderDocsGrid === 'function') renderDocsGrid();
      if(typeof loadPhoneNumbers === 'function' && typeChanged) { try { loadPhoneNumbers(); } catch(e) {} }
      closeInstructionsModal();
      showToast(typeChanged ? 'Голосовая модель изменена, настройки сохранены' : 'Инструкции сохранены', 'success');
    } else {
      const err = await r?.json().catch(() => ({}));
      showToast(errText(err.detail), 'error');
    }
  } catch(e) {
    showToast('Ошибка сети', 'error');
  }
  btn.disabled = false;
  btn.innerHTML = '<i class="fas fa-check"></i> Сохранить';
}


// ════════════════ PUBLIC API ACCESS ════════════════
// Публичный HTTP-канал приёма заявок «сервер-к-серверу».
// Backend: GET/PUT /api/agent/public-access, POST /public-access/regenerate.
let publicAccessState = null;

async function loadPublicAccess(){
  try{
    const r = await apiFetch(API + '/public-access');
    if(!r || r.status !== 200){ renderPublicAccess(); return; }
    publicAccessState = await r.json();
  }catch(e){ publicAccessState = null; }
  renderPublicAccess();
}

function renderPublicAccess(){
  const wrap = document.getElementById('i-public-access');
  if(!wrap) return;
  const s = publicAccessState || {};
  const enabled = !!s.enabled;

  const toggleRow = `<div class="pub-row">
      <label class="form-label" style="margin:0">Приём заявок включён</label>
      <label class="switch"><input type="checkbox" ${enabled?'checked':''} onchange="togglePublicAccess(this.checked)"><span class="slider"></span></label>
    </div>`;

  if(!enabled){
    wrap.innerHTML = toggleRow +
      '<div class="form-hint">Выключено. Включите тумблер — появятся ссылка, секретный ключ и инструкция.</div>';
    return;
  }

  const url = s.endpoint_url || '';
  const key = s.api_key || '';
  const curl =
`curl -X POST "${url}" \\
  -H "X-Api-Key: ${key}" \\
  -H "Content-Type: application/json" \\
  -d '{"name":"Иван","phone":"+79991234567","comment":"хочу демо"}'`;

  wrap.innerHTML = toggleRow + `
    <div class="form-group">
      <label class="form-label">Ссылка для обращения</label>
      <div class="pub-copy-row">
        <input type="text" class="form-input" id="i-pub-url" value="${esc(url)}" readonly>
        <button class="btn btn-secondary" type="button" title="Скопировать" onclick="copyPublicField('i-pub-url')"><i class="fas fa-copy"></i></button>
      </div>
    </div>
    <div class="form-group">
      <label class="form-label">Секретный ключ</label>
      <div class="pub-copy-row">
        <input type="password" class="form-input" id="i-pub-key" value="${esc(key)}" readonly>
        <button class="btn btn-secondary" type="button" title="Показать/скрыть" onclick="togglePubKeyVisible()"><i class="fas fa-eye" id="i-pub-key-eye"></i></button>
        <button class="btn btn-secondary" type="button" title="Скопировать" onclick="copyPublicField('i-pub-key')"><i class="fas fa-copy"></i></button>
      </div>
      <div class="form-hint">Держите ключ в секрете — он даёт доступ к вашему агенту. <a href="#" onclick="regeneratePublicKey();return false;">Перевыпустить ключ</a> (старый сразу перестанет работать).</div>
    </div>
    <div class="form-group">
      <label class="form-label">Как обращаться</label>
      <div class="form-hint" style="margin-bottom:6px">POST-запрос на ссылку выше. Ключ — в заголовке <code>X-Api-Key</code> (или <code>Authorization: Bearer</code>). Тело — любой JSON или текст: агент сам разберёт, что в нём, и решит, что делать. Пример:</div>
      <pre class="pub-code">${esc(curl)}</pre>
    </div>`;
}

async function togglePublicAccess(want){
  try{
    const r = await apiFetch(API + '/public-access', { method:'PUT', body: JSON.stringify({ enabled: !!want }) });
    if(r && r.status === 200){
      publicAccessState = await r.json();
      renderPublicAccess();
      showToast(want ? 'Публичный приём включён' : 'Публичный приём выключен', 'success');
    } else {
      const err = await r?.json().catch(()=>({}));
      showToast(errText(err.detail), 'error');
      renderPublicAccess(); // откатить тумблер к фактическому состоянию
    }
  }catch(e){ showToast('Ошибка сети','error'); renderPublicAccess(); }
}

async function regeneratePublicKey(){
  if(!confirm('Перевыпустить секретный ключ? Старый ключ сразу перестанет работать.')) return;
  try{
    const r = await apiFetch(API + '/public-access/regenerate', { method:'POST' });
    if(r && r.status === 200){
      publicAccessState = await r.json();
      renderPublicAccess();
      showToast('Ключ перевыпущен','success');
    } else {
      const err = await r?.json().catch(()=>({}));
      showToast(errText(err.detail), 'error');
    }
  }catch(e){ showToast('Ошибка сети','error'); }
}

function togglePubKeyVisible(){
  const inp = document.getElementById('i-pub-key');
  const eye = document.getElementById('i-pub-key-eye');
  if(!inp) return;
  const show = inp.type === 'password';
  inp.type = show ? 'text' : 'password';
  if(eye) eye.className = show ? 'fas fa-eye-slash' : 'fas fa-eye';
}

async function copyPublicField(id){
  const inp = document.getElementById(id);
  if(!inp) return;
  const val = inp.value || '';
  try{
    if(navigator.clipboard && window.isSecureContext){
      await navigator.clipboard.writeText(val);
    } else {
      const prevType = inp.type; inp.type = 'text';
      inp.select(); inp.setSelectionRange(0, 99999);
      document.execCommand('copy');
      inp.type = prevType;
    }
    showToast('Скопировано','success');
  }catch(e){ showToast('Не удалось скопировать','error'); }
}


