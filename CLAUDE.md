# Voicyfy (WellcomeAI) — SaaS Voice AI Platform

## Overview

Voicyfy is a SaaS platform for creating and managing AI-powered voice assistants. Users can build conversational agents using OpenAI Realtime API, Google Gemini Live, xAI Grok Voice, and ElevenLabs — then connect them to telephony (Voximplant) or embed as web widgets. The platform includes a CRM, knowledge base, conversation analytics, partner program, and subscription billing.

**Production URL:** https://voicyfy.ru
**Version:** 3.0.0
**Python:** 3.10.11
**Hosting:** Render (Frankfurt region)

## Tech Stack

- **Backend:** FastAPI + Uvicorn + Gunicorn (Python 3.10)
- **Database:** PostgreSQL (via SQLAlchemy 2.x ORM, Alembic migrations)
- **Frontend (landing):** React + Vite (builds to `backend/static/landing/`)
- **Frontend (app pages):** Vanilla HTML/CSS/JS in `backend/static/`
- **WebSocket:** Native FastAPI WebSocket for real-time voice streaming
- **Storage:** Cloudflare R2 (S3-compatible)
- **Vector DB:** Pinecone (knowledge base search)
- **External APIs:** OpenAI, Google Gemini, xAI Grok, ElevenLabs, Voximplant, YooKassa (payments)

## Project Structure

```
├── main.py                  # Entry point, Gunicorn/Uvicorn setup, import redirect
├── app.py                   # FastAPI app init, middleware, routes, startup events
├── gunicorn_config.py       # Gunicorn production config
├── render.yaml              # Render deployment config
├── requirements.txt         # Python dependencies
├── alembic/                 # Database migrations
│   ├── env.py
│   └── versions/            # Migration scripts
├── backend/
│   ├── api/                 # API route handlers (FastAPI routers)
│   │   ├── auth.py          # JWT auth (register, login, token refresh)
│   │   ├── users.py         # User profile and settings
│   │   ├── assistants.py    # OpenAI assistant CRUD
│   │   ├── gemini_assistants.py  # Gemini assistant CRUD
│   │   ├── grok_assistants.py    # Grok assistant CRUD
│   │   ├── elevenlabs.py    # ElevenLabs agent management
│   │   ├── websocket.py     # OpenAI Realtime WebSocket proxy
│   │   ├── gemini_ws.py     # Gemini Live WebSocket proxy
│   │   ├── grok_ws.py       # Grok Voice WebSocket proxy
│   │   ├── telephony.py     # Outbound calls, call scheduling
│   │   ├── voximplant.py    # Voximplant telephony integration
│   │   ├── conversations.py # Conversation history and analytics
│   │   ├── contacts.py      # CRM contacts management
│   │   ├── knowledge_base.py # Knowledge base (Pinecone)
│   │   ├── payments.py      # YooKassa payment processing
│   │   ├── subscriptions.py # Subscription plan management
│   │   ├── partners.py      # Partner/referral program
│   │   ├── embeds.py        # Embeddable widget pages
│   │   ├── functions.py     # Custom function management
│   │   └── admin.py         # Admin panel endpoints
│   ├── core/                # App core
│   │   ├── config.py        # Pydantic settings (env vars)
│   │   ├── security.py      # JWT token creation/validation
│   │   ├── dependencies.py  # FastAPI dependencies (get_current_user, etc.)
│   │   ├── scheduler.py     # Subscription expiry checker
│   │   ├── task_scheduler.py # Automated call task scheduler
│   │   └── logging.py       # Logging configuration
│   ├── models/              # SQLAlchemy ORM models
│   │   ├── user.py          # User model
│   │   ├── assistant.py     # OpenAI AssistantConfig
│   │   ├── gemini_assistant.py  # GeminiAssistantConfig
│   │   ├── grok_assistant.py    # GrokAssistantConfig
│   │   ├── elevenlabs.py    # ElevenLabsAgent, ElevenLabsConversation
│   │   ├── conversation.py  # Conversation model
│   │   ├── contact.py       # CRM Contact model
│   │   ├── subscription.py  # Subscription, SubscriptionPlan
│   │   ├── task.py          # Scheduled call tasks
│   │   ├── partner.py       # Partner referral model
│   │   ├── embed_config.py  # Embeddable widget config
│   │   └── ...
│   ├── schemas/             # Pydantic request/response schemas
│   ├── services/            # Business logic layer
│   │   ├── auth_service.py          # Authentication logic
│   │   ├── assistant_service.py     # OpenAI assistant operations
│   │   ├── conversation_service.py  # Conversation CRUD
│   │   ├── elevenlabs_service.py    # ElevenLabs API client
│   │   ├── google_sheets_service.py # Google Sheets integration
│   │   ├── payment_service.py       # YooKassa payment logic
│   │   ├── pinecone_service.py      # Pinecone vector search
│   │   ├── r2_storage.py            # Cloudflare R2 file storage
│   │   ├── partner_service.py       # Partner program logic
│   │   ├── telegram_notification.py # Telegram notifications
│   │   ├── notification_service.py  # General notifications
│   │   └── llm_streaming/          # LLM streaming utilities
│   ├── functions/           # Modular AI function calling system
│   │   ├── base.py          # Base function class
│   │   ├── registry.py      # Function discovery and registry
│   │   ├── add_google_sheet_row.py
│   │   ├── search_pinecone.py
│   │   ├── send_telegram_notification.py
│   │   ├── send_webhook.py
│   │   ├── query_llm.py
│   │   ├── hangup_call.py
│   │   ├── get_current_time.py
│   │   ├── create_crm_voicyfy_task.py
│   │   ├── api_request.py
│   │   ├── read_google_doc.py
│   │   └── start_browser_task.py
│   ├── websockets/          # WebSocket handlers for real-time voice
│   │   ├── handler.py               # OpenAI Realtime handler
│   │   ├── handler_gemini.py        # Gemini Live handler
│   │   ├── handler_grok.py          # Grok Voice handler
│   │   ├── openai_client.py         # OpenAI WS client
│   │   ├── gemini_client.py         # Gemini WS client
│   │   ├── grok_client.py           # Grok WS client
│   │   ├── voximplant_handler.py    # Telephony WS bridge
│   │   ├── voximplant_adapter.py    # Voximplant audio adapter
│   │   └── sentence_detector.py     # Sentence boundary detection
│   ├── utils/               # Utility modules
│   ├── db/                  # Database session management
│   └── static/              # All frontend HTML/CSS/JS pages
│       ├── landing/         # React landing page (built)
│       ├── agents.html      # OpenAI agents management page
│       ├── gemini-agents.html   # Gemini agents page
│       ├── grok-agents.html     # Grok agents page
│       ├── dashboard.html       # User dashboard
│       ├── telephony.html       # Telephony settings
│       ├── conversations.html   # Conversation history
│       ├── crm.html             # CRM contacts list
│       ├── crm-contact.html     # Individual contact view
│       ├── knowledge-base.html  # Knowledge base management
│       ├── settings.html        # User settings
│       ├── admin.html           # Admin panel
│       ├── agents/              # JS modules for agents page
│       │   ├── index.js         # Main agents logic
│       │   ├── api.js           # API client
│       │   └── ui.js            # UI rendering
│       └── js/                  # Shared JS modules
├── frontend/                # React landing page source
│   ├── src/
│   │   ├── App.jsx
│   │   ├── components/      # Navbar, Footer, PricingSection, etc.
│   │   ├── hooks/           # useAuth, useEmailVerification, useReferralTracker
│   │   └── utils/           # api.js, notifications.js
│   ├── package.json
│   └── vite.config.js
└── chrome-extension/        # Chrome extension (side panel + popup)
    ├── manifest.json
    ├── background.js
    ├── popup/
    └── sidepanel/
```

## Running the Project

### Local Development
```bash
pip install -r requirements.txt
# Set env vars in .env (DATABASE_URL, OPENAI_API_KEY, JWT_SECRET_KEY, etc.)
python main.py
# Server starts at http://localhost:5050
```

### Production (Render)
```bash
gunicorn -k uvicorn.workers.UvicornWorker -w 4 -b 0.0.0.0:$PORT main:application
```

### Frontend Landing (development)
```bash
cd frontend && npm install && npm run dev
# Build: npm run build (outputs to backend/static/landing/)
```

### ⚠️ ОБЯЗАТЕЛЬНО: пересборка лендинга после правок `frontend/`

Render собирает **только Python** (`buildCommand: pip install -r requirements.txt` в `render.yaml`).
`npm run build` при деплое **не запускается**. Прод отдаёт закоммиченный бандл из
`backend/static/landing/` (см. `app.py` → `FileResponse("backend/static/landing/index.html")`).

Поэтому любые изменения в `frontend/src/**` **не попадут на прод**, пока бандл не пересобран
и не закоммичен. Это уже приводило к тому, что лендинг месяц показывал устаревший контент.

После **любой** правки в `frontend/`:
```bash
cd frontend && npm ci && npm run build
cd .. && git add -A backend/static/landing frontend
```
Имена ассетов хешированные (`index-<hash>.js`), Vite чистит `outDir` — старый файл
удаляется, новый добавляется, `index.html` обновляет ссылки. Все три изменения
(удаление старого JS, новый JS, изменённый `index.html`) должны попасть в коммит.

Проверка перед коммитом — в `git status` рядом с правками в `frontend/src/**`
обязаны быть изменения в `backend/static/landing/`. Если их нет — сборка не выполнена.

### Пререндер лендинга (SEO)

`npm run build` после сборки запускает `frontend/scripts/prerender.mjs`: он рендерит
`App` в строку (`src/entry-server.jsx`) и вставляет готовый HTML в `#root` бандла плюс
JSON-LD FAQPage из `components/Faq.jsx`. В браузере `main.jsx` гидрирует разметку.
Поэтому компоненты лендинга **не должны обращаться к `window`/`document`/`localStorage`
во время рендера** — только в `useEffect` и обработчиках. Случайности (shuffle, Date)
тоже только после монтирования, иначе серверная и клиентская разметка разойдутся.
SEO-маршруты (`/robots.txt`, `/sitemap.xml`, `/llms.txt`) — `backend/api/seo.py`;
новую публичную страницу добавляйте в `PUBLIC_PAGES`, страницу кабинета — в `PRIVATE_PATHS`
и ставьте ей `<meta name="robots" content="noindex, nofollow">`.

## v6.0: единый ЛК, серверные ключи и кошелёк (ветка 0909-refactoring-v1)

- **Одна страница ассистентов** `backend/static/voice-assistants.html` заменяет `agents.html`,
  `gemini-agents.html`, `cartesia-agents.html`, `yandex-agents.html`, `cascade.html`,
  `fish-agents.html`, `knowledge-base.html`. Старые URL редиректятся в `app.py`
  (`LEGACY_PROVIDER_PAGES`), сами файлы оставлены для отката. Бэкенд и таблицы
  ассистентов не менялись: страница дёргает CRUD-API нужного провайдера по выбранной модели.
  Cartesia скрыта из витрины (тариф `is_enabled=false`), но существующие ассистенты работают.
- **Общий сайдбар** `backend/static/js/sidebar.js`: страницы держат пустой
  `<nav class="sidebar-nav" id="sidebar-nav"></nav>`, меню рисует скрипт (плюс карточка
  кошелька и модалка пополнения). Не копируйте меню руками в HTML.
- **Серверные ключи** `backend/services/provider_keys.py`: свой ключ в профиле → бесплатно,
  нет ключа → ключ из env (`OPENAI_API_KEY`, `GEMINI_API_KEY`, `FISH_API_KEY`,
  `YANDEX_API_KEY`+`YANDEX_FOLDER_ID`, `CARTESIA_API_KEY`) и списание с кошелька. Ключи в БД
  не копируются, подмена в точках выдачи: WS-хендлеры виджета и `/api/telephony/config`,
  `/api/telephony/outbound-config` (`resolve_scenario_keys`).
- **Кошелёк** (`users.wallet_balance`, копейки): `backend/services/wallet_service.py`
  (посекундно, минимум 10 с, в минус не уходим, идемпотентность по `ref_key`),
  `backend/services/voice_billing.py` (сессия виджета: списание раз в 60 с, стоп при нуле),
  телефония списывается по отчёту `POST /api/voximplant/log` (`call_duration`).
  Лимита длительности звонка пока нет (сценарии Voximplant не правим).
  Тарифы в таблице `voice_model_tariffs` (правка из админки, `/api/wallet/admin/tariffs`),
  журнал в `wallet_transactions`. Каскад бесплатен, каскад-кредиты за флагом
  `CASCADE_CREDITS_BILLING`. Роутер: `backend/api/wallet.py` (`/api/wallet`).
- **База знаний** принадлежит пользователю (`pinecone_configs.user_id`), к ассистенту
  подключается строкой `Pinecone namespace: <ns>` в промпте (таб «База знаний»).
- **Fish Audio** работает только на серверном `FISH_API_KEY`: свой ключ Fish пользователь
  не указывает (карточки в настройках нет, `provider_keys.resolve("fish")` колонку
  `users.fish_api_key` не читает, она оставлена для отката), поэтому модель всегда по
  тарифу. Голоса: готовые `FISH_VOICES` в `backend/models/fish_assistant.py` (Светлана
  по умолчанию, Сергей) плюс свой `reference_id` из fish.audio; пустой `fish_voice_id`
  бэкенд заменяет на `DEFAULT_FISH_VOICE_ID`. Список дублируется во фронте
  (`agent/instructions-voice.js`, fallback в `voice-assistants.html`), справочник —
  `GET /api/fish-assistants/options`.

## Обязательный онбординг (ветка 1909-pamatb)

Новый пользователь после регистрации не попадает в кабинет, пока не создаст
ассистента и не включит тестовый номер: `users.onboarding_completed_at` (NULL —
онбординг не пройден; существующим пользователям проставлен при добавлении колонки,
`ensure_onboarding_columns` в `app.py` / миграция `add_user_onboarding`). `/users/me`
отдаёт `onboarding_completed`; `backend/static/js/sidebar.js` при `false` редиректит
с любой страницы на `voice-assistants.html?onboarding=1` (шаг 1: только редактор
нового ассистента, Fish предвыбран) → после сохранения
`telephony.html?onboarding=1&assistant_type=&assistant_id=` (шаг 2: только карточка
тестового номера, ассистент предвыбран), остальные пункты меню — класс `ob-locked`.
Флаг снимает `TestNumberService.start`: аренда онбординга помечается
`test_number_leases.is_onboarding` и в лимит попыток не входит (после онбординга
остаётся обычная попытка). Блокировка только в интерфейсе, API не ограничен; админов
не касается.

