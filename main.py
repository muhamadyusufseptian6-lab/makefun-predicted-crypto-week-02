"""Sandbox entrypoint: copy PREDICTED.json to the output directory.

The live bot is bot.py and runs on the entrant's own machine; this file
only hands the bind receipt to the grader, byte for byte.
"""

import os
import shutil
import sys


def main() -> int:
    here = os.path.dirname(os.path.abspath(__file__))
    bot_dir = os.environ.get("MAKEFUN_BOT_DIR", here)
    output_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    src = os.path.join(bot_dir, "PREDICTED.json")
    if not os.path.exists(src):
        src = os.path.join(here, "PREDICTED.json")
    os.makedirs(output_dir, exist_ok=True)
    dst = os.path.join(output_dir, "PREDICTED.json")
    try:
        shutil.copyfile(src, dst)
    except OSError as exc:
        print(f"cannot copy PREDICTED.json: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
