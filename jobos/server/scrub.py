"""What is left out of the words that stood on the recorded screens: a key, a token, the number of a
card or of an account, and a password behind its name or in an address.

`cleaned` is given the lines of one picture and gives them back with a mark such as
`[key left out]` in the place of each of these. The words around it stay. Every line goes through it
before the records keep it (`screen_text.Texts.write`), and no other module knows a form.

The form of a key is what its maker says of it: how it begins, which signs follow and how many.
Nothing is left out for looking like chance alone. The identifier of a commit, the hash of a file
and the number of an order do so too, and they are what a person searches for. So a password that
stands somewhere without its name is not found. Beside or below the name of a key, where no sign
says that a value follows, its looks count as well (`_is_key`).

People seldom write `password=...`. They say it in a sentence, or put it below its name or into a
command. Such lines speak of passwords as often without giving one: `password reset`, `Pass: 14`. So
what follows has to look like one there (`_is_password`). A word of small letters does not, and it
counts only where a line of a form has nothing else behind the name and its colon (`_is_phrase`).

A recognizer misreads such text, because there is no word in it that would help. This is what the
two built-in ones (`text_engines`) did with pictures of an editor, a terminal and a page of the web,
and what the forms do about it:

- They take `O` for `0`, and `I`, `l` and `1` for each other. So a beginning is found with any of
  them (`_alike`), and an account number is tried with these signs put right (`_accounts`).
- They read `_` as a blank or a period, in a beginning (`_alike`) and further on (`_end`).
- A long key fills its line and goes on in the next one. A line of another window can come between
  the two, and so can the number that an editor gives to a line (`_found`). What goes on there has
  no beginning by which it could be known. It is taken for more of the key where it is as mixed as
  no word, no name of a file and no identifier is (`_mixed`).
- Tesseract also reads `0` as `@`, puts blanks into a key (`_end`), into a password and behind the
  `:` of an address (`_ADDRESS`), and loses the dashes around a private key (`_FRAME`). It can lose
  the first letter of a line and take a small letter for a capital one. Nothing is done about that,
  and a key whose beginning is misread in this way is not found.
"""

from __future__ import annotations

import functools
import itertools
import re
from typing import Callable, Collection, Iterable, Iterator, NamedTuple

FORMS = 5
"""The number of the forms. Whoever has more left out raises it by one, and the server then goes
over the lines that it keeps already (`screen_text.Texts.renew`)."""

KEY, TOKEN, PASSWORD, CARD, ACCOUNT, VARIABLE = KINDS = (
    "key", "token", "password", "card number", "account number", "variable")

SHORT = 8
"""How many signs the value behind a name has at the least, and more of a key in another line."""

LONG = 16
"""How many signs a key has at the least where nothing but its name stands beside or above it."""

APART = 3
"""How many lines in a row can come between two parts of one key, or between it and its name."""

BELOW = 5
"""How many lines can come between the name of a password and the password that stands below it."""

PIECES = 3
"""How many pieces of a key are looked at in its line for one that tells that it goes on."""

LONGEST = 1000
"""How many signs behind a quotation mark are looked at for the one that closes it."""

MOST = 128
"""How many signs a password has at the most where its looks have to tell that it is one."""

BLOCK = 3
"""How many lines of a private key tell what they are where neither of its two frames is there."""

_MARK = re.compile(rf"\[(?:{'|'.join(KINDS)}) left out\]")

_GONE = "\x1f"
"""What stands for each sign of a mark while a line is looked at. It counts as a blank and is no
sign that a recognizer gives, so no form goes across a mark."""


class Form(NamedTuple):
    """What something was taken for. `name` tells the forms apart, and `kind` is what the mark
    says."""

    name: str
    kind: str


Span = tuple[int, int, Form]
"""Where something begins and ends in its line, and what it was taken for."""


def cleaned(lines: Iterable[str], known: Collection[str] = ()) -> list[str]:
    """The lines of one picture, in their order, with a mark in the place of what is secret in them.
    `known` are values that are left out wherever they stand exactly as they are.

    As many lines come out as go in. What came out goes through another time unchanged, because the
    lines are looked at until nothing more is found. Each time there is less in which it could be.
    """
    lines = list(lines)
    known = [value for value in known if value]
    while True:
        found = _found(lines, known)
        if not any(found):
            return lines
        lines = [_marked(line, spans) for line, spans in zip(lines, found)]


def unmarked(text: str) -> str:
    """`text` without the marks, which are no words of the screen."""
    return _MARK.sub(" ", text)


def _marked(line: str, spans: list[Span]) -> str:
    """The line with a mark for each span, and with one for spans that touch each other. That says
    what the first of them in the list was taken for."""
    joined: list[tuple[int, int, int]] = []
    for begin, end, number in sorted((begin, end, number)
                                     for number, (begin, end, _) in enumerate(spans)):
        if joined and begin <= joined[-1][1]:
            begin, its_end, other = joined.pop()
            end, number = max(end, its_end), min(number, other)
        joined.append((begin, end, number))
    made, at = "", 0
    for begin, end, number in joined:
        made += f"{line[at:begin]}[{spans[number][2].kind} left out]"
        at = end
    return made + line[at:]


# What a recognizer makes of a sign

# Tesseract reads a capital I as T too.
_ALIKE = {**dict.fromkeys("Il1", "[Il1T]"), **dict.fromkeys("O0Q", "[O0Q]"), "_": "(?:_ ?|[ .])"}

_THREE_KINDS = re.compile(r"(?=[^A-Z]*[A-Z])(?=[^a-z]*[a-z])(?=[^0-9]*[0-9])")
_TURN = re.compile(r"[A-Z](?=[a-z0-9])|[a-z](?=[A-Z0-9])|[0-9](?=[A-Za-z])")


def _alike(text: str) -> str:
    """A pattern for `text` as it is written and as a recognizer reads it."""
    return "".join(_ALIKE.get(sign, re.escape(sign)) for sign in text)


def _mixed(text: str) -> bool:
    """Whether `text` can be a part of a key by itself: capitals, small letters and digits, which
    change from one kind to another at every fourth sign or more often. In a key that was made by
    chance they do so at more than every second."""
    return (len(text) >= SHORT and _THREE_KINDS.match(text) is not None
            and 4 * len(_TURN.findall(text)) >= len(text))