## Память агента (ветка 1909-pamatb)

У Voicyfy Agent есть собственная память, отдельная от памяти контактов
(`agent_contacts.memory`): колонка `agent_configs.memory` (JSONB), заметки с id по
секциям `instructions` (правила владельца), `observations` (наблюдения агента), `plans`
(намерения). Логика в `backend/services/agent_memory.py`: правки **только точечные**
(`add` / `update` по id / `delete` по id) под `FOR UPDATE`, полной перезаписи нет.
Блок «ПАМЯТЬ АГЕНТА» приклеивается к user-сообщению во всех фазах оркестратора v3
(system-промпт остаётся статичным ради кэша). Агент правит память тулзой
`update_agent_memory`, владелец — карточкой «Память агента» на `agent.html`
(`backend/static/agent/memory.js`, API `/api/agent/memory`). Лимиты: 60 заметок,
400 символов на заметку, 8000 символов всего. Колонка добавляется на старте
(`ensure_agent_memory_column` в `app.py`) и миграцией `add_agent_memory`.

## Устойчивость к обрыву БД (ветка 1909-pamatb)

Прод — один процесс uvicorn, запросы к БД синхронные, поэтому любое долгое ожидание базы
замораживает весь сервер. Защита в `backend/db/session.py`: `connect_timeout`, короткий
`pool_timeout`, TCP keepalive; `release_db_connection(db)` в WS-хендлерах сразу после
загрузки конфига (соединение не держится весь звонок); `ConversationService.save_conversation`
повторяет запись на свежей сессии при обрыве соединения; `/health` проверяет базу и отдаёт
503, чтобы Render перезапускал инстанс сам. Синхронные SDK (Pinecone, OpenAI-эмбеддинги,
`requests`) и опросы БД в фоновых циклах идут через `asyncio.to_thread`, чтобы не
останавливать loop; новый синхронный сетевой вызов или запрос к БД в `async def`
добавляйте только так. Подробнее — `backend/db/claude-db.md`.

## Контакты агента обзвона: экспорт и пагинация (ветка 1909-pamatb)

- **Экспорт базы** `GET /api/agent/contacts/export` → xlsx (`backend/services/contact_export_service.py`,
  openpyxl, файл в памяти). Два листа: «Контакты» (данные + стадия + итог последнего звонка +
  память агента + ближайший шаг; первые пять колонок совпадают с шаблоном импорта) и «Звонки»
  (все завершённые звонки/сообщения с транскриптами). Всегда вся база выбранного агента,
  время в МСК. Роут объявлен до `/contacts/{contact_id}`. Кнопки «Экспорт» — в модалке
  контактов, футере воронки и карточке «Контакты» на дашборде (`exportContacts` в `contacts.js`).
- **Пагинация.** Список контактов и воронка раньше показывали максимум 100/200 записей.
  Теперь список подгружается по 100 кнопкой «Показать ещё», воронка грузит каждую стадию
  отдельным запросом `GET /contacts?status=` по 100 карточек с кнопкой «Ещё» в колонке.
  Фильтр `status=active` на бэке включает и легаси-статусы вне воронки (напр. `calling`).

## Импорт контактов агента: до 10 000 строк (ветка 1909-pamatb)

`MAX_IMPORT_ROWS = 10000`, файл до 10 МБ (`backend/services/contact_import_service.py`).
Превью (`/contacts/import/preview`) разбирает файл через `asyncio.to_thread` и отдаёт только
первые 200 ошибок/дублей плюс `errors_count`/`duplicates_count` (полный список — в xlsx ошибок).
Запись (`_run_contacts_import` в `backend/api/agent.py`) — синхронная функция: BackgroundTasks
гоняет её в пуле потоков, event loop не блокируется. Пачки по `IMPORT_CHUNK_SIZE`=500 с
`add_all` + коммитом, id контактов генерируются на клиенте (без flush на строку). Прогресс —
JSON `job-<token>.json` рядом с превью (`save_import_job`/`load_import_job`, запись атомарная),
читается `GET /contacts/import/status/{token}`; фронт (`pollImportStatus` в `agent/import.js`)
опрашивает раз в секунду и рисует прогресс-бар. Повторный execute по тому же токену не
запускает второй импорт. Хранилище в файле рассчитано на один процесс (как сейчас на проде).

**Время звонков при импорте (ветка 2611-2026).** Колонка времени узнаётся по заголовку без скобок и пояснений
(`_norm_header`: «Когда звонить (МСК)» из нашего шаблона → «когда звонить»; раньше она не совпадала с синонимами,
и все задачи молча вставали на «через 60 минут»), а если точного совпадения нет — по словам «когда / дата / время /
звонить» (`_looks_like_schedule_header`, кроме «дата рождения / создания / заказа…»). `assign_schedule` отдаёт
счётчики и `time_source` строки: `file` — время из файла (МСК); `date_only` — дата без времени (текст без `ЧЧ:ММ`
или ячейка-дата с 00:00) → начало рабочих часов агента в этот день (круглосуточный — 9:00); `past` — дата уже прошла
→ как пустая; `auto` — через `FIRST_GROUP_DELAY_MINUTES`=60, группами по 5 с шагом 30 с. Превью отдаёт `schedule`
(колонка, счётчики, `unrecognized_date_columns` — колонки с датами, не взятые временем звонка) — `import.js`
(`renderImportScheduleLines`) показывает строки и предупреждение. Тест: `python test_contact_import_schedule.py`.

**Календарь задач после большого импорта (ветка 2611-2026).** Календарь (`agent/tasks-calendar.js`) грузил
`GET /api/agent/tasks?limit=500`, поэтому после импорта 2416 контактов показывал только первые 500 задач (до ~30.11),
хотя в базе были все до 11.12 — выглядело как «задачи не проставились». Теперь сетка — по счётчикам
`GET /api/agent/tasks/calendar` (`{total, days: {"YYYY-MM-DD": n}}`, GROUP BY дню МСК, без лимита), а задачи
дня — `GET /api/agent/tasks?date=YYYY-MM-DD` (лимит до 2000; `_msk_day_bounds_utc` общий с массовым удалением).

## Контакты агента обзвона: фильтры и массовые действия для ИИ (ветка 1909-pamatb)

Инструменты оркестратора в `backend/services/agent_tools.py` работают через общий фильтр
`_contact_filter_query` (`CONTACT_FILTER_PROPERTIES`: query, stage/stages, company,
attempts_min/max, never_called, called_at_least_once, not_called_days, called_within_days,
created_after/before, has_scheduled_call, no_scheduled_call; всегда скоуп user_id + agent_config_id;
stage `active` включает легаси-статусы). Модели заполняют необязательные поля «по умолчанию»,
поэтому `_normalize_contact_filter` выкидывает 0 в днях/попытках, `false` во флагах (флаги
работают только при `true`) и `*`/«все» в query. Если фильтр дал 0, а база не пуста,
`search_contacts` добавляет `total_in_base` и `hint`, чтобы модель не ответила «база пуста».
Аргументы тулз чата пишутся в лог: `[AGENT-CHAT] Tool: имя(args)`.
- `search_contacts` — постранично: `limit` (по умолчанию 30, максимум `CONTACT_LIST_MAX`=200),
  `offset`, `sort`; в ответе точный `total`, `has_more`, `next_offset`; `count_only` — только число.
  Строки компактные (`_compact_contact`, пустые поля не передаются) — ~55 токенов на контакт.
  `get_agent_contacts` — тот же вывод без фильтров (по умолчанию 50).
- Массовые действия принимают `filter` (те же поля + `agent_contact_ids` / `all_contacts`),
  `dry_run`, `max_contacts` (до `BULK_ACTION_MAX`=1000): `bulk_schedule_calls` (никогда не
  планирует `do_not_call`, по умолчанию пропускает контакты с уже запланированным звонком;
  легаси `agent_contact_ids`/`stage` верхнего уровня работают), `bulk_move_contacts_stage`
  (`do_not_call` трогает только при явной стадии в фильтре; перевод в `do_not_call`
  отменяет запланированные задачи), `bulk_cancel_calls` (статус cancelled, `channel`).
  Пустой фильтр запрещён. Ответы короткие: числа + первые 20 задач.

## Поиск контакта агентом и память контактов в чате (ветка 0110-contact)

- **Умный query.** `query` в фильтре контактов (`search_contacts`, bulk_*, выгрузка) больше не одна
  подстрока: `backend/services/contact_search.py` → `query_condition`. Похоже на телефон — сравнение
  по цифрам (`regexp_replace`, последние 10, +7/8 и скобки не важны); иначе слова в любом порядке,
  каждое в имени или компании, ё = е (`translate`). `company` тоже без учёта ё.
- **Нечёткий поиск** без LLM и расширений Postgres: `fuzzy_candidates` (падежи, опечатки, номер с
  ошибкой) по строкам агента (до 20 000, счёт в `asyncio.to_thread`, ~0.5 с на 10 000).
  `search_contacts` при 0 совпадений по query отдаёт `did_you_mean` (с учётом остальных условий фильтра).
- **`find_contact`** (только чат): найти конкретного человека — `match=exact|fuzzy|none`, ошибкой не
  отвечает. Промпт велит звать его первым, когда владелец называет человека.
- **Неверный id.** `execute_tool` добавляет к `Contact not found` подсказку «найди через find_contact»;
  невалидный UUID (выдуманный id) — `error=invalid_id` вместо текста ошибки Postgres.
- **Контакты между сообщениями** (`backend/services/agent_contact_refs.py`): v3-циклы чата (веб, веб-стрим,
  Telegram, Telegram-стрим) собирают контакты из результатов инструментов, сохраняют у ответа в истории
  полем `contacts` (до 15), а к следующему сообщению владельца приклеивают блок «КОНТАКТЫ ИЗ НЕДАВНЕГО
  ДИАЛОГА» (последние 6 ответов, до 25 строк). Блок идёт в user-сообщение, а не в ответы ассистента,
  чтобы модель не копировала служебный формат владельцу.

## Надёжность и безопасность агента обзвона (ветка 0110-contact)

- **Рабочие часы снова действуют** (`working_hours_start/end`, МСК, по умолчанию 9–21; `start == end` —
  круглосуточно). `adjust_to_working_hours` переносит время на начало окна; массовые постановки
  (`bulk_schedule_calls`, `bulk_schedule_messages`, импорт) двигают курсор, чтобы ночной хвост утром ушёл
  с тем же интервалом, а не пачкой в 9:00. Планировщик проверяет окно в момент исполнения для всех каналов
  (звонок, Telegram/MAX, reply_check) и переносит задачу `defer_out_of_hours` (сдвиг на длину ночи).
  Ответы на входящие сообщения клиента уходят сразу. Часового пояса у контакта нет — всё по МСК.
  Владелец задаёт окно в кабинете: настройки агента → «Звонки» → «Рабочие часы агента (по московскому
  времени)», переключатель «Круглосуточно» (`fillWorkingHours` / `readWorkingHours` в
  `agent/instructions-voice.js`; «до 24:00» сохраняется как `end = 0`). Другой пояс клиент пересчитывает сам.
- **«Не звонить»** проверяется в момент исполнения (задача → CANCELLED), одиночный `move_contact_stage`
  и ручная смена стадии отменяют запланированное (`cancel_scheduled_agent_tasks`), `create_agent_task` /
  `trigger_immediate_call` для такого контакта отказывают. Пауза `memory.snooze_until` переносит задачу.
- **Итог события**: `SUCCESS` / `REJECTED` / `DO_NOT_CALL` — только по явному `move_contact_stage`
  (`DECISION_BY_STAGE`); разговор без следующего шага — `ANSWERED` (→ «В работе»); ошибка разбора или
  нехватка кредитов — `ERROR`, стадия не меняется, владельцу уведомление. Входящие (`INBOUND_DIRECTIONS`)
  не увеличивают `attempts_count`. В `postcall_log` пишутся `final_note` (объяснение модели),
  `stage_after`, `stage_source` (`tool` / `auto`).
- **Транскрипт** ищется только среди диалогов ассистентов агента (`_call_assistant_ids`: задача + текущий
  голос) — таблица `conversations` общая для всех клиентов. Если `/log` пришёл после того, как резервный
  поллер разобрал звонок как недозвон, `_undo_premature_no_answer` отменяет задачу первого разбора и
  откатывает попытку.
- **Инструменты.** `execute_tool` исполняет только тулзы этого прогона (`allowed_tools`). В разборе события
  (`scope_contact_id`) тулзы из `SCOPED_CONTACT_TOOLS` привязаны к контакту события: явный `phone` /
  `username` у отправки игнорируется, вложение — только файл этого контакта или созданный в прогоне,
  `update_agent_memory` не трогает секцию `instructions` и заметки владельца (`protect_owner`).
  `get_agent_files` в PostCall нет. Публичный канал — узкий набор `PUBLIC_CHANNEL_TOOL_NAMES`
  (`build_public_tools`) и пометка, что текст от внешнего отправителя.
- **Планировщик** (`task_scheduler.py`): задачи бронируются `_claim_due_agent_tasks` под
  `pg_advisory_xact_lock` + `FOR UPDATE SKIP LOCKED` → PENDING; до `AGENT_BATCH_SIZE`=20 за проход, по одной
  на контакт, пропуская контакты со звонком/разбором/задачей в работе и выключенных агентов; исполнение —
  `AGENT_CONCURRENCY`=5 параллельно, своя сессия БД на задачу. Без денег на кошельке звонок отменяется до
  PreCall (`wallet_empty`, уведомление владельцу раз в час). `_sweep_stuck` раз в 5 мин (и сразу после
  старта): PENDING > 15 мин — ненабранный звонок один раз в очередь (`requeued_after_restart`), остальное
  FAILED; AgentCall `calling`/`finalizing` > 90 мин от начала — резервный разбор (`poll_and_run`, 1 попытка,
  не больше `RESERVE_PER_SWEEP`=5 за проход, строго по очереди). Всё старше `SWEEP_MAX_AGE`=6 ч — история:
  закрывается без разбора и без повтора (`stale_closed_by_sweeper`). Без этого первый деплой разобрал пачкой
  накопленные за месяцы «зависшие» звонки и выбрал пул БД.
  Запросы бронирования и уборки — в `asyncio.to_thread`; внутри исполнения задачи запросы пока синхронные.
