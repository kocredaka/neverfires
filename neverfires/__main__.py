"""Allow `python3 -m neverfires ...` from a clean checkout."""

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
