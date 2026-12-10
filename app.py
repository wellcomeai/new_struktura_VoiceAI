"""
FastAPI application initialization for WellcomeAI.
This file configures all application components: routes, middleware, logging, etc.
🆕 v2.0: Added Conversations API support
✅ v2.1: Added Email Verification API support
✅ v2.2: Added Embeds API support (embeddable pages)
✅ v2.3: Added Google Gemini Live API support
✅ v2.4: Added Gemini Assistants CRUD API support
✅ v2.5: Added CRM (Contacts) API support
✅ v2.6: Fixed UTM parameters preservation in redirect
✅ v2.7: Added Task Scheduler for automated calls (simplified startup)
🆕 v3.0: Added xAI Grok Voice Agent API support
"""
import contextlib
import os
import asyncio
import fcntl
import time
import gc
from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse, FileResponse
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

from backend.core.config import settings
from backend.core.logging import setup_logging, get_logger
from backend.api import (
    auth, users, assistants, files, websocket, healthcheck, 
    subscriptions, subscription_logs, admin, 
    knowledge_base, payments, voximplant, elevenlabs, conversations,
    email_verification,
    embeds,
    gemini_ws,  # ✅ Gemini WebSocket API
    gemini_assistants,  # ✅ Gemini Assistants CRUD API
    grok_ws,  # 🆕 v3.0: Grok WebSocket API
    grok_assistants,  # 🆕 v3.0: Grok Assistants CRUD API
    cartesia_assistants,  # 🆕 v4.0: Cartesia Assistants CRUD API
    yandex_assistants,  # 🆕 Yandex Assistants CRUD API (SpeechKit Realtime)
    fish_assistants,  # 🆕 Fish Assistants CRUD API (Fish Audio TTS)
    fish_ws,  # 🆕 Fish Audio TTS proxy WebSocket
    live_ws,  # 🧪 GPT-Live (gpt-live-1) экспериментальный виджет
    translate_assistants,  # 🆕 v1.0: Translate Assistants CRUD API
    translate_ws,  # 🆕 v1.0: Translate WebSocket API
    contacts,  # ✅ CRM API
    functions,
    voximplant_settings,
    telephony,
    test_numbers,  # 🆕 Тестовые номера телефонии (аренда номера админа на N минут)
    telephony_hosted,  # 🆕 Верификация физлиц и номера на аккаунте администратора
    llm_streaming,  # ✅ LLM Streaming + Agent Config API
    agent,  # ✅ v5.0: Voicyfy Agent API
    agent_telegram,  # ✅ v2.2: Agent Telegram bot integration
    agent_telegram_account,  # ✅ Личный Telegram-аккаунт агента (MTProto)
    agent_max_account,  # ✅ Личный аккаунт MAX агента (PyMax)
    agent_files,  # 🆕 Публичное скачивание файлов агента (PDF / xlsx)
    credits,  # ✅ Система кредитов оркестратора
    wallet,  # ✅ v6.0: Единый кошелёк + тарифы голосовых моделей
    seo,  # ✅ robots.txt, sitemap.xml, llms.txt
)
from backend.models.base import create_tables
from backend.db.session import engine, check_database_connection, startup_lock_timeout
from backend.core.scheduler import start_subscription_checker
from backend.core.http_optimizations import SelectiveGZipMiddleware, StaticCacheHeadersMiddleware, TrailingSlashRewriteMiddleware
from backend.core.test_number_expirer import start_test_number_expirer  # 🆕 Освобождение тестовых номеров по сроку
from backend.core.hosted_numbers_loop import start_hosted_numbers_loop  # 🆕 Продление номеров физлиц, удаление документов
from backend.core.task_scheduler import start_task_scheduler  # ✅ Task Scheduler
from backend.core.telegram_user_poller import start_telegram_user_poller  # ✅ Поллер личного Telegram агента
from backend.core.max_connection_supervisor import start_max_supervisor  # ✅ Постоянные соединения личного MAX агента (PyMax)
from backend.services.subscription_blocker import start_subscription_blocker  # ✅ Agent subscription blocker
from backend.api.partners import router as partners_router

# Alembic для миграций
from alembic.config import Config as AlembicConfig
from alembic import command as alembic_command

# ✅ ОПЦИОНАЛЬНЫЙ ИМПОРТ psutil
try:
    import psutil
    PSUTIL_AVAILABLE = True
except ImportError:
    PSUTIL_AVAILABLE = False

# Инициализация модульной системы функций
from backend.functions import discover_functions
discover_functions()

# Setup logging system
setup_logging()
logger = get_logger(__name__)

# Create and configure FastAPI application
app = FastAPI(
    title="WellcomeAI - SaaS Voice Assistant",
    description="API for managing personalized voice assistants based on OpenAI, Google Gemini and xAI Grok",
    version="3.0.0",  # 🆕 Обновлена версия
    docs_url="/api/docs" if not settings.PRODUCTION else None,
    redoc_url="/api/redoc" if not settings.PRODUCTION else None
)

# ============================================================================
# EXCEPTION HANDLERS
# ============================================================================

@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    return JSONResponse(
        status_code=exc.status_code,
        content={"message": exc.detail}
    )

@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    return JSONResponse(
        status_code=422,
        content={"message": "Validation error", "details": exc.errors()}
    )

@app.exception_handler(Exception)
async def general_exception_handler(request: Request, exc: Exception):
    logger.error(f"Unhandled exception: {str(exc)}", exc_info=True)
    return JSONResponse(
        status_code=500,
        content={"message": "Internal server error"}
    )

# ============================================================================
# MIDDLEWARE
# ============================================================================

# Setup CORS
origins = settings.CORS_ORIGINS.split(",") if isinstance(settings.CORS_ORIGINS, str) else settings.CORS_ORIGINS
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["*"]
)

# Завершающий слэш: /api/contacts?… → маршрут /api/contacts/ без 307-редиректа.
# Редирект Starlette строит Location из заголовка Host, а за прокси Render это
# внутренний *.onrender.com: браузер уходил на другой origin, терял Authorization
# и получал 403 (так падала CRM). Список путей берётся из app.routes на первом запросе.
app.add_middleware(TrailingSlashRewriteMiddleware, get_routes=lambda: app.routes)

# Сжатие ответов и кэш статики (backend/core/http_optimizations.py).
# GZip добавлен последним, значит снаружи всех остальных middleware.
app.add_middleware(StaticCacheHeadersMiddleware)
app.add_middleware(
    SelectiveGZipMiddleware,
    minimum_size=1024,
    compresslevel=6,
    exclude_paths=("/api/llm/stream",),  # потоковый ответ LLM отдаём без буферизации
)

# Resource monitoring middleware (optional, requires psutil)
# Раньше читал /proc дважды на каждый запрос и вызывал полный gc.collect() при RSS > 500 МБ,
# то есть почти на каждом запросе на инстансе Render. Теперь замер раз в MEMORY_CHECK_EVERY
# запросов и без принудительной сборки мусора в пути запроса.
if PSUTIL_AVAILABLE:
    MEMORY_CHECK_EVERY = int(os.getenv("MEMORY_CHECK_EVERY", "200"))
    _memory_check_counter = 0
    _psutil_process = psutil.Process()

    @app.middleware("http")
    async def monitor_resources(request: Request, call_next):
        """Periodically log memory usage (every MEMORY_CHECK_EVERY requests)"""
        global _memory_check_counter
        response = await call_next(request)

        path = request.url.path
        if path in ["/health", "/api/health"] or path.startswith("/static") or path.startswith("/embed"):
            return response

        _memory_check_counter += 1
        if _memory_check_counter % MEMORY_CHECK_EVERY == 0:
            try:
                memory_mb = _psutil_process.memory_info().rss / 1024 / 1024
                if memory_mb > 500:
                    logger.warning(f"High memory usage: {memory_mb:.2f} MB")
                if not settings.PRODUCTION:
                    response.headers["X-Memory-Usage"] = f"{memory_mb:.2f} MB"
            except Exception as e:
                logger.error(f"Error in resource monitoring: {e}")
        return response
else:
    logger.warning("psutil not available - memory monitoring disabled")

# ============================================================================
# ROUTE REGISTRATION
# ============================================================================

# Подключаем все API роутеры
app.include_router(auth.router, prefix="/api/auth", tags=["Authentication"])
app.include_router(users.router, prefix="/api/users", tags=["Users"])
app.include_router(assistants.router, prefix="/api/assistants", tags=["Assistants"])
app.include_router(gemini_assistants.router, prefix="/api/gemini-assistants", tags=["Gemini Assistants"])
app.include_router(grok_assistants.router, prefix="/api/grok-assistants", tags=["Grok Assistants"])  # 🆕 v3.0
app.include_router(cartesia_assistants.router, prefix="/api/cartesia-assistants", tags=["Cartesia Assistants"])  # 🆕 v4.0
app.include_router(yandex_assistants.router, prefix="/api/yandex-assistants", tags=["Yandex Assistants"])  # 🆕 Yandex SpeechKit Realtime
app.include_router(fish_assistants.router, prefix="/api/fish-assistants", tags=["Fish Assistants"])  # 🆕 Fish Audio TTS
app.include_router(translate_assistants.router, prefix="/api/translate-assistants", tags=["Translate Assistants"])  # 🆕 v1.0
app.include_router(files.router, prefix="/api/files", tags=["Files"])
app.include_router(gemini_ws.router, tags=["Gemini WebSocket"])  # BEFORE websocket.router — /ws/llm-stream must match before /ws/{assistant_id}
app.include_router(translate_ws.router, tags=["Translate WebSocket"])  # BEFORE websocket.router — /ws/translate/{id} must match before /ws/{assistant_id}
app.include_router(fish_ws.router, tags=["Fish TTS WebSocket"])  # BEFORE websocket.router — /ws/fish/tts/{id} must match before /ws/{assistant_id}
app.include_router(live_ws.router, tags=["GPT-Live WebSocket"])  # BEFORE websocket.router — /ws/live/{id} must match before /ws/{assistant_id}
app.include_router(websocket.router, tags=["WebSocket"])
app.include_router(grok_ws.router, tags=["Grok WebSocket"])  # 🆕 v3.0
app.include_router(healthcheck.router, tags=["Health"])
app.include_router(subscriptions.router, prefix="/api/subscriptions", tags=["Subscriptions"])
app.include_router(subscription_logs.router, prefix="/api/subscription-logs", tags=["Subscription Logs"])
app.include_router(admin.router, prefix="/api/admin", tags=["Admin"])
app.include_router(knowledge_base.router, prefix="/api/knowledge-base", tags=["Knowledge Base"])
app.include_router(payments.router, prefix="/api/payments", tags=["Payments"])
app.include_router(voximplant.router, prefix="/api/voximplant", tags=["Voximplant"])
app.include_router(elevenlabs.router, prefix="/api/elevenlabs", tags=["ElevenLabs"])
app.include_router(partners_router, prefix="/api/partners", tags=["Partners"])
app.include_router(conversations.router, prefix="/api/conversations", tags=["Conversations"])
app.include_router(contacts.router, prefix="/api/contacts", tags=["CRM"])
app.include_router(email_verification.router, prefix="/api/email-verification", tags=["Email Verification"])
app.include_router(embeds.router, tags=["Embeds"])
app.include_router(functions.router, prefix="/api/functions", tags=["Functions"])
app.include_router(voximplant_settings.router, prefix="/api/users", tags=["Voximplant Settings"])
app.include_router(telephony_hosted.router, prefix="/api/telephony", tags=["Telephony Verification"])  # 🆕 физлица
app.include_router(telephony.router, prefix="/api/telephony", tags=["Telephony"])
app.include_router(test_numbers.router, tags=["Test Numbers"])  # 🆕 prefix /api/telephony/test-numbers встроен
app.include_router(llm_streaming.router, tags=["LLM Streaming"])  # endpoints have /api/llm/ prefix built-in
app.include_router(agent.router, prefix="/api/agent", tags=["Agent"])  # ✅ v5.0: Voicyfy Agent
app.include_router(agent_telegram.router, prefix="/api/agent/telegram", tags=["Agent Telegram"])  # ✅ v2.2
app.include_router(agent_telegram_account.router, prefix="/api/agent/telegram-account", tags=["Agent Telegram Account"])  # ✅ Личный TG-аккаунт агента
app.include_router(agent_max_account.router, prefix="/api/agent/max-account", tags=["Agent MAX Account"])  # ✅ Личный MAX-аккаунт агента (PyMax)
app.include_router(agent_files.router, prefix="/api/agent-files", tags=["Agent Files"])  # 🆕 Файлы агента по ссылке с токеном
app.include_router(credits.router, tags=["Credits"])  # ✅ Кредиты оркестратора (prefix /api/credits встроен)
app.include_router(wallet.router, tags=["Wallet"])  # ✅ v6.0: единый кошелёк + тарифы (prefix /api/wallet встроен)
app.include_router(seo.router, tags=["SEO"])  # ✅ robots.txt, sitemap.xml, llms.txt для поисковиков и ИИ-краулеров

# ============================================================================
# STATIC FILES
# ============================================================================

def ensure_static_directories():
    """Ensure static directories exist"""
    try:
        static_dir = os.path.join(os.getcwd(), "backend/static")
        if not os.path.exists(static_dir):
            os.makedirs(static_dir, exist_ok=True)
            logger.info(f"Created static directory at {static_dir}")

        js_dir = os.path.join(static_dir, "js")
        if not os.path.exists(js_dir):
            os.makedirs(js_dir, exist_ok=True)
            logger.info(f"Created js directory at {js_dir}")
        
        return static_dir, js_dir
    except Exception as e:
        logger.error(f"Error creating static directories: {e}")
        # Fallback to current directory
        return os.getcwd(), os.getcwd()

static_dir, js_dir = ensure_static_directories()

# Redirect old voice_llm_interface.html to new directory-based interface
@app.get("/static/voice_llm_interface.html")
async def voice_interface_redirect(request: Request):
    """Redirect old single-file URL to new directory-based interface."""
    query_string = str(request.query_params)
    url = "/static/voice_llm_interface/index.html"
    if query_string:
        url += "?" + query_string
    return RedirectResponse(url=url)

# ✅ v6.0: Единая страница «Голосовые ассистенты» заменила страницы провайдеров.
# Старые URL (закладки клиентов) редиректим на новую страницу; сами файлы
# остаются в репозитории для обратной совместимости и быстрого отката.
LEGACY_PROVIDER_PAGES = {
    "agents.html": "openai",
    "gemini-agents.html": "gemini",
    "cartesia-agents.html": "cartesia",
    "yandex-agents.html": "yandex",
    "cascade.html": "cascade",
    "fish-agents.html": "fish",
    "grok-agents.html": None,
    "elevenlabs-agents.html": None,
    "knowledge-base.html": None,
    "translate.html": None,
}

def _make_legacy_redirect(page: str, provider):
    async def _legacy_redirect(request: Request):
        url = "/static/voice-assistants.html"
        params = dict(request.query_params)
        if provider:
            params.setdefault("model", provider)
        if page == "knowledge-base.html":
            params.setdefault("tab", "knowledge")
        if params:
            url += "?" + "&".join(f"{k}={v}" for k, v in params.items())
        return RedirectResponse(url=url, status_code=302)
    return _legacy_redirect


for _legacy_page, _provider in LEGACY_PROVIDER_PAGES.items():
    app.add_api_route(f"/static/{_legacy_page}", _make_legacy_redirect(_legacy_page, _provider),
                      methods=["GET"], include_in_schema=False)

# Монтируем статику
try:
    app.mount("/static", StaticFiles(directory=static_dir, html=True), name="static")
    app.mount("/js", StaticFiles(directory=js_dir), name="js")
