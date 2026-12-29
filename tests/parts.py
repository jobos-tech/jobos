"""The test modules of one part of several, so that several jobs can share the tests:

    python -B -m unittest $(python -B tests/parts.py 2 3)

runs the second of three parts, in a POSIX shell and in PowerShell. Every third module of the list
is in it, so that the modules of one subject, which stand beside each other, are spread over the
parts. The workflow for GitHub has a job for each part; a person runs all the tests at once.
"""

import sys
from pathlib import Path


def modules(part: int, parts: int) -> list:
    """The files of a part, as `unittest` takes them from the root of the repository."""
    if not 1 <= part <= parts:
        raise ValueError(f"part {part} of {parts}: the parts are numbered from 1")
    found = sorted(path.name for path in Path(__file__).resolve().parent.glob("test*.py"))
    return [f"tests/{name}" for name in found[part - 1::parts]]


if __name__ == "__main__":
    print("\n".join(modules(int(sys.argv[1]), int(sys.argv[2]))))
