"""Runs an unchanged agent variant of series 1 on the cases of a test set, with the data of series 2.

  uv run python -m comparison.agent --model claude-haiku --repeats 3                         # v1, main set → runs/
  uv run python -m comparison.agent --model claude-haiku --variant v4 --repeats 3            # tuned v4
  uv run python -m comparison.agent --model claude-haiku --repeats 3 --set holdout           # → runs-holdout/

Default variant is v1; any other evalkit option (--variant, --cases, --concurrency) is passed through.
"""

from . import paths

import asyncio
import os
import sys

paths.use_set(paths.pop_set_arg(sys.argv))  # before importing evalkit: it reads the cases/runs folders at import
os.chdir(paths.AGENT)  # evalkit reads config.yaml and variants/ relative to its own folder (ROOT); cwd only to be safe

from evalkit import run  # noqa: E402

if __name__ == "__main__":
    # The defaults come first, so a --variant given on the command line wins (argparse keeps the last value)
    sys.argv = [sys.argv[0], "--variant", "v1", "--split", "all", *sys.argv[1:]]
    asyncio.run(run.main())