# The name of a file. A key can have a period too, and capitals beside small letters behind it.
_FILE = re.compile(r".*\.(?:[a-z0-9]{2,5}|[A-Z0-9]{2,5})\W*")


def _is_key(text: str, least: int = LONG) -> bool:
    """Whether `text` is the key where no sign says so: below a name, or behind it with a blank in
    between. The name of a product can be mixed as well, and is shorter. One of small letters and
    digits alone stays, because it cannot be told from the identifier of a commit."""
    return len(text) >= least and _mixed(text) and _FILE.fullmatch(text) is None


# Keys that begin as their makers say

class _Key(NamedTuple):
    """`begins` has the beginnings, with `|` between them, `signs` the signs that follow, as a
    pattern has them, and `least` how many of these a key has at the least. They also have to
    satisfy `sure`. `more` tells what can be a part of it in another line."""

    form: Form
    begins: str
    signs: str
    least: int
    sure: Callable[[str], object] = bool
    more: Callable[[str], object] = _mixed


_KEYS = (
    _Key(Form("aws", KEY), "AKIA|ASIA|ABIA|ACCA", "A-Z0-9l", 15, lambda rest: len(rest) <= 17),
    _Key(Form("github", KEY), "ghp_|gho_|ghu_|ghr_", "A-Za-z0-9", 32),
    _Key(Form("github", KEY), "ghs_", "A-Za-z0-9_.-", 32),
    _Key(Form("github", KEY), "github_pat_", "A-Za-z0-9_", 32),
    _Key(Form("gitlab", KEY), "glpat-|gloas-|gldt-|glrt-|glrtr-|glcbt-|glptt-|glft-|glimt-"
                              "|glagent-|glwt-|glsoat-|glffct-|glhcat-|gljsrt-",
         "A-Za-z0-9_.-", 18),
    # The last part of some of these is hexadecimal. A piece of it has another length than an
    # identifier or the hash of a file, and it is no number.
    _Key(Form("slack", KEY), "xoxb-|xoxp-|xoxe-|xapp-|xwfp-", "A-Za-z0-9-", 20,
         more=lambda more: _mixed(more) or (len(more) not in (32, 36, 40, 64, 128) and re.fullmatch(
             "(?=[0-9-]*[a-f])[0-9a-f-]{8,}", more))),
    _Key(Form("stripe", KEY), "sk_live_|sk_test_|rk_live_|rk_test_|whsec_", "A-Za-z0-9+/", 20),
    _Key(Form("anthropic", KEY), "sk-ant-", "A-Za-z0-9_-", 20),
    _Key(Form("openai", KEY), "sk-proj-|sk-svcacct-|sk-admin-", "A-Za-z0-9_-", 20),
    _Key(Form("openai", KEY), "sk-", "A-Za-z0-9", 32),
    _Key(Form("google", KEY), "AIza", "A-Za-z0-9_-", 32),
    _Key(Form("google", KEY), "AQ.", "A-Za-z0-9_-", 32, _mixed),
    _Key(Form("npm", KEY), "npm_", "A-Za-z0-9", 32),
    _Key(Form("pypi", KEY), "pypi-", "A-Za-z0-9_-", 40, _mixed),
    _Key(Form("hugging face", KEY), "hf_", "A-Za-z0-9", 30),
    # A signed token has three parts in base64, and the first is an object of JSON.
    _Key(Form("signed token", TOKEN), "eyJ", "A-Za-z0-9_.-", 14,
         re.compile(r"[\w-]{8,}\.[\w-]{4}").match),
)

_BEGINS = re.compile("(?<![A-Za-z0-9])(?:" + "|".join(
    f"(?P<k{number}>{'|'.join(map(_alike, key.begins.split('|')))})"
    for number, key in enumerate(_KEYS)) + ")")
_SIGNS = {key.signs: re.compile(f"[{key.signs}]*") for key in _KEYS}

# More of a key, at the beginning of another line or behind a sign that no key has. What follows it
# is a blank, or closes or opens something. The name in a line such as `name: value` has another
# sign there. The bound is more than a line of a screen holds. Without it a line of beginnings alone
# would be read to its end for each of them.
_BLANKS = re.compile(r"[^\S\x1f]*")
_MORE = re.compile(r"[\w.+/~-]{1,500}+={0,2}+(?![^\s\"'`,;()<&\]}\\])")
_WORD = re.compile(r"[a-z]{2,}")
_ODD = re.compile(r"[^\w\"'`:=&,;()<>\[\]{}/\\\x1f]")


def _end(line: str, at: int) -> int:
    """Where a key ends whose signs up to `at` were read. A sign in its middle that was read as a
    blank, or as one that no key has, does not end it. Neither do two pieces that are not mixed,
    where one that is follows them and none of the two is a word."""
    reach, passed = at, 0
    while passed < PIECES and _ODD.match(line, reach) and (more := _MORE.match(line, reach + 1)):
        reach, passed = more.end(), passed + 1
        if _mixed(more[0]):
            at, passed = reach, 0
        elif _WORD.fullmatch(more[0]):
            break
    return at


class _Start(NamedTuple):
    """What begins like a key: where it does and where it ends in its line, its form, what follows
    its beginning, and whether that is enough for a key."""

    begin: int
    end: int
    key: _Key
    rest: str
    whole: bool


def _keys(line: str) -> Iterator[_Start]:
    """Every key of a line, and what may be one that is cut by the end of the line."""
    at = 0
    while begins := _BEGINS.search(line, at):
        key, first = _KEYS[int(begins.lastgroup[1:])], begins.end()
        at = _end(line, _SIGNS[key.signs].match(line, first).end())
        if at < len(line) and line[at - 1] == ".":
            at = max(first, at - 1)     # the end of a sentence
        rest, behind = line[first:at], line[at:at + 1]
        whole = (len(rest) >= key.least and bool(key.sure(rest))
                 and not (behind.isascii() and behind.isalnum()))
        if whole or at == len(line):
            yield _Start(begins.start(), at, key, rest, whole)
        else:
            at = first


# A private key in its block

_PRIVATE = Form("private key", KEY)
_FRAME = re.compile(r"(?:^|-)(?:(?P<begins>BEG[Il1]N)|END) [A-Z0-9 ]{0,30}PR[Il1]VATE KEY"
                    r"(?: BL[O0]CK)?-*")
