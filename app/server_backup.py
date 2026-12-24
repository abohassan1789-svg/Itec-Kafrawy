"""Explicit local operator entry point. Never bootstrap a database or use app defaults."""
import argparse
import json
from pathlib import Path
import time

from app.config import connection_config as cc
from app.config.settings import Settings
from app.services import server_backup as vault
from app.services.private_storage import check_dir, regular


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, "Invalid backup arguments. See --help.\n")


def _settings(path):
    check_dir(path.parent, private=False)
    if regular(path).st_size > 65536:
        raise ValueError
    data = json.loads(path.read_bytes())
    server, db = data["server"], data["database"]
    if (data["schema_version"] != cc.SCHEMA_VERSION or not server["address"] or not server["port"]
            or not db["name"] or not db["user"] or not db["sslmode"]
            or type(db["runtime_only"]) is not bool or not isinstance(db["password"], str)):
        raise ValueError
    p = cc.ConnectionProfile.from_dict(data)
    if p.password_issue or p.validate() or (db["password"] and not p.db_password):
        raise ValueError
    return Settings(db_host=p.server_address, db_port=p.server_port, db_name=p.db_name,
                    db_user=p.db_user, db_password=p.db_password, db_sslmode=p.sslmode,
                    runtime_only=p.runtime_only)


def main(argv=None):
    parser = Parser(allow_abbrev=False)
    commands = parser.add_subparsers(required=True, dest="action")
    for action in ("init", "run", "health", "drill"):
        cmd = commands.add_parser(action, allow_abbrev=False)
        cmd.add_argument("--directory", required=True, type=Path)
        cmd.add_argument("--expect-db", required=True)
        if action != "health":
            cmd.add_argument("--config", required=True, type=Path)
        if action == "run":
            cmd.add_argument("--keep", type=int)
        if action == "health":
            cmd.add_argument("--max-hours", required=True, type=int)
        if action == "drill":
            cmd.add_argument("--target", required=True)
            cmd.add_argument("--confirm-isolated-drill", required=True, action="store_true")
    args = parser.parse_args(argv)
    started = time.monotonic()
    result = dict(operation=args.action, ok=False)
    try:
        root, name = args.directory, args.expect_db
        if args.action == "health":
            result.update(vault.health(root, name, max_hours=args.max_hours))
        else:
            settings = _settings(args.config)
            if args.action == "init":
                vault.initialize(root, settings, name)
            elif args.action == "run":
                vault.run(root, settings, name, keep=args.keep)
            else:
                result.update(vault.drill(root, settings, name, args.target))
        result["ok"] = True
    except Exception as exc:
        result["error"] = type(exc).__name__  # no paths, stderr, SQL or connection details
    result["seconds"] = round(time.monotonic() - started, 3)
    print(json.dumps(result))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
