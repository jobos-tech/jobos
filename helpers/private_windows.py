"""Make `jobos/client/recorder/private_windows.json` anew, by which private windows are known.

    python3 helpers/private_windows.py --firefox PACKS --edge LOCALES --chrome LOCALES \\
        --brave LOCALES --opera LOCALES --edge-mac RESOURCES --safari RESOURCES \\
        > jobos/client/recorder/private_windows.json

PACKS is a directory with Firefox's language packs, one `.xpi` for each language, as Mozilla
publishes them with a release (`releases/VERSION/linux-x86_64/xpi/` on its server). It can be given
more than once, as for a release and an extended support release. LOCALES is the directory of an
installed browser with its texts, one `.pak` for each language: `locales`, or `localization` in
Opera's. RESOURCES is one of a Mac, which has a directory for each language: `Resources` in the
framework that Edge's application brings, and in
`/System/Library/PrivateFrameworks/Safari.framework`.

Every mark is the end of a text that the browser itself puts together, in each language that it has:

- Firefox ends the title of a private window with the message `browser-main-private-window-title`.
  On a Mac it does so only while the page has no title, and otherwise puts the message
  `browser-main-private-suffix-for-content` behind the page's, after a long dash.
- Edge puts `[InPrivate]` between the title of the page and its own name.
- Chrome, Brave and Opera say it only in the name that a window has for screen readers, behind
  their own name. Windows tells that name. Vivaldi has the same text and does not use it, so it is
  not here.
- On a Mac the title that a screen reader hears is such a name. Chrome and Brave have the same texts
  there. Edge has others than in its title elsewhere. Safari puts its text behind the title of the
  page, and in Thai before it, which is a mark of its own (`starts`). macOS tells these titles only
  to a program that the person has allowed it, so these browsers stand under `mac_asked`.

The texts are found by what they are in English, because their numbers differ from one release to
the next. The program needs nothing but Python and asks nothing of the network.
"""

from __future__ import annotations

import argparse
import json
import plistlib
import re
import struct
import sys
import unicodedata
import zipfile
from pathlib import Path

DASH = " \N{EM DASH} "
"""What Firefox puts between the parts of a title."""

NAME = "Mozilla Firefox"

DIRECTION = dict.fromkeys([0x200E, 0x200F, *range(0x202A, 0x202F), *range(0x2066, 0x206A)])
"""The marks for the direction of writing. The rule takes them out of a title too."""

UNSEEN = "Cf", "Zs"
"""The kinds of characters that nobody sees in an editor, or takes for a blank."""

EDGE = "Microsoft\N{ZERO WIDTH SPACE} Edge"

CHROMIUM = (
    # The name, what each system calls it, the English texts for a private window and for the
    # browser's own name, one for each kind of release, and whether that name comes last.
    ("Edge", {"windows": ["msedge.exe"], "linux": ["microsoft-edge", "com.microsoft.edge"]},
     "$1 - [InPrivate]",
     [f"$1 - {EDGE}{channel}" for channel in ("", " Beta", " Dev", " Canary")], True),
    ("Chrome", {"windows": ["chrome.exe"], "mac_asked": ["com.google.chrome"]}, "$1 (Incognito)",
     [f"$1 - Google Chrome{channel}" for channel in ("", " Beta", " Dev", " Canary")], False),
    ("Brave", {"windows": ["brave.exe"], "mac_asked": ["com.brave.browser"]}, "$1 (Private)",
     [f"$1 - Brave{channel}" for channel in ("", " Beta", " Dev", " Nightly")], False),
    ("Opera", {"windows": ["opera.exe"]}, "$1 (Private)", ["$1 - Opera"], False),
    ("Edge-Mac", {"mac_asked": ["com.microsoft.edgemac"]}, "$1 (InPrivate)",
     [f"$1 - Microsoft Edge{channel}" for channel in ("", " Beta", " Dev", " Canary")], False),
)

SAFARI = "%@, Private Browsing"
"""By which Safari finds its text for the title of a private window, in every language."""


# -- the texts of a browser that is made from Chromium ---------------------------------------------

