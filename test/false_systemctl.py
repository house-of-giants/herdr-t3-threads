"""Take the place of `systemctl --user` in a test. It never talks to systemd.

As systemd does, it keeps the unit that `daemon-reload` read, and it starts only that one. The folder
FALSE_MANAGER has its state, the calls, and the real path of each program that it started. Its file
`fail` has the verbs that must fail. With the word `then-all`, each later call fails too. With the
word `once`, no later call fails.
"""
import os
import re
import shlex
import signal
import subprocess
import sys
import time

STATE = os.environ["FALSE_MANAGER"]
UNITS = os.path.join(os.environ["HOME"], ".config/systemd/user")


def text_of(path):
    try:
        with open(path, encoding="utf-8") as file:
            return file.read()
    except FileNotFoundError:
        return None


def put(path, text):
    with open(path, "w", encoding="utf-8", errors="surrogateescape") as file:
        file.write(text)


def has_ended(pid):
    """Tell if a process ended. Z means that its parent did not collect it yet."""
    return subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()[:1] in ("", "Z")


def words_of(text):
    """Give the words of a line. systemd reads `%%` as `%` and `$$` as `$`."""
    return [word.replace("%%", "%").replace("$$", "$") for word in shlex.split(text)]


def stop():
    number = text_of(f"{STATE}/pid")
    if number:
        try:
            os.kill(int(number), signal.SIGTERM)
            while not has_ended(number):
                time.sleep(0.01)
        except ProcessLookupError:
            pass
        os.unlink(f"{STATE}/pid")


def start(name):
    unit = text_of(f"{STATE}/{name}")
    command = words_of(re.search("^ExecStart=(.*)$", unit, re.MULTILINE)[1])
    with open(f"{STATE}/started", "a", encoding="utf-8") as started:
        started.write("".join(os.path.realpath(word) + "\n" for word in command if word.endswith("/sidebar.py")))
    more = [words_of(line)[0].split("=", 1) for line in re.findall("^Environment=(.*)$", unit, re.MULTILINE)]
    env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": os.environ["HOME"], "FALSE_MANAGER": STATE,
           "PYTHONPATH": os.environ.get("PYTHONPATH", ""), **dict(more)}
    with open(f"{STATE}/journal", "a", encoding="utf-8") as journal:
        program = subprocess.Popen(command, env=env, stdin=subprocess.DEVNULL, stdout=journal, stderr=journal, start_new_session=True)
    put(f"{STATE}/pid", str(program.pid))


def main(verb, *rest):
    names = [word for word in rest if not word.startswith("-")]
    with open(f"{STATE}/calls", "a", encoding="utf-8") as calls:
        calls.write(" ".join((verb, *rest)) + "\n")
    failing = (text_of(f"{STATE}/fail") or "").split()
    if verb in failing or "all" in failing:
        if "then-all" in failing:
            put(f"{STATE}/fail", "all")
        if "once" in failing:
            put(f"{STATE}/fail", "")
        if verb == "restart":
            stop()  # The old program ended, and the new one cannot start.
        sys.exit(f"no {verb} today")
    if verb == "daemon-reload":
        for name in {*os.listdir(UNITS), "herdr-t3-threads.service"}:
            unit = text_of(os.path.join(UNITS, name)) if name.endswith(".service") else None
            if unit is not None:
                put(f"{STATE}/{name}", unit)
            elif os.path.exists(f"{STATE}/{name}"):
                os.unlink(f"{STATE}/{name}")
    for name in names:
        link = os.path.join(UNITS, "default.target.wants", name)
        if verb == "enable":
            if text_of(f"{STATE}/{name}") is None:
                sys.exit(f"Unit {name} does not exist")
            os.makedirs(os.path.dirname(link), exist_ok=True)
            if not os.path.lexists(link):
                os.symlink(os.path.join(UNITS, name), link)
        if verb == "disable":
            unit = os.path.join(UNITS, name)
            for each in (link, unit):  # systemd also removes a link that a person made in the place of the unit file.
                if os.path.islink(each):
                    os.unlink(each)
        if verb == "restart" or "--now" in rest:
            stop()
        if verb == "restart":
            start(name)


if __name__ == "__main__":
    main(*sys.argv[2:])  # The first word is `--user`.
