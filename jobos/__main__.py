"""Lets `python -m jobos` stand in for the `jobos` command."""

import sys

from jobos.cli import main

if __name__ == "__main__":
    sys.exit(main())
