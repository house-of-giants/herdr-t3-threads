"""Find `t3 thread start` in a shell command, and the ids of threads that its output can prove.

This file does not judge what the other commands print. finder.py compares the time of each thread with the time
of the command. Thus an id of an older thread is no proof.
"""
import math
import os
import re

LONGEST = 128 * 1024  # Linux takes no longer argument, and a command of an agent is one argument of a shell.
# The id of a thread that `t3 thread start` prints, such as `mcp:` and a number.
ID = re.compile(r"(?<![\w%-])[a-z]+:[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}(?![\w-])")
# With --wait, the reply of the thread comes after its id, and can have other ids. T3 Code writes the id in one of these two forms.
WITH_WAIT = re.compile(r'^\s*(?:Thread |\{\s*"threadId"\s*:\s*")(' + ID.pattern + r')(?="|\s*$)', re.MULTILINE)

PLAIN, IN_QUOTES = re.compile(r"""[^\\'"`$()\s;&|#<>]+"""), re.compile(r'[^\\"`$]+')
WITH_ESCAPES = re.compile(r"\$'((?:[^'\\]|\\.)*)'", re.DOTALL)  # $'…' can have \' in it.
# `<<` and the word that ends the here-document. The word can have quotes and backslashes. `<<<` has no document.
HEREDOC = re.compile(r"""(?<!<)<<(?!<)(-?)[ \t]*((?:'[^'\n]*'|"[^"\n]*"|\\.|[^\s;&|<>()'"\\])+)""")

# Words that can stand before the name of a program, and that run it.
BEFORE = {"if", "then", "else", "elif", "do", "while", "until", "!", "{", "time", "exec", "command", "env", "nohup", "sudo",
          "timeout", "nice", "xargs", "{}", "npx", "bunx", "pnpx", "npm", "pnpm", "yarn", "bun", "dlx", "x"}
LOOPS = {"for", "while", "until", "xargs"}  # These can run one command more than one time.
SHELLS = {"sh", "bash", "zsh", "dash", "ksh"}
VALUED = {"xargs -I", "xargs -P", "xargs -L", "env -u", "sudo -u", "timeout -s", "timeout -k"}  # These options have a value in the next word.
ELSEWHERE, TO_FILE = ["|"], "\0>"  # A command of a shell cannot have the sign \0.


class Unknown(Exception):
    """A text that this file cannot read. It has no text of the command."""


class Start:
    """What the output of a command can prove: the largest number of threads, and the ids that do not count."""

    def __init__(self, most, waits, is_elsewhere, known):
        self.most, self.waits, self.is_elsewhere, self.known = most, waits, is_elsewhere, known

    def ids_in(self, output):
        """Give the ids of the threads that the command can have started."""
        if self.is_elsewhere:  # A later command can print only the reply, and the reply can look like the line of T3 Code.
            return set()
        return set(WITH_WAIT.findall(output)[:1] if self.waits else ID.findall(output)) - self.known


def commands_in(text):
    """Give the words of each simple command in a shell text, also of those in $( ), ( ) and ` `.

    ELSEWHERE comes after the commands that write to a pipe or into a $( ). TO_FILE is between the words of one that writes to a file.
    A text in quotes stays in its word.
    """
    found, outer = [], []  # `outer` has the commands around a $( ), as (its closing sign, words, word, is quoted, is a list).
    words, word, quoted, is_list = [], None, False, False  # `word` is a list of parts, or None between two words.
    ends = []  # The here-documents that start after this line.

    def end():
        nonlocal words, word
        if word is not None:
            words.append("".join(word))
        if words and not is_list:
            found.append(words)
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
            ends.append((document[1], re.sub(r"['\"\\]", "", document[2])))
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
            _, words, word, quoted, is_list = outer.pop()
            if word is not None:  # A ( ) that is no $( ) has no word before it.
                found.append(ELSEWHERE)
        elif pair == "$(" or sign == "`" or sign == "(" and not quoted:
            outer.append(("`" if sign == "`" else ")", words, None if sign == "(" and word is None else add(""), quoted, is_list))
            is_list = sign == "(" and (is_list or word is not None)  # For example a=(b c). Its words are no command, but a $( ) in it is.
            words, word, quoted, at = [], None, False, at + (pair == "$(")
        elif sign in " \t\r" and not quoted:
            if word is not None:
                words.append("".join(word))
                word = None
        elif sign in "\n;&|)" and not quoted:
            end()
            if sign == "|" and text[at:at + 1] != "|" and text[at - 2:at - 1] != "|":
                found.append(ELSEWHERE)
            if sign == "\n" and ends:
                at = after_documents(text, at, ends)
                ends = []
        elif sign == ">" and word not in (["2"], ["2", ">"]) and not re.match(r"&([12](?!\d)|-)", text[at:at + 3]):
            if word is not None:
                words.append("".join(word))
            words.append(TO_FILE)
            word = None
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
    for dash, last in ends:
        while at < len(text):
            close = text.find("\n", at)
            close = len(text) if close < 0 else close
            line, at = text[at:close], close + 1
            if (line.lstrip("\t") if dash else line) == last:
                break
    return min(at, len(text))


def program_at(words):
    """Give the position of the program after the words that can stand before it."""
    before = ""
    for at, word in enumerate(words):
        if os.path.basename(word) in BEFORE:
            before = os.path.basename(word)
        elif f"{before} {words[at - 1]}" not in VALUED and not re.match(r"\w+=|-|\d+(\.\d+)?[smhd]?$", word):
            return at
    return len(words)


def is_start(words):
    """Tell if a command starts a thread. The program can be a path, a version of a package or a variable."""
    return words[1:3] == ["thread", "start"] and bool(
        re.fullmatch(r"t3(@[\w.-]+)?|\$\{?\w*t3\w*\}?", os.path.basename(words[0]), re.IGNORECASE))


def read(text, depth=0):
    """Give the largest number of starts, if one of them waits, and if the output of one that waits can go elsewhere."""
    starts, waits, is_elsewhere, is_loop = 0, False, False, False
    for words in commands_in(text):
        at = program_at(words)
        program = words[at:]
        is_loop = is_loop or not LOOPS.isdisjoint(words[:at + 1])
        if is_start(program):
            starts, waits = starts + 1, waits or any(re.match("--wait(=|$)", word) for word in program)
        elif depth < 3 and len(program) > 2 and os.path.basename(program[0]) in SHELLS and re.fullmatch(r"-[a-z]*c", program[1]):
            inner = read(program[2], depth + 1)
            starts, waits, is_elsewhere = starts + inner[0], waits or inner[1], is_elsewhere or inner[2]
        is_elsewhere = is_elsewhere or waits and (words is ELSEWHERE or TO_FILE in words)
    return math.inf if starts and is_loop else starts, waits, is_elsewhere


def start_in(text):
    """Give the Start of a command, or None if it has none or if this file cannot read it."""
    if len(text) > LONGEST or not re.search(r"\bstart\b", text):
        return None
    try:
        most, waits, is_elsewhere = read(text)
    except Unknown:
        return None
    return Start(most, waits, is_elsewhere, set(ID.findall(text))) if most else None
