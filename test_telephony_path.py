"""
Тест разграничения «ИП / ООО (Voximplant) или физлицо (Voicyfy)» без БД и сети:
    python test_telephony_path.py

Проверяет таблицу путей services/telephony_path.classify и то, что require()
пускает в Voximplant только company*, а в телефонный баланс — только individual.
"""
from types import SimpleNamespace

import backend.core.config  # noqa: F401
from fastapi import HTTPException

from backend.services import telephony_path as tp


def row(hosted=False, verified=False):
    return SimpleNamespace(is_hosted=hosted, is_verified=verified)


def ver(status):
    return SimpleNamespace(status=status)


CASES = [
    # (строка аккаунта, заявка физлица, ожидаемый путь)
    (None, None, tp.NONE),
    (None, ver("rejected"), tp.NONE),
    (row(), None, tp.COMPANY_PENDING),
    (row(), ver("rejected"), tp.COMPANY_PENDING),
    (row(verified=True), None, tp.COMPANY),
    # решение 04.12.2026: верифицирован в Voximplant — остаётся в Voximplant
    (row(verified=True), ver("approved"), tp.COMPANY),
    (row(verified=True), ver("submitted"), tp.COMPANY),
    (None, ver("submitted"), tp.INDIVIDUAL_PENDING),
    (None, ver("needs_revision"), tp.INDIVIDUAL_PENDING),
    (row(), ver("submitted"), tp.INDIVIDUAL_PENDING),
    (row(hosted=True), ver("approved"), tp.INDIVIDUAL),
    (row(hosted=True), None, tp.INDIVIDUAL),
    # одобрено, а режим Voicyfy не включился — не ИП, а conflict
    (None, ver("approved"), tp.CONFLICT),
    (row(), ver("approved"), tp.CONFLICT),
]


def test_classify():
    for r, v, expected in CASES:
        got = tp.classify(r, v)
        assert got == expected, f"{r} {v}: {got} != {expected}"


def check_require(path, allowed, should_pass):
    original = tp.resolve
    tp.resolve = lambda db, user_id, row=None: (path, "тест" if path == tp.CONFLICT else None)
    original_report = tp.report_conflict
    tp.report_conflict = lambda user, reason: None
    try:
        tp.require(None, SimpleNamespace(id="u", email="u@x"), allowed, "Действие")
        assert should_pass, f"{path} прошёл в {allowed}"
    except HTTPException as e:
        assert not should_pass, f"{path} не пустили в {allowed}"
        assert e.status_code == 403
        assert e.headers["X-Error-Code"] == f"telephony_path_{path}"
    finally:
        tp.resolve = original
        tp.report_conflict = original_report


def test_require():
    for path in tp.ALL_PATHS:
        check_require(path, tp.VOXIMPLANT_PATHS, path in (tp.COMPANY_PENDING, tp.COMPANY))
        check_require(path, (tp.INDIVIDUAL,), path == tp.INDIVIDUAL)
        check_require(path, tp.SETUP_PATHS, path in (tp.NONE, tp.COMPANY_PENDING, tp.COMPANY))


if __name__ == "__main__":
    test_classify()
    test_require()
    print("OK: test_telephony_path")