except Exception as e:
    logger.error(f"Error mounting static files: {e}")

# ============================================================================
# DATABASE INITIALIZATION FUNCTIONS
# ============================================================================

def run_migrations():
    """Run database migrations"""
    try:
        # Проверяем существование alembic.ini
        alembic_ini_path = "alembic.ini"
        if not os.path.exists(alembic_ini_path):
            logger.warning(f"alembic.ini not found at {alembic_ini_path}")
            return
            
        alembic_cfg = AlembicConfig(alembic_ini_path)
        alembic_command.upgrade(alembic_cfg, "head")
        logger.info("✅ Database migrations applied successfully")
    except Exception as e:
        logger.error(f"❌ Error applying migrations: {str(e)}")
        # В продакшене не останавливаем приложение из-за ошибок миграции
        if not settings.PRODUCTION:
            raise


def create_elevenlabs_tables():
    """
    Create ElevenLabs tables and automatically add missing columns
    """
    try:
        from backend.models.elevenlabs import ElevenLabsAgent, ElevenLabsConversation
        from backend.models.base import Base
        from sqlalchemy import text, inspect
        
        logger.info("🔄 Creating ElevenLabs tables and checking missing columns...")
        
        # Создаем таблицы ElevenLabs
        Base.metadata.create_all(engine)
        
        # Автоматическая проверка и создание недостающих колонок
        inspector = inspect(engine)
        
        # Список колонок которые должны быть в таблице users
        required_columns = {
            'elevenlabs_api_key': 'VARCHAR NULL',
            # ✅ НОВОЕ v4.0: Webhook настройки для уведомлений о завершённых диалогах
            'webhook_url': 'VARCHAR(500) NULL',
            'webhook_enabled': 'BOOLEAN NOT NULL DEFAULT FALSE',
        }
        
        # Проверяем таблицу users
        try:
            if inspector.has_table('users'):
                columns = inspector.get_columns('users')
                existing_columns = {col['name']: col for col in columns}
                
                logger.info(f"📋 Found {len(existing_columns)} columns in users table")
                
                # Проверяем каждую требуемую колонку
                for column_name, column_definition in required_columns.items():
                    if column_name not in existing_columns:
                        logger.info(f"➕ Adding missing column: {column_name}")
                        
                        try:
                            with engine.connect() as conn:
                                trans = conn.begin()
                                try:
                                    conn.execute(text(f"ALTER TABLE users ADD COLUMN {column_name} {column_definition}"))
                                    trans.commit()
                                    logger.info(f"✅ Successfully added column: {column_name}")
                                except Exception as e:
                                    trans.rollback()
                                    if "already exists" not in str(e).lower():
                                        logger.error(f"❌ Failed to add column {column_name}: {str(e)}")
                                    
                        except Exception as conn_error:
                            logger.error(f"❌ Connection error adding column {column_name}: {str(conn_error)}")
                    else:
                        logger.info(f"✅ Column {column_name} already exists")
                        
            else:
                logger.warning("⚠️ Table 'users' not found, skipping column checks")
                
        except Exception as table_error:
            logger.error(f"❌ Error checking users table: {str(table_error)}")
        
        # Проверяем другие возможные недостающие таблицы
        required_tables = {
            'elevenlabs_agents': ElevenLabsAgent,
            'elevenlabs_conversations': ElevenLabsConversation,
        }
        
        for table_name, model_class in required_tables.items():
            if not inspector.has_table(table_name):
                logger.info(f"➕ Creating missing table: {table_name}")
                try:
                    model_class.__table__.create(engine)
                    logger.info(f"✅ Successfully created table: {table_name}")
                except Exception as e:
                    logger.error(f"❌ Failed to create table {table_name}: {str(e)}")
            else:
                logger.info(f"✅ Table {table_name} already exists")
        
        logger.info("✅ ElevenLabs tables and columns setup completed")
        
    except Exception as e:
        logger.error(f"❌ Error creating ElevenLabs tables: {str(e)}")
        if not settings.PRODUCTION:
            raise


def create_gemini_tables():
    """
    Create Gemini assistant tables and check missing columns
    """
    try:
        from backend.models.gemini_assistant import GeminiAssistantConfig, GeminiConversation
        from backend.models.base import Base
        from sqlalchemy import text, inspect
        
        logger.info("🤖 Creating Gemini tables and checking missing columns...")
        
        # Создаем таблицы Gemini
        Base.metadata.create_all(engine)
        
        inspector = inspect(engine)
        
        # Проверяем таблицу users для gemini_api_key
        try:
            if inspector.has_table('users'):
                columns = inspector.get_columns('users')
                existing_columns = {col['name']: col for col in columns}
                
                if 'gemini_api_key' not in existing_columns:
                    logger.info("➕ Adding gemini_api_key column to users table...")
                    
                    try:
                        with engine.connect() as conn:
                            trans = conn.begin()
                            try:
                                conn.execute(text("ALTER TABLE users ADD COLUMN gemini_api_key VARCHAR NULL"))
                                trans.commit()
                                logger.info("✅ Successfully added gemini_api_key column")
                            except Exception as e:
                                trans.rollback()
                                if "already exists" not in str(e).lower():
                                    logger.error(f"❌ Failed to add gemini_api_key: {str(e)}")
                    except Exception as conn_error:
                        logger.error(f"❌ Connection error: {str(conn_error)}")
                else:
                    logger.info("✅ Column gemini_api_key already exists")
        except Exception as table_error:
            logger.error(f"❌ Error checking users table: {str(table_error)}")
        
        # Проверяем таблицы Gemini
        required_tables = {
            'gemini_assistant_configs': GeminiAssistantConfig,
            'gemini_conversations': GeminiConversation,
        }
        
        for table_name, model_class in required_tables.items():
            if not inspector.has_table(table_name):
                logger.info(f"➕ Creating missing table: {table_name}")
                try:
                    model_class.__table__.create(engine)
                    logger.info(f"✅ Successfully created table: {table_name}")
                except Exception as e:
                    logger.error(f"❌ Failed to create table {table_name}: {str(e)}")
            else:
                logger.info(f"✅ Table {table_name} already exists")
        
        logger.info("✅ Gemini tables and columns setup completed")
        
    except Exception as e:
        logger.error(f"❌ Error creating Gemini tables: {str(e)}")
        if not settings.PRODUCTION:
            raise


def create_grok_tables():
    """
    🆕 v3.0: Create Grok assistant tables and check missing columns
    """
    try:
        from backend.models.grok_assistant import GrokAssistantConfig, GrokConversation
        from backend.models.base import Base
        from sqlalchemy import text, inspect
        
        logger.info("🤖 Creating Grok tables and checking missing columns...")
        
        # Создаем таблицы Grok
        Base.metadata.create_all(engine)
        
        inspector = inspect(engine)
        
        # Проверяем таблицу users для grok_api_key
        try:
            if inspector.has_table('users'):
                columns = inspector.get_columns('users')
                existing_columns = {col['name']: col for col in columns}
                
                if 'grok_api_key' not in existing_columns:
                    logger.info("➕ Adding grok_api_key column to users table...")
                    
                    try:
                        with engine.connect() as conn:
                            trans = conn.begin()
                            try:
                                conn.execute(text("ALTER TABLE users ADD COLUMN grok_api_key VARCHAR NULL"))
                                trans.commit()
                                logger.info("✅ Successfully added grok_api_key column")
                            except Exception as e:
                                trans.rollback()
                                if "already exists" not in str(e).lower():
                                    logger.error(f"❌ Failed to add grok_api_key: {str(e)}")
                    except Exception as conn_error:
                        logger.error(f"❌ Connection error: {str(conn_error)}")
                else:
                    logger.info("✅ Column grok_api_key already exists")
        except Exception as table_error:
            logger.error(f"❌ Error checking users table: {str(table_error)}")
        
        # Проверяем таблицы Grok
        required_tables = {
            'grok_assistant_configs': GrokAssistantConfig,
            'grok_conversations': GrokConversation,
        }
        
        for table_name, model_class in required_tables.items():
            if not inspector.has_table(table_name):
                logger.info(f"➕ Creating missing table: {table_name}")
                try:
                    model_class.__table__.create(engine)
                    logger.info(f"✅ Successfully created table: {table_name}")
                except Exception as e:
                    logger.error(f"❌ Failed to create table {table_name}: {str(e)}")
            else:
                logger.info(f"✅ Table {table_name} already exists")
        
        logger.info("✅ Grok tables and columns setup completed")

    except Exception as e:
        logger.error(f"❌ Error creating Grok tables: {str(e)}")
        if not settings.PRODUCTION:
            raise


def create_cartesia_tables():
    """
    Create Cartesia assistant tables and check missing columns
    """
    try:
        from backend.models.cartesia_assistant import CartesiaAssistantConfig
        from backend.models.base import Base
        from sqlalchemy import text, inspect

        logger.info("🎵 Creating Cartesia tables and checking missing columns...")

        # Создаем таблицы Cartesia
        Base.metadata.create_all(engine)

        inspector = inspect(engine)

        # Проверяем таблицу users для cartesia_api_key
        try:
            if inspector.has_table('users'):
                columns = inspector.get_columns('users')
                existing_columns = {col['name']: col for col in columns}

                if 'cartesia_api_key' not in existing_columns:
                    logger.info("➕ Adding cartesia_api_key column to users table...")

                    try:
                        with engine.connect() as conn:
                            trans = conn.begin()
                            try:
                                conn.execute(text("ALTER TABLE users ADD COLUMN cartesia_api_key VARCHAR NULL"))
                                trans.commit()
                                logger.info("✅ Successfully added cartesia_api_key column")
                            except Exception as e:
                                trans.rollback()
                                if "already exists" not in str(e).lower():
                                    logger.error(f"❌ Failed to add cartesia_api_key: {str(e)}")
                    except Exception as conn_error:
                        logger.error(f"❌ Connection error: {str(conn_error)}")
                else:
                    logger.info("✅ Column cartesia_api_key already exists")
        except Exception as table_error:
            logger.error(f"❌ Error checking users table: {str(table_error)}")

        # Проверяем таблицу cartesia_assistant_configs
        if not inspector.has_table('cartesia_assistant_configs'):
            logger.info("➕ Creating missing table: cartesia_assistant_configs")
            try:
                CartesiaAssistantConfig.__table__.create(engine)
                logger.info("✅ Successfully created table: cartesia_assistant_configs")
            except Exception as e:
                logger.error(f"❌ Failed to create table cartesia_assistant_configs: {str(e)}")
        else:
            logger.info("✅ Table cartesia_assistant_configs already exists")

        logger.info("✅ Cartesia tables and columns setup completed")

    except Exception as e:
        logger.error(f"❌ Error creating Cartesia tables: {str(e)}")
        if not settings.PRODUCTION:
            raise


def create_fish_tables():
    """
    Create Fish assistant tables and check missing columns.

    Fish Audio — TTS-провайдер: диалог ведёт OpenAI Realtime в сценарии
    Voximplant, озвучка идёт через прокси /ws/fish/tts/{assistant_id}.
    """
    try:
        from backend.models.fish_assistant import FishAssistantConfig
        from backend.models.base import Base
        from sqlalchemy import text, inspect

        logger.info("🐟 Creating Fish tables and checking missing columns...")

        # Создаем таблицы Fish
        Base.metadata.create_all(engine)

        inspector = inspect(engine)

        # Проверяем таблицу users для fish_api_key
        try:
            if inspector.has_table('users'):
                columns = inspector.get_columns('users')
                existing_columns = {col['name']: col for col in columns}

                if 'fish_api_key' not in existing_columns:
                    logger.info("➕ Adding fish_api_key column to users table...")

                    try:
                        with engine.connect() as conn:
                            trans = conn.begin()
                            try:
                                conn.execute(text("ALTER TABLE users ADD COLUMN fish_api_key VARCHAR NULL"))
                                trans.commit()
                                logger.info("✅ Successfully added fish_api_key column")
                            except Exception as e:
                                trans.rollback()
                                if "already exists" not in str(e).lower():
                                    logger.error(f"❌ Failed to add fish_api_key: {str(e)}")
                    except Exception as conn_error:
                        logger.error(f"❌ Connection error: {str(conn_error)}")
                else:
                    logger.info("✅ Column fish_api_key already exists")
        except Exception as table_error:
            logger.error(f"❌ Error checking users table: {str(table_error)}")

        # Проверяем таблицы Fish
        if not inspector.has_table('fish_assistant_configs'):
            logger.info("➕ Creating missing table: fish_assistant_configs")
            try:
                FishAssistantConfig.__table__.create(engine)
                logger.info("✅ Successfully created table: fish_assistant_configs")
            except Exception as e:
                logger.error(f"❌ Failed to create table fish_assistant_configs: {str(e)}")
        else:
            logger.info("✅ Table fish_assistant_configs already exists")

        logger.info("✅ Fish tables and columns setup completed")

    except Exception as e:
        logger.error(f"❌ Error creating Fish tables: {str(e)}")
        if not settings.PRODUCTION:
            raise


def create_yandex_tables():
    """
    Create Yandex assistant tables and check missing columns
    """
    try:
        from backend.models.yandex_assistant import YandexAssistantConfig, YandexConversation
        from backend.models.base import Base
        from sqlalchemy import text, inspect

        logger.info("🟡 Creating Yandex tables and checking missing columns...")

        # Создаем таблицы Yandex
        Base.metadata.create_all(engine)

        inspector = inspect(engine)

        # Проверяем таблицу users для yandex_api_key и yandex_folder_id
        try:
            if inspector.has_table('users'):
                columns = inspector.get_columns('users')
                existing_columns = {col['name']: col for col in columns}

                for column_name, column_definition in (
                    ('yandex_api_key', 'VARCHAR NULL'),
                    ('yandex_folder_id', 'VARCHAR(100) NULL'),
                ):
                    if column_name not in existing_columns:
                        logger.info(f"➕ Adding {column_name} column to users table...")

                        try:
                            with engine.connect() as conn:
                                trans = conn.begin()
                                try:
                                    conn.execute(text(f"ALTER TABLE users ADD COLUMN {column_name} {column_definition}"))
                                    trans.commit()
                                    logger.info(f"✅ Successfully added {column_name} column")
                                except Exception as e:
                                    trans.rollback()
                                    if "already exists" not in str(e).lower():
                                        logger.error(f"❌ Failed to add {column_name}: {str(e)}")
                        except Exception as conn_error:
                            logger.error(f"❌ Connection error: {str(conn_error)}")
                    else:
                        logger.info(f"✅ Column {column_name} already exists")
        except Exception as table_error:
            logger.error(f"❌ Error checking users table: {str(table_error)}")

        # Проверяем таблицы Yandex
        required_tables = {
            'yandex_assistant_configs': YandexAssistantConfig,
            'yandex_conversations': YandexConversation,
        }

        for table_name, model_class in required_tables.items():
            if not inspector.has_table(table_name):
                logger.info(f"➕ Creating missing table: {table_name}")
                try:
                    model_class.__table__.create(engine)
                    logger.info(f"✅ Successfully created table: {table_name}")
                except Exception as e:
                    logger.error(f"❌ Failed to create table {table_name}: {str(e)}")
            else:
                logger.info(f"✅ Table {table_name} already exists")

        logger.info("✅ Yandex tables and columns setup completed")

    except Exception as e:
        logger.error(f"❌ Error creating Yandex tables: {str(e)}")
        if not settings.PRODUCTION:
            raise


