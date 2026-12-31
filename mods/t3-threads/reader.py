"""Read the active threads of T3 Code. This file only reads. It must work with Python 3.9, the version of macOS.

`document` gives an object with a `state`:

  ok           `threads` is complete.
  not_found    There is no T3 Code database in the data directory.
  unsupported  The database does not have the tables that this file knows.

Another error means that the read failed. ERRORS in threads.py has the kinds.
"""
import json
import os
import re
import sqlite3
import subprocess
import time
import unicodedata
import urllib.parse
from datetime import datetime, timezone

RECORDS = "~/.local/state/herdr-t3-threads"  # record.py writes here.
FOUND = "found"  # finder.py writes in this folder of RECORDS.
PROC = "/proc"  # Linux only.

ACTIVE = ("queued", "preparing", "starting", "running", "waiting")
STOPPED = ("interrupted", "cancelled", "rolled_back")
ENDED = "('completed', 'failed', 'cancelled', 'interrupted', 'rolled_back')"
LEAVES_AFTER_VISIT = ("failed", "done", "stopped")

THREADS = "orchestration_v2_projection_threads"
RUNS = "orchestration_v2_projection_runs"
ITEMS = "orchestration_v2_projection_turn_items"
SUBAGENTS = "orchestration_v2_projection_subagents"

NEEDS = {
    THREADS: {"thread_id", "project_id", "title", "created_at", "archived_at", "deleted_at", "payload_json"},
    RUNS: {"thread_id", "ordinal", "status", "requested_at", "completed_at", "payload_json"},
    ITEMS: {"turn_item_id", "thread_id", "type", "status", "payload_json"},
    SUBAGENTS: {"thread_id", "status"},
    "projection_projects": {"project_id", "title"},
}


class Unsupported(Exception):
    """The database does not have the form that this program knows."""


def indexed(path):
    """Give a payload field in the form that the T3 index has. SQLite does not use the index for another form."""
    return f"case when json_valid(t.payload_json) then json_extract(t.payload_json, '$.{path}') end"


# These tables can hold gigabytes. "indexed by" makes a missing index an error, not a full scan.
LIVE = f"{THREADS} t indexed by {THREADS}_active_shell_idx"
IS_LIVE = "t.deleted_at is null and t.archived_at is null"

# T3 keeps a row for a queued message that the user removed before it started. That row is not a run.
NEWEST_RUN = f"""select rowid from {RUNS} indexed by {RUNS}_thread_ordinal_idx where thread_id = t.thread_id
  order by status = 'cancelled' and json_extract(payload_json, '$.startedAt') is null, ordinal desc limit 1"""

# T3 removes `watch` from a pull request when the watch ends.
WATCHES = """exists (select 1 from json_each(t.payload_json, '$.pullRequests')
  where json_type(value, '$.watch') = 'object' and json_extract(value, '$.source') is not 'stack-dismissed')"""

ROWS = f"""select t.thread_id, t.title, p.title, r.status, coalesce(r.completed_at, r.requested_at),
  json_extract(t.payload_json, '$.lastVisitedAt'), {indexed('snoozedUntil')},
  json_extract(t.payload_json, '$.snoozedAt'), {WATCHES}, json_type(t.payload_json, '$.lineage'), t.created_at
from {LIVE}
left join projection_projects p on p.project_id = t.project_id
left join {RUNS} r on r.rowid = ({NEWEST_RUN})
where {IS_LIVE} and {indexed('settledOverride')} is not 'settled'
  and {indexed('lineage.relationshipToParent')} is not 'subagent' and {indexed('lineage.sideChat')} is not 1
  and json_extract(t.payload_json, '$.lineage.workflowStep') is not 1
  and json_type(t.payload_json, '$.delegatedFrom') is not 'object'
  and json_extract(t.payload_json, '$.handoff.state') is not 'departed'
order by coalesce(r.requested_at, t.created_at) desc, t.thread_id"""

