#!/usr/bin/env python3
"""Record which Herdr agent started a T3 Code thread.

usage: record.py THREAD_ID [--terminal ADDRESS | --agent NAME --session ID]

Without options, the command finds the source in its environment:

  1. The session of an agent, for example HERMES_SESSION_ID.
  2. The Herdr terminal, HC_TERMINAL_ID.

It writes one small file in ~/.local/state/herdr-t3-threads on this machine. Run it on the
machine that has T3 Code. Two commands can run at the same time.

A terminal address such as t7 is not unique: two Herdr sessions can each have a t7. Thus the file
also has the time when the terminal started. The command asks `hc` for it.
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import urllib.parse

RECORDS = "~/.local/state/herdr-t3-threads"  # reader.py reads here.
SESSION_VARIABLES = {"hermes": "HERMES_SESSION_ID"}


def terminal(name):
    """Ask Herdr for the address of a terminal and for the time when it started, in milliseconds."""
    try:
        result = subprocess.run(["hc", "get", name, "--json"], capture_output=True, text=True, timeout=10)
        facts = json.loads(result.stdout)
        return {"terminal": facts["address"], "created": int(facts["created_ms"])}
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as error:
        sys.exit(f"record.py: no answer from `hc get {name}`, so nothing is recorded ({type(error).__name__})")


def source(options, environment):
    """Give the content of the record. A session comes first, because it stays the same in another tab."""
    if options.session:
        return {"agent": options.agent, "session": options.session}
    if options.terminal:
        return terminal(options.terminal)
    for agent, variable in SESSION_VARIABLES.items():
        if environment.get(variable):
            return {"agent": agent, "session": environment[variable]}
    if environment.get("HC_TERMINAL_ID"):
        return terminal(environment["HC_TERMINAL_ID"])
    return None


def path_of(folder, thread_id):
    return os.path.join(folder, urllib.parse.quote(thread_id, safe="") + ".json")


def write(folder, thread_id, record):
    """Write the record in one step. A reader sees the old file or the new file, not a part of a file."""
    os.makedirs(folder, mode=0o700, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=folder, prefix=".")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            json.dump(record, file)
        os.replace(temporary, path_of(folder, thread_id))
    except BaseException:
        os.unlink(temporary)
        raise


def main():
    parser = argparse.ArgumentParser(description="Record which Herdr agent started a T3 Code thread.")
    parser.add_argument("thread", metavar="THREAD_ID", help="the id that `t3 thread start` prints")
    parser.add_argument("--terminal", metavar="ADDRESS", help="a Herdr terminal on this machine, for example t7")
    parser.add_argument("--agent", metavar="NAME", help="the agent that has the session, for example hermes")
    parser.add_argument("--session", metavar="ID", help="the session of the agent")
    options = parser.parse_args()
    thread_id = options.thread.strip()
    if not thread_id or len(thread_id.split()) > 1:
        parser.error("THREAD_ID must be one id")
    if any(value is not None and not value.strip() for value in (options.terminal, options.agent, options.session)):
        parser.error("an option has no value")
    if bool(options.agent) != bool(options.session) or options.terminal and options.session:
        parser.error("use --terminal, or --agent and --session together")
    record = source(options, os.environ)
    if not record:
        parser.error("no agent session and no HC_TERMINAL_ID here; use --terminal, or --agent and --session")
    write(os.path.expanduser(RECORDS), thread_id, record)


if __name__ == "__main__":
    sys.exit(main())
