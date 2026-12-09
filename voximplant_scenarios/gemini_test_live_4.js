/*
 * ТЕСТ: Gemini 4 Live (gemini-4-live) в Voximplant — без бэкенда Voicyfy
 * ====================================================================
 * Цель — послушать, как звучит новая модель в телефонии, и проверить,
 * что модуль Voximplant Gemini её открывает. Конфиг с voicyfy.ru не
 * грузится, функции на наш сервер не ходят, лог диалога не отправляется.
 * Единственная функция — hangup_call (выполняется в самом сценарии).
 *
 * КАК ЗАПУСТИТЬ
 *   1. Создать сценарий gemini_test_live_4 в кабинете Voximplant, вставить
 *      этот код, вписать GEMINI_API_KEY ниже (только в кабинете, в репозиторий
 *      ключ не коммитить).
 *   2. Правило на тестовый номер / SIP-пользователя → этот сценарий, позвонить.
 *
 * ЧТО ИЗВЕСТНО ПРО GEMINI 4 LIVE (документация Google, 12.2026)
 *   • model = "gemini-4-live". Переход с 3.8 Live — только смена имени модели.
 *   • thinkingConfig НЕ шлём: без него быстрый режим (MINIMAL). thinkingBudget
 *     модель не поддерживает. При LOW/MEDIUM/HIGH turnComplete уже не значит
 *     «модель свободна» (нужен interactionStatus) — для теста не трогаем.
 *   • proactiveAudio включён всегда, proactive_audio:false даёт ошибку — не шлём.
 *     enableAffectiveDialog удалён — не шлём.
 *   • sendClientContent разрешён весь сеанс (как у 3.8).
 *   • Голосов > 2000, список Google не публикует; Kore и Puck есть в примерах
 *     Google. Aoede (наш прод-голос) для 4 Live не подтверждён — проверьте.
 *   • Соединение живёт ~10 мин (приходит goAway), поэтому звонок ограничен.
 *
 * ЧТО СМОТРЕТЬ В ЛОГЕ
 *   • "✅ SetupComplete" — модель и конфиг приняты. Если вместо этого
 *     "🔌 WebSocket closed ... code/reason" — не принят какой-то параметр
 *     (пришлите лог целиком).
 *   • "⏱️ ответ через N мс" — от последней расшифровки речи абонента до
 *     первого звука модели (оценка задержки «на слух»).
 *   • 👤 / 🤖 — расшифровки; "🔇 INTERRUPTED" — перебивание;
 *     "📊 usage" — токены (для оценки стоимости).
 *   • "❓ Unknown event" / "ℹ️ ConnectorInformation" — всё необычное.
 *   • LOG_RAW = true — печатать сырой payload каждого события (много строк).
 * ====================================================================
 */

require(Modules.Gemini);

// ─────────────── НАСТРОЙКИ ТЕСТА ───────────────
const GEMINI_API_KEY = "<GEMINI_API_KEY>";
const MODEL = "gemini-4-live";

// Голос: "Kore" (жен.), "Puck" (муж.), "Zephyr" (жен., голос по умолчанию 4 Live),
// "Charon" (муж.), "Aoede" (наш прод-голос, для 4 Live не подтверждён).
const VOICE = "Kore";

// BCP-47 язык речи модели (новое поле speechConfig.languageCode у 3.8 / 4 Live).
// "" — не отправлять: модель сама определит язык по промпту и речи.
// Если голос говорит с акцентом или переходит на английский — поставьте "ru-RU".
const LANGUAGE_CODE = "";

// Встроенный VAD (как в прод-сценарии inbound_gemini v8.0)
const VAD_PREFIX_PADDING_MS = 100;
const VAD_SILENCE_DURATION_MS = 500;

const SETUP_TIMEOUT_MS = 5000;           // ожидание SetupComplete
const GREETING_TIMEOUT_MS = 8000;        // модель не заговорила → повтор триггера
const MAX_CALL_MS = 9 * 60 * 1000;       // соединение Gemini живёт ~10 мин
const HANGUP_FALLBACK_MS = 8000;         // после hangup_call — не дольше этого

const LOG_RAW = false;

