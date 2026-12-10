"""
Voicyfy Agent API v2.0 — CRUD, chat (with tools), contacts, calls, stats.
"""

import asyncio
import os
import json
import uuid
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional, List, Literal

from fastapi import (
    APIRouter, Depends, HTTPException, Query, status,
    UploadFile, File, Form, BackgroundTasks, Request,
)
from starlette.requests import ClientDisconnect
from fastapi.responses import Response, StreamingResponse, RedirectResponse, HTMLResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, joinedload, load_only
from sqlalchemy.orm.attributes import flag_modified
from sqlalchemy import func, or_, false, tuple_

from backend.core.logging import get_logger
from backend.db.session import get_db, SessionLocal, release_db_connection
from backend.core.timezone_utils import adjust_to_working_hours, now_utc, iso_utc
from backend.models.user import User
from backend.models.agent_config import AgentConfig
from backend.models.gemini_assistant import GeminiAssistantConfig, GeminiConversation
from backend.models.assistant import AssistantConfig
from backend.models.conversation import Conversation
from backend.models.cartesia_assistant import CartesiaAssistantConfig
from backend.models.yandex_assistant import (
    YandexAssistantConfig, YandexConversation, DEFAULT_YANDEX_MODEL,
)
from backend.models.grok_assistant import GrokAssistantConfig, GrokConversation
from backend.api.grok_assistants import CASCADE_TTS_PROVIDER, CASCADE_VOICE_IDS
from backend.models.fish_assistant import (
    FishAssistantConfig, FISH_MODELS, FISH_LATENCY_MODES,
    DEFAULT_FISH_MODEL, DEFAULT_FISH_LATENCY, DEFAULT_FISH_SAMPLE_RATE,
    DEFAULT_FISH_LLM_MODEL, DEFAULT_FISH_VOICE_ID,
)
from backend.models.voximplant_child import VoximplantChildAccount
from backend.models.task import Task, TaskStatus
from backend.services.agent_task_review import task_agent_id
from backend.models.contact import Contact
from backend.models.agent_contact import AgentContact
from backend.models.agent_call import AgentCall
from backend.models.agent_connector import AgentConnector, CONNECTOR_TOOLKITS
from backend.services import composio_service
from backend.core.config import settings
from backend.core.dependencies import get_current_user, get_current_user_flexible
from backend.core.pipeline_stages import AGENT_CONTACT_STAGES, AGENT_CONTACT_STAGE_KEYS, is_valid_stage
from backend.services.agent_prompts import get_voice_agent_prompt, build_voice_agent_prompt
from backend.services.agent_models import (
    ORCHESTRATOR_MODELS, get_default_model, is_valid_model, resolve_slug,
)
from backend.services.agent_tools import assistant_task_kwargs, cancel_scheduled_agent_tasks
from backend.services import agent_memory
from backend.services.conversation_service import ConversationService
from backend.services.credit_service import (
    CreditService,
    activate_agent_trial,
    InsufficientCreditsError,
    SubscriptionExpiredError,
    SubscriptionRequiredError,
)

logger = get_logger(__name__)

router = APIRouter()

# ============================================================================
# PYDANTIC SCHEMAS
# ============================================================================


VALID_ASSISTANT_TYPES = ("gemini", "openai", "cartesia", "yandex", "cascade", "fish")

# Доступные голоса по провайдерам (должны совпадать со списками в agent.html).
# OpenAI — общий список из схем ассистента (все голоса gpt-live-1).
from backend.schemas.assistant import OPENAI_VOICES
# Голоса Yandex: LiveTTS (входящие на Speech Realtime Max TTS Live) — их
# выбирают в UI (YANDEX_VOICES в agent/instructions-voice.js); старые голоса
# (YANDEX_VOICES в yandex_assistants.py) остаются допустимыми у прежних агентов.
from backend.models.yandex_assistant import LIVE_TTS_VOICES as _YANDEX_LIVE_VOICES
from backend.models.yandex_assistant import (
    DEFAULT_YANDEX_SILENCE_MS, YANDEX_SILENCE_MIN_MS, YANDEX_SILENCE_MAX_MS,
)
from backend.api.yandex_assistants import YANDEX_VOICES as _YANDEX_LEGACY_VOICES
YANDEX_VOICES = list(_YANDEX_LIVE_VOICES.keys()) + list(_YANDEX_LEGACY_VOICES)
GEMINI_VOICES = [
    "Zephyr", "Puck", "Charon", "Kore", "Fenrir", "Leda", "Orus", "Aoede",
    "Callirrhoe", "Autonoe", "Enceladus", "Iapetus", "Umbriel", "Algieba",
    "Despina", "Erinome", "Algenib", "Rasalgethi", "Laomedeia", "Achernar",
    "Alnilam", "Schedar", "Gacrux", "Pulcherrima", "Achird", "Zubenelgenubi",
    "Vindemiatrix", "Sadachbia", "Sadaltager", "Sulafat",
]
# Голоса каскада: VoxTTS + Inworld, справочник — CASCADE_VOICES в grok_assistants.py.
CASCADE_VOICES = CASCADE_VOICE_IDS
DEFAULT_GEMINI_VOICE = "Kore"
DEFAULT_OPENAI_VOICE = "alloy"
DEFAULT_YANDEX_VOICE = "sofia"  # голос LiveTTS
DEFAULT_CASCADE_VOICE = "Anna"


def _valid_fish_model(model: Optional[str]) -> str:
    """Модель синтеза Fish из запроса или дефолт, если пришло что-то чужое."""
    return model if model in FISH_MODELS else DEFAULT_FISH_MODEL


def _valid_fish_latency(latency: Optional[str]) -> str:
    """Режим латентности Fish из запроса или дефолт."""
    return latency if latency in FISH_LATENCY_MODES else DEFAULT_FISH_LATENCY


def _is_valid_voice(assistant_type: str, voice: str) -> bool:
    """Проверка имени голоса для select-провайдеров (gemini/openai/yandex/cascade)."""
    if assistant_type == "gemini":
        return voice in GEMINI_VOICES
    if assistant_type == "openai":
        return voice in OPENAI_VOICES
    if assistant_type == "yandex":
        return voice in YANDEX_VOICES
    if assistant_type == "cascade":
        return voice in CASCADE_VOICES
    return False


def _resolve_voice_assistant(db: Session, agent: AgentConfig):
    """Вернуть связанный голосовой конфиг агента, запрашивая по id (после возможной смены типа)."""
    va_id = agent.get_voice_assistant_id()
    if not va_id:
        return None
    if agent.assistant_type == "gemini":
        return db.query(GeminiAssistantConfig).filter(GeminiAssistantConfig.id == va_id).first()
    if agent.assistant_type == "openai":
        return db.query(AssistantConfig).filter(AssistantConfig.id == va_id).first()
    if agent.assistant_type == "cartesia":
        return db.query(CartesiaAssistantConfig).filter(CartesiaAssistantConfig.id == va_id).first()
    if agent.assistant_type == "yandex":
        return db.query(YandexAssistantConfig).filter(YandexAssistantConfig.id == va_id).first()
    if agent.assistant_type == "cascade":
        return db.query(GrokAssistantConfig).filter(GrokAssistantConfig.id == va_id).first()
    if agent.assistant_type == "fish":
        return db.query(FishAssistantConfig).filter(FishAssistantConfig.id == va_id).first()
    return None


def _voice_set_kb_function(va, enabled: bool) -> None:
    """
    Включает/выключает функцию поиска в базе знаний (search_pinecone) у
    голосового ассистента. Namespace функция получает в runtime из
    AgentConfig.kb_namespace (см. backend/functions/search_pinecone.py), поэтому
    здесь достаточно управлять списком functions.
    """
    if va is None:
        return
    funcs = va.functions
    # Нормализуем к списку [{"name": ..., "description": ...}]
    if isinstance(funcs, dict) and "enabled_functions" in funcs:
        names = list(funcs.get("enabled_functions", []))
        names = [n for n in names if n != "search_pinecone"]
        if enabled:
            names.append("search_pinecone")
        va.functions = {"enabled_functions": names}
        flag_modified(va, "functions")
        return
    items = list(funcs) if isinstance(funcs, list) else []
    items = [f for f in items if (f.get("name") if isinstance(f, dict) else f) != "search_pinecone"]
    if enabled:
        items.append({
            "name": "search_pinecone",
            "description": "Ищет информацию в базе знаний компании (векторный поиск).",
        })
    va.functions = items
    flag_modified(va, "functions")


def _voice_set_connector_function(va, toolkit: str, enabled: bool) -> None:
    """
    Включает/выключает голосовые функции коннектора (например google_calendar →
    google_calendar_create_event/find_events) у голосового ассистента.

    Зеркалит _voice_set_kb_function: функции резолвятся в определения в runtime
    (build_functions_for_openai), а composio_user_id функция берёт из владельца
    ассистента — поэтому здесь достаточно управлять списком functions.
    """
    if va is None:
        return
    names_to_manage = set(composio_service.voice_function_names(toolkit))
    if not names_to_manage:
        return

    funcs = va.functions
    if isinstance(funcs, dict) and "enabled_functions" in funcs:
        names = [n for n in list(funcs.get("enabled_functions", [])) if n not in names_to_manage]
        if enabled:
            names.extend(sorted(names_to_manage))
        va.functions = {"enabled_functions": names}
        flag_modified(va, "functions")
        return

    items = list(funcs) if isinstance(funcs, list) else []
    items = [f for f in items if (f.get("name") if isinstance(f, dict) else f) not in names_to_manage]
    if enabled:
        items.extend(composio_service.TOOLKIT_VOICE_FUNCTIONS.get(toolkit, []))
    va.functions = items
    flag_modified(va, "functions")


# Максимум агентов на одного пользователя (v3.1: было «один на юзера»).
MAX_AGENTS_PER_USER = 3


class AgentCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    assistant_type: str = Field(...)  # "gemini" | "openai" | "cartesia" | "yandex"
    doc_who_am_i: str = Field(..., min_length=1)
    doc_who_we_call: str = Field(..., min_length=1)
    doc_how_we_talk: str = Field(..., min_length=1)
    doc_what_we_offer: str = Field(..., min_length=1)
    doc_rules_and_goals: str = Field(..., min_length=1)
    additional_instructions: Optional[str] = None
    voice_additional_instructions: Optional[str] = None
    inbound_first_phrase: Optional[str] = Field(None, max_length=500)
    working_hours_start: int = Field(default=9, ge=0, le=23)
    working_hours_end: int = Field(default=21, ge=0, le=23)
    orchestrator_model: Optional[str] = None  # default → get_default_model()
    # Голос (gemini/openai/yandex). Для cartesia — cartesia_voice_id + voice_speed,
    # для fish — fish_voice_id + fish_model/fish_latency + voice_speed.
    voice: Optional[str] = None
    cartesia_voice_id: Optional[str] = None
    voice_speed: Optional[float] = Field(None, ge=0.5, le=1.5)
    fish_voice_id: Optional[str] = Field(None, max_length=255)
    fish_model: Optional[str] = None
    fish_latency: Optional[str] = None
    # Яндекс: пауза перед ответом (VAD silence_duration_ms), мс
    silence_duration_ms: Optional[int] = Field(None, ge=YANDEX_SILENCE_MIN_MS, le=YANDEX_SILENCE_MAX_MS)


class AgentUpdateRequest(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=255)
    doc_who_am_i: Optional[str] = None
    doc_who_we_call: Optional[str] = None
    doc_how_we_talk: Optional[str] = None
    doc_what_we_offer: Optional[str] = None
    doc_rules_and_goals: Optional[str] = None
    additional_instructions: Optional[str] = None
    voice_additional_instructions: Optional[str] = None
    inbound_first_phrase: Optional[str] = Field(None, max_length=500)
    working_hours_start: Optional[int] = Field(None, ge=0, le=23)
    working_hours_end: Optional[int] = Field(None, ge=0, le=23)
    is_active: Optional[bool] = None
    default_caller_id: Optional[str] = Field(None, max_length=50)
    webhook_url: Optional[str] = Field(None, max_length=500)
    orchestrator_model: Optional[str] = None
    assistant_type: Optional[str] = None
    # Голос (gemini/openai/yandex). Для cartesia — cartesia_voice_id + voice_speed,
    # для fish — fish_voice_id + fish_model/fish_latency + voice_speed.
    voice: Optional[str] = None
    cartesia_voice_id: Optional[str] = None
    voice_speed: Optional[float] = Field(None, ge=0.5, le=1.5)
    fish_voice_id: Optional[str] = Field(None, max_length=255)
    fish_model: Optional[str] = None
    fish_latency: Optional[str] = None
    # Яндекс: пауза перед ответом (VAD silence_duration_ms), мс
    silence_duration_ms: Optional[int] = Field(None, ge=YANDEX_SILENCE_MIN_MS, le=YANDEX_SILENCE_MAX_MS)


class AgentChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=30000)


class AgentContactCreateRequest(BaseModel):
    name: Optional[str] = None
    phone: str = Field(..., min_length=1, max_length=50)
    company: Optional[str] = None
    position: Optional[str] = None
    notes: Optional[str] = None


class AgentContactUpdateRequest(BaseModel):
    name: Optional[str] = Field(None, max_length=255)
    company: Optional[str] = Field(None, max_length=255)
    position: Optional[str] = Field(None, max_length=255)
    notes: Optional[str] = None


class PublicAccessToggleRequest(BaseModel):
    enabled: bool


class AgentContactStatusRequest(BaseModel):
    status: str = Field(..., min_length=1, max_length=50)


class AgentTaskUpdateRequest(BaseModel):
    """Ручное редактирование задачи из UI (карточка контакта / календарь)."""
    title: Optional[str] = Field(None, min_length=1, max_length=255)
    scheduled_time: Optional[str] = Field(None, description="Новое время звонка (ISO-8601, UTC)")


class AgentTaskCreateRequest(BaseModel):
    """Ручное создание задачи для существующего контакта."""
    title: str = Field(..., min_length=1, max_length=255)
    scheduled_time: str = Field(..., description="Время звонка (ISO-8601, UTC)")


class AgentTaskReviewRequest(BaseModel):
    task_ids: List[uuid.UUID] = Field(..., min_length=1, max_length=1000)
    action: Literal["run", "reschedule", "cancel"]
    interval_minutes: Optional[int] = Field(None, strict=True, ge=1, le=1440)
    scheduled_time: Optional[str] = None


class ImportExecuteRequest(BaseModel):
    preview_token: str = Field(..., min_length=1)
    agent_id: Optional[str] = None
    # True (по умолчанию) — оркестратор проставляет авто-задачу на каждый контакт.
    # False — контакты сохраняются без авто-задач; задача создаётся только для строк,
    # где в файле явно заполнены «Задача» и/или «Когда звонить».
    create_tasks: bool = True


# ============================================================================
# VOICE AGENT SYSTEM PROMPT TEMPLATE
# ============================================================================

VOICE_AGENT_SYSTEM_PROMPT = """Ты голосовой AI-агент компании {company_name}.
Перед каждым звонком ты получаешь задачу и стратегию от оркестратора
в поле custom_greeting — это твоё первое сообщение и контекст звонка.
Говори на русском языке. Будь вежлив, конкретен, не затягивай разговор.
Цель каждого звонка указана в задаче. Следуй стратегии оркестратора.
Если клиент просит перезвонить — уточни удобное время и заверши звонок.
Если клиент отказывается — вежливо попрощайся, не дави."""

ORCHESTRATOR_GENERATION_SYSTEM = """Ты эксперт по созданию AI-агентов для бизнеса.
На основе 5 документов создай системный промпт для AI-оркестратора,
который будет планировать звонки и анализировать их результаты.
Промпт должен быть на русском языке, конкретным и деловым.
Формат: блоки О КОМПАНИИ / ЦЕЛЕВАЯ АУДИТОРИЯ /
СТИЛЬ ОБЩЕНИЯ / ПРОДУКТЫ / ЦЕЛИ И KPI / ПРАВИЛА РАБОТЫ."""


# ============================================================================
# HELPER FUNCTIONS
# ============================================================================


async def _generate_orchestrator_prompt(
    doc_who_am_i: str,
    doc_who_we_call: str,
    doc_how_we_talk: str,
    doc_what_we_offer: str,
    doc_rules_and_goals: str,
    openai_api_key: str
) -> str:
    """Generate orchestrator prompt from 5 onboarding documents using gpt-4o-mini."""
    from openai import AsyncOpenAI

    client = AsyncOpenAI(api_key=openai_api_key)

    user_input = f"""Документ 1 — КТО МЫ:
{doc_who_am_i}

Документ 2 — КОМУ ЗВОНИМ:
{doc_who_we_call}

Документ 3 — КАК ГОВОРИМ:
{doc_how_we_talk}

Документ 4 — ЧТО ПРЕДЛАГАЕМ:
{doc_what_we_offer}

Документ 5 — ПРАВИЛА И ЦЕЛИ:
{doc_rules_and_goals}"""

    response = await client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[
            {"role": "system", "content": ORCHESTRATOR_GENERATION_SYSTEM},
            {"role": "user", "content": user_input}
        ],
        temperature=0.7,
        max_tokens=4000
    )

    return response.choices[0].message.content


def _check_telephony_verified(current_user: User, db: Session):
    """Raise HTTPException(400) if telephony is not verified for the user."""
    child_account = db.query(VoximplantChildAccount).filter(
        VoximplantChildAccount.user_id == current_user.id
    ).first()
    if not child_account or not child_account.is_verified:
        raise HTTPException(status_code=400, detail="telephony_not_verified")


def _check_assistant_keys(assistant_type: str, current_user: User):
    """
    Validate required API keys for the chosen assistant type.

    ✅ v6.0: свой ключ в профиле больше не обязателен — при его отсутствии
    подставляется серверный ключ Voicyfy, а минуты списываются с кошелька.
    Ошибка только если нет ни пользовательского, ни серверного ключа.
    """
    from backend.services import provider_keys
    keys = provider_keys.resolve(current_user, assistant_type)
    if assistant_type in ("openai", "gemini", "cartesia", "yandex", "fish", "cascade") and not keys.available:
        raise HTTPException(status_code=400, detail=f"api_key_required_{assistant_type}")


