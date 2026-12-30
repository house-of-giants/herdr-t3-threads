"""The parts of the service that only launchd has, the service manager of macOS. service.py has the rules. systemd.py has the same names.

launchd has two domains for a person. A job is in one of them:

  gui/UID   is there while the person is logged in at the screen. At that login, launchd loads each file of
            ~/Library/LaunchAgents there.
  user/UID  is there also for a login over SSH. launchd never loads a file of the home folder there by itself.

Thus a set-up over SSH uses `user` if nobody is at the screen. The job then runs until the Mac restarts. After a
restart, the next login at the screen starts it again. LimitLoadToSessionType permits both domains.
"""
import contextlib
import os
import plistlib
import re
import shlex
import shutil
import subprocess
import sys
import time

import reader

KIND, LABEL = "launchd", "herdr-t3-threads"
NAME = LABEL + ".plist"
LOGIN = "each login at the screen"  # When it starts the program.
KEPT = ("XDG_RUNTIME_DIR",)  # herdr-core puts its socket there. macOS does not set it, but a person can.
NEWLINE = ""  # A property list can be binary, so no sign of it must change.
ANSWER = 60  # Seconds to wait for launchctl during a step that changes something.
WAITS = 8  # Seconds to wait for launchctl when a person only looks.
ENDS = 20  # Seconds to wait for the end of a job. launchd uses `kill -9` after 5.
LONG = 100000  # The size of a log that is too long to keep.
# Homebrew changes these links when it updates Python. The real path has the version, and goes away.
PYTHONS = ("/opt/homebrew/bin/python3", "/usr/local/bin/python3")
NOT_LOADED = 113  # What `launchctl print` gives for a job that is not in the domain.
ENDING = (0, 3, 36)  # What `launchctl bootout` gives if the job ends, if it is gone already, and if somebody else ends it now.


def path():
    return os.path.join(os.path.expanduser("~/Library/LaunchAgents"), NAME)


def log():
    """Give the path of the file for the errors of the program. macOS has no journal for them."""
    return os.path.join(os.path.expanduser(reader.RECORDS), "service.log")


def text(command, environment):
    """Give the text of the property list."""
    return written({
        "Label": LABEL,
        "ProgramArguments": command,
        **({"EnvironmentVariables": environment} if environment else {}),
        "RunAtLoad": True,
        "KeepAlive": True,
        "ThrottleInterval": 5,
        "LimitLoadToSessionType": ["Aqua", "Background"],
        "StandardErrorPath": log(),
    })


def written(values):
    return plistlib.dumps(values, sort_keys=False).decode()


def values_in(text):
    """Give the values of a property list, or an empty object if it is damaged."""
    try:
        values = plistlib.loads(text.encode("utf-8", "surrogateescape"))
    except Exception:  # Each kind of damage has another error.
        return {}
    return values if isinstance(values, dict) else {}


def command_in(text):
    """Give the words that a property list starts. For a file with another label or another form, give None."""
    values = values_in(text)
    words = values.get("ProgramArguments")
    is_ours = values.get("Label") == LABEL and "Program" not in values and isinstance(words, list) and all(isinstance(each, str) for each in words)
    return words if is_ours else None


def with_command(text, command):
    """Give a property list another command. All other values stay, because the person can have a value of their own."""
    values = values_in(text)
    return text if values["ProgramArguments"] == command else written({**values, "ProgramArguments": command})


def environment_in(text):
    """Give the variables that a property list sets."""
    given = values_in(text).get("EnvironmentVariables")
    return {name: value for name, value in given.items() if isinstance(value, str)} if isinstance(given, dict) else {}


def python():
    """Give the path of Python for the service."""
    real = os.path.realpath(sys.executable)
    return next((each for each in PYTHONS if os.path.realpath(each) == real), sys.executable)


def ask(*words, answer=ANSWER):
    try:
        return subprocess.run(["launchctl", *words], capture_output=True, text=True, errors="replace", timeout=answer)
    except subprocess.TimeoutExpired:
        sys.exit(f"`launchctl {' '.join(words)}` gave no answer in {answer:.0f} seconds.")


def error_in(result):
    """Give the error of launchctl. After it, launchctl tells the person to try as root, and that is wrong here."""
    return result.stderr.strip().split("\n")[0]


def launchctl(*words, answer=ANSWER):
    result = ask(*words, answer=answer)
    if result.returncode:
        sys.exit(f"`launchctl {' '.join(words)}` failed: {error_in(result)}")
    return result.stdout


def domains(answer=ANSWER):
    """Give the domains that are there now. The first one is the right one for the job. `answer` is the limit for both questions together."""
    gui, user, end = f"gui/{os.getuid()}", f"user/{os.getuid()}", time.monotonic() + answer
    launchctl("print", user, answer=answer)
    return [user] if ask("print", gui, answer=max(end - time.monotonic(), 0.1)).returncode else [gui, user]


