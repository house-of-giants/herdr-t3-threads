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
          "timeout", "nice", "xargs"}
# These can run `t3` from a package. Another name after them can be each script of a project, for example `npm test`.
RUNNERS = {"npx", "bunx", "pnpx", "npm", "pnpm", "yarn", "bun", "dlx", "exec", "x"}
LOOPS = {"for", "while", "until", "xargs"}  # These can run one command more than one time.
SHELLS = {"sh", "bash", "zsh", "dash", "ksh"}
# With these, a command can have no program, for example `then` before a new line.
ALONE = re.compile(r"if|then|else|do|while|until|!|\{|\w+=.*|\d", re.DOTALL)
# These print no text from a file. They print nothing, their own arguments, or the name of a folder or a program.
QUIET = {"cd", "pushd", "popd", "echo", "printf", "unset", "true", "false", ":", "test", "[", "[[", "sleep", "mkdir", "rm", "touch", "chmod",
         "exit", "return", "wait", "for", "done", "fi", "}", "pwd", "which"}
# These can also print more. Each argument must have one of these forms, and there must be one.
STRICT = {"export": r"\w+(=.*)?", "set": r"[-+][eux]+o?|pipefail", "date": r"\+.*", "ls": r"-[1dtr]+|.*/t3\x01?",
          "git": r"status|rev-parse|fetch|add|-s|-sb|-b|-A|-q|--(short|porcelain|quiet|show-toplevel|abbrev-ref|git-dir)|[\w./][\w./-]*"}
GIT = {"status", "rev-parse", "fetch", "add"}
# These print a part of their input, and can also read files. Thus this has the options that name no file, the options
# that have their value in the next word, and the number of the arguments that are not a file.
FILTERS = {
    "cat": (r"-[AbeEnstTuv]*", "", 0), "head": (r"-\d+|-q|-[nc]\d*", "nc", 0), "tail": (r"-\d+|-q|-[nc][+\d]*", "nc", 0),
    "tr": (r"-[cCdst]+", "", 2), "tee": (r"-a", "", 9), "cut": (r"-s|-[dfcb].*", "dfcb", 0), "sort": (r"-[nrubfV]+|-[kt].*", "kt", 0),
    "uniq": (r"-[cdiu]+", "", 0), "wc": (r"-[lwcm]+", "", 0), "sed": (r"-[nEru]+", "", 1),
    "grep": (r"-[oiEFPwxvncqsh]+|-m\d+|-[ABC]\d+", "", 1), "jq": (r"-[rceaSj]+|--(raw|compact)-output", "", 1)}
# `sed` can read a file and run a command. This is a replacement, or a line that it prints or removes.
SED = re.compile(r"s([/|#,])((?!\1).)*\1((?!\1).)*\1[gpiI\d]*|[\d,$]*[pdq]|/[^/]*/[pd]", re.DOTALL)
# A short program of Python can read the JSON of `t3 thread start --json`. It can use only these modules, and none of these words.
MODULES = {"json", "sys", "re"}
UNSAFE = re.compile(r"open|builtins|exec|eval|compile|attr|globals|vars|modules|argv|input|breakpoint|from|__")
# The value of a variable from outside can be an id. These have none.
VARIABLES = {"HOME", "PWD", "USER", "PATH", "TMPDIR", "OLDPWD", "?", "$", "#"}
ASSIGNED = re.compile(r"\b(\w+)=|\bfor\s+(\w+)\s+in\b")


# Signs in a word: the place of the output of a $( ), and a part that can become more than one word, such as `*` or `{a,b}`.
OF_COMMAND, MORE = "\0", "\1"
IS_MORE = re.compile(r"[*?]|\[[^\[]|\{(?!$|\})")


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


def check_variables(text, known):
    """Raise Unknown if a text uses a variable that the command did not set."""
    if not known.issuperset(re.findall(r"\$\{?(\w+|[^\w\s\"'/])", text)):
        raise Unknown


