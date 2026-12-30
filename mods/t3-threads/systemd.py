"""The parts of the service that only systemd has. service.py has the rules. launchd.py has the same names for a Mac."""
import json
import os
import re
import shutil
import subprocess
import sys

KIND, NAME = "systemd", "herdr-t3-threads.service"
LOGIN = "each login"  # When it starts the program.
KEPT = ()  # The variables that only this system needs in the service.
NEWLINE = None  # Read each end of a line as "\n".
ANSWER = 60  # Seconds to wait for systemctl during a step that changes something.


def path():
    return os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "systemd", "user", NAME)


def quoted(text):
    """Give a text as one word of a unit file. systemd knows the escapes of JSON, and gives `%` its own meaning."""
    return json.dumps(text, ensure_ascii=False).replace("%", "%%")


def start_line(command):
    """Give the line of the unit file that starts a program."""
    # systemd takes no quote and no backslash in the path of a program, but the path of Python can have them.
    words = [quoted(word).replace("$", "$$") for word in ("-c", 'exec "$@"', "sh", *command)]
    return f"ExecStart=/bin/sh {' '.join(words)}"


def text(command, environment):
    """Give the text of the unit file."""
    lines = [f"Environment={quoted(f'{name}={value}')}\n" for name, value in environment.items()]
    return f"""[Unit]
Description=T3 Code threads in the sidebar of Herdr

[Service]
{start_line(command)}
{''.join(lines)}Restart=always
RestartSec=5

[Install]
WantedBy=default.target
"""


def command_in(text):
    """Give the words that a unit file starts, if `text` of this file made that line. For another file, give None."""
    lines, start = re.findall(r"^ExecStart=.*$", text, re.MULTILINE), start_line([])
    if len(lines) != 1 or not lines[0].startswith(start + " "):
        return None
    try:
        words = [json.loads(word).replace("$$", "$").replace("%%", "%") for word in re.findall(r'"(?:[^"\\]|\\.)*"', lines[0][len(start):])]
    except ValueError:
        return None
    return words if start_line(words) == lines[0] else None


def with_command(text, command):
    """Give a unit file another command. All other lines stay, because the person can have a line of their own."""
    return re.sub(r"^ExecStart=.*$", lambda _: start_line(command), text, flags=re.MULTILINE)


def environment_in(text):
    """Give the variables that a unit file sets."""
    found = {}
    for value in re.findall(r"^Environment=(.*)$", text, re.MULTILINE):
        try:
            value = json.loads(value.replace("%%", "%"))
        except ValueError:
            pass  # A person wrote this line without quotes.
        name, is_pair, value = value.partition("=")
        if is_pair and name:
            found[name] = value
    return found


def python():
    """Give the path of Python for the service."""
    return sys.executable


def systemctl(*words, answer=ANSWER):
    try:
        result = subprocess.run(["systemctl", "--user", *words], capture_output=True, text=True, timeout=answer)
    except subprocess.TimeoutExpired:
        sys.exit(f"`systemctl --user {' '.join(words)}` gave no answer in {answer} seconds.")
    if result.returncode:
        sys.exit(f"`systemctl --user {' '.join(words)}` failed: {result.stderr.strip()}")


def is_here():
    return bool(shutil.which("systemctl"))


def check(answer=ANSWER):
    """End with a message if systemd does not answer."""
    systemctl("list-units", NAME, answer=answer)


def reload():
    """Let systemd read the unit files again."""
    systemctl("daemon-reload")


def enable():
    """Let systemd start the service after each login."""
    # systemd can look in another folder, for example because only this shell has XDG_CONFIG_HOME.
    systemctl("enable", NAME)


def restart():
    systemctl("restart", NAME)


def stop():
    """End the program, and let nothing start it again."""
    systemctl("disable", "--now", NAME)


def begin():
    """Do what the program needs from this system at its start. systemd needs nothing."""


def is_foreign(_):
    """Tell if the commands must not change a unit file. On Linux, `setup` and `remove` always replace or remove the file with this name."""
    return False


def is_loaded(answer=None):
    """Tell if the service is there without its file. Only launchd needs this."""
    return False


def is_waiting(answer=None):
    """Tell if the service is there, but only a login or a person starts it now. The panel says so on a Mac."""
    return False


def reason():
    """Say why the program ended, or how to see it."""
    return f"journalctl --user -u {NAME} shows why."


def advice():
    """Say what a person can do if the program does not run."""
    return f"It starts again in a few seconds. If not, this says why: systemctl --user status {NAME}"
