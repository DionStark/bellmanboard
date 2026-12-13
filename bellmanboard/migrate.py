"""Moving BellmanBoard to another server without losing a thing (owner,
13.12: "people must be comfortable, everything must work, no data lost,
no settings lost").

The move is three commands around the ordinary verified backup
(backup.py), plus maintenance mode (maintenance.py):

  old server   maintenance on        -- read-only, phones keep photos
               migrate-export        -- one verified .bbk + migration.json
  copy the folder (and env.production) to the new server
  new server   migrate-import        -- check, restore, then PROVE it:
                                        the new copy must match the old one
                                        table by table, row by row, file by
                                        file; and the settings that live
                                        outside the database must match too
  switch the address (DNS) to the new server; the old one stays read-only
  and untouched -- the way back is switching the address back.

migration.json holds a fingerprint of the exported snapshot: for every
table its row count and a SHA-256 of all its rows; for every file its
name, size and SHA-256 (already in the backup manifest); and for the
settings kept in env.production only the NAMES and a SHA-256 of each
value -- never a secret itself.  The fingerprint is taken straight from
the database file, read-only and without running migrations, so a newer
code version on the new server cannot blur the comparison.
"""
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import tempfile
from datetime import datetime, timezone

from . import backup, maintenance

FORMAT = "bellmanboard-migration/1"
# settings people notice at once when they are lost
IMPORTANT_ENV = ("BB_SECRET", "BB_PUBLIC_URL", "BB_SMTP_HOST",
                 "BB_SMTP_USER", "BB_SMTP_PASSWORD", "BB_SMTP_FROM",
                 "BB_VAPID_PRIVATE_KEY", "BB_PMS_DROP_DIR")


class MigrationError(Exception):
    pass


# ---------------------------------------------------------- fingerprint

def fingerprint(db_path):
    """{table: {"rows": n, "sha256": hex}} plus the schema version, read
    from the file as it is (read-only, no migration)."""
    uri = "file:%s?mode=ro" % os.path.abspath(db_path)
    conn = sqlite3.connect(uri, uri=True)
    try:
        tables = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT "
            "LIKE 'sqlite_%' ORDER BY name")]
        out = {}
        for t in tables:
            h, n = hashlib.sha256(), 0
            cols = [r[1] for r in conn.execute('PRAGMA table_info("%s")' % t)]
            order = ", ".join('"%s"' % c for c in cols)
            for row in conn.execute('SELECT * FROM "%s" ORDER BY %s'
                                    % (t, order)):
                h.update(json.dumps(row, default=str).encode())
                h.update(b"\n")
                n += 1
            out[t] = {"rows": n, "sha256": h.hexdigest()}
        try:
            version = conn.execute("PRAGMA user_version").fetchone()[0]
        except sqlite3.DatabaseError:
            version = None
        return {"schema_user_version": version, "tables": out}
    finally:
        conn.close()


def files_fingerprint(storage_dir, names):
    """{name: sha256} for the files a snapshot points to, as found on
    disk (missing -> None)."""
    out = {}
    for name in sorted(set(names)):
        path = os.path.join(storage_dir, name)
        out[name] = backup._sha(path) if os.path.isfile(path) else None
    return out


# ------------------------------------------------------------ settings

def read_env(path):
    """KEY=VALUE lines of an env file (comments and blanks skipped)."""
    out = {}
    if not path or not os.path.isfile(path):
        return out
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            out[key.strip()] = value.strip().strip('"').strip("'")
    return out


def env_digest(env):
    """Names and a SHA-256 of every value -- enough to prove two servers
    carry the same settings without writing a secret anywhere."""
    return {k: hashlib.sha256(v.encode()).hexdigest()
            for k, v in sorted(env.items())}


def _app_version():
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    try:
        return subprocess.run(
            ["git", "-C", here, "rev-parse", "--short", "HEAD"],
            capture_output=True, text=True, timeout=5).stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


# -------------------------------------------------------------- export

def export(db_path, storage_dir, out_dir, env_path=None, rehearsal=False):
    """One verified backup and migration.json in out_dir.  Refuses unless
    the app is in maintenance (nothing may change after the snapshot),
    except for a rehearsal."""
    if not rehearsal and not maintenance.is_on(db_path):
        raise MigrationError(
            "turn maintenance on first (python3 -m bellmanboard maintenance "
            "on) -- nothing may change after the final export; use "
            "--rehearsal for a practice run")
    os.makedirs(out_dir, exist_ok=True)
    bundle = backup.make_backup(db_path, out_dir, keep=10 ** 6,
                                storage_dir=storage_dir)
    work = tempfile.mkdtemp(prefix="bb-migrate-", dir=out_dir)
    try:
        manifest = backup._extract_checked(bundle, work)
        fp = fingerprint(os.path.join(work, "db.sqlite"))
    finally:
        shutil.rmtree(work, ignore_errors=True)
    info = {
        "format": FORMAT,
        "created_at": datetime.now(timezone.utc).replace(
            microsecond=0).isoformat(),
        "rehearsal": bool(rehearsal),
        "app_version": _app_version(),
        "bundle": os.path.basename(bundle),
        "bundle_sha256": backup._sha(bundle),
        "database": fp,
        "files": {f["name"]: f["sha256"] for f in manifest["files"]},
        "missing_files": [m["name"] for m in manifest["missing"]],
        "hotels": manifest["hotels"],
        "settings": env_digest(read_env(env_path)) if env_path else {},
    }
    path = os.path.join(out_dir, "migration.json")
    with open(path + ".partial", "w", encoding="utf-8") as fh:
        json.dump(info, fh, indent=1)
    os.replace(path + ".partial", path)
    return path, info