_BASE64 = re.compile(r"[A-Za-z0-9+/@\\]{8,}={0,2}")
_IN_PIECES = re.compile(r"(?!.*\b[a-z]{4,}\b)[A-Za-z0-9+/@]+(?: [A-Za-z0-9+/@]+)*={0,2}")
_LAST = re.compile(r"(?:[A-Za-z0-9+/]{4})*(?:[A-Za-z0-9+/]{3}=|[A-Za-z0-9+/]{2}==)")


def _of_a_block(line: str, begin: int, end: int) -> Iterator[Span]:
    """What stands of a private key in a line between `begin` and `end`. A file of settings can have
    the whole block in one line, with `\\n` for the ends of its lines."""
    parts = [part.span() for part in _BASE64.finditer(line, begin, end) if _mixed(part[0])]
    if parts and (whole := _IN_PIECES.fullmatch(line, begin, end)):
        parts = [whole.span()]
    if last := _LAST.fullmatch(line, begin, end):
        parts.append(last.span())
    for part in parts:
        yield *part, _PRIVATE


def _private_keys(lines: list[str]) -> Iterator[tuple[int, Span]]:
    """The lines of private keys, each with its number: everything of such a key between the line
    that begins its block and the one that ends it. Where one of the two is not on the screen, that
    goes from the other one on until more than `APART` lines in a row have nothing of a key."""
    frames = [(number, frame) for number, line in enumerate(lines) if "KEY" in line
              for frame in _FRAME.finditer(line)]
    for before, behind in itertools.pairwise([None, *frames, None]):
        begins = before is not None and before[1]["begins"] is not None
        ends = behind is not None and behind[1]["begins"] is None
        if not begins and not ends:
            continue
        first, begin = (before[0], before[1].end()) if before else (0, 0)
        last, end = (behind[0], behind[1].start()) if behind else (len(lines) - 1, None)
        numbers, without = range(first, last + 1), -1       # the line of the frame counts for none
        for number in numbers if begins else reversed(numbers):
            line = lines[number]
            parts = [*_of_a_block(line, begin if number == first else 0,
                                  len(line) if number != last or end is None else end)]
            yield from ((number, part) for part in parts)
            without = 0 if parts or _GONE in line else without + 1
            if without > APART and not (begins and ends):
                break


_WHOLE_LINE = re.compile(r"\s*(?P<part>[A-Za-z0-9+/]{60,76}={0,2})\s*")


def _blocks(lines: list[str]) -> Iterator[tuple[int, Span]]:
    """The lines of a private key of which a pager shows the middle alone: `BLOCK` whole ones or
    more, with up to `APART` other lines between two of them. A certificate and a picture have such
    lines too, and nobody searches for these."""
    block: list[tuple[int, Span]] = []
    for number, line in enumerate(lines):
        whole = _WHOLE_LINE.fullmatch(line)
        if block and (number - block[-1][0] > APART + 1 or _FRAME.search(line)):
            yield from block if len(block) >= BLOCK else ()
            block = []
        if whole and _mixed(whole["part"]):
            block.append((number, (*whole.span("part"), Form("block of a key", KEY))))
    yield from block if len(block) >= BLOCK else ()


# The value behind a name

# These names of a password are words of every day as well: the key to something, a word, a motto,
# the code of something. `pass` is one too, and in a chat it is mostly a password.
_OF_EVERY_DAY = (r"(?<!palabra )(?<!palabras )c[l1i]ave|par[o0]la(?: d['\u2019][o0]rdine)?"
                 r"|has[l\u0142][o0]"
                 # In Turkish the end of the word says whose password it is.
                 r"|(?:par[o0]la|[s\u015f][il1]fre)(?:[mn]|s[i\u0131]|[mn][i\u0131]z)?")
_NAMES = {
    PASSWORD: r"passw[o0]rd|passwd|passphrase|passc[o0]de|pwd|(?<=[_-])pass"
              # In German, French, Spanish, Dutch, Portuguese, Italian, Polish and Turkish. Some
              # of these stand at the end of other words, so no letter may be in front of them.
              r"|(?:passw|kennw)[o0]rt|m[o0]t de passe|c[o0]ntrase[n\u00f1]a|wachtw[o0]{2}rd"
              rf"|palavra[ -]passe|(?<![^\W_])(?:mdp|senha|{_OF_EVERY_DAY})",
    TOKEN: r"t[o0]ken|(?P<header>auth[o0]r[il1]zat[il1][o0]n)",
    KEY: r"(?:ap[il1]|access|secret|pr[il1]vate|auth|acc[o0]unt|master|s[il1]gn[il1]ng"
         r"|encrypt[il1][o0]n)[_ .-]?key|secret"}
_CALLS = ("pass", "pw", "kennw", "mdp", "ntrase", "clave", "c1ave", "ciave", "wachtw", "senha",
          "parol", "par0l", "hasl", "has\u0142", "fre")
_HINTS = (*_CALLS, "token", "t0ken", "secret", "key", "auth")

# Between the two stand `=`, `:` or `>`, the signs that close the name, and those that open the
# value. A recognizer can give a wide `:`. Behind an option of a command stands a blank alone, and
# so it can in a row of a page.
_NAMED = re.compile(
    "(?i)(?:" + "|".join(f"(?P<{kind}>{names})" for kind, names in _NAMES.items()) + ")"
    r"""(?:(?P<sign>\\?["'`\u201d\u2019\]]{0,2} ?[=:\uff1a>]{1,3} ?)| ++)"""
    r"""(?:[bfru]{0,2}\\?(?P<quote>["'`\u201c\u2018]))?"""
    r"""(?P<scheme>(?:bearer|bas[il1]c|t[o0]ken|d[il1]gest|ap[il1]key) )?""")
_CLOSING = {"\u201c": "\u201d", "\u2018": "\u2019"}
_CREDENTIALS = re.compile(r"[\w.~+/-]+=*")

# Without quotation marks a value goes up to the next blank. In the address of a page and in the
# settings of a connection another name can follow without one, and in XML what closes the name.
_VALUE = re.compile(r"(?:(?![&;]\w[\w ]{0,20}=|</)\S)*")

