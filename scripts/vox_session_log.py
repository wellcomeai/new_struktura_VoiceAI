"""
Что произошло в сессии Voximplant исходящего звонка агента.
Запуск в Shell на Render:

    python3 scripts/vox_session_log.py --email user@example.com     # последние 5 звонков агента
    python3 scripts/vox_session_log.py --email user@example.com -n 10
    python3 scripts/vox_session_log.py 5309771996                   # конкретная сессия (call_session_history_id)
    python3 scripts/vox_session_log.py --email user@example.com --recent 10
        # последние сессии аккаунта (и ручные «Исходящие», и звонки агента) — кратко, без логов

Печатает: правило и сценарий, длительность сессии, ноги звонка (набрали ли номер,
с какого caller_id, чем закончилось) и хвост лога сессии VoxEngine (ошибки сценария,
вызовы /outbound-config). Ничего не меняет.

Ищет сессию в аккаунте пользователя (для физлица — аккаунт администратора, на
котором его номера), при ошибке ключа — через родительский аккаунт.
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(line_buffering=True)

import backend.core.config  # noqa: E402,F401  (первым, как в app.py)
import logging  # noqa: E402
import httpx  # noqa: E402
from backend.core.config import settings  # noqa: E402
from backend.db.session import SessionLocal  # noqa: E402
from backend.models.user import User  # noqa: E402
from backend.models.agent_call import AgentCall  # noqa: E402
from backend.models.voximplant_child import VoximplantChildAccount  # noqa: E402

API = "https://api.voximplant.com/platform_api"
# Ключи идут в теле POST, а не в URL; httpx-логи URL всё равно глушим
logging.getLogger("httpx").setLevel(logging.WARNING)
LOG_TAIL_LINES = 120
LOG_KEYWORDS = ("error", "exception", "fail", "config", "callpstn", "disconnect",
                "terminat", "hangup", "outbound", "gemini", "❌", "⚠")


def call_history(account: VoximplantChildAccount, session_id: str) -> dict:
    params = {
        "account_id": account.vox_account_id,
        "api_key": account.vox_api_key,
        "call_session_history_id": session_id,
        "from_date": "2020-01-01 00:00:00",
        "to_date": "2099-01-01 00:00:00",
        "with_calls": "true",
        "with_other_resources": "true",
    }
    with httpx.Client(timeout=20.0) as client:
        data = client.post(f"{API}/GetCallHistory", data=params).json()
        if (data.get("error") or {}).get("code") == 100 and settings.VOXIMPLANT_PARENT_ACCOUNT_ID:
            params.update(account_id=settings.VOXIMPLANT_PARENT_ACCOUNT_ID,
                          api_key=settings.VOXIMPLANT_PARENT_API_KEY,
                          child_account_id=account.vox_account_id)
            data = client.post(f"{API}/GetCallHistory", data=params).json()
    return data


def print_log(url: str) -> None:
    try:
        with httpx.Client(timeout=20.0, follow_redirects=True) as client:
            resp = client.get(url)
        if resp.status_code != 200:
            print(f"   лог: HTTP {resp.status_code} — откройте ссылку вручную: {url}")
            return
        lines = resp.text.splitlines()
    except Exception as e:  # noqa: BLE001
        print(f"   лог не скачался ({e}): {url}")
        return
    print(f"   лог сессии: {len(lines)} строк, {url}")
    hits = [l for l in lines if any(k in l.lower() for k in LOG_KEYWORDS)]
    if hits:
        print("   --- важные строки ---")
        for l in hits[-60:]:
            print("   " + l[:400])
    print(f"   --- последние {LOG_TAIL_LINES} строк ---")
    for l in lines[-LOG_TAIL_LINES:]:
        print("   " + l[:400])


def show_session(account: VoximplantChildAccount, session_id: str) -> None:
    print(f"\n=== Сессия {session_id} (аккаунт {account.vox_account_id}, hosted={account.is_hosted}) ===")
    data = call_history(account, session_id)
    if "error" in data:
        print(f"   Voximplant ошибка: {data['error']}")
        return
    sessions = data.get("result") or []
    if not sessions:
        print("   сессия не найдена в истории (подождите минуту или проверьте аккаунт)")
        return
    s = sessions[0]
    print(f"   старт: {s.get('start_date')}  длительность сессии: {s.get('duration')} c")
    print(f"   правило: {s.get('rule_name')}  приложение: {s.get('application_name')}")
    print(f"   finish_reason: {s.get('finish_reason')}")
    try:
        custom = json.loads(s.get("custom_data") or "{}")
        print(f"   customData: phone={custom.get('phone_number')} caller_id={custom.get('caller_id')} "
              f"type={custom.get('assistant_type')} assistant={custom.get('assistant_id')}")
    except (ValueError, TypeError):
        print(f"   customData: {str(s.get('custom_data'))[:300]}")
    calls = s.get("calls") or []
    if not calls:
        print("   ног звонка НЕТ — сценарий не вызвал callPSTN (номер не набирался)")
    for c in calls:
        print(f"   нога: {'вход' if c.get('incoming') else 'исход'} {c.get('local_number')} → "
              f"{c.get('remote_number')}  длит. {c.get('duration')} c  "
              f"successful={c.get('successful')}  код={c.get('finish_code') or c.get('finish_reason')}  "
              f"стоимость={c.get('cost')}")
    for r in s.get("other_resource_usage") or []:
        print(f"   ресурс: {r.get('resource_type')} {r.get('description') or ''} стоимость={r.get('cost')}")
    if s.get("log_file_url"):
        print_log(s["log_file_url"])
    else:
        print("   ссылки на лог нет")


def recent_sessions(account: VoximplantChildAccount, count: int) -> None:
    """Короткая сводка последних сессий аккаунта: правило, номер, итог ноги."""
    from datetime import datetime, timedelta, timezone
    now = datetime.now(timezone.utc)
    params = {
        "account_id": account.vox_account_id,
        "api_key": account.vox_api_key,
        "from_date": (now - timedelta(days=3)).strftime("%Y-%m-%d %H:%M:%S"),
        "to_date": (now + timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S"),
        "count": count,
        "with_calls": "true",
        "desc_order": "true",
    }
    with httpx.Client(timeout=20.0) as client:
        data = client.post(f"{API}/GetCallHistory", data=params).json()
    if "error" in data:
        print(f"Voximplant ошибка: {data['error']}")
        return
    for s in data.get("result") or []:
        try:
            custom = json.loads(s.get("custom_data") or "{}")
        except (ValueError, TypeError):
            custom = {}
        legs = s.get("calls") or []
        leg_info = "; ".join(
            f"{'вход' if c.get('incoming') else 'исход'} {c.get('local_number')}→{c.get('remote_number')} "
            f"{c.get('duration')}c ok={c.get('successful')}"
            for c in legs
        ) or "ног нет"
        print(f"{s.get('start_date')}  session={s.get('call_session_history_id')}  "
              f"rule={s.get('rule_name')}  phone={custom.get('phone_number', '-')}  "
              f"task={str(custom.get('task_title') or custom.get('task') or '')[:40]!r}  | {leg_info}")


def account_for_user(db, user_id):
    return db.query(VoximplantChildAccount).filter(
        VoximplantChildAccount.user_id == user_id
    ).order_by(VoximplantChildAccount.is_hosted.desc()).first()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("sessions", nargs="*", help="call_session_history_id")
    ap.add_argument("--email", help="владелец: взять последние звонки его агента")
    ap.add_argument("-n", type=int, default=5, help="сколько последних звонков агента (с --email)")
    ap.add_argument("--recent", type=int, default=0,
                    help="показать N последних сессий аккаунта (ручные и агента), без логов")
    args = ap.parse_args()

    db = SessionLocal()
    try:
        user = None
        if args.email:
            user = db.query(User).filter(User.email.ilike(args.email.strip())).first()
            if not user:
                sys.exit(f"Пользователь {args.email} не найден")
        if user and args.recent:
            acc = account_for_user(db, user.id)
            if not acc:
                sys.exit("У пользователя нет аккаунта телефонии")
            recent_sessions(acc, args.recent)
            return
        sessions = list(args.sessions)
        if user and not sessions:
            rows = (db.query(AgentCall)
                    .filter(AgentCall.user_id == user.id, AgentCall.call_session_id.isnot(None))
                    .order_by(AgentCall.created_at.desc()).limit(args.n).all())
            for r in rows:
                print(f"AgentCall {r.id} {r.created_at} status={r.status} session={r.call_session_id}")
            sessions = [r.call_session_id for r in rows]
        if not sessions:
            sys.exit("Нет сессий: передайте номер сессии или --email")

        if user:
            accounts = [account_for_user(db, user.id)]
        else:
            # Без email: ищем сессию по всем аккаунтам с ключами (первый ответивший)
            accounts = db.query(VoximplantChildAccount).filter(
                VoximplantChildAccount.vox_api_key.isnot(None),
                VoximplantChildAccount.is_hosted.is_(False),
            ).all()
        accounts = [a for a in accounts if a]
        if not accounts:
            sys.exit("У пользователя нет аккаунта телефонии")
        if user:
            a = accounts[0]
            print(f"Аккаунт: {a.vox_account_id} hosted={a.is_hosted} "
                  f"правила: {json.dumps(a.vox_rule_ids or {}, ensure_ascii=False)}")

        for sid in sessions:
            if len(accounts) == 1:
                show_session(accounts[0], sid)
                continue
            for a in accounts:
                data = call_history(a, sid)
                if data.get("result"):
                    show_session(a, sid)
                    break
            else:
                print(f"\nСессия {sid} не найдена ни в одном аккаунте")
    finally:
        db.close()


if __name__ == "__main__":
    main()