const SYSTEM_PROMPT =
    "Ты — Анна, голосовой ассистент компании Voicyfy. Говоришь только по-русски, " +
    "коротко и естественно, как живой человек по телефону: одна-две фразы за раз, " +
    "без списков, эмодзи и markdown. Voicyfy — платформа, где компании создают " +
    "голосовых ИИ-сотрудников: они принимают и совершают звонки, пишут клиентам " +
    "в Telegram и MAX, ведут CRM и ставят задачи. Это тестовый звонок: поддерживай " +
    "разговор на любую тему, отвечай на вопросы, можешь пошутить. Если собеседник " +
    "попросит — расскажи о Voicyfy, прочитай короткое стихотворение или поговори " +
    "с разной интонацией, чтобы он услышал возможности голоса. " +
    "Когда собеседник прощается (пока, до свидания, всё, спасибо, конец) — сначала " +
    "коротко попрощайся, затем вызови функцию hangup_call.";

const GREETING = "Здравствуйте! Это Анна из Voicyfy, тестовый звонок на новой модели. Как вас слышно?";

const TOOLS = [{
    functionDeclarations: [{
        name: "hangup_call",
        description: "Завершить звонок. Вызывай, когда собеседник прощается или хочет закончить разговор. " +
            "Сначала произнеси прощание, потом вызови функцию.",
        parameters: {
            type: "object",
            properties: {
                reason: { type: "string", description: "Коротко: почему завершаем звонок" }
            }
        }
    }]
}];
// ───────────────────────────────────────────────

let sessionId = null;

VoxEngine.addEventListener(AppEvents.Started, function (e) {
    sessionId = e.sessionId;
    Logger.write("🚀 GEMINI 4 LIVE TEST | model=" + MODEL + " voice=" + VOICE +
        " lang=" + (LANGUAGE_CODE || "auto") + " | session " + sessionId);
});

