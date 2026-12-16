from __future__ import annotations

import argparse
import logging
import sys

from .config import Recipe
from .controller import Controller
from .drivers.simulated import build_simulated
from .errors import LithoError


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="photolitho", description="Photolithography tool controller")
    sub = ap.add_subparsers(dest="cmd", required=True)

    v = sub.add_parser("validate", help="check a recipe file")
    v.add_argument("recipe")

    r = sub.add_parser("run", help="run a recipe")
    r.add_argument("recipe")
    r.add_argument("--sim", action="store_true", help="use the simulated tool")
    r.add_argument("--seed", type=int, default=None, help="simulation random seed")
    r.add_argument("--report", default=None, help="write the job report (JSON) here")
    r.add_argument("-q", "--quiet", action="store_true")

    args = ap.parse_args(argv)
    try:
        recipe = Recipe.load(args.recipe)
    except (LithoError, OSError, ValueError) as exc:
        print(f"recipe error: {exc}", file=sys.stderr)
        return 2

    if args.cmd == "validate":
        print(f"recipe '{recipe.name}' is valid")
        return 0

    if not args.sim:
        print("Real hardware needs your own drivers: implement the interfaces in "
              "photolitho/drivers/base.py, build a Hardware(...) and pass it to Controller. "
              "Use --sim to run the simulated tool.", file=sys.stderr)
        return 2

    logging.basicConfig(level=logging.WARNING if args.quiet else logging.INFO, format="%(message)s")
    e = recipe.exposure
    hw = build_simulated(args.seed, e.mark_separation_mm, e.wafer_diameter_mm)
    ctl = Controller(hw, recipe)
    code = 0
    try:
        ctl.run()
    except LithoError as exc:
        print(f"job stopped: {type(exc).__name__}: {exc}", file=sys.stderr)
        code = 1
    if args.report:
        ctl.log.save(args.report)
        print(f"report written to {args.report}")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
