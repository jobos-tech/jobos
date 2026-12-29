"""What is left out of the words that stood on the recorded screens: a key, a token, the number of a
card or of an account, and a password behind its name or in an address.

`cleaned` is given the lines of one picture and gives them back with a mark such as
`[key left out]` in the place of each of these. The words around it stay. Every line goes through it
before the records keep it (`screen_text.Texts.write`), and no other module knows a form.

The form of a key is what its maker says of it: how it begins, which signs follow and how many.
Nothing is left out because it looks like chance. The identifier of a commit, the hash of a file and
the number of an order look like that too, and they are what a person searches for. So a password
that stands somewhere without its name is not found.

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

import itertools
import re
from typing import Callable, Collection, Iterable, Iterator, NamedTuple

FORMS = 3
"""The number of the forms. Whoever has more left out raises it by one, and the server then goes
over the lines that it keeps already (`screen_text.Texts.renew`)."""

KEY, TOKEN, PASSWORD, CARD, ACCOUNT, VARIABLE = KINDS = (
    "key", "token", "password", "card number", "account number", "variable")

SHORT = 8
"""How many signs the value behind a name has at the least, and more of a key in another line."""

APART = 3
"""How many lines in a row can come between two parts of one key."""

PIECES = 3
"""How many pieces of a key are looked at in its line for one that tells that it goes on."""

LONGEST = 1000
"""How many signs behind a quotation mark are looked at for the one that closes it."""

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
_MORE = re.compile(r"[\w.+/-]{1,500}+={0,2}+(?![^\s\"'`,;()<&\]}\\])")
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


# The value behind a name

_NAMES = {
    PASSWORD: r"passw[o0]rd|passwd|passphrase|passc[o0]de|pwd|(?<=[_-])pass"
              # In German, French, Spanish, Dutch, Portuguese, Italian, Polish and Turkish. Some
              # of these stand at the end of other words, so no letter may be in front of them.
              r"|(?:passw|kennw)[o0]rt|m[o0]t de passe|c[o0]ntrase[n\u00f1]a|wachtw[o0]{2}rd"
              r"|palavra[ -]passe|(?<![^\W_])(?:senha|par[o0]la(?: d['\u2019][o0]rdine)?"
              r"|has[l\u0142][o0]|[s\u015f][il1]fre)",
    TOKEN: r"t[o0]ken|(?P<header>auth[o0]r[il1]zat[il1][o0]n)",
    KEY: r"(?:ap[il1]|access|secret|pr[il1]vate|auth|acc[o0]unt|master|s[il1]gn[il1]ng"
         r"|encrypt[il1][o0]n)[_ .-]?key|secret"}
_HINTS = ("pass", "pwd", "kennw", "ntrase", "wachtw", "senha", "parol", "par0l", "hasl",
          "has\u0142", "fre", "token", "t0ken", "secret", "key", "auth")

# Between the two stand `=`, `:` or `>`, the signs that close the name, and those that open the
# value. A recognizer can give a wide `:`. Behind an option of a command stands a blank alone.
_NAMED = re.compile(
    "(?i)(?:" + "|".join(f"(?P<{kind}>{names})" for kind, names in _NAMES.items()) + ")"
    r"""(?:(?P<sign>\\?["'`\u201d\u2019\]]{0,2} ?[=:\uff1a>]{1,3} ?)| )"""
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
        if sign is None and line[line.rfind(" ", 0, named.start()) + 1] != "-":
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
        elif _GONE not in value and _is_value(value, kind, certain):
            yield begin, begin + len(value), Form(f"name of a {kind}", kind)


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
    there like a key, and `line` the number of that line."""

    form: Form
    more: Callable[[str], object] = _mixed
    line: int = 0
    start: _Start | None = None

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
    for number, span in _private_keys(lines):
        found[number].append(span)
    cut, passed = None, 0       # what can go on, and how many lines in a row had nothing of it
    for number, line in enumerate(lines):
        spans = found[number]
        if cut is not None:
            more = _MORE.match(line)
            if more and cut.goes_on(more[0]):
                spans.append((0, more.end(), cut.form))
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
        for begin, end, form in _named(line):
            if begin < end:
                spans.append((begin, end, form))
            if end == len(line) and cut is before and (begin == end or _mixed(line[begin:end])):
                cut, passed = _Cut(form), 0
        spans += _known(line, known)
    return found