# Функции, доступные голосовому агенту во время звонка по умолчанию.
# Обе уже зарегистрированы в реестре (backend/functions/): отправка SMS клиенту
# и корректное завершение звонка. Имена резолвятся в определения в runtime
# (build_functions_for_openai). search_pinecone добавляется отдельно при
# создании базы знаний — см. _voice_set_kb_function.
def _default_voice_functions():
    return [
        {"name": "send_sms", "description": "Отправить SMS клиенту во время звонка (адрес, ссылка, код, реквизиты)."},
        {"name": "hangup_call", "description": "Завершить телефонный звонок, когда разговор окончен или по просьбе клиента."},
        {"name": "read_google_sheet", "description": "Прочитать Google-таблицу по ссылке из инструкций (прайс, наличие, расписание) и найти нужные строки."},
        {"name": "api_request", "description": "HTTP-запрос к внешнему API из инструкций (статус заказа, наличие, запись в CRM)."},
    ]


def _voice_function_names(funcs) -> list:
    if isinstance(funcs, dict) and "enabled_functions" in funcs:
        return list(funcs.get("enabled_functions") or [])
    if isinstance(funcs, list):
        return [f.get("name") if isinstance(f, dict) else f for f in funcs]
    return []


def _voice_ensure_function(va, name: str, description: str) -> bool:
    """Добавить функцию голосовому ассистенту, если её нет. True — список изменился."""
    if va is None or name in _voice_function_names(va.functions):
        return False
    funcs = va.functions
    if isinstance(funcs, dict) and "enabled_functions" in funcs:
        va.functions = {**funcs, "enabled_functions": list(funcs.get("enabled_functions") or []) + [name]}
    else:
        items = list(funcs) if isinstance(funcs, list) else []
        va.functions = items + [{"name": name, "description": description}]
    flag_modified(va, "functions")
    return True


def ensure_agent_voice_default_functions(db: Session) -> int:
    """
    Дописывает голосовым ассистентам всех агентов недостающие функции из
    _default_voice_functions (чтение Google-таблиц и api_request появились позже остальных).
    Идемпотентно; вызывается на старте из app.py. Возвращает число изменённых ассистентов.
    """
    changed = 0
    for agent in db.query(AgentConfig).all():
        va = _resolve_voice_assistant(db, agent)
        touched = False
        for f in _default_voice_functions():
            touched = _voice_ensure_function(va, f["name"], f["description"]) or touched
        changed += int(touched)
    if changed:
        db.commit()
    return changed


def _create_voice_assistant(assistant_type: str, name: str, user_id, db,
                            voice=None, cartesia_voice_id=None, voice_speed=None,
                            voice_additional_instructions=None,
                            fish_voice_id=None, fish_model=None, fish_latency=None,
                            silence_duration_ms=None):
    """Create a voice assistant of the given type with the hardcoded base prompt.

    voice — имя голоса для gemini/openai/yandex; для cartesia используются
    cartesia_voice_id и voice_speed, для fish — fish_voice_id, fish_model,
    fish_latency и voice_speed. Если не передано — берутся дефолты.
    voice_additional_instructions — доп.инструкции по поведению в живом звонке,
    дописываются к базовому промпту голосового агента.
    """
    prompt = build_voice_agent_prompt(voice_additional_instructions)
    if assistant_type == "gemini":
        gemini_voice = voice if (voice and _is_valid_voice("gemini", voice)) else DEFAULT_GEMINI_VOICE
        va = GeminiAssistantConfig(
            id=uuid.uuid4(), user_id=user_id, name=f"{name} Voice",
            system_prompt=prompt, voice=gemini_voice, language="ru-RU",
            greeting_message="", is_active=True, is_public=False,
            temperature=0.7, max_tokens=4000,
            functions=_default_voice_functions(),
        )
    elif assistant_type == "openai":
        openai_voice = voice if (voice and _is_valid_voice("openai", voice)) else DEFAULT_OPENAI_VOICE
        va = AssistantConfig(
            id=uuid.uuid4(), user_id=user_id, name=f"{name} Voice",
            system_prompt=prompt, voice=openai_voice, language="ru",
            greeting_message="", is_active=True, is_public=False,
            temperature=0.7, max_tokens=4000,
            functions=_default_voice_functions(),
        )
    elif assistant_type == "cartesia":
        va = CartesiaAssistantConfig(
            id=uuid.uuid4(), user_id=user_id, name=f"{name} Voice",
            system_prompt=prompt, greeting_message="", is_active=True,
            cartesia_voice_id=(cartesia_voice_id or None),
            voice_speed=(voice_speed if voice_speed is not None else 1.0),
            functions=_default_voice_functions(),
        )
    elif assistant_type == "yandex":
        yandex_voice = voice if (voice and _is_valid_voice("yandex", voice)) else DEFAULT_YANDEX_VOICE
        va = YandexAssistantConfig(
            id=uuid.uuid4(), user_id=user_id, name=f"{name} Voice",
            system_prompt=prompt, model=DEFAULT_YANDEX_MODEL,
            voice=yandex_voice, language="ru",
            silence_duration_ms=silence_duration_ms or DEFAULT_YANDEX_SILENCE_MS,
            greeting_message="", is_active=True, is_public=False,
            temperature=0.7, max_tokens=4000,
            functions=_default_voice_functions(),
        )
    elif assistant_type == "cascade":
        # Каскад: GrokAssistantConfig(assistant_type='cascade'), VoxTTS realtime.
        # LLM (gpt-realtime-2.1-mini) на серверном ключе, оплата — кредитами
        # каскада. Поле openrouter_model для каскада справочное: сценарий
        # inbound_cascade/outbound_cascade держит модель у себя в LLM_MODEL.
        cascade_voice = voice if (voice and _is_valid_voice("cascade", voice)) else DEFAULT_CASCADE_VOICE
        va = GrokAssistantConfig(
            id=uuid.uuid4(), user_id=user_id, assistant_type="cascade",
            name=f"{name} Voice", system_prompt=prompt, greeting_message="",
            openrouter_model="openai/gpt-realtime-2.1-mini",
            temperature=0.7, max_tokens=1024,
            tts_provider=CASCADE_TTS_PROVIDER, tts_voice=cascade_voice,
            tts_lang="ru", asr_lang="ru",
            is_active=True, is_public=False, is_telephony_enabled=True,
            functions=_default_voice_functions(),
        )
    elif assistant_type == "fish":
        # Fish: диалог ведёт OpenAI Realtime внутри сценария Voximplant,
        # озвучка идёт через наш прокси синтеза (/ws/fish/tts/{id}) на
        # серверном ключе Fish. Голос — reference_id из библиотеки fish.audio:
        # готовый из FISH_VOICES или свой; пусто — Светлана по умолчанию.
        va = FishAssistantConfig(
            id=uuid.uuid4(), user_id=user_id, name=f"{name} Voice",
            system_prompt=prompt, greeting_message="", is_active=True,
            fish_voice_id=((fish_voice_id or "").strip() or DEFAULT_FISH_VOICE_ID),
            fish_model=_valid_fish_model(fish_model),
            fish_latency=_valid_fish_latency(fish_latency),
            sample_rate=DEFAULT_FISH_SAMPLE_RATE,
            voice_speed=(voice_speed if voice_speed is not None else 1.0),
            llm_model=DEFAULT_FISH_LLM_MODEL, language="ru",
            functions=_default_voice_functions(),
        )
    else:
        raise HTTPException(status_code=400, detail="invalid_assistant_type")
    db.add(va)
    db.flush()
    return va


# Зависимости голосового ассистента, которые надо снять ПЕРЕД его удалением:
# (модель ассистента) → (модель диалогов провайдера, колонка FK в tasks).
# У Cartesia своей таблицы диалогов нет — там None.
_VOICE_ASSISTANT_DEPS = {
    GeminiAssistantConfig: (GeminiConversation, Task.gemini_assistant_id),
    AssistantConfig: (Conversation, Task.assistant_id),
    CartesiaAssistantConfig: (None, Task.cartesia_assistant_id),
    YandexAssistantConfig: (YandexConversation, Task.yandex_assistant_id),
    GrokAssistantConfig: (GrokConversation, Task.cascade_assistant_id),
    # У Fish своей таблицы диалогов нет — звонки пишутся в conversations.
    FishAssistantConfig: (None, Task.fish_assistant_id),
}


_VOICE_MODEL_BY_TYPE = {
    "gemini": GeminiAssistantConfig,
    "openai": AssistantConfig,
    "cartesia": CartesiaAssistantConfig,
    "yandex": YandexAssistantConfig,
    "cascade": GrokAssistantConfig,
    "fish": FishAssistantConfig,
}


def _all_voice_assistant_targets(agent: AgentConfig):
    """[(модель, id)] по всем заполненным FK голосовых ассистентов агента.

    В норме заполнен ровно один FK, но у легаси-агентов (до v3.0) мог остаться
    хвост от прежней схемы — забираем всё, чтобы не плодить сирот.
    """
    pairs = (
        (GeminiAssistantConfig, agent.gemini_assistant_id),
        (AssistantConfig, agent.openai_assistant_id),
        (CartesiaAssistantConfig, agent.cartesia_assistant_id),
        (YandexAssistantConfig, agent.yandex_assistant_id),
        (GrokAssistantConfig, agent.cascade_assistant_id),
        (FishAssistantConfig, agent.fish_assistant_id),
    )
    return [(model_cls, va_id) for model_cls, va_id in pairs if va_id]


def _repoint_agent_tasks(db: Session, old_targets, new_type: str, new_va_id) -> int:
    """Перевести задачи агента со старых голосовых ассистентов на нового.

    Вызывается при смене assistant_type — до удаления старых ассистентов.
    Просто обнулить FK нельзя: планировщик резолвит голосового ассистента
    именно по нему (task_scheduler._get_assistant_info) и без него помечает
    запланированный звонок как FAILED «Assistant not found». Плюс delete_agent
    ищет по этому FK задачи-сироты, чей контакт удалили раньше.
    """
    new_column = _VOICE_ASSISTANT_DEPS[_VOICE_MODEL_BY_TYPE[new_type]][1]
    moved = 0
    for model_cls, va_id in old_targets:
        old_column = _VOICE_ASSISTANT_DEPS[model_cls][1]
        if old_column is new_column:
            continue
        moved += db.query(Task).filter(old_column == va_id).update(
            {old_column: None, new_column: new_va_id}, synchronize_session=False
        )
    db.flush()
    return moved


def _delete_voice_assistant(db: Session, model_cls, va_id, user_id) -> bool:
    """Удалить голосового ассистента агента вместе с его диалогами.

    Диалоги и ссылки из tasks снимаем ЯВНО, а не полагаемся на ON DELETE в БД:
    в старых схемах эти FK могли быть созданы без каскада, и тогда удаление
    падало бы с IntegrityError, откатывая всю транзакцию (агент не удалился бы
    вовсе). Возвращает True, если строка ассистента действительно удалена.
    """
    if not va_id:
        return False

    conv_cls, task_column = _VOICE_ASSISTANT_DEPS[model_cls]

    if conv_cls is not None:
        db.query(conv_cls).filter(conv_cls.assistant_id == va_id).delete(
            synchronize_session=False
        )
    db.query(Task).filter(task_column == va_id).update(
        {task_column: None}, synchronize_session=False
    )

    deleted = db.query(model_cls).filter(
        model_cls.id == va_id,
        model_cls.user_id == user_id,
    ).delete(synchronize_session=False)

    if deleted:
        # voximplant_phone_numbers.assistant_id — колонка без FK, БД её не
        # почистит. Номера, оставшиеся на удалённом ассистенте, отвязываем:
        # иначе телефония показывала бы привязку к несуществующей строке.
        from backend.models.voximplant_child import VoximplantPhoneNumber
        stale = db.query(VoximplantPhoneNumber).filter(
            VoximplantPhoneNumber.assistant_id == va_id
        ).update(
            {
                VoximplantPhoneNumber.assistant_type: None,
                VoximplantPhoneNumber.assistant_id: None,
            },
            synchronize_session=False,
        )
        if stale:
            logger.warning(
                f"[AGENT] Unbound {stale} phone number(s) from deleted assistant {va_id}"
            )

    db.flush()

    logger.info(
        f"[AGENT] Voice assistant {va_id} ({model_cls.__name__}) "
        f"{'deleted' if deleted else 'not found'}"
    )
    return bool(deleted)


def _repoint_agent_phone_numbers(db: Session, agent: AgentConfig,
                                 new_type: str, new_assistant_id) -> list:
    """Перевести номера, привязанные к агенту, на его нового голосового ассистента.

    Вызывается при смене assistant_type. Без этого номер остался бы указывать на
    старого ассистента (которого мы удаляем) — входящие звонки сломались бы.

    Здесь только БД. Правило Voximplant (сценарий зависит от типа:
    inbound_gemini / inbound_cascade / …) пересоздаёт _rebind_agent_rules перед
    самым commit: внешний вызов не откатывается вместе с транзакцией, и при
    ошибке дальше в запросе в Voximplant оставалось правило, которого нет в БД.
    """
    from backend.models.voximplant_child import VoximplantPhoneNumber

    numbers = db.query(VoximplantPhoneNumber).filter(
        VoximplantPhoneNumber.agent_config_id == agent.id
    ).all()
    for num in numbers:
        num.assistant_type = new_type
        num.assistant_id = new_assistant_id

    # Сессия с autoflush=False: сбрасываем новые привязки до того, как удаление
    # старого ассистента пройдётся bulk-запросом по voximplant_phone_numbers.
    db.flush()
    return numbers


async def _rebind_agent_rules(numbers: list, new_type: str) -> None:
    """Пересоздать inbound-правила номеров агента под сценарий нового типа.

    Ошибки Voximplant не роняют смену типа: привязка в БД всё равно обновляется,
    правило можно перевыпустить повторной привязкой номера на странице телефонии.
    """
    # Локальный импорт — telephony импортирует agent-модели, на уровне модуля
    # получилась бы циклическая зависимость.
    from backend.api.telephony import rebind_inbound_rule

    for num in numbers:
        child_account = num.child_account
        if not child_account:
            continue
        try:
            if not await rebind_inbound_rule(child_account, num, new_type, "[AGENT]"):
                logger.error(f"[AGENT] Rule for {num.phone_number} not rebound to {new_type}")
        except Exception as e:
            logger.error(
                f"[AGENT] Voximplant rule update failed for {num.phone_number}: {e}",
                exc_info=True,
            )


def _agent_to_dict(agent: AgentConfig) -> dict:
    """Serialize AgentConfig to dict for API response."""
    voice = agent.get_voice_assistant() if agent.assistant_type else agent.gemini_assistant
    voice_name = voice.name if voice else None

    return {
        "id": str(agent.id),
        "user_id": str(agent.user_id),
        "assistant_type": agent.assistant_type,
        "assistant_id": str(agent.get_voice_assistant_id()) if agent.get_voice_assistant_id() else None,
        "gemini_assistant_id": str(agent.gemini_assistant_id) if agent.gemini_assistant_id else None,
        "openai_assistant_id": str(agent.openai_assistant_id) if agent.openai_assistant_id else None,
        "cartesia_assistant_id": str(agent.cartesia_assistant_id) if agent.cartesia_assistant_id else None,
        "yandex_assistant_id": str(agent.yandex_assistant_id) if agent.yandex_assistant_id else None,
        "cascade_assistant_id": str(agent.cascade_assistant_id) if agent.cascade_assistant_id else None,
        "fish_assistant_id": str(agent.fish_assistant_id) if agent.fish_assistant_id else None,
        "voice_assistant_name": voice_name,
        "gemini_assistant_name": voice_name,  # backward-compat for older frontend
        # Каскад хранит голос в tts_voice; остальные — в voice.
        "voice": getattr(voice, "tts_voice", None) if agent.assistant_type == "cascade" else getattr(voice, "voice", None),
        "cartesia_voice_id": getattr(voice, "cartesia_voice_id", None),
        "voice_speed": getattr(voice, "voice_speed", None),
        # Fish: голос задаётся reference_id из библиотеки fish.audio.
        "fish_voice_id": getattr(voice, "fish_voice_id", None),
        "fish_model": getattr(voice, "fish_model", None),
        "fish_latency": getattr(voice, "fish_latency", None),
        # Яндекс: пауза перед ответом (VAD), мс
        "silence_duration_ms": (
            (getattr(voice, "silence_duration_ms", None) or DEFAULT_YANDEX_SILENCE_MS)
            if agent.assistant_type == "yandex" else None
        ),
        "name": agent.name,
        "is_active": agent.is_active,
        "orchestrator_model": agent.orchestrator_model,
        "orchestrator_prompt": agent.orchestrator_prompt,
        "uses_hardcoded_prompt": agent.uses_hardcoded_prompt,
        "doc_who_am_i": agent.doc_who_am_i,
        "doc_who_we_call": agent.doc_who_we_call,
        "doc_how_we_talk": agent.doc_how_we_talk,
        "doc_what_we_offer": agent.doc_what_we_offer,
        "doc_rules_and_goals": agent.doc_rules_and_goals,
        "additional_instructions": agent.additional_instructions,
        "voice_additional_instructions": agent.voice_additional_instructions,
        "inbound_first_phrase": agent.inbound_first_phrase,
        "working_hours_start": agent.working_hours_start,
        "working_hours_end": agent.working_hours_end,
        "default_caller_id": agent.default_caller_id,
        "webhook_url": agent.webhook_url,
        "has_knowledge_base": agent.has_knowledge_base(),
        "kb_char_count": agent.kb_char_count or 0,
        "kb_name": agent.kb_name,
        "memory_notes_count": len(agent_memory.normalize(agent.memory)["notes"]),
        "created_at": iso_utc(agent.created_at),
        "updated_at": iso_utc(agent.updated_at),
    }


