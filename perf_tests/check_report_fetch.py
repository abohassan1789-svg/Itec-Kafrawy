"""قياس جلب الربحية أو كشف المهندسين بالكامل على erp_perf_test فقط.

شغّل كل حالة في عملية مستقلة على نفس البيانات. مفيش إنشاء أو ترحيل أو مزامنة.
دخول مدير الاختبار العادي وخروجه بيتسجّلوا. البصمة بتشمل ترتيب كل التفاصيل.
"""
import argparse
import datetime as dt
import gc
import hashlib
import json
import sys
import time
from contextlib import ExitStack
from unittest.mock import patch

import common
import psycopg

from app.services.auth_service import (
    DEFAULT_ADMIN_PASSWORD,
    DEFAULT_ADMIN_USERNAME,
    AuthService,
)
from app.services.engineer_statement_service import EngineerStatementService
from app.services.project_profitability_service import ProjectProfitabilityService


def signature(result):
    digest = hashlib.sha256()

    def add(item):
        digest.update(json.dumps(item, default=str, sort_keys=True, ensure_ascii=False,
                                 separators=(",", ":")).encode() + b"\n")

    add({k: v for k, v in result.items() if k not in ("rows", "lines")})
    for row in result["rows"]:
        add({k: v for k, v in row.items() if k != "lines"} if "lines" in row else row)
    for line in result.get("lines", []):
        add(line)
    return digest.hexdigest()


def measure(load):
    stats = {"queries": 0, "execute": 0., "fetchall": 0., "fetchone": 0.}

    def traced(key):
        original = getattr(psycopg.Cursor, key)

        def run(*args, **kwargs):
            if key == "execute":
                stats["queries"] += 1
            start = time.perf_counter()
            value = original(*args, **kwargs)
            stats[key] += time.perf_counter() - start
            return value

        return run

    with ExitStack() as stack:
        for key in ("execute", "fetchone", "fetchall"):
            stack.enter_context(patch.object(psycopg.Cursor, key, traced(key)))
        start = time.perf_counter()
        result = load()
        elapsed = time.perf_counter() - start
    peak = None
    if sys.platform.startswith("linux"):
        import resource
        peak = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 2)
    return result, {"total_ms": round(elapsed * 1000, 3), "queries": stats["queries"],
                    "exec_ms": round(stats["execute"] * 1000, 3),
                    "fetch_ms": round((stats["fetchall"] + stats["fetchone"]) * 1000, 3), "peak_mib": peak}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("report", choices=("project", "engineer"))
    parser.add_argument("start", type=dt.date.fromisoformat)
    parser.add_argument("end", type=dt.date.fromisoformat)
    parser.add_argument("--keyword", default="")
    parser.add_argument("--rounds", type=int, default=4)
    args = parser.parse_args()
    if args.rounds < 2 or args.start > args.end or (args.report == "engineer" and args.keyword):
        parser.error("راجع الفترة والبحث. القياس مرتين على الأقل.")
    db = common.open_db()
    common.need_version(db, 79)
    auth = AuthService(db)
    if not auth.login(DEFAULT_ADMIN_USERNAME, DEFAULT_ADMIN_PASSWORD).ok:
        raise SystemExit("تعذر دخول مدير الاختبار.")
    try:
        project = args.report == "project"
        service = ProjectProfitabilityService(db) if project else EngineerStatementService(db)
        options = {"keyword": args.keyword} if project else {}
        runs = []
        for i in range(args.rounds):
            gc.collect()
            result, metrics = measure(lambda: service.report(args.start, args.end, **options))
            if not project and result["ledger"] != result["balance"]:
                raise ValueError("الرصيد غير مطابق للدفتر")
            if not i:
                fingerprint = signature(result)
                count = len(result.get("lines", result["rows"]))
            runs.append(metrics)
            del result
        print(json.dumps({"report": args.report, "rows": count, "sha": fingerprint, "runs": runs}))
    finally:
        auth.logout()
        db.close()


if __name__ == "__main__":
    main()
