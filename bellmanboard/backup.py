"""Database backup through the sqlite3 backup API with a mandatory
integrity check and day-based rotation."""
import os
import sqlite3
from datetime import datetime, timezone


def make_backup(db_path, backup_dir, keep=14):
    os.makedirs(backup_dir, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    target = os.path.join(backup_dir, "bellmanboard-%s.db" % stamp)
    src = sqlite3.connect(db_path)
    try:
        dst = sqlite3.connect(target)
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()
    check = sqlite3.connect(target)
    try:
        ok = check.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        check.close()
    if ok != "ok":
        os.unlink(target)
        raise RuntimeError("backup failed integrity check")
    files = sorted(
        f for f in os.listdir(backup_dir)
        if f.startswith("bellmanboard-") and f.endswith(".db"))
    for old in files[:-keep] if keep > 0 else []:
        os.unlink(os.path.join(backup_dir, old))
    return target
