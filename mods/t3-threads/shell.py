"""Find `t3 thread start` in a shell command, and tell which ids in the output can only come from it.

A start can fail or never run. Then an id in the output can come from another command. Thus a start counts
only if this file knows each other command, and knows that it prints no id from another place.
"""
import math
import os
import re

LONGEST = 128 * 1024  # Linux takes no longer argument, and a command of an agent is one argument of a shell.
# The id of a thread that `t3 thread start` prints, such as `mcp:` and a number.
ID = re.compile(r"(?<![\w%-])[a-z]+:[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}(?![\w-])")
# With --wait, the reply of the thread comes after its id, and can have other ids.
FIRST = re.compile(r'\s*(?:Thread\s+|\{\s*"threadId"\s*:\s*")(' + ID.pattern + ")")

PLAIN, IN_QUOTES = re.compile(r"""[^\\'"`$()\s;&|#<]+"""), re.compile(r'[^\\"`$]+')
WITH_ESCAPES = re.compile(r"\$'((?:[^'\\]|\\.)*)'", re.DOTALL)  # $'…' can have \' in it.
# `<<` and the word that ends the here-document. The word can have quotes and backslashes.
HEREDOC = re.compile(r"""<<(?!<)(-?)[ \t]*((?:'[^'\n]*'|"[^"\n]*"|\\.|[^\s;&|<>()'"\\])+)""")
TO_FILE = re.compile(r"\d*>[>|]?(.*)", re.DOTALL)

# Words that can stand before the name of a program, and that run it.
BEFORE = {"if", "then", "else", "elif", "do", "while", "until", "!", "{", "time", "exec", "command", "env", "nohup", "sudo",
          "timeout", "nice", "xargs", "npx", "bunx", "pnpx", "npm", "pnpm", "yarn", "bun", "dlx", "x"}
MANY = re.compile(r"\b(for|while|until|xargs)\b")  # These can run one command more than one time.
SHELLS = {"sh", "bash", "zsh", "dash", "ksh"}
# These print no text from a file. They print nothing, their own arguments, or names of files.
QUIET = {"cd", "pushd", "popd", "echo", "printf", "export", "unset", "set", "local", "declare", "readonly", "true", "false", ":",
         "test", "[", "[[", "sleep", "mkdir", "rm", "touch", "chmod", "exit", "return", "wait", "for", "done", "fi", "}", "pwd", "ls", "which"}
GIT = {"status", "rev-parse", "fetch", "pull", "checkout", "switch", "worktree", "branch", "add"}
# These print a part of their input, and can also read files. The number is that of the arguments that are not a file.
FILTERS = {"cat": 0, "head": 0, "tail": 0, "tr": 9, "tee": 9, "cut": 0, "sort": 0, "uniq": 0, "wc": 0, "sed": 1, "grep": 1, "jq": 1}
FROM_FILE = re.compile(r"--(fi|fr|re|de|di|sl|rawf|in).*")  # The start of each long option with a file. A program takes a part of its name too.
SHORT_FROM_FILE = {"grep": "rRf", "sed": "f", "jq": "fL"}
# `sed` can read a file and run a command. This is a replacement, or a line that it prints or removes.
SED = re.compile(r"s([/|#,])((?!\1).)*\1((?!\1).)*\1[gpiI\d]*|[\d,$]*[pdq]|/[^/]*/[pd]", re.DOTALL)
# A short program of Python can read the JSON of `t3 thread start --json`. It can use only these modules, and none of these words.
MODULES = {"json", "sys", "re"}
UNSAFE = re.compile(r"open|exec|eval|compile|attr|globals|vars|modules|argv|input|breakpoint|from|__")


class Unknown(Exception):
    """A part of the text that this file cannot read. It has no text of the command."""


class Start:
    """What the output of a command can prove: the largest number of threads, and the ids that do not count."""

    def __init__(self, most, waits, known):
        self.most, self.waits, self.known = most, waits, known

    def ids_in(self, output):
        """Give the ids of the threads that the command started."""
        if self.waits:
            first = FIRST.match(output)
            return {first[1]} - self.known if first else set()
        return set(ID.findall(output)) - self.known


def commands_in(text):
    """Give (words, is input) for each simple command in a shell text, also for those in $( ), ( ) and ` `.

    A text in quotes stays in its word. `is input` tells that `t3 thread start` gets the output as an argument.
    """
    found, outer = [], []  # `outer` has the commands around a $( ), as (its closing sign, words, word, is quoted, is input).
    words, word, quoted, is_input = [], None, False, False  # `word` is a list of parts, or None between two words.
    ends = []  # The here-documents that start after this line.

    def end():
        nonlocal words, word
        if word is not None:
            words.append("".join(word))
        if words:
            found.append((words, is_input))
        words, word = [], None

    def add(part):
        parts = [] if word is None else word
        parts.append(part)
        return parts

    at = 0
    while at < len(text):
        sign, pair = text[at], text[at:at + 2]
        plain = (IN_QUOTES if quoted else PLAIN).match(text, at)
        escapes = pair == "$'" and not quoted and WITH_ESCAPES.match(text, at)
        document = pair == "<<" and not quoted and HEREDOC.match(text, at)
        if plain:
            word, at = add(plain[0]), plain.end()
            continue
        if escapes:
            word, at = add(escapes[1]), escapes.end()
            continue
        if document:
            ends.append((document[1], re.sub(r"['\"\\]", "", document[2]), document[2], is_input or is_start(words)))
            at = document.end()
            continue
        at += 1
        if sign == "\\":
            if text[at:at + 1] != "\n":
                word = add(text[at:at + 1])
            at += 1
        elif sign == "'" and not quoted:
            close = text.find("'", at)
            if close < 0:
                raise Unknown
            word, at = add(text[at:close]), close + 1
        elif sign == '"':
            word, quoted = add(""), not quoted
        elif outer and sign == outer[-1][0] and not quoted:
            end()
            _, words, word, quoted, is_input = outer.pop()
        elif pair == "$(" or sign == "`" or sign == "(" and not quoted:
            if sign == "(" and (word is not None or words):
                raise Unknown  # A list, a function or an input such as <( ).
            outer.append(("`" if sign == "`" else ")", words, None if sign == "(" else add(""), quoted, is_input))
            is_input = is_input or is_start(words)
            words, word, quoted, at = [], None, False, at + (pair == "$(")
        elif sign in " \t\r" and not quoted:
            if word is not None:
                words.append("".join(word))
                word = None
        elif sign in "\n;&|)" and not quoted:
            end()
            if sign == "\n" and ends:
                at = after_documents(text, at, ends)
                ends = []
        elif sign == "#" and word is None:
            at = text.find("\n", at) if text.find("\n", at) >= 0 else len(text)
        else:
            word = add(sign)
    if quoted or outer:
        raise Unknown
    end()
    return found