- **БД вне event loop.** `/api/voximplant/log` — обычный `def` (FastAPI гоняет его в потоке); асинхронные
  вызовы внутри — через `backend/core/loop_bridge.py`: `await_in_loop(coro)` (дождаться корутины в loop) и
  `spawn_in_loop(coro)` (вместо `asyncio.create_task`; только из потоков anyio, не из `asyncio.to_thread`).
  Вебхук входящих SMS пишет в БД в `asyncio.to_thread` (`_save_inbound_sms`). Инструменты агента из
  `THREADED_TOOLS` (только БД, аргументы — id) `execute_tool` выполняет в потоке со своей сессией
  (`_run_tool_in_own_session`); транзакция вызывающей сессии перед этим коммитится (иначе взаимная блокировка
  потока и loop), после — чистые объекты expire, чтобы перечитать правки инструмента. Сетевые тулзы и тулзы,
  берущие `agent_config` из контекста, остаются в loop. Остальные `async def`-эндпоинты (~120) по-прежнему
  обращаются к БД синхронно — переводить по мере надобности тем же способом.
- Не сделано: подпись `/api/voximplant/log` и `/api/telephony/webhook/sms` (нужна правка сценариев),
  часовой пояс контакта, лимит попыток дозвона.

## Смена модели не теряет историю диалогов (ветка 0110-contact)

Диалоги всех провайдеров лежат в одной таблице `conversations`, своей связи с пользователем у них нет —
только `assistant_id`. Страница диалогов (`/api/conversations/sessions`) показывает диалоги лишь
существующих ассистентов, а у OpenAI ORM-каскад (`AssistantConfig.conversations`, `delete-orphan`) удаляет
их вместе с ассистентом. Смена модели пересоздаёт ассистента с новым ID и удаляет старого, поэтому история
пропадала. Внешнего ключа на `conversations.assistant_id` в боевой базе **нет** (в модели он объявлен —
модель расходится с базой; в базе, созданной `create_all`, ключ появится и перенос между провайдерами упадёт).
- `ConversationService.transfer_assistant_conversations(db, from_ids, to_id)` — переписывает `assistant_id`
  (без commit). Используют `POST /api/conversations/transfer` (оба ассистента живые и свои) и смена голоса
  агента в `PUT /api/agent` (перед `_delete_voice_assistant`).
- `voice-assistants.html` → `migrateModel`: создать нового с заголовком `X-Replaces-Assistant: <старый id>`
  (`enforce_assistant_limit` не считает заменяемого в лимит, `is_counted_assistant`) → перепривязать номера →
  перенести диалоги → удалить старого. Путь «на пределе лимита сначала удалить старого» убран. Не перенеслись
  диалоги или номера — старый ассистент остаётся.
- Обычное удаление ассистента по-прежнему стирает (OpenAI) или прячет (остальные) его диалоги;
  «сироты» удалённых раньше ассистентов (на проде ~7.7 тыс. строк) не восстанавливались.

## Проверка ответа клиента (ветка 2709-skills)

Тулза `schedule_reply_check` (только v3, домешивается в `build_chat_tools` /
`build_postcall_tools`) ставит `Task(channel="reply_check")`: «через N проверь, ответил ли
клиент». У контакта одна ожидающая проверка — новая отменяет прежние. Логика в
`backend/services/agent_reply_check.py`: `client_reply_since` без LLM смотрит входящие
Telegram/MAX/SMS, входящий или состоявшийся (answered) звонок после `task.created_at`.
Планировщик (`TaskScheduler.execute_agent_reply_check`): ответил → задача `COMPLETED`,
`post_call_decision="REPLIED"`, модель не запускается; молчит → `AgentCall` +
`PostCallOrchestrator.run_for_reply_check` (`call_direction="reply_check"`), дальше агент
решает сам по своему промпту; попытки и авто-стадия не трогаются; `do_not_call` пропускается.
Входящие Telegram/MAX/SMS сразу закрывают ожидающие проверки (`cancel_pending_reply_checks`
в `handle_inbound_*`). В UI канал `reply_check` — бейдж «Проверка ответа» (`core.js`, `calls.js`).

## Файлы агента: PDF и таблицы (ветка 2709-skills)

Тулзы v3 (домешиваются в `build_chat_tools` / `build_postcall_tools`, `export_contacts_table`
только в чат): `create_pdf_document` (простая разметка `#`, `-`, `1.`, `| таблица |`, `**жирный**`
→ PDF через reportlab, кириллица — шрифт DejaVu из `backend/assets/fonts`, системных шрифтов на
Render нет), `create_spreadsheet` (листы `{name, columns, rows}` → xlsx; строка с `=` пишется
текстом, не формулой), `export_contacts_table` (`all_contacts=true`, пустой фильтр или `all_contacts` внутри filter — вся база, остальные поля тогда игнорируются; иначе фильтр как у `search_contacts` →
`generate_contacts_export_xlsx(contact_ids=…)`, до 10 000 контактов, сборка в потоке),
`get_agent_files`. Логика — `backend/services/agent_files.py`, таблица `agent_files` (байты в
Postgres, до 5 МБ; создаётся `ensure_agent_files_table` в `app.py`). Публичная ссылка с
секретным токеном: `GET /api/agent-files/{id}/{token}/{filename}` (`backend/api/agent_files.py`).
`telegram_send_message`, `max_send_message` (через `pymax.File`) и `send_telegram_notification`
(бот, `sendDocument`) принимают `file_id` и шлют файл вложением; в тред пишется пометка `[📎 имя]`.

## Массовая рассылка в мессенджерах и фильтр «молчит» (ветка 2709-skills)

- Фильтр контактов `no_reply_days=N`: агент выходил на связь (исходящий звонок, кроме
  проверок ответа, или исходящее сообщение Telegram/MAX) N+ дней назад, а клиент за последние
  N дней не ответил (нет входящего события `AgentCall.direction="inbound"`, состоявшегося
  исходящего звонка, входящих в тредах Telegram/MAX). Прогоны отправки сообщений (`answered`
  с `call_direction=telegram_outbound/max_outbound`) ответом не считаются.
- `bulk_schedule_messages` (только чат и только при подключённом Telegram или MAX): по фильтру
  ставит `Task(channel=telegram|max)` каждому контакту с инструкцией в `description`, до 200 за
  вызов, `do_not_call` пропускает, дубли в том же канале по умолчанию пропускает. Интервал не
  меньше 12 мин, если есть контакты без переписки (лимит 5 новых диалогов в час), иначе не
  меньше 2 мин.

## Входящие OpenAI на GPT-Live (ветка 2709-skills)

Все входящие звонки на OpenAI-ассистентов и агентов идут через сценарий
`voximplant_scenarios/inbound_openai.js` (v5.0): Voximplant сам открывает `gpt-live-1`
(`OpenAI.createLiveAPIClient`), без нашего сервера на пути аудио. Настройки сессии отдаёт
`/api/telephony/config` полями `live_session` (собирает `compose_live_session` в
`backend/websockets/live_client.py` — общий с виджетом и серверным мостом) и
`live_function_ids`. Модель голоса — `live_session.model` = `LIVE_MODEL` (`backend/core/config.py`, env `LIVE_MODEL`,
по умолчанию `gpt-live-1.1` с ветки 1211-2026, откат — `LIVE_MODEL=gpt-live-1`; сценарии модель не хардкодят,
их `voice_model: "gpt-live-1"` в `/log` — только метка тарифа); поле `model` осталось Realtime для старого сценария до раскатки.
Бэкенд-модель — `LIVE_DELEGATION_MODEL` (по умолчанию `gpt-5.6-luna`: terra в 10 раз дороже и съедает маржу тарифа). Голоса OpenAI-ассистента —
все 22 встроенных голоса gpt-live-1 (`OPENAI_VOICES` в `backend/schemas/assistant.py`; дубли во
фронте: `voice-assistants.html`, `agent/instructions-voice.js`); 12 из них (`OPENAI_LIVE_ONLY_VOICES`)
Realtime не знает — на Live (звонки и виджет) работают все; при откате виджета на Realtime их не выбирать. Шлагбаум и списание —
тариф `openai-live` (`/log` смотрит `voice_model`, начинающийся с `gpt-live`); секунды списания — `max(call_duration,
data.live_usage_seconds)`: OpenAI берёт деньги за всю сессию Live, включая гудки исходящего, прогрев и недозвоны. Исходящие — `voximplant_scenarios/outbound_openai.js` (v5.0) по той же схеме: `/api/telephony/outbound-config`
тоже отдаёт `live_session`, а контекст CRM из `customData` (`contact_name`, `task_title`,
`task_description`, `task`, `custom_greeting`) сценарий дописывает в instructions обоих слоёв. Агент и публичный API
звонят OpenAI через правило `outbound_openai` (`OUTBOUND_RULE_BY_TYPE` в `task_scheduler.py`, раньше — общий
`outbound_crm`); пока правила нет на дочернем аккаунте, `_resolve_outbound_rule` откатывается на `outbound_crm`. Веб-виджет OpenAI
(`/ws/{assistant_id}`, `widget.js`) тоже на Live: `backend/websockets/handler_live_widget.py` говорит на
прежнем протоколе виджета (`response.audio.delta` и т.д.), сессию открывает `OpenAILiveClient` (24 кГц), функции
выполняет сам клиент, в паузы досылает тишину (таймлайн Live идёт только при входящем звуке), тариф
`openai-live` посекундно (`VoiceBillingSession`), диалог в conversations/Sheets в конце сессии. `connection_status`
несёт `full_duplex: true` — `widget.js` тогда не глушит микрофон во время ответа (перебивания, эхо на браузерном
AEC). Откат виджета: env `WIDGET_OPENAI_TRANSPORT=realtime`; demo и ElevenLabs всегда идут в Realtime-хендлер.
Серверный мост `inbound_live.js` + `handler_live_telephony.py` оставлен
для отката. Раскатка кода со стримом: `POST /api/telephony/admin/setup-openai-scenarios-stream`
(копирует `inbound_openai`/`outbound_openai` с родительского аккаунта на все дочерние).

## Fish (входящие и исходящие): каскад ASR → LLM → Fish (ветка 2709-skills)

`voximplant_scenarios/inbound_fish.js` v2.0 (имя сценария то же): ASR Voximplant
(Yandex v2, interim; Deepgram — константа `ASR_PROVIDER`) + Silero VAD (тишина 500 мс, без Pipecat) →
LLM через наш прокси `/ws/fish/llm/{id}` (сейчас `LLM_MODEL = "deepseek/deepseek-v4.1-flash"` — модели с «/» прокси шлёт в OpenRouter на `settings.OPENROUTER_API_KEY`, провайдер из `OPENROUTER_PROVIDERS` (DeepSeek → Together), `reasoning_effort` → `reasoning.effort`; замер `scripts/bench_fast_llm.py`: первый токен ~0.3 с против ~0.86 с у gpt-6-luna priority; откат — `"gpt-6-luna"`, разрешённые модели — env `LLM_PROXY_MODELS`) (`backend/websockets/handler_llm_proxy.py`,
роут в `fish_ws.py`; ключ OpenAI на сервере, `cancel` обрывает ответ) → Fish через прокси `/ws/fish/tts/{id}`.
Коннектор Voximplant `createChatCompletionsAPIClient` (на `CONFIG.api_key`) давал первый токен 1.1–4.2 с
против 0.5–0.65 с с Render — оставлен откатом `LLM_TRANSPORT = "connector"`. Первый ответ модели в звонке шёл 3.5–4.2 с (с Render даже холодный — 0.5–1.4 с), поэтому во время приветствия уходит прогрев через тот же сокет (`LLM_WARMUP`: префикс + «Алло», ответ выбрасывается, реплика абонента ждёт его закрытия). Прокси отдаёт в `done` тайминги OpenAI (`openai_first_ms`), сценарий пишет их в лог.
Responses-клиент VoxEngine не использовать: массив сообщений в `input` он отвергает (`Missing required parameter: 'input'`).
Модель, паузу и провайдера ASR задают константы в начале сценария; `CONFIG.model` и
`DEFAULT_FISH_LLM_MODEL` (gpt-realtime-2.1) сценарии больше не читают (поле в конфиге оставлено для отката на v1.x).
`voximplant_scenarios/outbound_fish.js` v2.0 — тот же каскад (LLM/ASR/VAD/Fish-часть — копия входящего, правьте оба
вместе) плюс исходящая специфика: сокеты к прокси синтеза и модели открываются до `callPSTN` (сокет модели не
открылся — номер не набираем), прогрев уходит во время гудков (приветствие известно заранее), контекст CRM из
`customData` (`contact_name`, `task_*`, `task`) дописывается в system-промпт, `custom_greeting` заменяет приветствие,
мьют `mute_duration_ms` (по умолчанию 3 с) — аудио в ASR/VAD подключается после него, приветствие не перебивается
(ответ на реплику поверх него встаёт в очередь синтеза), описание `hangup_call` усилено. Тест —
`node voximplant_scenarios/test_outbound_fish.js`. Первый flush в Fish режется строго по знаку препинания (от 18 символов). Тест: `node voximplant_scenarios/test_inbound_fish.js` (запускает и `test_inbound_fish_proxy.js`), бэкенд прокси — `python test_llm_proxy.py`. Подробности — README сценариев.

## Fish: переспрос при тишине в трубке (ветка 2911-2026)