# A question can stay open after its run ends. Thus the status of the run is not important here.
REQUESTS = f"""select t.thread_id, i.type, json_extract(i.payload_json, '$.startedAt'), i.turn_item_id
from {LIVE} cross join {ITEMS} i indexed by {ITEMS}_thread_type_idx
  on i.thread_id = t.thread_id and i.type in ('user_input_request', 'approval_request', 'secret_request')
where {IS_LIVE} and i.status not in {ENDED}"""

OPEN_SUBAGENTS = f"""select distinct thread_id from {SUBAGENTS}
  indexed by {SUBAGENTS}_settled_idx where status not in {ENDED}"""

ACTIVE_RUNS = f"""select distinct thread_id from {RUNS}
  indexed by {RUNS}_recovery_idx where status in {ACTIVE}"""

PARENT = f"""select json_extract(payload_json, '$.lineage.parentThreadId') from {THREADS}
where thread_id = ? and (json_extract(payload_json, '$.lineage.relationshipToParent') is 'subagent'
  or json_extract(payload_json, '$.lineage.sideChat') is 1
  or json_extract(payload_json, '$.lineage.workflowStep') is 1)"""


def check_schema(con):
    for table, needed in NEEDS.items():
        missing = needed - {row[1] for row in con.execute(f"pragma table_info({table})")}
        if missing:
            raise Unsupported(f"{table} has no {', '.join(sorted(missing))}")


def top_level(con, thread_id):
    """Give the thread that has a row for this thread. A fork has a parent and also its own row."""
    seen = set()
    while thread_id not in seen:
        seen.add(thread_id)
        row = con.execute(PARENT, (thread_id,)).fetchone()
        if not row or not row[0]:
            break
        thread_id = row[0]
    return thread_id


def connect(database, timeout=2):
    """Open a database to read it.

    T3 Code removes the -wal file when it stops, and so does Hermes Agent. The SQLite of macOS cannot open the database without that file in
    read-only mode. But no program has the database open then, so it is safe to read it as a file that does not change.
    """
    def opened(mode):
        con = sqlite3.connect(f"file:{urllib.parse.quote(database)}?{mode}", uri=True, isolation_level=None, timeout=timeout)
        try:
            con.execute("pragma schema_version").fetchone()  # SQLite opens the file at the first command.
        except sqlite3.Error:
            con.close()
            raise
        return con

    try:
        return opened("mode=ro")
    except sqlite3.OperationalError as error:
        if "unable to open" not in str(error) or os.path.exists(database + "-wal"):
            raise
        return opened("mode=ro&immutable=1")


def created_of(data, ids):
    """Give {thread id: time of its creation} for these threads, also for those that the list does not have."""
    con = connect(os.path.join(data, "userdata", "statev2.sqlite"))
    try:
        rows = (con.execute(f"select thread_id, created_at from {THREADS} where thread_id = ?", (each,)).fetchone() for each in ids)
        return dict(row for row in rows if row)
    finally:
        con.close()


def read(database):
    """Read all the rows in one short transaction."""
    con = connect(database)
    try:
        con.execute("begin")
        check_schema(con)
        rows = con.execute(ROWS).fetchall()
        requests = {}
        for thread_id, *request in con.execute(REQUESTS).fetchall():
            requests.setdefault(top_level(con, thread_id), []).append(request)
        parents = {top_level(con, row[0]) for row in con.execute(OPEN_SUBAGENTS).fetchall()}
        for (thread_id,) in con.execute(ACTIVE_RUNS).fetchall():
            top = top_level(con, thread_id)
            if top != thread_id:
                parents.add(top)
        return rows, requests, parents
    except sqlite3.OperationalError as error:
        if any(text in str(error) for text in ("no such", "malformed JSON", "no query solution")):
            raise Unsupported(str(error)) from error
        raise
    finally:
        con.close()


def status_of(run_status, has_request, is_waiting):
    """Give the status of a thread. The first match wins."""
    if has_request:
        return "needs_you"
    if run_status in ACTIVE:
        return "working"
    if run_status == "completed":
        return "waiting" if is_waiting else "done"
    if run_status == "failed":
        return "failed"
    return "stopped" if run_status in STOPPED else "unknown"