def commands_in(text, known):
    """Give (words, is input) for each simple command in a shell text, also for those in $( ), ( ) and ` `.

    A text in quotes stays in its word, and OF_COMMAND is there for a $( ). MORE is after a part such as `*` that is not in quotes. `is input` tells that `t3 thread start` gets the output as an argument.
    `known` has the names of the variables that the command sets.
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
            is_more = not quoted and text[at - 1:at] != "$" and (IS_MORE.search(plain[0]) or plain[0][-1] == "{" and text[plain.end():plain.end() + 1].strip())
            word, at = add(plain[0] + MORE if is_more else plain[0]), plain.end()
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
            outer.append(("`" if sign == "`" else ")", words, None if sign == "(" else add(OF_COMMAND), quoted, is_input))
            is_input = is_input or is_start(words)
            words, word, quoted, at = [], None, False, at + (pair == "$(")
        elif sign in " \t\r" and not quoted:
            if word is not None:
                words.append("".join(word))
                word = None
        elif sign == "&" and word and word[-1][-1:] == ">" and not quoted:
            word = add(sign)  # For example 2>&1.
        elif sign in "\n;&|)" and not quoted:
            end()
            if sign == "\n" and ends:
                at = after_documents(text, at, ends, known)
                ends = []
        elif sign == "#" and word is None:
            at = text.find("\n", at) if text.find("\n", at) >= 0 else len(text)
        else:
            word = add(sign)
    if quoted or outer:
        raise Unknown
    end()
    return found


def after_documents(text, at, ends, known):
    """Give the position after here-documents. They are the input of a program, and not commands."""
    for dash, last, written, is_input in ends:
        begin = at
        while at < len(text):
            close = text.find("\n", at)
            close = len(text) if close < 0 else close
            line, at = text[at:close], close + 1
            if (line.lstrip("\t") if dash else line) == last:
                break
        # Without quotes in its last word, the shell runs the commands and puts in the variables of a here-document.
        if last == written and not is_input:
            check_variables(text[begin:at].replace("`", "$("), known)
    return min(at, len(text))


def program_in(words):
    """Give the words without those that can stand before a program."""
    for at, word in enumerate(words):
        if word not in BEFORE and word not in RUNNERS and not re.match(r"\w+=|-|\d+(\.\d+)?[smhd]?$", word):
            return words[at:]
    return []


def name_of(words):
    """Give the name of the program. Another program with the same name, such as `./test`, keeps its folder."""
    return re.sub(r"^(/usr)?/bin/|^/.*/(?=(ba|z|da|k)?sh$)", "", words[0])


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
    name, rest = name_of(words), words[1:]
    if re.fullmatch(r"python3?", name):
        imports = {each.split()[0] for line in re.findall(r"\bimport\b([^;\n]*)", "".join(rest[1:])) for each in line.split(",") if each.strip()}
        return len(rest) == 2 and rest[0] == "-c" and imports <= MODULES and not UNSAFE.search(rest[1])
    if name not in FILTERS:
        return False
    options, valued, most = FILTERS[name]
    values = [word for before, word in zip(words, rest) if not word.startswith("-")
              and not (re.fullmatch(f"-[{valued or '-'}]", before) and re.fullmatch(r"[\d,+-]+|[^*?]", word))]
    return len(values) <= most and all(re.fullmatch(options, word) for word in rest if word.startswith("-")) \
        and not (name == "sed" and not all(map(SED.fullmatch, values))) and not (name == "jq" and re.search(r"import|include|env|input", "".join(values)))


def is_quiet(words):
    """Tell if a command prints no text from another place."""
    name, rest = name_of(words), words[1:]
    if is_t3(words):
        return rest[:1] == ["project"] or rest in (["--version"], ["--help"])
    if name in STRICT:
        return bool(rest) and all(re.fullmatch(STRICT[name], word, re.DOTALL) for word in rest) and (name != "git" or rest[0] in GIT)
    return name in QUIET


def check_text(words, known):
    """Raise Unknown if a command can print a variable that is not known, or if the program of a filter is not known."""
    name = name_of(words)
    for word in words:
        if name in FILTERS or name.startswith("python"):
            if name == "sed" and not known & {"p", "d", "q"}:
                word = re.sub(r"\$(?=[pdq]$)", "", word)  # The last line.
            if OF_COMMAND in word or MORE in word or re.search(r"\$[\w{(@*!?#$-]", word):
                raise Unknown  # This can be a file or a different program.
        elif MORE in word and name != "ls":
            raise Unknown  # The name of a file can be an id.
        else:
            check_variables(word, known)  # Also `cd` prints its argument, in an error.


def read(text, known, depth=0):
    """Give the numbers of starts and of filters. Another command is an error."""
    starts, filters, is_loop = 0, 0, False
    known = known.union(*ASSIGNED.findall(text))
    for given, is_input in commands_in(text, known):
        if is_input:
            if re.search(r"(^| )1?>&|/dev/(?!null)", " ".join(given)):
                raise Unknown  # The output does not go to the start.
            continue
        kept = without_files(given)
        words = program_in(kept)
        before = set(kept[:len(kept) - len(words)])
        is_loop = is_loop or bool(LOOPS & {*before, *words[:1]})
        if not words:
            if not all(map(ALONE.fullmatch, kept)):
                raise Unknown  # For example `env`, which prints all variables.
            check_text(given, known)
            continue
        if is_start(words):
            if any(re.match(rf"-[^=]*[${OF_COMMAND}]", word) for word in words):
                raise Unknown  # This can be --wait.
            starts += 1
            continue
        is_shell = name_of(words) in SHELLS and depth < 3 and len(words) > 2 and re.fullmatch(r"-[a-z]*c", words[1])
        check_text(words[:2] + words[3:] if is_shell else words, known)
        if any("<" in word for word in given if not is_shell or word is not words[2]) or "xargs" in before or before & RUNNERS and not is_t3(words):
            raise Unknown  # The input or the arguments can come from a file, or the program from a project.
        elif is_shell and OF_COMMAND not in words[2]:
            more, others = read(words[2], VARIABLES, depth + 1)  # The shell can put in the value of a variable before.
            starts, filters = starts + more, filters + others
        elif is_filter(words):
            filters += 1
        elif not is_quiet(words) and kept[:2] != ["command", "-v"]:
            raise Unknown
    return math.inf if starts and is_loop else starts, filters


def start_in(text):
    """Give the Start of a command, or None if its output is no proof."""
    if len(text) > LONGEST or not re.search(r"\bstart\b", text):
        return None
    try:
        most, filters = read(text, VARIABLES)
    except Unknown:
        return None
    waits = "--wait" in text  # The option can also come from a variable.
    # A filter can remove the id of the thread and keep an id in its reply.
    if not most or waits and (most != 1 or filters):
        return None
    return Start(most, waits, set(ID.findall(text)))
