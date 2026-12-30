"""Keys, tokens and numbers of cards and accounts for the tests, made anew in every run.

No file of this repository holds one, also none that was never valid: whoever searches the
repository for keys cannot tell an invented one from a real one. So the tests take them from here,
where they are put together from their beginnings and from chance. The same seed gives the same.
"""

import base64
import itertools
import json
import random
import string

UPPER, LOWER, DIGITS = string.ascii_uppercase, string.ascii_lowercase, string.digits


def run(r: random.Random, length: int, signs: str = "") -> str:
    """So many signs of a key by chance: upper case, lower case and digits in turns, with one of
    `signs` now and then."""
    kinds = itertools.cycle([UPPER, LOWER, DIGITS, LOWER, UPPER, DIGITS])
    made = [r.choice(kind) for kind, _ in zip(kinds, range(length))]
    for at in range(5, length - 5, 11):
        made[at] = r.choice(signs or made[at])
    return "".join(made)


def digits(r: random.Random, length: int) -> str:
    return "".join(r.choice(DIGITS) for _ in range(length))


def hexadecimal(r: random.Random, length: int) -> str:
    return "".join(r.choice("0123456789abcdef") for _ in range(length))


def _part(**what) -> str:
    return base64.urlsafe_b64encode(json.dumps(what).encode()).decode().rstrip("=")


def signed_token(r: random.Random) -> str:
    """A signed token of three parts, with `.` between them."""
    return ".".join([_part(alg="HS256", typ="JWT"),
                     _part(sub=digits(r, 10), name="user", iat=int("1" + digits(r, 9))),
                     run(r, 43, "-_")])


def keys(r: random.Random) -> dict[str, str]:
    """A key for each beginning that a maker has published, as long as his are."""
    url = "-_"
    made = {
        **{f"A{kind}A": "".join(r.choice(UPPER + "234567") for _ in range(16))
           for kind in ("KI", "SI", "BI", "CC")},
        **{f"gh{kind}_": run(r, 36) for kind in "pousr"},
        "github_pat_": run(r, 22) + "_" + run(r, 59),
        **{f"gl{kind}-": run(r, 20, url) for kind in (
            "pat", "oas", "dt", "rt", "rtr", "cbt", "ptt", "ft", "imt", "agent", "wt", "soat",
            "ffct", "hcat", "jsrt")},
        **{f"xo{kind}-": f"{digits(r, 12)}-{digits(r, 13)}-{run(r, 24)}"
           for kind in ("xb", "xp", "xe")},
        "xapp-": f"1-A{digits(r, 9)}-{digits(r, 13)}-{hexadecimal(r, 64)}",
        "xwfp-": f"{digits(r, 12)}-{digits(r, 13)}-{run(r, 24)}",
        **{f"{kind}k_{mode}_": run(r, 24) for kind in "sr" for mode in ("live", "test")},
        "whsec_": run(r, 32),
        **{f"sk-{kind}-": run(r, 120, url) for kind in ("proj", "svcacct", "admin")},
        "sk-": run(r, 48),
        "sk-ant-": "api03-" + run(r, 93, url) + "AA",
        "AIza": run(r, 35, url),
        "AQ.": run(r, 50, url),
        "npm_": run(r, 36),
        "pypi-": run(r, 160, url),
        "hf_": run(r, 34),
    }
    return {begins: begins + rest for begins, rest in made.items()}


def checked(body: str) -> str:
    """The digits of a card's number with their check digit behind them."""
    doubled = sum(sum(divmod(2 * int(one), 10)) for one in body[::-2])
    return body + str(-(doubled + sum(map(int, body[-2::-2]))) % 10)


def card(r: random.Random, begins: str, length: int) -> str:
    return checked(begins + digits(r, length - len(begins) - 1))


def grouped(number: str, sizes=(4, 4, 4, 4, 4, 4, 4, 4, 4), by: str = " ") -> str:
    """A number in groups of these sizes, as a card or a statement of an account has it."""
    ends = [0, *itertools.accumulate(sizes)]
    return by.join(filter(None, (number[a:b] for a, b in zip(ends, ends[1:]))))


def account(r: random.Random, country: str, length: int, bank: str = "") -> str:
    """An international account number of this country and length that passes its check. `bank`
    is what it begins with behind the check digits."""
    body = bank + digits(r, length - 4 - len(bank))
    number = int("".join(str(int(sign, 36)) for sign in f"{body}{country}00"))
    return f"{country}{98 - number % 97:02}{body}"


def private_key(r: random.Random, lines: int = 8, kind: str = "") -> list[str]:
    """The lines of a private key in its block, with the two that begin and end it."""
    frame = "-" * 5
    return [f"{frame}BEGIN {kind}PRIVATE KEY{frame}", *(run(r, 64, "+/") for _ in range(lines)),
            run(r, 42) + "==", f"{frame}END {kind}PRIVATE KEY{frame}"]


def passwords(r: random.Random) -> dict[str, str]:
    """One of each kind that people and programs make, by what there is in it beside small letters:
    a digit, a sign, or a capital inside."""
    year, number = r.randrange(2019, 2027), r.randrange(100, 9999)
    one, two, three = r.sample(["maple", "harbor", "copper", "winter", "lantern", "orchid"], 3)
    return {
        "a word, a year and a sign": f"{one.title()}{year}!",
        "two words, a number and a sign": f"{one.title()}{number}!{two}",
        "a number between two words": f"{one}{number}{two}",
        "a name and a year": f"{one}{year}",
        "words and a number with hyphens": f"{one}-{two}-{number}",
        "an underscore": f"{one}_{number}#{two}",
        "digits for letters": f"{one[0]}4{one[1:]}3&{three}",
        "an at sign": f"{one.title()}@{number}?{two.title()}",
        "a capital inside": f"{one}{two.title()}",
        "made by a program": run(r, 14),
        "made by a program with signs": f"{run(r, 6)}%{run(r, 3)}={run(r, 4)}",
        "made by a program with a sign first": f"%{run(r, 11)}",
    }


def password(r: random.Random) -> str:
    """One as a person makes it."""
    return f"{r.choice(['Maple', 'Harbor', 'Copper'])}{r.randrange(10, 99)}!lantern"
