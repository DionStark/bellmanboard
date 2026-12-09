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
    ("report_runs", "stored_name"),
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
                    "SELECT id, hotel_id, %s AS name FROM %s WHERE %s<>''"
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


def verify_latest(backup_dir):
    """For the daily job: check the newest backup can be restored."""
    names = list_backups(backup_dir)
    if not names:
        raise BackupError("no backup yet")
    info = verify(os.path.join(backup_dir, names[-1]))
    return "%s: OK, %d files%s" % (
        names[-1], info["files"],
        (", %d already missing at backup time" % len(info["missing"]))
        if info["missing"] else "")
