/* ============================================================================
 * agent/wizard.js — Мастер создания агента (9 шагов) → /api/agent/create
 * Часть страницы /static/agent.html (Voicyfy Agent).
 * Классический скрипт (НЕ ES-модуль): функции и состояние — глобальные,
 * доступны между всеми файлами agent/*.js и из inline-onclick в разметке.
 * Подключается из agent.html. Документация: backend/static/agent/CLAUDE.md
 * ========================================================================== */

// ════════════════ WIZARD ════════════════
const TOTAL_STEPS = 8; // 0..7 (8 = creation)
let wizardStep = 0;
let wizardData = {};
let wizardUser = {};
let wizardTele = {};

function showWizard(){
  // Вариант A: перед мастером — обязательный обучающий модуль (5 слайдов).
  // Показывается ВСЕГДА при создании; «Пропустить» → сразу к шагам мастера.
  if(typeof startOnboarding === 'function'){
    startOnboarding(openWizardSteps);
  } else {
    openWizardSteps();
  }
}
function openWizardSteps(){
  document.getElementById('loading-screen').classList.add('hidden');
  document.getElementById('wizard-overlay').classList.remove('hidden');
  try{ wizardData = JSON.parse(localStorage.getItem('agent_wizard_v3')||'{}'); }catch(e){ wizardData={}; }
  wizardStep = 0;
  renderWizard();
}
function renderProgress(){
  const el = document.getElementById('wizard-progress');
  let h='';
  for(let i=0;i<TOTAL_STEPS;i++){ const c = i<wizardStep?'done':i===wizardStep?'active':''; h+=`<div class="w-dot ${c}"></div>`; if(i<TOTAL_STEPS-1) h+=`<div class="w-line ${i<wizardStep?'done':''}"></div>`; }
  el.innerHTML=h;
}

async function renderWizard(){
  if(!wizardTariffs){ loadWizardTariffs().then(()=>{ if(wizardStep===0) renderWizard(); }); }
  renderProgress();
  const c = document.getElementById('wizard-content');
  if(wizardStep===0){ await renderStep0(c); return; }
  if(wizardStep>=1 && wizardStep<=5){ renderDocStep(c); return; }
  if(wizardStep===6){ renderInstructionsStep(c); return; }
  if(wizardStep===7){ await renderModelStep(c); return; }
  if(wizardStep===8){ renderCreation(c); return; }
}

async function renderStep0(c){
  c.innerHTML = '<h2>Создание агента</h2><p class="wz-lead">Загрузка...</p>';
  const [ur, tr] = await Promise.all([ apiFetch('/api/users/me'), apiFetch('/api/telephony/status').catch(()=>null) ]);
  wizardUser = ur && ur.status===200 ? await ur.json() : {};
  wizardTele = tr && tr.status===200 ? await tr.json() : { is_verified:false };
  if(!wizardData.assistant_type) wizardData.assistant_type='gemini';
  drawStep0(c);
}

function keyState(type){
  // ✅ v6.0: свои ключи больше не обязательны — при их отсутствии работает
  // серверный ключ Voicyfy, минуты списываются с кошелька по тарифу модели.
  const u = wizardUser || {};
  const own = {
    gemini: !!u.has_gemini_api_key,
    openai: !!u.has_api_key,
    yandex: false, // Яндекс только на ключе платформы — модель всегда по тарифу
    cascade: false,
    fish: false, // ключ Fish всегда серверный — модель всегда по тарифу
    cartesia: !!(u.has_api_key && u.has_cartesia_api_key),
  };
  if(!(type in own)) return { ok:false, missing:[], own:false };
  return { ok:true, missing:[], own: own[type] };
}

const TYPE_DEFS = [
  { type:'gemini', name:'Gemini Voice', desc:'Быстрая и экономичная модель — рекомендуем для старта.' },
  { type:'cascade', name:'Cascade', desc:'Лучшее русское звучание. Бесплатно — платите только за связь.' },
  { type:'fish', name:'Fish Audio', desc:'Премиальный русский синтез: OpenAI ведёт диалог, Fish озвучивает.' },
  { type:'yandex', name:'Yandex SpeechKit', desc:'Яндекс Realtime Max: живые голоса с интонацией, российская инфраструктура.' },
  { type:'openai', name:'OpenAI GPT-Live', desc:'gpt-live-1 — живой диалог премиум-качества.' },
];