# -------------------------------------------------------------- import

def _load(from_dir):
    path = os.path.join(from_dir, "migration.json")
    if not os.path.isfile(path):
        raise MigrationError("migration.json is not in %s" % from_dir)
    with open(path, encoding="utf-8") as fh:
        info = json.load(fh)
    if info.get("format") != FORMAT:
        raise MigrationError("not a BellmanBoard migration folder")
    bundle = os.path.join(from_dir, info["bundle"])
    if not os.path.isfile(bundle):
        raise MigrationError("the backup %s is not in the folder"
                             % info["bundle"])
    if backup._sha(bundle) != info["bundle_sha256"]:
        raise MigrationError("the backup file changed on the way "
                             "(checksum differs) -- copy it again")
    return info, bundle


def compare(info, db_path, storage_dir, env_path=None):
    """[(level, line)] -- 'ok', 'warn' or 'fail' for every check."""
    lines = []
    live = fingerprint(db_path)
    want = info["database"]["tables"]
    have = live["tables"]
    bad = []
    for table, w in sorted(want.items()):
        h = have.get(table)
        if h is None:
            bad.append("%s: missing" % table)
        elif h != w:
            bad.append("%s: %d rows (expected %d)%s" % (
                table, h["rows"], w["rows"],
                "" if h["rows"] != w["rows"] else ", content differs"))
    extra = sorted(set(have) - set(want))
    if bad:
        lines.append(("fail", "Database differs: " + "; ".join(bad)))
    else:
        lines.append(("ok", "Database identical: %d tables, %d rows" % (
            len(want), sum(t["rows"] for t in want.values()))))
    if extra:
        lines.append(("warn", "Tables only on the new server: "
                      + ", ".join(extra)))
    files = files_fingerprint(storage_dir, info["files"])
    wrong = [n for n, sha in info["files"].items() if files.get(n) != sha]
    if wrong:
        lines.append(("fail", "%d photos/reports missing or changed, e.g. %s"
                      % (len(wrong), ", ".join(wrong[:3]))))
    else:
        lines.append(("ok", "Photos and reports identical: %d files"
                      % len(info["files"])))
    if info.get("missing_files"):
        lines.append(("warn", "%d files were already missing on the old "
                      "server (not lost in the move)"
                      % len(info["missing_files"])))
    if info.get("settings"):
        env = env_digest(read_env(env_path)) if env_path else {}
        if not env_path or not env:
            lines.append(("fail", "Settings file not given or empty: pass "
                          "--env /opt/bellmanboard/env.production"))
        else:
            gone = [k for k in info["settings"] if k not in env]
            diff = [k for k in info["settings"]
                    if k in env and env[k] != info["settings"][k]]
            for keys, word in ((gone, "missing"), (diff, "different")):
                if keys:
                    important = [k for k in keys if k in IMPORTANT_ENV]
                    lines.append(("fail" if important else "warn",
                                  "Settings %s: %s" % (word,
                                                       ", ".join(keys))))
            if not gone and not diff:
                lines.append(("ok", "Settings identical: %d values"
                              % len(info["settings"])))
    version = _app_version()
    if info.get("app_version") and version and \
            version != info["app_version"]:
        lines.append(("warn", "App version: old %s, new %s -- the new "
                      "server must run the same or a newer version"
                      % (info["app_version"], version)))
    return lines


def import_(from_dir, db_path, storage_dir, env_path=None, replace=False):
    """Check the folder, restore it, then prove the copy.  Refuses to
    overwrite a database with data unless replace=True."""
    info, bundle = _load(from_dir)
    if os.path.exists(db_path) and os.path.getsize(db_path) > 0 and \
            not replace:
        raise MigrationError(
            "%s already has a database; this command is for a new server "
            "(add --replace to overwrite it; the old one is kept as "
            "*.before-restore-<time>)" % db_path)
    backup.verify(bundle)
    summary = backup.restore(bundle, db_path, storage_dir)
    lines = compare(info, db_path, storage_dir, env_path)
    return summary, lines


def report_text(lines):
    mark = {"ok": "OK  ", "warn": "WARN", "fail": "FAIL"}
    return "\n".join("%s  %s" % (mark[lvl], text) for lvl, text in lines)


def passed(lines):
    return not any(lvl == "fail" for lvl, _t in lines)
