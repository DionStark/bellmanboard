"""The buttons of the owner's "Server move" page (owner, 13.12): each
runs one step of deploy/RUNBOOK.md in the background and writes what it
did to data/move/status.json and data/move/log.txt, so the page can show
progress and the result in plain words.  One step at a time.

  rehearsal  export the live data (nothing blocked), restore it into a
             scratch folder on this server and compare -- proves the
             export would arrive whole; shows how long it takes
  export     the final export (only in maintenance)
  test-ssh   can this server reach the new one (key, address)?
  copy       deploy/move.sh: copy the export and env.production to the
             new server, import there, compare, start the service, check
             that it answers
"""
import json
import os
import shutil
import subprocess
import threading
import time
from datetime import datetime, timezone

from . import maintenance, migrate

_LOCK = threading.Lock()
_RUNNING = {}
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def move_dir(db_path):
    return os.path.join(os.path.dirname(os.path.abspath(db_path)), "move")


def env_file():
    path = os.environ.get("BB_ENV_FILE") or "/opt/bellmanboard/env.production"
    return path if os.path.isfile(path) else None


def _now():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def status(db_path):
    path = os.path.join(move_dir(db_path), "status.json")
    try:
        with open(path, encoding="utf-8") as fh:
            st = json.load(fh)
    except (OSError, ValueError):
        return None
    try:
        with open(os.path.join(move_dir(db_path), "log.txt"),
                  encoding="utf-8") as fh:
            st["log"] = fh.read()[-6000:]
    except OSError:
        st["log"] = ""
    st["running"] = bool(_RUNNING.get(db_path))
    return st


def target(db_path):
    try:
        with open(os.path.join(move_dir(db_path), "target.json"),
                  encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def save_target(db_path, host, user="bellman", port="22",
                remote_dir="/opt/bellmanboard"):
    host = "".join(ch for ch in host.strip() if ch.isalnum() or ch in ".-:")
    user = "".join(ch for ch in user.strip() if ch.isalnum() or ch in "._-")
    port = str(int(port or 22))
    remote_dir = "/" + "/".join(
        p for p in remote_dir.strip().split("/")
        if p and p not in (".", "..") and all(
            ch.isalnum() or ch in "._-" for ch in p))
    os.makedirs(move_dir(db_path), exist_ok=True)
    with open(os.path.join(move_dir(db_path), "target.json"), "w",
              encoding="utf-8") as fh:
        json.dump({"host": host, "user": user or "bellman", "port": port,
                   "remote_dir": remote_dir}, fh)


def start(kind, db_path, storage_dir):
    """Start a step in the background.  False if one is running."""
    with _LOCK:
        if _RUNNING.get(db_path):
            return False
        _RUNNING[db_path] = kind
    os.makedirs(move_dir(db_path), exist_ok=True)
    _write_status(db_path, {"kind": kind, "state": "running",
                            "started": _now()})
    with open(os.path.join(move_dir(db_path), "log.txt"), "w",
              encoding="utf-8") as fh:
        fh.write("%s  %s started\n" % (_now(), kind))
    thread = threading.Thread(target=_run, args=(kind, db_path, storage_dir),
                              name="bb-move-" + kind, daemon=True)
    thread.start()
    return True


def _write_status(db_path, st):
    path = os.path.join(move_dir(db_path), "status.json")
    with open(path + ".partial", "w", encoding="utf-8") as fh:
        json.dump(st, fh)
    os.replace(path + ".partial", path)


def _log(db_path, line):
    with open(os.path.join(move_dir(db_path), "log.txt"), "a",
              encoding="utf-8") as fh:
        fh.write("%s  %s\n" % (_now(), line))


def _run(kind, db_path, storage_dir):
    t0 = time.monotonic()
    st = {"kind": kind, "started": _now()}
    try:
        lines, extra = {"rehearsal": _rehearsal, "export": _export,
                        "test-ssh": _test_ssh,
                        "copy": _copy}[kind](db_path, storage_dir)
        st.update(extra)
        st["lines"] = lines
        st["state"] = "ok" if migrate.passed(lines) else "fail"
    except Exception as exc:                          # noqa: BLE001
        st["state"] = "fail"
        st["lines"] = [("fail", str(exc))]
        _log(db_path, "stopped: %s" % exc)
    st["finished"] = _now()
    st["seconds"] = round(time.monotonic() - t0, 1)
    _write_status(db_path, st)
    _log(db_path, "%s finished: %s in %.0f s" % (kind, st["state"],
                                                  st["seconds"]))
    with _LOCK:
        _RUNNING.pop(db_path, None)


def _size(path):
    total = 0
    for root, _d, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total


def _rehearsal(db_path, storage_dir):
    out = os.path.join(move_dir(db_path), "rehearsal")
    shutil.rmtree(out, ignore_errors=True)
    _log(db_path, "export (people keep working)")
    t0 = time.monotonic()
    _path, info = migrate.export(db_path, storage_dir, out, env_file(),
                                 rehearsal=True)
    t_export = time.monotonic() - t0
    scratch = os.path.join(out, "scratch")
    _log(db_path, "restore into a scratch folder and compare")
    t0 = time.monotonic()
    _summary, lines = migrate.import_(
        out, os.path.join(scratch, "bellmanboard.db"),
        os.path.join(scratch, "uploads"), env_file())
    t_import = time.monotonic() - t0
    size = os.path.getsize(os.path.join(out, info["bundle"]))
    shutil.rmtree(scratch, ignore_errors=True)
    if not env_file():
        lines.append(("warn", "env.production not found on this server -- "
                      "settings were not compared"))
    for lvl, text in lines:
        _log(db_path, "%s %s" % (lvl.upper(), text))
    return lines, {"size": size, "export_s": round(t_export, 1),
                   "import_s": round(t_import, 1)}


def _export(db_path, storage_dir):
    if not maintenance.is_on(db_path):
        return [("fail", "Maintenance is off: turn it on first, so nothing "
                 "changes after the export.")], {}
    out = os.path.join(move_dir(db_path), "final")
    shutil.rmtree(out, ignore_errors=True)
    _log(db_path, "final export")
    _path, info = migrate.export(db_path, storage_dir, out, env_file())
    tables = info["database"]["tables"]
    line = "Exported %d tables, %d rows, %d photos and reports" % (
        len(tables), sum(t["rows"] for t in tables.values()),
        len(info["files"]))
    _log(db_path, line)
    lines = [("ok", line)]
    if not env_file():
        lines.append(("warn", "env.production not found: copy it to the "
                      "new server by hand"))
    return lines, {"size": os.path.getsize(os.path.join(out,
                                                        info["bundle"]))}


def _ssh_base(t):
    return ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10",
            "-o", "StrictHostKeyChecking=accept-new", "-p", t["port"],
            "%s@%s" % (t["user"], t["host"])]