# What stands in the place of a value: `$NAME`, `${NAME}`, `<password>`, `{{ name }}`, `your-key`.
_REFERENCE = re.compile(r"\$[({]|\{[{%]|\w?\{[\w.]+(?:[(\[!:}]|$)|[$%*]\w+%?$"
                        r"|[<{(\[][\w$. -]+[>})\]]*$|(?i:your)[_ -]|[A-Za-z][\w+.-]*://")
_HIDDEN = re.compile(r"\*{3}|[*#]{5}|\.{3}|[\u00b7\u2022\u25cf\u2026]")
_NUMBER = re.compile(r"(?=.*\D)[\d.,:/+TZ-]+")
_DIGIT = re.compile(r"\d")
_PATH = re.compile(r"(?:~|\.{0,2})/[\w./ -]*|[A-Za-z]:\\.*")
_MEMBER = re.compile(r"\$?[A-Za-z_]\w*(?:(?:\??\.|->|::)[A-Za-z_]\w*)+!?")
_CALL = re.compile(r"\$?[A-Za-z_](?:\w*(?:(?:\??\.|->|::)[A-Za-z_]\w*)+|\w{2,})[(\[)]")
# `getenv("NAME")`, `read_password()`, `settings.get(name)`: more than a parenthesis tells these
# from a password that has one in it.
_READS = re.compile(r"\$?[A-Za-z_]\w*+(?:(?:(?:\??\.|->|::)[A-Za-z_]\w*+)++\("
                    r"|(?:(?:\??\.|->|::)[A-Za-z_]\w*+)*+(?:[(\[][\"'`]|\(\)))")
_JOINS_WORDS = re.compile(r"[_.'\u2019@:&/-]+")
_HUMP = re.compile(r"[a-z](?=[A-Z])|[A-Z](?=[a-z])")


def _is_name(text: str, kind: str) -> bool:
    """Whether `text` is an ordinary word, or some that are joined as in the name of a variable.
    Letters that change between small and capital ones more often than at every third are none. A
    key or a token is no word, so numbers can stand between the words where one of these is named.
    """
    words = [word for word in _JOINS_WORDS.split(text) if word]
    return (3 * len(_HUMP.findall(text)) <= len(text) and any(map(str.isalpha, words))
            and all(word.isalpha() or word.isdigit() and kind != PASSWORD for word in words))


def _is_value(value: str, kind: str, certain: bool) -> bool:
    """Whether what stands behind a name of this kind is the value that the name speaks of.

    It is none where it is shorter than `SHORT`, or where it hides or replaces the value (stars,
    `<password>`, `$NAME`). Nor is it one where it is a part of a program that gets the value from
    somewhere (`read(...)`, `settings.password`), a path, an address, a time, or a number with
    periods. An ordinary word is mostly the name of a variable or the next word of a sentence, and
    counts where this is `certain` to be a value.
    """
    if (len(value) < SHORT or len(set(value)) < 3 or _HIDDEN.search(value)
            or _NUMBER.fullmatch(value)):
        return False
    if " " in value:        # a sentence, or a value into which a blank was read
        parts = value.split()
        return any(_mixed(part) or len(parts) == 2 and _DIGIT.search(part) is not None
                   and _is_value(part, kind, False) for part in parts)
    if _mixed(value):
        return True
    if _REFERENCE.match(value) or _PATH.fullmatch(value) or _MEMBER.fullmatch(value):
        return False
    return certain or not _CALL.match(value) and not _is_name(value, kind)


_EVERY_DAY = re.compile(rf"(?i){_OF_EVERY_DAY}|(?:(?<=\bthe )|(?<=\ble ))secret")
# Such a word names a password where it is the label of a field: it begins its line or its part of
# it, or has a capital letter there as in a row of fields, and its sign or nothing stands behind it.
_OF_A_FIELD = re.compile(rf"(?:(?<!\w )|(?=[A-Z\u015e][a-z\u015f\u0131]))(?i:{_OF_EVERY_DAY})"
                         r"s? ?[\"'\u201d\u2019*`]{0,2} ?(?:[:=\uff1a]|$)")


def _tells(line: str, at: int, value: str = "") -> bool:
    """Whether the name that begins at `at` in its line is enough for `value` to be a password. In a
    sentence with a word of every day it is not where the value has letters alone. The name of a
    product can have a capital letter behind a small one as well."""
    return (_EVERY_DAY.match(line, at) is None or _OF_A_FIELD.match(line, at) is not None
            or not _ENDS.sub("", value).isalpha())


# The name of a key alone in its line or at the end of it, as the label of a field, without a sign
# behind it that would ask for the value.
_LABEL = re.compile(rf"(?i)\W{{0,3}}(?:[\w'\u2019/-]{{1,40}} ){{0,9}}(?:(?P<{TOKEN}>t[o0]ken)"
                    rf"|(?P<{KEY}>{_NAMES[KEY]}))s?(?: ?\([^()]{{1,40}}\))?\W{{0,2}}")


def _named(line: str) -> Iterator[Span]:
    """The values behind names that say what they are. Where a name ends the line, the value can
    stand in the next one, and an empty span at the end says so."""
    small = line.lower()
    if not any(hint in small for hint in _HINTS):
        return
    at = 0
    while named := _NAMED.search(line, at):
        begin, sign = named.end(), named["sign"]
        kind = next(kind for kind in _NAMES if named[kind])
        beside = sign is None and line[line.rfind(" ", 0, named.start()) + 1] != "-"
        if beside and not _is_key(_VALUE.match(line, begin)[0]):
            at = named.end(kind)
            continue
        quote, end = named["quote"], -1
        if quote:
            end = line.find(_CLOSING.get(quote, quote), begin, begin + LONGEST)
        quoted = end >= 0
        if not quoted:
            end = _VALUE.match(line, begin).end()
        at = max(end, begin)
        value = line[begin:end].rstrip("\\" if quoted else "\"'`,;:.?)]}>\\")
        if named["scheme"] or named["header"]:
            certain = _CREDENTIALS.fullmatch(value) is not None and not value[1:].islower()
        else:
            # Behind a name in capitals and its `=` nothing but a value can follow, or what reads it
            # from somewhere. A person makes a password of a word, and no program makes a token of
            # one.
            certain = kind != TOKEN and (quoted or sign == "=" and named[kind].isupper()
                                         and _READS.match(line, begin) is None)
        if begin == len(line) and sign:
            yield begin, begin, Form(f"name of a {kind}", kind)
        elif (_GONE not in value and _is_value(value, kind, certain)
              and _tells(line, named.start(kind), value)):
            yield begin, begin + len(value), Form(f"name of a {kind}", kind)