def create_crm_tables():
    """
    Create CRM (Contacts) tables and check missing columns
    """
    try:
        from backend.models.contact import Contact
        from backend.models.base import Base
        from sqlalchemy import text, inspect
        
        logger.info("📇 Creating CRM tables and checking missing columns...")
        
        # Создаем таблицы CRM
        Base.metadata.create_all(engine)
        
        inspector = inspect(engine)
        
        # Проверяем таблицу contacts
        if not inspector.has_table('contacts'):
            logger.info("➕ Creating contacts table...")
            try:
                Contact.__table__.create(engine)
                logger.info("✅ Successfully created contacts table")
            except Exception as e:
                logger.error(f"❌ Failed to create contacts table: {str(e)}")
        else:
            logger.info("✅ Table contacts already exists")
        
        # Проверяем поле contact_id в таблице conversations
        try:
            if inspector.has_table('conversations'):
                columns = inspector.get_columns('conversations')
                existing_columns = {col['name']: col for col in columns}
                
                if 'contact_id' not in existing_columns:
                    logger.info("➕ Adding contact_id column to conversations table...")
                    
                    try:
                        with engine.connect() as conn:
                            trans = conn.begin()
                            try:
                                # Добавляем колонку без FK constraint
                                conn.execute(text("ALTER TABLE conversations ADD COLUMN contact_id UUID"))
                                trans.commit()
                                logger.info("✅ Successfully added contact_id column")
                                
                                # Создаем индекс
                                trans = conn.begin()
                                conn.execute(text("CREATE INDEX IF NOT EXISTS ix_conversations_contact_id ON conversations(contact_id)"))
                                trans.commit()
                                logger.info("✅ Successfully created index on contact_id")
                                
                                # Добавляем FK constraint с NOT VALID (для больших таблиц)
                                trans = conn.begin()
                                conn.execute(text("""
                                    ALTER TABLE conversations 
                                    ADD CONSTRAINT fk_conversations_contact_id 
                                    FOREIGN KEY (contact_id) REFERENCES contacts(id) ON DELETE CASCADE
                                    NOT VALID
                                """))
                                trans.commit()
                                logger.info("✅ Successfully added FK constraint on contact_id")
                                
                            except Exception as e:
                                trans.rollback()
                                if "already exists" not in str(e).lower():
                                    logger.error(f"❌ Failed to add contact_id: {str(e)}")
                    except Exception as conn_error:
                        logger.error(f"❌ Connection error: {str(conn_error)}")
                else:
                    logger.info("✅ Column contact_id already exists in conversations")
        except Exception as table_error:
            logger.error(f"❌ Error checking conversations table: {str(table_error)}")
        
        logger.info("✅ CRM tables and columns setup completed")
        
    except Exception as e:
        logger.error(f"❌ Error creating CRM tables: {str(e)}")
        if not settings.PRODUCTION:
            raise


def check_and_fix_all_missing_columns():
    """
    Comprehensive check and fix for all missing columns across all tables
    """
    try:
        from sqlalchemy import text, inspect
        
        logger.info("🔧 Comprehensive database schema check and fix...")
        
        inspector = inspect(engine)
        
        # Карта всех таблиц и их обязательных колонок
        schema_fixes = {
            'users': {
                'elevenlabs_api_key': 'VARCHAR NULL',
                'gemini_api_key': 'VARCHAR NULL',
                'grok_api_key': 'VARCHAR NULL',  # 🆕 v3.0
                'cartesia_api_key': 'VARCHAR NULL',  # 🆕 v4.0
                'openrouter_api_key': 'VARCHAR(255) NULL',  # 🆕 Cascade
                'yandex_api_key': 'VARCHAR NULL',  # 🆕 Yandex Cloud API key
                'yandex_folder_id': 'VARCHAR(100) NULL',  # 🆕 Yandex Cloud folder ID
                'fish_api_key': 'VARCHAR NULL',  # 🆕 Fish Audio TTS API key
                'email_verified': 'BOOLEAN DEFAULT FALSE NOT NULL',
                # 🆕 Система кредитов оркестратора Voicyfy Agent
                'credits_balance': 'INTEGER DEFAULT 0 NOT NULL',
                'agent_trial_used': 'BOOLEAN DEFAULT FALSE NOT NULL',
                'agent_trial_started_at': 'TIMESTAMP WITH TIME ZONE NULL',
                'agent_subscription_blocked': 'BOOLEAN DEFAULT FALSE NOT NULL',
                # 🆕 Кредиты каскад-ассистентов (LLM gpt-realtime-2.1-mini на серверном ключе)
                'cascade_credits_balance': 'INTEGER DEFAULT 0 NOT NULL',
                'cascade_trial_granted': 'BOOLEAN DEFAULT FALSE NOT NULL',
                # 🆕 v6.0: Единый рублёвый кошелёк Voicyfy (копейки)
                'wallet_balance': 'INTEGER DEFAULT 0 NOT NULL',
                'wallet_welcome_granted': 'BOOLEAN DEFAULT FALSE NOT NULL',
                # 🆕 Персональный API-ключ Voicyfy (внешние интеграции, Claude Code)
                'api_key_hash': 'VARCHAR(64) NULL',
                'api_key_prefix': 'VARCHAR(20) NULL',
                'api_key_created_at': 'TIMESTAMP WITH TIME ZONE NULL',
            },
            'conversations': {
                'caller_number': 'VARCHAR(50) NULL',
                'contact_id': 'UUID NULL',
            },
            # ✅ v6.0: владелец базы знаний (раньше — только через OpenAI-ассистента)
            'pinecone_configs': {
                'user_id': 'UUID NULL',
            },
            'grok_assistant_configs': {
                'assistant_type': "VARCHAR(20) DEFAULT 'grok' NOT NULL",
                'openrouter_model': 'VARCHAR(150) NULL',
                'tts_provider': 'VARCHAR(30) NULL',
                'tts_voice': 'VARCHAR(100) NULL',
                'tts_lang': "VARCHAR(10) DEFAULT 'ru' NOT NULL",
                'asr_lang': "VARCHAR(10) DEFAULT 'ru' NOT NULL",
                # 🆕 Пауза перед ответом каскад-агента (пресет 300/650/1000 мс)
                'silence_duration_ms': 'INTEGER DEFAULT 300 NULL',
            },
            'yandex_assistant_configs': {
                # 🆕 Пауза перед ответом Яндекс-ассистента (VAD silence_duration_ms, пресет 300/500/800 мс)
                'silence_duration_ms': 'INTEGER DEFAULT 500 NULL',
            },
            'assistant_configs': {
                # Добавьте если нужно
            },
            'tasks': {
                'caller_id': 'VARCHAR(20) NULL',
                # 🆕 Канал агентской задачи: call (звонок) / telegram (отложенное
                # сообщение с личного Telegram-аккаунта агента)
                'channel': "VARCHAR(20) DEFAULT 'call' NOT NULL",
            },
            'voximplant_phone_numbers': {
                # 🆕 Привязка номера к автономному агенту (PostCall для входящих)
                'agent_config_id': 'UUID NULL',
                # 🆕 Тестовый пул: номер админа, доступный новым пользователям на N минут
                'is_test_pool': 'BOOLEAN DEFAULT FALSE NOT NULL',
            },
            'agent_calls': {
                # 🆕 Направление звонка: outbound / inbound (для UI агента)
                'direction': "VARCHAR(20) DEFAULT 'outbound' NOT NULL",
            },
            'subscription_plans': {
                # Добавьте если нужно
            },
            # 🆕 Дискриминатор продукта для раздельного учёта кредитов
            # оркестратора ('orchestrator') и каскада ('cascade').
            'credit_transactions': {
                'product': "VARCHAR(20) DEFAULT 'orchestrator' NOT NULL",
            },
            'credit_packages': {
                'product': "VARCHAR(20) DEFAULT 'orchestrator' NOT NULL",
            },
        }
        
        for table_name, required_columns in schema_fixes.items():
            if not inspector.has_table(table_name):
                logger.warning(f"⚠️ Table {table_name} not found, skipping")
                continue
                
            logger.info(f"🔍 Checking table: {table_name}")
            
            columns = inspector.get_columns(table_name)
            existing_columns = {col['name'] for col in columns}
            
            for column_name, column_definition in required_columns.items():
                if column_name not in existing_columns:
                    logger.info(f"➕ Adding missing column {table_name}.{column_name}")
                    
                    try:
                        with engine.connect() as conn:
                            trans = conn.begin()
                            try:
                                conn.execute(text(f"ALTER TABLE {table_name} ADD COLUMN {column_name} {column_definition}"))
                                trans.commit()
                                logger.info(f"✅ Successfully added {table_name}.{column_name}")
                            except Exception as e:
                                trans.rollback()
                                if "already exists" in str(e).lower():
                                    logger.info(f"ℹ️  Column {table_name}.{column_name} already exists")
                                else:
                                    logger.error(f"❌ Failed to add {table_name}.{column_name}: {str(e)}")
                                    
                    except Exception as conn_error:
                        logger.error(f"❌ Connection error adding {table_name}.{column_name}: {str(conn_error)}")
                else:
                    logger.debug(f"✅ Column {table_name}.{column_name} exists")
        
        logger.info("✅ Comprehensive schema check completed")
        
    except Exception as e:
        logger.error(f"❌ Error in comprehensive schema check: {str(e)}")


def create_email_verification_table():
    """
    Create email_verifications table if it doesn't exist
    """
    try:
        from backend.models.email_verification import EmailVerification
        from backend.models.base import Base
        from sqlalchemy import inspect
        
        logger.info("📧 Checking email_verifications table...")
        
        inspector = inspect(engine)
        
        if not inspector.has_table('email_verifications'):
            logger.info("➕ Creating email_verifications table...")
            EmailVerification.__table__.create(engine)
            logger.info("✅ email_verifications table created successfully")
        else:
            logger.info("✅ email_verifications table already exists")
            
    except Exception as e:
        logger.error(f"❌ Error creating email_verifications table: {str(e)}")
        if not settings.PRODUCTION:
            raise


def create_embed_configs_table():
    """
    Create embed_configs table if it doesn't exist
    
    This table stores configurations for embeddable pages.
    """
    try:
        from backend.models.embed_config import EmbedConfig
        from backend.models.base import Base
        from sqlalchemy import inspect, text
        
        logger.info("🎨 Checking embed_configs table...")
        
        inspector = inspect(engine)
        
        if not inspector.has_table('embed_configs'):
            logger.info("➕ Creating embed_configs table...")
            EmbedConfig.__table__.create(engine)
            logger.info("✅ embed_configs table created successfully")
            
            # Создаем функцию генерации кодов и триггер
            logger.info("➕ Creating embed_code generator function and trigger...")
            
            try:
                with engine.connect() as conn:
                    trans = conn.begin()
                    try:
                        # Функция генерации кода
                        conn.execute(text("""
                            CREATE OR REPLACE FUNCTION generate_embed_code() 
                            RETURNS TEXT AS $$
                            DECLARE
                                new_code TEXT;
                                code_exists BOOLEAN;
                            BEGIN
                                LOOP
                                    new_code := 'w_' || substr(md5(random()::text || clock_timestamp()::text), 1, 12);
                                    SELECT EXISTS(SELECT 1 FROM embed_configs WHERE embed_code = new_code) INTO code_exists;
                                    EXIT WHEN NOT code_exists;
                                END LOOP;
                                RETURN new_code;
                            END;
                            $$ LANGUAGE plpgsql;
                        """))
                        
                        # Триггер функция
                        conn.execute(text("""
                            CREATE OR REPLACE FUNCTION set_embed_code() 
                            RETURNS TRIGGER AS $$
                            BEGIN
                                IF NEW.embed_code IS NULL OR NEW.embed_code = '' THEN
                                    NEW.embed_code := generate_embed_code();
                                END IF;
                                RETURN NEW;
                            END;
                            $$ LANGUAGE plpgsql;
                        """))
                        
                        # Триггер
                        conn.execute(text("""
                            DROP TRIGGER IF EXISTS trigger_set_embed_code ON embed_configs;
                        """))
                        
                        conn.execute(text("""
                            CREATE TRIGGER trigger_set_embed_code
                            BEFORE INSERT ON embed_configs
                            FOR EACH ROW
                            EXECUTE FUNCTION set_embed_code();
                        """))
                        
                        trans.commit()
                        logger.info("✅ Embed code generator and trigger created successfully")
                        
                    except Exception as e:
                        trans.rollback()
                        logger.error(f"❌ Failed to create generator/trigger: {str(e)}")
                        
            except Exception as conn_error:
                logger.error(f"❌ Connection error creating functions: {str(conn_error)}")
                
        else:
            logger.info("✅ embed_configs table already exists")
            
    except Exception as e:
        logger.error(f"❌ Error creating embed_configs table: {str(e)}")
        if not settings.PRODUCTION:
            raise

# ============================================================================
# APPLICATION LIFECYCLE EVENTS
# ============================================================================

def seed_credits_data():
    """
    Идемпотентно засеять данные системы кредитов: тариф `agent` и пакеты докупки.
    ТЗ предполагает ручную подготовку БД, но сидинг делает фичу самовосстанавливающейся.
    """
    try:
        from sqlalchemy import text, inspect
        logger.info("🌱 Seeding credits data (agent plan + packages)...")

        inspector = inspect(engine)
        with engine.connect() as conn:
            trans = conn.begin()
            try:
                # Тариф agent (subscription_plans уже существует)
                if inspector.has_table('subscription_plans'):
                    conn.execute(text("""
                        INSERT INTO subscription_plans (id, code, name, price, max_assistants, description, is_active)
                        VALUES (gen_random_uuid(), 'agent', 'Voicyfy Agent', 5490, 3, 'AI-оркестратор автономных звонков', TRUE)
                        ON CONFLICT (code) DO UPDATE SET
                            price = EXCLUDED.price,
                            max_assistants = EXCLUDED.max_assistants
                    """))

                # Пакеты докупки кредитов оркестратора
                if inspector.has_table('credit_packages'):
                    conn.execute(text("""
                        INSERT INTO credit_packages (id, code, product, name, credits, price_rub, sort_order, is_active) VALUES
                            (gen_random_uuid(), 'credits_mini', 'orchestrator', 'Mini', 5000, 490, 1, TRUE),
                            (gen_random_uuid(), 'credits_standard', 'orchestrator', 'Standard', 15000, 1290, 2, TRUE),
                            (gen_random_uuid(), 'credits_pro', 'orchestrator', 'Pro', 50000, 3990, 3, TRUE),
                            (gen_random_uuid(), 'credits_business', 'orchestrator', 'Business', 150000, 9990, 4, TRUE),
                            (gen_random_uuid(), 'credits_enterprise', 'orchestrator', 'Enterprise', 500000, 29990, 5, TRUE)
                        ON CONFLICT (code) DO NOTHING
                    """))

                    # 🆕 Пакеты докупки кредитов каскад-ассистентов (product='cascade').
                    # Та же единица кредита (1 кредит = $0.0001 ×2), те же цены.
                    conn.execute(text("""
                        INSERT INTO credit_packages (id, code, product, name, credits, price_rub, sort_order, is_active) VALUES
                            (gen_random_uuid(), 'cascade_mini', 'cascade', 'Mini', 5000, 490, 1, TRUE),
                            (gen_random_uuid(), 'cascade_standard', 'cascade', 'Standard', 15000, 1290, 2, TRUE),
                            (gen_random_uuid(), 'cascade_pro', 'cascade', 'Pro', 50000, 3990, 3, TRUE),
                            (gen_random_uuid(), 'cascade_business', 'cascade', 'Business', 150000, 9990, 4, TRUE),
                            (gen_random_uuid(), 'cascade_enterprise', 'cascade', 'Enterprise', 500000, 29990, 5, TRUE)
                        ON CONFLICT (code) DO NOTHING
                    """))

                trans.commit()
                logger.info("✅ Credits data seeded")
            except Exception as e:
                trans.rollback()
                logger.error(f"❌ Failed to seed credits data: {e}")
    except Exception as e:
        logger.error(f"❌ seed_credits_data error: {e}")