VoxEngine.addEventListener(AppEvents.CallAlerting, async function (e) {
    const call = e.call;
    const t0 = Date.now();
    let client = null;
    let terminating = false;
    let greetingSent = false;
    let greetingAttempts = 0;
    let modelSpoke = false;          // модель начала говорить (дуплекс открыт)
    let audioPlaying = false;        // аудио модели сейчас играет в трубку
    let lastUserSpeechAt = 0;        // последняя расшифровка речи абонента
    let waitingReply = false;        // абонент сказал, ждём звук модели
    let hangupPending = false;
    let greetingTimer = null;
    let hangupTimer = null;
    let maxCallTimer = null;
    let userText = "";
    let botText = "";
    const turns = [];

    function since() { return "+" + (Date.now() - t0) + "ms"; }

    function flushUser() {
        if (userText.trim()) { turns.push("👤 " + userText.trim()); userText = ""; }
    }
    function flushBot() {
        if (botText.trim()) { turns.push("🤖 " + botText.trim()); botText = ""; }
    }

    function finish(reason) {
        if (terminating) return;
        terminating = true;
        Logger.write("📴 FINISH (" + reason + ") " + since());
        [greetingTimer, hangupTimer, maxCallTimer].forEach(function (t) { if (t) clearTimeout(t); });
        flushUser(); flushBot();
        Logger.write("━━━━━━━━ ДИАЛОГ (" + turns.length + " реплик) ━━━━━━━━");
        turns.forEach(function (line) { Logger.write(line); });
        Logger.write("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━");
        try { if (client) client.close(); } catch (err) {}
        try { call.hangup(); } catch (err) {}
        setTimeout(function () { VoxEngine.terminate(); }, 300);
    }

    call.addEventListener(CallEvents.Disconnected, function () { finish("абонент положил трубку"); });
    call.addEventListener(CallEvents.Failed, function () { finish("call failed"); });

    call.ring();
    Logger.write("📞 Входящий: " + call.callerid() + " → " + e.destination + " | RING");

    // ───────────── connectConfig ─────────────
    const speechConfig = { voiceConfig: { prebuiltVoiceConfig: { voiceName: VOICE } } };
    if (LANGUAGE_CODE) speechConfig.languageCode = LANGUAGE_CODE;

    const connectConfig = {
        responseModalities: ["AUDIO"],
        speechConfig: speechConfig,
        systemInstruction: { parts: [{ text: SYSTEM_PROMPT }] },
        inputAudioTranscription: {},
        outputAudioTranscription: {},
        tools: TOOLS,
        realtimeInputConfig: {
            automaticActivityDetection: {
                startOfSpeechSensitivity: "START_SENSITIVITY_HIGH",
                endOfSpeechSensitivity: "END_SENSITIVITY_HIGH",
                prefixPaddingMs: VAD_PREFIX_PADDING_MS,
                silenceDurationMs: VAD_SILENCE_DURATION_MS
            }
        }
        // thinkingConfig, proactivity, enableAffectiveDialog — намеренно не шлём (см. шапку)
    };
    Logger.write("⚙️ connectConfig: " + JSON.stringify(connectConfig).substring(0, 600));

    // ───────────── подключение ─────────────
    let setupDone = false;
    try {
        client = await Gemini.createLiveAPIClient({
            apiKey: GEMINI_API_KEY,
            model: MODEL,
            backend: Gemini.Backend.GEMINI_API,
            connectConfig: connectConfig,
            onWebSocketClose: function (ev) {
                Logger.write("🔌 Gemini WebSocket closed " + since() + " | " + JSON.stringify(ev || {}));
                finish(setupDone ? "Gemini закрыл соединение" : "Gemini закрыл соединение до SetupComplete");
            }
        });
    } catch (err) {
        Logger.write("❌ createLiveAPIClient: " + err);
        finish("не удалось создать клиента");
        return;
    }
    Logger.write("✅ Клиент создан " + since() + ", ждём SetupComplete");

    function onReady(how) {
        if (setupDone || terminating) return;
        setupDone = true;
        Logger.write("✅ SetupComplete (" + how + ") " + since() + " → answer()");
        call.answer();
    }

    // SetupComplete нет в typings, но модуль его шлёт (на нём держится прод inbound_gemini)
    if (Gemini.LiveAPIEvents.SetupComplete) {
        client.addEventListener(Gemini.LiveAPIEvents.SetupComplete, function () { onReady("event"); });
    }
    setTimeout(function () {
        if (!setupDone && !terminating) {
            Logger.write("⚠️ SetupComplete не пришёл за " + SETUP_TIMEOUT_MS + " мс — отвечаем на звонок всё равно");
            onReady("timeout");
        }
    }, SETUP_TIMEOUT_MS);

    // ───────────── события Gemini ─────────────
    client.addEventListener(Gemini.LiveAPIEvents.ServerContent, function (ev) {
        const p = ev && ev.data && ev.data.payload;
        if (!p) return;
        if (LOG_RAW) Logger.write("RAW ServerContent: " + JSON.stringify(p).substring(0, 1500));

        if (p.interrupted) {
            Logger.write("🔇 INTERRUPTED " + since());
            client.clearMediaBuffer();
            flushBot();
        }
        if (p.inputTranscription && p.inputTranscription.text) {
            flushBot();
            userText += p.inputTranscription.text;
            lastUserSpeechAt = Date.now();
            waitingReply = true;
            Logger.write("👤 \"" + p.inputTranscription.text + "\"");
        }
        if (p.outputTranscription && p.outputTranscription.text) {
            flushUser();
            botText += p.outputTranscription.text;
            Logger.write("🤖 \"" + p.outputTranscription.text + "\"");
        }
        if (p.generationComplete) Logger.write("🧩 generationComplete " + since());
        if (p.interactionStatus) Logger.write("🧠 interactionStatus=" + p.interactionStatus);
        if (p.turnComplete) {
            Logger.write("🏁 turnComplete " + since());
            flushUser(); flushBot();
        }
        if (p.goAway) Logger.write("⚠️ goAway: " + JSON.stringify(p.goAway));
        if (p.usageMetadata) Logger.write("📊 usage: " + JSON.stringify(p.usageMetadata));
    });

    client.addEventListener(Gemini.LiveAPIEvents.ToolCall, function (ev) {
        const p = ev && ev.data && ev.data.payload;
        const calls = (p && p.functionCalls) || [];
        calls.forEach(function (fc) {
            Logger.write("🔧 TOOL " + fc.name + " " + JSON.stringify(fc.args || {}) + " " + since());
            let output = "unknown function";
            if (fc.name === "hangup_call") {
                output = "Call will be terminated";
                hangupPending = true;
                // ждём, пока доиграет прощание (MediaEnded), но не дольше HANGUP_FALLBACK_MS
                if (!audioPlaying) {
                    hangupTimer = setTimeout(function () { finish("hangup_call"); }, 2500);
                } else {
                    hangupTimer = setTimeout(function () { finish("hangup_call (fallback)"); }, HANGUP_FALLBACK_MS);
                }
            }
            client.sendToolResponse({
                functionResponses: [{ id: fc.id, name: fc.name, response: { output: output } }]
            });
        });
    });

    client.addEventListener(Gemini.LiveAPIEvents.ToolCallCancellation, function (ev) {
        Logger.write("🚫 ToolCallCancellation: " + JSON.stringify((ev && ev.data) || {}));
    });
    client.addEventListener(Gemini.LiveAPIEvents.ConnectorInformation, function (ev) {
        Logger.write("ℹ️ ConnectorInformation: " + JSON.stringify((ev && ev.data) || {}).substring(0, 800));
    });
    client.addEventListener(Gemini.LiveAPIEvents.Unknown, function (ev) {
        Logger.write("❓ Unknown event: " + JSON.stringify((ev && ev.data) || {}).substring(0, 800));
    });

    client.addEventListener(Gemini.Events.WebSocketMediaStarted, function () {
        audioPlaying = true;
        if (waitingReply && lastUserSpeechAt) {
            Logger.write("⏱️ ответ через " + (Date.now() - lastUserSpeechAt) + " мс (от последней расшифровки абонента)");
        }
        waitingReply = false;
        Logger.write("🎵 audio started " + since());

        if (!modelSpoke) {
            modelSpoke = true;
            if (greetingTimer) { clearTimeout(greetingTimer); greetingTimer = null; }
            // Приветствие пошло — открываем микрофон абонента (полный дуплекс)
            VoxEngine.sendMediaBetween(call, client);
            Logger.write("🎙️ Full duplex ON (приветствие через " + (Date.now() - t0) + " мс от входящего)");
        }
    });

    client.addEventListener(Gemini.Events.WebSocketMediaEnded, function () {
        audioPlaying = false;
        Logger.write("🔈 audio ended " + since());
        if (hangupPending) {
            if (hangupTimer) clearTimeout(hangupTimer);
            hangupTimer = setTimeout(function () { finish("hangup_call"); }, 300);
        }
    });

    // ───────────── приветствие ─────────────
    function sendGreeting() {
        if (terminating || modelSpoke) return;
        greetingAttempts++;
        Logger.write("👋 Greeting trigger #" + greetingAttempts + " " + since());
        client.sendClientContent({
            turns: [{ role: "user", parts: [{ text: "Начни разговор, первым произнеси: \"" + GREETING + "\"" }] }],
            turnComplete: true
        });
        greetingTimer = setTimeout(function () {
            if (modelSpoke || terminating) return;
            if (greetingAttempts < 2) {
                Logger.write("⚠️ Модель молчит " + GREETING_TIMEOUT_MS + " мс — повтор приветствия");
                sendGreeting();
            } else {
                Logger.write("❌ Модель так и не заговорила");
                finish("нет приветствия");
            }
        }, GREETING_TIMEOUT_MS);
    }

    call.addEventListener(CallEvents.Connected, function () {
        Logger.write("✅ Call connected " + since());
        // Звук модели → абоненту сразу; микрофон абонента → модели после начала приветствия
        client.sendMediaTo(call);
        maxCallTimer = setTimeout(function () { finish("лимит теста " + (MAX_CALL_MS / 60000) + " мин"); }, MAX_CALL_MS);
        // Страховка: если FirstAudioPacketReceived не придёт — приветствие через 1.5 с
        setTimeout(function () {
            if (greetingSent || terminating) return;
            greetingSent = true;
            Logger.write("⚠️ FirstAudioPacketReceived не пришёл за 1.5 с — шлём приветствие");
            sendGreeting();
        }, 1500);
    });

    call.addEventListener(CallEvents.FirstAudioPacketReceived, function () {
        if (greetingSent) return;
        greetingSent = true;
        Logger.write("🎙️ FirstAudioPacketReceived " + since());
        sendGreeting();
    });
});