def _test_ssh(db_path, storage_dir):
    t = target(db_path)
    if not t.get("host"):
        return [("fail", "Enter the new server's address first.")], {}
    r = subprocess.run(_ssh_base(t) + [
        "test -d %s && echo READY || echo NODIR" % t["remote_dir"]],
        capture_output=True, text=True, timeout=30)
    _log(db_path, (r.stdout + r.stderr).strip()[-500:])
    if r.returncode != 0:
        return [("fail", "No SSH access to %s@%s (add this server's key on "
                 "the new server -- see the guide)" % (t["user"],
                                                      t["host"]))], {}
    if "NODIR" in r.stdout:
        return [("fail", "Connected, but %s does not exist on the new "
                 "server: install the app there first" % t["remote_dir"])], {}
    return [("ok", "The new server answers and is ready")], {}


def _copy(db_path, storage_dir):
    t = target(db_path)
    final = os.path.join(move_dir(db_path), "final")
    if not os.path.isfile(os.path.join(final, "migration.json")):
        return [("fail", "Make the final export first.")], {}
    script = os.path.join(HERE, "deploy", "move.sh")
    cmd = ["bash", script, "--host", t.get("host", ""), "--user",
           t.get("user", "bellman"), "--port", t.get("port", "22"),
           "--remote", t.get("remote_dir", "/opt/bellmanboard"),
           "--from", final]
    if env_file():
        cmd += ["--env", env_file()]
    _log(db_path, "running deploy/move.sh")
    with open(os.path.join(move_dir(db_path), "log.txt"), "a",
              encoding="utf-8") as log:
        r = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT,
                           timeout=6 * 3600)
    if r.returncode == 0:
        return [("ok", "Copied, imported and proven identical on the new "
                 "server; it is running and answers. Now switch the "
                 "address (DNS).")], {}
    return [("fail", "move.sh stopped (code %d) -- see the log; the old "
             "server is untouched" % r.returncode)], {}
