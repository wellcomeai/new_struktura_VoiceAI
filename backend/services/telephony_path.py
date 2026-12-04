"""
Путь телефонии пользователя — единственный источник правды «ИП / ООО или физлицо».

Раньше режим выводился на месте из трёх источников (заявка физлица, флаг
is_hosted, статус своего аккаунта Voximplant), и при противоречии интерфейс по
умолчанию показывал кнопки ИП: одобренное физлицо без hosted-записи нажимало
«Пополнить баланс» и попадало в биллинг Voximplant. Теперь /api/telephony/status
отдаёт поле path, страница рисует кнопки только по нему, а эндпоинты Voximplant и
телефонного кошелька проверяют его же.

    none               ничего не начато                       → выбор ИП / физлицо
    company_pending    свой аккаунт, верификация не завершена → Voximplant (верификация, биллинг)
    company            свой аккаунт верифицирован (ИП / ООО,  → Voximplant
                       и физлица, верифицированные в самом
                       Voximplant до ветки 2010-verification)
    individual_pending анкета физлица подана / на доработке   → только статус анкеты
    individual         физлицо в режиме Voicyfy (hosted)      → телефонный баланс, /hosted/*
    conflict           физлицо одобрено, но режим Voicyfy     → ничего, плашка «в поддержку»
                       включить нельзя

Верифицированный свой аккаунт важнее одобренной анкеты физлица: такой клиент уже
оформлен у оператора и платит в Voximplant (решение от 04.12.2026).
"""

import time
from typing import Iterable, Optional, Tuple

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from backend.core.logging import get_logger

logger = get_logger(__name__)

NONE = "none"
COMPANY_PENDING = "company_pending"
COMPANY = "company"
INDIVIDUAL_PENDING = "individual_pending"
INDIVIDUAL = "individual"
CONFLICT = "conflict"

ALL_PATHS = (NONE, COMPANY_PENDING, COMPANY, INDIVIDUAL_PENDING, INDIVIDUAL, CONFLICT)

# Кому можно в Voximplant напрямую (верификация, биллинг, покупка, SIP)
VOXIMPLANT_PATHS = (COMPANY_PENDING, COMPANY)
# Кому можно подключить свой аккаунт (/setup)
SETUP_PATHS = (NONE, COMPANY_PENDING, COMPANY)

_APPROVED = "approved"
_PENDING = ("submitted", "needs_revision")


def classify(row, verification) -> str:
    """
    Чистая функция: путь по строке VoximplantChildAccount пользователя (или None)
    и его заявке физлица (или None). Порядок проверок и есть правило разграничения.
    """
    v_status = getattr(verification, "status", None)
    if row is not None and getattr(row, "is_hosted", False):
        return INDIVIDUAL
    if row is not None and getattr(row, "is_verified", False):
        return COMPANY
    if v_status == _APPROVED:
        return CONFLICT
    if v_status in _PENDING:
        return INDIVIDUAL_PENDING
    if row is not None:
        return COMPANY_PENDING
    return NONE


_UNSET = object()


def resolve(db: Session, user_id, row=_UNSET) -> Tuple[str, Optional[str]]:
    """
    Путь пользователя и причина (только для conflict). Без записи в БД.
    row — уже загруженная строка VoximplantChildAccount (None — её нет).
    """
    from backend.models.voximplant_child import VoximplantChildAccount
    from backend.services.telephony_verification_service import get_for_user
    if row is _UNSET:
        row = db.query(VoximplantChildAccount).filter(
            VoximplantChildAccount.user_id == user_id
        ).first()
    path = classify(row, get_for_user(db, user_id))
    reason = None
    if path == CONFLICT:
        from backend.services.hosted_numbers import hosted_block_reason
        reason = hosted_block_reason(db, user_id)
    return path, reason


_DENY_TEXT = {
    NONE: "{action}: сначала подключите телефонию",
    COMPANY_PENDING: "{action} доступно только после верификации физлица в Voicyfy",
    COMPANY: "{action} доступно только физлицам: у вас аккаунт телефонии ИП / ООО в Voximplant",
    INDIVIDUAL_PENDING: "{action} недоступно: ваша анкета физлица на проверке. "
                        "Чтобы подключиться как ИП / ООО, напишите в поддержку",
    INDIVIDUAL: "{action} недоступно: вы верифицированы как физлицо — номера и баланс в Voicyfy",
    CONFLICT: "Верификация физлица одобрена, но номера Voicyfy подключить не удалось — "
              "напишите в поддержку @voicyfy_support",
}


def require(db: Session, user, allowed: Iterable[str], action: str, row=_UNSET) -> str:
    """403, если путь пользователя не из allowed. Возвращает путь."""
    path, reason = resolve(db, user.id, row)
    if path in allowed:
        return path
    if path == CONFLICT:
        report_conflict(user, reason)
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail=_DENY_TEXT.get(path, "{action} недоступно").format(action=action),
        headers={"X-Error-Code": f"telephony_path_{path}"},
    )


# Сообщать администратору о conflict не чаще раза в CONFLICT_NOTIFY_SECONDS на
# пользователя (память процесса — после рестарта сообщит снова, это нормально).
CONFLICT_NOTIFY_SECONDS = 6 * 3600
_conflict_notified: dict = {}


def report_conflict(user, reason: Optional[str]) -> None:
    key = str(user.id)
    now = time.monotonic()
    last = _conflict_notified.get(key)
    if last is not None and now - last < CONFLICT_NOTIFY_SECONDS:
        return
    _conflict_notified[key] = now
    email = getattr(user, "email", key)
    logger.warning(f"[TELEPHONY-PATH] conflict for {email}: {reason}")
    try:
        from backend.services import verification_bot
        verification_bot.notify_admin_soon(
            f"⚠️ Физлицо {verification_bot.esc(email)} одобрено, но режим Voicyfy не включается: "
            f"{verification_bot.esc(reason or 'причина неизвестна')}. Клиент видит «напишите в поддержку»."
        )
    except Exception as e:  # уведомление — best effort
        logger.warning(f"[TELEPHONY-PATH] notify failed: {e}")