def backfill_cascade_trial_credits():
    """
    Разовый массовый грант тестовых кредитов каскада (1500) ВСЕМ существующим
    пользователям. Идемпотентно по флагу users.cascade_trial_granted — уже
    начисленным повторно не выдаём. Каждое начисление фиксируется в
    credit_transactions (product='cascade', type='trial_grant').

    Новые пользователи получают грант лениво при первом обращении к балансу
    каскада (CascadeCreditService.grant_trial в /cascade/credits/balance).
    """
    try:
        from sqlalchemy import text, inspect
        inspector = inspect(engine)
        if not inspector.has_table('users') or not inspector.has_table('credit_transactions'):
            return

        user_cols = {c['name'] for c in inspector.get_columns('users')}
        if 'cascade_trial_granted' not in user_cols or 'cascade_credits_balance' not in user_cols:
            logger.warning("⚠️ cascade credit columns not present yet, skip trial backfill")
            return

        with engine.connect() as conn:
            trans = conn.begin()
            try:
                pending = conn.execute(text(
                    "SELECT COUNT(*) FROM users WHERE cascade_trial_granted = FALSE"
                )).scalar() or 0
                if pending == 0:
                    trans.commit()
                    logger.info("✅ Cascade trial backfill: nothing to grant")
                    return

                # 1) Транзакции начисления (balance_after = баланс ПОСЛЕ гранта).
                conn.execute(text("""
                    INSERT INTO credit_transactions
                        (id, user_id, product, type, amount, balance_after, ref_type, notes, created_at)
                    SELECT gen_random_uuid(), id, 'cascade', 'trial_grant', 300,
                           COALESCE(cascade_credits_balance, 0) + 300, 'cascade_trial',
                           'Cascade trial grant: 300 credits (mass backfill)', now()
                    FROM users
                    WHERE cascade_trial_granted = FALSE
                """))
                # 2) Начисляем баланс и ставим флаг.
                conn.execute(text("""
                    UPDATE users
                    SET cascade_credits_balance = COALESCE(cascade_credits_balance, 0) + 300,
                        cascade_trial_granted = TRUE
                    WHERE cascade_trial_granted = FALSE
                """))
                trans.commit()
                logger.info(f"✅ Cascade trial backfill: granted 300 credits to {pending} users")
            except Exception as e:
                trans.rollback()
                logger.error(f"❌ Cascade trial backfill failed: {e}")
    except Exception as e:
        logger.error(f"❌ backfill_cascade_trial_credits error: {e}")


def ensure_cascade_credit_packages():
    """
    Гарантированно засеять пакеты докупки кредитов каскада (product='cascade').

    Вынесено из seed_credits_data в ОТДЕЛЬНУЮ транзакцию, чтобы вставка cascade-
    пакетов не откатывалась из-за ошибки в неродственных statements общего сидинга.
    Идемпотентно (ON CONFLICT DO NOTHING). Логирует итоговое число cascade-пакетов.
    """
    try:
        from sqlalchemy import text, inspect
        inspector = inspect(engine)
        if not inspector.has_table('credit_packages'):
            logger.warning("⚠️ credit_packages table missing, skip cascade packages seed")
            return

        # Защитно гарантируем колонку product (на случай если schema-fix не отработал).
        cols = {c['name'] for c in inspector.get_columns('credit_packages')}
        with engine.connect() as conn:
            if 'product' not in cols:
                trans = conn.begin()
                try:
                    conn.execute(text(
                        "ALTER TABLE credit_packages ADD COLUMN product VARCHAR(20) "
                        "DEFAULT 'orchestrator' NOT NULL"
                    ))
                    trans.commit()
                    logger.info("➕ Added credit_packages.product column")
                except Exception as e:
                    trans.rollback()
                    logger.info(f"ℹ️ credit_packages.product add skipped: {e}")

            trans = conn.begin()
            try:
                conn.execute(text("""
                    INSERT INTO credit_packages (id, code, product, name, credits, price_rub, sort_order, is_active) VALUES
                        (gen_random_uuid(), 'cascade_mini', 'cascade', 'Mini', 5000, 490, 1, TRUE),
                        (gen_random_uuid(), 'cascade_standard', 'cascade', 'Standard', 15000, 1290, 2, TRUE),
                        (gen_random_uuid(), 'cascade_pro', 'cascade', 'Pro', 50000, 3990, 3, TRUE),
                        (gen_random_uuid(), 'cascade_business', 'cascade', 'Business', 150000, 9990, 4, TRUE),
                        (gen_random_uuid(), 'cascade_enterprise', 'cascade', 'Enterprise', 500000, 29990, 5, TRUE)
                    ON CONFLICT (code) DO NOTHING
                """))
                trans.commit()
                cnt = conn.execute(text(
                    "SELECT COUNT(*) FROM credit_packages WHERE product = 'cascade' AND is_active = TRUE"
                )).scalar() or 0
                logger.info(f"✅ Cascade packages ensured (active cascade packages: {cnt})")
            except Exception as e:
                trans.rollback()
                logger.error(f"❌ Failed to ensure cascade packages: {e}")
    except Exception as e:
        logger.error(f"❌ ensure_cascade_credit_packages error: {e}")


def normalize_agent_contact_stages():
    """
    Разовая нормализация стадий воронки агентских контактов.

    Статус "calling" больше не является стадией контакта (факт «идёт звонок»
    хранится в AgentCall/Task). Старые записи, застрявшие в "calling" из-за
    прежней логики, переводим в "active" ("В работе"), чтобы они корректно
    отображались в канбане воронки.
    """
    try:
        from sqlalchemy import text, inspect

        inspector = inspect(engine)
        if not inspector.has_table('agent_contacts'):
            return

        with engine.connect() as conn:
            trans = conn.begin()
            try:
                result = conn.execute(text(
                    "UPDATE agent_contacts SET status = 'active' WHERE status = 'calling'"
                ))
                trans.commit()
                if result.rowcount:
                    logger.info(f"✅ Normalized {result.rowcount} agent contacts: calling → active")
            except Exception as e:
                trans.rollback()
                logger.error(f"❌ Failed to normalize agent contact stages: {e}")
    except Exception as e:
        logger.error(f"❌ normalize_agent_contact_stages error: {e}")


def ensure_agent_voice_instructions_column():
    """
    Идемпотентно добавляет колонку voice_additional_instructions в agent_configs.

    Дублирует alembic-миграцию add_voice_instructions на случай, если миграции
    не применились (в продакшене ошибки alembic проглатываются).
    """
    try:
        from sqlalchemy import text, inspect

        inspector = inspect(engine)
        if not inspector.has_table('agent_configs'):
            return

        existing = {c['name'] for c in inspector.get_columns('agent_configs')}
        if 'voice_additional_instructions' in existing:
            return

        with engine.connect() as conn:
            trans = conn.begin()
            try:
                conn.execute(text(
                    "ALTER TABLE agent_configs "
                    "ADD COLUMN IF NOT EXISTS voice_additional_instructions TEXT"
                ))
                trans.commit()
                logger.info("✅ Added column agent_configs.voice_additional_instructions")
            except Exception as e:
                trans.rollback()
                logger.error(f"❌ Failed to add voice_additional_instructions column: {e}")
    except Exception as e:
        logger.error(f"❌ ensure_agent_voice_instructions_column error: {e}")


def ensure_agent_cascade_voice_columns():
    """
    Идемпотентно добавляет FK-колонки каскад-голоса:
      • agent_configs.cascade_assistant_id  → grok_assistant_configs
      • tasks.cascade_assistant_id          → grok_assistant_configs
    Позволяет автономному агенту использовать каскад как голосовой провайдер.
    """
    try:
        from sqlalchemy import text, inspect
        inspector = inspect(engine)
        stmts = []
        if inspector.has_table('agent_configs'):
            cols = {c['name'] for c in inspector.get_columns('agent_configs')}
            if 'cascade_assistant_id' not in cols:
                stmts.append(
                    "ALTER TABLE agent_configs ADD COLUMN IF NOT EXISTS "
                    "cascade_assistant_id UUID REFERENCES grok_assistant_configs(id) ON DELETE SET NULL"
                )
        if inspector.has_table('tasks'):
            cols = {c['name'] for c in inspector.get_columns('tasks')}
            if 'cascade_assistant_id' not in cols:
                stmts.append(
                    "ALTER TABLE tasks ADD COLUMN IF NOT EXISTS "
                    "cascade_assistant_id UUID REFERENCES grok_assistant_configs(id)"
                )
        if not stmts:
            return
        with engine.connect() as conn:
            trans = conn.begin()
            try:
                for s in stmts:
                    conn.execute(text(s))
                trans.commit()
                logger.info(f"✅ Added cascade voice FK columns ({len(stmts)})")
            except Exception as e:
                trans.rollback()
                logger.error(f"❌ Failed to add cascade voice FK columns: {e}")
    except Exception as e:
        logger.error(f"❌ ensure_agent_cascade_voice_columns error: {e}")


def ensure_agent_fish_voice_columns():
    """
    Идемпотентно добавляет FK-колонки fish-голоса:
      • agent_configs.fish_assistant_id  → fish_assistant_configs
      • tasks.fish_assistant_id          → fish_assistant_configs
    Позволяет агенту обзвона использовать Fish Audio как голосовой провайдер.
    """
    try:
        from sqlalchemy import text, inspect
        inspector = inspect(engine)
        if not inspector.has_table('fish_assistant_configs'):
            return
        stmts = []
        if inspector.has_table('agent_configs'):
            cols = {c['name'] for c in inspector.get_columns('agent_configs')}
            if 'fish_assistant_id' not in cols:
                stmts.append(
                    "ALTER TABLE agent_configs ADD COLUMN IF NOT EXISTS "
                    "fish_assistant_id UUID REFERENCES fish_assistant_configs(id) ON DELETE SET NULL"
                )
        if inspector.has_table('tasks'):
            cols = {c['name'] for c in inspector.get_columns('tasks')}
            if 'fish_assistant_id' not in cols:
                stmts.append(
                    "ALTER TABLE tasks ADD COLUMN IF NOT EXISTS "
                    "fish_assistant_id UUID REFERENCES fish_assistant_configs(id) ON DELETE SET NULL"
                )
        if not stmts:
            return
        with engine.connect() as conn:
            trans = conn.begin()
            try:
                for s in stmts:
                    conn.execute(text(s))
                trans.commit()
                logger.info(f"✅ Added fish voice FK columns ({len(stmts)})")
            except Exception as e:
                trans.rollback()
                logger.error(f"❌ Failed to add fish voice FK columns: {e}")
    except Exception as e:
        logger.error(f"❌ ensure_agent_fish_voice_columns error: {e}")


def ensure_task_assistant_fk_on_delete():
    """
    Идемпотентно переводит FK `tasks.*_assistant_id` на ON DELETE SET NULL.

    Колонки создавались без ON DELETE, то есть с дефолтным NO ACTION: пока на
    ассистента ссылается хоть одна задача, удалить его нельзя. Из-за этого
    удаление агента падало с ForeignKeyViolation, если у задачи ранее удалили
    контакт (agent_contact_id → NULL) и её переставали находить по контактам.

    Задача без ассистента безвредна: планировщик пропускает такие задачи, а
    удаление агента чистит их явно (см. api/agent.py::delete_agent).
    """
    assistant_columns = {
        "assistant_id", "gemini_assistant_id", "cartesia_assistant_id",
        "yandex_assistant_id", "cascade_assistant_id", "fish_assistant_id",
    }
    try:
        from sqlalchemy import text, inspect
        inspector = inspect(engine)
        if not inspector.has_table('tasks'):
            return

        fixed = 0
        with engine.connect() as conn:
            # Имена constraint'ов читаем из БД, а не угадываем: часть колонок
            # добавлялась разными механизмами и могла получить своё имя.
            for fk in inspector.get_foreign_keys('tasks'):
                columns = fk.get('constrained_columns') or []
                name = fk.get('name')
                target_table = fk.get('referred_table')
                if len(columns) != 1 or columns[0] not in assistant_columns:
                    continue
                if not name or not target_table:
                    continue
                if (fk.get('options') or {}).get('ondelete', '').upper() == 'SET NULL':
                    continue  # уже починен — не берём лишний раз ACCESS EXCLUSIVE

                column = columns[0]
                # DROP и ADD в одной транзакции: если ADD не пройдёт
                # (например, есть висячая ссылка), старый constraint вернётся.
                trans = conn.begin()
                try:
                    conn.execute(text(f'ALTER TABLE tasks DROP CONSTRAINT "{name}"'))
                    conn.execute(text(
                        f'ALTER TABLE tasks ADD CONSTRAINT "{name}" '
                        f'FOREIGN KEY ({column}) REFERENCES {target_table}(id) '
                        f'ON DELETE SET NULL'
                    ))
                    trans.commit()
                    fixed += 1
                except Exception as e:
                    trans.rollback()
                    logger.error(f"❌ Failed to fix FK {name} on tasks.{column}: {e}")

        if fixed:
            logger.info(f"✅ tasks assistant FKs switched to ON DELETE SET NULL ({fixed})")
    except Exception as e:
        logger.error(f"❌ ensure_task_assistant_fk_on_delete error: {e}")


def ensure_pinecone_user_owned():
    """
    Идемпотентно доводит `pinecone_configs` до модели v6.0, где база знаний
    принадлежит пользователю, а не ассистенту.

    1. Снимает NOT NULL с `assistant_id`. Таблица создавалась, когда БЗ жёстко
       висела на OpenAI-ассистенте; с v6.0 бэкенд вставляет строку с
       assistant_id=NULL и user_id=<владелец> (api/knowledge_base.py), и на
       старой базе это падало с NotNullViolation — создать БЗ было нельзя.
       check_and_fix_all_missing_columns() умеет только ДОБАВЛЯТЬ колонки,
       поэтому ограничение снимаем здесь.

    2. Переводит FK `assistant_id` на ON DELETE SET NULL. Со CASCADE удаление
       старого OpenAI-ассистента уносило с собой и базу знаний, хотя она уже
       принадлежит пользователю и могла быть подключена к другим ассистентам
       строкой «Pinecone namespace: <ns>» в промпте.
    """
    try:
        from sqlalchemy import text, inspect
        inspector = inspect(engine)
        if not inspector.has_table('pinecone_configs'):
            return

        # ── 1. NOT NULL ──────────────────────────────────────────────────
        column = next(
            (c for c in inspector.get_columns('pinecone_configs')
             if c['name'] == 'assistant_id'),
            None,
        )
        if column is not None and not column.get('nullable', True):
            with engine.connect() as conn:
                conn.execute(text(
                    'ALTER TABLE pinecone_configs '
                    'ALTER COLUMN assistant_id DROP NOT NULL'
                ))
                conn.commit()
            logger.info("✅ pinecone_configs.assistant_id is nullable now")

        # ── 2. ON DELETE SET NULL ────────────────────────────────────────
        # Имя constraint'а читаем из БД, а не угадываем: таблица создавалась
        # разными механизмами и могла получить своё.
        for fk in inspector.get_foreign_keys('pinecone_configs'):
            if (fk.get('constrained_columns') or []) != ['assistant_id']:
                continue
            name, target = fk.get('name'), fk.get('referred_table')
            if not name or not target:
                continue
            if (fk.get('options') or {}).get('ondelete', '').upper() == 'SET NULL':
                break  # уже починен — не берём лишний раз ACCESS EXCLUSIVE

            # DROP и ADD в одной транзакции: если ADD не пройдёт, вернётся старый.
            with engine.connect() as conn:
                trans = conn.begin()
                try:
                    conn.execute(text(f'ALTER TABLE pinecone_configs DROP CONSTRAINT "{name}"'))
                    conn.execute(text(
                        f'ALTER TABLE pinecone_configs ADD CONSTRAINT "{name}" '
                        f'FOREIGN KEY (assistant_id) REFERENCES {target}(id) '
                        f'ON DELETE SET NULL'
                    ))
                    trans.commit()
                    logger.info(
                        "✅ pinecone_configs.assistant_id FK switched to ON DELETE SET NULL"
                    )
                except Exception as e:
                    trans.rollback()
                    logger.error(f"❌ Failed to fix FK {name} on pinecone_configs: {e}")
            break
    except Exception as e:
        logger.error(f"❌ ensure_pinecone_user_owned error: {e}")