def time_of(stamp):
    """Read a T3 time. Python 3.9 does not know the letter Z."""
    try:
        moment = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def is_after(stamp, other):
    """Tell if a time is after another time. An unknown time does not hide a thread."""
    moment, limit = time_of(stamp), time_of(other)
    return moment is None or limit is None or moment > limit


def is_snoozed(until, since, requests, run_status, ended, now):
    """Apply the T3 rule. An approval, a new question or a new failure wakes a snoozed thread."""
    end = time_of(until)
    if not end or end <= now:
        return False
    if any(kind != "user_input_request" or is_after(asked, since) for kind, asked, _ in requests):
        return False
    return not (run_status == "failed" and is_after(ended, since))


def is_seen(ended, visited):
    """Tell if the person opened the thread in T3 after its run ended."""
    end, visit = time_of(ended), time_of(visited)
    return bool(end and visit and visit >= end)


# A terminal control sequence: ESC with "[", ESC with a text that has its own end, or ESC with one sign.
SEQUENCE = re.compile(r"(?:\x1b\[|\x9b)[0-?]*[ -/]*[@-~]?|(?:\x1b[P\]X^_]|[\x90\x98\x9d-\x9f]).*?(?:\x07|\x1b\\|\x9c|$)"
                      r"|\x1b[ -/]*[0-~]?", re.DOTALL)


# Control signs, signs that change the direction of the text, and broken halves of a sign.
HIDDEN = ("Cc", "Cf", "Cs")
JOINERS = "\u200c\u200d"  # The letters of some languages need these two.


def clean(text):
    """Make one safe line of a text that another program wrote. A terminal and a tooltip can show the line."""
    text = "".join(" " if sign.isspace() else sign for sign in SEQUENCE.sub("", text))
    return " ".join("".join(sign for sign in text if sign in JOINERS or unicodedata.category(sign) not in HIDDEN).split())


def record_of(folder, thread_id):
    """Give the record of the agent that started the thread, or None."""
    path = os.path.join(folder, urllib.parse.quote(thread_id, safe="") + ".json")
    try:
        with open(path, encoding="utf-8") as file:
            record = json.load(file)
    except (OSError, ValueError, RecursionError):
        return None
    if not isinstance(record, dict):
        return None
    kinds = {"terminal": str, "created": int, "agent": str, "session": str}
    return {key: record.get(key) if isinstance(record.get(key), kind) else None for key, kind in kinds.items()}


def load(path):
    """Read a small T3 state file. Give None when it is missing. A damaged file is an error of the read."""
    try:
        with open(path, encoding="utf-8") as file:
            value = json.load(file)
    except FileNotFoundError:
        return None
    except ValueError as error:
        raise ValueError(f"{os.path.basename(path)} is damaged") from error
    if not isinstance(value, dict):
        raise ValueError(f"{os.path.basename(path)} is damaged")
    return value


def text_in(state, key):
    """Give a text from a T3 state file, or None."""
    return clean(state[key]) if isinstance(state.get(key), str) else None


def process_in_proc(pid):
    """Give the state of a process and its latest start, from /proc. macOS has no /proc, and that is an OSError."""
    with open(f"{PROC}/{pid}/stat", encoding="utf-8", errors="replace") as file:
        fields = file.read().rpartition(")")[2].split()
    with open(f"{PROC}/uptime", encoding="utf-8") as file:
        uptime = float(file.read().split()[0])
    # The process started in this tick. Thus the latest start is the end of the tick.
    return fields[0], time.time() - uptime + (int(fields[19]) + 1) / os.sysconf("SC_CLK_TCK")


def start_in_ps(stamp):
    """Read the start that `ps -o lstart` gives. It has full seconds, so the latest start is one second later."""
    return time.mktime(time.strptime(stamp.strip(), "%a %b %d %H:%M:%S %Y")) + 1