# The password behind its name as a person writes it, in a chat, in notes and in a form

# `pw` and `pass` are words of their own. `pass` is a verb and the result of a test as well.
_NOUN = rf"(?:{_NAMES[PASSWORD]}|(?<![^\W_])pw)s?"
_CALLED = rf"(?:{_NOUN}|(?<![^\W_])pass)"


def _for(words: str) -> str:
    return (rf"(?: ?\([^()]{{1,40}}\))?(?: (?:{words})(?:(?<=['\u2019])| )"
            r"(?:[^.:=!?]|\.(?=\w)){1,60}?)?")


# What the password is for stands behind one of these.
_PREPOSITIONS = (r"for|of|to|on|at|in|from|f\u00fcr|von|zu[mr]?|pour|d[eu]|para|per|di|voor|van|do"
                 r"|dla")
_FOR = _for(_PREPOSITIONS)
# So it does behind these in a sentence of another language than English. One that can also follow
# such a name in English, and a single letter, count only right behind a name of their own language.
_WHOSE = _for("|".join((
    _PREPOSITIONS,
    r"f\u00fcrs|vom|im|am|beim|auf",                                            # German
    r"des|aux?|sur|[dl]['\u2019]",                                              # French
    r"del|en|al",                                                               # Spanish
    r"d[ao]s?|em|pr[ao]|(?:(?<=senha )|(?<=passe ))n[ao]s?",                    # Portuguese
    r"dei|degli|dell[aeo]|nel(?:l[ao])?|all[ao]|(?:dell|nell|all)['\u2019]",    # Italian
    r"op",                                                                      # Dutch
    r"na|(?<=[l\u0142][o0] )[wz]")))                                            # Polish
# In Turkish there is no word for `is`, and `now` stands in its place.
_IS = (r"is|ist|lautet|hei(?:\u00df|ss)t|est|es|\u00e9|\u00e8|luidt|jest|brzmi"
       r"|[s\u015f]imdi|art[i\u0131]k")
_NOW = (r"(?: (?:now|still|jetzt|nun|ab sofort|maintenant|d[e\u00e9]sormais|ahora|agora|[o0]ra"
        r"|adesso|nu|teraz))?")
# In Polish `to` is the word for `is`.
_POLISH = rf"(?<![^\W_])has[l\u0142][o0]{_WHOSE}{_NOW} to{_NOW}"

# What stands between the name and the password: a sign, `is`, a dash or a blank. In front of the
# first two can stand what the password is for.
_SAID = re.compile(
    rf"(?i)(?:{_POLISH}(?: ?[:=\uff1a] ?| )"
    rf"|(?:{_NOUN}|(?<![^\W_])(?P<result>pass))[\"'\u201d\u2019*`]{{0,2}}{_WHOSE}{_NOW}"
    r"(?:(?<!pass) ?[:=\uff1a]{1,2}\*{0,2} ?|(?<=pass)(?:[:=\uff1a]\*{0,2} ?| = )"
    rf"| (?:{_IS}|(?:was |has been )?(?:set|changed|reset) to){_NOW}"
    r"(?: ?[:=\uff1a] ?| )|(?P<dash> (?:->?|[\u2013\u2014\u2192]) ))"
    rf"|(?:set|change) (?:\w{{1,20}} ){{0,2}}{_NOUN} to "
    rf"|{_NOUN}(?P<blank> )(?=[\"'`\u201c\u2018]?(?:[^\W_]|[!#$%&*+?@~])))"
    r"(?P<quote>[\"'`\u201c\u2018])?")
# `Change password - ...` is the title of a page.
_OF_A_PAGE = re.compile(r"(?i)\W*(?:forgot|lost|reset|change|set)\b")
# `login admin / ...`: the name of the user stands between. The other words also begin the path of a
# page, as in `user stories / ...`.
_LOGIN = re.compile(
    r"(?i)(?:log[ -]?in|credentials?|creds?|(?P<path>user(?:[ -]?name)?|account|access"
    rf"|{_CALLED}))(?:[:=]|(?: [\w-]{{1,40}}){{0,3}}:?) [\w.@+\\-]{{1,60}} / ")

_ENDS = re.compile(r"^\W+|\W+$")
_CAPITAL_INSIDE = re.compile(r"[a-z][A-Z]")
_PARTS = re.compile("[A-Z]?[a-z]+|[A-Z]+")
# One of these is a part of most names that variables and classes have for a password.
_OF_A_PROGRAM = frozenset("""
auth buffer dialog entry error field file get hash hashed input key label manager name pass passwd
password prompt pwd string str text token type user username value
""".split())
_OF_A_TEST = re.compile(r"(?i:(?:.*[_./:-])?tests?[_./:-].*|.*[_./-]tests?)|[Tt]est[A-Z]\w*")
_JOINED = re.compile(r"[\w./:-]*[_./:-][\w./:-]*")
_MARKUP = re.compile(r"[\u00ab\u00bb\u201c-\u201f\u2018-\u201b\u2013\u2014<>\\]|=[\"']|&\w+;"
                     r"|\{[\w.]+\}")
# What has a digit or a sign too: an address of mail, the prompt of a terminal, a computer, a page
# or a file by its name, a version, the number of a thing, the name of a person with a time behind
# it, a measure, an option, and a program that keeps passwords.
_ORDINARY = re.compile(
    r"[\w.+-]+@[\w.-]+(?::.*)?|(?:[\w~()+-]+\.)+[A-Za-z]\w{0,4}(?::\d+)?(?:/.*)?"
    r"|(?:[\w-]+\.){2,}[A-Za-z]\w*(?::\d+)?(?:/.*)?|[A-Za-z]{0,10}[ /-]?v?\d+(?:\.\d+)+[\w.+-]*"
    r"|[A-Z]{1,6}-?\d+(?:-\d+)*|[A-Za-z]+\d{1,2}[:.]\d\d(?:[AaPp][Mm])?"
    r"|\W?\d[\d.,:/x\u00d7-]*\W?[A-Za-z]{0,3}|-.*|1Password\d?")

