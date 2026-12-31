"""A text for PowerShell, taken apart as PowerShell does it: its commands, each as its words without
their quotes.

`outward` looks for what a command sends, and has to know what in a text is a command at all.
`git push` in quotes is a text to be written somewhere, and the same words behind a `;`, in a block
or in a `$(...)` are run. This knows the quotes, the brackets and the backtick, and nothing of what
a command does.
"""

from __future__ import annotations

import itertools
import re
from typing import Any

ALIKE = str.maketrans("\u2018\u2019\u201a\u201b\u201c\u201d\u201e\u2013\u2014\u2015",
                      "''''\"\"\"---")
"""The quotation marks and dashes of a word processor. PowerShell takes them for the plain ones."""

KEYWORDS = frozenset("begin catch do else elseif end exit finally for foreach if in param process "
                     "return switch throw trap try until while".split())
"""Words of the language itself behind which a command can begin."""

_PIECE = re.compile(r"""
    (?P<gap>(?: [^\S\n] | `\r?\n | ,\s*
              | \#[^\n]* | <\#.*?(?:\#>|\Z)
              | (?:[*\d]?>>?|<) (?:&\d | [^\S\n]*(?:'[^']*'|"[^"]*"|[^\s;|&(){}'"]+))? )+)
  | (?P<end> \n | ; | \|\|? | && )
  | (?P<call> & )
  | @'[^\S\n]*\n(?P<lines> .*?) (?:(?<=\n)'@|\Z)
  | ' (?P<single> (?:[^']|'')*) (?:'|\Z)
  | (?P<double> " | @"[^\S\n]*\n )
  | (?P<open> [$@]?\( | @?\{ )
  | (?P<close> [)}] )
  | (?P<set> = )
  | (?P<plain> (?: \$\{[^}]*\} | `. | \$(?!\() | @(?!['"({]) | [^\s;|&<>(){}'",=`$@] )+ | . )
""", re.VERBOSE | re.DOTALL)
"""What a text consists of: a gap between two words, to which a comment, the comma of a list and the
file for an output belong, the end of a command, the sign `&` in front of what is to be run, texts
in quotes, which can have lines of their own, brackets, an equals sign, and everything else."""

_QUOTED = {
    '"': re.compile(r'(?P<close>"(?!"))|\$\(|(?:[^"`$]|`.|""|\$(?!\())+', re.DOTALL),
    "@": re.compile(r'(?P<close>(?<=\n)"@)|\$\(|(?:[^"`$]|`.|\$(?!\()|(?<!\n)"|"(?!@))+',
                    re.DOTALL)}
"""What a text in double quotes consists of, and one with lines of its own: its end, a `$(` behind
which something is run, and everything else."""

_ESCAPED = re.compile(r'`(.)|""', re.DOTALL)
_SIGNS = {"n": "\n", "r": "\r", "t": "\t"}


UNREAD = object()
"""What a program finds at its input where a file or another program gives it."""

_ECHO = frozenset(("echo", "@echo", "write", "write-output"))


class Command(list):
    """The words of a command, and what it `reads` at its input: the text where that is there to be
    read, `UNREAD` where it is not, and None where nothing is given."""

    reads: Any = None

    def writes(self) -> Any:
        """The same for the command behind a pipe, as far as the words of this one say it."""
        name, more = "".join(self[:1]).lower(), self[1:]
        if name == "cat" and set(more) <= {"-"}:
            return self.reads
        if name in _ECHO:
            more = itertools.dropwhile(re.compile(r"-[neE]+$").match, more)
        elif name != "printf":
            return UNREAD
        return ("\n" if name == "printf" else " ").join(more).replace("\\n", "\n")


class Text:
    """What stands in a text: its `commands`, each as its words, and what it `sets` in a table or as
    a part of something, each as a name and its value. A bracket is one word, with all that is in
    it, and a statement that begins with a variable or a number counts as a command, because none
    has such a name. `code` is the text without what stands in its quotes, unless that is a name
    and nothing else."""

    def __init__(self, text: str) -> None:
        self.text, self.at = text.translate(ALIKE), 0
        self.commands: list[Command] = []
        self.sets: list[tuple[str, str]] = []
        self.code = ""
        self._read()

    def _read(self, closing: str = "", table: bool = False) -> None:
        """Read one command behind the other, up to the bracket that closes them. In a `table` each
        of them is a name and its value."""
        words = Command()
        name, runs, called, apart, quoted = "", False, False, True, False

        def ends(sign: str) -> None:
            nonlocal words, name, runs, called, apart
            if name:
                self.sets.append((name, " ".join(words)))
            if runs:
                self.commands.append(words)
            before, words = words, Command()
            if sign == "|":
                words.reads = " ".join(before) if quoted and not runs else before.writes()
            elif not before and sign in ("\n", "&"):
                words.reads = before.reads
            name, runs, called, apart = "", False, sign == "&", True

        while found := _PIECE.match(self.text, self.at):
            kind, sign, self.at = found.lastgroup, found[0], found.end()
            if kind in ("gap", "end", "call", "close", "set"):
                self.code += " " if kind == "gap" else sign
            if kind == "gap":
                apart = True
                if words == ["."]:      # which runs what is named behind it, as `&` does
                    runs = False
                    ends("&")
                continue
            if kind in ("end", "call"):
                ends(sign)
                continue
            if kind == "close":
                if sign == closing:     # and one that nothing opened ends nothing
                    break
                continue
            if kind == "set" and words and (table and not name or words[0][:1] in ("$", "[")):
                runs, part = False, re.search(r"(?:^|[.\[])(\w+)\]?$", words[-1])
                ends(sign)
                name = part[1] if part else ""
                continue
            if not words:
                if kind == "plain" and sign.lower() in KEYWORDS and not called:
                    continue
                quoted = kind in ("double", "lines", "single")
                runs = called or kind == "plain"        # a text in quotes is run only behind `&`
            if kind == "open":
                self.code += sign
                inside = self.at
                self._read(")" if sign.endswith("(") else "}", sign == "@{")
                piece = sign + self.text[inside:self.at]
            elif kind == "double":
                piece = self._quoted(sign[0])
            elif kind in ("lines", "single"):
                piece = found[kind].replace("''", "'") if kind == "single" else found[kind]
            else:
                piece = _plain(sign)
            if kind in ("double", "lines", "single"):
                self.code += piece if re.fullmatch(r"[\w.]+", piece) else "''"
            elif kind == "plain":
                self.code += piece
            if apart or not words:
                words.append(piece)
            else:
                words[-1] += piece
            apart = False
        ends("")

    def _quoted(self, sign: str) -> str:
        """The rest of a text in double quotes. What stands in a `$(...)` there is run."""
        said = ""
        while found := _QUOTED[sign].match(self.text, self.at):
            self.at = found.end()
            if found["close"]:
                break
            if found[0] == "$(":
                inside = self.at
                self._read(")")
                said += "$(" + self.text[inside:self.at]
            else:
                said += _plain(found[0])
        return said


def _plain(text: str) -> str:
    """A text without the signs that keep the next one from its meaning."""
    return _ESCAPED.sub(lambda one: _SIGNS.get(one[1], one[1]) if one[1] else '"', text)
