require(Modules.ASR);
require(Modules.Silero);
require(Modules.OpenAI);

/*
 * Voximplant OUTBOUND Fish Script v2.1 — full cascade
 * ====================================================================
 * v2.1 — тишина в трубке: агент договорил (speech_done), абонент молчит
 * SILENCE_PROMPT_MS (5 с) → «Алло, вы здесь?», ещё 5 с после конца
 * переспроса → «Алло, вы меня слышите?», ещё 5 с → короткое прощание и
 * hangup. Молчание — нет СЛОВ от абонента: звук без текста ASR (шум)
 * держит отсчёт не дольше 2 с. Ответ абонента обнуляет счётчик. Страховка —
 * 60 с без слов абонента и работы модели → прощание. Блок «ТИШИНА В ТРУБКЕ»
 * одинаковый во входящем и исходящем.
 * Конец речи агента: прокси шлёт speech_done после каждой паузы Fish (длинный
 * ответ идёт кусками), speech_started снова считает агента говорящим и
 * отменяет hangup / снятие защиты приветствия, запланированные по прошлому
 * куску. Нужен прокси с честным remaining_ms (handler_fish_tts, ветка 2911-2026).
 *
 * Тот же каскад, что в inbound_fish v2.1 (ASR → LLM → TTS, каждое звено своё):
 *
 *   звонок ─┬─► ASR Voximplant (Yandex v2 / Deepgram, interim) ── текст
 *           └─► Silero VAD (тишина VAD_SILENCE_MS) ────────────── конец реплики
 *                        │
 *                        ▼  реплика целиком
 *        /ws/fish/llm/{id} (прокси Voicyfy) ──► LLM_MODEL (стрим текста)
 *                        │  дельты текста
 *                        ▼
 *     /ws/fish/tts/{id} (прокси Voicyfy) ──► Fish Audio ──► PCM в звонок
 *
 * LLM-часть, ASR/VAD, перебивания и Fish-часть — копия inbound_fish.js
 * (правьте оба сценария вместе). v1.x работал на OpenAI Realtime.
 *
 * Отличия исходящего от входящего:
 *
 *   1. Конфиг берётся по assistant_id из customData
 *      (/api/telephony/outbound-config), а не по номеру.
 *   2. Сокеты к прокси синтеза и модели поднимаются ДО callPSTN — пока идут
 *      гудки. Прогрев модели (system + приветствие + «Алло») уходит тогда же:
 *      к моменту первой реплики абонента соединения уже тёплые.
 *   3. Мьют: первые MUTE_DURATION мс после Connected аудио абонента не идёт
 *      в ASR/VAD. Шлюзы операторов часто отдают в начале щелчки и обрывки
 *      гудка, а «Алло?» на снятии трубки отвечать не нужно — звучит
 *      приветствие.
 *   4. Приветствие не перебивается: пока оно звучит (до speech_done от
 *      прокси), речь абонента не обрывает озвучку. Ответ на реплику,
 *      сказанную поверх приветствия, встаёт в очередь синтеза следом.
 *   5. Контекст звонка из customData: имя контакта, задача звонка и её
 *      описание дописываются в system-промпт, а custom_greeting (первая
 *      фраза от PreCall-оркестратора агента обзвона) заменяет приветствие
 *      из конфига. В конфиге ассистента этого быть не может: один голос
 *      обзванивает разных людей по разным поводам.
 */

// ============================================================================
// КОНСТАНТЫ (крутить здесь, логику не трогать)
// ============================================================================
var ASR_PROVIDER     = "yandex";       // "yandex" | "deepgram"
var LLM_TRANSPORT    = "proxy";        // "proxy" — наш сокет /ws/fish/llm/{id} (первый токен ~0.6 с); "connector" — клиент Chat Completions Voximplant (давал 1.1–4.2 с)
var LLM_MODEL        = "deepseek/deepseek-v4.1-flash"; // через OpenRouter (Together): первый токен ~0.3 с против ~0.86 с у gpt-6-luna; откат — "gpt-6-luna"
var LLM_CONNECTOR_MODEL = "gpt-6-luna";  // коннектор Voximplant ходит только в OpenAI — модель для LLM_TRANSPORT = "connector"
var LLM_REASONING    = "none";         // reasoning_effort: none — без рассуждений (у luna: none/low/medium/high/xhigh, minimal нет); null — не передавать
var LLM_SERVICE_TIER = "priority";     // приоритетная обработка OpenAI: первый токен ~0.57 с против ~0.88 с, цена x2 (~0.1 ₽ на звонок); null — обычная
var FAIL_PHRASE      = "Извините, у нас технические неполадки. Пожалуйста, перезвоните чуть позже.";
var VAD_SILENCE_MS   = 500;            // тишина, после которой реплика закончена
var VAD_THRESHOLD    = 0.5;
var VAD_SPEECH_PAD_MS = 30;
var SUBMIT_SETTLE_MS = 50;             // ждём хвост текста от ASR после тишины (на проде текст готов раньше)
var EMPTY_TEXT_WAIT_MS = 900;          // сколько ждать текст, если ASR ещё молчит
var BARGE_IN_MIN_MS  = 300;            // речь поверх агента короче — не перебивание
var FIRST_FLUSH_MIN  = 18;             // ранний flush первого предложения реплики («Здравствуйте, слушаю.» — уже отдельным куском)
var FIRST_CLAUSE_MIN = 18;             // ...или первой части фразы до запятой/тире, если она не короче
var TEXT_BATCH_MIN   = 40;             // копим дельты до этой длины перед отправкой
var LLM_WARMUP       = true;           // прогрев: пока идут гудки, шлём модели «Алло» с тем же промптом и выбрасываем ответ
var WARMUP_MAX_TOKENS = 16;            // ответ прогрева не нужен — режем сразу
var TTS_WATCHDOG_MS  = 4000;           // нет звука после отправки текста → тревога
var GREETING_GUARD_MS = 30000;         // потолок ожидания конца приветствия
var HANGUP_GUARD_MS  = 15000;          // потолок ожидания конца прощания
var HANGUP_TAIL_MS   = 250;            // запас после remaining_ms перед hangup
var TTS_REOPEN_MAX   = 2;              // попыток переоткрыть сокет к прокси
var LLM_FAIL_MAX     = 2;              // неудачных ходов подряд до извинения и hangup
var LLM_RETRY_DELAY_MS = 300;          // пауза перед повтором хода после ошибки
var LLM_STUCK_MS     = 20000;          // ответ не закрылся за это время — сброс
var LLM_PROXY_OPEN_MS = 5000;          // ждать открытия сокета к прокси модели
var SILENCE_PROMPT_MS = 5000;          // тишина в трубке до «Алло, вы здесь?», между переспросами и до прощания; 0 — выключено
var SILENCE_TICK_MS  = 200;            // шаг проверки тишины
var SILENCE_NOISE_HOLD_MS = 2000;      // звук без текста ASR держит отсчёт не дольше (дальше — шум)
var SILENCE_MAX_MS   = 60000;          // ни одного слова от абонента столько — прощаемся в любом случае
var SILENCE_PROMPTS  = { ru: ["Алло, вы здесь?", "Алло, вы меня слышите?"],
                         en: ["Hello, are you there?", "Hello, can you hear me?"] };
var SILENCE_FAREWELL = { ru: "К сожалению, вас не слышно. До свидания!",
                         en: "Sorry, I can't hear you. Goodbye!" };

// ============================================================================
// ГЛОБАЛЬНЫЕ ПЕРЕМЕННЫЕ ДЛЯ БИЛЛИНГА
// ============================================================================
var call_session_history_id = null;
var record_url = null;
var call_cost = 0;
var call_duration = 0;
var asr_cost = 0;
var record_cost = 0;