# The hash of a file, and an identifier.
_HASH = re.compile(r"(?i)(?:\w{1,8}:)?(?:[0-9a-f]{32}(?:[0-9a-f]{8}|[0-9a-f]{32}|[0-9a-f]{96})?"
                   r"|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})")


def _is_password(text: str, alone: bool = False) -> bool:
    """Whether `text` looks like a password by itself: it has a digit or a sign inside, or a capital
    behind a small letter. A sign at one of its ends can be that of a sentence. `alone` says that
    nothing around it tells that a password stands there, and then nothing else that has a digit or
    a sign counts."""
    if (not SHORT <= len(text) <= MOST or not any(map(str.isalnum, text))
            or _MARKUP.search(text)):
        return False
    inside = _ENDS.sub("", text)
    if _JOINS_WORDS.sub("", inside.replace("=", "-")).isalpha():
        return (inside.isalpha() and _CAPITAL_INSIDE.search(inside) is not None
                and _REFERENCE.match(text) is None
                and _OF_A_PROGRAM.isdisjoint(map(str.lower, _PARTS.findall(inside))))
    return _is_value(text, PASSWORD, False) and (not alone or _HASH.fullmatch(text) is None and (
        _mixed(text) or _ORDINARY.fullmatch(text) is None))


def _is_common(text: str) -> bool:
    """Whether the names of products, tests, branches and pages look like this password too: letters
    alone, or words and numbers that are joined."""
    return text.isalpha() or _JOINED.fullmatch(text) is not None and not _mixed(text)


def _password(line: str, begin: int, quote: str | None = None) -> str:
    """What can be a password in a line from `begin` on: all up to the sign that closes `quote`, or
    up to the next blank without what closes it, where that is not longer than `MOST`."""
    end = line.find(_CLOSING.get(quote, quote), begin, begin + MOST + 1) if quote else -1
    if end >= 0:
        value = line[begin:end].rstrip(" ")
        return value if _GONE not in value else ""
    value = _VALUE.match(line, begin, begin + MOST + 1)[0]
    return value.rstrip("\"'`,;:.?)]}>\\\u201d\u2019") if len(value) <= MOST else ""


def _said(line: str) -> Iterator[Span]:
    """The passwords behind their names in the ways that `_named` does not know."""
    small = line.lower()
    if any(call in small for call in _CALLS):
        for said in _SAID.finditer(line):
            value, result = _password(line, said.end(), said["quote"]), said["result"]
            if (_is_password(value, alone=bool(said["blank"] or said["dash"]))
                    and _tells(line, said.start(), value)
                    and not (said["dash"] and _OF_A_PAGE.match(line))
                    and not (result and (_OF_A_TEST.fullmatch(value)
                                         or result.isupper() and _is_common(value)))):
                yield said.end(), said.end() + len(value), Form("said of a password", PASSWORD)
        if (words := _WORDS.match(line)) and _is_phrase(words["words"]):
            yield *words.span("words"), Form("words as a password", PASSWORD)
    if " / " in line:
        for login in _LOGIN.finditer(line):
            if (_is_password(value := _password(line, login.end()), alone=True)
                    and not (login["path"] and _is_common(value))):
                yield login.end(), login.end() + len(value), Form("said of a login", PASSWORD)


# A line of a form or of settings that has nothing but words behind the name.
_PLAINLY = r"(?:passw[o0]rd|passphrase|passc[o0]de|pwd|pw)"
_WORDS = re.compile(
    rf"(?:\W{{0,3}}|[^:=]{{0,40}}[^\w.:=])(?i:{_PLAINLY}{_FOR})"
    r": (?P<words>[A-Z]{2,}|[A-Za-z][a-z]+(?:[ -][A-Za-z][a-z]+){0,7})$")
_SMALL = re.compile(r"[\s|]*(?P<words>[a-z]+(?:[ -][a-z]+){0,7})\s*")
# Where one of these is among the words, something is said of a password, or a button has them.
_PLAIN = frozenset("""
a about access account active after again all already an and any are as ask at authentication be
been before blank by can cancel cannot change changed characters check choose click confirm
confirmed contact continue copied copy create created current default denied disabled do does done
eight empty enabled encrypted enter entered error expired expires failed failure field for forgot
forgotten from generated given had has have help here hidden hide if in incomplete incorrect input
invalid is it its keep last least leave letters log login match may message minimum missing must my
need needed never new no none not nothing null of off ok on one only optional or our password please
protected provided read recovery register remember removed repeat required reset same saved secret
sent set should show sign since so string successful successfully text than that the their them then
there they this to too two undefined unchanged unknown until updated use used user username using
valid value verified visible was weak what when where which who will with without wrong you your
""".split())


def _is_phrase(text: str) -> bool:
    """Whether words alone can be a password: `SHORT` signs or more, no word of one or two letters
    and none by which people say something of a password."""
    words = re.split("[ -]", text.lower())
    return len(text) >= SHORT and min(map(len, words)) > 2 and _PLAIN.isdisjoint(words)


# The password in a command

class _Command(NamedTuple):
    """`option` is a pattern for what stands in front of the password where one of `programs` is
    given it. To most other programs the same option means something else."""

    programs: str
    option: str


_COMMANDS = (
    _Command(r"mysq[l1Ii](?:dump|admin|import|show|check)?|mariadb(?:-dump|-admin|-import)?"
             r"|7z[arz]?", r"-p"),
    _Command(r"(?:un)?rar", r"-h?p"),
    _Command(r"sshpass|mongo(?:sh|dump|restore|import|export)?|cqlsh"
             r"|(?:docker|podman|oc|az|helm registry) login", r"-p ?"),
    _Command(r"curl", r"(?:-[a-zA-Z]{0,8}[uU] ?|--(?:proxy-)?user[ =])[\"'\u2018\u201c]?"
                      r"[^\s:\"']{0,60}: ?"),
    _Command(r"https?", r"(?:-a |--auth[ =])[\"']?[^\s:\"']{0,60}:"),
    _Command(r"(?:redis|valkey)-cli", r"-a "),
    _Command(r"smbclient|smbget|rpcclient|net", r"(?:-U ?|--user[ =])[\"']?[^\s%\"']{0,60}%"),
    _Command(r"[l1I]dap(?:search|add|modify|delete|whoami|passwd)", r"-w ?"),
    _Command(r"sqlcmd|bcp|zip|unzip|ipmitool|mosquitto_(?:pub|sub)", r"-P ?"),
    _Command(r"lftp", r"-u ?[\"']?[^\s,\"']{0,60},"),
    _Command(r"[xw]freerdp3?", r"/p:"),
)
_PROGRAM = re.compile(r"(?<![\w.-])(?:" + "|".join(
    f"(?P<c{number}>{command.programs})" for number, command in enumerate(_COMMANDS))
    + r")(?:\.exe)?(?= )")