`inbound_fish.js` / `outbound_fish.js` v2.1, блок «ТИШИНА В ТРУБКЕ» (одинаковый в обоих). Встроенного события
тишины у звонка Voximplant нет — сценарий раз в `SILENCE_TICK_MS` смотрит `silenceState()`. Молчание — это нет
**слов** от абонента, а не тишина по VAD (иначе шум держал бы звонок вечно): `reset` — агент звучит (до
`speech_done` + `remaining_ms`), модель/функции работают, приветствие или мьют исходящего, есть текст ASR;
`hold` — звук без текста (VAD или ожидание текста), не дольше `SILENCE_NOISE_HOLD_MS`=2000 за окно — ASR успевает
дать первые слова человека; иначе тишина копится. `SILENCE_PROMPT_MS`=5000 накопленной тишины →
«Алло, вы здесь?», ещё 5 с после конца переспроса → «Алло, вы меня слышите?», ещё 5 с → «К сожалению, вас не
слышно. До свидания!» и hangup через `finishHangup` (прощание не перебивается). Фразы фиксированные
(`SILENCE_PROMPTS` / `SILENCE_FAREWELL`, ru/en по `CONFIG.language`), идут прямо в Fish без модели, пишутся в
транскрипт и в историю модели (склеиваются с предыдущей репликой ассистента). Счётчик обнуляет только реплика
абонента с текстом (`trySubmit`). Страховка `SILENCE_MAX_MS`=60000: столько без текста ASR от абонента и без работы
модели — прощание и hangup при любом состоянии линии (напр. не пришёл `speech_done`). Переспрос можно перебить.
`SILENCE_PROMPT_MS = 0` — выключить.
**Конец речи агента** (`backend/websockets/handler_fish_tts.py`): `remaining_ms` считался от первого кадра звонка —
паузы между репликами копились, после приветствия он почти всегда был 0 (и `LEAD_LIMIT_MS` не работал), а единственный
`speech_done` на ход (флаг flush) срабатывал на паузе между кусками ответа Fish, в конце ответа его уже не было — «Алло,
вы здесь?» звучало, пока агент ещё говорил. Теперь `play_until` = когда доиграет буфер Voximplant (кадр продлевает его от
`max(сейчас, прежний конец)`), `speech_done` — после каждой паузы Fish > `UTTERANCE_IDLE_MS`, на barge-in (`clear`) —
закрывающий `speech_done` с 0. Сценарии: `speech_started` снова ставит «агент говорит» (`agentTextPending`) и отменяет
`hangupSpeechTimer` / `greetingDoneTimer` прошлого куска. Деплоить бэкенд раньше сценариев (старые сценарии с новым
прокси просто получают честный остаток). `test_fish_proxy.py` (`test_single_speech_done_per_turn`,
`test_no_speech_done_without_flush`) проверяет прежнее поведение и не обновлён. Тесты сценариев: `node voximplant_scenarios/test_outbound_fish.js`,
`node voximplant_scenarios/test_inbound_fish.js` (запускает и `test_inbound_fish_silence.js`).

## Каскад на прокси модели и Silero (ветка 0110-contact)

`voximplant_scenarios/inbound_cascade.js` / `outbound_cascade.js` v4.0 переведены на схему Fish v2.0:
ASR Voximplant (Yandex, `asr_lang`) + Silero VAD (тишина = пресет `silence_duration_ms` ассистента, Pipecat /
`VoxTurnTaking` не используются) → модель `LLM_MODEL` (`deepseek/deepseek-v4.1-flash`) через прокси
`/ws/cascade/llm/{id}` (тот же `handler_llm_proxy.py`, `kind="cascade"`: ассистент из `grok_assistant_configs`
с `assistant_type='cascade'`, ключ `provider_keys.resolve(user, "cascade")`; роут в `fish_ws.py`) → VoxTTS.
URL сценарий берёт из `llm_proxy_url` конфига (`build_cascade_llm_url` в `telephony.py`, `/config` и
`/outbound-config`); без него v4.0 звонок не принимает — бэкенд деплоить раньше сценариев. LLM/ASR/VAD-часть —
копия Fish-сценариев (правьте четыре файла вместе), исходящая специфика — как у `outbound_fish`. Конец озвучки
VoxTTS — `PlayerEvents.AudioChunksPlaybackFinished` плюс оценка длительности по `MS_PER_CHAR`. Каскад бесплатен:
токены в `/log` (`cascade_usage`) только для статистики. Цепочка `vox-turn-taking` в правилах оставлена (безвредна).
Тест — `node voximplant_scenarios/test_cascade.js`, бэкенд прокси — `python test_llm_proxy.py`.

## Описание API для ИИ-инструментов (ветка 2709-skills)

`backend/static/agent-api.md` — «скилл» для Claude Code и т.п.: справочник возможностей агента
+ эндпоинты по персональному ключу `X-Api-Key` (`get_current_user_flexible`). По ключу открыты:
агенты (list/get/create/update, модели), каскад-ассистенты и заметки памяти агента
(`GET/POST /api/agent/memory`, `PUT/DELETE /api/agent/memory/{note_id}`; очистка всей памяти
`DELETE /api/agent/memory` — только JWT). База знаний, контакты, подключения — только кабинет.
Добавляя тулзу агента или меняя тарифы/провайдеров, обновляй этот файл (шпаргалка, таблицы
инструментов, PostCall-набор, «Тарифы»). HTML-версия для людей — `agent-api-docs.html`.
## Запись звонка агента обзвона (ветка 2509-agent)

`agent_calls.record_url` (Text) — ссылка на аудиозапись (R2, при сбое — временный URL
Voximplant). Источник — `conversations.client_info["record_url"]`, который пишет
`POST /api/voximplant/log` до запуска разбора звонка. `PostCallOrchestrator._extract_record_url`
берёт самую свежую ссылку из найденных conversations в `finalize_from_webhook` и
`poll_and_run` и коммитит её **до** `_analyze` (иначе rollback при ошибке анализа её
потеряет). Оркестратор видит строку `ЗАПИСЬ ЗВОНКА (аудио): <url>` в блоке текущего звонка
и сам решает, прикладывать ли её в `send_telegram_notification` (по промпту владельца —
автодописывания нет). Если ссылка на запись есть в тексте уведомления
(`_find_recording_url`: `/recordings/` или .mp3/.wav/.ogg/.m4a), бот агента включает
предпросмотр только для неё (`link_preview_options.url` в `AgentTelegramService._send_chunk`,
параметр `preview_url`) — в Telegram появляется плеер; остальные ссылки без превью. В чате ссылку отдают `get_contact_call_history` и
`get_call_transcript` (`record_url`). UI: плеер + «Скачать запись» в `renderCallExpanded`
(`agent/calls.js`, общий для модалки звонков, истории и карточки контакта), в xlsx-экспорте —
колонка «Запись звонка». Колонка добавляется на старте (`ensure_agent_call_record_url_column`)
и миграцией `add_agent_call_record_url`. Заполняется только для новых звонков.

## Уведомления агента в истории Telegram-чата (ветка 2509-agent)

`send_telegram_notification`, вызванный из фонового разбора (`PostCallOrchestrator._analyze`
v2/v3: звонки, входящие SMS/TG/MAX, отложенные отправки), дописывает отправленный текст в
историю Telegram-чатов владельца (`agent_telegram_chat_histories.history`, реплика
`assistant`, `kind: "notification"`) — только в чаты, куда отправка прошла
(`send_to_all_chats` → `sent_chat_ids`). Первая строка служебная:
`[Уведомление, отправленное мной автоматически; контакт Имя (+7…), AGENT_CONTACT_ID: …, AGENT_CALL_ID: …]`,
поэтому на «а что по этому клиенту?» чат-оркестратор знает, о ком речь. Контекст передаётся
через `context["notification_history_context"]` (`_notification_history_context`); в
интерактивном чате его нет и запись не делается. Запись — `append_notification_to_chat_histories`
(своя сессия, `FOR UPDATE`, через `asyncio.to_thread`, хранится 20 последних записей), а
`ChatOrchestrator._persist_telegram_history` перечитывает `history` перед записью, чтобы не
затереть уведомление, пришедшее во время ответа. Веб-чат (`agent_configs.chat_history`) не трогается.

## Поиск в базе знаний в живом звонке (ветка 2509-agent)

`backend/functions/search_pinecone.py`: Pinecone отдаёт `top_k` ближайших (1–10, по умолчанию 3),
затем ответ ужимается — `MAX_RESULT_CHARS`=3500 на все фрагменты, `MAX_FRAGMENT_CHARS`=1200 на
один (раньше общий лимит 1000 — первый фрагмент съедал весь бюджет и модель получала один кусок),
огрызки короче `MIN_FRAGMENT_CHARS`=200 не кладутся. Фрагменты со score ниже `MIN_SCORE`=0.25
отбрасываются; если ничего не осталось — `found: false` + `message` (не придумывать ответ).
В лог пишутся все scores (`[PINECONE] ... scores=[...] below_threshold=N`) — по ним подбирать порог.
Поиск оркестратора агента (`fn_search_knowledge_base`) этих лимитов не использует.

## Админка: все типы ассистентов, базы знаний, заполненность Pinecone (ветка 2509-agent)

`backend/api/admin.py`: `ASSISTANT_KINDS` — все типы (Fish, OpenAI, Gemini, Каскад, Grok,
Яндекс, Cartesia; Каскад и Grok делятся по `grok_assistant_configs.assistant_type`).
`_count_assets_by_user(db, user_ids)` считает типы + агентов + базы знаний (`pinecone_configs` и
`agent_configs.kb_namespace`) одним `GROUP BY` на таблицу (раньше — 3 запроса на каждого
пользователя). `/admin/users` отдаёт `counts`, `kb_count`; `/admin/users/{id}` — `by_kind`,
`agents`, `knowledge_bases`; `/admin/stats` — `assistants.by_kind`, `agents`, `knowledge_bases`.
`GET /admin/pinecone-usage` — живой `describe_index_stats` (кэш 5 мин, `?refresh=true`): занято
из `PINECONE_NAMESPACE_LIMIT`=100, `level` ok/warn/danger по порогам 80/95, мусорные namespaces
(нет ссылок в БД — `_referenced_namespaces`, как в скрипте чистки) и базы без векторов; при
недоступном Pinecone — `available: false`. Фронт (`admin.html`): виджет `[data-pc-root]` на
вкладке «Пользователи» и в «Статистике» (`ui.renderPineconeUsage`), бейджи типов
(`ui.assistantBadges`), таблица агентов в карточке пользователя (базы знаний по пользователям
в UI не показываем — достаточно общего счётчика). Фильтр «Оплаченные (активные)»
(`subscription_status=active`) отдаёт только оплаченные действующие подписки — не триал, не
`FREE_PLAN_CODES`, не админы (`_is_paid_subscription`), сортировка по дате окончания; строки с
`is_paid` подсвечены зелёным, колонка «Подписка до» — дата окончания и остаток дней.

## Примеры голосов (ветка 0910-golosa)

`scripts/voice_samples.py` (запуск в Shell на Render) озвучивает фразу «Это мой пример голоса, которым
я буду говорить на платформе Voicyfy.» всеми голосами OpenAI (gpt-live-1 через `OpenAILiveClient`),
Gemini (Live, модель из звонков) и готовыми голосами Fish и кладёт WAV в R2:
`voice-samples/<провайдер>/<голос в нижнем регистре>.wav` (Fish — `svetlana`/`sergey`), плюс
`voice-samples/index.json`; печатает громкость речи (dBFS) каждого голоса. Примеры Каскада (VoxTTS) записаны
вручную: `voice-samples/Анна.mp3`, `voice-samples/Сергей.mp3` (`FILES.cascade` в модуле). Новый голос — перезапустить
скрипт с его именем (`python3 scripts/voice_samples.py openai <голос>`). Кнопку «▶ / Послушать» рисует
`backend/static/js/voice-samples.js` (`VoiceSamples.button(provider, voice)`; адрес R2 в константе `BASE`,
явные файлы Fish и Каскада в `FILES`): плитки голосов и кнопка у списка голосов Каскада в `voice-assistants.html`, блок описания
голоса в настройках агента (`voicePreviewHtml` / `fishVoicePreviewHtml`). Голоса OpenAI заметно тише
Gemini (−20…−35 против −13…−18 dBFS; самые тихие sage, coral, ballad, verse) — серверное усиление
решили не делать. Пол голосов GPT-Live (`VOICE_META.openai`, `OPENAI_GENDER` в `voice-assistants.html`)
определён по высоте голоса в примерах, `gleam` — нейтральный.

## Мастер создания агента: ИИ-сотрудник, а не «агент обзвона» (ветка 0910-golosa)

Агент подаётся как ИИ-сотрудник: звонки (входящие и исходящие), Telegram, MAX, SMS и единая хронология клиента.
Обучающие слайды (`agent/onboarding.js`, 6 шт.) — каналы, хронология, задачи «хоть на год», примеры
«менеджер по продажам» и «администратор клиники». Мастер и слайды: логотип `.vf-logo` (как на лендинге),
фон — сетка Hero лендинга (`.wizard-overlay::before` / `.ob-overlay::before` в `agent/agent.css`), подзаголовки
шагов — класс `wz-lead` (глобальный `.hint` — иконка-подсказка 15 px, текст в нём ломался). Документы агента
(`doc_*`) не менялись — только названия/подсказки («Кому звоним» → «С кем общаемся»). После создания —
подсказка привязать номер в «Телефонии» для входящих. Пункт сайдбара — «Агент».

## Личный Telegram агента: вход по QR, поллер (ветка 1910-newvhodtg)

- **Почему.** Telegram перестал доставлять коды входа, запрошенные нашим `api_id` с IP Render: `send_code_request`
  отвечает `SentCodeTypeApp` («отправлено в приложение»), а в чат «Telegram» (777000) ничего не приходит.
  Вход по QR (`auth.exportLoginToken`, как у Telegram Desktop) кода не требует и работает.
- **Вход только по QR** (`backend/api/agent_telegram_account.py`, `telegram_user_service.qr_*`): `POST /qr/start`
  → окно `QR_WINDOW_SECONDS`=120, статус строки `pending_qr`; фоновая задача держит клиент открытым, ждёт
  `UpdateLoginToken` и за `QR_REFRESH_BEFORE_SECONDS` до истечения токена (~30 с, срок задаёт Telegram) берёт новый.
  UI опрашивает `GET /qr/status` раз в 2 с (`window_seconds_left` считает сервер) и подменяет SVG (`qr_svg`, библиотека
  `qrcode`). Итог пишет колбэк `_on_qr_done` (своя сессия БД, `to_thread`): connected / `pending_password` (дальше
  прежний `/verify-password`) / duplicate / expired (строка удаляется). Состояние окна — в памяти процесса (`_QR_LOGINS`),
  рассчитано на один процесс. Подключается аккаунт, открытый на сканирующем телефоне; номер берётся из `get_me`.
  `/start` + `/verify-code` (вход по коду) оставлены для отката, из UI убраны. Сессии подписаны `device_model="Voicyfy Agent"`.
- **Один Telegram-аккаунт — один агент**: тот же `tg_user_id` уже `connected` у другого агента → отказ
  `{"code": "duplicate_account", "agent_name"}` (имя — только для своего агента), новая сессия разлогинивается.
  Уже существующие дубли не трогаются.
- **Поллер** (`telegram_user_poller.py`) 16.10 завис на сетевом вызове Telethon и три дня не опрашивал аккаунты.
  Теперь опрос аккаунта ограничен `POLL_ACCOUNT_TIMEOUT_SECONDS`=120, `disconnect` — 10 с (`_safe_disconnect`),
  раз в 30 тиков в лог пишется `[TG-POLLER] alive`. Служебные чаты (`SERVICE_PEER_IDS` = 777000, 42777, флаг `support`)
  поллер пропускает — код входа не уходит в модель.