VoxEngine.addEventListener(AppEvents.Started, async function(e) {
    call_session_history_id = e.sessionId;
    Logger.write("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━");
    Logger.write("🚀 APP STARTED (OUTBOUND Fish v2.1 cascade)");
    Logger.write("🔑 Session History ID: " + call_session_history_id);
    Logger.write("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━");

    var call = null;

    // ── Состояние сценария ──────────────────────────────────────────────────
    var callAnswered = false;    // абонент снял трубку (Connected)
    var isInterrupted = false;
    var isHangingUp = false;

    // ── Распознавание и VAD ─────────────────────────────────────────────────
    var asr = null;
    var vad = null;
    var userSpeaking = false;
    var speechSeg = 0;           // номер сегмента речи по VAD
    var turnFinal = "";          // финальные куски ASR текущей реплики
    var turnInterim = "";        // текущий interim ASR
    var submitTimer = null;
    var submitWaitStarted = 0;
    var bargeTimer = null;
    var submitted = null;        // последняя отправленная реплика {seg, text, item, dialogEntry}
    var retractedText = "";      // кусок, который retract вернул в реплику (ждём его поздний финал ASR)

    // ── LLM ─────────────────────────────────────────────────────────────────
    var llm = null;
    var llmFailures = 0;         // неудачных ходов подряд
    var llmFailedHard = false;   // модель недоступна — только прощаемся
    var llmBusy = false;         // ответ модели в процессе
    var llmDiscard = false;      // остаток текущего ответа игнорируем
    var llmWarmup = false;       // идёт прогревочный запрос
    var llmPending = false;      // после закрытия ответа нужен новый запрос
    var llmStuckTimer = null;
    var mWarmupSent = 0;
    var llmReasoning = LLM_REASONING;
    var llmServiceTier = LLM_SERVICE_TIER;
    var toolsInFlight = 0;
    var history = [];            // сообщения диалога (без system)
    var needsFollowUp = false;   // после функций нужен ответ модели
    var lastTurnMessages = null; // сообщения последнего запроса (для повтора)
    var respText = "";           // текст текущего ответа (ContentDelta)
    var respChunkText = "";      // он же из сырых чанков — запасной источник
    var respToolCalls = {};      // вызовы функций текущего ответа по index
    var respFinished = false;
    var greetingInput = null;    // разовые сообщения вместо истории (приветствие, повтор)

    // ── Сокет к прокси синтеза ──────────────────────────────────────────────
    var ttsSocket = null;
    var ttsOpen = false;
    var ttsAttached = false;     // sendMediaTo(call) уже вызван
    var ttsQueue = [];           // текст, накопленный до открытия сокета
    var ttsFlushQueued = false;  // в очереди есть незакрытая реплика
    var ttsReopens = 0;
    var ttsMediaAccepted = false;  // пришёл ли MEDIA_STARTED (StartEvent принят)
    var agentTextPending = false;  // текст ушёл в синтез, speech_done ещё не было
    var agentAudioEndAt = 0;       // когда доиграет буфер Voximplant

    // ── Состояние текущей реплики ассистента ────────────────────────────────
    var turnFullText = "";
    var turnStarted = false;     // в TTS по этой реплике что-то уже уходило
    var firstFlushDone = false;  // ранний flush первого предложения сделан
    var deltaBuffer    = "";     // дельты, ещё не ушедшие в синтез
    var audioConfirmed = false;  // прокси подтвердил начало звука

    // ── Watchdog / завершение по прощанию ───────────────────────────────────
    var watchdogTimer = null;
    var watchdogDisabled = false;
    var hangupAfterSpeech = false;
    var hangupGuardTimer = null;
    var hangupSpeechTimer = null;  // hangup через remaining_ms после speech_done (отменяет speech_started)

    // ── Тишина в трубке ─────────────────────────────────────────────────────
    var silenceTimer = null;     // тикер проверки тишины
    var silenceMs = 0;           // накоплено тишины в текущем окне
    var silenceLastTick = 0;
    var noiseSince = 0;          // с какого момента в окне звук без текста (0 — не было)
    var lastUserTextAt = 0;      // последний текст ASR от абонента (для SILENCE_MAX_MS)
    var lastAgentWorkAt = 0;     // последний раз, когда модель/функции работали (для SILENCE_MAX_MS)
    var silencePrompts = 0;      // переспросов подряд без ответа абонента

    // ── Приветствие и мьют ──────────────────────────────────────────────────
    var greetingPending = false;   // приветствие ещё звучит — не перебиваем
    var greetingGuardTimer = null;
    var greetingDoneTimer = null;  // снятие защиты через remaining_ms после speech_done (отменяет speech_started)
    var greetingSentAt = 0;
    var audioLinked = false;       // аудио абонента подключено к ASR/VAD
    var muteTimer = null;

    // ── Метрики ─────────────────────────────────────────────────────────────
    var mVadStop = 0, mReqSent = 0, mFirstDelta = 0, mFirstText = 0;
    var stats = { turns: 0, bargeIns: 0, retracts: 0, corrections: 0, dropped: 0, silencePrompts: 0, silenceHangup: false,
                  inputTokens: 0, cachedTokens: 0, outputTokens: 0 };

    // ── Структурированный диалог ────────────────────────────────────────────
    var userMessageBuffer = "";
    var assistantMessageBuffer = "";
    var dialogLog = [];
    var lastFunctionResult = null;
    var logCounter = 0;

    // =========================================================================
    // ПАРСИНГ customData
    // =========================================================================
    var callData;
    try {
        callData = JSON.parse(VoxEngine.customData());
    } catch (err) {
        Logger.write("❌ Failed to parse custom data: " + err);
        VoxEngine.terminate();
        return;
    }

    var PHONE_NUMBER          = callData.phone_number;
    var ASSISTANT_ID          = callData.assistant_id;
    var CALLER_ID             = callData.caller_id || "+1234567890";
    var MUTE_DURATION         = callData.mute_duration_ms !== undefined ? callData.mute_duration_ms : 3000;
    var FIRST_PHRASE_OVERRIDE = callData.first_phrase || null;

    // Контекст звонка от бэкенда (агент обзвона / задача из CRM). Приезжает в
    // script_custom_data — см. voximplant_partner.start_outbound_call.
    // custom_greeting — первая фраза, которую сочинил PreCall-оркестратор для
    // конкретного контакта; она приоритетнее приветствия из конфига.
    var CONTACT_NAME     = callData.contact_name || "";
    var TASK_TITLE       = callData.task_title || "";
    var TASK_DESCRIPTION = callData.task_description || "";
    var API_TASK         = callData.task || "";
    var CUSTOM_GREETING  = callData.custom_greeting || "";

    if (!PHONE_NUMBER || !ASSISTANT_ID) {
        Logger.write("❌ Missing required parameters: phone_number or assistant_id");
        VoxEngine.terminate();
        return;
    }

    var caller_number = "OUTBOUND: " + PHONE_NUMBER;
    var chat_id       = 'vox_' + Math.random().toString(36).substring(2, 15);
    var call_id       = null;

    // ── Конфиг ──────────────────────────────────────────────────────────────
    var CONFIG = null;
    var GREETING = null;
    var INSTRUCTIONS = "";
    var functionNameToIdMap = {};

    var CONFIG_URL    = "https://voicyfy.ru/api/telephony/outbound-config?assistant_id=" + ASSISTANT_ID;
    var FUNCTIONS_URL = "https://voicyfy.ru/api/voximplant/functions/execute";
    var LOG_URL       = "https://voicyfy.ru/api/voximplant/log";

    Logger.write("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━");
    Logger.write("📞 OUTBOUND CALL (Fish v2.1 cascade)");
    Logger.write("   To: " + PHONE_NUMBER);
    Logger.write("   Caller ID: " + CALLER_ID);
    Logger.write("   Assistant: " + ASSISTANT_ID);
    Logger.write("   Session ID: " + call_session_history_id);
    Logger.write("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━");

    // =========================================================================
    // ФУНКЦИЯ ЛОГИРОВАНИЯ ДИАЛОГА НА БЕКЕНД
    // =========================================================================
    async function sendConversationLog(isFinal) {
        try {
            logCounter++;
            Logger.write("📤 SENDING LOG #" + logCounter + (isFinal ? " (FINAL)" : "") +
                " — dialog turns: " + dialogLog.length);

            var payload = {
                assistant_id: ASSISTANT_ID,
                chat_id: chat_id,
                call_id: call_id,
                caller_number: caller_number,
                type: "conversation",
                data: {
                    user_message: userMessageBuffer,
                    assistant_message: assistantMessageBuffer,
                    function_result: lastFunctionResult,
                    dialog: dialogLog
                }
            };

            if (isFinal) {
                if (record_url)              payload.record_url = record_url;
                if (call_session_history_id) payload.call_session_history_id = String(call_session_history_id);
                // Fallback-стоимость: то, что видно сценарию. ASR в cost звонка
                // не входит — добавляем сами. Полный счёт бэкенд берёт из
                // GetCallHistory по call_session_history_id.
                payload.call_cost     = Math.round((call_cost + asr_cost + record_cost) * 1e6) / 1e6;
                payload.call_cost_parts = { telephony: call_cost, asr: asr_cost, record: record_cost };
                payload.call_duration = call_duration;

                Logger.write("📊 Billing: record=" + (record_url ? "YES" : "NO") +
                    ", cost=" + payload.call_cost + " (asr=" + asr_cost + ", record=" + record_cost + ")" +
                    ", duration=" + call_duration + "s");
            }

            var logResponse = await Net.httpRequestAsync(LOG_URL, {
                headers: ["Content-Type: application/json"],
                method: 'POST',
                postData: JSON.stringify(payload)
            });

            Logger.write("📡 Log #" + logCounter + " → HTTP " + logResponse.code);

            if (logResponse.code == 200 && isFinal) {
                userMessageBuffer = "";
                assistantMessageBuffer = "";
                dialogLog = [];
                lastFunctionResult = null;
            }
        } catch (error) {
            Logger.write("❌ Error sending log: " + error);
        }
    }

    // =========================================================================
    // ОБРАБОТЧИК ЗАВЕРШЕНИЯ ЗВОНКА
    // =========================================================================
    var callEndHandler = async function(event) {
        if (isHangingUp) return;
        isHangingUp = true;

        Logger.write("📴 OUTBOUND CALL ENDED");

        if (event && event.cost !== undefined)     call_cost = event.cost;
        if (event && event.duration !== undefined) call_duration = event.duration;

        disarmWatchdog();
        if (hangupGuardTimer) { clearTimeout(hangupGuardTimer); hangupGuardTimer = null; }
        if (hangupSpeechTimer) { clearTimeout(hangupSpeechTimer); hangupSpeechTimer = null; }
        if (greetingGuardTimer) { clearTimeout(greetingGuardTimer); greetingGuardTimer = null; }
        if (greetingDoneTimer) { clearTimeout(greetingDoneTimer); greetingDoneTimer = null; }
        if (muteTimer) { clearTimeout(muteTimer); muteTimer = null; }
        clearTurnTimers();
        stopSilenceWatch();
        if (llmStuckTimer) { clearTimeout(llmStuckTimer); llmStuckTimer = null; }

        if (llm) { try { llm.close(); } catch (err) {} }
        if (vad) { try { vad.close(); } catch (err) {} }
        if (asr) { try { asr.stop(); } catch (err) {} }
        closeTtsSocket();

        Logger.write("===TURN_STATS=== " + JSON.stringify(stats));

        // Запись останавливать вручную нечем: метода stopRecord в API нет,
        // она завершается вместе со звонком. Ждём RecordStopped (и ASR.Stopped
        // со стоимостью распознавания) до отправки финального лога.
        await new Promise(function(resolve) { setTimeout(resolve, 500); });

        if (userMessageBuffer || assistantMessageBuffer || call_session_history_id || dialogLog.length > 0) {
            try { await sendConversationLog(true); } catch (err) { Logger.write("❌ final log: " + err); }
        }

        Logger.write("✅ Terminated. Total logs: " + logCounter);
        VoxEngine.terminate();
    };

    // =========================================================================
    // ЗАГРУЗКА КОНФИГА
    // =========================================================================
    Logger.write("🔄 Loading config: " + CONFIG_URL);

    var configResponse;
    try {
        configResponse = await Net.httpRequestAsync(CONFIG_URL);
    } catch (err) {
        Logger.write("❌ Config request failed: " + err);
        VoxEngine.terminate();
        return;
    }

    if (configResponse.code != 200) {
        Logger.write("❌ Config HTTP error: " + configResponse.code);
        VoxEngine.terminate();
        return;
    }

    try {
        CONFIG = JSON.parse(configResponse.text);
    } catch (err) {
        Logger.write("❌ Config parse error: " + err);
        VoxEngine.terminate();
        return;
    }

    if (!CONFIG.success) {
        Logger.write("❌ Config returned success=false");
        VoxEngine.terminate();
        return;
    }

    if (CONFIG.assistant_type !== "fish") {
        Logger.write("❌ Wrong assistant type: " + CONFIG.assistant_type + " (expected: fish)");
        VoxEngine.terminate();
        return;
    }

    if (!CONFIG.fish_tts_url) {
        Logger.write("❌ Config has no fish_tts_url — озвучивать нечем");
        VoxEngine.terminate();
        return;
    }

    GREETING = cleanForTTS((CUSTOM_GREETING || FIRST_PHRASE_OVERRIDE || CONFIG.first_phrase || "Здравствуйте!").trim());

    Logger.write("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━");
    Logger.write("✅ CONFIG LOADED:");
    Logger.write("   📋 Assistant: " + CONFIG.assistant_name);
    Logger.write("   🌐 Language: " + CONFIG.language);
    Logger.write("   👂 ASR: " + ASR_PROVIDER + " | VAD silence " + VAD_SILENCE_MS + "ms");
    Logger.write("   🧠 LLM: " + LLM_MODEL + " (reasoning " + (llmReasoning || "default") + ")");
    Logger.write("   🐟 Fish voice: " + CONFIG.fish_voice_id + " / " + CONFIG.fish_model +
                 " (" + CONFIG.fish_latency + ", " + CONFIG.sample_rate + " Hz)");
    Logger.write("   👋 Greeting: \"" + GREETING.substring(0, 60) + "\"");
    Logger.write("   🔧 Functions: " + (CONFIG.functions ? CONFIG.functions.length : 0));
    if (CONTACT_NAME || TASK_TITLE || TASK_DESCRIPTION || API_TASK) {
        Logger.write("   📇 CRM: " + (CONTACT_NAME || "без имени") +
            (TASK_TITLE ? " | " + TASK_TITLE : ""));
    }
    Logger.write("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━");

    // =========================================================================
    // ПОДГОТОВКА ФУНКЦИЙ И ИНСТРУКЦИЙ
    // =========================================================================
    var voximplantTools = [];

    if (CONFIG.functions && Array.isArray(CONFIG.functions)) {
        for (var i = 0; i < CONFIG.functions.length; i++) {
            var tool = CONFIG.functions[i];
            if (tool.type === "function" && tool.function) {
                var functionId = (i + 1).toString();
                functionNameToIdMap[tool.function.name] = functionId;
                Logger.write("   🔧 Function: " + tool.function.name + " → ID: " + functionId);
                var description = tool.function.description;
                if (tool.function.name === "hangup_call") {
                    // Без нажима модель «прощается словами» и держит линию до
                    // таймаута — на исходящем это лишние минуты телефонии.
                    description = "КРИТИЧЕСКИ ВАЖНО: вызови эту функцию НЕМЕДЛЕННО, " +
                        "когда задача звонка выполнена или собеседник хочет закончить " +
                        "разговор («пока», «до свидания», «всё, спасибо»). Не прощайся " +
                        "просто словами — вызови функцию.";
                }
                voximplantTools.push({
                    type: "function",
                    function: {
                        name: tool.function.name,
                        description: description,
                        parameters: tool.function.parameters
                    }
                });
            }
        }
    }

    // Задача звонка и карточка контакта известны только бэкенду, в конфиге
    // ассистента их нет: один и тот же голос обзванивает разных людей по разным
    // поводам. Поэтому контекст приезжает в customData и дописывается в промпт.
    function buildContextBlock() {
        var block = "";
        if (API_TASK) {
            block +=
                "══════════════════════════════════════\n" +
                "ЗАДАЧА НА ЭТОТ ЗВОНОК\n" +
                "══════════════════════════════════════\n" +
                API_TASK + "\n" +
                "Выполни эту задачу — это главная цель звонка.\n" +
                "══════════════════════════════════════\n\n";
        }
        if (CONTACT_NAME || TASK_TITLE || TASK_DESCRIPTION) {
            block +=
                "══════════════════════════════════════\n" +
                "КОНТЕКСТ ЗВОНКА (CRM)\n" +
                "══════════════════════════════════════\n";
            if (CONTACT_NAME)     block += "Клиент: " + CONTACT_NAME + " (обращайся по имени).\n";
            if (TASK_TITLE)       block += "Задача: " + TASK_TITLE + "\n";
            if (TASK_DESCRIPTION) block += "Подробности: " + TASK_DESCRIPTION + "\n";
            block += "══════════════════════════════════════\n\n";
        }
        return block;
    }

    // Инструкции собираются один раз и не меняются до конца звонка — так
    // префикс запроса одинаковый и модель кэширует его между ходами.
    INSTRUCTIONS = buildContextBlock() + (CONFIG.system_prompt || "");
    INSTRUCTIONS += "\n\nЭто исходящий звонок: ты позвонил абоненту и уже поприветствовал его фразой: «" +
        GREETING + "». Не здоровайся повторно.";
    // Реальные номера и время: без них модель не может корректно вызвать
    // send_sms (некуда отправлять) и путается в датах. Для исходящего
    // caller_number — номер клиента, called_number — наш. МСК (UTC+3).
    var mskTime = new Date(Date.now() + 3 * 3600 * 1000)
        .toISOString().replace("T", " ").slice(0, 16);
    INSTRUCTIONS += "\n\nИнформация о звонке:\n" +
        "- Номер клиента (caller_number): " + PHONE_NUMBER + "\n" +
        "- Наш номер (called_number): " + CALLER_ID + "\n" +
        "- Текущее время: " + mskTime + " (МСК)\n\n" +
        "Это телефонный разговор: реплики абонента приходят из распознавания " +
        "речи и могут содержать ошибки. Пиши только то, что нужно произнести: " +
        "без markdown, списков и эмодзи — текст сразу озвучивается.";

    // =========================================================================
    // TTS: ПОДГОТОВКА ТЕКСТА
    // =========================================================================

    // Модель иногда пишет ответ в несколько строк — "  \n" ломает синтез.
    function cleanForTTS(text) {
        return text.replace(/\s*\n+\s*/g, " ");
    }

    // Точка — конец предложения, а не десятичный разделитель и не инициал.
    function isSentenceDot(s, i) {
        var prev = i > 0 ? s.charAt(i - 1) : "";
        var next = i + 1 < s.length ? s.charAt(i + 1) : "";
        if (/\d/.test(prev) && /\d/.test(next)) return false;           // 1.5, 12.30
        if (/[A-Za-zА-Яа-яЁё]/.test(prev)) {
            var before = i >= 2 ? s.charAt(i - 2) : "";
            if (before === "" || before === " ") return false;          // "А.", "т.е."
        }
        return true;
    }

    function hasSentenceEnd(s) {
        var TERM = ".!?…";
        for (var i = 0; i < s.length; i++) {
            var ch = s.charAt(i);
            if (TERM.indexOf(ch) === -1) continue;
            if (ch === "." && !isSentenceDot(s, i)) continue;
            return true;
        }
        return false;
    }

    // =========================================================================
    // TTS: СОКЕТ К ПРОКСИ
    // =========================================================================
    // Разделения на чанки, как у Cartesia, здесь нет: Fish буферизует текст
    // сам (chunk_length / latency) и начинает синтез, не дожидаясь конца
    // реплики. Наша задача — вовремя дать flush: один раз на первом
    // законченном предложении (чтобы звук пошёл раньше) и один раз в конце
    // реплики.

    function openTtsSocket() {
        Logger.write("[Fish] Opening TTS socket: " + CONFIG.fish_tts_url);

        ttsSocket = VoxEngine.createWebSocket(CONFIG.fish_tts_url);

        ttsSocket.addEventListener(WebSocketEvents.OPEN, function() {
            ttsOpen = true;
            Logger.write("[Fish] ✅ TTS socket open");

            // Маршрутизируем аудио из сокета в звонок. Если звонок ещё не
            // отвечен, привяжем позже — в attachTtsToCall().
            attachTtsToCall();

            // Досылаем текст, накопленный пока сокет поднимался.
            var queued = ttsQueue;
            ttsQueue = [];
            for (var i = 0; i < queued.length; i++) {
                sendToTts({ event: "text", text: queued[i] });
            }
            if (ttsFlushQueued) {
                ttsFlushQueued = false;
                sendToTts({ event: "flush" });
            }
        });

        // Voximplant подтверждает, что StartEvent принят и поток привязан.
        // Если этого события нет — аудио в трубку не попадёт вообще, каким бы
        // исправным ни выглядел остальной лог.
        ttsSocket.addEventListener(WebSocketEvents.MEDIA_STARTED, function(ev) {
            ttsMediaAccepted = true;
            Logger.write("[Fish] ✅ MEDIA_STARTED — поток принят, кодек " +
                (ev && ev.encoding));
        });

        ttsSocket.addEventListener(WebSocketEvents.MEDIA_ENDED, function() {
            Logger.write("[Fish] MEDIA_ENDED — поток закрыт");
        });

        // Прокси присылает служебные сообщения о границах реплики.
        ttsSocket.addEventListener(WebSocketEvents.MESSAGE, function(ev) {
            var msg;
            try {
                msg = JSON.parse(ev && ev.text);
            } catch (err) {
                return;
            }
            if (!msg || !msg.event) return;

            // Прокси шлёт speech_done после КАЖДОЙ паузы Fish, а длинную
            // реплику Fish отдаёт кусками: speech_done → speech_started → …
            // Поэтому speech_started снова считает агента говорящим и отменяет
            // то, что было запланировано по прошлому куску: hangup после
            // прощания и снятие защиты приветствия. Агент молчит только после
            // последнего speech_done + remaining_ms.
            if (msg.event === "speech_started") {
                agentTextPending = true;
                if (hangupSpeechTimer) {
                    clearTimeout(hangupSpeechTimer);
                    hangupSpeechTimer = null;
                    Logger.write("[Fish] ▶ речь продолжилась — hangup ждёт следующего speech_done");
                }
                if (greetingDoneTimer) {
                    clearTimeout(greetingDoneTimer);
                    greetingDoneTimer = null;
                }
                confirmAudio();
            } else if (msg.event === "speech_done") {
                var remaining = typeof msg.remaining_ms === "number" ? msg.remaining_ms : 0;
                Logger.write("[Fish] ⏹ speech done, ещё " + remaining + "ms в буфере");
                agentTextPending = false;
                agentAudioEndAt = Date.now() + remaining;
                if (greetingPending) {
                    // Приветствие договорено — снимаем защиту от перебивания
                    // ровно тогда, когда абонент его дослушает.
                    if (greetingDoneTimer) clearTimeout(greetingDoneTimer);
                    greetingDoneTimer = setTimeout(function() {
                        greetingDoneTimer = null;
                        onGreetingFinished("speech done");
                    }, remaining);
                }
                if (hangupAfterSpeech) scheduleHangup(remaining);
            }
        });

        ttsSocket.addEventListener(WebSocketEvents.ERROR, function(ev) {
            Logger.write("[Fish] ❌ TTS socket error: " + JSON.stringify(ev));
        });

        ttsSocket.addEventListener(WebSocketEvents.CLOSE, function(ev) {
            ttsOpen = false;
            ttsAttached = false;
            Logger.write("[Fish] TTS socket closed: " + (ev && ev.reason));

            if (isHangingUp) return;
            if (ttsReopens >= TTS_REOPEN_MAX) {
                Logger.write("[Fish] ❌ Переоткрытия исчерпаны — озвучки не будет");
                return;
            }
            ttsReopens++;
            Logger.write("[Fish] Переоткрываем сокет (попытка " + ttsReopens + ")");
            openTtsSocket();
        });
    }

    // sendMediaTo можно звать только когда есть и сокет, и отвеченный звонок.
    // Порядок этих двух событий не гарантирован, поэтому вызываем из обоих.
    function attachTtsToCall() {
        if (ttsAttached || !ttsOpen || !callAnswered || !ttsSocket || !call) return;
        try {
            ttsSocket.sendMediaTo(call);
            ttsAttached = true;
            Logger.write("[Fish] 🔊 TTS media → call");
        } catch (err) {
            Logger.write("[Fish] ❌ sendMediaTo failed: " + err);
        }
    }

    function sendToTts(msg) {
        if (!ttsSocket || !ttsOpen) return false;
        try {
            ttsSocket.send(JSON.stringify(msg));
            return true;
        } catch (err) {
            Logger.write("[Fish] ❌ send failed: " + err);
            return false;
        }
    }

    function closeTtsSocket() {
        if (!ttsSocket) return;
        try { sendToTts({ event: "stop" }); } catch (err) {}
        try { ttsSocket.close(); } catch (err) {}
        ttsSocket = null;
        ttsOpen = false;
        ttsAttached = false;
    }

    // Агент звучит: текст ушёл в синтез и speech_done ещё не было, либо
    // буфер Voximplant ещё доигрывает. Нужно, чтобы отличить перебивание от
    // обычной реплики абонента.
    function isAgentAudible() {
        return agentTextPending || Date.now() < agentAudioEndAt;
    }

    // Единственная точка отправки текста в синтез.
    function speak(text, final) {
        if (!text || !text.trim() || isHangingUp) return;

        var clean = cleanForTTS(text);

        if (!ttsOpen) {
            // Сокет ещё поднимается — копим, дошлём в OPEN.
            ttsQueue.push(clean);
            if (final) ttsFlushQueued = true;
        } else {
            sendToTts({ event: "text", text: clean });
            if (final) sendToTts({ event: "flush" });
        }
        agentTextPending = true;

        Logger.write("[Fish] → \"" + clean.substring(0, 60) + "\"" + (final ? " (final)" : ""));

        if (!turnStarted) {
            turnStarted = true;
            if (mVadStop && !mFirstText) mFirstText = Date.now();
            armWatchdog(TTS_WATCHDOG_MS);
        }
    }

    // Ранний flush: как только в реплике набралось законченное предложение,
    // просим Fish начать синтез, не дожидаясь конца ответа модели.
    // Дельты модели копим и отдаём пачками: Fish буферизует текст сам, кадр
    // на каждый токен ничего не ускоряет.
    function pushDelta(delta) {
        deltaBuffer  += delta;
        turnFullText += delta;

        // До первого flush в Fish ничего не шлём: звука до flush всё равно
        // нет, а текст, ушедший раньше, попадает в первый синтез целиком —
        // так flush резал фразу на полуслове («…русская бан», «у менедж»).
        // Отрезает по границе maybeEarlyFlush, остаток дожмёт endTurn.
        if (!firstFlushDone) return;

        if (deltaBuffer.length >= TEXT_BATCH_MIN || hasSentenceEnd(deltaBuffer)) {
            var out = deltaBuffer;
            deltaBuffer = "";
            speak(out, false);
        }
    }

    // Конец реплики: дожимаем остаток накопленного и закрываем flush'ем.
    function endTurn() {
        var out = deltaBuffer;
        deltaBuffer = "";

        if (out && out.trim()) {
            speak(out, true);
        } else if (turnStarted) {
            if (ttsOpen) sendToTts({ event: "flush" });
            else ttsFlushQueued = true;
        }
    }

    // Запятая, тире, двоеточие — граница части фразы. Запятая между цифрами
    // (1,5) границей не считается.
    function hasClauseEnd(s) {
        for (var i = 0; i < s.length; i++) {
            var ch = s.charAt(i);
            if (ch === "—" || ch === ";" || ch === ":") return true;
            if (ch === ",") {
                var prev = i > 0 ? s.charAt(i - 1) : "";
                var next = i + 1 < s.length ? s.charAt(i + 1) : "";
                if (/\d/.test(prev) && /\d/.test(next)) continue;
                return true;
            }
        }
        return false;
    }

    // Длина куска до первой границы, на которой можно делать ранний flush:
    // конец предложения (от FIRST_FLUSH_MIN символов) или запятая/тире/
    // двоеточие (от FIRST_CLAUSE_MIN). Точка или запятая сразу после цифры
    // в конце текста — ещё не граница: следом может прийти «12.30» / «1,5».
    function firstFlushCut(s) {
        for (var i = 0; i < s.length; i++) {
            var ch = s.charAt(i);
            var isEnd = ".!?…".indexOf(ch) !== -1;
            var isClause = ",—;:".indexOf(ch) !== -1;
            if (!isEnd && !isClause) continue;
            var prev = i > 0 ? s.charAt(i - 1) : "";
            var next = i + 1 < s.length ? s.charAt(i + 1) : "";
            if ((ch === "." || ch === ",") && /\d/.test(prev) && (next === "" || /\d/.test(next))) continue;
            if (ch === "." && !isSentenceDot(s, i)) continue;
            if (i + 1 >= (isEnd ? FIRST_FLUSH_MIN : FIRST_CLAUSE_MIN)) {
                return { len: i + 1, bySentence: isEnd };
            }
        }
        return null;
    }

    // Fish начинает звучать только после flush и синтезирует весь накопленный
    // кусок. Длинное первое предложение («У нас есть финская сауна, русская
    // баня…») давало ~1 с до звука против ~0.4 с у короткого, поэтому первый
    // flush делаем уже на запятой, если кусок не слишком короткий. В синтез
    // уходит ровно кусок до границы — хвост ждёт следующей пачки.
    function maybeEarlyFlush() {
        if (firstFlushDone || isInterrupted) return;
        var cut = firstFlushCut(turnFullText);
        if (!cut) return;
        firstFlushDone = true;
        var alreadySent = turnFullText.length - deltaBuffer.length;
        var take = Math.max(0, cut.len - alreadySent);
        var head = deltaBuffer.substring(0, take);
        deltaBuffer = deltaBuffer.substring(take);
        if (head) speak(head, false);
        if (ttsOpen) sendToTts({ event: "flush" });
        else ttsFlushQueued = true;
        Logger.write("[Fish] ⚡ early flush " + (cut.bySentence ? "первого предложения" : "по запятой"));
    }

    // Перебивание: гасим очередь Voximplant (мгновенно) и рвём генерацию у
    // прокси. Одного clearMediaBuffer мало — Fish продолжит присылать хвост
    // прерванной фразы, и он доиграет поверх следующей реплики.
    function stopSpeaking() {
        if (ttsSocket && ttsOpen) {
            try { ttsSocket.clearMediaBuffer(); } catch (err) {
                Logger.write("[Fish] clearMediaBuffer failed: " + err);
            }
            sendToTts({ event: "clear" });
        }
        ttsQueue = [];
        ttsFlushQueued = false;
        agentTextPending = false;
        agentAudioEndAt = 0;
    }

    function resetTurnState() {
        turnFullText = "";
        turnStarted = false;
        firstFlushDone = false;
        deltaBuffer    = "";
        audioConfirmed = false;
        mVadStop = 0; mReqSent = 0; mFirstDelta = 0; mFirstText = 0;
    }

    // =========================================================================
    // TTS: WATCHDOG И МЕТРИКИ
    // =========================================================================

    function armWatchdog(ms) {
        disarmWatchdog();
        if (watchdogDisabled) return;
        watchdogTimer = setTimeout(onTtsSilent, ms);
    }

    function disarmWatchdog() {
        if (watchdogTimer) { clearTimeout(watchdogTimer); watchdogTimer = null; }
    }

    // Метрика меряется до РЕАЛЬНОГО звука (прокси подтверждает, что media
    // ушло в звонок), а не до отправки текста в Fish.
    function confirmAudio() {
        disarmWatchdog();
        if (audioConfirmed) return;
        audioConfirmed = true;

        if (greetingSentAt && greetingPending) {
            Logger.write("⏱ GREETING: connect→audio=" + (Date.now() - greetingSentAt) + "ms");
        }

        if (mVadStop) {
            var now = Date.now();
            var toReq = mReqSent ? (mReqSent - mVadStop) : -1;
            var toFirstToken = mFirstDelta ? (mFirstDelta - mVadStop) : -1;
            var toTts = mFirstText ? (mFirstText - mVadStop) : -1;
            Logger.write("⏱ TURN: vad→llm=" + toReq + "ms" +
                " vad→token=" + toFirstToken + "ms" +
                " vad→tts=" + toTts + "ms" +
                " vad→audio=" + (now - mVadStop) + "ms");
        }
    }

    // Звука нет. Если сокет отвалился, переоткрытие уже идёт из обработчика
    // CLOSE. Здесь остаётся только зафиксировать проблему: вставлять
    // заглушку вслепую хуже, чем промолчать.
    function onTtsSilent() {
        watchdogTimer = null;
        if (isInterrupted || isHangingUp || audioConfirmed) return;

        Logger.write("⚠️ [Fish] нет подтверждения звука за " + TTS_WATCHDOG_MS + "ms" +
            " (socket " + (ttsOpen ? "open" : "closed") + ")");

        if (!ttsOpen) {
            Logger.write("⚠️ [Fish] сокет закрыт — ждём переоткрытия");
            return;
        }

        if (!ttsMediaAccepted) {
            Logger.write("❌ [Fish] MEDIA_STARTED так и не пришёл — Voximplant " +
                "не принял StartEvent прокси. Аудио в трубку не пойдёт: " +
                "проверьте mediaFormat.encoding (для 8 кГц это PCM8) и что " +
                "в StartEvent нет tag.");
            return;
        }

        // Сокет жив, а подтверждения нет — вероятнее всего, служебное
        // сообщение просто не дошло. Снимаем watchdog до конца звонка.
        watchdogDisabled = true;
        Logger.write("⚠️ [Fish] WATCHDOG DISABLED до конца звонка");
    }

    function scheduleHangup(remainingMs) {
        if (!hangupAfterSpeech || isHangingUp) return;
        var delay = Math.max(0, remainingMs) + HANGUP_TAIL_MS;
        Logger.write("📴 Прощание отзвучит через " + delay + "ms — вешаем трубку");
        if (hangupSpeechTimer) clearTimeout(hangupSpeechTimer);
        hangupSpeechTimer = setTimeout(function() {
            hangupSpeechTimer = null;
            finishHangup("speech done");
        }, delay);
    }

    function finishHangup(reason) {
        if (!hangupAfterSpeech || isHangingUp) return;
        hangupAfterSpeech = false;
        if (hangupGuardTimer) { clearTimeout(hangupGuardTimer); hangupGuardTimer = null; }
        Logger.write("📴 Hangup after farewell (" + reason + ")");
        try { call.hangup(); } catch (err) {}
    }

    // =========================================================================
    // ДИАЛОГ: ЗАПИСЬ РЕПЛИК
    // =========================================================================

    function logDialog(role, text) {
        var entry = { role: role, text: text, ts: Date.now() };
        dialogLog.push(entry);
        if (role === "user") {
            if (userMessageBuffer) userMessageBuffer += " ";
            userMessageBuffer += text;
        } else {
            if (assistantMessageBuffer) assistantMessageBuffer += " ";
            assistantMessageBuffer += text;
        }
        Logger.write("   📝 [DIALOG] Added " + role.toUpperCase() + " turn #" + dialogLog.length);
        return entry;
    }

    function normText(s) {
        return String(s || "").toLowerCase().replace(/[^0-9a-zа-яё ]+/g, " ")
            .replace(/\s+/g, " ").trim();
    }

    function wordCount(s) {
        var n = normText(s);
        return n ? n.split(" ").length : 0;
    }

    // =========================================================================
    // LLM: CHAT COMPLETIONS (gpt-6-luna)
    // =========================================================================
    // Клиент Chat Completions VoxEngine: история сообщений ведётся здесь и
    // уходит целиком в каждый запрос (storeContext: false), ответ — стримом.
    // Responses-клиент на проде отвечал «Missing required parameter: 'input'»
    // на массив сообщений (в примерах Voximplant input у него только строка),
    // а для Chat Completions ровно этот режим описан в документации.

    // Модели с «/» (OpenRouter) доступны только через наш прокси.
    function llmModel() {
        return (LLM_TRANSPORT !== "proxy" && LLM_MODEL.indexOf("/") !== -1) ? LLM_CONNECTOR_MODEL : LLM_MODEL;
    }

    function eventPayload(event) {
        return (event && event.data && event.data.payload) || (event && event.data) || {};
    }

    // Прогрев. Первый ответ модели в каждом звонке шёл 3.5–4.2 с при 0.9–1.2 с
    // на следующих, хотя с Render и холодный кэш, и настоящий промпт дают
    // 0.5–1.4 с — дорого именно первое обращение за звонок. Пока звучит
    // приветствие, шлём тот же префикс (tools + system + приветствие) с
    // репликой «Алло» и выбрасываем ответ: первая настоящая реплика абонента
    // идёт уже вторым запросом. Реплика, пришедшая раньше, ждёт закрытия
    // прогрева (не обрываем его — иначе разгон пришлось бы платить заново).
    function warmupLlm() {
        if (!LLM_WARMUP || llmBusy || !llm || isHangingUp || llmFailedHard) return;
        var params = {
            model: llmModel(),
            messages: [{ role: "system", content: INSTRUCTIONS }].concat(history)
                .concat([{ role: "user", content: "Алло" }]),
            stream: true,
            stream_options: { include_usage: true },
            max_completion_tokens: WARMUP_MAX_TOKENS
        };
        if (voximplantTools.length > 0) {
            params.tools = voximplantTools;
            params.tool_choice = "auto";
        }
        if (llmReasoning) params.reasoning_effort = llmReasoning;
        if (llmServiceTier) params.service_tier = llmServiceTier;

        llmBusy = true;
        llmDiscard = true;
        llmWarmup = true;
        respFinished = false;
        mWarmupSent = Date.now();
        if (llmStuckTimer) clearTimeout(llmStuckTimer);
        llmStuckTimer = setTimeout(function() {
            llmStuckTimer = null;
            if (llmBusy && llmWarmup) onLlmError("прогрев не закрылся за " + LLM_STUCK_MS + "ms");
        }, LLM_STUCK_MS);
        try {
            llm.createChatCompletions(params);
            Logger.write("[LLM] 🔥 прогрев");
        } catch (err) {
            onLlmError("warmup failed: " + err);
        }
    }

    // Один ответ за раз. Если ответ ещё идёт — выбрасываем его: прокси
    // обрывает запрос сразу, а у коннектора отмены нет, и новый запрос уйдёт,
    // когда текущий закроется (finish_reason / ошибка).
    function requestResponse() {
        if (isHangingUp) return;
        if (llmBusy) {
            llmPending = true;
            if (llmWarmup) { Logger.write("[LLM] ждём закрытия прогрева"); return; }
            if (!discardResponse()) Logger.write("[LLM] ответ ещё идёт — новый запрос после его закрытия");
            return;
        }
        sendRequest();
    }

    // Выбросить текущий ответ. true — оборван сразу (прокси), дальше
    // onResponseClosed → maybeContinue; false — дочитываем и игнорируем.
    function discardResponse() {
        if (!llmBusy || llmWarmup) return false;
        llmDiscard = true;
        if (!llm || !llm.cancel) return false;
        llm.cancel();
        onResponseClosed("cancelled");
        return true;
    }

    function sendRequest() {
        if (isHangingUp || !llm || llmFailedHard) return;

        var turnMessages = greetingInput || history;
        greetingInput = null;
        var messages = [{ role: "system", content: INSTRUCTIONS }].concat(turnMessages);

        var params = {
            model: llmModel(),
            messages: messages,
            stream: true,
            stream_options: { include_usage: true }
        };
        if (voximplantTools.length > 0) {
            params.tools = voximplantTools;
            params.tool_choice = "auto";
        }
        if (llmReasoning) params.reasoning_effort = llmReasoning;
        if (llmServiceTier) params.service_tier = llmServiceTier;

        llmBusy = true;
        llmDiscard = false;
        llmPending = false;
        isInterrupted = false;
        respText = "";
        respChunkText = "";
        respToolCalls = {};
        respFinished = false;
        lastTurnMessages = turnMessages;
        var vadStop = mVadStop;
        resetTurnState();
        mVadStop = vadStop;          // метрику текущего хода сохраняем
        mReqSent = Date.now();

        if (llmStuckTimer) clearTimeout(llmStuckTimer);
        llmStuckTimer = setTimeout(function() {
            llmStuckTimer = null;
            if (!llmBusy) return;
            onLlmError("ответ не закрылся за " + LLM_STUCK_MS + "ms");
        }, LLM_STUCK_MS);

        try {
            llm.createChatCompletions(params);
            Logger.write("[LLM] → request (" + messages.length + " messages)");
        } catch (err) {
            onLlmError("createChatCompletions failed: " + err);
        }
    }

    // Ответ закрылся — решаем, что дальше: продолжение после функций,
    // отложенная реплика абонента или ничего.
    function onResponseClosed(reason) {
        if (!llmBusy) return;
        llmBusy = false;
        if (llmStuckTimer) { clearTimeout(llmStuckTimer); llmStuckTimer = null; }
        if (llmWarmup) {
            llmWarmup = false;
            Logger.write("[LLM] 🔥 прогрев готов +" + (Date.now() - mWarmupSent) + "ms");
            maybeContinue();
            return;
        }
        Logger.write("[LLM] response closed (" + reason + ")" + (llmDiscard ? " [discarded]" : ""));
        maybeContinue();
    }

    function maybeContinue() {
        if (llmBusy || toolsInFlight > 0 || isHangingUp || !llm) return;
        if (llmPending || needsFollowUp) {
            needsFollowUp = false;
            sendRequest();
        }
    }

    // Ошибка хода. Тот же ход повторяем (после переподключения, если сокет
    // закрылся вслед за ошибкой). reasoning_effort, который модель не приняла,
    // убираем без счёта попыток. После LLM_FAIL_MAX неудач подряд извиняемся
    // и кладём трубку — молчать в трубку хуже.
    function onLlmError(text) {
        Logger.write("❌ [LLM] " + String(text).substring(0, 500));
        if (!llmBusy) return;
        llmBusy = false;
        if (llmStuckTimer) { clearTimeout(llmStuckTimer); llmStuckTimer = null; }

        // Прогрев не удался — не страшно: попыток не считаем и не повторяем.
        if (llmWarmup) {
            llmWarmup = false;
            setTimeout(maybeContinue, LLM_RETRY_DELAY_MS);
            return;
        }

        if (llmReasoning && /reasoning/i.test(text)) {
            Logger.write("[LLM] модель не приняла reasoning_effort — повтор без него");
            llmReasoning = null;
        } else if (llmServiceTier && /service_tier/i.test(text)) {
            Logger.write("[LLM] service_tier не принят — повтор без него");
            llmServiceTier = null;
        } else {
            llmFailures++;
        }
        if (llmFailures > LLM_FAIL_MAX) { failGracefully(); return; }

        if (!llmDiscard) {
            greetingInput = lastTurnMessages === history ? null : lastTurnMessages;
            llmPending = true;
        }
        // Сокет после ошибки обычно закрывается следом — даём ему это сделать,
        // повтор тогда уйдёт из обработчика переподключения.
        setTimeout(maybeContinue, LLM_RETRY_DELAY_MS);
    }

    function failGracefully() {
        if (llmFailedHard) return;
        llmFailedHard = true;
        llmPending = false;
        needsFollowUp = false;
        Logger.write("❌ [LLM] модель недоступна — извиняемся и завершаем звонок");
        if (isHangingUp || hangupAfterSpeech) return;
        stopSpeaking();
        resetTurnState();
        logDialog("assistant", FAIL_PHRASE);
        hangupAfterSpeech = true;
        speak(FAIL_PHRASE, true);
        hangupGuardTimer = setTimeout(function() { finishHangup("guard timeout"); }, HANGUP_GUARD_MS);
    }

    async function connectLlm() {
        var client;
        if (LLM_TRANSPORT === "proxy") {
            client = await createProxyLlmClient(function(ev) { onLlmSocketClosed(client, ev); });
        } else {
            client = await OpenAI.createChatCompletionsAPIClient({
                apiKey: CONFIG.api_key,
                storeContext: false,
                onWebSocketClose: function(ev) { onLlmSocketClosed(client, ev); }
            });
        }
        attachLlmListeners(client);
        llm = client;
    }

    function onLlmSocketClosed(client, ev) {
        if (client !== llm) return;          // закрылся уже заменённый клиент
        Logger.write("[LLM] WS closed: " + JSON.stringify(ev && { code: ev.code, reason: ev.reason }));
        llm = null;
        if (isHangingUp || llmFailedHard) return;
        if (llmBusy) onLlmError("сокет закрылся посреди ответа");
        if (llmFailedHard) return;
        Logger.write("[LLM] переподключение");
        connectLlm().then(function() {
            Logger.write("[LLM] ✅ переподключено");
            maybeContinue();
        }).catch(function(err) {
            Logger.write("❌ [LLM] reconnect failed: " + err);
            failGracefully();
        });
    }

    // Клиент нашего прокси /ws/fish/llm/{id} с тем же интерфейсом, что у
    // коннектора Voximplant: createChatCompletions(params) + события
    // ContentDelta / Chunk / ChatCompletionsAPIError. Плюс cancel(): прокси
    // обрывает запрос к OpenAI. Сообщения чужого (оборванного) запроса
    // отбрасываются по id.
    function createProxyLlmClient(onClose) {
        var url = String(CONFIG.fish_tts_url || "").replace("/ws/fish/tts/", "/ws/fish/llm/");
        var E = OpenAI.ChatCompletionsAPIEvents;
        var handlers = {};
        var seq = 0;
        var curId = null;
        var opened = false;
        var closed = false;
        var ws = VoxEngine.createWebSocket(url);
        var client = {
            addEventListener: function(name, cb) { (handlers[name] = handlers[name] || []).push(cb); },
            createChatCompletions: function(params) {
                if (closed) throw new Error("proxy socket closed");
                curId = ++seq;
                ws.send(JSON.stringify({ event: "request", id: curId, payload: params }));
            },
            cancel: function() {
                if (curId === null) return;
                try { ws.send(JSON.stringify({ event: "cancel", id: curId })); } catch (err) {}
                curId = null;
            },
            close: function() { closed = true; try { ws.close(); } catch (err) {} }
        };
        function fire(name, payload) {
            var list = handlers[name] || [];
            for (var i = 0; i < list.length; i++) list[i]({ data: { payload: payload } });
        }
        return new Promise(function(resolve, reject) {
            var openTimer = setTimeout(function() {
                if (opened) return;
                closed = true;
                try { ws.close(); } catch (err) {}
                reject(new Error("LLM proxy не открылся за " + LLM_PROXY_OPEN_MS + "ms"));
            }, LLM_PROXY_OPEN_MS);
            ws.addEventListener(WebSocketEvents.OPEN, function() {
                opened = true;
                clearTimeout(openTimer);
                Logger.write("[LLM] ✅ proxy socket open: " + url);
                resolve(client);
            });
            ws.addEventListener(WebSocketEvents.MESSAGE, function(e) {
                var msg;
                try { msg = JSON.parse(e.text); } catch (err) { return; }
                if (!msg || msg.id === undefined || msg.id !== curId) return;
                if (msg.event === "chunk") {
                    var p = msg.payload || {};
                    var c = p.choices && p.choices[0];
                    if (c && c.delta && c.delta.content) fire(E.ContentDelta, { delta: c.delta.content });
                    fire(E.Chunk, p);
                } else if (msg.event === "error") {
                    curId = null;
                    fire(E.ChatCompletionsAPIError, { text: msg.message || "proxy error" });
                } else if (msg.event === "done") {
                    curId = null;
                    if (msg.openai_first_ms !== undefined) {
                        Logger.write("[LLM] proxy: model first chunk " + msg.openai_first_ms +
                                     "ms, total " + msg.total_ms + "ms (сервер Voicyfy → " + LLM_MODEL + ")");
                    }
                    // На случай стрима без finish_reason — закрыть ответ всё равно.
                    fire(E.Chunk, { choices: [{ index: 0, delta: {}, finish_reason: "stop" }] });
                }
            });
            function onEnd(ev) {
                if (closed) return;
                closed = true;
                if (!opened) {
                    clearTimeout(openTimer);
                    reject(new Error("LLM proxy: " + JSON.stringify(ev && { code: ev.code, reason: ev.reason })));
                    return;
                }
                onClose(ev);
            }
            ws.addEventListener(WebSocketEvents.CLOSE, onEnd);
            ws.addEventListener(WebSocketEvents.ERROR, onEnd);
        });
    }

    function attachLlmListeners(client) {
        // Дельты текста → в Fish пачками
        client.addEventListener(OpenAI.ChatCompletionsAPIEvents.ContentDelta, function(event) {
            if (client !== llm || !llmBusy || llmDiscard || isHangingUp) return;
            var delta = eventPayload(event).delta || "";
            if (!delta) return;
            if (!mFirstDelta) {
                mFirstDelta = Date.now();
                Logger.write("[LLM] first token +" + (mFirstDelta - mReqSent) + "ms");
            }
            respText += delta;
            if (isInterrupted || !callAnswered) return;
            pushDelta(cleanForTTS(delta));
            maybeEarlyFlush();
        });

        // Сырые чанки: вызовы функций, конец ответа, расход токенов
        client.addEventListener(OpenAI.ChatCompletionsAPIEvents.Chunk, function(event) {
            if (client !== llm) return;
            var p = eventPayload(event);
            if (p.usage) {
                stats.inputTokens += p.usage.prompt_tokens || 0;
                stats.outputTokens += p.usage.completion_tokens || 0;
                var det = p.usage.prompt_tokens_details;
                stats.cachedTokens += (det && det.cached_tokens) || 0;
            }
            var choice = p.choices && p.choices[0];
            if (!choice || !llmBusy) return;
            var d = choice.delta || {};
            if (d.content) respChunkText += d.content;
            if (d.tool_calls) {
                for (var i = 0; i < d.tool_calls.length; i++) {
                    var tc = d.tool_calls[i];
                    var key = tc.index !== undefined ? tc.index : i;
                    var acc = respToolCalls[key] || (respToolCalls[key] = { id: "", name: "", arguments: "" });
                    if (tc.id) acc.id = tc.id;
                    if (tc.function && tc.function.name) acc.name += tc.function.name;
                    if (tc.function && tc.function.arguments) acc.arguments += tc.function.arguments;
                }
            }
            if (choice.finish_reason) finishResponse(choice.finish_reason);
        });

        client.addEventListener(OpenAI.ChatCompletionsAPIEvents.ChatCompletionsAPIError, function(event) {
            if (client !== llm) return;
            onLlmError(JSON.stringify(eventPayload(event)));
        });
    }

    // Ответ модели целиком: текст — в историю и дожать в Fish, вызовы функций —
    // выполнить. Одно сообщение assistant на ответ (текст + tool_calls вместе),
    // иначе следующий запрос OpenAI отклонит.
    function finishResponse(reason) {
        if (respFinished) return;
        respFinished = true;

        if (llmDiscard || isHangingUp) { onResponseClosed(reason); return; }

        llmFailures = 0;
        var text = (respText || respChunkText).trim();
        var calls = [];
        for (var k in respToolCalls) {
            if (respToolCalls[k].name) calls.push(respToolCalls[k]);
        }

        var msg = { role: "assistant", content: text || null };
        if (calls.length > 0) {
            msg.tool_calls = calls.map(function(c, i) {
                if (!c.id) c.id = "call_" + Date.now() + "_" + i;
                return { id: c.id, type: "function", function: { name: c.name, arguments: c.arguments || "{}" } };
            });
        }
        if (text || calls.length > 0) history.push(msg);

        if (text) {
            Logger.write("🤖 AGENT: \"" + text.substring(0, 80) + "\"");
            logDialog("assistant", text);
            if (!isInterrupted) {
                if (!turnStarted && !deltaBuffer) {
                    // Дельты не приходили (ответ отдан одним куском) — озвучиваем целиком.
                    turnFullText = cleanForTTS(text);
                    speak(turnFullText, true);
                } else {
                    endTurn();
                }
            }
        }

        for (var j = 0; j < calls.length; j++) handleFunctionCall(calls[j]);

        onResponseClosed(reason);
    }

    // =========================================================================
    // FUNCTION CALLS
    // =========================================================================
    async function handleFunctionCall(tc) {
        var functionName = tc.name;
        var callId = tc.id;
        var args = {};
        try { args = JSON.parse(tc.arguments || "{}"); } catch (err) {}
        Logger.write("🔧 FUNCTION CALL: " + functionName);

        if (functionName === "hangup_call") {
            Logger.write("📴 HANGUP CALL requested");
            lastFunctionResult = { action: "call_terminated", reason: args.reason || "user request" };
            history.push({ role: "tool", tool_call_id: callId, content: JSON.stringify(lastFunctionResult) });
            llmPending = false;
            needsFollowUp = false;

            if (args.farewell_message && args.farewell_message.trim()) {
                var farewell = cleanForTTS(args.farewell_message.trim());
                logDialog("assistant", farewell);
                resetTurnState();
                turnFullText = farewell;
                hangupAfterSpeech = true;
                speak(farewell, true);
                // Потолок на случай, если speech_done не придёт
                hangupGuardTimer = setTimeout(function() {
                    finishHangup("guard timeout");
                }, HANGUP_GUARD_MS);
            } else if (isAgentAudible()) {
                // Модель попрощалась текстом в том же ответе — дадим договорить.
                hangupAfterSpeech = true;
                hangupGuardTimer = setTimeout(function() {
                    finishHangup("guard timeout");
                }, HANGUP_GUARD_MS);
            } else {
                call.hangup();
            }
            return;
        }

        // Пара tool_calls + tool обязательна в истории: без ответа функции
        // следующий запрос OpenAI отклонит.
        toolsInFlight++;
        needsFollowUp = true;

        var output;
        var function_id = functionNameToIdMap[functionName];
        try {
            if (!function_id) {
                Logger.write("❌ Unknown function: " + functionName);
                output = { error: "Unknown function: " + functionName };
            } else {
                args.function_id = function_id;
                var functionResponse = await Net.httpRequestAsync(FUNCTIONS_URL, {
                    headers: ["Content-Type: application/json"],
                    method: 'POST',
                    postData: JSON.stringify({
                        function_id: function_id,
                        arguments: args,
                        call_data: {
                            call_id: call_id,
                            chat_id: chat_id,
                            assistant_id: ASSISTANT_ID,
                            caller_number: caller_number
                        }
                    })
                });
                if (functionResponse.code == 200) {
                    output = JSON.parse(functionResponse.text);
                    lastFunctionResult = output;
                    Logger.write("✅ Function executed: " + functionName);
                } else {
                    Logger.write("❌ Function failed: HTTP " + functionResponse.code);
                    output = { error: "Function execution failed" };
                }
            }
        } catch (err) {
            Logger.write("❌ function handler: " + err);
            output = { error: "Function execution failed" };
        }

        history.push({ role: "tool", tool_call_id: callId, content: JSON.stringify(output) });
        toolsInFlight--;
        maybeContinue();
    }

    // =========================================================================
    // ХОД АБОНЕНТА: VAD + ASR
    // =========================================================================

    function clearTurnTimers() {
        if (submitTimer) { clearTimeout(submitTimer); submitTimer = null; }
        if (bargeTimer) { clearTimeout(bargeTimer); bargeTimer = null; }
    }

    function currentTurnText() {
        return (turnFinal + " " + turnInterim).replace(/\s+/g, " ").trim();
    }

    function bargeIn(reason) {
        if (bargeTimer) { clearTimeout(bargeTimer); bargeTimer = null; }
        if (hangupAfterSpeech) return;          // прощание не перебиваем
        if (greetingPending) return;            // приветствие тоже
        if (!isAgentAudible() && !llmBusy) return;
        stats.bargeIns++;
        Logger.write("[TURN] ✋ перебивание (" + reason + ") — обрываем озвучку");
        isInterrupted = true;
        disarmWatchdog();
        stopSpeaking();
        discardResponse();
        turnStarted = false;
        firstFlushDone = false;
        deltaBuffer = "";
    }

    // Абонент продолжил говорить, а ответ на его прошлый кусок ещё не зазвучал:
    // это одна реплика с паузой, а не две. Забираем прошлый кусок обратно в
    // текущую реплику, ответ на него выбрасываем.
    function retractSubmitted() {
        if (!submitted || !llmBusy || turnStarted || hangupAfterSpeech) return false;
        if (history[history.length - 1] !== submitted.item) return false;
        history.pop();
        var idx = dialogLog.indexOf(submitted.dialogEntry);
        if (idx !== -1) dialogLog.splice(idx, 1);
        turnFinal = (submitted.text + " " + turnFinal).trim();
        retractedText = submitted.text;
        submitted = null;
        discardResponse();
        stats.retracts++;
        Logger.write("[TURN] ↩ абонент продолжил — объединяем с \"" + retractedText.substring(0, 60) + "\"");
        return true;
    }

    function onSpeechStart() {
        userSpeaking = true;
        speechSeg++;
        if (submitTimer) { clearTimeout(submitTimer); submitTimer = null; }

        if (isAgentAudible()) {
            // Речь поверх агента: эхо и кашель короче BARGE_IN_MIN_MS, поэтому
            // перебиваем только если речь продержалась (или ASR дал текст).
            if (bargeTimer) clearTimeout(bargeTimer);
            bargeTimer = setTimeout(function() {
                bargeTimer = null;
                if (userSpeaking) bargeIn("vad");
            }, BARGE_IN_MIN_MS);
        } else if (llmBusy) {
            retractSubmitted();
        }
    }

    function onSpeechEnd() {
        userSpeaking = false;
        if (bargeTimer) { clearTimeout(bargeTimer); bargeTimer = null; }
        mVadStop = Date.now();
        submitWaitStarted = Date.now();
        scheduleSubmit(SUBMIT_SETTLE_MS);
    }

    function scheduleSubmit(ms) {
        if (submitTimer) clearTimeout(submitTimer);
        submitTimer = setTimeout(trySubmit, ms);
    }

    function trySubmit() {
        submitTimer = null;
        if (userSpeaking || isHangingUp) return;
        if (hangupAfterSpeech) return;          // прощаемся — новых ответов не будет

        var text = currentTurnText();
        if (!text) {
            // Тишина пришла раньше текста — ASR ещё не отдал interim. Ждём
            // немного; если текста так и нет — это был шум, а не реплика.
            if (Date.now() - submitWaitStarted < EMPTY_TEXT_WAIT_MS) {
                scheduleSubmit(100);
            } else {
                stats.dropped++;
                Logger.write("[TURN] сегмент без текста — шум, пропускаем");
            }
            return;
        }

        turnFinal = "";
        turnInterim = "";
        retractedText = "";
        stats.turns++;
        silencePrompts = 0;               // абонент ответил — переспросы считаем заново
        silenceMs = 0;

        Logger.write("👤 USER: \"" + text + "\"");
        var item = { role: "user", content: text };
        history.push(item);
        submitted = { seg: speechSeg, text: text, item: item, dialogEntry: logDialog("user", text) };

        // Абонент заговорил, пока агент звучал, но перебивание не сработало
        // (короткая реплика) — гасим агента сейчас, отвечать будем на новое.
        // Приветствие не гасим: ответ встанет в очередь синтеза за ним.
        if (isAgentAudible() && !hangupAfterSpeech && !greetingPending) bargeIn("turn");

        requestResponse();
    }

    // Поздний текст от ASR по уже отправленной реплике (Yandex досылает
    // финал через несколько секунд). Историю правим на месте — модель увидит
    // полный текст в следующем запросе, отдельный запрос не нужен.
    // Короче по буквам, но не по словам финал — это исправленное слово
    // («баня уфимская» → «баня финская»), его берём; interim или меньше
    // слов — недослушанный кусок, не лучше.
    function correctSubmitted(text, isFinal) {
        if (!submitted) return false;
        if (userSpeaking || speechSeg !== submitted.seg) return false;
        if (currentTurnText()) return false;
        if (normText(text) === normText(submitted.text)) return true;
        if (text.length < submitted.text.length &&
            (!isFinal || wordCount(text) < wordCount(submitted.text))) return true;
        Logger.write("[TURN] ✏️ уточнение: \"" + submitted.text + "\" → \"" + text + "\"");
        submitted.text = text;
        submitted.item.content = text;
        if (submitted.dialogEntry) submitted.dialogEntry.text = text;
        stats.corrections++;
        return true;
    }

    function stripSubmittedPrefix(text) {
        if (!submitted) return text;
        var n = normText(text), s = normText(submitted.text);
        if (s && n.indexOf(s + " ") === 0) {
            var words = submitted.text.trim().split(/\s+/).length;
            return text.trim().split(/\s+/).slice(words).join(" ");
        }
        return text;
    }

    // Retract вернул в реплику кусок, собранный из interim, а финал ASR по
    // этому же куску приходит позже отдельным событием — без этой проверки
    // он дописывался второй раз («а вот расскажите про А вот расскажите
    // про…»). Совпал или короче — выбрасываем, начинается с него — берём
    // хвост, та же длина в словах — это исправленный вариант, подменяем.
    function stripRetracted(text, isFinal) {
        if (!retractedText) return text;
        var n = normText(text), r = normText(retractedText);
        if (!n || !r) return text;
        var out = text;
        if (n === r || r.indexOf(n) === 0) {
            out = "";
        } else if (n.indexOf(r + " ") === 0) {
            out = text.trim().split(/\s+/).slice(retractedText.trim().split(/\s+/).length).join(" ");
        } else if (isFinal && n.split(" ").length === r.split(" ").length &&
                   n.split(" ")[0] === r.split(" ")[0] &&
                   turnFinal.indexOf(retractedText) === 0) {
            turnFinal = (text.trim() + turnFinal.substring(retractedText.length)).trim();
            out = "";
        } else {
            return text;
        }
        if (isFinal) retractedText = "";
        return out;
    }

    function onAsrInterim(text) {
        lastUserTextAt = Date.now();
        if (correctSubmitted(text, false)) return;
        turnInterim = stripSubmittedPrefix(stripRetracted(text, false));
        // Настоящее перебивание: агент звучит, а от абонента уже пошёл текст.
        if (userSpeaking && isAgentAudible()) bargeIn("interim");
    }

    function onAsrResult(text) {
        lastUserTextAt = Date.now();
        if (correctSubmitted(text, true)) { turnInterim = ""; return; }
        text = stripSubmittedPrefix(stripRetracted(text, true));
        if (text) turnFinal = (turnFinal + " " + text).trim();
        turnInterim = "";
        // Финал пришёл, пока ждали текст после тишины — отправляем сразу.
        if (!userSpeaking && submitTimer) scheduleSubmit(0);
    }

    function asrOptions() {
        var lang = (CONFIG.language || "ru").toLowerCase();
        var en = lang.indexOf("en") === 0;
        if (ASR_PROVIDER === "deepgram") {
            return {
                profile: en ? ASRProfileList.Deepgram.en_US : ASRProfileList.Deepgram.ru,
                model: ASRModelList.Deepgram.nova2_general,
                interimResults: true
            };
        }
        return {
            profile: en ? ASRProfileList.Yandex.en_US : ASRProfileList.Yandex.ru_RU,
            model: ASRModelList.Yandex.general,
            interimResults: true
        };
    }

    // =========================================================================
    // ТИШИНА В ТРУБКЕ: «Алло, вы здесь?» → «Алло, вы меня слышите?» → прощание
    // =========================================================================
    // Встроенного события «на линии тишина» у звонка нет, поэтому тишину
    // считаем сами раз в SILENCE_TICK_MS. Молчание — это отсутствие СЛОВ от
    // абонента, а не тишина по VAD: иначе шум (телевизор, улица, кашель раз в
    // пару секунд) держал бы звонок бесконечно. Состояния линии:
    //   reset — агент занят (звучит до speech_done + remaining_ms, модель
    //           готовит ответ, функции выполняются) или от абонента есть текст
    //           ASR: отсчёт с нуля;
    //   hold  — звук без текста (VAD слышит речь или ждём текст после неё):
    //           отсчёт на паузе, но не дольше SILENCE_NOISE_HOLD_MS за окно —
    //           ASR успевает дать первые слова, если это человек;
    //   count — остальное, копим тишину.
    // Каждые SILENCE_PROMPT_MS накопленной тишины — следующий переспрос
    // (фиксированной фразой прямо в Fish, без модели), после последнего —
    // прощание и hangup. Счётчик переспросов обнуляет только реплика абонента
    // с текстом (trySubmit). Страховка: SILENCE_MAX_MS без единого слова от
    // абонента (и без работы модели) — прощаемся, что бы ни показывало
    // состояние линии.
    function silenceTexts() {
        var lang = (CONFIG && CONFIG.language || "ru").toLowerCase().indexOf("en") === 0 ? "en" : "ru";
        return { prompts: SILENCE_PROMPTS[lang], farewell: SILENCE_FAREWELL[lang] };
    }

    function silenceState(now) {
        if (!callAnswered || !audioLinked || isHangingUp || hangupAfterSpeech || llmFailedHard) return "reset";
        if (greetingPending || llmBusy || llmPending || needsFollowUp || toolsInFlight > 0 || isAgentAudible()) return "reset";
        if (currentTurnText()) return "reset";
        if (userSpeaking || submitTimer) {
            if (!noiseSince) noiseSince = now;
            if (now - noiseSince < SILENCE_NOISE_HOLD_MS) return "hold";
        }
        return "count";
    }

    function startSilenceWatch() {
        if (silenceTimer || SILENCE_PROMPT_MS <= 0 || isHangingUp) return;
        if (!lastUserTextAt) lastUserTextAt = Date.now();   // отсчёт страховки — с подключения аудио
        silenceTimer = setTimeout(silenceTick, SILENCE_TICK_MS);
    }

    function stopSilenceWatch() {
        if (silenceTimer) { clearTimeout(silenceTimer); silenceTimer = null; }
    }

    function silenceTick() {
        silenceTimer = null;
        if (isHangingUp || hangupAfterSpeech) return;   // прощаемся — дальше не следим
        var now = Date.now();
        var dt = silenceLastTick ? now - silenceLastTick : 0;
        silenceLastTick = now;

        // Текст ASR пришёл, когда VAD уже признал сегмент шумом: отправить его
        // некому, а без этого он навсегда держал бы линию в reset.
        if (!userSpeaking && !submitTimer && currentTurnText() && audioLinked && !isAgentAudible() && !llmBusy) {
            Logger.write("[SILENCE] текст ASR без реплики VAD — отправляем как реплику");
            submitWaitStarted = now;
            scheduleSubmit(0);
        }

        if (llmBusy || llmPending || needsFollowUp || toolsInFlight > 0) lastAgentWorkAt = now;
        if (audioLinked && now - Math.max(lastUserTextAt, lastAgentWorkAt) >= SILENCE_MAX_MS) {
            Logger.write("[SILENCE] 📴 " + SILENCE_MAX_MS + "ms без единого слова от абонента — прощаемся");
            sayFarewellOnSilence();
            return;
        }

        var state = silenceState(now);
        if (state === "reset") {
            silenceMs = 0;
            noiseSince = 0;
        } else if (state === "count") {
            silenceMs += dt;
        }
        if (silenceMs >= SILENCE_PROMPT_MS) {
            silenceMs = 0;
            noiseSince = 0;
            onLineSilent();
        }
        startSilenceWatch();
    }

    function onLineSilent() {
        var t = silenceTexts();
        if (silencePrompts < t.prompts.length) {
            var phrase = t.prompts[silencePrompts];
            silencePrompts++;
            stats.silencePrompts++;
            Logger.write("[SILENCE] 🤫 " + SILENCE_PROMPT_MS + "ms тишины — переспрос " +
                silencePrompts + "/" + t.prompts.length + ": \"" + phrase + "\"");
            saySilencePhrase(phrase);
            return;
        }
        Logger.write("[SILENCE] 📴 абонент молчит после " + silencePrompts +
            " переспросов — прощаемся и кладём трубку");
        sayFarewellOnSilence();
    }

    function sayFarewellOnSilence() {
        if (hangupAfterSpeech || isHangingUp) return;
        stopSilenceWatch();
        if (llmBusy) discardResponse();
        llmPending = false;
        needsFollowUp = false;
        stats.silenceHangup = true;
        hangupAfterSpeech = true;
        saySilencePhrase(silenceTexts().farewell);
        hangupGuardTimer = setTimeout(function() { finishHangup("guard timeout"); }, HANGUP_GUARD_MS);
    }

    // Фраза идёт и в историю модели: когда абонент вернётся, модель увидит,
    // что был перерыв. Подряд две реплики assistant склеиваем в одну — не все
    // модели принимают их отдельными сообщениями.
    function saySilencePhrase(phrase) {
        isInterrupted = false;
        resetTurnState();
        turnFullText = phrase;
        var last = history[history.length - 1];
        if (last && last.role === "assistant" && !last.tool_calls && typeof last.content === "string") {
            last.content = (last.content + " " + phrase).trim();
        } else {
            history.push({ role: "assistant", content: phrase });
        }
        logDialog("assistant", phrase);
        speak(phrase, true);
    }

    // =========================================================================
    // ПРИВЕТСТВИЕ И МЬЮТ
    // =========================================================================
    function armGreetingGuard() {
        greetingGuardTimer = setTimeout(function() {
            greetingGuardTimer = null;
            if (!greetingPending) return;
            Logger.write("⚠️ speech_done по приветствию не пришёл за " + GREETING_GUARD_MS +
                "ms — снимаем защиту приветствия принудительно");
            onGreetingFinished("guard timeout");
        }, GREETING_GUARD_MS);
    }

    function onGreetingFinished(reason) {
        if (!greetingPending) return;
        greetingPending = false;
        if (greetingGuardTimer) { clearTimeout(greetingGuardTimer); greetingGuardTimer = null; }
        Logger.write("✅ Приветствие отзвучало (" + reason + ")");
    }

    // Мьют: аудио абонента подключается к ASR/VAD не сразу. Всё сказанное в
    // это окно не распознаётся и в транскрипт не попадёт.
    function linkClientAudio(reason) {
        if (audioLinked || isHangingUp || !call || !asr || !vad) return;
        audioLinked = true;
        if (muteTimer) { clearTimeout(muteTimer); muteTimer = null; }
        call.sendMediaTo(asr);
        call.sendMediaTo(vad);
        Logger.write("🎙️ call → ASR (" + ASR_PROVIDER + ") + VAD connected (" + reason + ")");
        startSilenceWatch();
    }

    function startMuteWindow() {
        if (MUTE_DURATION <= 0) {
            linkClientAudio("mute disabled");
            return;
        }
        Logger.write("🔇 Mute: фиксированные " + MUTE_DURATION + "ms от Connected");
        muteTimer = setTimeout(function() {
            muteTimer = null;
            linkClientAudio("fixed mute " + MUTE_DURATION + "ms");
        }, MUTE_DURATION);
    }

    function createAsr() {
        asr = VoxEngine.createASR(asrOptions());
        asr.addEventListener(ASREvents.InterimResult, function(event) {
            var text = event && event.text && String(event.text).trim();
            if (text) onAsrInterim(text);
        });
        asr.addEventListener(ASREvents.Result, function(event) {
            var text = event && event.text && String(event.text).trim();
            if (text) onAsrResult(text);
        });
        // ASR тарифицируется отдельной строкой и в cost звонка не входит.
        asr.addEventListener(ASREvents.Stopped, function(event) {
            if (event && event.cost !== undefined) asr_cost = Number(event.cost) || 0;
        });
        asr.addEventListener(ASREvents.ASRError, function(event) {
            Logger.write("❌ [ASR] " + JSON.stringify(event && (event.error || event.reason || event)));
        });
    }

    // Сокет к синтезу поднимаем заранее — пока идут гудки.
    openTtsSocket();

    // =========================================================================
    // ПОДКЛЮЧЕНИЕ: LLM + VAD (до набора номера)
    // =========================================================================
    Logger.write("🔌 Connecting to LLM (" + LLM_TRANSPORT + ") + Silero VAD...");

    try {
        await connectLlm();
        vad = await Silero.createVAD({
            threshold: VAD_THRESHOLD,
            minSilenceDurationMs: VAD_SILENCE_MS,
            speechPadMs: VAD_SPEECH_PAD_MS
        });
    } catch (err) {
        // Без модели звонить нельзя — абонент услышит только приветствие.
        Logger.write("❌ Failed to connect LLM/VAD: " + err + " — звонок не совершаем");
        isHangingUp = true;
        if (llm) { try { llm.close(); } catch (e2) {} }
        closeTtsSocket();
        VoxEngine.terminate();
        return;
    }

    Logger.write("✅ LLM + VAD ready");

    // Именно «поле присутствует», а не «истинно»: speechStartAt === 0
    // (начало сессии) — валидное значение.
    vad.addEventListener(Silero.VADEvents.Result, function(event) {
        if (!callAnswered || isHangingUp) return;
        var hasStart = event && event.speechStartAt !== undefined && event.speechStartAt !== null;
        var hasEnd = event && event.speechEndAt !== undefined && event.speechEndAt !== null;
        if (hasStart) onSpeechStart();
        if (hasEnd) onSpeechEnd();
    });
    vad.addEventListener(Silero.VADEvents.Error, function(event) {
        Logger.write("❌ [VAD] " + JSON.stringify(event && event.reason));
    });

    // Приветствие известно заранее — кладём его в историю сразу и греем
    // модель тем же префиксом, пока идут гудки.
    history.push({ role: "assistant", content: GREETING });
    warmupLlm();

    // =========================================================================
    // СОВЕРШЕНИЕ ИСХОДЯЩЕГО ЗВОНКА
    // =========================================================================
    Logger.write("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━");
    Logger.write("📞 Calling: " + PHONE_NUMBER + " from " + CALLER_ID);
    Logger.write("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━");

    call = VoxEngine.callPSTN(PHONE_NUMBER, CALLER_ID);

    call.addEventListener(CallEvents.Connected, function() {
        if (callAnswered) return;
        callAnswered = true;
        call_id = call.id();
        Logger.write("✅ OUTBOUND CALL CONNECTED | Call ID: " + call_id);

        try {
            call.record({ stereo: false, lossless: false, hd_audio: true });
            Logger.write("🎙️ Recording started");
        } catch (recordErr) {
            Logger.write("⚠️ Recording failed: " + recordErr);
        }

        // Прицепляем прогретый сокет к звонку
        attachTtsToCall();

        // Приветствие — напрямую в Fish, без раунда к модели
        Logger.write("🤖 AGENT (greeting): \"" + GREETING.substring(0, 60) + "\"");
        logDialog("assistant", GREETING);
        resetTurnState();
        turnFullText = GREETING;
        greetingPending = true;
        greetingSentAt = Date.now();
        speak(GREETING, true);
        armGreetingGuard();

        createAsr();
        startMuteWindow();
    });

    call.addEventListener(CallEvents.RecordStarted, function(event) {
        if (event.url) { record_url = event.url; Logger.write("🎙️ RecordStarted: " + record_url); }
    });
    call.addEventListener(CallEvents.RecordStopped, function(event) {
        if (event.url) record_url = event.url;
        // Запись тарифицируется отдельно и в cost звонка не входит.
        if (event.cost !== undefined) record_cost = Number(event.cost) || 0;
    });

    call.addEventListener(CallEvents.Failed, function(event) {
        Logger.write("❌ OUTBOUND CALL FAILED | Code: " + event.code + " | Reason: " + event.reason);
        callEndHandler(event);
    });
    call.addEventListener(CallEvents.Disconnected, callEndHandler);

    Logger.write("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━");
    Logger.write("🎉 READY (OUTBOUND Fish v2.1 cascade)");
    Logger.write("   🔑 Session: " + call_session_history_id);
    Logger.write("   👂 ASR: " + ASR_PROVIDER + " → 🧠 " + LLM_MODEL + " → 🐟 Fish " + CONFIG.fish_model);
    Logger.write("   🎧 VAD silence: " + VAD_SILENCE_MS + "ms");
    Logger.write("   🤫 Тишина в трубке: переспрос каждые " + SILENCE_PROMPT_MS + "ms, после 2 — прощание");
    Logger.write("   🔇 Mute: " + MUTE_DURATION + "ms (fixed, from Connected)");
    Logger.write("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━");
});