let wizardTariffs = null, wizardTariffsLoading = false;
function loadWizardTariffs(){
  if(wizardTariffs) return Promise.resolve(wizardTariffs);
  if(wizardTariffsLoading) return Promise.resolve({});
  wizardTariffsLoading = true;
  return apiFetch('/api/wallet/tariffs/me').then(r => r && r.ok ? r.json() : null).then(d => {
    wizardTariffs = {};
    ((d && d.tariffs) || []).forEach(t => { wizardTariffs[t.code] = t; });
    return wizardTariffs;
  }).catch(() => { wizardTariffs = {}; return wizardTariffs; });
}

function drawStep0(c){
  const sel = wizardData.assistant_type;
  const tele = wizardTele.is_verified;
  const cards = TYPE_DEFS.map(t => {
    const ks = keyState(t.type);
    const selected = sel===t.type;
    let keyHtml='';
    if(selected){
      const tf = wizardTariffs && wizardTariffs[t.type];
      const price = ks.own ? 'На вашем API-ключе, с кошелька не списывается' : (tf ? (tf.price_rub_per_min ? `${tf.price_rub_per_min} ₽/мин с кошелька Voicyfy` : 'Бесплатно') : 'Минуты списываются с кошелька Voicyfy');
      keyHtml += `<div class="type-key-status"><span class="key-pill ok"><i class="fas fa-wallet"></i> ${price}</span></div>`;
      keyHtml += `<div class="form-hint" style="margin-top:8px">Минуты связи при звонках оплачиваются с баланса телефонии.</div>`;
    }
    const logo = (window.VF && VF.logo) ? `<div class="type-logo">${VF.logo(t.type, { size: 18 })}</div>` : '';
    return `<div class="type-card ${selected?'selected':''}" onclick="selectType('${t.type}')">
      <div class="type-radio"></div>${logo}
      <div class="type-info"><div class="type-name">${t.name}</div><div class="type-desc">${t.desc}</div>${keyHtml}</div>
    </div>`;
  }).join('');

  const teleBanner = tele
    ? `<div class="tele-banner ok"><i class="fas fa-circle-check"></i> Телефония подключена и верифицирована</div>`
    : `<div class="tele-banner bad"><i class="fas fa-triangle-exclamation"></i> <span>Телефония не верифицирована. Без верифицированной телефонии агент не сможет звонить.</span><a class="btn btn-primary btn-sm" href="/static/telephony.html">Настроить телефонию</a></div>`;

  const ks = keyState(sel);
  const canNext = sel && ks.ok && tele;

  c.innerHTML = `<h2>Создание агента</h2><p class="wz-lead">Ваш ИИ-сотрудник: принимает и совершает звонки, переписывается в мессенджерах и помнит всю историю общения с каждым клиентом. Выберите голосовую модель — ею агент будет говорить в звонках.</p>
    <div class="wz-channels"><span><i class="fas fa-phone-volume"></i> Входящие и исходящие</span><span><i class="fab fa-telegram"></i> Telegram</span><span><i class="fas fa-comment-dots"></i> MAX</span><span><i class="fas fa-comment-sms"></i> SMS</span></div>
    ${cards}
    ${teleBanner}
    <div class="wizard-actions"><div></div><button class="btn btn-primary" ${canNext?'':'disabled'} onclick="wizardStep=1;renderWizard()">Далее <i class="fas fa-arrow-right"></i></button></div>`;
}

function selectType(t){ wizardData.assistant_type=t; wizardData.voice=null; wizardData.cartesia_voice_id=null; wizardData.voice_speed=null; wizardData.fish_voice_id=null; wizardData.fish_latency=null; wizardData.silence_duration_ms=null; persistWizard(); drawStep0(document.getElementById('wizard-content')); }

