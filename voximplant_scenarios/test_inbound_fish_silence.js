/*
 * inbound_fish.js: тишина в трубке. Агент договорил, абонент молчит
 * SILENCE_PROMPT_MS → «Алло, вы здесь?», ещё столько же → «Алло, вы меня
 * слышите?», ещё столько же → прощание и hangup. Заглушки — как в
 * test_inbound_fish_proxy.js, SILENCE_PROMPT_MS ускорен до 300 мс.
 *
 *   node voximplant_scenarios/test_inbound_fish_silence.js
 */
const fs = require("fs");
const vm = require("vm");
const path = require("path");

const ID = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee";
const CONFIG = {
    success: true, assistant_type: "fish", assistant_id: ID, assistant_name: "Тестовый Fish",
    api_key: "sk-test", model: "gpt-realtime-2.1", system_prompt: "Ты ассистент.",
    first_phrase: "Здравствуйте! Чем помочь?", language: "ru",
    fish_voice_id: "voice123", fish_model: "s2.1-pro", fish_latency: "balanced", sample_rate: 8000,
    fish_tts_url: "wss://voicyfy.ru/ws/fish/tts/" + ID,
    functions: [],
};

const appHandlers = {};
const logs = [];

function Emitter() {
    this._h = {};
    this.addEventListener = (ev, cb) => { (this._h[ev] = this._h[ev] || []).push(cb); };
    this.fire = (ev, payload) => (this._h[ev] || []).forEach((cb) => cb(payload));
}
class FakeSocket extends Emitter {
    constructor(url) { super(); this.url = url; this.sent = []; this.cleared = 0; this.closed = false; }
    send(data) { this.sent.push(JSON.parse(data)); }
    sendMediaTo(u) { this.mediaTo = u; }
    clearMediaBuffer() { this.cleared++; }
    close() { this.closed = true; }
}
class FakeCall extends Emitter {
    constructor() { super(); this.mediaTo = []; this.hungup = false; }
    id() { return "call-1"; }
    callerid() { return "+70000000000"; }
    answer() { this.answered = true; }
    record() {}
    sendMediaTo(u) { this.mediaTo.push(u); }
    hangup() { this.hungup = true; }
}

let tts = null;
const llmSockets = [];
let vad = null;
let asr = null;
let connectorUsed = false;
let terminated = false;
const httpPosts = [];

const sandbox = {
    console, setTimeout, clearTimeout, Promise, JSON, Math, Date, String, Array, Object, RegExp, Error, Number,
    require: () => {},
    Modules: { ASR: "ASR", Silero: "Silero", OpenAI: "OpenAI" },
    Logger: { write: (m) => logs.push(String(m)) },
    AppEvents: { Started: "Started", CallAlerting: "CallAlerting" },
    CallEvents: { Connected: "Connected", Disconnected: "Disconnected", Failed: "Failed",
                  RecordStarted: "RecordStarted", RecordStopped: "RecordStopped" },
    WebSocketEvents: { OPEN: "WebSocket.Open", MESSAGE: "WebSocket.Message", CLOSE: "WebSocket.Close",
                       ERROR: "WebSocket.Error", MEDIA_STARTED: "WebSocket.MediaStarted",
                       MEDIA_ENDED: "WebSocket.MediaEnded" },
    ASREvents: { InterimResult: "ASR.InterimResult", Result: "ASR.Result", Stopped: "ASR.Stopped", ASRError: "ASR.Error" },
    ASRProfileList: { Yandex: { ru_RU: "yandex-ru" }, Deepgram: { ru: "deepgram-ru" } },
    ASRModelList: { Yandex: { general: "yandex-general" }, Deepgram: { nova2_general: "nova2-general" } },
    Silero: {
        VADEvents: { Result: "Silero.VAD.Result", Error: "Silero.VAD.Error" },
        createVAD: async () => { vad = new Emitter(); vad.close = () => {}; return vad; },
    },
    VoxEngine: {
        addEventListener: (ev, cb) => { appHandlers[ev] = cb; },
        createWebSocket: (url) => {
            const s = new FakeSocket(url);
            if (url.indexOf("/ws/fish/llm/") !== -1) llmSockets.push(s); else tts = s;
            return s;
        },
        createASR: () => { asr = new Emitter(); asr.stop = () => {}; return asr; },
        terminate: () => { terminated = true; },
    },
    Net: {
        httpRequestAsync: async (url, o) => {
            if (url.indexOf("/telephony/config") !== -1) return { code: 200, text: JSON.stringify(CONFIG) };
            if (o && o.postData) httpPosts.push({ url, body: JSON.parse(o.postData) });
            return { code: 200, text: "{}" };
        },
    },
    OpenAI: {
        ChatCompletionsAPIEvents: { ContentDelta: "C.ContentDelta", ContentDone: "C.ContentDone",
                                    Chunk: "C.Chunk", ChatCompletionsAPIError: "C.Error" },
        createChatCompletionsAPIClient: async () => { connectorUsed = true; throw new Error("connector"); },
    },
};
sandbox.global = sandbox;
vm.createContext(sandbox);
const source = fs.readFileSync(path.join(__dirname, "inbound_fish.js"), "utf8")
    .replace(/var SILENCE_PROMPT_MS = \d+;/, "var SILENCE_PROMPT_MS = 300;")
    .replace(/var SILENCE_TICK_MS\s*=\s*\d+;/, "var SILENCE_TICK_MS = 20;");
