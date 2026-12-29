"""Find the Hermes Agent sessions of Herdr terminals. This file only reads.

Hermes starts a new session id when it compresses a long conversation, and a subagent has
its own id. All these ids belong to one agent. ~/.hermes/state.db has the links between them.
"""
import ast
import json
import os
import sqlite3
import subprocess
import time
import urllib.parse

# A branch or a reset has a parent session, but it is a different conversation.
SAME_AGENT = """source is not 'tool' and case when json_valid(model_config) then
  json_extract(model_config, '$._branched_from') is null and json_extract(model_config, '$._reset_from') is null
  else 1 end"""

FAMILY = f"""with recursive
up(id) as (select ?1 union
  select s.parent_session_id from up join sessions s on s.id = up.id
  where s.parent_session_id is not null and {SAME_AGENT}),
family(id) as (select id from up union
  select s.id from family join sessions s on s.parent_session_id = family.id where {SAME_AGENT})
select id from family"""


def latest_start(pid, stamp):
    """Give the latest time at which a process can have started. `stamp` is the start that `ps` gives."""
    try:
        with open(f"/proc/{pid}/stat", encoding="utf-8", errors="replace") as file:
            ticks = int(file.read().rpartition(")")[2].split()[19])
        with open("/proc/uptime", encoding="utf-8") as file:
            uptime = float(file.read().split()[0])
        # The process started in this tick. Thus the latest start is the end of the tick.
        return time.time() - uptime + (ticks + 1) / os.sysconf("SC_CLK_TCK")
    except OSError:  # macOS has no /proc, and its `ps` gives full seconds.
        return time.mktime(time.strptime(stamp, "%a %b %d %H:%M:%S %Y")) + 1


def processes(pids):
    """Give the terminal device and the latest start time of each process."""
    command = ["ps", "-o", "pid=,tty=,lstart=", "-p", ",".join(map(str, pids))]
    found = {}
    result = subprocess.run(command, capture_output=True, text=True, timeout=5, env={**os.environ, "LC_ALL": "C"})
    for line in result.stdout.splitlines():
        pid, tty, stamp = line.split(None, 2)
        found[int(pid)] = tty, latest_start(pid, stamp.strip())
    return found


def breadcrumb(home, tty, started):
    """Give the session that Hermes last wrote for a terminal device, or None.

    Hermes writes this file after each start, /new and /resume. A file that is older than
    the process is from an earlier program on a device with the same name.
    """
    try:
        name = "tty-dev-" + tty.replace("/", "-")
        with open(os.path.join(home, "terminal-sessions", name), encoding="utf-8") as file:
            crumb = json.load(file)
        return crumb["session_id"] if crumb["ts"] >= started else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def relaunched(argv):
    """Give the arguments of Hermes when it started itself again through `python3 -c "…; sys.argv = […]; …"`."""
    try:
        for step in ast.parse(argv[argv.index("-c") + 1]).body:
            if isinstance(step, ast.Assign) and ast.unparse(step.targets[0]) == "sys.argv":
                return [str(argument) for argument in ast.literal_eval(step.value)]
    except (ValueError, IndexError, SyntaxError, TypeError):
        pass
    return argv


def resumed(argv):
    """Give the session in the resume option, or None. The text of a prompt is one argument, so it does not match."""
    argv = relaunched(argv)
    for option, value in zip(argv, argv[1:] + [""]):
        if option in ("--resume", "-r"):
            return None if value.startswith("-") else value or None
        if option.startswith("--resume="):
            return option.partition("=")[2] or None
    return None


def family(home, session):
    """Give all the session ids of the agent that has this session."""
    database = os.path.join(home, "state.db")
    try:
        con = sqlite3.connect(f"file:{urllib.parse.quote(database)}?mode=ro", uri=True, timeout=2)
    except sqlite3.Error:
        return [session]
    try:
        return [row[0] for row in con.execute(FAMILY, (session,))]
    except sqlite3.Error:
        return [session]
    finally:
        con.close()


def sessions(terminals):
    """Give {address: [session ids]} for terminals of Hermes. An address is missing when its session is not known.

    Each terminal has its `address`, and the `pid` and the `argv` of the program in it.
    """
    home = os.path.expanduser(os.environ.get("HERMES_HOME") or "~/.hermes")
    running = processes([terminal["pid"] for terminal in terminals]) if terminals else {}
    found = {}
    for terminal in terminals:
        process = running.get(terminal["pid"])
        if not process:
            continue
        # The option keeps its first value after /new. Thus the breadcrumb comes first.
        session = breadcrumb(home, *process) or resumed(terminal["argv"])
        if session:
            found[terminal["address"]] = family(home, session)
    return found