async function saveWizardKeys(type){
  const ks = keyState(type);
  const body = {};
  ks.missing.forEach(m => { const v=document.getElementById('wk-'+m.field)?.value.trim(); if(v) body[m.field]=v; });
  if(!Object.keys(body).length){ showToast('Введите ключ','error'); return; }
  const r = await apiFetch('/api/users/me', { method:'PUT', body:JSON.stringify(body) });
  if(!r || r.status!==200){ showToast('Ошибка сохранения ключа','error'); return; }
  const ur = await apiFetch('/api/users/me');
  wizardUser = ur && ur.status===200 ? await ur.json() : wizardUser;
  drawStep0(document.getElementById('wizard-content'));
  showToast('Ключ сохранён','success');
}

const WIZ_DOCS = [ null,
  { key:'doc_who_am_i', title:'Кто мы', hint:'Опишите компанию: название, сфера, чем отличаетесь, адрес и часы работы, если важны клиентам.', ph:'Клиника: мы — медцентр «Здоровье» в Казани, работаем ежедневно с 8 до 21...\nПродажи: мы — «Ромашка», продаём CRM для малого бизнеса...' },
  { key:'doc_who_we_call', title:'С кем общаемся', hint:'Ваши клиенты: кто звонит и пишет вам или кому звоните вы, с какими задачами, частые вопросы и возражения.', ph:'Клиника: пациенты, которые звонят записаться к врачу и уточнить цены...\nПродажи: руководители отделов продаж в компаниях от 20 человек...' },
  { key:'doc_how_we_talk', title:'Как говорим', hint:'Стиль общения и имя агента.', ph:'Дружелюбно, кратко, без давления...', extra:true },
  { key:'doc_what_we_offer', title:'Что предлагаем', hint:'Услуги или продукты, цены, акции — то, о чём агент рассказывает клиентам.', ph:'Клиника: приём терапевта — 2 500 ₽, анализы...\nПродажи: тариф «Старт» — 5 000 ₽/мес...' },
  { key:'doc_rules_and_goals', title:'Правила и цели', hint:'Что считать успехом, как вести клиента дальше, чего не делать, когда передать человеку.', ph:'Клиника: записать на приём, за час до визита уточнить, придёт ли пациент...\nПродажи: назначить встречу, не больше 3 попыток дозвона...' },
];
function renderDocStep(c){
  const s = WIZ_DOCS[wizardStep];
  c.innerHTML = `<h2>Шаг ${wizardStep}: ${s.title}</h2><p class="wz-lead">${s.hint}</p>
    ${s.extra?`<div class="form-group"><label class="form-label">Имя агента *</label><input type="text" class="form-input" id="w-name" value="${esc(wizardData.name||'')}" placeholder="Алина"></div>`:''}
    <div class="form-group"><textarea class="form-textarea" id="w-ta" rows="6" placeholder="${esc(s.ph)}">${esc(wizardData[s.key]||'')}</textarea></div>
    <div class="wizard-actions"><button class="btn btn-secondary" onclick="wizardBack()"><i class="fas fa-arrow-left"></i> Назад</button><button class="btn btn-primary" onclick="wizardNextDoc()">Далее <i class="fas fa-arrow-right"></i></button></div>`;
}
function saveDocStep(){
  const s = WIZ_DOCS[wizardStep];
  const ta = document.getElementById('w-ta'); if(ta) wizardData[s.key]=ta.value;
  const nm = document.getElementById('w-name'); if(nm) wizardData.name=nm.value;
  persistWizard();
}
function wizardNextDoc(){
  saveDocStep();
  const s = WIZ_DOCS[wizardStep];
  if(!(wizardData[s.key]||'').trim()){ showToast('Заполните поле','error'); return; }
  if(wizardStep===3 && !(wizardData.name||'').trim()){ showToast('Укажите имя агента','error'); return; }
  wizardStep++; renderWizard();
}
function wizardBack(){
  if(wizardStep>=1 && wizardStep<=5) saveDocStep();
  if(wizardStep===6){ const ta=document.getElementById('w-instr'); if(ta){ wizardData.additional_instructions=ta.value; persistWizard(); } }
  if(wizardStep>0){ wizardStep--; renderWizard(); }
}