- **MAX: версия клиента.** Сервер MAX отклоняет устаревшие версии Android-клиента: `client.unsupported-version`
  («Приложение устарело»), падают и вход, и переподключение живого клиента. В PyMax 2.4.0 самая новая версия —
  26.25.0 (и её уже не принимают), поэтому `max_user_service.py` представляется `MAX_DEFAULT_APP_VERSION` = 26.37.1
  (build 6900, версия по умолчанию в PyMax 2.5.0) через `_extra_config` / `_modern_user_agent`. При входе PyMax шлёт
  отпечаток APK этой версии — его нет в 2.4.0, поэтому `_patch_fingerprints` дописывает в каталог библиотеки версии
  из `backend/services/max_apk_fingerprints.json` (взяты из maxapi-python 2.5.0, MIT). Env
  `MAX_CLIENT_APP_VERSION="26.37.1:6900"` меняет версию без деплоя (только версии из каталога отпечатков). Снова
  «устарело» → взять свежий `pymax/_data/apk_fingerprints.json` из нового релиза PyMax. Переход на 2.5.0 не делали:
  новые зависимости (`websockets>=16`, `zstandard`, `aiofiles`).
- **Связь диалог ↔ контакт после переподключения.** Отключение аккаунта удаляет его строку и все
  `agent_telegram_dialogs`, переписка остаётся (`agent_telegram_messages.account_id` → SET NULL). Номер собеседника
  Telegram отдаёт только при открытой приватности или взаимном контакте, поэтому раньше после переподключения клиент
  со скрытым номером становился новым контактом `tg:<id>` без истории. Теперь `_store_baseline` и поллер
  (`_match_contact`) сначала ищут контакт по прежней переписке с этим ID пользователя
  (`telegram_user_service.match_contact_by_peer`, при нескольких — самый ранний), потом по номеру. MAX не менялся.
- **Удаление агента** (`DELETE /api/agent`) разлогинивает его Telegram-сессию и закрывает окно QR
  (`_release_telegram_account`); раньше сессия оставалась в Telegram → Устройства.

## Key API Prefixes

| Prefix | Description |
|--------|-------------|
| `/api/auth` | Authentication (register, login, refresh) |
| `/api/users` | User profile, settings |
| `/api/assistants` | OpenAI assistant CRUD |
| `/api/gemini-assistants` | Gemini assistant CRUD |
| `/api/grok-assistants` | Grok assistant CRUD |
| `/api/elevenlabs` | ElevenLabs agents |
| `/api/telephony` | Outbound calls, call tasks |
| `/api/voximplant` | Voximplant telephony |
| `/api/conversations` | Conversation history |
| `/api/contacts` | CRM contacts |
| `/api/knowledge-base` | Knowledge base (Pinecone) |
| `/api/payments` | YooKassa payments |
| `/api/subscriptions` | Subscription plans |
| `/api/partners` | Partner referral program |
| `/api/embeds` | Embeddable widget configs |
| `/api/functions` | Custom AI functions |
| `/api/wallet` | Кошелёк, тарифы моделей, пополнение (v6.0) |
| `/ws/openai/{id}` | OpenAI Realtime voice WS |
| `/ws/gemini/{id}` | Gemini Live voice WS |
| `/ws/grok/{id}` | Grok Voice WS |

## Database

PostgreSQL with SQLAlchemy ORM. Migrations managed by Alembic (`alembic/versions/`).

Key tables: `users`, `assistant_configs`, `gemini_assistant_configs`, `grok_assistant_configs`, `elevenlabs_agents`, `conversations`, `contacts`, `tasks`, `subscription_plans`, `user_subscriptions`, `embed_configs`, `partners`.

## Environment Variables (Key)

- `DATABASE_URL` — PostgreSQL connection string
- `OPENAI_API_KEY` — OpenAI API key (server-level, users can also set their own)
- `JWT_SECRET_KEY` — JWT signing secret
- `HOST_URL` — Public URL (e.g., https://voicyfy.ru)
- `PRODUCTION` — "true" in production (disables docs, enables optimizations)
- `CORS_ORIGINS` — Allowed CORS origins

Users provide their own API keys for: Google Gemini, xAI Grok, ElevenLabs, Voximplant.

## Architecture Notes

- **Import redirection:** `main.py` contains a custom `MetaPathFinder` that redirects bare module imports (e.g., `core.config`) to `backend.core.config`. This allows modules to work both standalone and within the backend package.
- **Modular functions:** `backend/functions/` uses a registry pattern — new AI-callable functions are auto-discovered at startup via `discover_functions()`.
- **Multi-provider voice:** The WebSocket layer abstracts three different voice AI providers (OpenAI, Gemini, Grok) behind similar handler interfaces, with Voximplant telephony bridge support.
- **Startup schema fixes:** `app.py` startup event runs comprehensive schema checks and auto-adds missing columns for backwards compatibility.
- **Task scheduler:** Background scheduler (`core/task_scheduler.py`) polls for scheduled call tasks every 30 seconds and executes them automatically.
- **Trailing slash:** маршруты вида `@router.get("/")` с префиксом (`/api/contacts/`) доступны и без слэша: `TrailingSlashRewriteMiddleware` в `backend/core/http_optimizations.py` подменяет путь вместо 307-редиректа Starlette, потому что за прокси Render Location редиректа собирался с внутренним хостом `*.onrender.com` и фронт получал 403.
- **Static pages:** App pages (agents, dashboard, CRM, etc.) are vanilla HTML/JS served by FastAPI's `StaticFiles`. The React app is only used for the landing page.

## Промпт голосового агента во входящих (ветка 2709-skills)

`GET /api/telephony/config` (входящие): если номер привязан к агенту (`agent_config_id`) и у агента
заполнено `voice_additional_instructions` (вкладка «Звонки» → «Инструкции для голосового агента»),
в сценарий уходит **этот текст** + `VOICE_AGENT_FUNCTIONS_BLOCK` (правила send_sms / hangup_call) +
карточка звонящего, без остального `VOICE_AGENT_PROMPT_BASE` (он написан под исходящие со стратегией
оркестратора; блок функций вынесен из него отдельной константой, текст шаблона не изменился). Пустое поле — прежний `system_prompt`
ассистента (шаблон + блок владельца). Исходящие не менялись.

## Индекс поиска звонка по ID сессии Voximplant (ветка 0910-golosa)

Публичный `GET /api/telephony/call/{session_history_id}` ищет `conversations` по
`client_info->>'call_session_history_id'`; внешние CRM опрашивают его по кругу, и без индекса каждый запрос
читал всю таблицу (4+ с в логах Postgres). Индекс `ix_conversations_call_session_history_id` (по выражению)
строит `ensure_conversation_call_session_index` в `app.py` — `CREATE INDEX CONCURRENTLY` в фоновом потоке
на старте, запись в таблицу не блокируется; недостроенный (invalid) индекс удаляется и строится заново.

## Верификация физлиц и номера на аккаунте администратора (ветка 2010-verification)

Voximplant больше не верифицирует физлиц. ИП/ООО проходят верификацию в Voximplant как раньше (`/setup`,
`/verification-url`; тип `individual` там теперь 400), физлица — нашу проверку.
- **Анкета** (`backend/services/telephony_verification_service.py`, API `backend/api/telephony_hosted.py`,
  префикс `/api/telephony`): паспорт РФ (`FIELDS`) + 2 фото (`FILE_KINDS`: разворот, регистрация; JPG/PNG/PDF до
  10 МБ) + видео `video` 2–30 с, до 50 МБ (MP4/MOV/WEBM): лист «Верификация Voicyfy» с датой и фраза «Это видео
  записано для верификации Voicyfy» (`VIDEO_PHRASE`; длительность MP4/MOV — из атома `mvhd`, `mp4_duration_seconds`;
  раньше было селфи — старые заявки открываются по `LEGACY_FILE_KINDS`). Тип файла — по сигнатуре. Пример видео —
  `GET /verification/example-video` (без авторизации, редирект на свежую подписанную ссылку объекта
  `VERIFICATION_EXAMPLE_VIDEO_KEY`, по умолчанию `IMG_0444.MOV` в том же бакете) + отдельное согласие
  (`static/verification-consent.html`, `CONSENT_VERSION`). Анкета и файлы — только в приватном бакете Timeweb S3
  (`services/verification_storage.py`, env `TIMEWEB_S3_*`), в Postgres (Render, Франкфурт) лишь статус и ключи
  объектов (`telephony_verifications`). Статусы: submitted → approved | needs_revision (комментарий, повторная
  подача, старые файлы удаляются) | rejected (окончательно, документы удаляются через 30 дней; так же при удалении
  аккаунта — `schedule_purge_for_user`, чистка `purge_due`).
- **Бот модерации** `services/verification_bot.py` (env `VERIFICATION_BOT_TOKEN`, `VERIFICATION_ADMIN_CHAT_ID`):
  фото документами, видео MP4 — `sendVideo` (играет в чате), MOV/WEBM — документом + карточка с кнопками «Одобрить / На доработку / Отклонить / Открыть в кабинете»; для доработки
  и отказа бот просит комментарий ответом (ForceReply, `tg_pending`). Webhook
  `POST /api/telephony/verification/telegram/{secret}` регистрируется на старте (`hosted_numbers_loop`) на
  `TELEGRAM_WEBHOOK_BASE_URL` (напрямую на Render: прокси voicyfy.ru для Telegram недоступен), решения
  принимаются только из админ-чата; `/id` в чате с ботом показывает chat_id. Решение из кабинета и из бота — один
  путь `apply_decision` (письмо пользователю, кнопки в Telegram снимаются). Каждое решение пишется в
  `telephony_verifications.history` (подача, статус, комментарий, кто, когда) — видно в «Документах». Повторная
  подача после доработки приходит в бот карточкой «🔁 Повторная подача №N»: что просили исправить и какие поля
  анкеты изменились (было → стало, сравнение с прошлой анкетой до её удаления в `store_submission`). Токены ботов в логах httpx
  маскируются (`_MaskBotTokenFilter`).
- **Номера физлиц** (`services/hosted_numbers.py`): покупаются на верифицированный дочерний аккаунт
  `HOSTED_NUMBERS_OWNER_EMAIL` (по умолчанию shw00389@gmail.com). Физлицу заводится `VoximplantChildAccount` с
  `is_hosted=True` — копия ключей/приложения/сценариев/правил аккаунта администратора (`sync_from_host`, обновляется
  в `/hosted/status` и раз в час), к ней привязаны только его номера. Поэтому исходящие, SMS, планировщик, записи,
  `/config` работают без доработок. `vox_account_id` уникален только среди настоящих аккаунтов (частичный индекс
  `uq_vox_child_real_account`); все админские циклы по аккаунтам и вебхуки по `vox_account_id` фильтруют
  `is_hosted=False`, входящие SMS на номер физлица уходят его hosted-записи по номеру получателя. Прямые
  `/buy-number`, `/phone-regions`, `/available-numbers`, `/billing-url`, `/sip/connect` для hosted запрещены
  (`forbid_hosted`), покупка — `/hosted/buy`.
- **Входящие SMS на номер физлица.** Voximplant шлёт `sms_inbound` на общий `callback_url` аккаунта
  (`/webhook/verification-status`), а не только на `/webhook/sms`. Оба вебхука сохраняют SMS одним кодом
  `_save_inbound_sms` (владелец — по номеру получателя, затем `handle_inbound_sms` агента); повтор той же SMS
  в пределах `SMS_DUPLICATE_WINDOW` (2 мин) не сохраняется. Раньше `/verification-status` писал SMS на аккаунт
  администратора и агента не звал — такие SMS переносит физлицу `reassign_misrouted_sms` (часовой цикл
  `hosted_numbers_loop`, только SMS после первой оплаты номера физлицом, агент на них не запускается).
- **Деньги** — отдельный телефонный кошелёк `users.telephony_balance` (копейки, `services/telephony_wallet.py`,
  журнал `telephony_wallet_transactions`, идемпотентность по `ref_key`). Пополнение — Robokassa
  `Shp_telephony_topup`, минимум `TELEPHONY_MIN_TOPUP_RUB` (1000 ₽) (подпись PASSWORD_2 проверяется всегда, даже при `DISABLE_SIGNATURE_VERIFICATION`; без
  подписи — не зачисляем и пишем в бот). Покупка: установка + месяц Voximplant + `HOSTED_NUMBER_MARKUP_RUB` (100 ₽);
  продление раз в месяц (`renew_due`): не хватило — номер `suspended` (`is_active=False`, звонки не идут), через
  `HOSTED_GRACE_DAYS` (7) — в запас администратора. Минуты связи — себестоимость из GetCallHistory (`bill_call`, из
  `/api/voximplant/log` при досчитанном счёте или в конце отложенного пересчёта; входящие на чужие правила
  `inbound_<номер>`, т.е. тестовый пул, бесплатны). Шлагбаум звонка — `TELEPHONY_MIN_BALANCE_RUB` (10 ₽) в
  `/config`, `/outbound-config`, `/start-outbound-call`. ИИ-минуты по-прежнему с основного кошелька. SMS физлица
  пока не тарифицируются.
- **Запас** (`hosted_stock`): номер, от которого физлицо отказалось или не оплатил, остаётся на аккаунте
  администратора и предлагается следующим без платы за установку; свой номер админ кладёт в запас галочкой.
  Цена номера из запаса — месяц Voximplant + наценка; если цены в базе нет, её подтягивает `fill_stock_prices`
  (GetPhoneNumbers аккаунта администратора), номер без известной цены физлицам не показывается и не продаётся.
  Номер в запасе не обслуживается `/config`. Отключить в Voximplant — `/admin/hosted-numbers/{id}/deactivate`.
- **UI** `telephony.html` + `static/js/telephony-verification.js`: выбор «ИП/ООО (рекомендуем)» или «Физлицо»,
  форма анкеты, режим `mode: hosted` в `/status` (телефонный баланс вместо Voximplant, покупка через `/hosted/*`),
  модалка телефонного баланса. Админ-меню (только `is_admin`) — вкладки «Заявки», «Номера физлиц» (владелец, email,
  «Документы», кнопки «Начислить» / «Списать» телефонного баланса — `/admin/telephony-wallet/adjust`),
  «Документы»), «Тестовый пул» (галочки пула и запаса, освобождение аренды).

## Вкладка «Skills» в настройках агента (ветка 2010-verification)