def ensure_agent_knowledge_base_columns():
    """
    Идемпотентно добавляет колонки базы знаний (Pinecone) в agent_configs.

    Дублирует alembic-миграцию add_agent_knowledge_base на случай, если миграции
    не применились (в продакшене ошибки alembic проглатываются).
    """
    try:
        from sqlalchemy import text, inspect

        inspector = inspect(engine)
        if not inspector.has_table('agent_configs'):
            return

        existing = {c['name'] for c in inspector.get_columns('agent_configs')}
        statements = [
            ("kb_namespace", "ALTER TABLE agent_configs ADD COLUMN IF NOT EXISTS kb_namespace VARCHAR(64)"),
            ("kb_char_count", "ALTER TABLE agent_configs ADD COLUMN IF NOT EXISTS kb_char_count INTEGER NOT NULL DEFAULT 0"),
            ("kb_content", "ALTER TABLE agent_configs ADD COLUMN IF NOT EXISTS kb_content TEXT"),
            ("kb_name", "ALTER TABLE agent_configs ADD COLUMN IF NOT EXISTS kb_name VARCHAR(100)"),
            ("kb_updated_at", "ALTER TABLE agent_configs ADD COLUMN IF NOT EXISTS kb_updated_at TIMESTAMP"),
        ]
        missing = [(col, sql) for col, sql in statements if col not in existing]
        if not missing:
            return

        with engine.connect() as conn:
            trans = conn.begin()
            try:
                for _col, sql in missing:
                    conn.execute(text(sql))
                trans.commit()
                logger.info(f"✅ Added agent_configs knowledge base columns: {[c for c, _ in missing]}")
            except Exception as e:
                trans.rollback()
                logger.error(f"❌ Failed to add knowledge base columns: {e}")
    except Exception as e:
        logger.error(f"❌ ensure_agent_knowledge_base_columns error: {e}")


def ensure_individual_verification_access_column():
    """
    users.individual_verification_allowed — админ выдал пользователю доступ к
    верификации физлица в обход INDIVIDUAL_VERIFICATION_DISABLED. Идемпотентно.
    """
    try:
        from sqlalchemy import text
        with engine.begin() as conn:
            conn.execute(text(
                "ALTER TABLE users ADD COLUMN IF NOT EXISTS "
                "individual_verification_allowed BOOLEAN NOT NULL DEFAULT FALSE"
            ))
        logger.info("✅ users.individual_verification_allowed ensured")
    except Exception as e:
        logger.error(f"❌ ensure_individual_verification_access_column failed: {e}")


def ensure_onboarding_columns():
    """
    Идемпотентно добавляет колонки обязательного онбординга:
      users.onboarding_completed_at     — когда сделан первый тестовый звонок;
      test_number_leases.is_onboarding  — аренда онбординга (попытку не тратит).

    При ПЕРВОМ добавлении колонки всем существующим пользователям ставится
    «пройдено» — сценарий обязателен только для новых регистраций.
    Дублирует alembic-миграцию add_user_onboarding.
    """
    try:
        from sqlalchemy import text, inspect

        inspector = inspect(engine)
        with engine.connect() as conn:
            trans = conn.begin()
            try:
                if inspector.has_table('users'):
                    cols = {c['name'] for c in inspector.get_columns('users')}
                    if 'onboarding_completed_at' not in cols:
                        conn.execute(text(
                            "ALTER TABLE users ADD COLUMN IF NOT EXISTS "
                            "onboarding_completed_at TIMESTAMPTZ NULL"
                        ))
                        conn.execute(text(
                            "UPDATE users SET onboarding_completed_at = NOW() "
                            "WHERE onboarding_completed_at IS NULL"
                        ))
                        logger.info("✅ Added users.onboarding_completed_at (existing users marked done)")
                if inspector.has_table('test_number_leases'):
                    cols = {c['name'] for c in inspector.get_columns('test_number_leases')}
                    if 'is_onboarding' not in cols:
                        conn.execute(text(
                            "ALTER TABLE test_number_leases ADD COLUMN IF NOT EXISTS "
                            "is_onboarding BOOLEAN NOT NULL DEFAULT FALSE"
                        ))
                        logger.info("✅ Added test_number_leases.is_onboarding")
                trans.commit()
            except Exception as e:
                trans.rollback()
                logger.error(f"❌ Failed to add onboarding columns: {e}")
    except Exception as e:
        logger.error(f"❌ ensure_onboarding_columns error: {e}")


def ensure_user_pd_consent_columns():
    """
    Идемпотентно добавляет колонки отдельного согласия на обработку ПДн в users.

    Дублирует alembic-миграцию add_user_pd_consent. Пишутся при регистрации
    (backend/api/auth.py, _record_pd_consent).
    """
    try:
        from sqlalchemy import text, inspect

        inspector = inspect(engine)
        if not inspector.has_table('users'):
            return
        existing = {c['name'] for c in inspector.get_columns('users')}
        columns = {
            'pd_consent_at': 'TIMESTAMPTZ',
            'pd_consent_version': 'VARCHAR(20)',
            'pd_consent_ip': 'VARCHAR(64)',
        }
        missing = {k: v for k, v in columns.items() if k not in existing}
        if not missing:
            return
        with engine.connect() as conn:
            trans = conn.begin()
            try:
                for name, ddl in missing.items():
                    conn.execute(text(f"ALTER TABLE users ADD COLUMN IF NOT EXISTS {name} {ddl}"))
                trans.commit()
                logger.info(f"✅ Added users PD consent columns: {', '.join(missing)}")
            except Exception as e:
                trans.rollback()
                logger.error(f"❌ Failed to add users PD consent columns: {e}")
    except Exception as e:
        logger.error(f"❌ ensure_user_pd_consent_columns error: {e}")


def ensure_agent_telegram_owner_ids_column():
    """
    Идемпотентно добавляет agent_configs.telegram_owner_ids (JSONB): Telegram ID
    владельцев бота агента — их команды выполняются полностью, остальным отвечает
    гостевой режим. Дублирует миграцию add_agent_telegram_owner_ids.
    """
    try:
        from sqlalchemy import text, inspect

        inspector = inspect(engine)
        if not inspector.has_table('agent_configs'):
            return
        existing = {c['name'] for c in inspector.get_columns('agent_configs')}
        if 'telegram_owner_ids' in existing:
            return
        with engine.connect() as conn:
            trans = conn.begin()
            try:
                conn.execute(text(
                    "ALTER TABLE agent_configs ADD COLUMN IF NOT EXISTS "
                    "telegram_owner_ids JSONB NOT NULL DEFAULT '[]'::jsonb"
                ))
                trans.commit()
                logger.info("✅ Added column agent_configs.telegram_owner_ids")
            except Exception as e:
                trans.rollback()
                logger.error(f"❌ Failed to add agent_configs.telegram_owner_ids: {e}")
    except Exception as e:
        logger.error(f"❌ ensure_agent_telegram_owner_ids_column error: {e}")


def ensure_agent_memory_column():
    """
    Идемпотентно добавляет колонку памяти агента (agent_configs.memory JSONB).

    Дублирует alembic-миграцию add_agent_memory на случай, если миграции не
    применились. Память самого агента — backend/services/agent_memory.py.
    """
    try:
        from sqlalchemy import text, inspect

        inspector = inspect(engine)
        if not inspector.has_table('agent_configs'):
            return
        existing = {c['name'] for c in inspector.get_columns('agent_configs')}
        if 'memory' in existing:
            return
        with engine.connect() as conn:
            trans = conn.begin()
            try:
                conn.execute(text(
                    "ALTER TABLE agent_configs ADD COLUMN IF NOT EXISTS "
                    "memory JSONB NOT NULL DEFAULT '{}'::jsonb"
                ))
                trans.commit()
                logger.info("✅ Added column agent_configs.memory")
            except Exception as e:
                trans.rollback()
                logger.error(f"❌ Failed to add agent_configs.memory: {e}")
    except Exception as e:
        logger.error(f"❌ ensure_agent_memory_column error: {e}")


def ensure_agent_call_record_url_column():
    """
    Идемпотентно добавляет agent_calls.record_url (ссылка на запись звонка агента).

    Дублирует alembic-миграцию add_agent_call_record_url.
    """
    try:
        from sqlalchemy import text, inspect

        inspector = inspect(engine)
        if not inspector.has_table('agent_calls'):
            return
        existing = {c['name'] for c in inspector.get_columns('agent_calls')}
        if 'record_url' in existing:
            return
        with engine.connect() as conn:
            trans = conn.begin()
            try:
                conn.execute(text(
                    "ALTER TABLE agent_calls ADD COLUMN IF NOT EXISTS record_url TEXT"
                ))
                trans.commit()
                logger.info("✅ Added column agent_calls.record_url")
            except Exception as e:
                trans.rollback()
                logger.error(f"❌ Failed to add agent_calls.record_url: {e}")
    except Exception as e:
        logger.error(f"❌ ensure_agent_call_record_url_column error: {e}")


def ensure_agent_public_access_columns():
    """
    Идемпотентно добавляет колонки публичного HTTP-канала в agent_configs.

    public_api_key — секретный ключ приёма заявок «сервер-к-серверу»,
    public_enabled — флаг включения канала.
    """
    try:
        from sqlalchemy import text, inspect

        inspector = inspect(engine)
        if not inspector.has_table('agent_configs'):
            return

        existing = {c['name'] for c in inspector.get_columns('agent_configs')}
        statements = [
            ("public_api_key", "ALTER TABLE agent_configs ADD COLUMN IF NOT EXISTS public_api_key VARCHAR(64)"),
            ("public_enabled", "ALTER TABLE agent_configs ADD COLUMN IF NOT EXISTS public_enabled BOOLEAN NOT NULL DEFAULT FALSE"),
        ]
        missing = [(col, sql) for col, sql in statements if col not in existing]
        # Уникальный индекс на ключ (после создания колонки)
        index_sql = (
            "CREATE UNIQUE INDEX IF NOT EXISTS ix_agent_configs_public_api_key "
            "ON agent_configs (public_api_key)"
        )

        with engine.connect() as conn:
            trans = conn.begin()
            try:
                for _col, sql in missing:
                    conn.execute(text(sql))
                conn.execute(text(index_sql))
                trans.commit()
                if missing:
                    logger.info(f"✅ Added agent_configs public access columns: {[c for c, _ in missing]}")
            except Exception as e:
                trans.rollback()
                logger.error(f"❌ Failed to add public access columns: {e}")
    except Exception as e:
        logger.error(f"❌ ensure_agent_public_access_columns error: {e}")


def ensure_agent_webhook_columns():
    """
    Идемпотентно добавляет колонку вебхука оркестратора в agent_configs.

    webhook_url — URL, на который оркестратор (чат / PostCall) шлёт событие
    через tool send_webhook. Миграции не используем — добавляем при старте.
    """
    try:
        from sqlalchemy import text, inspect

        inspector = inspect(engine)
        if not inspector.has_table('agent_configs'):
            return

        existing = {c['name'] for c in inspector.get_columns('agent_configs')}
        if 'webhook_url' in existing:
            return

        with engine.connect() as conn:
            trans = conn.begin()
            try:
                conn.execute(text(
                    "ALTER TABLE agent_configs "
                    "ADD COLUMN IF NOT EXISTS webhook_url VARCHAR(500)"
                ))
                trans.commit()
                logger.info("✅ Added column agent_configs.webhook_url")
            except Exception as e:
                trans.rollback()
                logger.error(f"❌ Failed to add webhook_url column: {e}")
    except Exception as e:
        logger.error(f"❌ ensure_agent_webhook_columns error: {e}")


def ensure_agent_inbound_first_phrase_column():
    """
    Идемпотентно добавляет колонку inbound_first_phrase в agent_configs.

    inbound_first_phrase — первая фраза голосового агента при входящем звонке
    (с опциональной переменной {name}). Миграции не используем — добавляем
    при старте.
    """
    try:
        from sqlalchemy import text, inspect

        inspector = inspect(engine)
        if not inspector.has_table('agent_configs'):
            return

        existing = {c['name'] for c in inspector.get_columns('agent_configs')}
        if 'inbound_first_phrase' in existing:
            return

        with engine.connect() as conn:
            trans = conn.begin()
            try:
                conn.execute(text(
                    "ALTER TABLE agent_configs "
                    "ADD COLUMN IF NOT EXISTS inbound_first_phrase TEXT"
                ))
                trans.commit()
                logger.info("✅ Added column agent_configs.inbound_first_phrase")
            except Exception as e:
                trans.rollback()
                logger.error(f"❌ Failed to add inbound_first_phrase column: {e}")
    except Exception as e:
        logger.error(f"❌ ensure_agent_inbound_first_phrase_column error: {e}")


def ensure_agent_task_review_column():
    """Активные агенты получают границу проверки при следующем включении."""
    from sqlalchemy import inspect, text

    inspector = inspect(engine)
    if not inspector.has_table("agent_configs"):
        return
    if "tasks_activated_at" not in {c["name"] for c in inspector.get_columns("agent_configs")}:
        with engine.begin() as conn:
            conn.execute(text(
                "ALTER TABLE agent_configs ADD COLUMN IF NOT EXISTS tasks_activated_at TIMESTAMPTZ"
            ))


def ensure_agent_orchestrator_model_migration():
    """
    Переводит агентов с устаревших слагов моделей на актуальные.

    Слаг google/gemini-3.1-pro на OpenRouter не существует (там только
    -preview), поэтому агент с ним падал при первом же вызове оркестратора,
    а после ужесточения валидации у него ещё и перестали бы сохраняться
    настройки. Карта соответствий — LEGACY_MODEL_ALIASES в services/agent_models.py.

    Идемпотентно: повторный запуск не находит строк и ничего не делает.
    """
    try:
        from sqlalchemy import text, inspect
        from backend.services.agent_models import LEGACY_MODEL_ALIASES

        if not LEGACY_MODEL_ALIASES:
            return

        inspector = inspect(engine)
        if not inspector.has_table('agent_configs'):
            return

        with engine.connect() as conn:
            trans = conn.begin()
            try:
                for old_slug, new_slug in LEGACY_MODEL_ALIASES.items():
                    result = conn.execute(
                        text(
                            "UPDATE agent_configs SET orchestrator_model = :new "
                            "WHERE orchestrator_model = :old"
                        ),
                        {"new": new_slug, "old": old_slug},
                    )
                    if result.rowcount:
                        logger.info(
                            f"✅ Orchestrator model migrated: {old_slug} → {new_slug} "
                            f"({result.rowcount} agents)"
                        )
                trans.commit()
            except Exception as e:
                trans.rollback()
                logger.error(f"❌ Failed to migrate orchestrator models: {e}")
    except Exception as e:
        logger.error(f"❌ ensure_agent_orchestrator_model_migration error: {e}")