# ============================================================================
# ENDPOINTS — AGENT CRUD
# ============================================================================


def _resolve_agent(db: Session, user: User, agent_id: Optional[str] = None) -> Optional[AgentConfig]:
    """
    Вернуть конкретного агента пользователя.
    Если agent_id задан — ищем именно его (в пределах user_id, чужой → None).
    Иначе — первого по дате создания (обратная совместимость с одним агентом).
    """
    q = db.query(AgentConfig).filter(AgentConfig.user_id == user.id)
    if agent_id:
        return q.filter(AgentConfig.id == agent_id).first()
    return q.order_by(AgentConfig.created_at, AgentConfig.id).first()


@router.get("/list")
def list_agents(
    current_user: User = Depends(get_current_user_flexible),
    db: Session = Depends(get_db)
):
    """Список всех агентов пользователя (для меню выбора агента). JWT или X-Api-Key."""
    agents = (
        db.query(AgentConfig)
        .filter(AgentConfig.user_id == current_user.id)
        .order_by(AgentConfig.created_at.asc())
        .all()
    )
    return {
        "total": len(agents),
        "max_agents": MAX_AGENTS_PER_USER,
        "can_create_more": len(agents) < MAX_AGENTS_PER_USER and current_user.has_agent_access(),
        "has_agent_access": current_user.has_agent_access(),
        "agents": [_agent_to_dict(a) for a in agents],
    }


@router.get("/")
def get_agent(
    agent_id: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user_flexible),
    db: Session = Depends(get_db)
):
    """Get one of the user's AgentConfigs (defaults to the first one)."""
    agent = _resolve_agent(db, current_user, agent_id)

    if not agent:
        raise HTTPException(status_code=404, detail="not_found")

    return _agent_to_dict(agent)


@router.post("/create")
def create_agent(
    body: AgentCreateRequest,
    current_user: User = Depends(get_current_user_flexible),
    db: Session = Depends(get_db)
):
    """Create a new Voicyfy Agent v3.0 (one per user). No gpt-4o-mini generation."""
    # 1. Validate assistant_type
    if body.assistant_type not in VALID_ASSISTANT_TYPES:
        raise HTTPException(status_code=400, detail="invalid_assistant_type")

    # 2. Validate orchestrator_model
    orchestrator_model = body.orchestrator_model or get_default_model()
    if not is_valid_model(orchestrator_model):
        raise HTTPException(status_code=400, detail="invalid_orchestrator_model")
    # Устаревший слаг (напр. google/gemini-3.1-pro) приводим к актуальному —
    # в БД должно лежать только то, что реально существует на OpenRouter.
    orchestrator_model = resolve_slug(orchestrator_model)

    # 3. Telephony must be verified
    _check_telephony_verified(current_user, db)

    # 4. Required API keys for the chosen assistant type
    _check_assistant_keys(body.assistant_type, current_user)

    # 5. До MAX_AGENTS_PER_USER агентов на пользователя
    agents_count = db.query(AgentConfig).filter(
        AgentConfig.user_id == current_user.id
    ).count()
    if agents_count >= MAX_AGENTS_PER_USER:
        raise HTTPException(status_code=400, detail="agent_limit_reached")

    # 5b. Гейтинг доступа к агенту (v3.1): тестовый период / profi / legacy agent.
    #     Если триал уже использован и доступа нет — требуется тариф profi.
    #     Проверяем ДО создания, чтобы не оставлять «висячий» агент при 402.
    if current_user.agent_trial_used and not current_user.has_agent_access():
        raise HTTPException(status_code=402, detail="subscription_required")

    # 6. Create the voice assistant with the hardcoded base prompt
    voice_assistant = _create_voice_assistant(
        body.assistant_type, body.name, current_user.id, db,
        voice=body.voice,
        cartesia_voice_id=body.cartesia_voice_id,
        voice_speed=body.voice_speed,
        voice_additional_instructions=body.voice_additional_instructions,
        fish_voice_id=body.fish_voice_id,
        fish_model=body.fish_model,
        fish_latency=body.fish_latency,
        silence_duration_ms=body.silence_duration_ms,
    )

    # 7. Create the AgentConfig (uses_hardcoded_prompt = TRUE, no orchestrator_prompt)
    agent = AgentConfig(
        id=uuid.uuid4(),
        user_id=current_user.id,
        name=body.name,
        assistant_type=body.assistant_type,
        gemini_assistant_id=voice_assistant.id if body.assistant_type == "gemini" else None,
        openai_assistant_id=voice_assistant.id if body.assistant_type == "openai" else None,
        cartesia_assistant_id=voice_assistant.id if body.assistant_type == "cartesia" else None,
        yandex_assistant_id=voice_assistant.id if body.assistant_type == "yandex" else None,
        cascade_assistant_id=voice_assistant.id if body.assistant_type == "cascade" else None,
        fish_assistant_id=voice_assistant.id if body.assistant_type == "fish" else None,
        is_active=True,
        orchestrator_model=orchestrator_model,
        orchestrator_prompt=None,  # собирается на лету из захардкоженного шаблона
        doc_who_am_i=body.doc_who_am_i,
        doc_who_we_call=body.doc_who_we_call,
        doc_how_we_talk=body.doc_how_we_talk,
        doc_what_we_offer=body.doc_what_we_offer,
        doc_rules_and_goals=body.doc_rules_and_goals,
        additional_instructions=body.additional_instructions,
        voice_additional_instructions=body.voice_additional_instructions,
        inbound_first_phrase=body.inbound_first_phrase,
        working_hours_start=body.working_hours_start,
        working_hours_end=body.working_hours_end,
        uses_hardcoded_prompt=True,
        chat_history=[],
    )
    db.add(agent)
    db.commit()
    db.refresh(agent)

    # 8. Активируем бесплатный trial тарифа agent при ПЕРВОМ создании
    #    (3 дня + 1500 кредитов). Если trial уже был — не выдаём повторно.
    trial_activated = False
    try:
        trial_activated = activate_agent_trial(db, current_user)
        if trial_activated:
            db.refresh(current_user)
    except Exception as e:
        logger.error(f"[AGENT] Trial activation failed for user {current_user.id}: {e}", exc_info=True)

    logger.info(
        f"[AGENT] Created v3 agent '{body.name}' ({body.assistant_type}) for user {current_user.id} "
        f"(trial_activated={trial_activated})"
    )
    result = _agent_to_dict(agent)
    result["trial_activated"] = trial_activated
    result["agent_trial_used"] = bool(current_user.agent_trial_used)
    # Уведомление о тестовом периоде — только на первом агенте. У тех, кто создал
    # агентов до исправления grant_trial, триал включается позже (флаг не ставился),
    # кредиты им начисляются, но «вам доступен тестовый период» им не показываем.
    result["trial_notice"] = trial_activated and agents_count == 0
    return result


@router.put("/")
async def update_agent(
    body: AgentUpdateRequest,
    agent_id: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user_flexible),
    db: Session = Depends(get_db)
):
    """Update the agent's documents and settings."""
    agent = _resolve_agent(db, current_user, agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="not_found")

    update_data = body.dict(exclude_unset=True)

    # ── Смена типа голосового ассистента ──
    new_type = update_data.get("assistant_type")
    rebind_numbers = []
    if new_type and new_type != agent.assistant_type:
        if new_type not in VALID_ASSISTANT_TYPES:
            raise HTTPException(status_code=400, detail="invalid_assistant_type")
        _check_assistant_keys(new_type, current_user)
        # Старых ассистентов запоминаем ДО обнуления FK — после смены типа они
        # никому не нужны и удаляются (иначе копились бы «сироты»: висят в
        # списках провайдера и съедают лимит ассистентов тарифа).
        old_voice_targets = _all_voice_assistant_targets(agent)
        new_voice = _create_voice_assistant(
            new_type, agent.name, current_user.id, db,
            voice_additional_instructions=agent.voice_additional_instructions,
            fish_voice_id=update_data.get("fish_voice_id"),
            fish_model=update_data.get("fish_model"),
            fish_latency=update_data.get("fish_latency"),
            silence_duration_ms=update_data.get("silence_duration_ms"),
        )
        agent.gemini_assistant_id = None
        agent.openai_assistant_id = None
        agent.cartesia_assistant_id = None
        agent.yandex_assistant_id = None
        agent.cascade_assistant_id = None
        agent.fish_assistant_id = None
        if new_type == "gemini":
            agent.gemini_assistant_id = new_voice.id
        elif new_type == "openai":
            agent.openai_assistant_id = new_voice.id
        elif new_type == "cartesia":
            agent.cartesia_assistant_id = new_voice.id
        elif new_type == "yandex":
            agent.yandex_assistant_id = new_voice.id
        elif new_type == "cascade":
            agent.cascade_assistant_id = new_voice.id
        elif new_type == "fish":
            agent.fish_assistant_id = new_voice.id
        agent.assistant_type = new_type
        # Если у агента есть база знаний — переносим функцию поиска на нового
        # голосового ассистента.
        if agent.has_knowledge_base():
            _voice_set_kb_function(new_voice, True)
        # Переносим голосовые функции подключённых коннекторов (Composio) на
        # нового голосового ассистента — иначе при смене типа они терялись бы.
        for _conn in db.query(AgentConnector).filter(
            AgentConnector.agent_config_id == agent.id,
            AgentConnector.status == "connected",
        ).all():
            _voice_set_connector_function(new_voice, _conn.toolkit, True)

        # FK на старых ассистентов уже сняты — сбрасываем это в БД до их удаления.
        db.flush()

        # Запланированные звонки переводим на нового ассистента — иначе после
        # удаления старого планировщик уронил бы их с «Assistant not found».
        moved_tasks = _repoint_agent_tasks(db, old_voice_targets, new_type, new_voice.id)

        # Номера агента переводим на нового ассистента (и на inbound-сценарий
        # нового провайдера), иначе входящие ушли бы к удалённому ассистенту.
        rebind_numbers = _repoint_agent_phone_numbers(db, agent, new_type, new_voice.id)
        rebound = len(rebind_numbers)

        # История звонков (conversations) переезжает к новому голосу до удаления
        # старого: иначе OpenAI-диалоги удалялись, а остальные пропадали со
        # страницы диалогов (она показывает только существующих ассистентов).
        moved_convs = ConversationService.transfer_assistant_conversations(
            db, [_va_id for _model_cls, _va_id in old_voice_targets], new_voice.id
        )

        for _model_cls, _va_id in old_voice_targets:
            _delete_voice_assistant(db, _model_cls, _va_id, current_user.id)

        logger.info(
            f"[AGENT] Switched assistant_type to {new_type} for user {current_user.id} "
            f"(old voice assistants removed: {len(old_voice_targets)}, "
            f"tasks moved: {moved_tasks}, phones rebound: {rebound}, conversations moved: {moved_convs})"
        )

    # ── Смена модели оркестратора ──
    if "orchestrator_model" in update_data and update_data["orchestrator_model"]:
        if not is_valid_model(update_data["orchestrator_model"]):
            raise HTTPException(status_code=400, detail="invalid_orchestrator_model")
        agent.orchestrator_model = resolve_slug(update_data["orchestrator_model"])

    docs_changed = False
    doc_fields = ['doc_who_am_i', 'doc_who_we_call', 'doc_how_we_talk',
                  'doc_what_we_offer', 'doc_rules_and_goals']

    for field in doc_fields:
        if field in update_data and update_data[field] is not None:
            setattr(agent, field, update_data[field])
            docs_changed = True

    for field in ['name', 'additional_instructions', 'voice_additional_instructions',
                  'inbound_first_phrase',
                  'working_hours_start', 'working_hours_end', 'default_caller_id',
                  'webhook_url']:
        if field in update_data:
            setattr(agent, field, update_data[field])

    # ── Инструкции голосового агента: пересобираем system_prompt ассистента ──
    if 'voice_additional_instructions' in update_data:
        va = _resolve_voice_assistant(db, agent)
        if va is not None:
            va.system_prompt = build_voice_agent_prompt(agent.voice_additional_instructions)

    # ── Голос: пишем в связанный голосовой конфиг ──
    voice_touched = any(k in update_data for k in (
        "voice", "cartesia_voice_id", "voice_speed",
        "fish_voice_id", "fish_model", "fish_latency",
        "silence_duration_ms",
    ))
    if voice_touched:
        va = _resolve_voice_assistant(db, agent)
        if va is not None:
            if agent.assistant_type in ("gemini", "openai", "yandex"):
                new_voice = update_data.get("voice")
                if new_voice:
                    if not _is_valid_voice(agent.assistant_type, new_voice):
                        raise HTTPException(status_code=400, detail="invalid_voice")
                    va.voice = new_voice
                if agent.assistant_type == "yandex" and update_data.get("silence_duration_ms"):
                    va.silence_duration_ms = update_data["silence_duration_ms"]
            elif agent.assistant_type == "cascade":
                # Каскад хранит голос в tts_voice (VoxTTS), не в .voice.
                new_voice = update_data.get("voice")
                if new_voice:
                    if not _is_valid_voice("cascade", new_voice):
                        raise HTTPException(status_code=400, detail="invalid_voice")
                    va.tts_voice = new_voice
            elif agent.assistant_type == "cartesia":
                if "cartesia_voice_id" in update_data:
                    va.cartesia_voice_id = update_data["cartesia_voice_id"] or None
                if update_data.get("voice_speed") is not None:
                    va.voice_speed = update_data["voice_speed"]
            elif agent.assistant_type == "fish":
                if "fish_voice_id" in update_data:
                    va.fish_voice_id = (update_data["fish_voice_id"] or "").strip() or DEFAULT_FISH_VOICE_ID
                if update_data.get("fish_model"):
                    va.fish_model = _valid_fish_model(update_data["fish_model"])
                if update_data.get("fish_latency"):
                    va.fish_latency = _valid_fish_latency(update_data["fish_latency"])
                if update_data.get("voice_speed") is not None:
                    va.voice_speed = update_data["voice_speed"]
                # Мозг диалога не настраивается — приводим запись к константе.
                va.llm_model = DEFAULT_FISH_LLM_MODEL

    # ── Регенерация промпта через gpt-4o-mini — ТОЛЬКО для старых агентов ──
    if docs_changed and not agent.uses_hardcoded_prompt:
        if not current_user.openai_api_key:
            raise HTTPException(status_code=400, detail="openai_key_required")
        try:
            agent.orchestrator_prompt = await _generate_orchestrator_prompt(
                doc_who_am_i=agent.doc_who_am_i or "",
                doc_who_we_call=agent.doc_who_we_call or "",
                doc_how_we_talk=agent.doc_how_we_talk or "",
                doc_what_we_offer=agent.doc_what_we_offer or "",
                doc_rules_and_goals=agent.doc_rules_and_goals or "",
                openai_api_key=current_user.openai_api_key
            )
        except Exception as e:
            logger.error(f"[AGENT] Failed to regenerate prompt: {e}")
            raise HTTPException(status_code=500, detail=f"prompt_generation_failed: {str(e)}")

    # Правила Voximplant — последним шагом перед commit: проверки выше могут
    # уронить запрос, а созданное в Voximplant правило с транзакцией не откатится.
    if rebind_numbers:
        await _rebind_agent_rules(rebind_numbers, new_type)

    active = update_data.get("is_active")
    if active is not None:
        # Состояние и граница видны планировщику с одного коммита. Повтор PUT с true
        # для уже активного агента границу не передвигает.
        db.refresh(agent, attribute_names=["is_active", "tasks_activated_at"], with_for_update=True)
        if active and not agent.is_active:
            agent.tasks_activated_at = now_utc()
        agent.is_active = active

    db.commit()
    db.refresh(agent)

    logger.info(f"[AGENT] Updated agent for user {current_user.id}")
    return _agent_to_dict(agent)


def _release_telegram_account(agent_id: str, session_encrypted: Optional[str]) -> None:
    """Удалённый агент: закрыть окно QR-входа и разлогинить личный Telegram (best-effort, фоном)."""
    from backend.core.loop_bridge import spawn_in_loop
    from backend.services import telegram_user_service as tg_user
    try:
        spawn_in_loop(tg_user.qr_cancel(agent_id))
        if session_encrypted:
            spawn_in_loop(tg_user.logout(tg_user.decrypt_session(session_encrypted)))
    except Exception as e:
        logger.warning(f"[AGENT] Telegram account release failed for agent {agent_id}: {e}")


