"""Find the Hermes Agent sessions of Herdr terminals, and the commands in them. This file only reads.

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

import logs
import reader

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


def folder():
    return os.path.expanduser(os.environ.get("HERMES_HOME") or "~/.hermes")


def latest_start(pid, stamp):
    """Give the latest time at which a process can have started. `stamp` is the start that `ps` gives."""
    try:
        return reader.process_in_proc(pid)[1]
    except OSError:
        return reader.start_in_ps(stamp)


def processes(pids):
    """Give the terminal device and the latest start time of each process."""
    command = ["ps", "-o", "pid=,tty=,lstart=", "-p", ",".join(map(str, pids))]
    found = {}
    result = subprocess.run(command, capture_output=True, text=True, timeout=5, env={**os.environ, "LC_ALL": "C"})
    for line in result.stdout.splitlines():
        pid, tty, stamp = line.split(None, 2)
        found[int(pid)] = tty, latest_start(pid, stamp)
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


def connect(home):
    return sqlite3.connect(f"file:{urllib.parse.quote(os.path.join(home, 'state.db'))}?mode=ro", uri=True, timeout=2)


def family(home, session):
    """Give all the session ids of the agent that has this session."""
    try:
        con = connect(home)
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
    home = folder()
    running = processes([terminal["pid"] for terminal in terminals]) if terminals else {}
    commands = logs.resume_commands() if terminals else {}
    found = {}
    for terminal in terminals:
        process = running.get(terminal["pid"])
        if not process:
            continue
        # The option keeps its first value after /new, and the breadcrumb keeps its value after /branch.
        session = resumed(commands.get(terminal["pid"]) or []) or breadcrumb(home, *process) or resumed(terminal["argv"])
        if session:
            found[terminal["address"]] = family(home, session)
    return found


# A branch has a copy of the older calls. They are older than its start.
CALLS = """select m.id, m.tool_calls, m.timestamp from messages m join sessions s on s.id = m.session_id
where m.session_id = ? and m.id > ? and m.role = 'assistant' and m.tool_calls like '%thread start%'
  and m.timestamp >= s.started_at order by m.id"""
RESULT = """select content, timestamp from messages
where session_id = ? and id > ? and role = 'tool' and tool_call_id = ? order by id limit 1"""


def calls(sessions, memory, until):
    """Give each new complete call of these sessions, as (session, command, begin, end, output)."""
    if not sessions:
        return
    con = connect(folder())
    try:
        for session in sessions:
            if time.monotonic() > until:
                return
            state = memory.setdefault(session, {"last": 0, "open": {}})
            newest = con.execute("select max(id) from messages where session_id = ?", (session,)).fetchone()[0] or 0
            if newest == state["last"]:
                continue
            for row, text, begin in con.execute(CALLS, (session, state["last"])).fetchall():
                for name, command in commands_of(text):
                    state["open"][name] = row, command, begin
            state["last"] = newest
            for name, (row, command, begin) in list(state["open"].items()):
                result = con.execute(RESULT, (session, row, name)).fetchone()
                if result:
                    del state["open"][name]
                    output = output_of(result[0])
                    if output is not None:
                        yield session, command, begin, result[1], output
    finally:
        con.close()


def commands_of(text):
    """Give (id, command) for each command in the tool calls of a message. An unknown form gives nothing."""
    try:
        return [(call["id"], command) for call in json.loads(text) if call["function"]["name"] == "terminal"
                and isinstance(command := json.loads(call["function"]["arguments"])["command"], str)]
    except (ValueError, KeyError, TypeError):
        return []


def output_of(text):
    """Give what a command printed, or None."""
    try:
        output = json.loads(text)["output"]
        return output if isinstance(output, str) else None
    except (ValueError, KeyError, TypeError):
        return None