def after_documents(text, at, ends):
    """Give the position after here-documents. They are the input of a program, and not commands."""
    for dash, last, written, is_input in ends:
        begin = at
        while at < len(text):
            close = text.find("\n", at)
            close = len(text) if close < 0 else close
            line, at = text[at:close], close + 1
            if (line.lstrip("\t") if dash else line) == last:
                break
        # Without quotes in its last word, the shell runs the commands in a here-document.
        if last == written and not is_input and re.search(r"\$\(|`", text[begin:at]):
            raise Unknown
    return min(at, len(text))


def program_in(words):
    """Give the words without those that can stand before a program."""
    for at, word in enumerate(words):
        if word not in BEFORE and not re.match(r"\w+=|-|\d+(\.\d+)?[smhd]?$", word):
            return words[at:]
    return []


def is_t3(words):
    return bool(words and re.fullmatch(r"t3(@[\w.-]+)?|\$\{?\w*t3\w*\}?", os.path.basename(words[0]), re.IGNORECASE))


def is_start(words):
    """Tell if a command starts a thread."""
    words = program_in(words[:50])
    return is_t3(words) and words[1:3] == ["thread", "start"]


def without_files(words):
    """Give the words without the files that get the output."""
    kept, is_file = [], False
    for word in words:
        match = TO_FILE.fullmatch(word)
        if match:
            is_file = not match[1]  # The next word is the file.
        elif is_file:
            is_file = False
        else:
            kept.append(word)
    return kept


def is_filter(words):
    """Tell if a command prints only a part of its input."""
    name, rest = os.path.basename(words[0]), words[1:]
    if re.fullmatch(r"python3?", name):
        imports = {each.split()[0] for line in re.findall(r"\bimport\b([^;\n]*)", "".join(rest[1:])) for each in line.split(",") if each.strip()}
        return len(rest) == 2 and rest[0] == "-c" and imports <= MODULES and not UNSAFE.search(rest[1])
    if name not in FILTERS or any("<" in word or FROM_FILE.fullmatch(word) for word in rest):
        return False
    if any(re.match(rf"-[a-zA-Z]*[{SHORT_FROM_FILE[name]}]", word) for word in rest if name in SHORT_FROM_FILE):
        return False
    values = [word for before, word in zip(words, rest) if not word.startswith("-")
              # The value of an option, for example of `cut -d , -f 1`.
              and not (FILTERS[name] == 0 and before.startswith("-") and re.fullmatch(r"[\d,-]+|[^*?]", word))]
    if name == "sed" and not all(map(SED.fullmatch, values)) or name == "jq" and re.search(r"import|include", "".join(values)):
        return False
    return len(values) <= FILTERS[name]


def is_quiet(words):
    """Tell if a command prints no text from another place."""
    name, rest = os.path.basename(words[0]), words[1:]
    if is_t3(words):
        return rest[:1] == ["project"] or rest in (["--version"], ["--help"])
    if name == "date":
        return all(word.startswith("+") for word in rest)
    return name in QUIET or name == "git" and rest[:1] != [] and rest[0] in GIT


def read(text, depth=0):
    """Give the words after each `t3 thread start`, and the number of filters. Another command is an error."""
    starts, filters = [], 0
    for words, is_input in commands_in(text):
        given = without_files(words)
        words = program_in(given)
        name = os.path.basename(words[0]) if words else ""
        if not words or is_input:
            continue
        if is_start(words):
            starts.append(words[3:])
        elif any(re.match(r"\d*<", word) for word in words) or "xargs" in given:
            raise Unknown  # The input or the arguments can come from a file.
        elif name in SHELLS and depth < 3 and len(words) > 2 and re.fullmatch(r"-[a-z]*c", words[1]):
            more, others = read(words[2], depth + 1)
            starts, filters = starts + more, filters + others
        elif is_filter(words):
            filters += 1
        elif not is_quiet(words):
            raise Unknown
    return starts, filters


def start_in(text):
    """Give the Start of a command, or None if its output is no proof."""
    if len(text) > LONGEST or not re.search(r"\bstart\b", text):
        return None
    try:
        starts, filters = read(text)
    except Unknown:
        return None
    most = math.inf if MANY.search(text) else len(starts)
    waits = any(word.startswith("--wait") for words in starts for word in words)
    # A filter can remove the id of the thread and keep an id in its reply.
    if not starts or waits and (most != 1 or filters):
        return None
    return Start(most, waits, set(ID.findall(text)))