@router.delete("/")
def delete_agent(
    agent_id: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Полное удаление ОДНОГО агента и связанных с ним данных:
    - tasks этого агента: и по его контактам, и по его голосовому ассистенту
      (вторые — «сироты» задач, чей контакт удалили раньше)
    - agent_calls и agent_contacts (каскадятся через FK AgentConfig)
    - отвязка телефонных номеров агента (номера остаются у пользователя)
    - AgentConfig
    - голосовой ассистент(ы), привязанные именно к этому агенту, вместе с их
      диалогами
    """
    agent = _resolve_agent(db, current_user, agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="not_found")

    summary = {"tasks": 0, "voice_assistants": 0, "phone_numbers_unbound": 0}

    try:
        # id контактов этого агента — чтобы удалить только его задачи,
        # не задев задачи других агентов того же пользователя.
        contact_ids = [
            row[0] for row in db.query(AgentContact.id).filter(
                AgentContact.agent_config_id == agent.id
            ).all()
        ]

        # 0. Считаем SCHEDULED-задачи этого агента ДО удаления — для журнала.
        #
        # Задача принадлежит агенту, если она указывает на его контакт ИЛИ на
        # его голосового ассистента. Второе условие обязательно: у задачи,
        # чей контакт удалили раньше, agent_contact_id обнуляется
        # (FK ondelete=SET NULL), и по контактам её уже не найти — а FK на
        # ассистента у неё остаётся и блокирует удаление ассистента.
        task_ownership = []
        if contact_ids:
            task_ownership.append(Task.agent_contact_id.in_(contact_ids))
        for column, va_id in (
            (Task.gemini_assistant_id, agent.gemini_assistant_id),
            (Task.assistant_id, agent.openai_assistant_id),
            (Task.cartesia_assistant_id, agent.cartesia_assistant_id),
            (Task.yandex_assistant_id, agent.yandex_assistant_id),
            (Task.cascade_assistant_id, agent.cascade_assistant_id),
            (Task.fish_assistant_id, agent.fish_assistant_id),
        ):
            if va_id:
                task_ownership.append(column == va_id)

        task_filter = [
            Task.user_id == current_user.id,
            Task.is_agent_task == True,
            or_(*task_ownership) if task_ownership else false(),
        ]

        scheduled_count = db.query(Task).filter(
            *task_filter, Task.status == TaskStatus.SCHEDULED,
        ).count()

        # Логируем факт удаления агента (баланс кредитов НЕ меняется).
        from backend.models.credit_transaction import CreditTransaction, CreditTransactionType
        db.add(CreditTransaction(
            user_id=current_user.id,
            type=CreditTransactionType.MANUAL_ADJUST.value,
            amount=0,
            balance_after=current_user.credits_balance or 0,
            ref_type="agent_deleted",
            ref_id=agent.id,
            notes=(
                f"Agent {agent.id} deleted by user. Tasks cancelled: {scheduled_count}. "
                f"Credits balance preserved: {current_user.credits_balance}."
            ),
        ))

        # 1. tasks этого агента ПЕРВЫМИ (иначе ON DELETE SET NULL осиротит их).
        #    Тот же фильтр принадлежности, что и при подсчёте выше.
        summary["tasks"] = db.query(Task).filter(*task_filter).delete(
            synchronize_session=False
        )

        # 2. Голосовые ассистенты, привязанные именно к этому агенту.
        va_targets = _all_voice_assistant_targets(agent)

        # 3. Отвязываем номера агента ДО его удаления. FK agent_config_id и так
        #    обнулится каскадом (ON DELETE SET NULL), но assistant_type/assistant_id
        #    в voximplant_phone_numbers — обычные колонки без FK: без явной
        #    очистки номер остался бы висеть на удалённом голосовом ассистенте,
        #    и входящие на него ломались бы.
        #    vox_rule_id намеренно НЕ трогаем: правило переиспользуется при
        #    следующей привязке номера (telephony пересоздаёт его только если
        #    vox_rule_id заполнен).
        from backend.models.voximplant_child import VoximplantPhoneNumber
        agent_numbers = db.query(VoximplantPhoneNumber).filter(
            VoximplantPhoneNumber.agent_config_id == agent.id
        ).all()
        for num in agent_numbers:
            num.assistant_type = None
            num.assistant_id = None
            num.first_phrase = None
            num.agent_config_id = None
        summary["phone_numbers_unbound"] = len(agent_numbers)

        # Сессию личного Telegram запоминаем до удаления (строка уйдёт каскадом),
        # чтобы после коммита разлогинить её: иначе в Telegram → Устройства
        # остаётся висеть сессия сервера.
        from backend.models.agent_telegram_account import AgentTelegramAccount
        tg_row = db.query(AgentTelegramAccount).filter(
            AgentTelegramAccount.agent_config_id == agent.id
        ).first()
        tg_session_encrypted = (
            tg_row.session_encrypted
            if tg_row and tg_row.status in ("connected", "pending_password") else None
        )
        deleted_agent_id = str(agent.id)

        # 4. AgentConfig — каскадом уносит agent_contacts и agent_calls.
        db.delete(agent)
        db.flush()

        summary["voice_assistants"] = sum(
            _delete_voice_assistant(db, model_cls, va_id, current_user.id)
            for model_cls, va_id in va_targets
        )

        db.commit()
    except Exception as e:
        db.rollback()
        logger.error(f"[AGENT] Delete failed for user {current_user.id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"delete_failed: {str(e)}")

    _release_telegram_account(deleted_agent_id, tg_session_encrypted)

    logger.info(
        f"[AGENT] Fully deleted agent for user {current_user.id}: "
        f"{summary['tasks']} tasks, {summary['voice_assistants']} voice assistants, "
        f"{summary['phone_numbers_unbound']} phone numbers unbound"
    )
    return {"detail": "deleted", "summary": summary}


# ============================================================================
# ENDPOINTS — KNOWLEDGE BASE (Pinecone vector DB)
# ============================================================================


# Максимальный размер базы знаний агента (символов) на Pinecone; на собственном
# хранилище (KB_BACKEND=pgvector) — kb_store.MAX_CHARS, см. _kb_max_chars.
MAX_KB_CHARS = 200_000


def _kb_max_chars() -> int:
    from backend.services import kb_store
    return kb_store.max_chars(MAX_KB_CHARS)


class KnowledgeBaseRequest(BaseModel):
    content: str = Field(..., min_length=1)
    name: Optional[str] = Field(None, max_length=100)


def _kb_status_dict(agent: AgentConfig, with_content: bool = False) -> dict:
    """Статус базы знаний. Текст (до 2 млн символов) — только по явному запросу:
    kb_content — deferred-колонка, без with_content она из БД не читается."""
    data = {
        "has_knowledge_base": agent.has_knowledge_base(),
        "namespace": agent.kb_namespace,
        "char_count": agent.kb_char_count or 0,
        "name": agent.kb_name,
        "max_chars": _kb_max_chars(),
        "updated_at": iso_utc(agent.kb_updated_at),
    }
    if with_content:
        data["content"] = agent.kb_content or ""
    return data


@router.get("/knowledge-base")
def get_agent_knowledge_base(
    agent_id: Optional[str] = Query(None),
    with_content: bool = Query(False),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Статус базы знаний агента; with_content=true — вместе с текстом (для редактора)."""
    agent = _resolve_agent(db, current_user, agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="not_found")
    return _kb_status_dict(agent, with_content=with_content)


@router.post("/knowledge-base")
async def upsert_agent_knowledge_base(
    body: KnowledgeBaseRequest,
    agent_id: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Создать или обновить базу знаний агента.

    Эмбеддинги считаются на системном ключе OPENAI_API_KEY (оркестратор v3
    работает на кредитах). Namespace переиспользуется при обновлении.
    """
    import os
    from backend.services.pinecone_service import PineconeService

    agent = _resolve_agent(db, current_user, agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="not_found")

    from backend.services import kb_store
    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key and not kb_store.enabled():
        raise HTTPException(status_code=500, detail="openai_key_not_configured")

    content = body.content.strip()
    if not content:
        raise HTTPException(status_code=400, detail="empty_content")
    if len(content) > _kb_max_chars():
        raise HTTPException(status_code=400, detail="kb_too_large")

    try:
        namespace, char_count = await PineconeService.create_or_update_knowledge_base(
            content=content,
            api_key=api_key,
            namespace=agent.kb_namespace,
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"[AGENT-KB] create/update failed: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"knowledge_base_failed: {e}")

    agent.kb_namespace = namespace
    agent.kb_char_count = char_count
    agent.kb_content = content
    agent.kb_name = body.name or agent.kb_name
    agent.kb_updated_at = datetime.utcnow()

    # Включаем функцию поиска у голосового ассистента (живой звонок).
    _voice_set_kb_function(_resolve_voice_assistant(db, agent), True)

    db.commit()
    db.refresh(agent)
    logger.info(f"[AGENT-KB] Knowledge base saved for agent {agent.id} (ns={namespace}, {char_count} chars)")
    return {"success": True, **_kb_status_dict(agent)}


@router.delete("/knowledge-base")
async def delete_agent_knowledge_base(
    agent_id: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Удалить базу знаний агента (из Pinecone и из БД) и выключить поиск у голоса."""
    from backend.services.pinecone_service import PineconeService

    agent = _resolve_agent(db, current_user, agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="not_found")

    if agent.kb_namespace:
        try:
            await PineconeService.delete_knowledge_base(agent.kb_namespace)
        except Exception as e:
            logger.warning(f"[AGENT-KB] Pinecone delete failed (continuing): {e}")

    agent.kb_namespace = None
    agent.kb_char_count = 0
    agent.kb_content = None
    agent.kb_name = None
    agent.kb_updated_at = None

    _voice_set_kb_function(_resolve_voice_assistant(db, agent), False)

    db.commit()
    db.refresh(agent)
    logger.info(f"[AGENT-KB] Knowledge base deleted for agent {agent.id}")
    return {"success": True, **_kb_status_dict(agent)}


# ============================================================================
# ENDPOINTS — AGENT MEMORY (блокнот оркестратора)
# ============================================================================
# Память самого агента: заметки с id по секциям instructions / observations /
# plans. Агент ведёт её инструментом update_agent_memory, владелец — отсюда.
# Все мутации — точечные, под FOR UPDATE (agent_memory.lock_and_apply).


class MemoryNoteCreate(BaseModel):
    section: str = Field(..., description="instructions | observations | plans")
    text: str = Field(..., min_length=1, max_length=agent_memory.MAX_NOTE_CHARS)


class MemoryNoteUpdate(BaseModel):
    text: str = Field(..., min_length=1, max_length=agent_memory.MAX_NOTE_CHARS)
    section: Optional[str] = Field(None, description="instructions | observations | plans")


def _memory_report_or_400(report: dict) -> dict:
    """Точечная операция не применилась → 400 с причиной из отчёта."""
    if report.get("error"):
        raise HTTPException(status_code=404 if report["error"] == "agent_not_found" else 400, detail=report["error"])
    if report.get("errors") and not (report.get("added") or report.get("updated") or report.get("deleted")):
        err = report["errors"][0]
        raise HTTPException(status_code=400, detail=err.get("error", "memory_error"))
    return report


@router.get("/memory")
def get_agent_memory(
    agent_id: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user_flexible),
    db: Session = Depends(get_db),
):
    """Память агента целиком (заметки по секциям + лимиты). JWT или X-Api-Key."""
    agent = _resolve_agent(db, current_user, agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="not_found")
    return agent_memory.to_api(agent.memory)


@router.post("/memory")
def add_agent_memory_note(
    body: MemoryNoteCreate,
    agent_id: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user_flexible),
    db: Session = Depends(get_db),
):
    """Владелец добавляет заметку (source=owner). JWT или X-Api-Key."""
    agent = _resolve_agent(db, current_user, agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="not_found")
    if body.section not in agent_memory.SECTION_KEYS:
        raise HTTPException(status_code=400, detail="bad_section")
    report = agent_memory.lock_and_apply(
        db, agent.id, add=[{"section": body.section, "text": body.text}], source="owner"
    )
    _memory_report_or_400(report)
    db.refresh(agent)
    return {"success": True, "added": report["added"], **agent_memory.to_api(agent.memory)}


@router.put("/memory/{note_id}")
def update_agent_memory_note(
    note_id: str,
    body: MemoryNoteUpdate,
    agent_id: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user_flexible),
    db: Session = Depends(get_db),
):
    """Владелец правит текст (и при желании секцию) одной заметки. JWT или X-Api-Key."""
    agent = _resolve_agent(db, current_user, agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="not_found")
    if body.section is not None and body.section not in agent_memory.SECTION_KEYS:
        raise HTTPException(status_code=400, detail="bad_section")
    item = {"id": note_id, "text": body.text}
    if body.section:
        item["section"] = body.section
    report = agent_memory.lock_and_apply(db, agent.id, update=[item], source="owner")
    _memory_report_or_400(report)
    db.refresh(agent)
    return {"success": True, **agent_memory.to_api(agent.memory)}


@router.delete("/memory/{note_id}")
def delete_agent_memory_note(
    note_id: str,
    agent_id: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user_flexible),
    db: Session = Depends(get_db),
):
    """Удалить одну заметку. JWT или X-Api-Key."""
    agent = _resolve_agent(db, current_user, agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="not_found")
    report = agent_memory.lock_and_apply(db, agent.id, delete=[note_id], source="owner")
    _memory_report_or_400(report)
    db.refresh(agent)
    return {"success": True, **agent_memory.to_api(agent.memory)}


