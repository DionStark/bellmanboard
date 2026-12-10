"""Backups that restore a whole hotel: the database AND its files.

A backup is one file `bellmanboard-YYYYmmdd-HHMMSS.bbk` (a tar archive):

  manifest.json   -- when, schema version, hotels, and for every file its
                     size, SHA-256, owning table/row/hotel; the database's
                     own SHA-256; files the database pointed to but that
                     were already gone from disk ("missing")
  db.sqlite       -- a consistent snapshot (sqlite3 backup API) that passed
                     PRAGMA integrity_check
  files/<name>    -- every photo and generated report the snapshot points
                     to (cleaning, checks, repairs, Lost & Found, reports)

Consistency with uploads happening during the backup: the database is
snapshotted first, then exactly the files that snapshot points to are
copied.  A photo saved a moment later is not in the snapshot and not in
the archive (it will be in the next backup); a photo the snapshot points
to is always in the archive unless it had already disappeared, which the
manifest records.

Restore checks everything first (archive readable, every checksum, the
database integrity) in a temporary folder and only then replaces the live
database and files; the previous ones are kept next to them
(*.before-restore-<time>).  Nothing live is touched when a check fails.

Retention after a restore: photos older than the 7-day rule come back and
the hourly photo_retention job removes them again (Lost & Found photos
stay with their item, as in live use).  Backups themselves are kept
`keep` days (14 by default).

Old backups (a bare `.db` file from earlier versions) still restore, but
without files -- the restore says so.
"""
import hashlib
import io
import json
import os
import shutil
import sqlite3
import tarfile
import tempfile
from datetime import datetime, timezone

SUFFIX = ".bbk"
FILE_TABLES = (
    ("clean_photos", "stored_name"),
    ("ticket_photos", "stored_name"),
    ("lostfound_photos", "stored_name"),
    ("remark_photos", "stored_name"),
    ("report_runs", "stored_name"),
    ("hotel_profiles", "contract_file"),
)


class BackupError(Exception):
    """The backup or restore check failed; nothing live was changed."""