function renderInstructionsStep(c){
  c.innerHTML = `<h2>Инструкции для оркестратора</h2><p class="wz-lead">Опционально. Правила для текстового мозга-оркестратора: как планировать звонки и сообщения, как вести клиентов. В живом телефонном разговоре НЕ используются — для этого поле инструкций голосового агента на следующем шаге.</p>
    <div class="form-group"><textarea class="form-textarea" id="w-instr" rows="6" placeholder="Например: «перед первым контактом проверяй дубли», «не звони и не пиши в выходные», «за час до записи напоминай клиенту».">${esc(wizardData.additional_instructions||'')}</textarea></div>
    <div class="wizard-actions"><button class="btn btn-secondary" onclick="wizardBack()"><i class="fas fa-arrow-left"></i> Назад</button><button class="btn btn-primary" onclick="wizardNextInstr()">Далее <i class="fas fa-arrow-right"></i></button></div>`;
}
function wizardNextInstr(){ const ta=document.getElementById('w-instr'); wizardData.additional_instructions=ta?ta.value:''; persistWizard(); wizardStep=7; renderWizard(); }

async function renderModelStep(c){
  if(!orchestratorModels.length){ const r=await apiFetch(API+'/orchestrator-models'); if(r&&r.status===200){ const d=await r.json(); orchestratorModels=d.models||[]; if(!wizardData.orchestrator_model) wizardData.orchestrator_model=d.default; } }
  if(!wizardData.orchestrator_model && orchestratorModels.length){ const def=orchestratorModels.find(m=>m.is_default); wizardData.orchestrator_model = def?def.slug:orchestratorModels[0].slug; }
  c.innerHTML = `<h2>Модель и голос</h2><p class="wz-lead">Модель оркестратора управляет агентом: ставит задачи, планирует звонки и сообщения, разбирает разговоры, отвечает вам в чате. Голос — то, чем агент говорит в звонке. Биллинг включён в подписку Voicyfy.</p>
    <div class="form-group"><label class="form-label">Модель</label><select class="form-select" id="w-model">${modelOptionsHtml(orchestratorModels, wizardData.orchestrator_model)}</select><div class="form-hint" id="w-model-desc"></div></div>
    ${voiceControlHtml(wizardData.assistant_type || 'gemini', { voice: wizardData.voice, cartesia_voice_id: wizardData.cartesia_voice_id, voice_speed: wizardData.voice_speed, fish_voice_id: wizardData.fish_voice_id, fish_latency: wizardData.fish_latency, silence_duration_ms: wizardData.silence_duration_ms }, W_VOICE_IDS)}
    <div class="form-group"><label class="form-label">Инструкции для голосового агента</label><textarea class="form-textarea" id="w-voice-instr" rows="4" placeholder="Например: «говори коротко, не дави», «если спросят про цену — назови диапазон».">${esc(wizardData.voice_additional_instructions||'')}</textarea><div class="form-hint">Правила поведения именно в живом разговоре по телефону. Опционально.</div></div>
    <div class="wizard-actions"><button class="btn btn-secondary" onclick="wizardBack()"><i class="fas fa-arrow-left"></i> Назад</button><button class="btn btn-primary" onclick="submitCreate()"><i class="fas fa-rocket"></i> Создать агента</button></div>`;
  const ms=document.getElementById('w-model'); const upd=()=>{ const m=orchestratorModels.find(x=>x.slug===ms.value); document.getElementById('w-model-desc').innerHTML=modelHintHtml(m); wizardData.orchestrator_model=ms.value; persistWizard(); }; ms.onchange=upd; upd();
}

function submitCreate(){
  Object.assign(wizardData, readVoiceBody(wizardData.assistant_type || 'gemini', W_VOICE_IDS));
  const vi=document.getElementById('w-voice-instr'); if(vi) wizardData.voice_additional_instructions=vi.value;
  persistWizard();
  wizardStep=8; renderWizard();
}

