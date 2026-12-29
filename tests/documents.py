"""The documents of the repository, read as the code host shows them.

`README.md` is the page that a stranger sees first. The guide is under `docs/`, a page for each
topic, and `docs/README.md` lists its pages. A test that holds a sentence, a table or an example of
the guide against the code names the page in which it stands.
"""

import fnmatch
import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def read(name):
    """A file of the repository, by its path from the root."""
    return (ROOT / name).read_text(encoding="utf-8")


def flat(name):
    """A document in one line, so that a sentence is found wherever its lines end."""
    return " ".join(read(name).split())


def every():
    """The path of each document from the root of the repository. The directories that Git leaves
    out can hold documents of others, such as those of the packages in a virtual environment."""
    left_out = [line.rstrip("/") for line in read(".gitignore").splitlines() if line.endswith("/")]
    found = []
    for directory, below, files in os.walk(ROOT):
        below[:] = [name for name in below if name == ".github" or not (
            name.startswith(".") or any(fnmatch.fnmatch(name, shape) for shape in left_out))]
        found += [Path(directory, name).relative_to(ROOT).as_posix()
                  for name in files if name.endswith(".md")]
    return sorted(found)


def guide():
    """The README and the pages that `docs/README.md` lists, by their paths."""
    return ["README.md", *(f"docs/{link}" for link in links(read("docs/README.md"))
                           if re.fullmatch(r"[a-z-]+\.md", link))]


def fenced(text):
    """The lines that stand in the fenced blocks of a Markdown text, and the text around
    them, in which a blank line stands for each block."""
    inside, around, block = [], [], False
    for line in text.split("\n"):
        if re.match(r" *```", line):
            block = not block
            around.append("")
        else:
            (inside if block else around).append(line)
    return inside, "\n".join(around)


def slug(heading):
    """The name by which the repository's site addresses a heading of a Markdown file."""
    kept = "".join(letter for letter in heading.lower()
                   if letter.isalnum() or letter in " -_")
    return kept.replace(" ", "-")


def headings(text):
    """The names of the headings of a Markdown text, in their order. The site puts a number behind
    the name of a heading that the text has already."""
    names = []
    for line in fenced(text)[1].split("\n"):
        if re.match(r"#{1,6} ", line):
            name = slug(line.lstrip("#").strip())
            again = sum(re.fullmatch(rf"{name}(-\d+)?", one) is not None for one in names)
            names.append(f"{name}-{again}" if again else name)
    return names


def anchors(text):
    """The names in a Markdown text that a link can lead to: those of its headings, and those that
    a line gives itself."""
    return headings(text) + re.findall(r'<a name="([^"]+)"></a>', fenced(text)[1])


def links(text):
    """Where the links and the pictures of a Markdown text lead, in each form in which one can be
    written. What stands as code is none."""
    prose = re.sub(r"`[^`]*`", "", fenced(text)[1])
    return ["".join(forms) for forms in re.findall(
        r"""(?mx) \]\( ([^()\s]+) [^()]* \)       # [words](target "title")
              | ^\ {0,3} \[[^\]]+\]: \s* (\S+)     # [words]: target
              | <(https?:[^>\s]+)>               # <target>
              | \b (?:href|src)="([^"]+)"        # an attribute of a tag""", prose)]