_OPTIONS = [re.compile(rf"(?<= )(?:{command.option})[\"'\u2018\u201c]?") for command in _COMMANDS]
_NEXT_COMMAND = re.compile(r" (?:\|\|?|&&) |; ")


def _commands(line: str) -> Iterator[Span]:
    """The passwords that a line gives to a program that it starts. A prompt can stand in front of
    the program, and so can one that starts it in its turn."""
    programs = [*_PROGRAM.finditer(line)] if " -" in line or " /p:" in line else []
    for program, behind in itertools.zip_longest(programs, programs[1:]):
        end = behind.start() if behind else len(line)
        if ends := _NEXT_COMMAND.search(line, program.end(), end):
            end = ends.start()
        for option in _OPTIONS[int(program.lastgroup[1:])].finditer(line, program.end(), end):
            quote = re.search("[\"'\u2018\u201c]|$", option[0])[0]
            if _is_password(value := _password(line, option.end(), quote)):
                yield (option.end(), option.end() + len(value),
                       Form("password of a command", PASSWORD))


# The password in a line below its name

# A label or some words that end with the name, or a sentence with it that ends in a colon, a
# question mark or `is`.
_ASKED = re.compile(
    rf"(?i)(?:^\W{{0,3}}(?:[\w'\u2019/-]{{1,40}} ){{0,9}}(?P<ends>{_NOUN})"
    rf"(?: ?\([^()]{{1,40}}\))?\W{{0,2}}"
    rf"|(?P<within>{_CALLED}){_WHOSE}{_NOW}(?: ?[:\uff1a?]| (?:{_IS}){_NOW})"
    rf"|(?P<polish>{_POLISH}))$")
_PLAINLY_ASKED = re.compile(rf"(?i){_PLAINLY}{_FOR} ?[:\uff1a]$")
# A program that asks in a terminal does not show the answer, and the lines below are what it says
# next.
_PROMPT = re.compile(r"(?i)\[sudo\]|['\u2019]s passw|(?:password|passphrase) for (?:key )?['\"/]")
# The edge of the field in which it stands can have been read as a stroke.
_ALONE = re.compile(r"[\s|\"'\u201c\u2018`]*(?P<value>[^\s|@][^\s\"'`]*?[^\s,;{\"'`])"
                    r"[\"'\u201d\u2019`]?\s*")
# A line that begins with a value which is hidden or left out already. A button can stand behind it.
_NOT_SHOWN = re.compile(r"[\s|\"'\u201c\u2018`]*(?:\x1f|(?:[*\u00b7\u2022\u25cf\u2026.] ?){4})")


def _below(lines: list[str]) -> Iterator[tuple[int, Span]]:
    """The passwords that stand alone in a line, each with its number, where a line before it ends
    with their name. In a page of several columns up to `BELOW` lines of the others stand between
    the two. A name has one value, and one that is hidden or left out already is one too."""
    waiting: list[tuple[int, bool, int]] = []
    for number, line in enumerate(lines):
        waiting = [asked for asked in waiting if number - asked[0] <= BELOW + 1]
        if waiting:
            alone, words, found = _ALONE.fullmatch(line), _SMALL.fullmatch(line), None
            if alone and _is_password(value := alone["value"], alone=True) and any(
                    _tells(lines[asked].rstrip(), at, value) for asked, _, at in waiting):
                found = alone.span("value")
            elif words and _is_phrase(words["words"]):
                # Up to three words can be the label of a button or a title in the next column.
                many = len(re.split("[ -]", words["words"])) > 3
                if any(plainly and (many or asked == number - 1) for asked, plainly, _ in waiting):
                    found = words.span("words")
            if found:
                yield number, (*found, Form("below its name", PASSWORD))
            if found or _NOT_SHOWN.match(line):
                waiting.pop(0)
        small, ends = line.lower(), line.rstrip()
        if (any(call in small for call in _CALLS) and (asked := _ASKED.search(ends))
                and not _PROMPT.search(ends) and not _OF_A_PAGE.match(ends)):
            waiting.append((number, _PLAINLY_ASKED.search(ends) is not None,
                            asked.start(asked.lastgroup)))


# The password in an address

# A recognizer can put a blank behind `:` and into the password. Then the name in front of it has no
# period, as that of a computer has, and no port and no sentence is taken for a password.
_ADDRESS = re.compile(r"[:\uff1a] ?//(?:[^\s/:\uff1a@]*[:\uff1a](?P<password>[^\s/]+)"
                      r"|[^\s/:\uff1a@.]*[:\uff1a] ?(?!\d+ )(?P<pieces>\w[^\s/]*(?: [^\s/]+)?) ?)@")


def _addresses(line: str) -> Iterator[Span]:
    for address in _ADDRESS.finditer(line):
        if not _REFERENCE.match(found := address[address.lastgroup]) and not _HIDDEN.search(found):
            yield *address.span(address.lastgroup), Form("address", PASSWORD)


# The numbers of cards and accounts

# How the numbers of the networks begin whose cards are used in many countries, by how many digits
# they have: Diners Club; American Express; Visa, Mastercard, Discover, JCB, UnionPay and Maestro;
# and the long ones of Visa and UnionPay.
_NETWORKS = {
    14: re.compile("30[0-59]|3[689]"), 15: re.compile("3[47]"),
    16: re.compile("4|5[1-5]|222[1-9]|22[3-9]|2[3-6]|27[01]|2720|6011|64[4-9]|65|35(?:2[89]|[3-8])"
                   "|62|50(?:18|20|38)|5893|6304|67(?:59|6[1-3])"), 19: re.compile("4|62")}