async function renderCreation(c){
  const typeName = { gemini:'Gemini', openai:'OpenAI', cartesia:'Cartesia', yandex:'Yandex', cascade:'Cascade', fish:'Fish' }[wizardData.assistant_type]||'';
  c.innerHTML = `<h2>Создание агента</h2><p class="wz-lead">Настройка вашего агента...</p>
    <ul class="creation-list">
      <li class="creation-item pending" id="cr-docs"><div class="creation-icon"></div>Сохранение документов</li>
      <li class="creation-item pending" id="cr-voice"><div class="creation-icon"></div>Создание голосового агента (${typeName})</li>
      <li class="creation-item pending" id="cr-act"><div class="creation-icon"></div>Активация</li>
    </ul>
    <div id="cr-error" style="display:none;margin-top:16px;padding:12px;background:var(--red-light);color:var(--red);border-radius:10px;font-size:13px"></div>
    <div id="cr-success" style="display:none;margin-top:20px;text-align:center"><button class="btn btn-primary" onclick="location.reload()"><i class="fas fa-arrow-right"></i> Открыть агента</button></div>
    <div id="cr-back" style="display:none;margin-top:16px;text-align:center"><button class="btn btn-secondary" onclick="wizardStep=7;renderWizard()">Назад</button></div>`;
  await anim('cr-docs');
  const body = {
    name: wizardData.name||'Агент', assistant_type: wizardData.assistant_type,
    doc_who_am_i: wizardData.doc_who_am_i||'', doc_who_we_call: wizardData.doc_who_we_call||'',
    doc_how_we_talk: wizardData.doc_how_we_talk||'', doc_what_we_offer: wizardData.doc_what_we_offer||'',
    doc_rules_and_goals: wizardData.doc_rules_and_goals||'', additional_instructions: wizardData.additional_instructions||null,
    voice_additional_instructions: wizardData.voice_additional_instructions||null,
    orchestrator_model: wizardData.orchestrator_model||null,
    voice: wizardData.voice||null,
    cartesia_voice_id: wizardData.cartesia_voice_id||null,
    voice_speed: wizardData.voice_speed||null,
    fish_voice_id: wizardData.fish_voice_id||null,
    fish_latency: wizardData.fish_latency||null,
    silence_duration_ms: wizardData.silence_duration_ms||null,
  };
  try{
    const r = await apiFetch(API + '/create', { method:'POST', body:JSON.stringify(body) });
    if(r && (r.status===200||r.status===201)){
      const created = await r.json().catch(()=>({}));
      if(created && created.id) localStorage.setItem('agent_current_id', created.id);
      done('cr-docs'); await anim('cr-voice'); done('cr-voice'); await anim('cr-act'); done('cr-act');
      localStorage.removeItem('agent_wizard_v3');
      const succ = document.getElementById('cr-success');
      succ.style.display='block';
      // Тестовый период (3 дня + 1 500 кредитов) — только при создании первого агента
      // (trial_notice). Повторно ничего не пишем: без доступа бэкенд не дал бы создать агента (402).
      if(created.trial_notice){
        const note = document.createElement('div');
        note.style.cssText = 'margin-top:12px;font-size:13.5px;color:var(--hint)';
        note.innerHTML = '🎉 Вам доступен бесплатный <b>тестовый период на 3 дня</b> и <b>1 500 кредитов</b> для теста оркестратора. После теста агент доступен на тарифах <b>Agent</b> или <b>Profi</b> (включают кредиты).';
        succ.appendChild(note);
      }
      const tip = document.createElement('div');
      tip.className = 'wz-tip';
      tip.innerHTML = '<i class="fas fa-phone-volume"></i><div>Чтобы агент принимал входящие звонки, привяжите к нему номер в разделе <a href="/static/telephony.html">Телефония</a>. Исходящие звонки и сообщения работают сразу.</div>';
      succ.appendChild(tip);
    } else {
      const err = await r?.json().catch(()=>({}));
      document.getElementById('cr-error').style.display='block';
      document.getElementById('cr-error').textContent = errText(err.detail);
      document.getElementById('cr-back').style.display='block';
    }
  }catch(e){
    document.getElementById('cr-error').style.display='block';
    document.getElementById('cr-error').textContent='Ошибка сети: '+e.message;
    document.getElementById('cr-back').style.display='block';
  }
}
function anim(id){ return new Promise(r=>{ const el=document.getElementById(id); if(el) el.querySelector('.creation-icon').innerHTML='<div class="spinner"></div>'; setTimeout(r,650); }); }
function done(id){ const el=document.getElementById(id); if(el){ el.classList.remove('pending'); el.classList.add('done'); el.querySelector('.creation-icon').innerHTML='<i class="fas fa-check"></i>'; } }

function persistWizard(){ localStorage.setItem('agent_wizard_v3', JSON.stringify(wizardData)); }


