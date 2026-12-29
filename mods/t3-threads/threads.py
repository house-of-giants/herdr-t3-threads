"""Give the active T3 Code threads, each with the Herdr agent that started it. This file only reads.

The panel and the sidebar use this file. Thus they have one rule for the status of a thread and one
rule for its agent. The file does not guess from a title, a folder or a time.

usage: python3 threads.py '{"data": "~/.t3", "terminals": []}'

`data` is the T3 Code data directory. Without it, the program uses the T3CODE_HOME variable, or ~/.t3.
Each terminal is a live Herdr terminal on this machine:

  address  for example t7
  agent    the name of the agent in the terminal, for example hermes, or null
  pid      the process number of the program in the foreground, or null
  argv     the arguments of that program
  created  the start of the terminal, in milliseconds
  parent   the terminal that started it, or null
  listed   true if Herdr has it in its list of agents

The output is one JSON line, the document of reader.py. Each thread also has `agent`, an address or null.
Exit 0: the line is complete. Exit 1: a read failed, and stderr has the reason.
"""
import json
import os
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone

import hermes
import reader

ERRORS = (OSError, ValueError, sqlite3.Error, subprocess.SubprocessError)  # What a failed read raises.

# Agents that have more than one session in the same terminal over time. The key is the name that the
# agent reports to Herdr. To support another agent, add a file with a function `sessions`, and a line here.
AGENTS = {"hermes": hermes.sessions}


def terminal_of(record, terminals, sessions):
    """Give the terminal that a record names, or None when it is not certain."""
    if record["session"]:
        owners = [address for address, ids in sessions.get(record["agent"], {}).items() if record["session"] in ids]
        return owners[0] if len(owners) == 1 else None  # The same session in two terminals has no clear owner.
    terminal = terminals.get(record["terminal"])
    # A terminal with another start is a different terminal with the same address, for example in another Herdr session.
    return terminal["address"] if terminal and terminal["created"] == record["created"] else None


def agent_of(record, terminals, sessions):
    """Give the agent that Herdr lists for a record. A helper belongs to the agent that started it."""
    address = terminal_of(record, terminals, sessions) if record else None
    seen = set()
    while address in terminals and address not in seen:
        if terminals[address]["listed"]:
            return address
        seen.add(address)
        address = terminals[address]["parent"]
    return None


def read(data, terminals):
    """Give the document of reader.py, with an `agent` in each thread."""
    data = os.path.expanduser(data or os.environ.get("T3CODE_HOME") or "~/.t3")
    document = reader.document(data, os.path.expanduser(reader.RECORDS), datetime.now(timezone.utc))
    threads = document.get("threads", [])
    named = {thread["record"]["agent"] for thread in threads if thread["record"] and thread["record"]["session"]}
    sessions = {agent: find([each for each in terminals if each["agent"] == agent and each["pid"]])
                for agent, find in AGENTS.items() if agent in named}
    known = {terminal["address"]: terminal for terminal in terminals}
    for thread in threads:
        thread["agent"] = agent_of(thread.pop("record"), known, sessions)
    return document


def main(argument):
    options = json.loads(argument)
    try:
        print(json.dumps(read(options.get("data"), options.get("terminals") or [])))
    except ERRORS as error:
        print(f"{type(error).__name__}: {reader.clean(str(error))}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "{}"))