def job_in(domain, answer=ANSWER):
    """Give what launchd says about the job in a domain, or None if the domain does not have it."""
    result = ask("print", f"{domain}/{LABEL}", answer=answer)
    if result.returncode == NOT_LOADED:
        return None
    if result.returncode:
        sys.exit(f"`launchctl print {domain}/{LABEL}` failed: {error_in(result)}")
    return result.stdout


def value_in(job, name):
    found = re.search(rf"^\t{name} = (.*)$", job, re.MULTILINE)
    return found[1] if found else ""


def is_here():
    return bool(shutil.which("launchctl"))


def check(answer=ANSWER):
    """End with a message if launchd does not answer."""
    domains(answer)


def reload():
    """launchd reads the property list when the job starts, so there is nothing to do."""


def enable():
    """Permit the job, if somebody switched it off with `launchctl disable`."""
    domain = domains()[0]
    if re.search(rf'"{LABEL}" => (disabled|true)', launchctl("print-disabled", domain)):
        launchctl("enable", f"{domain}/{LABEL}")


def end_in(domain):
    """Take the job out of a domain, and wait for the end of its program. launchd refuses a new job before that."""
    job, is_asked, end = job_in(domain), False, time.monotonic() + ENDS
    while job is not None:
        file = value_in(job, "path")
        if os.path.realpath(file) != os.path.realpath(path()):
            sys.exit(f"Another property list has the label {LABEL}: {reader.clean(file)}. This program did not make it, so it does not stop that job.")
        if not is_asked:
            result = ask("bootout", f"{domain}/{LABEL}")
            if result.returncode not in ENDING:
                sys.exit(f"`launchctl bootout {domain}/{LABEL}` failed: {error_in(result)}")
            is_asked = True
        if time.monotonic() > end:
            sys.exit(f"The program did not end in {ENDS} seconds after `launchctl bootout {domain}/{LABEL}`.")
        time.sleep(0.05)
        job = job_in(domain)


def restart():
    stop()
    launchctl("bootstrap", domains()[0], path())


def stop():
    """End the program, and let nothing start it again before the next login."""
    for domain in domains():
        end_in(domain)
    with contextlib.suppress(FileNotFoundError):
        os.unlink(log())


def begin():
    """Do what the program needs from this system at its start.

    A set-up over SSH puts the job in `user`. A later login at the screen loads the file in `gui` too. The new job
    then takes the place of the first one, so that there is one program.
    """
    gui, user = f"gui/{os.getuid()}", f"user/{os.getuid()}"
    if os.environ.get("XPC_SERVICE_NAME") != LABEL:
        return  # A person started this program in a terminal.
    with contextlib.suppress(OSError):
        if os.path.getsize(log()) > LONG:
            os.truncate(log(), 0)
    job = ask("print", f"{gui}/{LABEL}")
    if not job.returncode and value_in(job.stdout, "pid") == str(os.getpid()):
        end_in(user)


def is_foreign(command):
    """Tell if a person made the property list. The commands must not change it. `command` is what command_in of service.py gives."""
    return command is None


def jobs(answer):
    """Give the job in each domain, or None for a domain without it. `answer` is the limit for all questions together."""
    end = time.monotonic() + answer
    return {domain: job_in(domain, max(end - time.monotonic(), 0.1)) for domain in domains(answer)}


def is_loaded(answer=ANSWER):
    """Tell if launchd has the job of our file. It keeps the job after somebody deletes the file."""
    return any(os.path.realpath(value_in(job, "path")) == os.path.realpath(path()) for job in jobs(answer).values() if job)


def waiting_for(answer=WAITS):
    """If only a login or a person starts the service now, give the domain for it. If launchd gives no answer in time, give None."""
    try:
        found = jobs(answer)
        return None if any(found.values()) else next(iter(found))
    except (OSError, SystemExit):
        return None


def is_waiting(answer=WAITS):
    """Tell if the service is there, but only a login or a person starts it now."""
    return bool(waiting_for(answer))


def reason():
    """Say why the program ended, or how to see it."""
    with contextlib.suppress(OSError), open(log(), encoding="utf-8", errors="replace") as file:
        lines = file.read().split("\n")
        said = [line for line in lines if line.strip()]
        if said:
            return said[-1]
    jobs = [value_in(job, "last exit code") for job in map(job_in, domains()) if job]
    return f"launchd says: last exit code {jobs[0]}" if jobs else "launchd gave no reason."


def advice():
    """Say what a person can do if the program does not run."""
    domain = waiting_for()
    if domain:
        return (f"After a restart, a Mac starts it only when you log in at the screen. To start it now:"
                f" launchctl bootstrap {domain} {shlex.quote(path())}")
    return f"It starts again in a few seconds. If not, this says why: tail {shlex.quote(log())}"