# One that a group of four digits stands before or behind is a part of something longer.
_CARD = re.compile(r"(?<![\w.,-])(?<!\D\d{4} )(?<!^\d{4} )"
                   r"(?:\d{4}(?:[ -]?\d{4}){3}(?:[ -]?\d{3})?|\d{4}[ -]?\d{6}[ -]?\d{4,5})"
                   r"(?!\w)(?![ -]\d{4}(?!\d))")

# How long an international account number is in each country that has them.
_LENGTHS = {country: length for length, countries in {
    15: "NO", 16: "BE", 18: "DK FI FK FO GL NL SD", 19: "MK SI", 20: "AT BA EE KZ LT LU MN XK",
    21: "CH HR LI LV", 22: "BG BH CR DE GB GE IE ME RS VA", 23: "AE GI IL IQ OM SO TL",
    24: "AD CZ ES MD PK RO SA SE SK TN VG", 25: "LY PT ST", 26: "IS TR",
    27: "BI DJ FR GR IT MC MR SM", 28: "AL AZ BY CY DO GT HN HU LB NI PL SV",
    29: "BR EG PS QA UA", 30: "JO KW MU YE", 31: "MT SC", 32: "LC", 33: "RU",
}.items() for country in countries.split()}
_COUNTRY = re.compile(r"(?<![A-Za-z0-9])([A-Z]{2})[0-9OQIl]{2}")
_ACCOUNTS = {length: re.compile(rf"[A-Z0-9l](?: ?[A-Z0-9l]){{{length - 1}}}(?![A-Za-z0-9])")
             for length in {*_LENGTHS.values()}}
_AS_DIGITS = str.maketrans("OQIlSB", "001158")
_AS_LETTERS = str.maketrans("0158l", "OISBI")


def _cards(line: str) -> Iterator[Span]:
    for card in _CARD.finditer(line):
        number = re.sub("[ -]", "", card[0])
        doubled = sum(sum(divmod(2 * int(digit), 10)) for digit in number[-2::-2])
        if _NETWORKS[len(number)].match(number) and not (
                doubled + sum(map(int, number[::-2]))) % 10:
            yield *card.span(), Form("card number", CARD)


def _accounts(line: str) -> Iterator[Span]:
    """The account numbers that pass their check, by which 97 divides them with a rest of 1. A
    number is tried as it was read, with a bank of letters alone, and with digits alone behind its
    country, because a recognizer takes the letters and the digits that are alike for each other."""
    for country in _COUNTRY.finditer(line):
        length = _LENGTHS.get(country[1])
        account = _ACCOUNTS[length].match(line, country.start()) if length else None
        if account is None:
            continue
        number = account[0].replace(" ", "")
        begins, bank, rest = country[1] + number[2:4].translate(_AS_DIGITS), number[4:8], number[8:]
        if any(int("".join(str(int(sign, 36)) for sign in tried + begins)) % 97 == 1 for tried in (
                (bank + rest).replace("l", "I"),
                bank.translate(_AS_LETTERS) + rest.replace("l", "I"),
                (bank + rest).translate(_AS_DIGITS))):
            yield *account.span(), Form("account number", ACCOUNT)


# What a caller knows

def _known(line: str, known: Iterable[str]) -> Iterator[Span]:
    for value in known:
        at = line.find(value)
        while at >= 0:
            yield at, at + len(value), Form("variable", VARIABLE)
            at = line.find(value, at + 1)


# All of it, for the lines of a picture

class _Cut(NamedTuple):
    """Something that can go on in the next lines, with what tells `more` of it by itself. `start`
    is None where what stood in its line was enough to tell what it is. Otherwise it is what began
    there like a key, and `line` the number of that line. `below` says that its name alone was
    there."""

    form: Form
    more: Callable[[str], object] = _mixed
    line: int = 0
    start: _Start | None = None
    below: bool = False

    def goes_on(self, more: str) -> bool:
        """Whether a line that begins with `more` has more of it."""
        if self.start is None:
            return bool(self.more(more))
        key, whole = self.start.key, self.start.rest + more
        return (len(whole) >= key.least and _SIGNS[key.signs].fullmatch(whole) is not None
                and bool(key.sure(whole))
                and bool(self.more(more) or len(more) < SHORT or "a-z" not in key.signs))


def _found(lines: list[str], known: Collection[str] = ()) -> list[list[Span]]:
    """What is secret in each of the lines. What was cut by the end of its line goes on in those
    behind it that begin with more of it, until more than `APART` lines in a row do not."""
    lines = [_MARK.sub(lambda mark: _GONE * len(mark[0]), line) for line in lines]
    found: list[list[Span]] = [[] for _ in lines]
    for number, span in [*_private_keys(lines), *_blocks(lines), *_below(lines)]:
        found[number].append(span)
    cut, passed = None, 0       # what can go on, and how many lines in a row had nothing of it
    for number, line in enumerate(lines):
        spans = found[number]
        if cut is not None:
            more = _MORE.match(line, _BLANKS.match(line).end())
            if cut.below and _NOT_SHOWN.match(line):
                cut = None
            elif more and cut.goes_on(more[0]):
                spans.append((*more.span(), cut.form))
                if cut.start is not None:
                    found[cut.line].append((cut.start.begin, cut.start.end, cut.form))
                cut, passed = _Cut(cut.form, cut.more), 0
            else:
                passed += 1
                cut = cut if passed <= APART else None
        before = cut
        for start in _keys(line):
            if start.whole:
                spans.append((start.begin, start.end, start.key.form))
            if start.end == len(line):
                cut, passed = _Cut(start.key.form, start.key.more, number,
                                   None if start.whole else start), 0
        spans += _addresses(line)
        spans += _accounts(line)
        spans += _cards(line)
        spans += _said(line)
        spans += _commands(line)
        for begin, end, form in _named(line):
            if begin < end:
                spans.append((begin, end, form))
            if end == len(line) and cut is before and (begin == end or _mixed(line[begin:end])):
                cut, passed = (_Cut(form, functools.partial(_is_key, least=SHORT), below=True)
                               if begin == end else _Cut(form)), 0
        if cut is before and (label := _LABEL.fullmatch(line)):
            kind = label.lastgroup
            cut, passed = _Cut(Form(f"below the name of a {kind}", kind), _is_key, below=True), 0
        spans += _known(line, known)
    return found