def ensure_agent_voice_functions_backfill():
    """Голосу агентов — недостающие функции по умолчанию (read_google_sheet). Фоновый поток, идемпотентно."""
    try:
        from backend.db.session import SessionLocal
        from backend.api.agent import ensure_agent_voice_default_functions
        db = SessionLocal()
        try:
            changed = ensure_agent_voice_default_functions(db)
            logger.info(f"✅ Agent voice default functions: updated {changed} assistants")
        finally:
            db.close()
    except Exception as e:
        logger.error(f"❌ ensure_agent_voice_functions_backfill error: {e}")


def ensure_voice_assistant_fk_rules():
    """
    Идемпотентно приводит правила ON DELETE для FK голосовых ассистентов к SET NULL.

    Прод создаёт схему через create_all, поэтому исторически часть FK получила
    неверное правило удаления:
      - agent_configs.gemini_assistant_id было ON DELETE CASCADE → удаление
        Gemini-ассистента каскадом сносило целого агента;
      - tasks.assistant_id было NO ACTION → блокировало удаление OpenAI-ассистента,
        если на него ссылалась задача.
    Оба случая лечатся переводом правила в SET NULL (как уже сделано у gemini/cartesia
    в tasks и у openai/cartesia в agent_configs). Без этого фикс удаления ассистентов
    «откатится» при пересоздании БД.
    """
    # (table, column, ref_table, drop_constraint_names, target_constraint_name)
    targets = [
        (
            "agent_configs", "gemini_assistant_id", "gemini_assistant_configs",
            ["agent_configs_gemini_assistant_id_fkey", "agent_configs_assistant_id_fkey"],
            "agent_configs_gemini_assistant_id_fkey",
        ),
        (
            "tasks", "assistant_id", "assistant_configs",
            ["tasks_assistant_id_fkey"],
            "tasks_assistant_id_fkey",
        ),
    ]
    try:
        from sqlalchemy import text, inspect

        inspector = inspect(engine)
        for table, column, ref_table, drop_names, target_name in targets:
            if not inspector.has_table(table) or not inspector.has_table(ref_table):
                continue
            try:
                with engine.connect() as conn:
                    # Текущее правило удаления для FK на этой колонке
                    rule = conn.execute(text("""
                        SELECT rc.delete_rule
                        FROM information_schema.table_constraints tc
                        JOIN information_schema.key_column_usage kcu
                             ON tc.constraint_name = kcu.constraint_name
                            AND tc.table_schema = kcu.table_schema
                        JOIN information_schema.referential_constraints rc
                             ON tc.constraint_name = rc.constraint_name
                            AND tc.table_schema = rc.constraint_schema
                        WHERE tc.constraint_type = 'FOREIGN KEY'
                          AND tc.table_name = :table
                          AND kcu.column_name = :column
                        LIMIT 1
                    """), {"table": table, "column": column}).scalar()

                    if rule == "SET NULL":
                        continue  # уже корректно — ничего не делаем

                    trans = conn.begin()
                    try:
                        for name in drop_names:
                            conn.execute(text(
                                f'ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {name}'
                            ))
                        conn.execute(text(
                            f'ALTER TABLE {table} '
                            f'ADD CONSTRAINT {target_name} '
                            f'FOREIGN KEY ({column}) '
                            f'REFERENCES {ref_table}(id) ON DELETE SET NULL'
                        ))
                        trans.commit()
                        logger.info(
                            f"✅ FK {table}.{column} → {ref_table} "
                            f"set to ON DELETE SET NULL (was {rule})"
                        )
                    except Exception as e:
                        trans.rollback()
                        logger.error(f"❌ Failed to fix FK {table}.{column}: {e}")
            except Exception as e:
                logger.error(f"❌ ensure_voice_assistant_fk_rules({table}.{column}) error: {e}")
    except Exception as e:
        logger.error(f"❌ ensure_voice_assistant_fk_rules error: {e}")


def ensure_yandex_agent_columns():
    """
    Идемпотентно добавляет FK-колонки yandex_assistant_id для поддержки
    Яндекс-ассистентов в качестве голосовых у автономного агента:
      - agent_configs.yandex_assistant_id → yandex_assistant_configs (SET NULL)
      - tasks.yandex_assistant_id → yandex_assistant_configs (SET NULL)
    """
    try:
        from sqlalchemy import text, inspect

        inspector = inspect(engine)
        if not inspector.has_table('yandex_assistant_configs'):
            return

        targets = [
            ("agent_configs", "agent_configs_yandex_assistant_id_fkey"),
            ("tasks", "tasks_yandex_assistant_id_fkey"),
        ]
        for table, fk_name in targets:
            if not inspector.has_table(table):
                continue
            existing = {c['name'] for c in inspector.get_columns(table)}
            if 'yandex_assistant_id' in existing:
                continue
            with engine.connect() as conn:
                trans = conn.begin()
                try:
                    conn.execute(text(
                        f"ALTER TABLE {table} "
                        f"ADD COLUMN IF NOT EXISTS yandex_assistant_id UUID"
                    ))
                    conn.execute(text(
                        f"ALTER TABLE {table} "
                        f"ADD CONSTRAINT {fk_name} "
                        f"FOREIGN KEY (yandex_assistant_id) "
                        f"REFERENCES yandex_assistant_configs(id) ON DELETE SET NULL"
                    ))
                    conn.execute(text(
                        f"CREATE INDEX IF NOT EXISTS ix_{table}_yandex_assistant_id "
                        f"ON {table} (yandex_assistant_id)"
                    ))
                    trans.commit()
                    logger.info(f"✅ Added column {table}.yandex_assistant_id")
                except Exception as e:
                    trans.rollback()
                    logger.error(f"❌ Failed to add {table}.yandex_assistant_id: {e}")
    except Exception as e:
        logger.error(f"❌ ensure_yandex_agent_columns error: {e}")


def ensure_wallet_tables():
    """
    ✅ v6.0: Идемпотентно создаёт таблицы единого кошелька —
    voice_model_tariffs (витрина цен) и wallet_transactions (журнал) — и
    сидирует тарифы по умолчанию. Колонки users.wallet_* добавляет
    check_and_fix_all_missing_columns(). Alembic не трогаем (несколько head).
    """
    try:
        from sqlalchemy import inspect
        from backend.models.voice_tariff import VoiceModelTariff
        from backend.models.wallet_transaction import WalletTransaction
        from backend.services.wallet_service import TariffService
        from backend.db.session import SessionLocal

        inspector = inspect(engine)
        if not inspector.has_table('voice_model_tariffs'):
            VoiceModelTariff.__table__.create(bind=engine, checkfirst=True)
            logger.info("✅ Created table voice_model_tariffs")
        if not inspector.has_table('wallet_transactions'):
            WalletTransaction.__table__.create(bind=engine, checkfirst=True)
            logger.info("✅ Created table wallet_transactions")

        db = SessionLocal()
        try:
            added = TariffService.seed_defaults(db)
            if added:
                logger.info(f"✅ Seeded {added} default voice model tariffs")
            # Fish в интерфейсе называется «Fish Audio»: переименовать уже засеянную строку
            from backend.models.voice_tariff import VoiceModelTariff as _VMT
            fish_row = db.query(_VMT).filter(_VMT.code == "fish", _VMT.name == "Fish").first()
            if fish_row:
                fish_row.name = "Fish Audio"
                db.commit()
                TariffService.invalidate()
                logger.info("✅ Renamed voice tariff fish → «Fish Audio»")
            # GPT-Live теперь обслуживает и входящие OpenAI: открыть тариф телефонии
            live_row = db.query(_VMT).filter(_VMT.code == "openai-live", _VMT.channels == "widget").first()
            if live_row:
                live_row.channels = "widget,telephony"
                db.commit()
                TariffService.invalidate()
                logger.info("✅ Voice tariff openai-live: channels → widget,telephony")
        finally:
            db.close()

        # Бэкфилл владельца БЗ из привязанного OpenAI-ассистента
        try:
            from sqlalchemy import text
            with engine.connect() as conn:
                res = conn.execute(text(
                    "UPDATE pinecone_configs pc SET user_id = ac.user_id "
                    "FROM assistant_configs ac "
                    "WHERE pc.user_id IS NULL AND pc.assistant_id = ac.id"
                ))
                conn.commit()
                if res.rowcount:
                    logger.info(f"✅ Backfilled user_id for {res.rowcount} knowledge bases")
        except Exception as e:
            logger.warning(f"⚠️ pinecone_configs.user_id backfill skipped: {e}")
    except Exception as e:
        logger.error(f"❌ ensure_wallet_tables error: {e}")


def ensure_test_number_tables():
    """
    🆕 Тестовые номера телефонии: таблицы аренд test_number_leases и
    дополнительных попыток test_number_grants, административные флаги. Колонку voximplant_phone_numbers.is_test_pool
    добавляет check_and_fix_all_missing_columns(). Alembic не трогаем
    (несколько head).

    Заодно выставляет is_admin пользователям из BOOTSTRAP_ADMIN_EMAILS —
    владелец тестового пула должен быть админом (иначе его номера нельзя
    добавить в пул, а сценарии телефонии обходят шлагбаум кошелька).
    """
    try:
        from sqlalchemy import inspect, text
        from backend.models.test_number_lease import TestNumberLease, TestNumberGrant

        inspector = inspect(engine)
        if not inspector.has_table('test_number_leases'):
            TestNumberLease.__table__.create(bind=engine, checkfirst=True)
            logger.info("✅ Created table test_number_leases")
        if not inspector.has_table('test_number_grants'):
            TestNumberGrant.__table__.create(bind=engine, checkfirst=True)
            logger.info("✅ Created table test_number_grants")

        emails = [e.strip().lower() for e in BOOTSTRAP_ADMIN_EMAILS if e and e.strip()]
        if emails:
            with engine.connect() as conn:
                res = conn.execute(
                    text("UPDATE users SET is_admin = TRUE "
                         "WHERE lower(email) = ANY(:emails) AND COALESCE(is_admin, FALSE) = FALSE"),
                    {"emails": emails},
                )
                conn.commit()
                if res.rowcount:
                    logger.info(f"✅ Granted is_admin to {res.rowcount} bootstrap admin(s)")
    except Exception as e:
        logger.error(f"❌ ensure_test_number_tables error: {e}")


def ensure_telephony_verification_schema():
    """
    🆕 Верификация физлиц и номера на аккаунте администратора
    (models/telephony_verification.py, services/hosted_numbers.py):
    таблицы заявок и телефонного кошелька, колонки hosted-номеров и
    users.telephony_balance. vox_account_id перестаёт быть уникальным для всех
    записей: у hosted-записей физлиц он совпадает с аккаунтом администратора,
    уникальность остаётся частичным индексом по настоящим аккаунтам.
    """
    try:
        from sqlalchemy import inspect, text
        from backend.models.telephony_verification import (
            TelephonyVerification, TelephonyWalletTransaction,
        )

        inspector = inspect(engine)
        if not inspector.has_table('telephony_verifications'):
            TelephonyVerification.__table__.create(bind=engine, checkfirst=True)
            logger.info("✅ Created table telephony_verifications")
        if not inspector.has_table('telephony_wallet_transactions'):
            TelephonyWalletTransaction.__table__.create(bind=engine, checkfirst=True)
            logger.info("✅ Created table telephony_wallet_transactions")

        statements = [
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS telephony_balance INTEGER DEFAULT 0 NOT NULL",
            "ALTER TABLE telephony_verifications ADD COLUMN IF NOT EXISTS history JSON NULL",
            "ALTER TABLE voximplant_child_accounts ADD COLUMN IF NOT EXISTS is_hosted BOOLEAN DEFAULT FALSE NOT NULL",
            "ALTER TABLE voximplant_child_accounts ADD COLUMN IF NOT EXISTS host_child_account_id UUID NULL",
            "ALTER TABLE voximplant_child_accounts ADD COLUMN IF NOT EXISTS hosted_backup JSON NULL",
            "ALTER TABLE voximplant_phone_numbers ADD COLUMN IF NOT EXISTS return_to_test_pool BOOLEAN DEFAULT FALSE NOT NULL",
            "ALTER TABLE voximplant_phone_numbers ADD COLUMN IF NOT EXISTS hosted_stock BOOLEAN DEFAULT FALSE NOT NULL",
            "ALTER TABLE voximplant_phone_numbers ADD COLUMN IF NOT EXISTS hosted_price_kopeks INTEGER NULL",
            "ALTER TABLE voximplant_phone_numbers ADD COLUMN IF NOT EXISTS vox_monthly_price VARCHAR(20) NULL",
            "ALTER TABLE voximplant_phone_numbers ADD COLUMN IF NOT EXISTS paid_until TIMESTAMP WITH TIME ZONE NULL",
            "ALTER TABLE voximplant_phone_numbers ADD COLUMN IF NOT EXISTS hosted_status VARCHAR(20) NULL",
            "ALTER TABLE voximplant_phone_numbers ADD COLUMN IF NOT EXISTS hosted_suspended_at TIMESTAMP WITH TIME ZONE NULL",
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_tel_wallet_tx_user_ref "
            "ON telephony_wallet_transactions (user_id, ref_key) WHERE ref_key IS NOT NULL",
        ]
        with engine.connect() as conn:
            for sql in statements:
                conn.execute(text(sql))

            # Снять уникальность vox_account_id (constraint или уникальный индекс),
            # оставив её частичным индексом по настоящим аккаунтам.
            constraints = conn.execute(text(
                "SELECT con.conname FROM pg_constraint con "
                "JOIN pg_class rel ON rel.oid = con.conrelid "
                "JOIN pg_attribute att ON att.attrelid = rel.oid AND att.attnum = ANY(con.conkey) "
                "WHERE rel.relname = 'voximplant_child_accounts' AND con.contype = 'u' "
                "AND att.attname = 'vox_account_id' AND array_length(con.conkey, 1) = 1"
            )).fetchall()
            for (name,) in constraints:
                conn.execute(text(f'ALTER TABLE voximplant_child_accounts DROP CONSTRAINT "{name}"'))
                logger.info(f"✅ Dropped unique constraint {name} on vox_account_id")
            indexes = conn.execute(text(
                "SELECT indexname FROM pg_indexes WHERE tablename = 'voximplant_child_accounts' "
                "AND indexdef ILIKE 'CREATE UNIQUE INDEX%(vox_account_id)%' "
                "AND indexname <> 'uq_vox_child_real_account'"
            )).fetchall()
            for (name,) in indexes:
                conn.execute(text(f'DROP INDEX IF EXISTS "{name}"'))
                logger.info(f"✅ Dropped unique index {name} on vox_account_id")
            conn.execute(text(
                "CREATE INDEX IF NOT EXISTS ix_voximplant_child_accounts_vox_account_id "
                "ON voximplant_child_accounts (vox_account_id)"
            ))
            conn.execute(text(
                "CREATE UNIQUE INDEX IF NOT EXISTS uq_vox_child_real_account "
                "ON voximplant_child_accounts (vox_account_id) WHERE is_hosted = FALSE"
            ))
            conn.commit()
    except Exception as e:
        logger.error(f"❌ ensure_telephony_verification_schema error: {e}")


# Пользователи, которым при старте гарантированно выставляется is_admin.
# Переопределяется переменной окружения BOOTSTRAP_ADMIN_EMAILS (через запятую).
BOOTSTRAP_ADMIN_EMAILS = [
    e for e in os.getenv("BOOTSTRAP_ADMIN_EMAILS", "well96well@gmail.com,shw00389@gmail.com").split(",")
]


