/*
 * Voximplant OUTBOUND GEMINI Script v6.0 — Gemini 4 Live
 * ====================================================================
 *
 * 🆕 v6.0: Gemini 4 Live (gemini-4-live), как inbound_gemini v9.0
 *   ✅ Модель — константа GEMINI_LIVE_MODEL вместо config.model (бэкенд отдаёт
 *      модель ассистента, сценарий её заменяет). Откат — вернуть на родителя
 *      код v5.4 (файл outbound_gemini) и раскатать. FORCE_LIVE_MODEL = false —
 *      снова брать модель из конфига.
 *   ✅ MODEL_VERSION "4" = как "3.8": без thinkingConfig, sendClientContent,
 *      дуплекс сразу. proactiveAudio у 4 Live всегда включён — поле не шлём.
 *   Остальной код — без изменений относительно v5.4.
 *
 *
 * 🆕 v5.4: Поддержка Gemini 3.8 Live (как inbound_gemini v8.0)
 *   ✅ MODEL_VERSION "2.5" | "3.1" | "3.8" по подстроке CONFIG.model
 *      (сначала 3.8, потом 3.1). IS_31 — производный флаг.
 *   ✅ 3.8: thinkingConfig НЕ отправляется — модель его не принимает,
 *      сетап падал с 1011 "Internal server error while operating" ещё
 *      до callPSTN (номер не набирался, Duration 0s).
 *   ✅ 3.8: текст через sendClientContent и дуплекс — как у 2.5.
 *
 * 🆕 v5.3 (изменения относительно v5.2):
 *   ✅ VAD TUNING: realtimeInputConfig.automaticActivityDetection
 *      (sensitivity HIGH/HIGH, prefixPaddingMs 100, silenceDurationMs 500)
 *      → быстрее детект конца реплики клиента, меньше пауза перед ответом
 *   ✅ proactiveAudio — УДАЛЁН. В телефонии все реплики адресованы
 *      ассистенту; proactivity позволяла модели "решить не отвечать"
 *      на шум/невнятное "да-да, слушаю" → молчание 3-4с → клиент бросает
 *      трубку. Для исходящих это критичнее, чем для входящих.
 *   ✅ SILENCE SAFETY ВОЗВРАЩЕНЫ (v5.0 их убрал из-за бага раннего
 *      срабатывания — теперь реализация честная, как в inbound v7.9):
 *      - SILENCE PING (8с): отсчёт стартует ТОЛЬКО после реального
 *        окончания аудио ассистента (WebSocketMediaEnded), флаг
 *        assistantAudioPlaying блокирует пинг, пока ассистент говорит
 *      - ХАРД-ТАЙМАУТ (180с): обрыв зависших звонков (трубка рядом
 *        с телефоном, молчащий автоответчик) — раньше тарифицировались
 *        неограниченно долго
 *      - SESSION TTL (10 мин) + предупреждение на 9-й минуте: сессия
 *        Gemini Live умирает сама ~на 10-й минуте; без обработки это
 *        внезапный обрыв посреди разговора
 *   ✅ GoAway handling: при получении GoAway ассистент предупреждает
 *      о завершении сессии (перенос из inbound)
 *
 * v5.2: Поддержка Gemini 2.5 И 3.1 в одном сценарии
 *   ✅ IS_31 флаг — определяется по CONFIG.model
 *   ✅ sendRuntimeText() — враппер для отправки текста в Gemini
 *   ✅ thinkingConfig: 2.5 → thinkingBudget:0 / 3.1 → thinkingLevel:"minimal"
 *   ✅ tryTriggerGreeting: использует sendRuntimeText
 *   ✅ handleFunctionCall farewell: использует sendRuntimeText
 *   ✅ Дефолт модели: models/gemini-2.5-flash-native-audio-preview-12-2025
 *
 * Поддерживаемые модели:
 *   "models/gemini-2.5-flash-native-audio-preview-12-2025" → IS_31=false
 *   "gemini-3.1-flash-live-preview"                       → IS_31=true
 *
 * v5.1: НОМЕР ТЕЛЕФОНА В ПРОМТЕ ДЛЯ ИИ
 * v5.0: REMOVED SILENCE TIMEOUT (возвращён в v5.3 в исправленном виде)
 * v4.9: PSTN только после SetupComplete, retry × 1
 * v4.8: Gemini readiness sync
 * v4.7: Fixed task injection
 * v4.6: Structured Dialog
 * ====================================================================
 */

require(Modules.Gemini);
require(Modules.Recorder);

// v6.0: модель для всех звонков сценария (см. шапку)
var GEMINI_LIVE_MODEL = "gemini-4-live";
var FORCE_LIVE_MODEL = true;

var call_session_history_id = null;