Скилл для Claude Code / Codex — тот же `backend/static/agent-api.md` (один источник), в начале YAML-шапка
(`name: voicyfy-agent`, `description`), поэтому файл работает как `SKILL.md`. Скачивается с именем `SKILL.md`
из настроек агента (раздел «Skills», `agent/skills.js`) и из статьи «Настройка через Claude Code» на дашборде.
На вкладке: скачать, статус API-ключа (нет ключа — «Перейти к ключу» → `settings.html#api-key-section`),
куда положить файл, примеры запросов без `agent_id` (ключ пользователь вставляет прямо в сообщение), что можно
по ключу и что только в кабинете. Меняя тексты примеров, сверяйся с тем, что реально открыто по `X-Api-Key`.

## Тестовые номера: отвязка и возврат в пул (ветка 2010-verification)

Белый список `TEST_NUMBER_ALLOWED` убран: в пул попадает любой Voximplant-номер администратора по галочке.
Если админ привязывает своего ассистента к номеру из пула, номер временно выходит из пула
(`return_to_test_pool=True`); `POST /api/telephony/unbind-assistant` («Отвязать» в «Мои номера», работает и для
обычных номеров) снимает привязку и возвращает такой номер в пул. `rebind_inbound_rule` создаёт правило, если его
нет, не удаляет общее легаси-правило аккаунта и не оставляет id удалённого правила. `TestNumberService.start`
под замком процесса (два клика / два пользователя не получат один номер). Удаление номера из пула закрывает его
аренду. Номера пула и запаса не берутся автоматически как caller_id исходящих.

## Голоса Inworld в Каскаде (ветка 2010-verification)

Для клиента это просто ещё 21 голос Каскада (Галина, Полина, … Тимофей), провайдер нигде не показывается.
Справочник — `INWORLD_VOICES` / `CASCADE_VOICES` в `backend/api/grok_assistants.py` (id голоса = id в Inworld,
он же уходит в `tts_voice`; `agent.py` берёт `CASCADE_VOICE_IDS` оттуда же; во фронте дубль —
`CASCADE_VOICE_LIST` в `agent/instructions-voice.js`, редактор `voice-assistants.html` берёт список из API).
`/config` и `/outbound-config` отдают `tts_provider = cascade_tts_provider(tts_voice)` (`inworld` | `voxtts`),
сценарии `inbound_cascade.js` / `outbound_cascade.js` v4.1 по нему создают `Inworld.createRealtimeTTSPlayer`
(`INWORLD_MODEL = "inworld-tts-2"`, `autoMode`) вместо VoxTTS — протокол плеера тот же. Синтез идёт на биллинге
Voximplant аккаунта, где идёт звонок (физлица и тестовый пул — наш аккаунт, ИП/ООО — их баланс Voximplant);
кошелёк клиента не трогается, Каскад по-прежнему бесплатен. Замеры: звук через ~0.65–0.9 с после flush
(VoxTTS ~0.5 с), темп не настраивается, `audioConfig` Voximplant отклоняет. Примеры голосов —
`python3 scripts/inworld_voice_samples.py [голоса]` в Render Shell: без ключа Inworld, через Voximplant —
кладёт сценарий `voice_samples_inworld` (+ одноимённое правило с паттерном-не-номером) на родительский аккаунт,
`StartScenarios` без звонка пишет каждый голос в запись `voice-sample-<голос>` (`Modules.Recorder`, mp3 48 кГц;
сессия без звонков живёт ≤ 60 с — пачки по 5 голосов отдельными сессиями), скрипт забирает записи из
`GetCallHistory` (`with_records`; записи закрытые — временный ключ `CreateKey` + JWT, ключ удаляется) в R2
`voice-samples/cascade/<голос>.mp3`
(кнопка «Послушать», `js/voice-samples.js`). Тестовые сценарии: `voximplant_scenarios/test_inworld_tts.js`
(замер моделей), `test_inworld_dialog.js` (живой разговор, модель через прокси по `PROXY_ASSISTANT_ID`).
Коннектор Voximplant Chat Completions с `baseUrl` на OpenRouter отвечает «Access denied by security policy».

## Inbound-правила номера: осиротевшие правила (ветка 2010-verification)

Номер мог навсегда застрять на сценарии прежнего провайдера: в Voximplant жило правило `inbound_<номер>`,
которого нет в БД (агент в `PUT /api/agent` пересоздавал правило, а затем запрос падал и транзакция
откатывалась), а `vox_rule_id` в БД указывал на уже удалённое. `DelRule` по нему отвечал ошибкой,
`rebind_inbound_rule` выходил с `False`, а `/bind-assistant` это игнорировал — тип в БД менялся, звонки шли
в старый сценарий («Config invalid: type=…»). Теперь `rebind_inbound_rule` не останавливается на ошибке
удаления, удаляет все правила приложения с паттерном/именем номера (`GetRules count=1000`, кроме
легаси-правила аккаунта) и создаёт одно; `/bind-assistant` при `False` отвечает 502 и привязку не меняет;
агент меняет правила последним шагом перед commit (`_repoint_agent_phone_numbers` → `_rebind_agent_rules`).
Сверка всех номеров с Voximplant: `python3 scripts/check_inbound_rules.py [номер] [--fix]`.

## Чтение Google-таблиц по открытой ссылке (ветка 2010-verification)

`read_google_doc` понимал только `/document/d/…`: на ссылку `/spreadsheets/d/…` отвечал
`Invalid Google Docs URL`, модель перебирала варианты ссылки и говорила клиенту «таблица недоступна».
Общий модуль `backend/services/google_sheet_reader.py`:
- **Ссылка** в любом виде (`/edit`, `?gid=`, `#gid=`, `?usp=sharing`, без хвоста, голый ID) →
  `parse_google_url` (ID по `/d/([a-zA-Z0-9_-]+)`, только хосты google.com). Скачивается всегда
  `docs.google.com/spreadsheets/d/{id}/export?format=xlsx` — все видимые листы одним запросом, без
  ключей; первая непустая строка листа — шапка. Кэш `CACHE_TTL_SECONDS`=60 на таблицу (в памяти процесса).
- **Ответ модели**: таблица до `max_chars` (голос `VOICE_MAX_CHARS`=6000, агент `AGENT_MAX_CHARS`=12000)
  — целиком (`mode=full`); больше и без `query` — начало + подсказка передать query (`preview`);
  с `query` — поиск (`search`): регистр и ё/е не важны, падежи/опечатки через
  `contact_search._word_similarity`, числа точно, слова вопроса (`STOP_WORDS`) и слова, которых нет
  в таблице (`ignored_words`, напр. «айфон» при «iPhone» в таблице), не учитываются; строки по доле
  совпавших слов, шапка листа + до `SEARCH_MAX_ROWS`=15. Ничего — `found=false` + hint «не придумывай».
- **Ошибки** `{success: false, error, message}`: `invalid_url`, `access_denied` (403 или редирект на
  страницу входа / HTML вместо xlsx — так Google отвечает на закрытую таблицу), `not_found`, `empty`,
  `too_large` (>15 МБ), `network_error`, `http_error`, `bad_file`. В лог: HTTP-статус, размер, режим,
  число совпадений, первые 200 символов ответа (`[GSHEET]`, `[READ_GOOGLE_SHEET]`, `[AGENT-GSHEET]`).
- **Голосовой ассистент**: функция `read_google_sheet(url, query, sheet)` (`backend/functions/`), ссылку
  модель берёт из промпта. `read_google_doc` ссылку на таблицу передаёт в тот же модуль (и принимает
  `query`), поэтому старые ассистенты с таблицей в промпте работают без перенастройки; для документов —
  прежний txt-экспорт, плюс `access_denied` на страницу входа и лог результата. В редакторе
  `voice-assistants.html` функция не включает блок «ID Google-таблицы» (он для записи диалогов).
- **Агент**: инструмент `read_google_sheet` в чате и PostCall (`FILE_CHAT_TOOLS` / `FILE_POSTCALL_TOOLS`,
  в event loop — ходит в сеть). Голосу агента функция включена по умолчанию (ветка 0711):
  `_default_voice_functions` в `agent.py` (новые агенты), существующим её дописывает на старте
  `ensure_agent_voice_functions_backfill` (`app.py`, фоновый поток, идемпотентно, `_voice_ensure_function`),
  правило вызова — в `VOICE_AGENT_FUNCTIONS_BLOCK`; ссылку голос берёт из «Инструкций для голосового агента».
- Тест: `python test_google_sheet_reader.py` (без сети, подставной HTTP).

## Голос агента: запрос во внешний API (ветка 3011-2026)

`api_request` (`backend/functions/api_request.py`) включён голосу агента по умолчанию, без переключателя:
`_default_voice_functions` в `agent.py` (новые агенты), существующим дописывает на старте
`ensure_agent_voice_functions_backfill`. Адрес и ключи владелец пишет в «Инструкции для голосового агента»
строками `API URL:` / `API Key:` / `API Header: Имя: значение`: инструкции входят в `system_prompt` голосового
ассистента (`build_voice_agent_prompt`), откуда функция их и берёт (`extract_api_config_from_prompt`) — ключ
подставляет сервер. Правило вызова — в `VOICE_AGENT_FUNCTIONS_BLOCK` (только при описанном API, адреса не
придумывать, ключи не озвучивать). У исходящих существующих агентов `system_prompt` пересобирается только при
сохранении инструкций — до этого правило в промпте старое, но функция и её описание у модели уже есть.
Ограничения домена нет (как у обычных ассистентов).

## Меню «Что умеет агент» в чате (ветка 0711)

Кнопка с гаечным ключом рядом с микрофоном в чате `agent.html` открывает справочник функций
(`backend/static/agent/capabilities.js`, стили `.caps-*` в `agent.css`): вкладки «Оркестратор» и
«Голос в звонке», у каждой функции одна строка пояснения и пометка, что нужно подключить (Telegram, MAX,
база знаний, календарь). «Спросить ИИ» вставляет вопрос о функции в поле сообщения, не отправляя его.
Список ручной (`AGENT_CAPS`): добавляя тулзу оркестратору (`agent_tools.py`) или функцию голосу
(`_default_voice_functions`, `TOOLKIT_VOICE_FUNCTIONS`), допишите её туда. Иконка — `i-wrench` в
`static/icons/ui.svg` (+ `screwdriver-wrench` в `FA_MAP` `js/ui.js`).

## Временные выключатели: тестовые номера и верификация физлиц (ветка 1211-2026)

Оба флага — переменные окружения на Render (`backend/core/config.py`), откат — удалить переменную
или поставить `false`, деплой кода не нужен.
- **`TEST_NUMBERS_UNAVAILABLE=true`** — тестовые номера выключены: `TestNumberService.status` отдаёт
  `state="unavailable"`, `start` отказывает (`unavailable`). Новичок на шаге 2 онбординга
  (`telephony.html?onboarding=1`) видит плашку «Тестовые номера временно недоступны» и кнопку
  «Пропустить и перейти в кабинет» → `POST /api/telephony/test-numbers/skip-onboarding` проставляет
  `onboarding_completed_at` без аренды (бесплатная попытка остаётся на потом). Пропуск разрешён только
  когда позвонить не на что (`can_skip_onboarding`: флаг или пустой пул) — при работающих номерах
  онбординг прежний. Пустой пул в онбординге тоже показывает плашку с пропуском (раньше — пустая
  страница). Вне онбординга при флаге карточка показывает плашку без кнопки.
- **`INDIVIDUAL_VERIFICATION_DISABLED=true`** — новые заявки физлиц не принимаются: `GET /verification`
  отдаёт `individual_enabled: false` (карточка «Физическое лицо» — плашка вместо кнопки),
  `POST /verification` → 403 `individual_verification_disabled`. Закрыто только для тех, у кого заявки
  нет (`_new_individual_blocked`): поданные, на доработке и одобренные физлица (номера, телефонный
  баланс, покупка/продление, бот модерации) работают как раньше. ИП/ООО не затронуты.
  **Выдать верификацию физлица без анкеты (ветка 2911-2026):** админка → карточка пользователя → «Управление
  аккаунтом» → «Выдать / Забрать верификацию физлица» → `POST /api/admin/users/{id}/individual-verification`
  `{allowed}`. `allowed=true` — `telephony_verification_service.grant_without_documents`: заявка сразу `approved`
  (новая без `data_key`/`files` или поданная — с её документами), `ensure_hosted_account` (ошибку — `own_verified`,
  номера на своём аккаунте, нет аккаунта администратора — админ видит предупреждением, верификация всё равно стоит),
  запись в `history` («выдана администратором без анкеты»), письмо клиенту, карточка в боте модерации помечается
  решённой. У клиента в «Телефонии» сразу режим физлица (телефонный баланс, номера Voicyfy). `allowed=false` —
  `revoke_grant`: только без номеров Voicyfy; заявку без документов удаляет, с документами — отклоняет (документы
  удалятся через 30 дней); hosted-запись удаляется или восстанавливается прежний свой аккаунт из `hosted_backup`.
  Карточка пользователя показывает статус и режим физлица (`individual_verification.hosted` / `hosted_reason` в
  `/admin/users/{id}`, причина — `hosted_numbers.hosted_block_reason`).
  **Одобренное физлицо без hosted-записи** (свой неверифицированный аккаунт после «Подключить как ИП / ООО» или
  одобрение до готовности аккаунта администратора) раньше навсегда оставалось на своём аккаунте: `/status` отдавал
  его как подключённый, и `telephony-verification.js` (`onStatus`) не доходил до `/hosted/status`. Теперь `/status`
  сам вызывает `hosted_numbers.switch_to_hosted_if_approved` (тот же `ensure_hosted_account`).
  **Кнопка админки переключает принудительно** (`ensure_hosted_account(force=True)` в `grant_without_documents`):
  и верифицированный аккаунт ИП / ООО, и аккаунт с номерами переводятся в hosted; номера своего аккаунта удаляются из
  нашей базы (в Voximplant остаются на аккаунте клиента, список — `hosted_backup["own_numbers"]`), звонки на них больше
  не обслуживаются. Одобрение из бота и `/status` переключают только неверифицированный аккаунт без номеров.
  Состояния кнопки: «Выдать верификацию физлица» → у одобренного без режима — «Включить режим физлица» → «Забрать». `users.individual_verification_allowed` (колонка —
  `ensure_individual_verification_access_column`) — пометка выдачи; она же открывает подачу анкеты при
  `INDIVIDUAL_VERIFICATION_DISABLED` (`_new_individual_blocked(v, user)`).

## Бот уведомлений агента в группах: только по обращению (ветка 1211-2026)