def pak(path: Path) -> dict[int, str]:
    """The texts of a `.pak` file by their numbers. Edge writes numbers of 32 bits and everybody
    else such of 16, and the place of the first text tells which of the two a file has."""
    data = path.read_bytes()
    version, encoding = struct.unpack_from("<IB", data)
    if version != 5 or encoding not in (1, 2):
        raise ValueError(f"{path}: a form that this program does not know")
    for head, entry, alias in (("<HH", "<HI", "<HH"), ("<II", "<II", "<II")):
        count, aliases = struct.unpack_from(head, data, 8)
        at, step = 8 + struct.calcsize(head), struct.calcsize(entry)
        behind = at + step * (count + 1)
        if behind + struct.calcsize(alias) * aliases \
                == struct.unpack_from(entry, data, at)[1]:
            break
    else:
        raise ValueError(f"{path}: its first text is not where it should be")
    entries = [struct.unpack_from(entry, data, at + step * place) for place in range(count + 1)]
    texts = [data[start:end].decode("utf-8" if encoding == 1 else "utf-16-le", "replace")
             for (_, start), (_, end) in zip(entries, entries[1:])]
    found = {number: text for (number, _), text in zip(entries, texts)}
    for place in range(aliases):
        number, same = struct.unpack_from(alias, data, behind + struct.calcsize(alias) * place)
        found[number] = texts[same]
    return found


def chromium_ends(locales: Path, private: str, names: list[str], name_last: bool) -> set[str]:
    """What stands behind the title of the page in each language, `private` and one of `names`. On
    a Mac each language has a directory of its own, `en.lproj` for the English."""
    english = pak(next((one for one in (locales / "en-US.pak", locales / "en.lproj" / "locale.pak")
                        if one.exists()), locales / "en-US.pak"))

    def numbers(text):
        return [number for number, one in english.items() if one == text]
    if not numbers(private) or not numbers(names[0]):
        raise ValueError(f"{locales}: the text {private!r} or {names[0]!r} is not there")
    ends = set()
    for path in sorted((*locales.glob("*.pak"), *locales.glob("*.lproj/locale.pak"))):
        said = pak(path)
        for one in map(said.get, numbers(private)):
            for other in (said.get(number) for name in names for number in numbers(name)):
                if one and other:
                    first, last = (one, other) if name_last else (other, one)
                    ends.add(behind_the_page(last.replace("$1", first)))
    return ends


def behind_the_page(text: str) -> str:
    return text.rpartition("$1")[2].translate(DIRECTION).rstrip("\n")


# -- the texts of Safari ---------------------------------------------------------------------------

def safari_marks(resources: Path) -> tuple[set[str], set[str]]:
    """What stands behind the title of the page in each language, and what stands before it where
    nothing does behind it."""
    ends, starts = set(), set()
    for path in sorted(resources.glob("*.lproj/Localizable.strings")):
        text = plistlib.loads(path.read_bytes()).get(SAFARI, "").translate(DIRECTION)
        # The place of the title. In Thai it has a word more, `%[tt]@`.
        found = re.fullmatch(r"(.*?)%(?:\[\w+\])?@(.*)", text)
        if found and found[2]:
            ends.add(found[2])
        elif found and found[1]:
            starts.add(found[1])
    if not ends:
        raise ValueError(f"{resources}: no language there has the text {SAFARI!r}")
    return ends, starts


# -- the texts of Firefox --------------------------------------------------------------------------

def message(text: str, name: str) -> str | None:
    """A message of a Fluent file (`.ftl`) with its attributes, None where the file has none of
    that name. It goes on over every row that is indented."""
    found = re.search(rf"^{re.escape(name)} =(.*(?:\n[ \t]+.*|\n(?=[ \t\n]))*)", text, re.M)
    return found and found[1].strip()


def said(pattern: str, brand: str, system: str) -> str:
    """What a message says on `system`, "macos" or "other". Of Fluent it knows what these messages
    use: a choice by the system or by whether the name of the browser has cases, and that name."""
    out, at = "", 0
    while (start := pattern.find("{", at)) >= 0:
        depth, end = 1, start + 1
        while depth:
            depth += {"{": 1, "}": -1}.get(pattern[end], 0)
            end += 1
        inside, out, at = pattern[start + 1:end - 1].strip(), out + pattern[at:start], end
        chooser, arrow, choices = inside.partition("->")
        if arrow:
            variants = variants_of(choices)
            wanted = system if "PLATFORM" in chooser else \
                "with-cases" if ".case-status = with-cases" in brand else ""
            out += said(variants.get(wanted, variants["*"]).strip(), brand, system)
        else:
            case = re.search(r'case: "(\w+)"', inside)
            out += name_in(brand, case[1] if case else "")
    return (out + pattern[at:]).strip()


def variants_of(choices: str) -> dict[str, str]:
    """The texts to choose from, by their keys. The one that counts otherwise is there as `*`."""
    found, depth, key, otherwise = {}, 0, "", ""
    for row in choices.strip().splitlines():
        start = re.match(r"\s*(\*?)\[\s*([\w-]+)\s*\](.*)", row) if depth == 0 else None
        if start:
            key, row = start[2], start[3]
            otherwise = key if start[1] else otherwise
        found[key] = found.get(key, "") + row + "\n"
        depth += row.count("{") - row.count("}")
    return {**found, "*": found[otherwise]}


