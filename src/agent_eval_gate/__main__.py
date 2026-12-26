"""Module entrypoint for `python -m agent_eval_gate`."""

import sys

from agent_eval_gate.cli import main

if __name__ == "__main__":
    sys.exit(main())