def ensure_conversation_indexes():
    """
    Индексы для списка диалогов (/api/conversations/sessions).
    Таблица conversations общая для всех пользователей, а выборка идёт по
    assistant_id — без индекса каждый запрос читает таблицу целиком.
    Alembic не трогаем (несколько head), создаём идемпотентно на старте.
    """
    try:
        from sqlalchemy import text
        with engine.connect() as conn:
            conn.execute(text(
                "CREATE INDEX IF NOT EXISTS ix_conversations_assistant_created "
                "ON conversations(assistant_id, created_at)"
            ))
            conn.execute(text(
                "CREATE INDEX IF NOT EXISTS ix_conversations_session_created "
                "ON conversations(session_id, created_at)"
            ))
            # Индексы по владельцу и по ассистенту для остальных таблиц. Созданы на
            # проде вручную (12.09.2026), здесь — чтобы новые окружения получали их сами.
            for name, ddl in [
                ("ix_assistant_configs_user_id", "assistant_configs(user_id)"),
                ("ix_gemini_assistant_configs_user_id", "gemini_assistant_configs(user_id)"),
                ("ix_fish_assistant_configs_user_id", "fish_assistant_configs(user_id)"),
                ("ix_yandex_assistant_configs_user_id", "yandex_assistant_configs(user_id)"),
                ("ix_grok_assistant_configs_user_id", "grok_assistant_configs(user_id)"),
                ("ix_cartesia_assistant_configs_user_id", "cartesia_assistant_configs(user_id)"),
                ("ix_agent_configs_user_id", "agent_configs(user_id)"),
                ("ix_gemini_conversations_assistant_created", "gemini_conversations(assistant_id, created_at)"),
                ("ix_yandex_conversations_assistant_created", "yandex_conversations(assistant_id, created_at)"),
                ("ix_grok_conversations_assistant_created", "grok_conversations(assistant_id, created_at)"),
                ("ix_function_logs_conversation_id", "function_logs(conversation_id)"),
                ("ix_function_logs_assistant_created", "function_logs(assistant_id, created_at)"),
                ("ix_function_logs_user_id", "function_logs(user_id)"),
                ("ix_subscription_logs_user_id", "subscription_logs(user_id)"),
                ("ix_payment_transactions_user_id", "payment_transactions(user_id)"),
            ]:
                conn.execute(text(f"CREATE INDEX IF NOT EXISTS {name} ON {ddl}"))
            conn.commit()
            logger.info("✅ Conversation and ownership indexes ensured")
    except Exception as e:
        logger.error(f"❌ ensure_conversation_indexes error: {e}")
    # Сборка на большой таблице идёт десятки секунд — не задерживаем старт.
    import threading
    threading.Thread(target=ensure_conversation_call_session_index, daemon=True).start()


def ensure_conversation_call_session_index():
    """
    Индекс по client_info->>'call_session_history_id'. Публичный
    GET /api/telephony/call/{id} (его опрашивают внешние CRM) без него читал
    всю conversations — 4+ с на запрос. Строится CONCURRENTLY, чтобы не
    блокировать запись в таблицу; недостроенный (invalid) индекс пересоздаётся.
    """
    name = "ix_conversations_call_session_history_id"
    try:
        from sqlalchemy import text
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
            valid = conn.execute(text(
                "SELECT i.indisvalid FROM pg_index i "
                "JOIN pg_class c ON c.oid = i.indexrelid WHERE c.relname = :n"
            ), {"n": name}).scalar()
            if valid:
                return
            if valid is False:
                conn.execute(text(f"DROP INDEX CONCURRENTLY IF EXISTS {name}"))
            conn.execute(text(
                f"CREATE INDEX CONCURRENTLY IF NOT EXISTS {name} "
                "ON conversations ((client_info->>'call_session_history_id'))"
            ))
            logger.info(f"✅ {name} created")
    except Exception as e:
        logger.error(f"❌ ensure_conversation_call_session_index error: {e}")


def ensure_agent_connectors_table():
    """
    Идемпотентно создаёт таблицу agent_connectors (внешние коннекторы агента
    через Composio: Google Calendar, Gmail).

    Миграции не трогаем — создаём таблицу через ORM-метаданные при старте, как и
    остальные agent-таблицы. Если таблица уже есть — no-op.
    """
    try:
        from sqlalchemy import inspect
        from backend.models.agent_connector import AgentConnector

        inspector = inspect(engine)
        if inspector.has_table('agent_connectors'):
            return

        AgentConnector.__table__.create(bind=engine, checkfirst=True)
        logger.info("✅ Created table agent_connectors")
    except Exception as e:
        logger.error(f"❌ ensure_agent_connectors_table error: {e}")


def ensure_agent_handoff_columns():
    """
    Идемпотентно добавляет колонки ручного режима контакта
    (agent_contacts.handoff_*) и автора исходящего сообщения
    (agent_telegram_messages.sender, agent_max_messages.sender).
    Дублирует миграцию add_agent_handoff.
    """
    try:
        from sqlalchemy import text, inspect

        inspector = inspect(engine)
        wanted = {
            "agent_contacts": [
                ("handoff_until", "TIMESTAMP"), ("handoff_since", "TIMESTAMP"),
                ("handoff_source", "VARCHAR(20)"),
            ],
            "agent_telegram_messages": [("sender", "VARCHAR(16)")],
            "agent_max_messages": [("sender", "VARCHAR(16)")],
        }
        for table, columns in wanted.items():
            if not inspector.has_table(table):
                continue
            existing = {c['name'] for c in inspector.get_columns(table)}
            for name, sql_type in columns:
                if name in existing:
                    continue
                with engine.begin() as conn:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {name} {sql_type}"))
                logger.info(f"✅ Added column {table}.{name}")
    except Exception as e:
        logger.error(f"❌ ensure_agent_handoff_columns error: {e}")


def ensure_agent_files_table():
    """Идемпотентно создаёт таблицу agent_files (файлы, созданные агентом)."""
    try:
        from sqlalchemy import inspect
        from backend.models.agent_file import AgentFile

        if not inspect(engine).has_table(AgentFile.__tablename__):
            AgentFile.__table__.create(bind=engine, checkfirst=True)
            logger.info(f"✅ Created table {AgentFile.__tablename__}")
    except Exception as e:
        logger.error(f"❌ ensure_agent_files_table error: {e}")


def ensure_agent_telegram_account_tables():
    """
    Идемпотентно создаёт таблицы личного Telegram-аккаунта агента (MTProto):
    agent_telegram_accounts, agent_telegram_dialogs, agent_telegram_messages.
    Как и остальные agent-таблицы — через ORM-метаданные при старте.
    """
    try:
        from sqlalchemy import inspect
        from backend.models.agent_telegram_account import (
            AgentTelegramAccount, AgentTelegramDialog, AgentTelegramMessage,
        )

        inspector = inspect(engine)
        for model in (AgentTelegramAccount, AgentTelegramDialog, AgentTelegramMessage):
            if not inspector.has_table(model.__tablename__):
                model.__table__.create(bind=engine, checkfirst=True)
                logger.info(f"✅ Created table {model.__tablename__}")
    except Exception as e:
        logger.error(f"❌ ensure_agent_telegram_account_tables error: {e}")


def ensure_agent_max_account_tables():
    """
    Идемпотентно создаёт таблицы личного MAX-аккаунта агента (PyMax):
    agent_max_accounts, agent_max_dialogs, agent_max_messages.
    Как и остальные agent-таблицы — через ORM-метаданные при старте.
    """
    try:
        from sqlalchemy import inspect
        from backend.models.agent_max_account import (
            AgentMaxAccount, AgentMaxDialog, AgentMaxMessage,
        )

        inspector = inspect(engine)
        for model in (AgentMaxAccount, AgentMaxDialog, AgentMaxMessage):
            if not inspector.has_table(model.__tablename__):
                model.__table__.create(bind=engine, checkfirst=True)
                logger.info(f"✅ Created table {model.__tablename__}")
    except Exception as e:
        logger.error(f"❌ ensure_agent_max_account_tables error: {e}")


def ensure_connectors_agent_identity_migration():
    """
    Однократный сброс старых (пользовательских) подключений коннекторов в pending.

    После перехода на агентную identity Composio (вариант A) подключения,
    сделанные под общим user.id, больше не действуют — их нужно переподключить
    на каждом агенте. Идемпотентно: трогает только строки, чей composio_user_id
    НЕ агентного формата (новые имеют вид 'agent_<id>').
    """
    try:
        from sqlalchemy import text, inspect

        inspector = inspect(engine)
        if not inspector.has_table('agent_connectors'):
            return

        with engine.connect() as conn:
            trans = conn.begin()
            try:
                result = conn.execute(text(
                    "UPDATE agent_connectors "
                    "SET status='pending', connected_account_id=NULL, state_token=NULL "
                    "WHERE status='connected' "
                    "AND (composio_user_id IS NULL OR composio_user_id NOT LIKE 'agent%')"
                ))
                trans.commit()
                if result.rowcount:
                    logger.info(f"✅ Reset {result.rowcount} pre-agent-identity connectors to pending (reconnect needed)")
            except Exception as e:
                trans.rollback()
                logger.error(f"❌ connectors identity migration failed: {e}")
    except Exception as e:
        logger.error(f"❌ ensure_connectors_agent_identity_migration error: {e}")