def name_in(brand: str, case: str) -> str:
    """The name of the browser, in the grammatical case that a message asks for."""
    if "->" not in brand:
        return brand.partition("\n")[0].strip()
    found = re.search(rf"^\s*\*?\[{case}\] (.*)$", brand, re.M) if case else None
    return (found or re.search(r"^\s*\*\[\w+\] (.*)$", brand, re.M))[1].strip()


def firefox_ends(directories: list[Path]) -> tuple[set[str], set[str]]:
    """The ends of the titles, on a Mac and everywhere else. A language without these messages shows
    the English ones."""
    mac, other = set(), set()
    for path in sorted(one for place in directories for one in place.glob("*.xpi")):
        with zipfile.ZipFile(path) as pack:
            browser, brands = (next((pack.read(name).decode() for name in pack.namelist()
                                     if name.endswith(end)), "")
                               for end in ("/browser/browser.ftl", "/branding/brand.ftl"))
        brand = message(brands, "-brand-full-name") or NAME
        title = message(browser, "browser-main-private-window-title")
        behind = message(browser, "browser-main-private-suffix-for-content")
        if title:
            mac.add(said(title, brand, "macos").translate(DIRECTION))
            other.add(said(title, brand, "other").translate(DIRECTION))
        if behind:
            mac.add(DASH + said(behind, brand, "macos").translate(DIRECTION))
    if not mac or not other:
        raise ValueError(f"{directories}: no language pack there has the messages")
    return mac, other


# -- the file --------------------------------------------------------------------------------------

def written(entries: list[dict]) -> str:
    """The file, in rows of 100 characters at the most. What cannot be seen is written as its
    number."""
    def quoted(value):
        return "".join(one if one == " " or unicodedata.category(one) not in UNSEEN
                       else f"\\u{ord(one):04x}" for one in json.dumps(value, ensure_ascii=False))
    def filled(words, first, others):
        """These words in rows, the first row behind `first` and each other one behind `others`."""
        row = first
        for word in words:
            if len(row) + 1 + len(word) > 98 and row.strip():
                yield row
                row = others
            row += " " + word
        yield row
    rows = ["{", f' "from": {quoted(FROM[0])},', f' "anew": {quoted(FROM[1])},', ' "browsers": [']
    for place, entry in enumerate(entries):
        head, own = ([f"{quoted(key)}: {quoted(value)}," for key, value in entry.items()
                      if key != "ends" and (key in ("first", "starts")) is later]
                     for later in (False, True))
        rows += [*filled(["{" + head[0], *head[1:]], " ", "  "), *(f"   {one}" for one in own)]
        ends = [quoted(one) + "," for one in entry["ends"]]
        ends[-1:] = [one[:-1] for one in ends[-1:]]
        rows += ['   "ends": [', *filled(ends, "   ", "   "),
                 "   ]}" + ("," if place + 1 < len(entries) else "")]
    return "\n".join([*rows, " ]", "}", ""])


FROM = ("The texts of the browsers themselves, in every language that they have.",
        "helpers/private_windows.py")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.partition("\n")[0])
    parser.add_argument("--firefox", type=Path, action="append", required=True, metavar="PACKS")
    for name, *_ in CHROMIUM:
        parser.add_argument(f"--{name.lower()}", type=Path, required=True,
                            metavar="RESOURCES" if name.endswith("-Mac") else "LOCALES")
    parser.add_argument("--safari", type=Path, required=True, metavar="RESOURCES")
    args = parser.parse_args()
    mac, other = firefox_ends(args.firefox)
    first = ["", NAME]
    entries = [
        # Windows groups its private windows by an identifier of their own, in every language.
        # The snap that Ubuntu installs calls its windows `firefox_firefox`, and the flatpak has the
        # last name.
        {"name": "Firefox", "windows": ["firefox.exe"],
         "linux": ["firefox", "firefox-esr", "firefox_firefox", "org.mozilla.firefox"],
         "first": first, "ends": [";PrivateBrowsingAUMID", *sorted(other)]},
        {"name": "Firefox", "mac": ["org.mozilla.firefox"], "first": first, "ends": sorted(mac)}]
    for name, systems, private, names, name_last in CHROMIUM:
        ends = chromium_ends(getattr(args, name.lower().replace("-", "_")), private, names,
                             name_last)
        entries.append({"name": name.partition("-")[0], **systems, "ends": sorted(ends)})
    ends, starts = safari_marks(args.safari)
    entries.append({"name": "Safari", "mac_asked": ["com.apple.safari"], "starts": sorted(starts),
                    "ends": sorted(ends)})
    sys.stdout.reconfigure(encoding="utf-8")
    print(written(entries), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
