"""Make a service of systemd for sidebar.py. systemd starts it after each login, and again after each end.

It is a service of the person and not of the computer. Thus it needs no other user, and it is one file.
"""
import json
import os
import shutil
import subprocess
import sys

NAME = "herdr-t3-threads.service"
# What the environment of `setup` can have, and what a service does not have by itself.
KEPT = ("HC_SESSION", "HC_TERMINAL_SOCKET", "HERMES_HOME", "CLAUDE_CONFIG_DIR", "PI_CODING_AGENT_DIR", "XDG_STATE_HOME")


def socket_of_core():
    """Give the socket of herdr-core. Each terminal of Herdr has its path. In another place, it is where `hc` looks for it."""
    folder = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    return os.environ.get("HC_TERMINAL_SOCKET") or f"{folder}/herdr-core/{os.environ.get('HC_SESSION') or 'default'}.sock"


def unit_path():
    return os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "systemd", "user", NAME)


def quoted(text):
    """Give a text as one word of a unit file. systemd knows the escapes of JSON, and gives `%` its own meaning."""
    return json.dumps(text, ensure_ascii=False).replace("%", "%%")


def unit(command, environment):
    """Give the text of the unit file."""
    # systemd takes no quote and no backslash in the path of a program, but the path of Python can have them.
    words = [quoted(word).replace("$", "$$") for word in ("-c", 'exec "$@"', "sh", *command)]
    lines = [f"Environment={quoted(f'{name}={environment[name]}')}\n" for name in KEPT if environment.get(name)]
    return f"""[Unit]
Description=T3 Code threads in the sidebar of Herdr

[Service]
ExecStart=/bin/sh {' '.join(words)}
{''.join(lines)}Restart=always
RestartSec=5

[Install]
WantedBy=default.target
"""


def use_environment():
    """If there is a service, take the environment that it has."""
    try:
        with open(unit_path(), encoding="utf-8") as file:
            values = [line.partition("=")[2] for line in file if line.startswith("Environment=")]
    except FileNotFoundError:
        return
    for name in KEPT:
        os.environ.pop(name, None)
    os.environ.update(json.loads(value.replace("%%", "%")).split("=", 1) for value in values)


def systemctl(*words):
    result = subprocess.run(["systemctl", "--user", *words], capture_output=True, text=True)
    if result.returncode:
        sys.exit(f"`systemctl --user {' '.join(words)}` failed: {result.stderr.strip()}")


def write(path, text):
    with open(path, "w", encoding="utf-8") as file:
        file.write(text)


def setup(command):
    """Write the unit file, and start the service. A second time, this replaces the file and the program."""
    if not shutil.which("systemctl"):
        sys.exit("This computer has no systemd, so nothing can start the program for you. Use `run` in place of `setup`,"
                 " and leave that terminal open.")
    systemctl("list-units", NAME)  # Without a systemd that answers, this is an error, and there is no file to remove.
    path = unit_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    try:
        with open(path, encoding="utf-8") as file:
            old = file.read()
    except FileNotFoundError:
        old = None
    write(path, unit(command, os.environ))
    try:
        systemctl("daemon-reload")
        systemctl("enable", NAME)
    except SystemExit:
        # systemd can look in another folder, for example because only this shell has XDG_CONFIG_HOME.
        # An earlier service continues, and `remove` needs its file.
        if old is None:
            os.unlink(path)
        else:
            write(path, old)
        raise
    print(f"Wrote {path}")
    systemctl("restart", NAME)


def remove():
    """Stop the service, and remove its file. The rows end with the program."""
    path = unit_path()
    if not os.path.exists(path):
        sys.exit(f"There is no {path}, so there is nothing to remove.")
    systemctl("disable", "--now", NAME)
    os.unlink(path)
    systemctl("daemon-reload")
    print(f"The program stopped. Removed {path}")