@router.delete("/memory")
def clear_agent_memory(
    agent_id: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Очистить память агента целиком (все секции). Только JWT: по API-ключу массовое удаление закрыто."""
    agent = _resolve_agent(db, current_user, agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="not_found")
    ids = [n["id"] for n in agent_memory.normalize(agent.memory)["notes"]]
    if ids:
        agent_memory.lock_and_apply(db, agent.id, delete=ids, source="owner")
        db.refresh(agent)
    logger.info(f"[AGENT-MEMORY] Cleared memory of agent {agent.id} ({len(ids)} notes) by owner")
    return {"success": True, **agent_memory.to_api(agent.memory)}


# ============================================================================
# ENDPOINTS — CHAT (ChatOrchestrator with tools)
# ============================================================================


@router.post("/chat")
async def agent_chat(
    body: AgentChatRequest,
    agent_id: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Text chat with the agent. v3 → OpenRouter, v2 (legacy) → OpenAI Responses API."""
    agent = _resolve_agent(db, current_user, agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="not_found")

    # Legacy agents still need the user's OpenAI key
    if not agent.uses_hardcoded_prompt and not current_user.openai_api_key:
        raise HTTPException(status_code=400, detail="openai_key_required")

    from backend.services.agent_orchestrator import ChatOrchestrator

    try:
        orchestrator = ChatOrchestrator()
        result = await orchestrator.run(
            message=body.message,
            agent_config=agent,
            user=current_user,
            db=db,
        )
    except SubscriptionExpiredError:
        raise HTTPException(status_code=402, detail="subscription_expired")
    except SubscriptionRequiredError:
        raise HTTPException(status_code=402, detail="subscription_required")
    except InsufficientCreditsError as e:
        raise HTTPException(status_code=402, detail={
            "error": "insufficient_credits",
            "required": e.required,
            "available": e.available,
        })
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"[AGENT] Chat error: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"chat_error: {str(e)}")

    return {
        "reply": result["reply"],
        "timestamp": datetime.utcnow().isoformat(),
        "debug_log": result.get("debug_log", []),
    }


@router.post("/chat/stream")
async def agent_chat_stream(
    body: AgentChatRequest,
    agent_id: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Streaming text chat (NDJSON) with live tool progress + token-by-token reply.
    Only v3 (hardcoded-prompt) agents stream. Legacy v2 → 409, the front falls
    back to the non-streaming /chat endpoint.
    """
    agent = _resolve_agent(db, current_user, agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="not_found")

    # Legacy v2 agents don't stream — tell the front to use /chat fallback.
    if not getattr(agent, "uses_hardcoded_prompt", False):
        if not current_user.openai_api_key:
            raise HTTPException(status_code=400, detail="openai_key_required")
        raise HTTPException(status_code=409, detail="streaming_not_supported")

    # Subscription/credit precheck BEFORE the stream starts, so 402 returns as
    # an HTTP status (after 200 starts we could only emit an in-stream error).
    try:
        await asyncio.to_thread(CreditService.precheck, db, current_user)
    except SubscriptionExpiredError:
        raise HTTPException(status_code=402, detail="subscription_expired")
    except SubscriptionRequiredError:
        raise HTTPException(status_code=402, detail="subscription_required")
    except InsufficientCreditsError as e:
        raise HTTPException(status_code=402, detail={
            "error": "insufficient_credits",
            "required": e.required,
            "available": e.available,
        })

    from backend.services.agent_orchestrator import ChatOrchestrator
    orchestrator = ChatOrchestrator()
    release_db_connection(db)  # ответ стримится десятки секунд — соединение не держим

    async def event_gen():
        try:
            async for ev in orchestrator.run_stream(body.message, agent, current_user, db):
                yield json.dumps(ev, ensure_ascii=False) + "\n"
        except (SubscriptionExpiredError, SubscriptionRequiredError, InsufficientCreditsError):
            # precheck already ran above; this path means a late check — surface in-stream.
            yield json.dumps({"type": "error", "detail": "payment_required", "code": 402}, ensure_ascii=False) + "\n"
        except Exception as e:
            logger.error(f"[AGENT] stream error: {e}", exc_info=True)
            yield json.dumps({"type": "error", "detail": f"chat_error: {e}"}, ensure_ascii=False) + "\n"

    return StreamingResponse(
        event_gen(),
        media_type="application/x-ndjson",
        headers={"X-Accel-Buffering": "no", "Cache-Control": "no-cache"},
    )


@router.post("/transcribe")
async def agent_transcribe(
    file: UploadFile = File(...),
    agent_id: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Распознавание речи (STT) для веб-чата. Принимает аудио-файл (webm/mp4/ogg/…),
    возвращает {"text": ...}. Отдельно за STT кредиты не списываются — тарифицируется
    последующий ответ агента в /chat[/stream].
    """
    audio = await file.read()
    if not audio:
        raise HTTPException(status_code=400, detail="empty_audio")
    if len(audio) > 25 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="audio_too_large")

    from backend.services.transcription_service import TranscriptionService
    text = await TranscriptionService.transcribe(
        audio,
        filename=file.filename or "audio.webm",
        content_type=file.content_type or "audio/webm",
    )
    if text is None:
        raise HTTPException(status_code=502, detail="transcription_failed")
    return {"text": text}


@router.post("/chat/clear")
def agent_chat_clear(
    agent_id: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Очистить историю веб-чата агента — каждый новый диалог начинается с нуля.

    Затрагивает только UI-чат (agent_config.chat_history). Telegram-история
    хранится отдельно (telegram_history) и не трогается.
    """
    agent = _resolve_agent(db, current_user, agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="not_found")

    agent.chat_history = []
    db.commit()
    return {"ok": True}


# ============================================================================
# ENDPOINTS — PUBLIC HTTP CHANNEL (приём заявок «сервер-к-серверу»)
# ============================================================================
# Внешний бэкенд (форма сайта, CRM, и т.п.) шлёт запрос с секретным ключом
# агента — запрос попадает в ChatOrchestrator (stateless), агент сам решает,
# что делать: создать контакт, поставить звонок, ответить на вопрос.
#
# Управление ключом — авторизованные эндпоинты /public-access* (для владельца).
# Сам приём — публичный POST /public/{agent_id}/message (без JWT, по ключу).
# ============================================================================


def _public_endpoint_url(agent_id) -> str:
    base = (settings.HOST_URL or settings.PUBLIC_BASE_URL or "").rstrip("/")
    return f"{base}/api/agent/public/{agent_id}/message"


def _public_access_dict(agent: AgentConfig) -> dict:
    """Статус публичного канала для настроек владельца (ключ показываем полностью)."""
    return {
        "enabled": bool(agent.public_enabled),
        "has_key": bool(agent.public_api_key),
        "api_key": agent.public_api_key,
        "endpoint_url": _public_endpoint_url(agent.id),
        "agent_id": str(agent.id),
    }


def _extract_api_key(request: Request) -> Optional[str]:
    """Достаём ключ из X-Api-Key, Authorization: Bearer <key> или ?key=."""
    key = request.headers.get("X-Api-Key") or request.headers.get("x-api-key")
    if key:
        return key.strip()
    auth = request.headers.get("Authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return request.query_params.get("key")


def _coerce_public_message(payload) -> str:
    """
    Свернуть произвольное тело запроса в текстовое сообщение для оркестратора.
    - строка → как есть;
    - dict с полем message/text/... → берём его (+ остальные поля контекстом);
    - dict без текстового поля → перечисляем «ключ: значение»;
    - иное → JSON.
    """
    if payload is None:
        return ""
    if isinstance(payload, str):
        return payload.strip()
    if isinstance(payload, dict):
        for key in ("message", "text", "msg", "query", "content", "comment"):
            v = payload.get(key)
            if isinstance(v, str) and v.strip():
                extras = {
                    k: val for k, val in payload.items()
                    if k != key and val not in (None, "", [], {})
                }
                if extras:
                    lines = [v.strip(), "", "Дополнительные данные:"]
                    lines += [f"- {k}: {val}" for k, val in extras.items()]
                    return "\n".join(lines)
                return v.strip()
        lines = [f"- {k}: {val}" for k, val in payload.items() if val not in (None, "", [], {})]
        return ("Новая заявка:\n" + "\n".join(lines)) if lines else ""
    return json.dumps(payload, ensure_ascii=False)


@router.get("/public-access")
def get_public_access(
    agent_id: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Статус публичного канала (URL + ключ) для настроек агента."""
    agent = _resolve_agent(db, current_user, agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="agent_not_found")
    return _public_access_dict(agent)


@router.post("/public-access/regenerate")
def regenerate_public_key(
    agent_id: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Сгенерировать (или перевыпустить) секретный ключ. Старый ключ перестаёт работать."""
    agent = _resolve_agent(db, current_user, agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="agent_not_found")
    agent.public_api_key = secrets.token_urlsafe(32)
    if not agent.public_enabled:
        agent.public_enabled = True
    db.commit()
    db.refresh(agent)
    logger.info(f"[AGENT-PUBLIC] Regenerated key for agent {agent.id}")
    return _public_access_dict(agent)


@router.put("/public-access")
def toggle_public_access(
    body: PublicAccessToggleRequest,
    agent_id: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Включить/выключить публичный канал. При первом включении ключ создаётся автоматически."""
    agent = _resolve_agent(db, current_user, agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="agent_not_found")
    agent.public_enabled = bool(body.enabled)
    if agent.public_enabled and not agent.public_api_key:
        agent.public_api_key = secrets.token_urlsafe(32)
    db.commit()
    db.refresh(agent)
    return _public_access_dict(agent)


# ============================================================================
# ENDPOINTS — CONNECTORS (Composio: Google Calendar, Gmail)
# ============================================================================

def _connectors_base_url() -> str:
    """Публичный базовый URL для callback'а OAuth (без хвостового слэша)."""
    base = settings.PUBLIC_BASE_URL or settings.HOST_URL or ""
    return base.rstrip("/")


def _toolkit_label(toolkit: str) -> str:
    return {"google_calendar": "Google Календарь", "gmail": "Gmail"}.get(toolkit, toolkit)


def _connectors_status(db: Session, agent: AgentConfig) -> dict:
    """Сводка по коннекторам агента для UI."""
    rows = {
        r.toolkit: r
        for r in db.query(AgentConnector).filter(
            AgentConnector.agent_config_id == agent.id
        ).all()
    }
    items = []
    for toolkit in CONNECTOR_TOOLKITS:
        row = rows.get(toolkit)
        items.append({
            "toolkit": toolkit,
            "label": _toolkit_label(toolkit),
            "available": composio_service.toolkit_available(toolkit),
            "status": row.status if row else "disconnected",
            "connected": bool(row and row.is_connected()),
            "connected_email": row.connected_email if row else None,
        })
    return {"configured": composio_service.is_configured(), "connectors": items}


async def _reconcile_connectors(db: Session, agent: AgentConfig) -> None:
    """
    Сверить «подключённые» строки агента с реальным состоянием в Composio, чтобы
    UI не показывал зелёным то, что по факту не работает (главная причина бага
    «в UI подключено, агент говорит не подключён»).

    Для каждой строки (по состоянию в Composio через LIST):
      • есть Active-аккаунт → строка должна быть connected: чиним статус
        (pending/error→connected, частый кейс «OAuth прошёл, но callback не
        подтвердил») и/или устаревший connected_account_id, возвращаем голос;
      • Active-аккаунта нет, а строка была connected → error + снять голос +
        снести висячие аккаунты в Composio (чтобы reconnect был с нуля);
      • Composio недоступен (ok=False) → не трогаем ничего.
    Best-effort, под кешем верификации — сеть дёргается не на каждый рендер.
    """
    if not composio_service.is_configured():
        return
    # Берём ВСЕ строки:
    #   • connected — могли «протухнуть» (downgrade → error);
    #   • error/pending — в Composio мог появиться Active-аккаунт (часто: OAuth
    #     завершился, но старый callback не подтвердил строку) → авто-восстановление.
    # pending НЕ понижаем (там может идти живой OAuth), только восстанавливаем вверх.
    rows = db.query(AgentConnector).filter(
        AgentConnector.agent_config_id == agent.id,
        AgentConnector.status.in_(("connected", "error", "pending")),
    ).all()
    if not rows:
        return

    changed = False
    for row in rows:
        composio_user_id = row.composio_user_id or composio_service.composio_user_id_for_agent(agent.id)
        try:
            state = await composio_service.connection_state(composio_user_id, row.toolkit)
            if not state.get("ok"):
                # Composio недоступен — НЕ трогаем статус (иначе временный сбой
                # отключил бы рабочий коннектор). Попробуем в следующий раз.
                continue

            active_id = state.get("active_id")
            if active_id:
                # Активный аккаунт есть → должно быть connected. Чиним статус и/или
                # устаревший указатель, при восстановлении возвращаем голосовые функции.
                prev_status = row.status
                if prev_status != "connected" or row.connected_account_id != active_id:
                    row.status = "connected"
                    row.connected_account_id = active_id
                    if state.get("email"):
                        row.connected_email = state["email"]
                    changed = True
                    if prev_status != "connected":
                        try:
                            va = _resolve_voice_assistant(db, agent)
                            _voice_set_connector_function(va, row.toolkit, True)
                            logger.info(f"[AGENT-CONNECTORS] reconcile: {row.toolkit} agent={agent.id} {prev_status}→connected (recovered)")
                        except Exception as e:
                            logger.warning(f"[AGENT-CONNECTORS] reconcile voice restore failed: {e}")
                continue

            # Список получен, активного аккаунта нет. Понижаем/чистим ТОЛЬКО строки,
            # что числились connected. error/pending не трогаем (для error уже всё
            # сделано, у pending может идти живой OAuth) — и не дёргаем сеть зря.
            if row.status == "connected":
                row.status = "error"
                changed = True
                try:
                    va = _resolve_voice_assistant(db, agent)
                    _voice_set_connector_function(va, row.toolkit, False)
                except Exception as e:
                    logger.warning(f"[AGENT-CONNECTORS] reconcile voice cleanup failed: {e}")
                try:
                    await composio_service.delete_all_connections(composio_user_id, row.toolkit)
                except Exception as e:
                    logger.warning(f"[AGENT-CONNECTORS] reconcile remote cleanup failed: {e}")
                logger.info(f"[AGENT-CONNECTORS] reconcile: {row.toolkit} agent={agent.id} → error (no active account)")
        except Exception as e:
            logger.warning(f"[AGENT-CONNECTORS] reconcile failed toolkit={row.toolkit}: {e}")

    if changed:
        db.commit()


@router.get("/connectors")
async def list_connectors(
    agent_id: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Статус коннекторов агента (для раздела настроек)."""
    agent = _resolve_agent(db, current_user, agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="agent_not_found")
    # Сверяем с Composio, чтобы статус в UI был честным (и self-heal/чистка висяков).
    await _reconcile_connectors(db, agent)
    return _connectors_status(db, agent)


@router.post("/connectors/{toolkit}/connect")
async def connect_connector(
    toolkit: str,
    agent_id: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Старт OAuth-подключения toolkit'а. Возвращает {redirect_url} — фронт делает
    редирект пользователя в Composio/Google. По возврату сработает /connectors/callback.
    """
    if toolkit not in CONNECTOR_TOOLKITS:
        raise HTTPException(status_code=400, detail="unknown_toolkit")
    if not composio_service.is_configured():
        raise HTTPException(status_code=400, detail="composio_not_configured")
    if not composio_service.toolkit_available(toolkit):
        raise HTTPException(status_code=400, detail="toolkit_auth_config_missing")

    agent = _resolve_agent(db, current_user, agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="agent_not_found")

    base = _connectors_base_url()
    if not base:
        raise HTTPException(status_code=500, detail="public_base_url_not_set")

    # Identity Composio — по агенту (вариант A): каждый агент имеет своё
    # изолированное подключение, не общее с другими агентами владельца.
    composio_user_id = composio_service.composio_user_id_for_agent(agent.id)
    state_token = secrets.token_urlsafe(24)
    callback_url = f"{base}/api/agent/connectors/callback?state={state_token}"

    # Upsert ряда коннектора (один на agent+toolkit).
    row = db.query(AgentConnector).filter(
        AgentConnector.agent_config_id == agent.id,
        AgentConnector.toolkit == toolkit,
    ).first()
    prev_status = row.status if row else None
    if not row:
        row = AgentConnector(
            agent_config_id=agent.id,
            user_id=current_user.id,
            toolkit=toolkit,
        )
        db.add(row)
    row.status = "pending"
    row.composio_user_id = composio_user_id
    row.state_token = state_token
    db.flush()

    # Принудительный чистый reconnect: если предыдущее состояние было 'error'
    # (reconcile/ callback признали аккаунт нерабочим), сносим ВСЕ аккаунты этого
    # агента+toolkit в Composio и НЕ переиспользуем — гоним свежий OAuth. Иначе
    # reuse мог бы снова подхватить «полу-мёртвый» аккаунт.
    force_fresh = prev_status == "error"
    if force_fresh:
        try:
            await composio_service.delete_all_connections(composio_user_id, toolkit)
        except Exception as e:
            logger.warning(f"[AGENT-CONNECTORS] force-fresh cleanup failed: {e}")

    # Идемпотентность: identity per-agent, поэтому ищем уже существующее активное
    # подключение ИМЕННО этого агента (например, повторный клик «Подключить» или
    # ранее завершённый OAuth). Берём ТОЛЬКО ACTIVE — протухший/полу-отозванный
    # аккаунт переиспользовать нельзя, иначе снова получим «не подключён».
    try:
        existing = None if force_fresh else await composio_service.find_active_connection(
            composio_user_id, toolkit, require_active=True
        )
    except Exception as e:
        logger.warning(f"[AGENT-CONNECTORS] find_active_connection failed: {e}")
        existing = None

    if existing and existing.get("connected_account_id"):
        row.status = "connected"
        row.connected_account_id = existing["connected_account_id"]
        row.connected_email = existing.get("email")
        row.state_token = None
        try:
            va = _resolve_voice_assistant(db, agent)
            _voice_set_connector_function(va, toolkit, True)
        except Exception as e:
            logger.error(f"[AGENT-CONNECTORS] voice inject (reuse) failed: {e}", exc_info=True)
        db.commit()
        logger.info(f"[AGENT-CONNECTORS] reused existing connection toolkit={toolkit} agent={agent.id}")
        return {"redirect_url": None, "connected": True, "reused": True}

    try:
        result = await composio_service.initiate_connection(
            composio_user_id=composio_user_id,
            toolkit=toolkit,
            callback_url=callback_url,
        )
    except Exception as e:
        db.rollback()
        logger.error(f"[AGENT-CONNECTORS] initiate failed toolkit={toolkit}: {type(e).__name__}: {e}", exc_info=True)
        # Пробрасываем реальную причину в ответ — иначе видно только обёртку.
        raise HTTPException(status_code=502, detail=f"composio_initiate_failed: {type(e).__name__}: {str(e)[:300]}")

    redirect_url = result.get("redirect_url")
    if not redirect_url:
        db.rollback()
        raise HTTPException(status_code=502, detail="no_redirect_url")

    # connection_id (запрос подключения) временно держим в connected_account_id —
    # на callback'е заменим реальным connected_account_id.
    if result.get("connection_id"):
        row.connected_account_id = result["connection_id"]
    db.commit()

    logger.info(f"[AGENT-CONNECTORS] connect toolkit={toolkit} agent={agent.id} → redirect")
    return {"redirect_url": redirect_url}


def _connector_callback_html(toolkit: str, ok: bool) -> str:
    """Простая страница возврата: уведомляет фронт (postMessage) и закрывается."""
    status = "success" if ok else "error"
    label = _toolkit_label(toolkit or "")
    title = f"{label}: {'подключено' if ok else 'ошибка подключения'}"
    return f"""<!doctype html><html lang="ru"><head><meta charset="utf-8">
<title>{title}</title>
<style>body{{font-family:-apple-system,Segoe UI,Roboto,sans-serif;background:#0f172a;color:#e2e8f0;
display:flex;align-items:center;justify-content:center;height:100vh;margin:0;text-align:center}}
.card{{background:#1e293b;padding:32px 40px;border-radius:16px;max-width:360px}}
h1{{font-size:18px;margin:0 0 8px}}p{{color:#94a3b8;font-size:14px;margin:0}}</style></head>
<body><div class="card"><h1>{'✅' if ok else '⚠️'} {title}</h1>
<p>Можно вернуться в дашборд агента. Это окно закроется автоматически.</p></div>
<script>
try{{ if(window.opener){{ window.opener.postMessage({{type:'connector_result',toolkit:'{toolkit}',status:'{status}'}},'*'); }} }}catch(e){{}}
setTimeout(function(){{ try{{window.close();}}catch(e){{}}
 if(!window.closed){{ window.location.href='/agent.html?connector={toolkit}&status={status}'; }} }}, 1200);
</script></body></html>"""


@router.get("/connectors/callback")
async def connector_callback(
    request: Request,
    db: Session = Depends(get_db),
):
    """
    Возврат пользователя после OAuth (открывается в браузере пользователя, без JWT).

    Composio редиректит сюда с нашим state и своими параметрами (status,
    connected_account_id). По state находим ряд, помечаем connected и включаем
    голосовые функции коннектора.
    """
    qp = request.query_params
    state = qp.get("state")
    status_param = (qp.get("status") or "").lower()
    connected_account_id = (
        qp.get("connectedAccountId")
        or qp.get("connected_account_id")
        or qp.get("connectionId")
    )

    if not state:
        return HTMLResponse(_connector_callback_html("", False), status_code=400)

    row = db.query(AgentConnector).filter(AgentConnector.state_token == state).first()
    if not row:
        logger.warning("[AGENT-CONNECTORS] callback: unknown state token")
        return HTMLResponse(_connector_callback_html("", False), status_code=404)

    # Явная ошибка от провайдера — сразу error, без обращения к Composio.
    explicit_error = status_param in ("error", "failed", "denied", "cancelled")
    row.state_token = None

    if not explicit_error:
        # НЕ доверяем отсутствию ошибки в редиректе: помечаем connected ТОЛЬКО
        # после подтверждения, что аккаунт реально ACTIVE в Composio. Резолвим
        # настоящий connected_account_id (из callback-параметра либо самый свежий
        # ACTIVE по user_id) и ждём активации (eventual consistency после OAuth).
        composio_user_id = row.composio_user_id or composio_service.composio_user_id_for_agent(row.agent_config_id)
        active = None
        try:
            active = await composio_service.wait_for_active(
                composio_user_id, row.toolkit, connected_account_id or row.connected_account_id
            )
        except Exception as e:
            logger.warning(f"[AGENT-CONNECTORS] wait_for_active failed: {e}")

        if active and active.get("connected_account_id"):
            row.status = "connected"
            row.connected_account_id = active["connected_account_id"]
            if active.get("email"):
                row.connected_email = active["email"]
            # Включаем голосовые функции коннектора у голосового ассистента агента.
            try:
                agent = db.query(AgentConfig).filter(AgentConfig.id == row.agent_config_id).first()
                if agent:
                    va = _resolve_voice_assistant(db, agent)
                    _voice_set_connector_function(va, row.toolkit, True)
            except Exception as e:
                logger.error(f"[AGENT-CONNECTORS] voice inject failed: {e}", exc_info=True)

            db.commit()
            logger.info(f"[AGENT-CONNECTORS] callback OK toolkit={row.toolkit} agent={row.agent_config_id} acc={row.connected_account_id}")
            return HTMLResponse(_connector_callback_html(row.toolkit, True))

        logger.warning(f"[AGENT-CONNECTORS] callback: no ACTIVE account toolkit={row.toolkit} agent={row.agent_config_id} (status_param={status_param!r})")

    # Сюда попадаем при явной ошибке ИЛИ если активный аккаунт так и не появился.
    row.status = "error"
    db.commit()
    logger.warning(f"[AGENT-CONNECTORS] callback ERROR toolkit={row.toolkit} status={status_param}")
    return HTMLResponse(_connector_callback_html(row.toolkit, False))


@router.delete("/connectors/{toolkit}")
async def disconnect_connector(
    toolkit: str,
    agent_id: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Отключить коннектор: убрать голосовые функции и удалить локальный ряд."""
    if toolkit not in CONNECTOR_TOOLKITS:
        raise HTTPException(status_code=400, detail="unknown_toolkit")

    agent = _resolve_agent(db, current_user, agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="agent_not_found")

    row = db.query(AgentConnector).filter(
        AgentConnector.agent_config_id == agent.id,
        AgentConnector.toolkit == toolkit,
    ).first()
    if not row:
        return {"ok": True, "toolkit": toolkit, "status": "disconnected"}

    # Удаляем В COMPOSIO все connected accounts этого агента+toolkit (а не только
    # тот, что записан у нас): из-за прошлых багов/дублей их могло накопиться
    # несколько, и недоудалённый аккаунт ломает следующий reconnect. Best-effort:
    # не блокирует локальное отключение.
    composio_user_id = row.composio_user_id or composio_service.composio_user_id_for_agent(agent.id)
    try:
        removed = await composio_service.delete_all_connections(composio_user_id, toolkit)
        # Подстраховка: если list ничего не вернул, но у нас записан id — удалим его.
        if not removed and row.connected_account_id:
            await composio_service.delete_connection(row.connected_account_id)
    except Exception as e:
        logger.warning(f"[AGENT-CONNECTORS] remote delete failed: {e}")

    # Убираем голосовые функции коннектора.
    try:
        va = _resolve_voice_assistant(db, agent)
        _voice_set_connector_function(va, toolkit, False)
    except Exception as e:
        logger.error(f"[AGENT-CONNECTORS] voice cleanup failed: {e}", exc_info=True)

    db.delete(row)
    db.commit()
    logger.info(f"[AGENT-CONNECTORS] disconnected toolkit={toolkit} agent={agent.id}")
    return {"ok": True, "toolkit": toolkit, "status": "disconnected"}


# Сколько публичных запросов обрабатывается одновременно. Каждый идёт десятки
# секунд (модель + инструменты); без ограничения пачка запросов внешней CRM/формы
# выбирала весь пул БД (5 + 25) и замораживала сервер. Сверх лимита — сразу 429.
PUBLIC_MAX_CONCURRENT = int(os.getenv("AGENT_PUBLIC_MAX_CONCURRENT", "10"))
PUBLIC_MAX_CONCURRENT_PER_AGENT = int(os.getenv("AGENT_PUBLIC_MAX_CONCURRENT_PER_AGENT", "3"))
PUBLIC_RETRY_AFTER_SECONDS = 10
_public_in_flight: dict = {}  # agent_id -> число запросов в работе (один процесс, один loop)


def _public_slot_acquire(agent_key: str) -> bool:
    total = sum(_public_in_flight.values())
    if total >= PUBLIC_MAX_CONCURRENT:
        return False
    if _public_in_flight.get(agent_key, 0) >= PUBLIC_MAX_CONCURRENT_PER_AGENT:
        return False
    _public_in_flight[agent_key] = _public_in_flight.get(agent_key, 0) + 1
    return True


def _public_slot_release(agent_key: str) -> None:
    left = _public_in_flight.get(agent_key, 0) - 1
    if left > 0:
        _public_in_flight[agent_key] = left
    else:
        _public_in_flight.pop(agent_key, None)


def _load_public_agent(db: Session, agent_uuid, provided_key: Optional[str]):
    """Агент + владелец + проверки (в потоке: ожидание пула не держит event loop).
    Соединение сразу возвращается в пул, объекты остаются загруженными."""
    try:
        agent = db.query(AgentConfig).filter(AgentConfig.id == agent_uuid).first()
        if not agent:
            raise HTTPException(status_code=404, detail="agent_not_found")
        if not agent.public_enabled or not agent.public_api_key:
            raise HTTPException(status_code=403, detail="public_access_disabled")
        if not provided_key or not secrets.compare_digest(provided_key, agent.public_api_key):
            raise HTTPException(status_code=401, detail="invalid_api_key")
        owner = db.query(User).filter(User.id == agent.user_id).first()
        if not owner:
            raise HTTPException(status_code=404, detail="owner_not_found")
        return agent, owner
    finally:
        release_db_connection(db)


@router.post("/public/{agent_id}/message")
async def agent_public_message(
    agent_id: str,
    request: Request,
    db: Session = Depends(get_db),
):
    """
    Публичный вход в чат-оркестратор агента (сервер-к-серверу, без JWT).

    Аутентификация — секретный ключ агента: заголовок `X-Api-Key`,
    `Authorization: Bearer <key>` или query-параметр `?key=`.

    Тело — произвольный JSON или text/plain. Оркестратор (stateless) сам решает,
    что сделать с входящими данными. Ответ: {reply, timestamp}.

    Одновременно — не больше AGENT_PUBLIC_MAX_CONCURRENT запросов (на агента —
    AGENT_PUBLIC_MAX_CONCURRENT_PER_AGENT), остальным 429 с Retry-After.
    Соединение с БД не держится, пока идёт ответ модели.
    """
    # 1. Валидируем UUID (без БД)
    try:
        agent_uuid = uuid.UUID(str(agent_id))
    except (ValueError, AttributeError):
        raise HTTPException(status_code=404, detail="agent_not_found")

    agent_key = str(agent_uuid)
    if not _public_slot_acquire(agent_key):
        logger.warning(
            f"[AGENT-PUBLIC] busy agent={agent_key} in_flight={dict(_public_in_flight)}"
        )
        raise HTTPException(
            status_code=429, detail="too_many_requests",
            headers={"Retry-After": str(PUBLIC_RETRY_AFTER_SECONDS)},
        )
    try:
        return await _agent_public_message_inner(agent_uuid, request, db)
    finally:
        _public_slot_release(agent_key)


async def _agent_public_message_inner(agent_uuid, request: Request, db: Session):
    # 2. Тело читаем до БД: клиент, оборвавший запрос, не занимает соединение
    try:
        raw = await request.body()
    except ClientDisconnect:
        logger.info(f"[AGENT-PUBLIC] client disconnected before body agent={agent_uuid}")
        return Response(status_code=499)

    # 3. Агент, ключ, владелец — в потоке, соединение сразу отдаём обратно
    agent, owner = await asyncio.to_thread(
        _load_public_agent, db, agent_uuid, _extract_api_key(request)
    )

    # 4. Тело запроса → текст
    payload = None
    if raw:
        try:
            payload = json.loads(raw)
        except (json.JSONDecodeError, ValueError):
            payload = raw.decode("utf-8", errors="ignore")
    message = _coerce_public_message(payload)
    if not message:
        raise HTTPException(status_code=400, detail="empty_message")

    # 5. Оркестратор (stateless)
    from backend.services.agent_orchestrator import ChatOrchestrator
    try:
        result = await ChatOrchestrator().run_public(
            message=message, agent_config=agent, user=owner, db=db,
        )
    except ValueError as e:
        # например, public_channel_requires_v3_agent
        raise HTTPException(status_code=400, detail=str(e))
    except SubscriptionExpiredError:
        raise HTTPException(status_code=402, detail="subscription_expired")
    except SubscriptionRequiredError:
        raise HTTPException(status_code=402, detail="subscription_required")
    except InsufficientCreditsError as e:
        raise HTTPException(status_code=402, detail={
            "error": "insufficient_credits",
            "required": e.required,
            "available": e.available,
        })
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"[AGENT-PUBLIC] processing error: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="processing_error")

    return {"reply": result["reply"], "timestamp": datetime.utcnow().isoformat()}


# ============================================================================
# ENDPOINTS — STATS
# ============================================================================


@router.get("/stats")
def get_agent_stats(
    agent_id: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Get agent statistics from AgentContact + AgentCall (scoped to one agent)."""
    agent = _resolve_agent(db, current_user, agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="not_found")

    total_contacts = db.query(func.count(AgentContact.id)).filter(
        AgentContact.agent_config_id == agent.id
    ).scalar() or 0

    active_contacts = db.query(func.count(AgentContact.id)).filter(
        AgentContact.agent_config_id == agent.id,
        AgentContact.status.notin_(["rejected", "do_not_call"]),
    ).scalar() or 0

    total_calls = db.query(func.count(AgentCall.id)).filter(
        AgentCall.agent_config_id == agent.id
    ).scalar() or 0

    success_calls = db.query(func.count(AgentCall.id)).filter(
        AgentCall.agent_config_id == agent.id,
        AgentCall.post_call_decision == "SUCCESS",
    ).scalar() or 0

    followup_calls = db.query(func.count(AgentCall.id)).filter(
        AgentCall.agent_config_id == agent.id,
        AgentCall.post_call_decision == "FOLLOWUP",
    ).scalar() or 0

    no_answer_calls = db.query(func.count(AgentCall.id)).filter(
        AgentCall.agent_config_id == agent.id,
        AgentCall.post_call_decision.in_(["NO_ANSWER", "REJECTED"]),
    ).scalar() or 0

    scheduled_tasks = db.query(func.count(Task.id)).join(
        AgentContact, Task.agent_contact_id == AgentContact.id
    ).filter(
        AgentContact.agent_config_id == agent.id,
        Task.is_agent_task == True,
        Task.status == TaskStatus.SCHEDULED,
    ).scalar() or 0

    return {
        "total_contacts": total_contacts,
        "active_contacts": active_contacts,
        "total_calls": total_calls,
        "success_calls": success_calls,
        "followup_calls": followup_calls,
        "no_answer_calls": no_answer_calls,
        "scheduled_tasks": scheduled_tasks,
    }


# ============================================================================
# ENDPOINTS — ORCHESTRATOR MODELS
# ============================================================================


@router.get("/orchestrator-models")
def get_orchestrator_models(
    current_user: User = Depends(get_current_user_flexible),
):
    """Return the list of available orchestrator models for the wizard select. JWT или X-Api-Key."""
    return {"models": ORCHESTRATOR_MODELS, "default": get_default_model()}


# ============================================================================
# ENDPOINTS — TASKS (upcoming scheduled calls for the dashboard)
# ============================================================================


def _parse_scheduled_time(value: str) -> datetime:
    """ISO-8601 строка (UTC) → aware UTC datetime. 400 при невалидном вводе."""
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (ValueError, AttributeError, TypeError):
        raise HTTPException(status_code=400, detail="invalid_scheduled_time")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _agent_task_dict(t: Task) -> dict:
    """Компактная сериализация задачи для UI (карточка контакта / календарь)."""
    return {
        "id": str(t.id),
        "title": t.title,
        "description": t.description,
        "channel": t.channel or "call",
        "scheduled_time": iso_utc(t.scheduled_time),
        "status": t.status.value if hasattr(t.status, "value") else t.status,
    }


def _msk_day_bounds_utc(date: str):
    """'YYYY-MM-DD' (МСК) → границы суток в UTC. МСК = UTC+3 без переходов."""
    try:
        day_start_msk = datetime.strptime(date, "%Y-%m-%d")
    except (ValueError, TypeError):
        raise HTTPException(status_code=400, detail="invalid_date")
    start = day_start_msk.replace(tzinfo=timezone.utc) - timedelta(hours=3)
    return start, start + timedelta(days=1)


def _overdue_agent_tasks(query, agent: AgentConfig):
    cutoff = agent.tasks_activated_at
    return query.join(AgentContact, Task.agent_contact_id == AgentContact.id).filter(
        Task.user_id == agent.user_id,
        Task.is_agent_task.is_(True),
        task_agent_id() == agent.id,
        Task.status == TaskStatus.SCHEDULED,
        Task.scheduled_time < cutoff if cutoff is not None else false(),
    )


@router.get("/tasks/overdue")
def list_overdue_agent_tasks(
    agent_id: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    agent = _resolve_agent(db, current_user, agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="not_found")

    query = _overdue_agent_tasks(db.query(Task, AgentContact), agent)
    total = query.count()
    rows = query.order_by(Task.scheduled_time, Task.id).offset(offset).limit(limit).all()
    return {
        "total": total,
        "tasks": [
            {**_agent_task_dict(task), "contact_name": contact.name, "contact_phone": contact.phone}
            for task, contact in rows
        ],
    }


@router.post("/tasks/overdue")
def review_overdue_agent_tasks(
    body: AgentTaskReviewRequest,
    agent_id: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    agent = _resolve_agent(db, current_user, agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="not_found")
    db.refresh(agent, with_for_update=True)
    if body.action == "run" and not agent.is_active:
        raise HTTPException(status_code=409, detail="agent_inactive")

    task_ids = set(body.task_ids)
    tasks = (
        _overdue_agent_tasks(db.query(Task), agent)
        .filter(Task.id.in_(task_ids))
        .order_by(Task.scheduled_time, Task.id)
        .with_for_update(of=Task)
        .all()
    )
    if len(tasks) != len(task_ids):
        raise HTTPException(status_code=409, detail="overdue_tasks_changed")

    now = now_utc()
    if body.action == "cancel":
        for task in tasks:
            task.status = TaskStatus.CANCELLED
            task.call_completed_at = now
            task.call_result = json.dumps({"skipped": "owner_cancelled_overdue"})
    else:
        start = now
        if body.action == "reschedule":
            start = _parse_scheduled_time(body.scheduled_time)
            if start < now:
                raise HTTPException(status_code=400, detail="scheduled_time_in_past")

        call_count = sum((task.channel or "call") == "call" for task in tasks)
        if call_count > 1 and body.interval_minutes is None:
            raise HTTPException(status_code=400, detail="call_interval_required")

        first_slot, _ = adjust_to_working_hours(start, agent.working_hours_start, agent.working_hours_end)
        call_cursor = first_slot
        interval = timedelta(minutes=body.interval_minutes or 0)
        for task in tasks:
            if (task.channel or "call") == "call":
                slot, _ = adjust_to_working_hours(call_cursor, agent.working_hours_start, agent.working_hours_end)
                task.scheduled_time = slot
                call_cursor = slot + interval
            else:
                task.scheduled_time = first_slot

    db.commit()
    return {"updated": len(tasks)}


@router.get("/tasks/calendar")
def agent_tasks_calendar(
    status: Optional[str] = Query("scheduled"),
    agent_id: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Сколько задач агента на каждый день (МСК) — для сетки календаря.
    Сами задачи календарь берёт по дню: GET /tasks?date=YYYY-MM-DD.
    Раньше календарь грузил GET /tasks?limit=500 и не видел задачи после 500-й.
    """
    agent = _resolve_agent(db, current_user, agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="not_found")

    day = func.to_char(func.timezone("Europe/Moscow", Task.scheduled_time), "YYYY-MM-DD")
    q = db.query(day.label("day"), func.count(Task.id)).join(
        AgentContact, Task.agent_contact_id == AgentContact.id
    ).filter(
        Task.user_id == current_user.id,
        Task.is_agent_task == True,
        AgentContact.agent_config_id == agent.id,
    )
    if status:
        try:
            q = q.filter(Task.status == TaskStatus(status))
        except ValueError:
            q = q.filter(Task.status == status)
    if status == TaskStatus.SCHEDULED and agent.tasks_activated_at is not None:
        q = q.filter(Task.scheduled_time >= agent.tasks_activated_at)
    rows = q.group_by(day).all()
    days = {d: int(n) for d, n in rows if d}
    return {"total": sum(days.values()), "days": days}


@router.get("/tasks")
def list_agent_tasks(
    status: Optional[str] = Query("scheduled"),
    limit: int = Query(10, ge=1, le=2000),
    date: Optional[str] = Query(None, description="YYYY-MM-DD (МСК) — только задачи этого дня"),
    agent_id: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """List the agent's upcoming tasks (with contact names) for the dashboard.
    С `date` — задачи одного дня по МСК (календарь)."""
    agent = _resolve_agent(db, current_user, agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="not_found")

    q = db.query(Task).join(
        AgentContact, Task.agent_contact_id == AgentContact.id
    ).filter(
        Task.user_id == current_user.id,
        Task.is_agent_task == True,
        AgentContact.agent_config_id == agent.id,
    )
    if status:
        try:
            q = q.filter(Task.status == TaskStatus(status))
        except ValueError:
            q = q.filter(Task.status == status)
    if status == TaskStatus.SCHEDULED and agent.tasks_activated_at is not None:
        q = q.filter(Task.scheduled_time >= agent.tasks_activated_at)

    if date:
        day_start_utc, day_end_utc = _msk_day_bounds_utc(date)
        q = q.filter(Task.scheduled_time >= day_start_utc, Task.scheduled_time < day_end_utc)

    tasks = q.order_by(Task.scheduled_time.asc()).limit(limit).all()

    # Resolve contact names in one pass
    contact_ids = [t.agent_contact_id for t in tasks if t.agent_contact_id]
    contacts_map = {}
    if contact_ids:
        rows = db.query(AgentContact).filter(AgentContact.id.in_(contact_ids)).all()
        contacts_map = {str(c.id): c for c in rows}

    result = []
    for t in tasks:
        c = contacts_map.get(str(t.agent_contact_id)) if t.agent_contact_id else None
        result.append({
            "id": str(t.id),
            "title": t.title,
            "description": t.description,
            "channel": t.channel or "call",
            "scheduled_time": iso_utc(t.scheduled_time),
            "status": t.status.value if hasattr(t.status, "value") else t.status,
            "contact_name": (c.name or c.phone) if c else None,
            "contact_phone": c.phone if c else None,
        })

    return {"total": len(result), "tasks": result}


@router.delete("/tasks")
def delete_agent_tasks_bulk(
    date: Optional[str] = Query(None, description="YYYY-MM-DD (МСК) — удалить задачи только этого дня"),
    agent_id: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Массовое удаление запланированных задач агента из календаря.
    Без `date` — все задачи из календаря, с `date` — только за этот день (МСК).
    """
    agent = _resolve_agent(db, current_user, agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="not_found")

    q = db.query(Task).join(
        AgentContact, Task.agent_contact_id == AgentContact.id
    ).filter(
        Task.user_id == current_user.id,
        Task.is_agent_task == True,
        AgentContact.agent_config_id == agent.id,
        Task.status == TaskStatus.SCHEDULED,
    )
    if agent.tasks_activated_at is not None:
        q = q.filter(Task.scheduled_time >= agent.tasks_activated_at)

    if date:
        day_start_utc, day_end_utc = _msk_day_bounds_utc(date)
        q = q.filter(Task.scheduled_time >= day_start_utc, Task.scheduled_time < day_end_utc)

    tasks = q.all()
    for t in tasks:
        db.delete(t)
    db.commit()

    logger.info(
        f"[AGENT] Bulk deleted {len(tasks)} scheduled tasks for user {current_user.id}, "
        f"agent {agent.id}" + (f", day {date} MSK" if date else "")
    )
    return {"detail": "deleted", "deleted": len(tasks)}


@router.delete("/tasks/{task_id}")
def delete_agent_task(
    task_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Delete a single agent task (manual removal from the calendar)."""
    task = db.query(Task).filter(
        Task.id == task_id,
        Task.user_id == current_user.id,
        Task.is_agent_task == True,
    ).first()
    if not task:
        raise HTTPException(status_code=404, detail="not_found")

    db.delete(task)
    db.commit()

    logger.info(f"[AGENT] Deleted task {task_id} for user {current_user.id}")
    return {"detail": "deleted"}


@router.put("/tasks/{task_id}")
async def update_agent_task(
    task_id: str,
    body: AgentTaskUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Ручное редактирование задачи (название и/или время) из UI."""
    task = db.query(Task).filter(
        Task.id == task_id,
        Task.user_id == current_user.id,
        Task.is_agent_task == True,
    ).first()
    if not task:
        raise HTTPException(status_code=404, detail="not_found")

    # Редактировать можно только ещё не выполненные задачи.
    if task.status != TaskStatus.SCHEDULED:
        raise HTTPException(status_code=400, detail="task_not_editable")

    updated_fields = []

    if body.title is not None:
        title = body.title.strip()
        if not title:
            raise HTTPException(status_code=400, detail="title_required")
        task.title = title
        updated_fields.append("title")

    if body.scheduled_time is not None:
        task.scheduled_time = _parse_scheduled_time(body.scheduled_time)
        updated_fields.append("scheduled_time")

    if updated_fields:
        db.commit()
        db.refresh(task)
        logger.info(f"[AGENT] Updated task {task_id} fields: {updated_fields}")

    return _agent_task_dict(task)


# ============================================================================
# ENDPOINTS — PHONE NUMBERS
# ============================================================================


@router.get("/phone-numbers")
def get_phone_numbers(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Get available phone numbers for caller_id selection."""
    from backend.models.voximplant_child import VoximplantChildAccount, VoximplantPhoneNumber

    numbers = []

    # 1. Partner integration — VoximplantPhoneNumber via child account
    child_account = None
    if hasattr(current_user, 'voximplant_child_account') and current_user.voximplant_child_account:
        child_account = current_user.voximplant_child_account

    if child_account and child_account.phone_numbers:
        for phone in child_account.phone_numbers:
            if phone.is_active:
                numbers.append({
                    "phone_number": phone.phone_number,
                    "region": phone.phone_region,
                    "source": phone.phone_source or "voximplant",
                    "is_active": True,
                })

    # 2. Legacy integration — caller_id from user config
    if not numbers and current_user.has_voximplant_config():
        vox_config = current_user.get_voximplant_config()
        if vox_config and vox_config.get("caller_id"):
            numbers.append({
                "phone_number": vox_config["caller_id"],
                "region": None,
                "source": "legacy",
                "is_active": True,
            })

    return {"phone_numbers": numbers}


# ============================================================================
# ENDPOINTS — CONTACTS
# ============================================================================


@router.get("/contacts")
def list_agent_contacts(
    status: Optional[str] = Query(None),
    search: Optional[str] = Query(None, description="Поиск по name или phone (ILIKE)"),
    limit: int = Query(20, ge=1, le=200),
    offset: int = Query(0, ge=0),
    agent_id: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """List agent contacts with optional status and search filter."""
    agent = _resolve_agent(db, current_user, agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="not_found")

    q = db.query(AgentContact).filter(AgentContact.agent_config_id == agent.id)
    if status:
        if status == "active":
            # Легаси-статусы (напр. "calling"), которых больше нет в воронке,
            # показываем в колонке «В работе», чтобы контакт не выпал из доски.
            q = q.filter(or_(
                AgentContact.status == "active",
                AgentContact.status.notin_(AGENT_CONTACT_STAGE_KEYS),
            ))
        else:
            q = q.filter(AgentContact.status == status)
    if search:
        pattern = f"%{search.strip()}%"
        q = q.filter(
            or_(
                AgentContact.name.ilike(pattern),
                AgentContact.phone.ilike(pattern),
                AgentContact.company.ilike(pattern),
            )
        )

    total = q.count()
    contacts = q.order_by(AgentContact.created_at.desc()).offset(offset).limit(limit).all()

    return {
        "total": total,
        "contacts": [c.to_dict() for c in contacts],
    }


@router.get("/contacts/export")
def export_agent_contacts(
    agent_id: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Выгрузка всей базы контактов агента в Excel: лист «Контакты» (данные,
    стадия, память агента, следующий шаг) + лист «Звонки» (история с
    транскриптами). Роут объявлен ДО /contacts/{contact_id}, иначе "export"
    перехватится как contact_id.
    """
    from backend.services.contact_export_service import generate_contacts_export_xlsx

    agent = _resolve_agent(db, current_user, agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="not_found")

    content = generate_contacts_export_xlsx(db, agent.id)
    stamp = datetime.utcnow().strftime("%Y-%m-%d")
    filename = f"contacts_{stamp}.xlsx"
    logger.info(f"[AGENT] contacts export: agent={agent.id} user={current_user.id} bytes={len(content)}")
    return Response(
        content=content,
        media_type=XLSX_MEDIA_TYPE,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/contacts/{contact_id}")
def get_agent_contact_details(
    contact_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Детали контакта + последние 20 звонков с транскриптами и размышлениями.
    Используется в модалке детального просмотра контакта.
    """
    contact = db.query(AgentContact).filter(
        AgentContact.id == contact_id,
        AgentContact.user_id == current_user.id,
    ).first()
    if not contact:
        raise HTTPException(status_code=404, detail="not_found")

    calls = (
        db.query(AgentCall)
        .filter(AgentCall.agent_contact_id == contact_id)
        .order_by(AgentCall.created_at.desc())
        .limit(20)
        .all()
    )

    # Запланированные задачи этого контакта (для блока «Задачи» в карточке).
    tasks = (
        db.query(Task)
        .filter(
            Task.agent_contact_id == contact_id,
            Task.is_agent_task == True,
            Task.status == TaskStatus.SCHEDULED,
        )
        .order_by(Task.scheduled_time.asc())
        .all()
    )

    contact_data = contact.to_dict()
    contact_data["calls"] = [c.to_dict() for c in calls]
    contact_data["tasks"] = [_agent_task_dict(t) for t in tasks]

    # SMS-переписка с контактом (входящие + исходящие), резолв по номеру.
    sms = []
    try:
        from backend.models.voximplant_child import VoximplantChildAccount
        from backend.services.sms_history import get_sms_thread, sms_thread_to_dicts
        child = db.query(VoximplantChildAccount).filter(
            VoximplantChildAccount.user_id == current_user.id
        ).first()
        if child:
            sms = sms_thread_to_dicts(get_sms_thread(db, child.id, contact.phone, limit=20))
    except Exception as e:
        logger.warning(f"[AGENT] failed to load sms thread for contact {contact_id}: {e}")
    contact_data["sms"] = sms

    # Telegram-переписка (личный аккаунт владельца) с контактом.
    telegram = []
    try:
        from backend.services.telegram_user_service import get_thread as tg_get_thread
        telegram = [m.to_dict() for m in tg_get_thread(db, contact.id, limit=30)]
    except Exception as e:
        logger.warning(f"[AGENT] failed to load telegram thread for contact {contact_id}: {e}")
    contact_data["telegram"] = telegram

    # MAX-переписка (личный аккаунт владельца) с контактом.
    max_thread = []
    try:
        from backend.services.max_user_service import get_thread as max_get_thread
        max_thread = [m.to_dict() for m in max_get_thread(db, contact.id, limit=30)]
    except Exception as e:
        logger.warning(f"[AGENT] failed to load max thread for contact {contact_id}: {e}")
    contact_data["max"] = max_thread
    return contact_data


@router.post("/contacts/{contact_id}/tasks")
def create_agent_contact_task(
    contact_id: str,
    body: AgentTaskCreateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Ручное создание задачи (запланированного звонка) для контакта из UI."""
    contact = db.query(AgentContact).filter(
        AgentContact.id == contact_id,
        AgentContact.user_id == current_user.id,
    ).first()
    if not contact:
        raise HTTPException(status_code=404, detail="not_found")

    agent = db.query(AgentConfig).filter(
        AgentConfig.id == contact.agent_config_id,
        AgentConfig.user_id == current_user.id,
    ).first()
    if not agent:
        raise HTTPException(status_code=404, detail="agent_not_found")

    title = body.title.strip()
    if not title:
        raise HTTPException(status_code=400, detail="title_required")
    scheduled_time = _parse_scheduled_time(body.scheduled_time)

    task = Task(
        is_agent_task=True,
        agent_contact_id=contact.id,
        user_id=current_user.id,
        contact_id=None,
        status=TaskStatus.SCHEDULED,
        scheduled_time=scheduled_time,
        title=title,
        description="",
        **assistant_task_kwargs(agent),
    )
    db.add(task)
    db.commit()
    db.refresh(task)

    logger.info(f"[AGENT] Created manual task {task.id} for contact {contact_id}")
    return _agent_task_dict(task)


@router.post("/contacts")
def create_agent_contact(
    body: AgentContactCreateRequest,
    agent_id: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Manually add a contact and auto-schedule a first call in 1 hour."""
    agent = _resolve_agent(db, current_user, agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="agent_not_found")

    contact = AgentContact(
        agent_config_id=agent.id,
        user_id=current_user.id,
        name=body.name,
        phone=body.phone,
        company=body.company,
        position=body.position,
        notes=body.notes,
        status="new",
        memory={},
    )
    db.add(contact)
    db.flush()

    # Auto-create first task in 1 hour, но прогоняем через ту же проверку
    # рабочих часов (МСК), что и массовый импорт — для унификации.
    scheduled_time, _shifted = adjust_to_working_hours(
        now_utc() + timedelta(hours=1),
        agent.working_hours_start,
        agent.working_hours_end,
    )

    # Auto-create first task (route assistant FK by agent type)
    task = Task(
        is_agent_task=True,
        agent_contact_id=contact.id,
        user_id=current_user.id,
        contact_id=None,
        status=TaskStatus.SCHEDULED,
        scheduled_time=scheduled_time,
        title=f"Первый звонок: {body.name or body.phone}",
        description=body.notes or "",
        **assistant_task_kwargs(agent),
    )
    db.add(task)
    db.commit()
    db.refresh(contact)

    logger.info(f"[AGENT] Created contact {contact.id} with auto-task for user {current_user.id}")
    return contact.to_dict()


@router.put("/contacts/{contact_id}")
def update_agent_contact(
    contact_id: str,
    body: AgentContactUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Обновление полей контакта (вручную из UI или через тулзу агента)."""
    contact = db.query(AgentContact).filter(
        AgentContact.id == contact_id,
        AgentContact.user_id == current_user.id,
    ).first()
    if not contact:
        raise HTTPException(status_code=404, detail="not_found")

    update_data = body.dict(exclude_unset=True)
    for field, value in update_data.items():
        setattr(contact, field, value)

    db.commit()
    db.refresh(contact)
    logger.info(f"[AGENT] Updated contact {contact_id} fields: {list(update_data.keys())}")
    return contact.to_dict()


@router.delete("/contacts")
def delete_agent_contacts_bulk(
    agent_id: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Удалить ВСЕ контакты агента — кнопка «Удалить все» в списке контактов.

    Сносит ровно то, что показывает GET /contacts: контакты этого агента,
    их задачи и (каскадом по FK) историю звонков. Задачи удаляем явно и
    первыми — по тем же причинам, что и в удалении одного контакта.

    Уже начатый звонок этим не отменяется: если задача успела уйти в работу,
    Voximplant доведёт её до конца.
    """
    agent = _resolve_agent(db, current_user, agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="not_found")

    contact_ids = db.query(AgentContact.id).filter(
        AgentContact.agent_config_id == agent.id
    ).scalar_subquery()

    tasks_removed = db.query(Task).filter(
        Task.user_id == current_user.id,
        Task.agent_contact_id.in_(contact_ids),
    ).delete(synchronize_session=False)

    deleted = db.query(AgentContact).filter(
        AgentContact.agent_config_id == agent.id
    ).delete(synchronize_session=False)

    db.commit()

    logger.info(
        f"[AGENT] Bulk deleted {deleted} contacts for user {current_user.id}, "
        f"agent {agent.id} ({tasks_removed} tasks removed)"
    )
    return {"detail": "deleted", "deleted": deleted, "tasks_removed": tasks_removed}


@router.delete("/contacts/{contact_id}")
def delete_agent_contact(
    contact_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Delete an agent contact (cascade deletes AgentCalls)."""
    contact = db.query(AgentContact).filter(
        AgentContact.id == contact_id,
        AgentContact.user_id == current_user.id,
    ).first()
    if not contact:
        raise HTTPException(status_code=404, detail="not_found")

    # Задачи контакта удаляем явно. Иначе FK ondelete=SET NULL обнулил бы у них
    # agent_contact_id, и они остались бы висеть без контакта — планировщику
    # бесполезны, из списка задач агента не убираются, а их FK на голосового
    # ассистента блокирует последующее удаление агента.
    deleted_tasks = db.query(Task).filter(
        Task.user_id == current_user.id,
        Task.agent_contact_id == contact.id,
    ).delete(synchronize_session=False)

    db.delete(contact)
    db.commit()

    logger.info(f"[AGENT] Deleted contact {contact_id} ({deleted_tasks} tasks removed)")
    return {"detail": "deleted", "tasks_removed": deleted_tasks}


@router.get("/pipeline/stages")
def get_pipeline_stages(current_user: User = Depends(get_current_user)):
    """Справочник стадий воронки (фиксированный набор) — для канбана на фронте."""
    return {"stages": AGENT_CONTACT_STAGES}


@router.patch("/contacts/{contact_id}/status")
def update_agent_contact_status(
    contact_id: str,
    body: AgentContactStatusRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Ручной перевод контакта на стадию воронки (drag-drop в канбане / select в карточке)."""
    if not is_valid_stage(body.status):
        raise HTTPException(status_code=400, detail="invalid_stage")

    contact = db.query(AgentContact).filter(
        AgentContact.id == contact_id,
        AgentContact.user_id == current_user.id,
    ).first()
    if not contact:
        raise HTTPException(status_code=404, detail="not_found")

    old_stage = contact.status
    contact.status = body.status
    # «Не звонить» — запланированные звонки и сообщения контакту отменяются.
    cancelled = cancel_scheduled_agent_tasks(db, [contact.id]) if body.status == "do_not_call" else 0
    db.commit()
    db.refresh(contact)
    logger.info(
        f"[AGENT] Contact {contact_id} stage {old_stage} -> {body.status} (manual, cancelled_tasks={cancelled})"
    )
    return contact.to_dict()


class AgentContactHandoffRequest(BaseModel):
    action: str = Field(..., description="take — взять диалог на себя, release — вернуть агенту")


@router.post("/contacts/{contact_id}/handoff")
async def set_agent_contact_handoff(
    contact_id: str,
    body: AgentContactHandoffRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Ручной режим контакта (backend/services/agent_handoff.py).
    take — агент не пишет и не звонит этому клиенту HANDOFF_MINUTES минут;
    release — пауза снимается, агент читает переписку и продолжает сам.
    """
    from backend.services import agent_handoff

    if body.action not in ("take", "release"):
        raise HTTPException(status_code=400, detail="invalid_action")
    contact = db.query(AgentContact).filter(
        AgentContact.id == contact_id,
        AgentContact.user_id == current_user.id,
    ).first()
    if not contact:
        raise HTTPException(status_code=404, detail="not_found")

    if body.action == "take":
        agent = db.query(AgentConfig).filter(AgentConfig.id == contact.agent_config_id).first()
        agent_handoff.start_and_notify(db, contact, agent, "manual")
    else:
        agent_handoff.release(db, contact)
    db.refresh(contact)
    return contact.to_dict()


# ============================================================================
# ENDPOINTS — CALLS
# ============================================================================


def _finalized_agent_calls(db: Session, agent_id):
    # Запись появляется в списках после завершения звонка или обработки события.
    return db.query(AgentCall).filter(
        AgentCall.agent_config_id == agent_id,
        AgentCall.status.in_(("answered", "no_answer", "failed")),
    )


@router.get("/calls")
def list_agent_calls(
    agent_contact_id: Optional[str] = Query(None),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    agent_id: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """List agent calls with optional contact filter (scoped to one agent)."""
    agent = _resolve_agent(db, current_user, agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="not_found")

    q = _finalized_agent_calls(db, agent.id)
    if agent_contact_id:
        q = q.filter(AgentCall.agent_contact_id == agent_contact_id)

    total = q.count()
    calls = q.order_by(AgentCall.created_at.desc()).offset(offset).limit(limit).all()

    result = []
    for c in calls:
        d = c.to_dict()
        # Add contact info
        if c.contact:
            d["contact_name"] = c.contact.name
            d["contact_phone"] = c.contact.phone
        result.append(d)

    return {
        "total": total,
        "calls": result,
    }


@router.get("/calls/feed")
def list_agent_call_feed(
    cursor: Optional[str] = Query(None, max_length=80),
    agent_id: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    agent = _resolve_agent(db, current_user, agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="not_found")

    q = _finalized_agent_calls(db, agent.id)
    if cursor is not None:
        try:
            raw_date, raw_id = cursor.split("|")
            created_at = datetime.fromisoformat(raw_date)
            call_id = uuid.UUID(raw_id)
            if created_at.tzinfo is not None:
                raise ValueError("cursor timestamp must match the database format")
        except ValueError:
            raise HTTPException(status_code=400, detail="invalid_cursor") from None
        q = q.filter(tuple_(AgentCall.created_at, AgentCall.id) < (created_at, call_id))

    page_size = 100
    rows = q.options(
        load_only(
            AgentCall.id, AgentCall.created_at, AgentCall.started_at, AgentCall.agent_contact_id,
            AgentCall.status, AgentCall.direction, AgentCall.post_call_decision,
            AgentCall.postcall_log, AgentCall.transcript,
        ),
        joinedload(AgentCall.contact).load_only(AgentContact.name, AgentContact.phone),
    ).order_by(AgentCall.created_at.desc(), AgentCall.id.desc()).limit(page_size + 1).all()

    events = []
    for call in rows[:page_size]:
        post = call.postcall_log if isinstance(call.postcall_log, dict) else {}
        events.append({
            "id": str(call.id),
            "channel": call.resolve_channel(),
            "occurred_at": iso_utc(call.started_at or call.created_at),
            "contact_name": call.contact.name if call.contact else None,
            "contact_phone": call.contact.phone if call.contact else None,
            "status": call.status,
            "direction": call.direction or "outbound",
            "decision": call.post_call_decision,
            "message_sent": post.get("message_sent"),
        })

    next_cursor = None
    if len(rows) > page_size:
        last = rows[page_size - 1]
        next_cursor = f"{last.created_at.isoformat()}|{last.id}"
    return {"events": events, "next_cursor": next_cursor}


@router.get("/calls/{call_id}")
def get_agent_call(
    call_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Get a single agent call with full transcript."""
    call = db.query(AgentCall).filter(
        AgentCall.id == call_id,
        AgentCall.user_id == current_user.id,
    ).first()
    if not call:
        raise HTTPException(status_code=404, detail="not_found")

    d = call.to_dict()
    if call.contact:
        d["contact_name"] = call.contact.name
        d["contact_phone"] = call.contact.phone
    return d


# ============================================================================
# ENDPOINTS — CONTACTS BULK IMPORT (xlsx/csv)
# ============================================================================

XLSX_MEDIA_TYPE = (
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
)


@router.get("/contacts/import/template")
def import_contacts_template(
    current_user: User = Depends(get_current_user),
):
    """Скачать xlsx-шаблон для импорта контактов (генерируется на лету)."""
    from backend.services.contact_import_service import generate_template_xlsx

    content = generate_template_xlsx()
    return Response(
        content=content,
        media_type=XLSX_MEDIA_TYPE,
        headers={"Content-Disposition": 'attachment; filename="contacts_template.xlsx"'},
    )


@router.post("/contacts/import/preview")
async def import_contacts_preview(
    file: UploadFile = File(...),
    agent_id: Optional[str] = Form(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Загрузка файла, парсинг и валидация БЕЗ записи в БД."""
    from backend.services.contact_import_service import (
        parse_file, assign_schedule, save_preview,
        MAX_IMPORT_ROWS, MAX_IMPORT_FILE_BYTES, CREDITS_PER_CONTACT, PREVIEW_LIST_LIMIT,
    )

    agent = _resolve_agent(db, current_user, agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="agent_not_found")

    content = await file.read(MAX_IMPORT_FILE_BYTES + 1)
    if len(content) > MAX_IMPORT_FILE_BYTES:
        raise HTTPException(status_code=400, detail="file_too_large")
    try:
        # Разбор xlsx и валидация телефонов на 10 000 строк — секунды CPU:
        # в потоке, чтобы не останавливать event loop (прод — один процесс).
        parsed = await asyncio.to_thread(parse_file, file.filename or "", content)
    except ValueError:
        raise HTTPException(status_code=400, detail="unsupported_format")
    except Exception as e:
        logger.error(f"[AGENT-IMPORT] Parse failed for user {current_user.id}: {e}", exc_info=True)
        raise HTTPException(status_code=400, detail="parse_failed")

    total_rows = parsed["total_rows"]
    if total_rows > MAX_IMPORT_ROWS:
        raise HTTPException(status_code=400, detail="exceed_limit")

    rows = parsed["rows"]
    errors = list(parsed["errors"])

    # Дубликаты: в пределах файла + уже существующие в базе этого агента
    existing_phones = await asyncio.to_thread(lambda: {
        row[0] for row in db.query(AgentContact.phone).filter(
            AgentContact.agent_config_id == agent.id
        ).all()
    })

    duplicates: List[dict] = []
    unique_rows: List[dict] = []
    seen = set()
    for r in rows:
        ph = r["phone"]
        if ph in existing_phones or ph in seen:
            duplicates.append({"row": r["row"], "phone": ph})
            continue
        seen.add(ph)
        unique_rows.append(r)

    # Распределение времени + проверка рабочих часов
    schedule_stats = await asyncio.to_thread(
        assign_schedule,
        unique_rows,
        agent.working_hours_start,
        agent.working_hours_end,
        base_utc=now_utc(),
    )
    shifted = schedule_stats["shifted"]

    valid_rows = len(unique_rows)
    # Оценка для режима «авто-задачи через оркестратора» (create_tasks=True):
    # оркестратор отработает PreCall/PostCall по каждому контакту.
    credits_required = valid_rows * CREDITS_PER_CONTACT
    credits_available = current_user.credits_balance or 0

    # Режим без авто-задач (create_tasks=False): контакты просто сохраняются,
    # оркестратор не трогает их, кредиты не нужны и баланс не проверяется.
    # Задачи из файла (строки с «Задача»/«Когда звонить») ставятся напрямую —
    # их стоимость показываем справочно, но импорт по ней не блокируем.
    explicit_task_rows = sum(1 for r in unique_rows if _row_has_explicit_task(r))
    credits_required_no_tasks = explicit_task_rows * CREDITS_PER_CONTACT

    blocked_reasons: List[str] = []
    if valid_rows == 0:
        blocked_reasons.append("no_valid_rows")
    if credits_required > credits_available:
        blocked_reasons.append("insufficient_credits")
    can_proceed = len(blocked_reasons) == 0
    # Без авто-задач нехватка кредитов импорт не блокирует.
    can_proceed_without_tasks = valid_rows > 0

    token = save_preview({
        "agent_id": str(agent.id),
        "user_id": str(current_user.id),
        "rows": unique_rows,
        "errors": errors,
        "duplicates": duplicates,
    })

    logger.info(
        f"[AGENT-IMPORT] Preview for user {current_user.id}: total={total_rows}, "
        f"valid={valid_rows}, errors={len(errors)}, duplicates={len(duplicates)}, shifted={shifted}"
    )

    # Полные списки ошибок/дублей остаются в превью (xlsx ошибок), в ответ — начало и счётчики.
    return {
        "preview_token": token,
        "total_rows": total_rows,
        "valid_rows": valid_rows,
        "errors": errors[:PREVIEW_LIST_LIMIT],
        "errors_count": len(errors),
        "duplicates": duplicates[:PREVIEW_LIST_LIMIT],
        "duplicates_count": len(duplicates),
        "shifted_to_working_hours": shifted,
        # Откуда взято время звонка: из файла / дата без времени (начало рабочих
        # часов) / дата в прошлом и пустые — автоматически (через 60 мин, группами).
        "schedule": {
            "column": parsed.get("schedule_column"),
            "from_file": schedule_stats["from_file"],
            "date_only": schedule_stats["date_only"],
            "past": schedule_stats["past"],
            "auto": schedule_stats["auto"],
            "unrecognized_date_columns": parsed.get("unrecognized_date_columns") or [],
        },
        "credits_required_estimate": credits_required,
        "credits_available": credits_available,
        "can_proceed": can_proceed,
        "blocked_reasons": blocked_reasons,
        # Режим create_tasks=False (галочка авто-задач снята)
        "explicit_task_rows": explicit_task_rows,
        "credits_required_estimate_no_tasks": credits_required_no_tasks,
        "can_proceed_without_tasks": can_proceed_without_tasks,
    }


def _row_has_explicit_task(r: dict) -> bool:
    """
    Строка несёт явную задачу из файла, если заполнены «Задача» (task_title)
    и/или «Когда звонить» (scheduled_dt). После json-сериализации превью
    scheduled_dt приходит строкой (или None, если время не задано).
    """
    if r.get("task_title"):
        return True
    sd = r.get("scheduled_dt")
    return bool(sd) and str(sd).strip().lower() not in ("", "none", "null")


def _run_contacts_import(
    preview_token: str,
    agent_id: str,
    user_id: str,
    create_tasks: bool = True,
):
    """
    Фоновый импорт: создаёт AgentContact + Task пачками по IMPORT_CHUNK_SIZE.

    Синхронная функция — BackgroundTasks выполняет её в пуле потоков, поэтому
    запись 10 000 строк не останавливает event loop. id контактов генерируются
    на клиенте (без flush на каждую строку). После каждой пачки — коммит и
    обновление прогресса (save_import_job), его читает /contacts/import/status.

    create_tasks=False — авто-задачи оркестратора не создаются; задача
    ставится только для строк с явно заданными «Задача»/«Когда звонить».
    """
    from backend.services.contact_import_service import (
        load_preview, delete_preview, save_import_job, IMPORT_CHUNK_SIZE,
    )

    job = {
        "status": "running", "user_id": str(user_id), "agent_id": str(agent_id),
        "create_tasks": create_tasks, "total": 0, "processed": 0,
        "created_contacts": 0, "created_tasks": 0, "skipped_duplicates": 0,
    }
    db = SessionLocal()
    try:
        data = load_preview(preview_token)
        if not data or data.get("user_id") != str(user_id):
            logger.error(f"[AGENT-IMPORT] Preview {preview_token} expired/not found/foreign")
            save_import_job(preview_token, {**job, "status": "failed", "error": "preview_expired"})
            return

        agent = db.query(AgentConfig).filter(
            AgentConfig.id == agent_id,
            AgentConfig.user_id == user_id,
        ).first()
        if not agent:
            logger.error(f"[AGENT-IMPORT] Agent {agent_id} not found for import")
            save_import_job(preview_token, {**job, "status": "failed", "error": "agent_not_found"})
            return

        rows = data.get("rows", [])
        job["total"] = len(rows)
        save_import_job(preview_token, job)
        task_kwargs = assistant_task_kwargs(agent)

        # Повторный дедуп против БД (на случай изменений между preview и execute)
        existing_phones = {
            row[0] for row in db.query(AgentContact.phone).filter(
                AgentContact.agent_config_id == agent.id
            ).all()
        }

        for start in range(0, len(rows), IMPORT_CHUNK_SIZE):
            chunk = rows[start:start + IMPORT_CHUNK_SIZE]
            objects = []
            for r in chunk:
                phone = r["phone"]
                if phone in existing_phones:
                    job["skipped_duplicates"] += 1
                    continue
                existing_phones.add(phone)

                name = r.get("name")
                notes = r.get("notes")
                contact = AgentContact(
                    id=uuid.uuid4(),
                    agent_config_id=agent.id,
                    user_id=user_id,
                    name=name,
                    phone=phone,
                    company=r.get("company"),
                    position=r.get("position"),
                    notes=notes,
                    status="new",
                    memory={},
                )
                objects.append(contact)
                job["created_contacts"] += 1

                # Авто-задачи выключены → создаём задачу только если она явно задана в файле.
                if create_tasks or _row_has_explicit_task(r):
                    # scheduled_time_utc — ISO-строка с UTC-маркером
                    try:
                        scheduled_time = datetime.fromisoformat(r["scheduled_time_utc"])
                    except (ValueError, KeyError, TypeError):
                        scheduled_time = now_utc() + timedelta(hours=1)

                    objects.append(Task(
                        is_agent_task=True,
                        agent_contact_id=contact.id,
                        user_id=user_id,
                        contact_id=None,
                        status=TaskStatus.SCHEDULED,
                        scheduled_time=scheduled_time,
                        title=r.get("task_title") or f"Первый звонок: {name or phone}",
                        description=r.get("task_description") or notes or "",
                        **task_kwargs,
                    ))
                    job["created_tasks"] += 1

            db.add_all(objects)
            db.commit()
            job["processed"] = min(start + len(chunk), len(rows))
            save_import_job(preview_token, job)

        delete_preview(preview_token)
        job["status"] = "done"
        save_import_job(preview_token, job)

        logger.info(
            f"[AGENT-IMPORT] ✅ Import done for user {user_id}: "
            f"{job['created_contacts']} contacts, {job['created_tasks']} tasks"
        )

        # Telegram-уведомление владельцу (если настроен личный бот)
        user = db.query(User).filter(User.id == user_id).first()
        if user and user.telegram_bot_token and user.telegram_chat_id:
            try:
                from backend.services.telegram_notification import TelegramNotificationService
                text = (
                    f"🤖 <b>Voicyfy Agent</b>\n\n"
                    f"Импорт контактов завершён.\n"
                    f"Создано контактов: <b>{job['created_contacts']}</b>\n"
                    f"Запланировано звонков: <b>{job['created_tasks']}</b>"
                )
                # Мы в потоке пула — у него нет своего event loop.
                asyncio.run(TelegramNotificationService.send_message(
                    user.telegram_bot_token, user.telegram_chat_id, text
                ))
            except Exception as te:
                logger.warning(f"[AGENT-IMPORT] Telegram notify failed: {te}")

    except Exception as e:
        db.rollback()
        logger.error(f"[AGENT-IMPORT] Import failed for user {user_id}: {e}", exc_info=True)
        # Уже закоммиченные пачки остаются в базе — показываем, сколько успело загрузиться.
        save_import_job(preview_token, {**job, "status": "failed", "error": "import_failed"})
    finally:
        db.close()


@router.post("/contacts/import/execute")
def import_contacts_execute(
    body: ImportExecuteRequest,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Подтверждение импорта — запускает создание контактов в фоне."""
    from backend.services.contact_import_service import (
        load_preview, load_import_job, save_import_job, CREDITS_PER_CONTACT,
    )

    # Повторное нажатие / повтор запроса: импорт по этому превью уже идёт или прошёл.
    job = load_import_job(body.preview_token)
    if job and job.get("user_id") == str(current_user.id) and job.get("status") in ("queued", "running", "done"):
        return {"status": job["status"], "total": job.get("total", 0), "preview_token": body.preview_token}

    data = load_preview(body.preview_token)
    if not data:
        raise HTTPException(status_code=404, detail="preview_expired")
    if data.get("user_id") != str(current_user.id):
        raise HTTPException(status_code=403, detail="forbidden")

    agent = _resolve_agent(db, current_user, body.agent_id or data.get("agent_id"))
    if not agent:
        raise HTTPException(status_code=404, detail="agent_not_found")

    rows = data.get("rows", [])
    if not rows:
        raise HTTPException(status_code=400, detail="no_valid_rows")

    # Финальная проверка баланса кредитов — только если оркестратор будет
    # проставлять авто-задачи. Без авто-задач (create_tasks=False) контакты
    # загружаются целиком вне зависимости от баланса: оркестратор их не
    # обрабатывает, кредиты не списываются.
    if body.create_tasks:
        credits_required = len(rows) * CREDITS_PER_CONTACT
        if credits_required > (current_user.credits_balance or 0):
            raise HTTPException(status_code=402, detail={
                "error": "insufficient_credits",
                "required": credits_required,
                "available": current_user.credits_balance or 0,
            })

    save_import_job(body.preview_token, {
        "status": "queued", "user_id": str(current_user.id), "agent_id": str(agent.id),
        "create_tasks": body.create_tasks, "total": len(rows), "processed": 0,
        "created_contacts": 0, "created_tasks": 0, "skipped_duplicates": 0,
    })
    background_tasks.add_task(
        _run_contacts_import,
        body.preview_token,
        str(agent.id),
        str(current_user.id),
        body.create_tasks,
    )

    estimated = max(5, len(rows) // 10)
    logger.info(
        f"[AGENT-IMPORT] Execute started for user {current_user.id}: "
        f"{len(rows)} rows, create_tasks={body.create_tasks}"
    )
    return {
        "status": "started", "estimated_seconds": estimated, "total": len(rows),
        "preview_token": body.preview_token,
    }


@router.get("/contacts/import/status/{preview_token}")
def import_contacts_status(
    preview_token: str,
    current_user: User = Depends(get_current_user),
):
    """Прогресс фонового импорта: status (queued/running/done/failed), total, processed, created_*."""
    from backend.services.contact_import_service import load_import_job

    job = load_import_job(preview_token)
    if not job:
        raise HTTPException(status_code=404, detail="import_not_found")
    if job.get("user_id") != str(current_user.id):
        raise HTTPException(status_code=403, detail="forbidden")
    return {k: v for k, v in job.items() if k not in ("user_id",)}


@router.get("/contacts/import/errors/{preview_token}")
def import_contacts_errors(
    preview_token: str,
    current_user: User = Depends(get_current_user),
):
    """Скачать xlsx с проблемными строками для исправления."""
    from backend.services.contact_import_service import load_preview, generate_errors_xlsx

    data = load_preview(preview_token)
    if not data:
        raise HTTPException(status_code=404, detail="preview_expired")
    if data.get("user_id") != str(current_user.id):
        raise HTTPException(status_code=403, detail="forbidden")

    content = generate_errors_xlsx(data.get("errors", []))
    return Response(
        content=content,
        media_type=XLSX_MEDIA_TYPE,
        headers={"Content-Disposition": 'attachment; filename="import_errors.xlsx"'},
    )