Вебхук `POST /api/agent/telegram/webhook/{secret}` (`backend/api/agent_telegram.py`) в группах
(`group`/`supergroup`) отвечает, только если сообщение адресовано боту (`is_addressed_to_bot` в
`agent_telegram_service.py`): `@username` бота (сущность `mention`, регистр не важен), `/команда@username`,
`text_mention` на бота (id — часть токена до «:», `bot_id_from_token`) или reply на сообщение самого бота
(так же проходят голосовые). Остальное молча пропускается до распознавания голосовых и ответа «понимаю только
текст» — в историю чата не пишется, поэтому контекста переписки группы у бота нет. Упоминание вырезается из
текста (`strip_bot_mention`); в группе текстом считается и подпись (`caption`). Ответ в группе — реплаем на
сообщение обратившегося и в ту же тему форума (`group_reply_extra` → `extra` у `send_message` /
`send_rich_or_fallback`; реплай только у первого куска, при ошибке rich — повтор без `extra`). Личные чаты и
исходящие уведомления (`send_to_all_chats`) не менялись. Privacy mode BotFather не помогает: бот-админ или бот
с выключенным режимом получает всё, поэтому фильтр серверный.

## Владельцы Telegram-бота агента и гостевой режим (ветка 1211-2026)

Список чатов (`telegram_chat_ids`) отвечает только за то, где бот работает и куда уходят уведомления;
кто управляет агентом — `agent_configs.telegram_owner_ids` (JSONB `[{user_id, label, added_at}]`, колонка —
`ensure_agent_telegram_owner_ids_column` в `app.py` / миграция `add_agent_telegram_owner_ids`). Сравнивается
Telegram ID **отправителя** (`from.id`), а не чата: в группе chat_id общий. `AgentConfig.is_telegram_owner`:
пустой список — все владельцы (поведение до ветки; в модалке бота красное предупреждение). API:
`POST /api/agent/telegram/owners` `{user_id, label}`, `DELETE /owners/{user_id}`, список — `owner_ids` в настройках.
- **`/id`** (в группе — `/id@имя_бота`) бот отвечает без модели и до проверки списка чатов: Telegram ID отправителя
  и ID чата (`_id_command_reply` в `agent_telegram.py`).
- **Гость** (`process_telegram_message(is_owner=False)` → `run_telegram(guest=True)`): v3 — без стриминга,
  инструменты только `build_guest_tools()` (`search_knowledge_base`, `read_google_sheet`; режутся и через
  `allowed_tools`), префикс `GUEST_TELEGRAM_PREFIX` (не раскрывать клиентов/звонки/память, команды управления —
  только владельцу), без памяти агента и блока недавних контактов; в контекст идут только реплики с пометкой
  `guest: true` (ответы владельцу и уведомления гость не видит), свои реплики сохраняются с этой пометкой.
  v2-агенты гостю отвечают шаблоном `GUEST_V2_REPLY` без модели. Кредиты за ответы гостям списываются с владельца.
- Уведомления агента по-прежнему уходят во все чаты списка — какие чаты добавлять, решает владелец.

## База знаний в собственном Postgres вместо Pinecone (ветка 1211-2026)

Переключатель — env `KB_BACKEND` (`pinecone` по умолчанию | `pgvector`), откат — убрать переменную.
Логика в `backend/services/kb_store.py`; точки входа прежние: `PineconeService.create_or_update_knowledge_base` /
`search` / `delete_knowledge_base` и функция звонка `search_pinecone` сами уходят в `kb_store`, когда бэкенд включён.
Namespace остаётся ключом базы (`Pinecone namespace: <ns>` в промптах, `agent_configs.kb_namespace`).
- **Хранение**: таблица `kb_chunks` (namespace, chunk_index, content, embedding `vector`, model), расширение
  `vector` и таблицу создаёт `kb_store.ensure_table` на старте (при любом `KB_BACKEND`) и миграция `add_kb_chunks`.
  Векторного индекса нет: поиск всегда внутри одной базы, точный перебор по btree-индексу namespace. Библиотека
  pgvector для Python не нужна — вектор передаётся строкой `CAST(:e AS vector)`.
- **Эмбеддинги**: OpenRouter (`OPENROUTER_API_KEY`), `google/gemini-embedding-2`, 1024 измерения, нормализуем сами.
  Env: `KB_EMBEDDING_MODEL`, `KB_EMBEDDING_DIMS`, `KB_EMBEDDING_PROVIDERS` (порядок провайдеров OpenRouter;
  `google-vertex/eu` в замере втрое медленнее). В строках хранится метка `модель@размерность` (`MODEL_KEY`): после смены
  модели старые векторы не находятся — базы нужно пересчитать (`scripts/migrate_kb_to_pgvector.py --force`).
  Свой ключ OpenAI пользователя для базы знаний больше не используется. Замер моделей — `scripts/bench_embeddings.py`.
- **Запись**: `split_chunks` (абзацы → предложения → символы, до 1000 символов, ничего не теряется), эмбеддинги
  пачками по 32 в 4 потока, затем одна транзакция «удалить старые + вставить новые»; не посчитались эмбеддинги —
  502, прежняя база цела. Лимит 2 000 000 символов (`kb_store.MAX_CHARS`) у всех баз; на Pinecone прежние 200 000
  (агент) / 500 000. Сохранение идёт внутри HTTP-запроса (2 млн символов — около полуминуты), фоновой задачи нет.
- **Поиск**: `kb_store.search` → `None`, если базы нет в `kb_chunks` (не перенесена) — тогда прежний путь через
  Pinecone. Порог живого звонка — `KB_MIN_SCORE` (0.57): у Gemini оценки сжаты (не по теме до 0.55, верные от 0.65),
  старый 0.25 пропускал бы всё. Подбирать по логу `[PINECONE] ... scores=[...]`. Поиск оркестратора агента — без порога.
- **Перенос**: `python3 scripts/migrate_kb_to_pgvector.py [--dry-run] [namespace] [--force]` — текст из Postgres
  (`full_content` / `kb_content`), для баз без текста фрагменты вытаскиваются из Pinecone. Pinecone не чистится.
  Порядок: деплой → перенос → `KB_BACKEND=pgvector`. Удаление базы при pgvector чистит и Pinecone (если есть ключ).
- **Текст базы агента**: `AgentConfig.kb_content` — `deferred` (не читается при каждой загрузке агента);
  `GET /api/agent/knowledge-base` отдаёт текст только с `?with_content=true` (редактор грузит его при открытии),
  в статусе — `max_chars` (лимит для фронта, `agent/knowledge-base.js`).
- Тест: `python test_kb_store.py` (нарезка; с `DATABASE_URL` на Postgres с pgvector — запись и поиск, без сети).
- Не сделано: фоновая загрузка с прогрессом, загрузка файлом, виджет Pinecone в админке (считает только Pinecone).

## Ручной режим контакта: менеджер перехватывает диалог (ветка 1211-2026)

Логика — `backend/services/agent_handoff.py`. Режим активен, пока `agent_contacts.handoff_until` (naive UTC) в
будущем (`handoff_since`, `handoff_source` = telegram | max | manual; колонки — `ensure_agent_handoff_columns` в
`app.py` / миграция `add_agent_handoff`). Пауза — `HANDOFF_MINUTES`=60 от последнего сообщения менеджера, на весь
контакт (все каналы).
- **Включение.** (1) Автоматически: менеджер написал клиенту с личного Telegram / MAX агента. Telegram —
  `poll_dialogs` отдаёт `out_messages` (исходящие новее `last_processed_msg_id`), поллер
  (`_handle_manager_messages`) считает сообщением менеджера то, чьего id нет в `agent_telegram_messages` и в
  реестре только что отправленных агентом (`mark_agent_sent` / `was_agent_sent`, память процесса, 15 мин — файл с
  длинным текстом уходит двумя сообщениями, в БД попадает один id). MAX — пуш своего сообщения
  (`_on_own_message`, ждёт `OWN_MESSAGE_SETTLE_SECONDS`=4, чтобы эхо отправки агента успело попасть в реестр;
  в лог пишется `[MAX-LIVE] own message push`). Только диалоги, привязанные к контакту. (2) Кнопка «Взять диалог» /
  «Вернуть агенту» в карточке контакта → `POST /api/agent/contacts/{id}/handoff` `{action: take|release}`.
- **Сообщения менеджера** сохраняются в тред как `direction="outbound"`, `sender="manager"` (новая колонка у
  `agent_telegram_messages` / `agent_max_messages`; `to_dict` отдаёт `sender`: client | agent | manager). В хронологии
  и блоках переписки для модели — «МЕНЕДЖЕР (живой человек)» (`_timeline_who`, `thread_who`), в карточке —
  «Менеджер (вручную)». Сохраняются всегда — агент видит договорённости человека.
- **Пока режим активен**: `handle_inbound_telegram` / `_max` / `_sms` сохраняют входящее и выходят без прогона;
  `_agent_task_may_run_now` переносит любые задачи контакта на конец паузы (кроме `handoff_check`);
  `execute_tool` в фоновых прогонах (`scope_contact_id`) отказывает `SCOPED_SEND_TOOLS` (`error=manager_handoff`) —
  в чате с владельцем ограничения нет. Входящий звонок голос по-прежнему принимает.
- **Защита от ответа «в два голоса»**: `telegram_user_service.send_message(guard_min_id, known_out_ids)` перед
  отправкой смотрит хвост диалога; чужое исходящее → `manager_replied`, сообщение не уходит, включается режим.
  Окно гонки остаётся (поллер раз в минуту): первый ответ агента может уйти, пока менеджер печатает.
- **Возврат**: одна задача `Task(channel="handoff_check")` на конец паузы (при продлении сдвигается,
  `release` ставит её на «сейчас»). `TaskScheduler.execute_agent_handoff_check`: пауза ещё идёт — перенос; иначе
  `finish` + прогон `PostCallOrchestrator.run_for_handoff_return` (`call_direction="handoff_return"`, в
  «транскрипте» — `pause_summary`: кто сколько писал и сами реплики): записать договорённости в память контакта,
  ответить клиенту, только если его сообщение осталось без ответа. Не попытка дозвона (`is_proactive`). v2-агентам —
  только снятие режима. В UI — бейджи «Возврат от менеджера» (`core.js`, `calls.js`).
- **Уведомления** в бот агента: при включении (`started_text`) и после возврата (`returned_text`). Кнопок в боте
  нет: вебхук бота зарегистрирован с `allowed_updates=["message"]`, callback-кнопки потребовали бы перерегистрации
  всех ботов.
- Тест: `DATABASE_URL=… python test_agent_handoff.py` (пустой тестовый Postgres, без сети).
- Не сделано: настройка длительности паузы, инструмент паузы для чата с агентом, кнопки в боте, пауза входящих
  звонков, проверка перед отправкой в MAX.

## Публичный вход агента не выбирает пул БД (ветка 1211-2026)

`POST /api/agent/public/{agent_id}/message` держал соединение из пула весь ответ оркестратора (десятки секунд),
а синхронные запросы в `async def` при пустом пуле на 10 с останавливали event loop — пачка запросов внешней
CRM/формы давала `QueuePool limit of size 5 overflow 25 reached` по всему серверу. Теперь: тело читается до БД
(`ClientDisconnect` → 499 без запросов к базе), агент/ключ/владелец грузятся в `asyncio.to_thread`
(`_load_public_agent`) и соединение сразу возвращается (`release_db_connection`); в `run_public` precheck и
списание — в потоке, перед каждым вызовом модели `release_db_connection_if_clean`. Лимит одновременных запросов
(счётчик в памяти процесса): `AGENT_PUBLIC_MAX_CONCURRENT` (10 всего) и `AGENT_PUBLIC_MAX_CONCURRENT_PER_AGENT`
(3 на агента), сверх — 429 + `Retry-After: 10`.

## Старт не ждёт блокировки бесконечно (ветка 1211-2026)

Во время деплоя Render держит старый инстанс, пока новый не откроет порт. Зависший старый инстанс с десятками
`idle in transaction` держал блокировки, и `ALTER TABLE` на старте нового ждал вечно — `No open ports detected`.
Теперь шаги схемы в `startup_event` идут под `startup_lock_timeout()` (`backend/db/session.py`): соединения потока
старта получают `SET lock_timeout` = `DB_STARTUP_LOCK_TIMEOUT_MS` (3000), шаг без блокировки падает с ошибкой в логе,
сервер стартует; фоновые потоки старта настройку не получают, после блока пул пересоздаётся (`engine.dispose()`).
Alembic (`alembic/env.py`) — тот же `lock_timeout` и `connect_timeout`. В alembic давно несколько heads
(`upgrade head` падает и проглатывается) — схему держат шаги `ensure_*`, `upgrade heads` на проде не запускать.

## Чаты агента и подготовка звонка не держат соединение БД (ветка 1211-2026)

Те же правила, что у публичного входа, распространены на все места, где ждём модель: веб-чат (`run`, `run_stream`
и эндпоинт `/chat/stream`), Telegram-бот (`run_telegram`, `run_telegram_stream`, v2), PreCall (v3/v2) — `precheck`
в `asyncio.to_thread`, перед каждым вызовом модели `release_db_connection_if_clean(db)`. Перед вызовом модели в
сессии не должно быть несохранённых правок, иначе соединение не отпустится: `process_telegram_message` сохраняет
метаданные чата через `release_db_connection` (отдельный `db.commit()` сбросил бы загруженные объекты, и следующее
обращение снова открыло бы транзакцию). Вебхук бота (`POST /api/agent/telegram/webhook/{secret}`) проверяет
секрет/чат/упоминание и сразу отвечает 200, а распознавание голосового и ответ модели идут в фоне
(`_spawn_message_task` → `_process_message_bg`: своя сессия, агент перечитывается, сообщения одного чата по очереди —
замок на `(agent_id, chat_id)`). Раньше Telegram при долгом ответе мог прислать сообщение повторно.
Не переведено: генерация промпта legacy-агента (`_generate_orchestrator_prompt` в `PUT /api/agent`, только v2 со своим
ключом OpenAI, внутри транзакции с правками агента).

## Яндекс: звонки на Speech Realtime Max TTS Live (ветка 1211-2026)

- **Модель.** Входящие (`voximplant_scenarios/inbound_yandex` v3.0) и исходящие (`outbound_yandex` v2.0)
  Яндекс-ассистентов и агентов с голосом Яндекса идут на `YANDEX_LIVE_MODEL` =
  `speech-realtime-max-tts-live/latest` (`backend/models/yandex_assistant.py`): `/api/telephony/config` и
  `/outbound-config` отдают эту модель, голос LiveTTS и `voice_role` независимо от `assistant.model` (колонка
  в звонках больше не используется, `legacy_voice_for` оставлен для отката). Бэкенд переключает модель сразу
  после деплоя — старые сценарии берут модель и голос из конфига. Формат имени модели подтверждён тестом
  `voximplant_scenarios/test_yandex_tts_live.js` (автономный, без бэкенда; ключ вписывается в кабинете).
