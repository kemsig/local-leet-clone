"""Allow ``python -m lc ...`` (no install required — handy for agents)."""

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())