VoxEngine.addEventListener(AppEvents.Started, async function(e) {
    call_session_history_id = e.sessionId;
    Logger.write("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━");
    Logger.write("🚀 APP STARTED (OUTBOUND Gemini v6.0 — Gemini 4 Live)");
    Logger.write("🔑 Session History ID captured: " + call_session_history_id);
    Logger.write("🆕 v5.3: VAD HIGH/HIGH, proactiveAudio OFF, silence ping/timeout/TTL restored");
    Logger.write("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━");

    var geminiLiveAPIClient = undefined;
    var call = undefined;
    var isHangingUp = false;
    var isFirstMessage = true;

    // v4.8/v4.9: Флаги синхронизации
    var geminiReady = false;
    var callConnected = false;
    var greetingTriggered = false;

    // v4.9: Retry tracking
    var geminiRetryCount = 0;
    var MAX_GEMINI_RETRIES = 1;
    var GEMINI_INIT_TIMEOUT_MS = 8000;

    // ========================================
    // 🆕 v5.3: ПАРАМЕТРЫ VAD (тюнинг отзывчивости)
    // prefix — фильтр коротких шумов на старте речи (100мс: баланс —
    //   "да"/"нет" распознаются, кашель/щелчки отсеиваются)
    // silence — сколько мс тишины ждать до "клиент закончил реплику"
    //   (главный параметр отзывчивости; медленно → 300-400,
    //    перебивает на паузах → 600-700)
    // ========================================
    var VAD_PREFIX_PADDING_MS = 100;
    var VAD_SILENCE_DURATION_MS = 500;

    // ========================================
    // 🆕 v5.3: ПАРАМЕТРЫ SILENCE SAFETY (перенос из inbound v7.9)
    // SILENCE_PING_MS — через сколько тишины ассистент сам подаёт голос.
    //   Отсчёт стартует ПОСЛЕ реального окончания аудио (MediaEnded).
    // SILENCE_TIMEOUT_MS — хард-обрыв полностью зависших звонков.
    // SESSION WARNING/MAX — Gemini Live сессия живёт ~10 минут;
    //   предупреждаем на 9-й, завершаем на 10-й.
    // ========================================
    var SILENCE_PING_MS = 8000;
    var SILENCE_TIMEOUT_MS = 180000;
    var GEMINI_SESSION_WARNING_MS = 9 * 60 * 1000;
    var GEMINI_SESSION_MAX_MS = 10 * 60 * 1000;

    var record_url = null;
    var call_cost = 0;
    var call_duration = 0;

    // 🆕 v5.2: Флаг версии модели (определяется в createGeminiClient)
    var MODEL_VERSION = "2.5";   // v5.4: "2.5" | "3.1" | "3.8"
    var IS_31 = false;

    // 🆕 v5.3: Флаг — играет ли сейчас аудио ассистента
    // true между WebSocketMediaStarted и WebSocketMediaEnded.
    // Пока true — пинг тишины НЕ взводится и НЕ срабатывает.
    var assistantAudioPlaying = false;

    // 🆕 v5.3: Таймеры silence safety
    var silenceTimeoutId = null;
    var silencePingTimeoutId = null;
    var sessionWarningTimeoutId = null;
    var sessionMaxTimeoutId = null;

    function clearAllSafetyTimers() {
        if (silenceTimeoutId)        { clearTimeout(silenceTimeoutId);        silenceTimeoutId = null; }
        if (silencePingTimeoutId)    { clearTimeout(silencePingTimeoutId);    silencePingTimeoutId = null; }
        if (sessionWarningTimeoutId) { clearTimeout(sessionWarningTimeoutId); sessionWarningTimeoutId = null; }
        if (sessionMaxTimeoutId)     { clearTimeout(sessionMaxTimeoutId);     sessionMaxTimeoutId = null; }
    }

    // ========================================
    // 🆕 v5.3: СБРОС ТАЙМЕРОВ ТИШИНЫ (реализация из inbound v7.9)
    //
    // Активны только в фазе разговора: callConnected && !isFirstMessage
    // (во время приветствия таймеры не нужны — их запустит первый
    //  MediaEnded / turnComplete после приветствия).
    //
    // Пинг (8с): взводится ТОЛЬКО если аудио ассистента сейчас не играет.
    //   Честный отсчёт стартует на WebSocketMediaEnded.
    // Хард-таймаут (180с): взводится всегда в фазе разговора.
    // ========================================
    function resetSilenceTimer() {
        if (silenceTimeoutId)     { clearTimeout(silenceTimeoutId);     silenceTimeoutId = null; }
        if (silencePingTimeoutId) { clearTimeout(silencePingTimeoutId); silencePingTimeoutId = null; }

        if (callConnected && !isHangingUp && !isFirstMessage) {

            // Пинг — только в реальной тишине (аудио ассистента не играет)
            if (!assistantAudioPlaying) {
                silencePingTimeoutId = setTimeout(function() {
                    // double-check: если аудио вдруг играет — пинг пропускаем,
                    // перезапуск придёт на ближайшем MediaEnded
                    if (callConnected && !isHangingUp && !assistantAudioPlaying) {
                        Logger.write("🔔 SILENCE PING: клиент молчит " + (SILENCE_PING_MS / 1000) + "с после конца аудио, подаём голос");
                        sendRuntimeText("Произнеси вслух короткую фразу, чтобы проверить, на связи ли собеседник, например: Алло, вы меня слышите?");
                    } else {
                        Logger.write("🔕 Ping skipped: assistant audio is playing");
                    }
                }, SILENCE_PING_MS);
            }

            // Хард-таймаут — всегда
            silenceTimeoutId = setTimeout(function() {
                Logger.write("⏱️ SILENCE TIMEOUT: " + (SILENCE_TIMEOUT_MS / 1000) + "s — terminating hung call");
                terminateCall();
            }, SILENCE_TIMEOUT_MS);
        }
    }

    // ========================================
    // ПОЛУЧЕНИЕ ПАРАМЕТРОВ
    // ========================================
    var customData = VoxEngine.customData();
    var callData;

    try {
        callData = JSON.parse(customData);
    } catch (error) {
        Logger.write("❌ Failed to parse custom data: " + error);
        VoxEngine.terminate();
        return;
    }

    var PHONE_NUMBER = callData.phone_number;
    var ASSISTANT_ID = callData.assistant_id;
    var CALLER_ID = callData.caller_id || "+1234567890";

    if (!PHONE_NUMBER || !ASSISTANT_ID) {
        Logger.write("❌ Missing required parameters: phone_number or assistant_id");
        VoxEngine.terminate();
        return;
    }

    var MUTE_DURATION_MS = callData.mute_duration_ms || 3000;
    var TIMEZONE = callData.timezone || "Europe/Moscow";

    // CRM контекст
    var CONTACT_NAME = callData.contact_name || "";
    var TASK_TITLE = callData.task_title || "";
    var TASK_DESCRIPTION = callData.task_description || "";
    var CUSTOM_GREETING = callData.custom_greeting || "";

    // API контекст
    var API_TASK = callData.task || "";
    var FIRST_PHRASE_OVERRIDE = callData.first_phrase || "";

    // Тип звонка
    var isCrmCall = !!(CONTACT_NAME || TASK_TITLE || TASK_DESCRIPTION);
    var hasApiTask = !!API_TASK;
    var hasCustomGreeting = !!CUSTOM_GREETING;

    var callType = "API";
    if (isCrmCall && hasApiTask) {
        callType = "CRM+Task";
    } else if (isCrmCall) {
        callType = "CRM";
    } else if (hasApiTask) {
        callType = "API+Task";
    }

    // URLs
    var CONFIG_URL = "https://voicyfy.ru/api/telephony/outbound-config?assistant_id=" + ASSISTANT_ID + "&assistant_type=gemini";
    var FUNCTIONS_URL = "https://voicyfy.ru/api/voximplant/functions/execute";
    var LOG_URL = "https://voicyfy.ru/api/voximplant/log";

    var chat_id = "vox_" + Math.random().toString(36).substring(2, 15);
    var caller_number = "OUTBOUND: " + PHONE_NUMBER;
    var greetingMessage = "";

    Logger.write("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━");
    Logger.write("📞 OUTBOUND CALL PARAMETERS (v5.3)");
    Logger.write("   Target: " + PHONE_NUMBER);
    Logger.write("   Caller ID: " + CALLER_ID);
    Logger.write("   Assistant ID: " + ASSISTANT_ID);
    Logger.write("   Chat ID: " + chat_id);
    Logger.write("   🔇 Mute Duration: " + MUTE_DURATION_MS + "ms");
    Logger.write("   🌍 Timezone: " + TIMEZONE);
    Logger.write("   🔑 Session ID: " + call_session_history_id);
    Logger.write("   🆕 VAD: HIGH/HIGH | prefix " + VAD_PREFIX_PADDING_MS + "ms | silence " + VAD_SILENCE_DURATION_MS + "ms");
    Logger.write("   🆕 Safety: ping " + (SILENCE_PING_MS / 1000) + "s (after MediaEnded) | hard " + (SILENCE_TIMEOUT_MS / 1000) + "s | TTL " + (GEMINI_SESSION_MAX_MS / 60000) + "min");
    Logger.write("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━");

    Logger.write("📋 CALL CONTEXT (Type: " + callType + ")");
    Logger.write("   ───────────────────────────────────");
    if (hasApiTask) {
        Logger.write("   📋 API Task: " + API_TASK.substring(0, 100) + (API_TASK.length > 100 ? "..." : ""));
    } else {
        Logger.write("   📋 API Task: (not set)");
    }
    if (hasCustomGreeting) {
        Logger.write("   💬 Custom Greeting: " + CUSTOM_GREETING.substring(0, 50) + (CUSTOM_GREETING.length > 50 ? "..." : ""));
    } else {
        Logger.write("   💬 Custom Greeting: (not set)");
    }
    if (isCrmCall) {
        Logger.write("   ───────────────────────────────────");
        Logger.write("   👤 Contact Name: " + (CONTACT_NAME || "(not set)"));
        Logger.write("   📌 Task Title: " + (TASK_TITLE || "(not set)"));
        Logger.write("   📝 Task Description: " + (TASK_DESCRIPTION ? TASK_DESCRIPTION.substring(0, 100) + "..." : "(not set)"));
    }
    Logger.write("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━");

    // ========================================
    // STRUCTURED DIALOG
    // ========================================
    var userMessageBuffer = "";
    var assistantMessageBuffer = "";
    var dialogLog = [];
    var currentUserText = "";
    var currentAssistantText = "";
    var lastRole = null;
    var logCounter = 0;
    var functionNameToIdMap = {};

    // ========================================
    // v5.2: ВСПОМОГАТЕЛЬНАЯ ФУНКЦИЯ
    // Отправить текст в Gemini во время разговора.
    // Gemini 2.5 → sendClientContent
    // Gemini 3.1 → sendRealtimeInput (sendClientContent запрещён для runtime)
    // ========================================
    function sendRuntimeText(text) {
        if (IS_31) {
            geminiLiveAPIClient.sendRealtimeInput({ text: text });
        } else {
            geminiLiveAPIClient.sendClientContent({
                turns: [{ role: "user", parts: [{ text: text }] }],
                turnComplete: true
            });
        }
    }

    // ========================================
    // СИНХРОНИЗИРОВАННЫЙ ЗАПУСК ПРИВЕТСТВИЯ
    // v5.2: метод отправки зависит от IS_31
    // ========================================
    function tryTriggerGreeting() {
        if (greetingTriggered || !geminiReady || !callConnected || isHangingUp) return;
        greetingTriggered = true;

        Logger.write("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━");
        Logger.write("👋 TRIGGERING GREETING (Variant A - Synced)");
        Logger.write("   ✅ Gemini ready: YES");
        Logger.write("   ✅ Call connected: YES");
        Logger.write("   📤 Sending simulated 'Алло'");
        Logger.write("   🎯 Expected: " + greetingMessage.substring(0, 50) + "...");
        Logger.write("   🤖 Method: " + (IS_31 ? "sendRealtimeInput" : "sendClientContent") + " (" + MODEL_VERSION + ")");
        Logger.write("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━");

        // v5.2: используем враппер
        sendRuntimeText("Алло");
    }

    // ========================================
    // ФИНАЛИЗАЦИЯ РЕПЛИК
    // ========================================
    function finalizeCurrentTurn() {
        if (currentUserText.trim()) {
            dialogLog.push({ role: "user", text: currentUserText.trim(), ts: Date.now() });
            Logger.write("📝 Finalized USER turn #" + dialogLog.length + ": " + currentUserText.trim().substring(0, 50) + "...");
            currentUserText = "";
        }
        if (currentAssistantText.trim()) {
            dialogLog.push({ role: "assistant", text: currentAssistantText.trim(), ts: Date.now() });
            Logger.write("📝 Finalized ASSISTANT turn #" + dialogLog.length + ": " + currentAssistantText.trim().substring(0, 50) + "...");
            currentAssistantText = "";
        }
    }

    // ========================================
    // ЗАВЕРШЕНИЕ ЗВОНКА
    // 🆕 v5.3: + очистка safety-таймеров
    // ========================================
    var terminateCall = async function() {
        if (isHangingUp) return;
        isHangingUp = true;

        // 🆕 v5.3: снимаем все safety-таймеры
        clearAllSafetyTimers();

        Logger.write("📴 Terminating outbound call...");
        Logger.write("   Target was: " + caller_number);
        Logger.write("   Call type was: " + callType);

        finalizeCurrentTurn();

        if (geminiLiveAPIClient) {
            try { geminiLiveAPIClient.close(); } catch (e) { Logger.write("⚠️ Error closing Gemini: " + e); }
        }

        if (call && record_url) {
            try { call.stopRecord(); } catch (e) {}
        }

        await new Promise(function(resolve) { setTimeout(resolve, 500); });

        try {
            if (call) {
                if (typeof call.cost === "function") call_cost = call.cost() || 0;
                if (typeof call.duration === "function") call_duration = call.duration() || 0;
            }
        } catch (e) { Logger.write("⚠️ Error getting call metrics: " + e); }

        Logger.write("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━");
        Logger.write("💰 BILLING INFO (v5.4):");
        Logger.write("   🔑 Session History ID: " + (call_session_history_id || "NONE"));
        Logger.write("   🤖 Model: " + MODEL_VERSION + " (IS_31=" + IS_31 + ")");
        Logger.write("   💰 Fallback Cost: " + call_cost);
        Logger.write("   ⏱️ Duration: " + call_duration + "s");
        Logger.write("   🎙️ Record URL: " + (record_url ? "YES" : "NONE"));
        Logger.write("   📝 Dialog turns: " + dialogLog.length);
        Logger.write("   🔄 Gemini retries used: " + geminiRetryCount);
        if (call_session_history_id) {
            Logger.write("   ✅ Full cost will be fetched via GetCallHistory API");
        } else {
            Logger.write("   ⚠️ No session ID - using fallback cost only");
        }
        Logger.write("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━");

        if (userMessageBuffer || assistantMessageBuffer || call_session_history_id || dialogLog.length > 0) {
            Logger.write("📤 Sending final log before terminate...");
            try {
                await sendConversationLog(true);
                Logger.write("✅ Final log sent successfully");
            } catch (e) { Logger.write("❌ Error sending final log: " + e); }
        } else {
            Logger.write("⚠️ No messages to log and no session ID");
        }

        if (call) {
            try { call.hangup(); } catch (e) { Logger.write("⚠️ Error hanging up: " + e); }
        }

        setTimeout(function() {
            Logger.write("✅ Outbound call terminated - Total logs: " + logCounter);
            Logger.write("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━");
            VoxEngine.terminate();
        }, 500);
    };

    // ========================================
    // ЛОГИРОВАНИЕ
    // ========================================
    async function sendConversationLog(isFinal) {
        try {
            if (!userMessageBuffer && !assistantMessageBuffer && dialogLog.length === 0) {
                Logger.write("⚠️ Empty buffers and dialog, skipping log");
                return;
            }

            logCounter++;
            var call_id = call ? call.id() : "unknown";

            Logger.write("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━");
            Logger.write("📤 SENDING LOG #" + logCounter + (isFinal ? " (FINAL)" : ""));
            Logger.write("   👤 User (" + userMessageBuffer.length + " chars): " + userMessageBuffer.substring(0, 80) + "...");
            Logger.write("   🤖 Assistant (" + assistantMessageBuffer.length + " chars): " + assistantMessageBuffer.substring(0, 80) + "...");
            Logger.write("   📝 Dialog turns: " + dialogLog.length);
            if (isFinal) {
                Logger.write("   🎙️ Record URL: " + (record_url ? record_url.substring(0, 60) + "..." : "NONE"));
                Logger.write("   🔑 Session History ID: " + (call_session_history_id || "NONE"));
                Logger.write("   💰 Fallback Cost: " + call_cost);
                Logger.write("   ⏱️ Duration: " + call_duration + "s");
                Logger.write("   🤖 IS_31: " + IS_31);
            }
            Logger.write("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━");

            var payload = {
                assistant_id: ASSISTANT_ID,
                chat_id: chat_id,
                call_id: call_id,
                caller_number: caller_number,
                type: "conversation",
                call_type: callType,
                context: {
                    contact_name: CONTACT_NAME,
                    task_title: TASK_TITLE,
                    task_description: TASK_DESCRIPTION,
                    api_task: API_TASK
                },
                data: {
                    user_message: userMessageBuffer,
                    assistant_message: assistantMessageBuffer,
                    dialog: dialogLog
                }
            };

            if (isFinal) {
                if (record_url) payload.record_url = record_url;
                if (call_session_history_id) {
                    payload.call_session_history_id = String(call_session_history_id);
                }
                payload.call_cost = call_cost;
                payload.call_duration = call_duration;
                payload.is_31 = IS_31;
                payload.model_version = MODEL_VERSION;
                // 🆕 v5.3: фиксируем VAD-параметры в финальном логе для A/B анализа
                payload.vad_config = {
                    prefix_padding_ms: VAD_PREFIX_PADDING_MS,
                    silence_duration_ms: VAD_SILENCE_DURATION_MS,
                    start_sensitivity: "HIGH",
                    end_sensitivity: "HIGH",
                    proactive_audio: false
                };
            }

            Logger.write("📡 Sending HTTP POST to: " + LOG_URL);

            var response = await Net.httpRequestAsync(LOG_URL, {
                headers: ["Content-Type: application/json"],
                method: "POST",
                postData: JSON.stringify(payload)
            });

            Logger.write("📡 Response: HTTP " + response.code);

            if (response.code == 200) {
                Logger.write("✅ Log #" + logCounter + " sent successfully");
                if (response.text) {
                    try {
                        var respData = JSON.parse(response.text);
                        Logger.write("   📊 Saved: DB=" + respData.saved_to?.database + ", Sheets=" + respData.saved_to?.google_sheets);
                        Logger.write("   📝 Dialog turns saved: " + (respData.dialog_turns || 0));
                        if (respData.cost_source) Logger.write("   💰 Cost source: " + respData.cost_source);
                        if (respData.call_cost !== undefined) Logger.write("   💰 Final cost: " + respData.call_cost);
                        if (respData.cost_breakdown) {
                            Logger.write("   💰 Breakdown: calls=" + respData.cost_breakdown.calls_cost +
                                        ", records=" + respData.cost_breakdown.records_cost +
                                        ", other=" + respData.cost_breakdown.other_cost);
                        }
                    } catch (e) {}
                }
                if (!isFinal) {
                    userMessageBuffer = "";
                    assistantMessageBuffer = "";
                }
            } else {
                Logger.write("❌ Log failed: HTTP " + response.code);
                Logger.write("   Response: " + response.text);
            }
        } catch (error) {
            Logger.write("❌ Error sending log: " + error);
            if (error.stack) Logger.write(error.stack);
        }
    }

    // ========================================
    // ОБРАБОТКА ФУНКЦИЙ
    // v5.2: farewell через sendRuntimeText
    // ========================================
    async function handleFunctionCall(callId, functionName, args) {
        try {
            Logger.write("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━");
            Logger.write("🔧 PROCESSING FUNCTION: " + functionName);
            Logger.write("📋 Args: " + JSON.stringify(args));
            Logger.write("🆔 Call ID: " + callId);

            if (functionName === "hangup_call") {
                Logger.write("📴 HANGUP REQUESTED");
                if (args.farewell_message) {
                    Logger.write("💬 Farewell: \"" + args.farewell_message + "\"");
                    // v5.2: используем враппер
                    sendRuntimeText("Скажи: \"" + args.farewell_message + "\"");
                    setTimeout(function() { terminateCall(); }, 3000);
                } else {
                    terminateCall();
                }
                geminiLiveAPIClient.sendToolResponse({
                    functionResponses: [{ id: callId, name: functionName, response: { output: "Call will be terminated" } }]
                });
                Logger.write("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━");
                return;
            }

            var cleanArgs = Object.assign({}, args);
            var function_id = cleanArgs.function_id || functionNameToIdMap[functionName];
            delete cleanArgs.function_id;

            if (!function_id) {
                Logger.write("❌ No function_id for: " + functionName);
                geminiLiveAPIClient.sendToolResponse({
                    functionResponses: [{ id: callId, name: functionName, response: { output: "Error: Function ID not found for " + functionName } }]
                });
                Logger.write("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━");
                return;
            }

            var call_id_for_func = call ? call.id() : "unknown";
            var payload = {
                function_id: function_id,
                arguments: Object.assign({}, cleanArgs, { assistant_id: ASSISTANT_ID }),
                call_data: { call_id: call_id_for_func, chat_id: chat_id, assistant_id: ASSISTANT_ID, caller_number: caller_number }
            };

            Logger.write("📤 Calling backend: " + functionName + " (ID: " + function_id + ")");

            var functionResponse = await Net.httpRequestAsync(FUNCTIONS_URL, {
                headers: ["Content-Type: application/json"],
                method: "POST",
                postData: JSON.stringify(payload)
            });

            if (functionResponse.code == 200) {
                var result = JSON.parse(functionResponse.text);
                Logger.write("✅ Function executed successfully");
                geminiLiveAPIClient.sendToolResponse({
                    functionResponses: [{ id: callId, name: functionName, response: { output: JSON.stringify(result) } }]
                });
            } else {
                Logger.write("❌ Function failed: HTTP " + functionResponse.code);
                geminiLiveAPIClient.sendToolResponse({
                    functionResponses: [{ id: callId, name: functionName, response: { output: "Error: HTTP " + functionResponse.code + " - " + functionResponse.text } }]
                });
            }
            Logger.write("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━");
        } catch (error) {
            Logger.write("❌ Error in handleFunctionCall: " + error);
            if (error.stack) Logger.write(error.stack);
            try {
                geminiLiveAPIClient.sendToolResponse({
                    functionResponses: [{ id: callId, name: functionName, response: { output: "Error: " + error } }]
                });
            } catch (e) { Logger.write("❌ Failed to send error response: " + e); }
        }
    }

    // ========================================
    // ФОРМИРОВАНИЕ КОНТЕКСТА
    // ========================================
    function buildContextBlock() {
        var contextBlock = "";
        var hasContent = false;

        if (API_TASK) {
            contextBlock += "══════════════════════════════════════\n";
            contextBlock += "📋 ЗАДАЧА НА ЭТОТ ЗВОНОК\n";
            contextBlock += "══════════════════════════════════════\n";
            contextBlock += API_TASK + "\n";
            contextBlock += "══════════════════════════════════════\n";
            contextBlock += "ВАЖНО: Выполни задачу, описанную выше. Это твоя главная цель в этом звонке.\n";
            contextBlock += "══════════════════════════════════════\n\n";
            hasContent = true;
            Logger.write("   ✅ API_TASK added (" + API_TASK.length + " chars)");
        }

        if (CONTACT_NAME || TASK_TITLE || TASK_DESCRIPTION) {
            contextBlock += "══════════════════════════════════════\n";
            contextBlock += "📋 КОНТЕКСТ ЗВОНКА (CRM)\n";
            contextBlock += "══════════════════════════════════════\n";
            if (CONTACT_NAME) {
                contextBlock += "👤 Клиент: " + CONTACT_NAME + "\n";
                contextBlock += "ВАЖНО: Обращайся к клиенту по имени.\n";
            }
            if (TASK_TITLE) contextBlock += "📌 Задача CRM: " + TASK_TITLE + "\n";
            if (TASK_DESCRIPTION) contextBlock += "📝 Подробности:\n" + TASK_DESCRIPTION + "\n";
            contextBlock += "══════════════════════════════════════\n\n";
            hasContent = true;
            Logger.write("   ✅ CRM context added (contact: " + (CONTACT_NAME || "none") + ")");
        }

        if (!hasContent) Logger.write("   ℹ️ No context block (base prompt only)");
        return contextBlock;
    }

    // ========================================
    // ОПРЕДЕЛЕНИЕ ПРИВЕТСТВИЯ
    // ========================================
    function determineGreeting(configFirstPhrase) {
        if (CUSTOM_GREETING) { Logger.write("   💬 Using CUSTOM_GREETING"); return CUSTOM_GREETING; }
        if (FIRST_PHRASE_OVERRIDE) { Logger.write("   💬 Using first_phrase from API"); return FIRST_PHRASE_OVERRIDE; }
        if (configFirstPhrase) { Logger.write("   💬 Using first_phrase from config"); return configFirstPhrase; }
        Logger.write("   💬 Using default greeting");
        return "Здравствуйте!";
    }

    // ========================================
    // v4.9: ИНИЦИИРОВАНИЕ PSTN ЗВОНКА
    // Вызывается ТОЛЬКО после Gemini SetupComplete
    // ========================================
    function initiatePSTNCall() {
        Logger.write("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━");
        Logger.write("📞 INITIATING PSTN CALL (Gemini is ready!)");
        Logger.write("   Target: " + PHONE_NUMBER);
        Logger.write("   Caller ID: " + CALLER_ID);
        Logger.write("   Call type: " + callType);
        Logger.write("   Gemini retries used: " + geminiRetryCount);
        Logger.write("   IS_31: " + IS_31);
        Logger.write("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━");

        call = VoxEngine.callPSTN(PHONE_NUMBER, CALLER_ID);

        // ========================================
        // ОБРАБОТЧИКИ СОБЫТИЙ ЗВОНКА
        // ========================================
        call.addEventListener(CallEvents.Connected, function() {
            var call_id = call.id();
            Logger.write("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━");
            Logger.write("✅ OUTBOUND CALL CONNECTED");
            Logger.write("   Call ID: " + call_id);
            Logger.write("   Target: " + caller_number);
            Logger.write("   Call type: " + callType);
            if (CONTACT_NAME) Logger.write("   👤 Contact: " + CONTACT_NAME);
            Logger.write("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━");

            Logger.write("🎙️ Starting call recording...");
            call.record({ stereo: false, lossless: false, hd_audio: true });

            // Gemini → Client сразу
            geminiLiveAPIClient.sendMediaTo(call);

            Logger.write("🔇 MICROPHONE MUTED FOR CLIENT (" + MUTE_DURATION_MS + "ms)");

            // Unmute после задержки
            setTimeout(function() {
                if (!isHangingUp) {
                    call.sendMediaTo(geminiLiveAPIClient);
                    Logger.write("🎙️ MICROPHONE UNMUTED - Full bidirectional media active");
                }
            }, MUTE_DURATION_MS);

            // 🆕 v5.3: SESSION TTL — Gemini Live сессия живёт ~10 минут
            sessionWarningTimeoutId = setTimeout(function() {
                Logger.write("⚠️ Gemini session: 1 min remaining");
                if (geminiLiveAPIClient && !isHangingUp && !isFirstMessage) {
                    sendRuntimeText("Пожалуйста, завершите разговор, время сессии подходит к концу.");
                }
            }, GEMINI_SESSION_WARNING_MS);

            sessionMaxTimeoutId = setTimeout(function() {
                Logger.write("⏱️ Gemini session TTL reached — terminating");
                terminateCall();
            }, GEMINI_SESSION_MAX_MS);

            // Ставим флаг и запускаем приветствие
            callConnected = true;
            Logger.write("📞 Call connected, Gemini ready: " + geminiReady);
            tryTriggerGreeting();
        });

        call.addEventListener(CallEvents.RecordStarted, function(event) {
            Logger.write("🎙️ Recording started: " + event.url);
            record_url = event.url;
        });

        call.addEventListener(CallEvents.RecordStopped, function(event) {
            Logger.write("🎙️ Recording stopped");
            if (event.url) record_url = event.url;
            if (event.cost) Logger.write("   Record cost: " + event.cost);
        });

        call.addEventListener(CallEvents.Failed, function(event) {
            Logger.write("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━");
            Logger.write("❌ OUTBOUND CALL FAILED: " + event.code + " - " + event.reason);
            Logger.write("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━");
            if (event.cost !== undefined) call_cost = event.cost;
            if (event.duration !== undefined) call_duration = event.duration;
            terminateCall();
        });

        call.addEventListener(CallEvents.Disconnected, function(event) {
            Logger.write("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━");
            Logger.write("📴 OUTBOUND CALL DISCONNECTED");
            Logger.write("   Target was: " + caller_number);
            if (event.cost !== undefined) { call_cost = event.cost; Logger.write("💰 Event cost: " + call_cost); }
            if (event.duration !== undefined) { call_duration = event.duration; Logger.write("⏱️ Duration: " + call_duration + "s"); }
            Logger.write("🔑 Session ID: " + (call_session_history_id || "NONE"));
            Logger.write("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━");
            terminateCall();
        });
    }

    // ========================================
    // v4.9: ПОДКЛЮЧЕНИЕ ОБРАБОТЧИКОВ GEMINI
    // ========================================
    function attachGeminiHandlers() {

        // ====== SetupComplete → PSTN звонок ======
        geminiLiveAPIClient.addEventListener(
            Gemini.LiveAPIEvents.SetupComplete,
            function(event) {
                Logger.write("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━");
                Logger.write("✅ GEMINI SetupComplete RECEIVED!");
                Logger.write("   Retry count: " + geminiRetryCount);
                if (event && event.data) Logger.write("   " + JSON.stringify(event.data));
                Logger.write("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━");

                geminiReady = true;

                // v4.9: Теперь можно звонить по PSTN!
                if (!call && !isHangingUp) {
                    initiatePSTNCall();
                } else if (callConnected) {
                    tryTriggerGreeting();
                }
            }
        );

        // ====== Tool Calls ======
        geminiLiveAPIClient.addEventListener(
            Gemini.LiveAPIEvents.ToolCall,
            async function(event) {
                Logger.write("🔧 TOOL CALL EVENT");
                try {
                    if (!event || !event.data || !event.data.payload) return;
                    var functionCalls = event.data.payload.functionCalls;
                    if (!functionCalls || functionCalls.length === 0) return;

                    for (var i = 0; i < functionCalls.length; i++) {
                        var fc = functionCalls[i];
                        Logger.write("   🎯 " + fc.name + " (ID: " + fc.id + ")");
                        await handleFunctionCall(fc.id, fc.name, fc.args || {});
                    }
                } catch (error) {
                    Logger.write("❌ Error in ToolCall handler: " + error);
                    if (error.stack) Logger.write(error.stack);
                }
            }
        );

        // ====== ServerContent (транскрипции и dialog) ======
        geminiLiveAPIClient.addEventListener(
            Gemini.LiveAPIEvents.ServerContent,
            async function(event) {
                try {
                    if (!event || !event.data) return;
                    var payload = event.data.payload;
                    if (!payload) return;

                    Logger.write("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━");
                    Logger.write("📨 SERVER CONTENT (" + Object.keys(payload).join(", ") + ")");

                    if (payload.interrupted) {
                        Logger.write("🔇 INTERRUPTED");
                        geminiLiveAPIClient.clearMediaBuffer();
                    }

                    // 🆕 v5.3: GoAway — сервер закрывает соединение, предупреждаем
                    if (payload.goAway) {
                        Logger.write("⚠️ GoAway received — connection closing in " +
                            (payload.goAway.timeLeft || "unknown") + "ms");
                        if (callConnected && !isHangingUp && !isFirstMessage) {
                            sendRuntimeText("Пожалуйста, завершите разговор, время сессии подходит к концу.");
                        }
                    }

                    // Транскрипция пользователя
                    if (payload.inputTranscription) {
                        var text = payload.inputTranscription.text;
                        if (isFirstMessage) {
                            Logger.write("👤 USER (simulated): \"" + text + "\" → skipping");
                        } else {
                            if (lastRole === "assistant" && currentAssistantText.trim()) {
                                dialogLog.push({ role: "assistant", text: currentAssistantText.trim(), ts: Date.now() });
                                Logger.write("📝 Finalized ASSISTANT turn #" + dialogLog.length);
                                currentAssistantText = "";
                            }
                            if (currentUserText && !currentUserText.endsWith(" ")) currentUserText += " ";
                            currentUserText += text;
                            lastRole = "user";
                            if (userMessageBuffer && !userMessageBuffer.endsWith(" ")) userMessageBuffer += " ";
                            userMessageBuffer += text;
                            Logger.write("👤 USER: \"" + text + "\" (turn: " + currentUserText.length + ", total: " + userMessageBuffer.length + ")");
                            // 🆕 v5.3: речь клиента = не тишина → сброс таймеров
                            resetSilenceTimer();
                        }
                    }

                    // Транскрипция ассистента
                    // 🆕 v5.3: НЕ сбрасываем здесь таймеры тишины — транскрипция
                    // приходит быстрее аудио. Якорь тишины — WebSocketMediaEnded.
                    if (payload.outputTranscription) {
                        var text = payload.outputTranscription.text;
                        if (lastRole === "user" && currentUserText.trim()) {
                            dialogLog.push({ role: "user", text: currentUserText.trim(), ts: Date.now() });
                            Logger.write("📝 Finalized USER turn #" + dialogLog.length);
                            currentUserText = "";
                        }
                        if (currentAssistantText && !currentAssistantText.endsWith(" ") && !text.startsWith(" ")) currentAssistantText += " ";
                        currentAssistantText += text;
                        lastRole = "assistant";
                        if (assistantMessageBuffer && !assistantMessageBuffer.endsWith(" ") && !text.startsWith(" ")) assistantMessageBuffer += " ";
                        assistantMessageBuffer += text;
                        Logger.write("🤖 ASSISTANT: \"" + text + "\" (turn: " + currentAssistantText.length + ", total: " + assistantMessageBuffer.length + ")");
                    }

                    // Model turn (для отладки)
                    if (payload.modelTurn && payload.modelTurn.parts) {
                        for (var i = 0; i < payload.modelTurn.parts.length; i++) {
                            if (payload.modelTurn.parts[i].thought) {
                                Logger.write("⚠️ Unexpected thought: " + payload.modelTurn.parts[i].text.substring(0, 100));
                            }
                        }
                    }

                    // Завершение реплики
                    if (payload.turnComplete) {
                        Logger.write("🏁 Turn complete");
                        if (isFirstMessage) {
                            isFirstMessage = false;
                            Logger.write("   ✅ First greeting complete, switching to normal mode");
                            if (currentAssistantText || assistantMessageBuffer) {
                                dialogLog.push({ role: "user", text: "Алло", ts: Date.now() - 1000 });
                                Logger.write("   📝 Added 'Алло' as first user turn");
                                userMessageBuffer = "Алло";
                                if (currentAssistantText.trim()) {
                                    dialogLog.push({ role: "assistant", text: currentAssistantText.trim(), ts: Date.now() });
                                    Logger.write("   📝 Added greeting as first assistant turn");
                                    currentAssistantText = "";
                                }
                                lastRole = "assistant";
                            }
                            // 🆕 v5.3: приветствие завершено → запускаем таймеры тишины.
                            // Если аудио приветствия ещё играет — пинг не взведётся
                            // (assistantAudioPlaying=true), перезапуск придёт на MediaEnded.
                            resetSilenceTimer();
                        } else {
                            // 🆕 v5.3: перезапуск таймеров после каждого хода;
                            // пинг взведётся только если аудио уже доиграло
                            resetSilenceTimer();
                        }
                        Logger.write("   📝 Dialog: " + dialogLog.length + " turns, User: " + userMessageBuffer.length + "ch, Assistant: " + assistantMessageBuffer.length + "ch");
                    }

                    Logger.write("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━");
                } catch (error) {
                    Logger.write("❌ Error in ServerContent: " + error);
                    if (error.stack) Logger.write(error.stack);
                }
            }
        );

        // ====== Прочие события ======
        geminiLiveAPIClient.addEventListener(Gemini.LiveAPIEvents.Unknown, function(event) {
            Logger.write("⚠️ Unknown Event: " + JSON.stringify(event));
        });

        // 🆕 v5.3: MediaStarted — ассистент начал говорить.
        // Пинг тишины невозможен: снимаем таймер, ставим флаг.
        geminiLiveAPIClient.addEventListener(Gemini.Events.WebSocketMediaStarted, function() {
            Logger.write("🎵 Media started (24kHz HD Audio)");
            assistantAudioPlaying = true;
            if (silencePingTimeoutId) {
                clearTimeout(silencePingTimeoutId);
                silencePingTimeoutId = null;
                Logger.write("🔕 Ping timer cancelled: assistant audio started");
            }
        });

        // 🆕 v5.3: MediaEnded — аудио ДОИГРАЛО клиенту.
        // ГЛАВНЫЙ ЯКОРЬ: отсюда стартует честный отсчёт тишины.
        geminiLiveAPIClient.addEventListener(Gemini.Events.WebSocketMediaEnded, function() {
            Logger.write("🎵 Media ended (assistant audio finished playing)");
            assistantAudioPlaying = false;
            if (callConnected && !isHangingUp && !isFirstMessage) {
                Logger.write("⏱️ Silence countdown starts NOW (audio finished)");
                resetSilenceTimer();
            }
        });
    }

    // ========================================
    // 🆕 v5.3: СОЗДАНИЕ GEMINI КЛИЕНТА С RETRY
    // thinkingConfig зависит от IS_31
    // realtimeInputConfig (VAD tuning) — для ОБЕИХ версий
    // proactiveAudio — УДАЛЁН
    // ========================================
    async function createGeminiClient(config, geminiTools, finalSystemPrompt, VOICE_NAME) {
        // v5.2: Читаем модель из конфига, определяем IS_31
        var GEMINI_MODEL = config.model || "models/gemini-2.5-flash-native-audio-preview-12-2025";
        if (FORCE_LIVE_MODEL) {
            Logger.write("   v6.0: модель из конфига (" + (config.model || "—") + ") заменена на " + GEMINI_LIVE_MODEL);
            GEMINI_MODEL = GEMINI_LIVE_MODEL;
        }
        // v5.4: сначала 3.8, потом 3.1 — иначе 3.8 уходит в ветку 2.5
        // и падает на thinkingBudget
        if (GEMINI_MODEL.includes("gemini-4")) {
            MODEL_VERSION = "4";
        } else if (GEMINI_MODEL.includes("3.8")) {
            MODEL_VERSION = "3.8";
        } else if (GEMINI_MODEL.includes("3.1")) {
            MODEL_VERSION = "3.1";
        } else {
            MODEL_VERSION = "2.5";
        }
        IS_31 = (MODEL_VERSION === "3.1");

        var GEMINI_CONNECT_CONFIG = {
            responseModalities: ["AUDIO"],
            speechConfig: { voiceConfig: { prebuiltVoiceConfig: { voiceName: VOICE_NAME } } },
            systemInstruction: { parts: [{ text: finalSystemPrompt }] },
            inputAudioTranscription: { model: "default", language: config.language || "ru" },
            outputAudioTranscription: { model: "default" },
            toolConfig: { functionCallingConfig: { mode: "AUTO" } },

            // ════════════════════════════════════════════════════
            // 🆕 v5.3: ТЮНИНГ ВСТРОЕННОГО VAD (перенос из inbound v7.8)
            // startOfSpeechSensitivity HIGH — легче засчитывает начало
            //   речи (тихая/телефонная речь)
            // endOfSpeechSensitivity HIGH — быстрее фиксирует конец
            // prefixPaddingMs — фильтр коротких шумов на старте
            // silenceDurationMs — сколько тишины ждать до "конец
            //   реплики" (главный параметр отзывчивости)
            // ════════════════════════════════════════════════════
            realtimeInputConfig: {
                automaticActivityDetection: {
                    startOfSpeechSensitivity: "START_SENSITIVITY_HIGH",
                    endOfSpeechSensitivity: "END_SENSITIVITY_HIGH",
                    prefixPaddingMs: VAD_PREFIX_PADDING_MS,
                    silenceDurationMs: VAD_SILENCE_DURATION_MS
                }
            }
        };

        // v5.4: thinkingConfig по версии модели; у 3.8 поля нет вообще
        // (interleaved reasoning) — присланное поле валит сетап
        if (MODEL_VERSION === "3.8" || MODEL_VERSION === "4") {
            // намеренно пусто (у 4 Live без поля — быстрый режим MINIMAL)
        } else if (IS_31) {
            GEMINI_CONNECT_CONFIG.thinkingConfig = { thinkingLevel: "minimal" };
        } else {
            GEMINI_CONNECT_CONFIG.thinkingConfig = { thinkingBudget: 0 };
            // ════════════════════════════════════════════════════
            // 🆕 v5.3: proactiveAudio УДАЛЁН (раньше был enabled для 2.5)
            // Proactivity позволяла модели РЕШАТЬ, отвечать или нет —
            // фича для умных колонок. В исходящем звонке это опаснее
            // всего: невнятное "да-да, слушаю" в шумном месте → модель
            // решила "это не мне" → молчание → клиент бросил трубку.
            // НЕ ВОЗВРАЩАТЬ.
            // ════════════════════════════════════════════════════
        }

        if (geminiTools.length > 0) GEMINI_CONNECT_CONFIG.tools = geminiTools;

        Logger.write("🔌 Creating Gemini client (attempt " + (geminiRetryCount + 1) + ")...");
        Logger.write("   Model: " + GEMINI_MODEL);
        Logger.write("   Version: Gemini " + MODEL_VERSION);
        Logger.write("   VAD: HIGH/HIGH | prefix " + VAD_PREFIX_PADDING_MS + "ms | silence " + VAD_SILENCE_DURATION_MS + "ms");

        geminiLiveAPIClient = await Gemini.createLiveAPIClient({
            apiKey: config.api_key,
            model: GEMINI_MODEL,
            connectConfig: GEMINI_CONNECT_CONFIG,
            backend: Gemini.Backend.GEMINI_API,
            onWebSocketClose: function() {
                Logger.write("🔌 Gemini WebSocket closed");
                if (!isHangingUp) terminateCall();
            }
        });

        Logger.write("✅ Gemini WebSocket connected (attempt " + (geminiRetryCount + 1) + ")");
        Logger.write("   ⚡ Thinking: " + ((MODEL_VERSION === "3.8" || MODEL_VERSION === "4") ? "не отправляется (" + MODEL_VERSION + ")" :
                     (IS_31 ? "thinkingLevel=minimal" : "thinkingBudget=0")) +
                     " | 🎯 Proactive: OFF (v5.3)" +
                     " | 🗣️ Voice: " + VOICE_NAME);

        // Подключаем обработчики
        attachGeminiHandlers();

        // v4.9: Таймаут ожидания SetupComplete
        return new Promise(function(resolve) {
            var timeoutId = setTimeout(function() {
                if (!geminiReady && !isHangingUp) {
                    Logger.write("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━");
                    Logger.write("⚠️ GEMINI INIT TIMEOUT (" + GEMINI_INIT_TIMEOUT_MS + "ms)");
                    Logger.write("   SetupComplete NOT received");
                    Logger.write("   Attempt: " + (geminiRetryCount + 1) + "/" + (MAX_GEMINI_RETRIES + 1));
                    Logger.write("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━");
                    resolve(false);
                }
            }, GEMINI_INIT_TIMEOUT_MS);

            var checkReady = setInterval(function() {
                if (geminiReady) {
                    clearTimeout(timeoutId);
                    clearInterval(checkReady);
                    resolve(true);
                }
                if (isHangingUp) {
                    clearTimeout(timeoutId);
                    clearInterval(checkReady);
                    resolve(false);
                }
            }, 100);
        });
    }

    // ========================================
    // MAIN FLOW
    // ========================================
    try {
        // ====== ЗАГРУЗКА КОНФИГУРАЦИИ ======
        Logger.write("🔄 Loading config...");

        var response = await Net.httpRequestAsync(CONFIG_URL);

        if (response.code != 200) {
            Logger.write("❌ Config failed: HTTP " + response.code);
            VoxEngine.terminate();
            return;
        }

        var config = JSON.parse(response.text);

        if (!config.success || !config.api_key) {
            Logger.write("❌ Config invalid or no API key");
            VoxEngine.terminate();
            return;
        }

        Logger.write("✅ Config loaded: " + config.assistant_name);
        Logger.write("   Model: " + (config.model || "default") + " | Voice: " + config.voice + " | Functions: " + (config.functions ? config.functions.length : 0));

        // Приветствие
        greetingMessage = determineGreeting(config.first_phrase);
        Logger.write("   Greeting: \"" + greetingMessage.substring(0, 50) + "...\"");

        var VOICE_NAME = config.voice || "Aoede";

        // Конвертация функций
        var geminiTools = [];
        if (config.functions && config.functions.length > 0) {
            var functionDeclarations = [];
            for (var i = 0; i < config.functions.length; i++) {
                var tool = config.functions[i];
                var funcDef = (tool.type === "function" && tool.function) ? tool.function : (tool.name ? tool : null);
                if (!funcDef) continue;

                var functionId = (i + 1).toString();
                functionNameToIdMap[funcDef.name] = functionId;

                var desc = funcDef.description;
                if (funcDef.name === "hangup_call") {
                    desc = "CRITICAL FUNCTION: You MUST call this function IMMEDIATELY when user expresses intent to end the call. Trigger phrases include: \"завершим звонок\", \"заверши звонок\", \"положи трубку\", \"пока\", \"до свидания\", \"bye\", \"goodbye\", or ANY farewell expression. This is the ONLY proper way to end the conversation.";
                }

                functionDeclarations.push({ name: funcDef.name, description: desc, parameters: funcDef.parameters });
                Logger.write("   🔧 Function: " + funcDef.name + " → ID: " + functionId);
            }
            geminiTools = [{ functionDeclarations: functionDeclarations }];
        }

        // ====== SYSTEM PROMPT + НОМЕР ТЕЛЕФОНА (v5.1) ======
        Logger.write("🧠 BUILDING SYSTEM PROMPT (v5.3)");
        var baseSystemPrompt = config.system_prompt || "Ты голосовой ассистент. Помогай пользователю.";
        var contextBlock = buildContextBlock();
        var finalSystemPrompt = contextBlock ? (contextBlock + baseSystemPrompt) : baseSystemPrompt;

        finalSystemPrompt += "\n\n" +
            "══════════════════════════════════════\n" +
            "📞 ИНФОРМАЦИЯ О ЗВОНКЕ\n" +
            "══════════════════════════════════════\n" +
            "Тип звонка: ИСХОДЯЩИЙ (ты звонишь абоненту)\n" +
            "Номер абонента (кому звоним): " + PHONE_NUMBER + "\n" +
            "Caller ID (с какого номера): " + CALLER_ID + "\n" +
            "ID звонка: " + chat_id + "\n" +
            "══════════════════════════════════════\n" +
            "Используй номер абонента при необходимости: для идентификации клиента, " +
            "поиска в CRM, персонализации общения. Если у тебя есть функция для поиска " +
            "клиента по номеру — вызови её в начале разговора.\n" +
            "══════════════════════════════════════";

        Logger.write("   📞 Phone number added to system prompt: " + PHONE_NUMBER);

        // Блок приветствия
        if (greetingMessage) {
            finalSystemPrompt += "\n\n" +
                "══════════════════════════════════════\n" +
                "🎯 КРИТИЧЕСКИ ВАЖНО - ПРИВЕТСТВИЕ\n" +
                "══════════════════════════════════════\n" +
                "Когда пользователь говорит 'Алло', 'Привет', 'Здравствуйте' или любое приветствие - " +
                "ты ДОЛЖНА НЕМЕДЛЕННО произнести ТОЧНО это приветствие:\n\n" +
                "\"" + greetingMessage + "\"\n\n" +
                "Не изменяй текст приветствия. Не добавляй ничего перед ним. Говори сразу, без задержки.\n" +
                "══════════════════════════════════════";
        }

        Logger.write("   📝 Final prompt: " + finalSystemPrompt.length + " chars");

        // ========================================
        // ПОДКЛЮЧЕНИЕ К GEMINI С RETRY
        // ========================================
        Logger.write("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━");
        Logger.write("🔌 GEMINI CONNECTION (with retry support)");
        Logger.write("   Max retries: " + MAX_GEMINI_RETRIES);
        Logger.write("   Init timeout: " + GEMINI_INIT_TIMEOUT_MS + "ms");
        Logger.write("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━");

        var geminiSuccess = await createGeminiClient(config, geminiTools, finalSystemPrompt, VOICE_NAME);

        // Retry если первая попытка не удалась
        if (!geminiSuccess && !isHangingUp && geminiRetryCount < MAX_GEMINI_RETRIES) {
            geminiRetryCount++;
            Logger.write("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━");
            Logger.write("🔄 RETRYING GEMINI CONNECTION (attempt " + (geminiRetryCount + 1) + ")");
            Logger.write("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━");

            if (geminiLiveAPIClient) {
                try { geminiLiveAPIClient.close(); } catch (e) {}
            }
            geminiReady = false;

            await new Promise(function(resolve) { setTimeout(resolve, 1000); });

            geminiSuccess = await createGeminiClient(config, geminiTools, finalSystemPrompt, VOICE_NAME);
        }

        // Если всё ещё не удалось
        if (!geminiSuccess && !isHangingUp) {
            Logger.write("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━");
            Logger.write("❌ GEMINI INIT FAILED after " + (geminiRetryCount + 1) + " attempt(s)");
            Logger.write("   ✅ NO PSTN CALL WAS MADE - 0₽ lost!");
            Logger.write("   Terminating session");
            Logger.write("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━");
            VoxEngine.terminate();
            return;
        }

        Logger.write("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━");
        Logger.write("✅ ALL HANDLERS READY");
        Logger.write("🎉 READY FOR OUTBOUND CONVERSATION (v5.4)");
        Logger.write("🔧 PRODUCTION v5.4:");
        Logger.write("   🤖 Model: Gemini " + MODEL_VERSION + (IS_31 ? " → sendRealtimeInput" : " → sendClientContent"));
        Logger.write("   🔇 Mute: " + MUTE_DURATION_MS + "ms");
        Logger.write("   👋 Greeting: Synced 'Алло' | 🎙️ Recording: ON");
        Logger.write("   📞 Phone in prompt: " + PHONE_NUMBER);
        Logger.write("   🆕 VAD: HIGH/HIGH | prefix " + VAD_PREFIX_PADDING_MS + "ms | silence " + VAD_SILENCE_DURATION_MS + "ms | proactiveAudio OFF");
        Logger.write("   🆕 Safety: ping " + (SILENCE_PING_MS / 1000) + "s (after MediaEnded) | hard timeout " + (SILENCE_TIMEOUT_MS / 1000) + "s | Session TTL " + (GEMINI_SESSION_MAX_MS / 60000) + "min + GoAway");
        Logger.write("   PSTN after Gemini ready: ENABLED");
        Logger.write("   Gemini retry: " + MAX_GEMINI_RETRIES + " (timeout: " + GEMINI_INIT_TIMEOUT_MS + "ms)");
        Logger.write("   Hangup managed by AI (hangup_call function)");
        Logger.write("   🔑 Session ID: " + (call_session_history_id || "CAPTURED"));
        Logger.write("   📋 Call type: " + callType);
        Logger.write("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━");

    } catch (error) {
        Logger.write("❌ CRITICAL ERROR: " + error);
        if (error.stack) Logger.write(error.stack);
        VoxEngine.terminate();
    }
});
