#!/usr/bin/env python3
"""Write program.json after a change of a Python file.

usage: python3 test/program_json.py VERSION

The panel installs the program only if each file has the SHA-256 that program.json gives. It replaces an
installed program only if VERSION is higher. The order of the files is the order in which they load.
"""
import hashlib
import json
import os
import sys

MOD = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "mods", "t3-threads")
FILES = ["reader", "shell", "logs", "claude", "codex", "hermes", "pi", "record", "finder", "threads", "systemd", "launchd", "service", "sidebar", "install"]


def digests():
    digest = {}
    for name in FILES:
        with open(os.path.join(MOD, name + ".py"), "rb") as file:
            digest[name + ".py"] = hashlib.sha256(file.read()).hexdigest()
    return digest


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    with open(os.path.join(MOD, "program.json"), "w", encoding="utf-8") as output:
        json.dump({"version": sys.argv[1], "files": digests()}, output, indent=2)
        output.write("\n")
