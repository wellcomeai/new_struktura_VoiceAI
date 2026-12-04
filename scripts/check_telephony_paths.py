"""
Кто из пользователей телефонии на каком пути: ИП / ООО (Voximplant) или физлицо (Voicyfy).
Только чтение, ничего не меняет. Запуск в Shell на Render:

    python3 scripts/check_telephony_paths.py            # проблемные пользователи
    python3 scripts/check_telephony_paths.py --all      # все, у кого есть заявка физлица или аккаунт телефонии
    python3 scripts/check_telephony_paths.py --vox      # + живой статус верификации своего аккаунта в Voximplant
    python3 scripts/check_telephony_paths.py user@mail  # один пользователь (можно несколько)

Путь считается тем же кодом, что и /api/telephony/status (services/telephony_path.classify).
Проблемные:
  conflict            — физлицо одобрено, а режим Voicyfy не включён: в кабинете плашка «в поддержку»;
                        причина — hosted_numbers.hosted_block_reason (чинить кнопкой админки
                        «Включить режим физлица» или настройкой аккаунта администратора);
  company+approved    — одобренное физлицо со своим верифицированным аккаунтом Voximplant:
                        по решению 04.12.2026 остаётся в Voximplant (только для сведения);
  stale               — (--vox) в базе свой аккаунт не верифицирован, а в Voximplant уже VERIFIED:
                        откроет «Телефонию» — статус обновится, путь станет company;
  balance             — деньги на телефонном балансе Voicyfy у того, кто не на пути individual.
"""
import argparse
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(line_buffering=True)

import backend.core.config  # noqa: E402,F401
from sqlalchemy import func  # noqa: E402
from backend.db.session import SessionLocal  # noqa: E402
from backend.models.user import User  # noqa: E402
from backend.models.telephony_verification import TelephonyVerification  # noqa: E402
from backend.models.voximplant_child import VoximplantChildAccount  # noqa: E402
from backend.services import telephony_path, telephony_wallet  # noqa: E402
from backend.services.hosted_numbers import hosted_block_reason  # noqa: E402


async def vox_status(row) -> str:
    from backend.services.voximplant_partner import get_voximplant_partner_service
    try:
        r = await get_voximplant_partner_service().check_verification_status(
            child_account_id=row.vox_account_id, child_api_key=row.vox_api_key)
    except Exception as e:  # noqa: BLE001
        return f"error: {e}"
    return r.get("verification_status") if r.get("success") else f"error: {r.get('error')}"


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("emails", nargs="*")
    ap.add_argument("--all", action="store_true", help="показать всех, а не только проблемных")
    ap.add_argument("--vox", action="store_true", help="запросить статус своего аккаунта в Voximplant")
    args = ap.parse_args()

    db = SessionLocal()
    try:
        user_ids = {uid for (uid,) in db.query(TelephonyVerification.user_id).all()}
        user_ids |= {uid for (uid,) in db.query(VoximplantChildAccount.user_id)
                     .filter(VoximplantChildAccount.user_id.isnot(None)).all()}
        q = db.query(User).filter(User.id.in_(user_ids)) if user_ids else db.query(User).filter(False)
        if args.emails:
            q = db.query(User).filter(func.lower(User.email).in_([e.lower() for e in args.emails]))
        users = q.order_by(User.email).all()

        counts: dict = {}
        shown = 0
        for user in users:
            row = db.query(VoximplantChildAccount).filter(VoximplantChildAccount.user_id == user.id).first()
            v = db.query(TelephonyVerification).filter(TelephonyVerification.user_id == user.id).first()
            path = telephony_path.classify(row, v)
            counts[path] = counts.get(path, 0) + 1
            balance = telephony_wallet.balance(db, user.id) / 100
            flags = []
            if path == telephony_path.CONFLICT:
                flags.append("CONFLICT: " + (hosted_block_reason(db, user.id) or "?"))
            if path == telephony_path.COMPANY and v is not None and v.status == "approved":
                flags.append("company+approved: остаётся в Voximplant")
            if balance and path != telephony_path.INDIVIDUAL:
                flags.append(f"balance: {balance:.2f} ₽ на телефонном балансе Voicyfy")
            vs = None
            if args.vox and row is not None and not row.is_hosted and row.vox_account_id and row.vox_api_key:
                vs = await vox_status(row)
                if vs == "VERIFIED" and not row.is_verified:
                    flags.append("stale: в Voximplant VERIFIED, в базе — нет")
            if not (flags or args.all or args.emails):
                continue
            shown += 1
            own = "—"
            if row is not None:
                own = ("hosted" if row.is_hosted else
                       f"own {row.vox_account_id} status={row.verification_status.value if row.verification_status else None}"
                       f" numbers={len(row.phone_numbers or [])}")
            print(f"{user.email:40} path={path:18} заявка={v.status if v else '—':15} аккаунт={own}"
                  + (f" vox={vs}" if vs else ""))
            for f in flags:
                print(f"    ↳ {f}")

        print()
        print(f"Пользователей: {len(users)}, показано: {shown}")
        for p in telephony_path.ALL_PATHS:
            if counts.get(p):
                print(f"  {p:18} {counts[p]}")
    finally:
        db.close()


if __name__ == "__main__":
    asyncio.run(main())
