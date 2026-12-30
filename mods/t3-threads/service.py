"""Make a service of systemd for sidebar.py. systemd starts it after each login, and again after each end.

It is a service of the person and not of the computer. Thus it needs no other user, and it is one file.
"""
import contextlib
import fcntl
import json
import os
import re
import shutil
import subprocess
import sys

import reader

PROGRAM = "~/.local/share/herdr-t3-threads"  # install.py puts the program here.
NAME = "herdr-t3-threads.service"
ANSWER = 60  # Seconds to wait for systemctl.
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


def start_line(command):
    """Give the line of the unit file that starts a program."""
    # systemd takes no quote and no backslash in the path of a program, but the path of Python can have them.
    words = [quoted(word).replace("$", "$$") for word in ("-c", 'exec "$@"', "sh", *command)]
    return f"ExecStart=/bin/sh {' '.join(words)}"


def unit(command, environment):
    """Give the text of the unit file."""
    lines = [f"Environment={quoted(f'{name}={environment[name]}')}\n" for name in KEPT if environment.get(name)]
    return f"""[Unit]
Description=T3 Code threads in the sidebar of Herdr

[Service]
{start_line(command)}
{''.join(lines)}Restart=always
RestartSec=5

[Install]
WantedBy=default.target
"""


def unit_text():
    """Give the text of the unit file that is there, or None."""
    try:
        with open(unit_path(), encoding="utf-8") as file:
            return file.read()
    except FileNotFoundError:
        return None


def command_in(text):
    """Give the command in a unit file that `unit` made: Python, sidebar.py, `run` and the options. For another file, give None."""
    lines, start = re.findall(r"^ExecStart=.*$", text, re.MULTILINE), start_line([])
    if len(lines) != 1 or not lines[0].startswith(start + " "):
        return None
    try:
        words = [json.loads(word).replace("$$", "$").replace("%%", "%") for word in re.findall(r'"(?:[^"\\]|\\.)*"', lines[0][len(start):])]
    except ValueError:
        return None
    is_ours = len(words) > 2 and os.path.basename(words[1]) == "sidebar.py" and words[2] == "run"
    return words if is_ours and start_line(words) == lines[0] else None


def with_command(text, command):
    """Give a unit file another command. All other lines stay, because the person can have a line of their own."""
    return re.sub(r"^ExecStart=.*$", lambda _: start_line(command), text, flags=re.MULTILINE)


def use_environment():
    """If there is a service, take the environment that it has."""
    text = unit_text()
    if text is None:
        return
    for name in KEPT:
        os.environ.pop(name, None)
    for value in re.findall(r"^Environment=(.*)$", text, re.MULTILINE):
        try:
            value = json.loads(value.replace("%%", "%"))
        except ValueError:
            pass  # A person wrote this line without quotes.
        name, is_pair, value = value.partition("=")
        if is_pair and name:
            os.environ[name] = value


def systemctl(*words):
    try:
        result = subprocess.run(["systemctl", "--user", *words], capture_output=True, text=True, timeout=ANSWER)
    except subprocess.TimeoutExpired:
        sys.exit(f"`systemctl --user {' '.join(words)}` gave no answer in {ANSWER} seconds.")
    if result.returncode:
        sys.exit(f"`systemctl --user {' '.join(words)}` failed: {result.stderr.strip()}")


def write(path, text):
    """Write a file in one step. After an error, for example a full disk, the old file is still there."""
    new = path + ".new"
    try:
        with open(new, "w", encoding="utf-8") as file:
            file.write(text)
            file.flush()
            os.fsync(file.fileno())
        os.replace(new, path)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(new)
        raise


@contextlib.contextmanager
def alone():
    """Let only one program change the service at a time. The others wait."""
    folder = os.path.expanduser(reader.RECORDS)
    os.makedirs(folder, mode=0o700, exist_ok=True)
    with open(os.path.join(folder, "setup.lock"), "w", encoding="utf-8") as file:
        fcntl.flock(file, fcntl.LOCK_EX)
        yield


def check():
    """End with a message if systemd cannot start a program for this person."""
    if not shutil.which("systemctl"):
        sys.exit("This computer has no systemd, so nothing can start the program for you. Use `run` in place of `setup`,"
                 " and leave that terminal open.")
    systemctl("list-units", NAME)


def tried(*words):
    """Use systemctl while another error is on its way to the person. That error is the important one."""
    with contextlib.suppress(SystemExit):
        systemctl(*words)


def start(text, undo=lambda: None):
    """Write the unit file, and start the service. After an error, `undo` runs, and the earlier service continues."""
    path, old = unit_path(), unit_text()
    is_restarted = False
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        write(path, text)
        systemctl("daemon-reload")
        # systemd can look in another folder, for example because only this shell has XDG_CONFIG_HOME.
        systemctl("enable", NAME)
        is_restarted = True
        systemctl("restart", NAME)
    except BaseException:
        undo()
        if old is None:
            if is_restarted:
                tried("disable", "--now", NAME)
            with contextlib.suppress(FileNotFoundError):
                os.unlink(path)
        else:
            write(path, old)
        tried("daemon-reload")
        if old is not None and is_restarted:
            tried("restart", NAME)
        raise


def setup(command):
    """Make the service for a command. A second time, this replaces the file and the program."""
    check()  # Without a systemd that answers, this is an error, and there is no file to remove.
    with alone():
        start(unit(command, os.environ))
    print(f"Wrote {unit_path()}")


def remove():
    """Stop the program. Remove its service, and the files that install.py put on this machine. The rows end with the program.

    A second call removes what a failed first call left. Tell if something was there.
    """
    path, folder = unit_path(), os.path.expanduser(PROGRAM)
    with alone():
        if not os.path.exists(path) and not os.path.lexists(folder):
            return False
        try:
            if os.path.exists(path):
                systemctl("disable", "--now", NAME)
                os.unlink(path)
                systemctl("daemon-reload")
        finally:
            if not os.path.exists(path) and os.path.lexists(folder):
                shutil.rmtree(folder)
    return True