if (!/var LLM_TRANSPORT\s*=\s*"proxy"/.test(source)) throw new Error("в сценарии LLM_TRANSPORT не \"proxy\"");
vm.runInContext(source, sandbox, { filename: "inbound_fish.js" });

const tick = (ms = 0) => new Promise((r) => setTimeout(r, ms));
function assert(cond, msg) {
    if (!cond) {
        console.error("❌ " + msg);
        logs.forEach((l) => console.error("   " + l));
        process.exit(1);
    }
}

const llm = () => llmSockets[llmSockets.length - 1];
const requests = () => llmSockets.flatMap((s) => s.sent.filter((m) => m.event === "request"));
const lastReq = () => requests().slice(-1)[0];
const server = (msg) => llm().fire("WebSocket.Message", { text: JSON.stringify(msg) });
const chunk = (id, delta, finish) =>
    server({ event: "chunk", id, payload: { choices: [{ index: 0, delta, finish_reason: finish || null }] } });
function reply(id, text) {
    for (const part of text.match(/.{1,4}/g)) chunk(id, { content: part });
    chunk(id, {}, "stop");
    server({ event: "chunk", id, payload: { choices: [], usage: { prompt_tokens: 10, completion_tokens: 5 } } });
    server({ event: "done", id, openai_first_ms: 600, total_ms: 900 });
}
async function userSays(text) {
    vad.fire("Silero.VAD.Result", { speechStartAt: 1 });
    asr.fire("ASR.InterimResult", { text });
    vad.fire("Silero.VAD.Result", { speechEndAt: 2 });
    await tick(250);
}
const ttsTexts = () => tts.sent.filter((m) => m.event === "text").map((m) => m.text);

const speechDone = () => tts.fire("WebSocket.Message", { text: JSON.stringify({ event: "speech_done", remaining_ms: 0 }) });
const prompts = () => ttsTexts().filter((t) => t.indexOf("Алло") === 0);

(async () => {
    appHandlers.Started({ sessionId: "sess-silence" });
    const call = new FakeCall();
    const done = appHandlers.CallAlerting({ call, destination: "74951234567" });
    await tick(10);
    llm().fire("WebSocket.Open");
    await done;
    tts.fire("WebSocket.Open");
    await tick(10);
    assert(ttsTexts()[0] === CONFIG.first_phrase, "приветствие не ушло в синтез");
    reply(1, "Да.");                                      // прогрев

    // Приветствие звучит (speech_done не было) — не переспрашиваем.
    await tick(500);
    assert(prompts().length === 0, "«алло» во время приветствия");
    speechDone();
    await tick(150);
    assert(prompts().length === 0, "«алло» раньше SILENCE_PROMPT_MS");
    await tick(300);
    assert(prompts().length === 1 && prompts()[0] === "Алло, вы здесь?", "нет первого переспроса");

    // Перебивание переспроса работает, ответ абонента обнуляет счётчик.
    vad.fire("Silero.VAD.Result", { speechStartAt: 1 });
    asr.fire("ASR.InterimResult", { text: "да слушаю" });
    vad.fire("Silero.VAD.Result", { speechEndAt: 2 });
    await tick(100);
    assert(tts.sent.some((m) => m.event === "clear"), "переспрос не перебился");
    assert(lastReq().payload.messages.slice(-2)[0].content === "Здравствуйте! Чем помочь? Алло, вы здесь?",
           "переспрос не в истории модели: " + JSON.stringify(lastReq().payload.messages.slice(-3)));
    reply(lastReq().id, "Хорошо, что вас интересует?");
    await tick(10);
    speechDone();
    await tick(450);
    assert(prompts().length === 2 && prompts()[1] === "Алло, вы здесь?", "счётчик не обнулился после ответа");
    speechDone();
    await tick(450);
    assert(prompts()[2] === "Алло, вы меня слышите?", "нет второго переспроса");
    speechDone();
    await tick(450);
    assert(ttsTexts().slice(-1)[0] === "К сожалению, вас не слышно. До свидания!", "нет прощания по тишине");
    assert(!call.hungup, "трубка положена до конца прощания");

    // Во время прощания абонент заговорил — прощание не перебивается, трубку кладём.
    vad.fire("Silero.VAD.Result", { speechStartAt: 3 });
    await tick(400);
    assert(!tts.sent.slice(-2).some((m) => m.event === "clear"), "прощание перебито");
    speechDone();
    await tick(400);
    assert(call.hungup, "трубка не положена после прощания");
    call.fire("Disconnected", { cost: 1, duration: 20 });
    await tick(600);
    const log = httpPosts.find((p) => p.url.indexOf("/voximplant/log") !== -1 && p.body.data && p.body.data.dialog);
    const dialog = log && log.body.data.dialog.map((d) => d.text);
    assert(dialog && dialog.indexOf("Алло, вы меня слышите?") !== -1 &&
           dialog.slice(-1)[0] === "К сожалению, вас не слышно. До свидания!",
           "переспросы не в транскрипте: " + JSON.stringify(dialog));
    console.log("✅ тишина (входящий): «алло» ×2, перебивание переспроса, сброс счётчика, прощание и hangup");

    if (process.env.DUMP_LOG) logs.forEach((l) => console.log("   " + l));
    console.log("\nвсе проверки inbound_fish (тишина) пройдены");
    process.exit(0);
})();
