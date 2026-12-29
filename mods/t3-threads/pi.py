"""Find the Pi sessions of Herdr terminals, and the commands in their logs. This file only reads."""
import glob
import os

import logs
import reader

VARIABLE = b"PI_SESSION_ID="
waiting = set()  # The processes of Pi whose session is not known from Herdr.
seen = {}  # The session of each such process: {pid: (start, session)}.


def session_in(pid):
    """Give the session in the environment of a process, or None."""
    try:
        with open(f"{reader.PROC}/{pid}/environ", "rb") as file:
            values = [each for each in file.read().split(b"\0") if each.startswith(VARIABLE)]
    except OSError:
        return None
    session = values[0][len(VARIABLE):].decode("utf-8", "replace") if values else ""
    return session if logs.SESSION.fullmatch(session) else None


def look():
    """Look at the commands that Pi runs now. Tell if there is a Pi to look at.

    Pi gives its session to each command in the environment. An older herdr-core does not know the session,
    and nothing else tells it. Linux only.
    """
    for pid in list(waiting):
        start = logs.start_of(pid)
        if start is None:
            waiting.discard(pid)
            continue
        given = session_in(pid)  # A Pi that another Pi started has the session of that other Pi here.
        for session in map(session_in, logs.children_of(pid)):
            if session and session != given:
                seen[pid] = start, session
    return bool(waiting)


def sessions(terminals):
    """Give {address: [session ids]} for terminals of Pi. An address is missing when its session is not known."""
    commands = logs.resume_commands() if terminals else {}
    pids = {terminal["pid"] for terminal in terminals}
    waiting.intersection_update(pids - set(commands))
    waiting.update(pids - set(commands))
    look()
    found = {}
    for terminal in terminals:
        pid = terminal["pid"]
        start, session = seen.get(pid, (None, None))
        if pid in commands:
            session = logs.option(commands[pid], "--session")
        elif start != logs.start_of(pid):
            session = None  # Another program had this number.
        if session:
            found[terminal["address"]] = [session]
    return found


def events(row):
    message = row["message"]
    if message["role"] == "assistant":
        for block in message["content"]:
            if block["type"] == "toolCall" and block["name"] == "bash":
                yield "call", block["id"], block["arguments"]["command"], logs.seconds(row["timestamp"])
    elif message["role"] == "toolResult":
        yield "result", message["toolCallId"], logs.text_of(message["content"]), logs.seconds(row["timestamp"])


def calls(sessions, memory, until):
    """Give each new complete call of these sessions, as (session, command, begin, end, output)."""
    home = os.path.expanduser(os.environ.get("PI_CODING_AGENT_DIR") or "~/.pi/agent")
    for session in sessions:
        path = memory.get(session) or next(glob.iglob(
            os.path.join(glob.escape(home), "sessions", "*", f"*_{glob.escape(session)}.jsonl")), None)
        if not path:
            continue
        if session not in memory:
            with open(path, "rb") as file:
                memory[path, "start"] = logs.first_time(file.readline())
            memory[session] = path
        for command, begin, end, output in logs.calls(path, memory, events, until):
            # A fork has a copy of the older calls. They are older than its first line.
            if begin >= memory[path, "start"]:
                yield session, command, begin, end, output