- **Исходящие** v2.0 — v1.1 (Yandex готов до набора, приветствие по `Connected` + 500 мс, микрофон абонента
  открывается после приветствия, контекст CRM из `customData`) плюс: LiveTTS-голоса/амплуа, tools в первом
  `sessionUpdate` (v1.1 подключал их вторым после приветствия — во входящем это давало `<function_call>` текстом),
  правила работы с функциями и речи в промпте. Агент и публичный API звонят Яндексом по правилу `outbound_yandex`
  (`OUTBOUND_RULE_BY_TYPE`, раньше — общий `outbound_crm`, он же запасной, пока правила нет на дочернем аккаунте);
  ручной звонок из кабинета и раньше шёл по `outbound_yandex`.
- **Голоса LiveTTS и амплуа.** `LIVE_TTS_VOICES`: sofia, vera, irina (жен.), sergey, vasily, denis (муж.), у каждого
  свой список амплуа (`voice_role`: support, sales, casual, formal, neutral, narrator; первое — умолчание Яндекса).
  С обычными голосами (marina, …) LiveTTS несовместима: `/config` меняет старый голос на LiveTTS того же пола
  (`live_voice_for`), амплуа не из списка голоса не отправляется (`live_role_for`); сценарий страхуется так же.
  Справочник для UI — `GET /api/yandex-assistants/options` (`live_voices`); редактор `voice-assistants.html`
  (плитки голосов + «Амплуа»), голос агента — `YANDEX_VOICES` в `agent/instructions-voice.js` (амплуа у агента
  не выбирается — по умолчанию голоса). Списки дублируются в сценарии (`LIVE_TTS_VOICES`) — правьте вместе.
- **Оплата.** Яндекс только на серверном ключе (`YANDEX_API_KEY` + `YANDEX_FOLDER_ID`, `provider_keys.resolve`
  колонки `users.yandex_api_key` / `yandex_folder_id` не читает, карточка ключа убрана из настроек), минуты по
  тарифу `yandex` из кошелька по `call_duration` в `/log`. Цена — 9 ₽/мин (сид `DEFAULT_TARIFFS`; на проде строка
  уже есть — цену меняют в админке, `/api/wallet/admin/tariffs`). Себестоимость по прайсу Яндекса: вход аудио
  0,0264 ₽/с, выход LiveTTS 0,05 ₽/с, токены 0,3 / 0,075 (кэш) / 0,5 ₽ за 1000 → ~4 ₽/мин на коротком промпте,
  ~5–6 ₽/мин на длинном промпте агента.
- **Раскатка.** Код сценариев кладётся на родительский аккаунт под именами `inbound_yandex` / `outbound_yandex`,
  затем `POST /api/telephony/admin/setup-yandex-scenarios-stream?which=inbound|outbound|all` (SSE, по аккаунту,
  идемпотентно; `outbound` создаёт правило `outbound_yandex`, если его нет).
  `/admin/setup-yandex-scenarios` раскатывает оба сценария одним ответом.
- Промпт сценария дополнен «ПРАВИЛАМИ РЕЧИ» (без эмодзи, markdown и переносов строк): в тесте модель вставляла 😄.
- **Пауза перед ответом (VAD, ветка 3011-2026).** Realtime API Яндекса принимает `turn_detection`
  `{type: "server_vad", threshold, silence_duration_ms}` (другого в документации нет: ни semantic VAD, ни ручного
  режима, ни диапазонов). Своё умолчание Яндекса — 800 мс. Колонка `yandex_assistant_configs.silence_duration_ms`
  (NULL → `DEFAULT_YANDEX_SILENCE_MS`=500; шаг схемы в `app.py` + миграция `add_yandex_silence_duration`), API
  `/api/yandex-assistants` принимает 200–1500, пресеты кабинета 300/500/800 (`YANDEX_SILENCE_PRESETS`, блок «Пауза
  перед ответом» в редакторе `voice-assistants.html`). `/config` и `/outbound-config` отдают её полем `vad_silence_ms`,
  которое сценарии v3.0 / v2.0 уже читали (`CONFIG.vad_silence_ms`) — сценарии не менялись. `threshold` не
  настраивается (0.5 в сценариях). Агент: поле `silence_duration_ms` в `POST /api/agent/create` и `PUT /api/agent`
  (пишется в его Яндекс-ассистента, `GET` отдаёт его только при `assistant_type=yandex`), в UI — селект «Пауза перед
  ответом» под голосом в мастере и настройках агента (`voiceControlHtml` / `readVoiceBody`, `YANDEX_SILENCE_OPTIONS`
  в `agent/instructions-voice.js`).

## Админка: номера физлиц и списания Voximplant (ветка 2611-2026)

Вкладка «Номера физлиц» в `admin.html` (скрипт и стили — в самой странице, блок `hosted-numbers-tab`).
Старая вкладка в меню администратора `telephony.html` с действиями «Забрать» / «Баланс» / «Документы» не менялась.
- **`GET /api/telephony/admin/hosted-numbers/finance`** (`?refresh=true` — мимо кэша) → `hosted_numbers.admin_finance`:
  по каждому сданному номеру — владелец (email, имя, клик открывает карточку пользователя через `window.adminViewUser`),
  статус, телефонный баланс и `balance_enough` (баланс общий на все номера пользователя, поэтому продления считаются
  накопительно по порядку `paid_until`), «оплачен до» + `days_left`, цена продления (`hosted_price_kopeks`),
  себестоимость и дата следующего списания **Voximplant** (`GetPhoneNumbers` аккаунта администратора,
  `phone_price` / `phone_next_renewal`, кэш `VOX_NUMBERS_CACHE_SECONDS`=300 в памяти процесса — `host_vox_numbers`).
  То же для номеров запаса (их мы тоже оплачиваем); прочие номера аккаунта (свои, тестовый пул) — отдельной строкой,
  в итог не входят.
- **Сколько платим Voximplant в этом месяце** — только по датам Voximplant, месяц по МСК: `phone_next_renewal` не позже
  конца месяца (и просроченная) — «спишут» (`upcoming`), дата на месяц раньше следующей уже прошла в этом месяце —
  «списано» (`charged`). Итог = аренда + запас. Номера без цены в Voximplant в сумму не входят (счётчик `unknown`,
  плашка). Voximplant не ответил — `vox_available: false`, суммы не считаются. Рядом — что платят пользователи,
  маржа по арендованным, число номеров без баланса на продление.
- **`GET /api/telephony/admin/hosted-numbers/{id}/calls?limit=5`** → `hosted_numbers.number_calls`: `GetCallHistory`
  аккаунта администратора с фильтром `local_number` за 90 дней (при ошибке ключа — через родительский аккаунт),
  направление, собеседник, длительность, себестоимость (звонок + ресурсы + запись), ссылка на запись. В UI — модалка
  по клику на номер / «Звонки»; время Voximplant (UTC) показывается в местном.

## Исходящие Gemini-агентов через outbound_gemini (ветка 3011-2026)

Агент обзвона и публичный API звонили Gemini-ассистентом через общий `outbound_crm` (в `OUTBOUND_RULE_BY_TYPE`
не было `gemini`), а страница «Исходящие» — через `outbound_gemini`. У физлица (hosted, правила аккаунта
администратора) `outbound_crm` завершался за ~1 с без набора (`/log` с `Script Duration: 0s`), ручные звонки
работали. Теперь `gemini` → `outbound_gemini`, при отсутствии правила — откат на `outbound_crm`
(`OUTBOUND_RULE_FALLBACK_TO_DEFAULT`). Не проверено, читает ли `outbound_gemini` контекст CRM из `customData`
(`contact_name`, `task_title`, `task_description`, `custom_greeting`) — исходника сценария в репозитории нет.

## Смена голоса агента во время разбора звонка (ветка 3011-2026)

`PUT /api/agent` со сменой голоса удаляет прежнего ассистента и переносит задачи на нового в одной транзакции.
Если в это время фоновый разбор звонка ставил задачу (`create_agent_task`), он брал id ещё старого ассистента и
INSERT падал по FK `tasks_*_assistant_id_fkey` — повторный звонок терялся. `retry_on_stale_assistant` в
`agent_tools.py` (на `fn_create_agent_task` и `fn_trigger_immediate_call`) ловит только эту ошибку, делает
rollback (объекты сессии сбрасываются, агент перечитывается) и повторяет вызов один раз. Годится только для
функций с одним commit в конце; массовые постановки (`bulk_schedule_*`) не обёрнуты.

## Путь телефонии: ИП / ООО или физлицо (ветка 3011-2026)

Одобренное физлицо без hosted-записи (перевод в режим Voicyfy не удался: свой аккаунт с номерами, аккаунт
администратора не готов) получало от `/status` свой аккаунт Voximplant — и «Пополнить баланс» вёл в биллинг Voximplant.
Теперь режим не выводится на месте: `backend/services/telephony_path.py` (`classify(row, verification)` — чистая функция,
порядок проверок и есть правило) отдаёт один путь, `/status` — полем `path` (+ `path_reason` для conflict):

| path | кто | «Пополнить» | «Верификация» | номера |
|---|---|---|---|---|
| `none` | ничего не начато | — | выбор ИП / физлицо | — |
| `company_pending` | свой аккаунт, верификация не завершена | Voximplant | Voximplant | — |
| `company` | свой аккаунт верифицирован (ИП / ООО и физлица, верифицированные в самом Voximplant) | Voximplant | скрыта | Voximplant |
| `individual_pending` | анкета физлица подана / на доработке | — | статус анкеты | — |
| `individual` | физлицо, hosted-запись | телефонный баланс | скрыта | `/hosted/*` |
| `conflict` | анкета одобрена, режим Voicyfy не включается | нет, плашка «в поддержку» | скрыта | — |

- **Верифицированный свой аккаунт важнее одобренной анкеты** (решение 04.12.2026): такой клиент остаётся в Voximplant.
- `/status` для одобренного физлица со своим аккаунтом **сначала** обновляет статус верификации из Voximplant
  (`_refresh_own_verification_status`), потом пробует `switch_to_hosted_if_approved` — иначе при устаревшем статусе в
  базе верифицированный ИП / ООО ушёл бы в режим физлица. `/hosted/status` при своём аккаунте перевод не делает.
- `individual_pending` и `conflict` → `is_connected=false` (свой аккаунт не показывается). Conflict пишется в лог и в бот
  модерации (`report_conflict`, не чаще раза в 6 ч на пользователя).
- **Защита на бэкенде** `telephony_path.require(db, user, allowed, action)` → 403 `X-Error-Code: telephony_path_<path>`:
  `/verification-url`, `/billing-url`, `/phone-regions`, `/available-numbers`, `/buy-number`, `/sip/connect` — только
  `VOXIMPLANT_PATHS` (заменили `forbid_hosted`); `/setup` — `SETUP_PATHS`; `/hosted/regions|available-numbers|buy`,
  `/telephony-wallet/topup` — только `individual`.
- **Фронт** (`telephony.html`): `telPath` из `/status`, все кнопки только по нему (`'unknown'` до загрузки и при ошибке —
  ни блока ИП, ни кнопок оплаты); `telMode` производный. Карточка ИП прячет подключение при `individual_pending` /
  `conflict` (`renderCompanyCard`), `telephony-verification.js` рисует плашку conflict. Новая кнопка телефонии смотрит
  только на `path`.
- Диагностика (только чтение): `python3 scripts/check_telephony_paths.py [--all] [--vox] [email…]` — conflict с причиной,
  одобренные со своим верифицированным аккаунтом, устаревший статус (`--vox`), деньги на телефонном балансе не у физлиц.
- Тест: `python test_telephony_path.py`.

## Оркестратор агента: запрос во внешний API (ветка 07-12-2026)

Тулза `api_request` (`API_REQUEST_TOOL` / `fn_api_request` в `agent_tools.py`) — в `AGENT_CHAT_TOOLS` и
`AGENT_POSTCALL_TOOLS` (чат, Telegram-бот владельца, разбор звонков и входящих сообщений); в публичный канал и
гостевой режим не входит. Исполнение — тот же `ApiRequestFunction` из `backend/functions/api_request.py`, что у
голоса: адрес и ключи владелец пишет в «Инструкциях для оркестратора» (или для голосового агента) строками
`API URL:` / `API Key:` / `API Header: Имя: значение` (`agent_api_config_text`), ключ и заголовки подставляет сервер.
Модели уходит статус и тело ответа до `API_REQUEST_MAX_CHARS`=12000 (флаг `truncated`), без заголовков ответа;
таймаут до 30 с. Блок «ВНЕШНИЙ API ВЛАДЕЛЬЦА» в промпте (`build_api_block` в `agent_prompts.py`) появляется, если
в инструкциях есть `API URL:` (ключи туда не выводятся). Ограничения домена и защиты от запросов во внутреннюю
сеть нет — как у голосового `api_request`.

## Gemini 4 Live в звонках (ветка 07-12-2026)

Новые сценарии `voximplant_scenarios/inbound_gemini_4.js` (v9.0) и `outbound_gemini_4.js` (v6.0) — копии
`inbound_gemini` v8.0 / `outbound_gemini` v5.4 (старые файлы оставлены для отката), отличие одно: модель —
константа `GEMINI_LIVE_MODEL = "gemini-4-live"` (`FORCE_LIVE_MODEL = true`), `CONFIG.model` бэкенда (`gemini-3.8-live`,
`DEFAULT_GEMINI_MODEL`) сценарий заменяет и пишет это в лог. Версия `"4"` идёт веткой 3.8: без `thinkingConfig`
(быстрый режим MINIMAL, `thinkingBudget` 4 Live не принимает), `sendClientContent`, дуплекс сразу. `proactiveAudio`
у 4 Live всегда включён, `false` даёт ошибку — поле не шлём. Бэкенд, тарифы и виджет не менялись. На Voximplant
код кладётся на родительский аккаунт под прежними именами `inbound_gemini` / `outbound_gemini`, затем
`POST /api/telephony/admin/setup-gemini-scenarios-stream`. Откат — вставить на родителя код старых файлов и раскатать
тем же эндпоинтом. Автономный тест модели — `voximplant_scenarios/gemini_test_live_4.js`.