@app.on_event("startup")
async def startup_event():
    """Application startup event"""
    try:
        logger.info("🚀 Starting WellcomeAI application v3.0...")
        
        # Простая проверка блокировки для Render
        lock_file_path = "/tmp/wellcome_migrations.lock"
        migration_completed = False
        schema_locks = contextlib.ExitStack()
        
        try:
            # Для Render используем более простую блокировку
            if not os.path.exists(lock_file_path):
                # Создаем файл блокировки
                with open(lock_file_path, 'w') as lock_file:
                    lock_file.write(str(os.getpid()))
                
                logger.info("🔒 Running migrations and schema fixes...")
                # Шаги схемы не ждут блокировку дольше DB_STARTUP_LOCK_TIMEOUT_MS
                # (зависший старый инстанс не должен вешать старт нового).
                schema_locks.enter_context(startup_lock_timeout())
                
                # Шаг 1: Запускаем миграции
                run_migrations()
                
                # Шаг 2: Создаем базовые таблицы
                create_tables(engine)
                
                # Шаг 3: Комплексная проверка и исправление схемы
                check_and_fix_all_missing_columns()
                ensure_agent_task_review_column()

                # Шаг 3.1: Верификация физлиц, телефонный кошелёк, номера физлиц.
                # Рано: дальнейшие шаги читают users через ORM (telephony_balance).
                ensure_telephony_verification_schema()
                
                # Шаг 4: Создаем таблицы ElevenLabs и проверяем колонки
                create_elevenlabs_tables()
                
                # Шаг 5: Создаем таблицу email_verifications
                create_email_verification_table()
                
                # Шаг 6: Создаем таблицу embed_configs
                create_embed_configs_table()
                
                # Шаг 7: Создаем таблицы Gemini
                create_gemini_tables()
                
                # Шаг 8: Создаем таблицы CRM (Contacts)
                create_crm_tables()
                
                # 🆕 Шаг 9: Создаем таблицы Grok
                create_grok_tables()

                # 🆕 Шаг 10: Создаем таблицы Cartesia
                create_cartesia_tables()

                # 🆕 Шаг 10.1: Создаем таблицы Yandex (SpeechKit Realtime)
                create_yandex_tables()

                # 🐟 Создаем таблицы Fish
                create_fish_tables()

                # 🆕 Шаг 11: Сидинг данных системы кредитов (план agent + пакеты)
                seed_credits_data()

                # 🆕 Шаг 11.1: Разовый грант тестовых кредитов каскада всем юзерам
                backfill_cascade_trial_credits()

                # 🆕 Шаг 11.2: Гарантированный сид пакетов докупки каскада
                ensure_cascade_credit_packages()

                # 🆕 Шаг 11.4 (v6.0): Таблицы единого кошелька и витрина тарифов
                ensure_wallet_tables()

                # 🆕 Шаг 11.5: Тестовые номера телефонии (аренды + bootstrap-админы)
                ensure_test_number_tables()

                # 🆕 Шаг 11.3: Устаревшие слаги моделей оркестратора → актуальные
                ensure_agent_orchestrator_model_migration()

                # 🆕 Шаг 12: Нормализация стадий воронки (calling → active)
                normalize_agent_contact_stages()

                # 🆕 Шаг 13: Колонка voice_additional_instructions в agent_configs
                ensure_agent_voice_instructions_column()

                # 🆕 Шаг 13.1: FK-колонки каскад-голоса (agent_configs + tasks)
                ensure_agent_cascade_voice_columns()

                # 🆕 Шаг 13.2: FK-колонки fish-голоса (agent_configs + tasks)
                ensure_agent_fish_voice_columns()

                # 🆕 Шаг 13.3: FK задач на ассистентов → ON DELETE SET NULL
                ensure_task_assistant_fk_on_delete()

                # 🆕 Шаг 14: Колонки базы знаний (Pinecone) в agent_configs
                ensure_agent_knowledge_base_columns()

                # 🆕 Шаг 14.1 (v6.0): БЗ принадлежит пользователю —
                #            pinecone_configs.assistant_id nullable + SET NULL
                ensure_pinecone_user_owned()

                # 🆕 Шаг 15: Колонки публичного HTTP-канала в agent_configs
                ensure_agent_public_access_columns()

                # 🆕 Шаг 16: Колонка вебхука оркестратора в agent_configs
                ensure_agent_webhook_columns()

                # 🆕 Шаг 17: Колонка первой фразы для входящих в agent_configs
                ensure_agent_inbound_first_phrase_column()

                # 🆕 Шаг 18: Память агента (agent_configs.memory JSONB)
                ensure_agent_memory_column()

                # 🆕 Шаг 18в: Владельцы Telegram-бота агента (agent_configs.telegram_owner_ids)
                ensure_agent_telegram_owner_ids_column()

                # 🆕 Шаг 18б: Ссылка на запись звонка агента (agent_calls.record_url)
                ensure_agent_call_record_url_column()

                # 🆕 Шаг 18а: Обязательный онбординг (users.onboarding_completed_at,
                #             test_number_leases.is_onboarding)
                ensure_onboarding_columns()

                # 🆕 Шаг 18а.1: Доступ к верификации физлица, выданный админом
                ensure_individual_verification_access_column()

                # 🆕 Шаг 18.1: Отдельное согласие на обработку ПДн (users.pd_consent_*)
                ensure_user_pd_consent_columns()

                # 🆕 Шаг 18: Таблица внешних коннекторов агента (Composio)
                ensure_agent_connectors_table()
                ensure_conversation_indexes()

                # 🆕 Шаг 19: Сброс старых (пользовательских) коннекторов в pending
                #            после перехода на агентную identity Composio (вариант A)
                ensure_connectors_agent_identity_migration()

                # 🆕 Шаг 20: Правила ON DELETE для FK голосовых ассистентов → SET NULL
                #            (чтобы удаление ассистента не сносило/не блокировало агента)
                ensure_voice_assistant_fk_rules()

                # 🆕 Шаг 21: Таблицы личного Telegram-аккаунта агента (MTProto)
                ensure_agent_telegram_account_tables()

                # 🆕 Шаг 21.1: Таблицы личного MAX-аккаунта агента (PyMax)
                ensure_agent_max_account_tables()

                # 🆕 Шаг 22: FK-колонки yandex_assistant_id (агент + задачи)
                ensure_yandex_agent_columns()

                # 🆕 Шаг 23: Таблица файлов агента (PDF / xlsx)
                ensure_agent_files_table()

                # 🆕 Шаг 23.2: Ручной режим контакта (перехват диалога менеджером)
                ensure_agent_handoff_columns()

                # 🆕 Шаг 23.1: База знаний в собственном Postgres (pgvector, kb_chunks).
                # Таблица создаётся всегда — перенос баз идёт до включения KB_BACKEND.
                from backend.services import kb_store
                kb_store.ensure_table(engine)

                # 🆕 Шаг 24: Чтение Google-таблиц у голоса существующих агентов (фоном)
                import threading
                threading.Thread(target=ensure_agent_voice_functions_backfill, daemon=True).start()

                migration_completed = True
                logger.info("✅ All migrations and schema fixes completed")
                
            else:
                logger.info("⏳ Waiting for migrations to complete...")
                # Ждем завершения миграций
                max_wait = 60
                waited = 0
                while os.path.exists(lock_file_path) and waited < max_wait:
                    await asyncio.sleep(1)
                    waited += 1
                
                if waited >= max_wait:
                    logger.warning("⚠️ Migration timeout, proceeding anyway")
                
        except Exception as e:
            logger.error(f"❌ Migration error: {str(e)}")
            if not settings.PRODUCTION:
                raise
        finally:
            schema_locks.close()  # снять lock_timeout и пересоздать пул
            # Удаляем файл блокировки
            if migration_completed:
                try:
                    if os.path.exists(lock_file_path):
                        os.remove(lock_file_path)
                except Exception as e:
                    logger.error(f"Error removing lock file: {e}")
        
        # ✅ УПРОЩЁННАЯ ЛОГИКА: Всегда запускаем scheduler в Render
        try:
            logger.info("🔄 Starting background schedulers...")
            
            # Запуск Subscription Checker
            asyncio.create_task(start_subscription_checker())
            logger.info("✅ Subscription checker started")
            
            # ✅ Запуск Task Scheduler
            asyncio.create_task(start_task_scheduler(check_interval=30))
            logger.info("✅ Task Scheduler started (check every 30s)")

            # 🆕 Освобождение истёкших аренд тестовых номеров (каждые 15 сек)
            asyncio.create_task(start_test_number_expirer(check_interval=15))
            logger.info("✅ Test number expirer started (check every 15s)")

            # 🆕 Номера физлиц: продление, приостановка, удаление документов (раз в час)
            asyncio.create_task(start_hosted_numbers_loop(check_interval=3600))
            logger.info("✅ Hosted numbers loop started (every hour)")

            # ✅ Запуск блокировщика истёкших подписок agent (каждые 5 мин)
            asyncio.create_task(start_subscription_blocker())
            logger.info("✅ Agent subscription blocker started (check every 5 min)")

            # ✅ Поллер личного Telegram агента (каждые 60 сек; no-op без
            #    TELEGRAM_API_ID/HASH/SESSION_KEY; мультиворкер — claim по БД)
            asyncio.create_task(start_telegram_user_poller(check_interval=60))
            logger.info("✅ Telegram user poller started (check every 60s)")

            # ✅ Supervisor постоянных соединений личного MAX агента (сверка каждые
            #    30 сек; no-op без MAX_SESSION_KEY или недоступной библиотеки pymax;
            #    мультиворкер — single-owner через lease по БД)
            asyncio.create_task(start_max_supervisor(check_interval=30))
            logger.info("✅ MAX connection supervisor started (reconcile every 30s)")

        except Exception as e:
            logger.error(f"❌ Error starting schedulers: {str(e)}")
        
        # Логирование инициализации Email Verification
        try:
            logger.info("📧 Email Verification API initialized")
            logger.info(f"   Send code: {settings.HOST_URL}/api/email-verification/send")
            logger.info(f"   Resend code: {settings.HOST_URL}/api/email-verification/resend")
            logger.info(f"   Verify code: {settings.HOST_URL}/api/email-verification/verify")
            logger.info(f"   Status: {settings.HOST_URL}/api/email-verification/status/{{email}}")
        except Exception as e:
            logger.error(f"❌ Error initializing Email Verification: {str(e)}")
        
        # Логирование инициализации Voximplant интеграции
        try:
            logger.info("📞 Voximplant integration initialized")
            logger.info(f"   WebSocket endpoint: {settings.HOST_URL}/api/voximplant/ws/{{assistant_id}}")
            logger.info(f"   Demo endpoint: {settings.HOST_URL}/api/voximplant/ws/demo")
            logger.info(f"   Test endpoint: {settings.HOST_URL}/api/voximplant/test")
        except Exception as e:
            logger.error(f"❌ Error initializing Voximplant integration: {str(e)}")
        
        # Логирование инициализации ElevenLabs интеграции
        try:
            logger.info("🎙️ ElevenLabs integration initialized")
            logger.info(f"   API endpoints: {settings.HOST_URL}/api/elevenlabs/")
            logger.info(f"   WebSocket endpoint: {settings.HOST_URL}/api/elevenlabs/ws/{{agent_id}}")
            logger.info(f"   Voice generation endpoint: {settings.HOST_URL}/api/elevenlabs/generate")
        except Exception as e:
            logger.error(f"❌ Error initializing ElevenLabs integration: {str(e)}")
        
        # Логирование инициализации Conversations API
        try:
            logger.info("💬 Conversations API initialized")
            logger.info(f"   List endpoint: {settings.HOST_URL}/api/conversations")
            logger.info(f"   Sessions endpoint: {settings.HOST_URL}/api/conversations/sessions")
            logger.info(f"   Detail endpoint: {settings.HOST_URL}/api/conversations/{{id}}")
            logger.info(f"   Stats endpoint: {settings.HOST_URL}/api/conversations/stats")
            logger.info(f"   By caller endpoint: {settings.HOST_URL}/api/conversations/by-caller/{{phone}}")
        except Exception as e:
            logger.error(f"❌ Error initializing Conversations API: {str(e)}")
        
        # Логирование инициализации CRM API
        try:
            logger.info("📇 CRM API initialized")
            logger.info(f"   List contacts: GET {settings.HOST_URL}/api/contacts")
            logger.info(f"   Get contact: GET {settings.HOST_URL}/api/contacts/{{id}}")
            logger.info(f"   Create/Update: POST {settings.HOST_URL}/api/contacts")
            logger.info(f"   Update: PUT {settings.HOST_URL}/api/contacts/{{id}}")
            logger.info(f"   Update status: PATCH {settings.HOST_URL}/api/contacts/{{id}}/status")
            logger.info(f"   Delete: DELETE {settings.HOST_URL}/api/contacts/{{id}}")
            logger.info("   Features:")
            logger.info("     - Auto-create contacts from phone calls")
            logger.info("     - Link all conversations to contacts")
            logger.info("     - Contact statuses: new, active, client, archived")
            logger.info("     - Search and filtering")
        except Exception as e:
            logger.error(f"❌ Error initializing CRM API: {str(e)}")
        
        # ✅ Логирование инициализации Tasks API
        try:
            logger.info("📅 Tasks API initialized")
            logger.info(f"   List tasks: GET {settings.HOST_URL}/api/contacts/{{contact_id}}/tasks")
            logger.info(f"   Create task: POST {settings.HOST_URL}/api/contacts/{{contact_id}}/tasks")
            logger.info(f"   Delete task: DELETE {settings.HOST_URL}/api/contacts/tasks/{{task_id}}")
            logger.info("   Features:")
            logger.info("     - Schedule automated calls to contacts")
            logger.info("     - Support for OpenAI and Gemini assistants")
            logger.info("     - Automatic execution via Task Scheduler")
            logger.info("     - Natural language time parsing (e.g., 'tomorrow at 3pm')")
            logger.info("     - Task statuses: scheduled, pending, completed, failed, cancelled")
            logger.info(f"   Task Scheduler runs every 30 seconds")
        except Exception as e:
            logger.error(f"❌ Error initializing Tasks API: {str(e)}")
        
        # Логирование инициализации Embeds API
        try:
            logger.info("🎨 Embeds API initialized")
            logger.info(f"   Create embed: POST {settings.HOST_URL}/api/embeds")
            logger.info(f"   List user embeds: GET {settings.HOST_URL}/api/embeds/user/me")
            logger.info(f"   Public embed page: GET {settings.HOST_URL}/embed/{{embed_code}}")
            logger.info(f"   Example: {settings.HOST_URL}/embed/w_abc123def456")
            logger.info("   Usage: <iframe src='https://voicyfy.ru/embed/w_YOUR_CODE' width='100%' height='800px'></iframe>")
        except Exception as e:
            logger.error(f"❌ Error initializing Embeds API: {str(e)}")
        
        # Логирование инициализации Gemini Live API
        try:
            logger.info("🤖 Google Gemini Live API initialized")
            logger.info(f"   WebSocket endpoint: {settings.HOST_URL}/ws/gemini/{{assistant_id}}")
            logger.info(f"   Model: gemini-2.5-flash-native-audio-preview-09-2025")
            logger.info(f"   Health check: {settings.HOST_URL}/gemini/health")
            logger.info(f"   Info: {settings.HOST_URL}/gemini/info")
            logger.info("   Features:")
            logger.info("     - Real-time audio (16kHz in, 24kHz out)")
            logger.info("     - Automatic VAD (voice activity detection)")
            logger.info("     - Manual function calling")
            logger.info("     - Thinking mode (configurable)")
            logger.info("     - Screen context support")
            logger.info("     - 30 HD voices, 24 languages")
        except Exception as e:
            logger.error(f"❌ Error initializing Gemini Live API: {str(e)}")
        
        # Логирование инициализации Gemini Assistants API
        try:
            logger.info("🤖 Gemini Assistants CRUD API initialized")
            logger.info(f"   List: GET {settings.HOST_URL}/api/gemini-assistants")
            logger.info(f"   Get: GET {settings.HOST_URL}/api/gemini-assistants/{{id}}")
            logger.info(f"   Create: POST {settings.HOST_URL}/api/gemini-assistants")
            logger.info(f"   Update: PUT {settings.HOST_URL}/api/gemini-assistants/{{id}}")
            logger.info(f"   Delete: DELETE {settings.HOST_URL}/api/gemini-assistants/{{id}}")
            logger.info(f"   Embed code: GET {settings.HOST_URL}/api/gemini-assistants/{{id}}/embed-code")
            logger.info(f"   Verify Sheet: POST {settings.HOST_URL}/api/gemini-assistants/{{id}}/verify-sheet")
        except Exception as e:
            logger.error(f"❌ Error initializing Gemini Assistants API: {str(e)}")
        
        # 🆕 v3.0: Логирование инициализации Grok Voice API
        try:
            logger.info("🤖 xAI Grok Voice Agent API initialized")
            logger.info(f"   WebSocket (web): {settings.HOST_URL}/ws/grok/{{assistant_id}}")
            logger.info(f"   WebSocket (telephony): {settings.HOST_URL}/ws/grok/voximplant/{{assistant_id}}")
            logger.info(f"   WebSocket (custom): {settings.HOST_URL}/ws/grok/custom/{{assistant_id}}?sample_rate=X")
            logger.info(f"   API endpoint: wss://api.x.ai/v1/realtime")
            logger.info(f"   Health check: {settings.HOST_URL}/grok/health")
            logger.info(f"   Info: {settings.HOST_URL}/grok/info")
            logger.info("   Features:")
            logger.info("     - Native G.711 μ-law telephony (no codec conversion)")
            logger.info("     - 5 voices: Ara, Rex, Sal, Eve, Leo")
            logger.info("     - Native web_search tool")
            logger.info("     - Native x_search (Twitter) tool")
            logger.info("     - Native file_search (vector store) tool")
            logger.info("     - PCM 8-48kHz for web")
            logger.info("     - Server-side VAD")
        except Exception as e:
            logger.error(f"❌ Error initializing Grok Voice API: {str(e)}")
        
        # 🆕 v3.0: Логирование инициализации Grok Assistants API
        try:
            logger.info("🤖 Grok Assistants CRUD API initialized")
            logger.info(f"   List: GET {settings.HOST_URL}/api/grok-assistants")
            logger.info(f"   Get: GET {settings.HOST_URL}/api/grok-assistants/{{id}}")
            logger.info(f"   Create: POST {settings.HOST_URL}/api/grok-assistants")
            logger.info(f"   Update: PUT {settings.HOST_URL}/api/grok-assistants/{{id}}")
            logger.info(f"   Delete: DELETE {settings.HOST_URL}/api/grok-assistants/{{id}}")
            logger.info(f"   Conversations: GET {settings.HOST_URL}/api/grok-assistants/{{id}}/conversations")
            logger.info(f"   Embed code: GET {settings.HOST_URL}/api/grok-assistants/{{id}}/embed-code")
            logger.info(f"   Voices: GET {settings.HOST_URL}/api/grok-assistants/voices/list")
        except Exception as e:
            logger.error(f"❌ Error initializing Grok Assistants API: {str(e)}")
        
        # Логирование инициализации Partners API
        try:
            logger.info("🤝 Partners API initialized")
            logger.info(f"   Dashboard: GET {settings.HOST_URL}/api/partners/dashboard")
            logger.info(f"   Referrals: GET {settings.HOST_URL}/api/partners/referrals")
            logger.info(f"   Generate link: GET {settings.HOST_URL}/api/partners/generate-link")
            logger.info(f"   Commission rate: 30%")
            logger.info("   Features:")
            logger.info("     - Auto-activation for all users")
            logger.info("     - UTM tracking (utm_source=partner)")
            logger.info("     - Referral code format: XX123456")
            logger.info("     - Commission on paid subscriptions")
        except Exception as e:
            logger.error(f"❌ Error initializing Partners API: {str(e)}")
        
        logger.info("✅ Application started successfully (v3.0 with Grok Voice API)")
        
    except Exception as e:
        logger.error(f"❌ Startup error: {str(e)}", exc_info=True)
        if not settings.PRODUCTION:
            raise

# ============================================================================
# ROOT ROUTES
# ============================================================================

@app.get("/")
async def serve_landing():
    """
    Serve React landing page.
    UTM parameters are handled client-side by the React app.
    """
    return FileResponse("backend/static/landing/index.html")


HEALTH_DB_TIMEOUT = float(os.getenv("HEALTH_DB_TIMEOUT", "4"))


@app.get("/health")
async def health_check():
    """
    Health check для Render (healthCheckPath в render.yaml).

    Проверяет не только что процесс жив, но и что база отвечает. Раньше при обрыве
    соединения с Postgres процесс оставался живым, но не обслуживал запросы, а
    Render считал его здоровым — приходилось перезапускать руками. Теперь при
    недоступной базе отдаём 503, и Render перезапускает инстанс сам.

    Проверка идёт в отдельном потоке с жёстким таймаутом, чтобы /health не завис
    вместе с базой. Две попытки, чтобы один сетевой чих не ронял инстанс.
    """
    db_error = None
    for attempt in (1, 2):
        try:
            await asyncio.wait_for(asyncio.to_thread(check_database_connection), timeout=HEALTH_DB_TIMEOUT)
            db_error = None
            break
        except Exception as e:
            db_error = f"{type(e).__name__}: {e}".strip(": ")
            logger.warning(f"[HEALTH] database check failed (attempt {attempt}/2): {db_error}")
            if attempt == 1:
                await asyncio.sleep(0.5)

    if db_error is not None:
        return JSONResponse(
            status_code=503,
            content={"status": "unhealthy", "service": "wellcome-ai", "database": "error", "database_error": db_error},
        )

    return {
        "status": "healthy",
        "database": "ok",
        "service": "wellcome-ai",
        "version": "3.0.0",  # 🆕 Обновлена версия
        "features": {
            "openai_realtime": True,
            "gemini_live": True,
            "gemini_assistants_crud": True,
            "grok_voice": True,  # 🆕 v3.0
            "grok_assistants_crud": True,  # 🆕 v3.0
            "elevenlabs": True,
            "voximplant": True,
            "embeds": True,
            "email_verification": True,
            "crm": True,
            "tasks": True,
            "task_scheduler": True,
            "partners": True,
            "utm_tracking": True
        }
    }


@app.on_event("shutdown")
async def shutdown_event():
    """Application shutdown event"""
    logger.info("🛑 Application stopped")
