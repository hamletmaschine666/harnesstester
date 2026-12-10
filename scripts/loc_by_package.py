"""Placeholder for the `command` evaluator example (M0); implemented in M1.

Contract: gets the workspace path as its only argument and prints a JSON list of scores.
"""

import json
import sys


def main() -> None:
    workspace = sys.argv[1] if len(sys.argv) > 1 else "."
    print(json.dumps([{"metric": "loc_total", "label": f"not implemented ({workspace})"}]))


if __name__ == "__main__":
    main()