def _sha(path_or_bytes):
    h = hashlib.sha256()
    if isinstance(path_or_bytes, (bytes, bytearray)):
        h.update(path_or_bytes)
        return h.hexdigest()
    with open(path_or_bytes, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _snapshot(db_path, target):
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
        raise BackupError("database snapshot failed the integrity check: %s"
                          % ok)


def _referenced_files(snapshot):
    conn = sqlite3.connect(snapshot)
    conn.row_factory = sqlite3.Row
    out = []
    try:
        tables = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        for table, col in FILE_TABLES:
            if table not in tables:
                continue
            for r in conn.execute(
                    "SELECT rowid AS id, hotel_id, %s AS name FROM %s WHERE %s<>''"
                    % (col, table, col)):
                out.append({"table": table, "row": r["id"],
                            "hotel_id": r["hotel_id"],
                            "name": os.path.basename(r["name"])})
        hotels = [{"id": r["id"], "name": r["name"]} for r in conn.execute(
            "SELECT id, name FROM hotels ORDER BY id")] \
            if "hotels" in tables else []
        version = conn.execute(
            "SELECT value FROM schema_meta WHERE key='version'").fetchone()
    finally:
        conn.close()
    return out, hotels, (version[0] if version else "")


def make_backup(db_path, backup_dir, keep=14, storage_dir=None):
    """Write one verified backup bundle and rotate old ones.  Returns its
    path.  storage_dir defaults to the app's uploads folder next to the
    database."""
    os.makedirs(backup_dir, exist_ok=True)
    storage_dir = storage_dir or os.path.join(
        os.path.dirname(os.path.abspath(db_path)), "uploads")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    target = os.path.join(backup_dir, "bellmanboard-%s%s" % (stamp, SUFFIX))
    n = 1
    while os.path.exists(target):
        target = os.path.join(backup_dir, "bellmanboard-%s-%d%s"
                              % (stamp, n, SUFFIX))
        n += 1
    work = tempfile.mkdtemp(prefix="bb-backup-", dir=backup_dir)
    try:
        snap = os.path.join(work, "db.sqlite")
        _snapshot(db_path, snap)
        refs, hotels, version = _referenced_files(snap)
        files, missing, seen = [], [], set()
        for ref in refs:
            src = os.path.join(storage_dir, ref["name"])
            if ref["name"] in seen:
                continue
            if not os.path.isfile(src):
                missing.append(ref)
                continue
            seen.add(ref["name"])
            files.append(dict(ref, size=os.path.getsize(src),
                              sha256=_sha(src), src=src))
        manifest = {
            "format": "bellmanboard-backup/1",
            "created_at": datetime.now(timezone.utc).replace(
                microsecond=0).isoformat(),
            "schema_version": version, "hotels": hotels,
            "db": {"sha256": _sha(snap), "size": os.path.getsize(snap)},
            "files": [{k: v for k, v in f.items() if k != "src"}
                      for f in files],
            "missing": missing,
        }
        partial = target + ".partial"
        with tarfile.open(partial, "w") as tar:
            data = json.dumps(manifest, indent=1).encode()
            info = tarfile.TarInfo("manifest.json")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
            tar.add(snap, arcname="db.sqlite")
            for f in files:
                tar.add(f["src"], arcname="files/" + f["name"])
        verify(partial)                       # read it back before keeping
        os.replace(partial, target)
    finally:
        shutil.rmtree(work, ignore_errors=True)
        if os.path.exists(target + ".partial"):
            os.unlink(target + ".partial")
    _rotate(backup_dir, keep)
    return target


def _rotate(backup_dir, keep):
    if keep <= 0:
        return
    for old in list_backups(backup_dir)[:-keep]:
        os.unlink(os.path.join(backup_dir, old))


def list_backups(backup_dir):
    """Backup file names, oldest first."""
    if not os.path.isdir(backup_dir):
        return []
    names = [f for f in os.listdir(backup_dir)
             if f.startswith("bellmanboard-") and
             (f.endswith(SUFFIX) or f.endswith(".db"))]
    return sorted(names, key=lambda f: (
        os.path.getmtime(os.path.join(backup_dir, f)), f))


def _extract_checked(bundle, into):
    """Unpack into `into` and check everything.  Returns the manifest."""
    try:
        tar = tarfile.open(bundle, "r")
    except (tarfile.TarError, OSError) as exc:
        raise BackupError("the backup cannot be read: %s" % exc)
    with tar:
        try:
            members = {m.name: m for m in tar.getmembers()}
        except (tarfile.TarError, OSError, EOFError) as exc:
            raise BackupError("the backup is damaged: %s" % exc)
        if "manifest.json" not in members or "db.sqlite" not in members:
            raise BackupError("the backup has no manifest or no database")
        for name, m in members.items():
            if not m.isfile() or name.startswith("/") or ".." in name:
                raise BackupError("unexpected entry in the backup: %s" % name)
        try:
            manifest = json.loads(tar.extractfile("manifest.json").read())
            db_bytes = tar.extractfile("db.sqlite").read()
        except (tarfile.TarError, OSError, ValueError, EOFError) as exc:
            raise BackupError("the backup is damaged: %s" % exc)
        if _sha(db_bytes) != manifest["db"]["sha256"]:
            raise BackupError("the database in the backup does not match "
                              "its checksum")
        os.makedirs(os.path.join(into, "files"), exist_ok=True)
        with open(os.path.join(into, "db.sqlite"), "wb") as fh:
            fh.write(db_bytes)
        for f in manifest["files"]:
            arc = "files/" + f["name"]
            if arc not in members:
                raise BackupError("file %s is listed but not in the backup"
                                  % f["name"])
            try:
                data = tar.extractfile(arc).read()
            except (tarfile.TarError, OSError, EOFError) as exc:
                raise BackupError("file %s is damaged: %s" % (f["name"], exc))
            if _sha(data) != f["sha256"] or len(data) != f["size"]:
                raise BackupError("file %s does not match its checksum"
                                  % f["name"])
            with open(os.path.join(into, "files", f["name"]), "wb") as fh:
                fh.write(data)
    conn = sqlite3.connect(os.path.join(into, "db.sqlite"))
    try:
        ok = conn.execute("PRAGMA integrity_check").fetchone()[0]
    except sqlite3.DatabaseError as exc:
        ok = str(exc)
    finally:
        conn.close()
    if ok != "ok":
        raise BackupError("the database in the backup failed the integrity "
                          "check: %s" % ok)
    return manifest


def verify(bundle):
    """Full restore check without touching anything live.  Returns a
    summary dict; raises BackupError when the backup is not usable."""
    if bundle.endswith(".db"):
        conn = sqlite3.connect("file:%s?mode=ro" % bundle, uri=True)
        try:
            ok = conn.execute("PRAGMA integrity_check").fetchone()[0]
        except sqlite3.DatabaseError as exc:
            ok = str(exc)
        finally:
            conn.close()
        if ok != "ok":
            raise BackupError("the backup failed the integrity check: %s"
                              % ok)
        return {"files": 0, "missing": [], "hotels": [], "old_format": True}
    work = tempfile.mkdtemp(prefix="bb-verify-")
    try:
        m = _extract_checked(bundle, work)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return {"files": len(m["files"]), "missing": m["missing"],
            "hotels": m["hotels"], "created_at": m["created_at"],
            "old_format": False}


def restore(bundle, db_path, storage_dir):
    """Replace the live database and files with the backup's, after the
    full check.  Stop the service first.  Returns a summary dict."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    parent = os.path.dirname(os.path.abspath(db_path))
    os.makedirs(parent, exist_ok=True)
    work = tempfile.mkdtemp(prefix="bb-restore-", dir=parent)
    try:
        if bundle.endswith(".db"):
            verify(bundle)
            shutil.copy2(bundle, os.path.join(work, "db.sqlite"))
            os.makedirs(os.path.join(work, "files"))
            manifest = {"files": [], "missing": [], "hotels": [],
                        "old_format": True}
        else:
            manifest = _extract_checked(bundle, work)
        # every check passed: now swap, keeping what was there
        kept = {}
        if os.path.exists(db_path):
            kept["db"] = "%s.before-restore-%s" % (db_path, stamp)
            shutil.copy2(db_path, kept["db"])
        for suffix in ("-wal", "-shm"):
            if os.path.exists(db_path + suffix):
                os.unlink(db_path + suffix)
        os.replace(os.path.join(work, "db.sqlite"), db_path)
        if os.path.isdir(storage_dir) and os.listdir(storage_dir):
            kept["files"] = "%s.before-restore-%s" % (
                storage_dir.rstrip("/"), stamp)
            os.replace(storage_dir, kept["files"])
        elif os.path.isdir(storage_dir):
            os.rmdir(storage_dir)
        os.replace(os.path.join(work, "files"), storage_dir)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return {"files": len(manifest["files"]), "missing": manifest["missing"],
            "hotels": manifest["hotels"], "kept": kept,
            "old_format": manifest.get("old_format", False)}


def _files_word(n):
    return "%d file%s" % (n, "" if n == 1 else "s")


def state(info):
    """'complete' or 'incomplete' for a backup that passed the check (a
    damaged one raises BackupError instead)."""
    return "incomplete" if info.get("missing") else "complete"


def state_line(info):
    """One line naming the state, for the verify command, the restore
    result and the operator console."""
    if state(info) == "incomplete":
        return ("Incomplete backup: %s missing. The archive is sound, but "
                "these files were already gone from disk when the copy was "
                "made; restore is allowed and they stay missing."
                % _files_word(len(info["missing"])))
    return ("Complete backup: check passed, all %s present."
            % _files_word(info.get("files", 0)))


def damaged_line(exc):
    return "Damaged backup: %s." % exc


NO_BACKUP = "no backup yet"


def check_latest(backup_dir):
    """For the daily job: (status, detail) of the newest backup, status
    'ok' (complete) or 'incomplete'.  Raises BackupError when damaged."""
    names = list_backups(backup_dir)
    if not names:
        raise BackupError(NO_BACKUP)
    info = verify(os.path.join(backup_dir, names[-1]))
    return state(info) if state(info) == "incomplete" else "ok", \
        "%s: %s" % (names[-1], state_line(info))


def verify_latest(backup_dir):
    return check_latest(backup_dir)[1]


# ------------------------------------------------ one hotel back in time

# rows that stay as they are when one hotel is rolled back: the audit
# trail, errors, mail and outgoing queues (never re-sent or erased)
KEEP_LIVE = {"audit_log", "error_log", "mail_outbox", "pms_outbox",
             "pms_sync_log", "webhook_deliveries", "sso_states",
             "push_subscriptions"}
# sign-in state of the hotel's people: cleared, not brought back
CLEAR_ONLY = {"sessions", "login_challenges", "password_resets",
              "push_outbox"}
BY_ACCOUNT = {"upload_receipts", "saved_views", "account_security",
              "announcement_acks"}


def _cols(conn, schema, table):
    return [r[1] for r in conn.execute("PRAGMA %s.table_info(%s)"
                                       % (schema, table))]


def restore_hotel(bundle, db_path, storage_dir, hotel_id, backup_dir=None):
    """Put ONE hotel back to the state of a backup while every other
    hotel keeps running untouched.  The backup is checked first; a full
    safety backup of the current state is written before anything
    changes; the hotel's rows are replaced inside one transaction that
    is rolled back if any reference would break.  Its people are signed
    out.  The audit log, errors and outgoing queues are kept as they are.
    Returns a summary dict."""
    hotel_id = int(hotel_id)
    work = tempfile.mkdtemp(prefix="bb-hotel-restore-")
    try:
        manifest = _extract_checked(bundle, work)
        snap = os.path.join(work, "db.sqlite")
        bk = sqlite3.connect(snap)
        try:
            row = bk.execute("SELECT name FROM hotels WHERE id=?",
                             (hotel_id,)).fetchone()
        finally:
            bk.close()
        if row is None:
            raise BackupError("this hotel is not in that backup")
        safety = None
        if backup_dir:
            safety = make_backup(db_path, backup_dir, keep=0,
                                 storage_dir=storage_dir)
        conn = sqlite3.connect(db_path, timeout=30, isolation_level=None)
        conn.row_factory = sqlite3.Row
        counts = {}
        try:
            conn.execute("PRAGMA foreign_keys=OFF")
            conn.execute("ATTACH DATABASE ? AS bk", (snap,))
            live_tables = {r[0] for r in conn.execute(
                "SELECT name FROM main.sqlite_master WHERE type='table'")}
            bk_tables = {r[0] for r in conn.execute(
                "SELECT name FROM bk.sqlite_master WHERE type='table'")}
            files_before = _hotel_files(conn, "main", hotel_id)
            conn.execute("BEGIN IMMEDIATE")
            try:
                live_acc = [r[0] for r in conn.execute(
                    "SELECT id FROM main.accounts WHERE hotel_id=?",
                    (hotel_id,))]
                bk_acc = [r[0] for r in conn.execute(
                    "SELECT id FROM bk.accounts WHERE hotel_id=?",
                    (hotel_id,))]

                def ids(lst):
                    return ",".join(str(int(i)) for i in lst) or "NULL"
                for t in sorted(live_tables):
                    if t.startswith("sqlite_") or t in KEEP_LIVE or \
                            t == "hotels":
                        continue
                    cols = _cols(conn, "main", t)
                    if "hotel_id" in cols:
                        where_live = "hotel_id=%d" % hotel_id
                        where_bk = where_live
                    elif t in BY_ACCOUNT or t in CLEAR_ONLY:
                        where_live = "account_id IN (%s)" % ids(live_acc)
                        where_bk = "account_id IN (%s)" % ids(bk_acc)
                    elif t == "report_reads":
                        where_live = ("run_id IN (SELECT id FROM "
                                      "main.report_runs WHERE "
                                      "hotel_id=%d)" % hotel_id)
                        where_bk = where_live.replace("main.", "bk.")
                    elif t == "report_template_roles":
                        where_live = ("template_id IN (SELECT id FROM "
                                      "main.report_templates WHERE "
                                      "hotel_id=%d)" % hotel_id)
                        where_bk = where_live.replace("main.", "bk.")
                    else:
                        continue
                    gone = conn.execute("DELETE FROM main.%s WHERE %s"
                                        % (t, where_live)).rowcount
                    back = 0
                    if t not in CLEAR_ONLY and t in bk_tables:
                        common = [c for c in cols
                                  if c in _cols(conn, "bk", t)]
                        cl = ", ".join('"%s"' % c for c in common)
                        if t == "report_template_roles":
                            where_bk = ("template_id IN (SELECT id FROM "
                                        "bk.report_templates WHERE "
                                        "hotel_id=%d)" % hotel_id)
                        back = conn.execute(
                            "INSERT INTO main.%s (%s) SELECT %s FROM bk.%s "
                            "WHERE %s" % (t, cl, cl, t, where_bk)).rowcount
                    if gone or back:
                        counts[t] = (gone, back)
                common = [c for c in _cols(conn, "main", "hotels")
                          if c in _cols(conn, "bk", "hotels") and
                          c not in ("id", "chain_id")]
                conn.execute(
                    "UPDATE main.hotels SET %s WHERE id=?" % ", ".join(
                        '"%s"=(SELECT "%s" FROM bk.hotels WHERE id=?)'
                        % (c, c) for c in common),
                    tuple([hotel_id] * len(common)) + (hotel_id,))
                broken = conn.execute("PRAGMA main.foreign_key_check"
                                      ).fetchall()
                if broken:
                    raise BackupError(
                        "the hotel's rows would break %d references (first:"
                        " %s); nothing was changed" % (len(broken),
                                                       tuple(broken[0])))
                conn.execute("COMMIT")
            except sqlite3.IntegrityError as exc:
                conn.execute("ROLLBACK")
                raise BackupError("rows of the backup clash with current "
                                  "data (%s); nothing was changed" % exc)
            except BaseException:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise
            files_after = _hotel_files(conn, "main", hotel_id)
            conn.execute("DETACH DATABASE bk")
        finally:
            conn.close()
        os.makedirs(storage_dir, exist_ok=True)
        copied = 0
        for f in manifest["files"]:
            if f.get("hotel_id") == hotel_id and f["name"] in files_after:
                shutil.copy2(os.path.join(work, "files", f["name"]),
                             os.path.join(storage_dir, f["name"]))
                copied += 1
        # the hotel's newer files nothing points to any more
        removed = 0
        for name in files_before - files_after:
            path = os.path.join(storage_dir, name)
            if os.path.isfile(path):
                os.remove(path)
                removed += 1
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return {"hotel": row[0], "tables": counts, "files": copied,
            "files_removed": removed, "safety_backup": safety,
            "missing": [m for m in manifest["missing"]
                        if m.get("hotel_id") == hotel_id]}


def _hotel_files(conn, schema, hotel_id):
    names = set()
    tables = {r[0] for r in conn.execute(
        "SELECT name FROM %s.sqlite_master WHERE type='table'" % schema)}
    for table, col in FILE_TABLES:
        if table in tables:
            names |= {os.path.basename(r[0]) for r in conn.execute(
                "SELECT %s FROM %s.%s WHERE hotel_id=? AND %s<>''"
                % (col, schema, table, col), (hotel_id,))}
    return names