def ask(*command):
    """Run a program of the system, and give its output."""
    # With `C`, lsof changes each letter that is not ASCII in a path.
    env = {**os.environ, "LC_ALL": "C.UTF-8", "PATH": os.environ.get("PATH", "") + ":/usr/bin:/bin:/usr/sbin"}
    return subprocess.run(command, capture_output=True, encoding="utf-8", errors="replace", timeout=5, env=env).stdout


def process_of(pid):
    """Give the state of a process and its latest start, or None if there is no such process."""
    try:
        return process_in_proc(pid)
    except OSError:
        state, _, stamp = ask("ps", "-o", "stat=", "-o", "lstart=", "-p", str(pid)).strip().partition(" ")
        return (state, start_in_ps(stamp)) if stamp else None


def has_open(pid, path):
    """Tell if a process has a file open. Without an answer from the system, it is no."""
    try:
        if os.path.exists(PROC):
            with os.scandir(f"{PROC}/{pid}/fd") as entries:
                return any(os.path.realpath(entry.path) == os.path.realpath(path) for entry in entries)
        return f"p{pid}" in ask("lsof", "-a", "-p", str(pid), "-Fp", path).split()
    except OSError:
        return False


def is_running(server, database):
    """Tell if the T3 server runs."""
    if server is None:
        return False  # T3 removes the file when it stops.
    pid = server.get("pid")
    if type(pid) is not int or pid <= 0:
        raise Unsupported("server-runtime.json has no pid")
    try:
        os.kill(pid, 0)  # Signal 0 only asks if the process is there.
    except (ProcessLookupError, OverflowError):
        return False
    except OSError:
        pass
    process = process_of(pid)
    if not process or process[0][0] in "ZX":
        return False  # It ended. Z means that its parent did not collect it yet.
    # After a crash or a restart of the computer, the file stays, and another program can get the number.
    # That program started after T3 wrote the file. If the times do not show that this is T3, for example
    # because the clock jumped, only a process that has the database open is T3.
    written = time_of(server.get("startedAt"))
    return bool(written and process[1] < written.timestamp()) or has_open(pid, database)


def document(data, records, now):
    state = os.path.join(data, "userdata")
    database = os.path.join(state, "statev2.sqlite")
    try:
        os.stat(database)  # An error other than a missing file goes to the caller.
    except FileNotFoundError:
        if os.path.exists(os.path.join(state, "state.sqlite")):
            return {"state": "unsupported", "reason": "This T3 Code version has only the old database, state.sqlite."}
        home = os.path.expanduser("~")
        return {"state": "not_found", "data": "~" + data[len(home):] if data.startswith(home + os.sep) else data}
    server = load(os.path.join(state, "server-runtime.json"))
    known = server or {}
    try:
        with open(os.path.join(state, "environment-id"), encoding="utf-8") as file:
            environment = file.read().strip()
        running = is_running(server, database)
        rows, requests, parents = read(database)
        if any(row[9] != "object" for row in rows):
            raise Unsupported("a thread has no lineage")
    except Unsupported as error:
        return {"state": "unsupported", "reason": clean(str(error)), "version": text_in(known, "serverVersion")}
    threads = []
    for thread_id, title, project, run_status, ended, visited, until, since, watches, _, created in rows:
        asked = requests.get(thread_id, [])
        status = status_of(run_status, asked, watches or thread_id in parents)
        if is_snoozed(until, since, asked, run_status, ended, now):
            continue
        if status in LEAVES_AFTER_VISIT and is_seen(ended, visited):
            continue
        times = [each for _, each, _ in asked if time_of(each)]
        threads.append({"id": thread_id, "title": clean(title) or "Untitled", "project": clean(project or "") or None,
                        "status": status, "since": min(times, key=time_of) if times else ended or created,  # Without a run, the start is the last change.
                        "asked": sorted(each for _, _, each in asked),
                        "created": created, "record": record_of(records, thread_id),
                        "found": record_of(os.path.join(records, FOUND), thread_id)})
    return {"state": "ok", "environment": environment, "origin": text_in(known, "origin"),
            "app": os.path.exists(os.path.join(state, "desktop-host-scope")),
            "running": running, "threads": threads}
