"""Steady-state district-heating hydraulic and thermal load flow."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys


ROOT_DIR = Path(__file__).resolve().parents[1]
for path in (ROOT_DIR, ROOT_DIR / "model", ROOT_DIR / "lfcore"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from lfcore.fluid_lf import FluidLFResult, FluidPowerFlowCalc, print_fluid_result
from model.heat_model import load_heat_network_from_e_file
from paths import model_file


DEFAULT_CASE = model_file("heat", "heat_net_3.e")


class HeatLFResult(FluidLFResult):
    pass


class HeatPowerFlowCalc(FluidPowerFlowCalc):
    result_class = HeatLFResult


def print_heat_result(calc: HeatPowerFlowCalc, rc: int) -> None:
    print_fluid_result(calc, rc)


def main(argv=None) -> int:
    import paths as _paths

    parser = argparse.ArgumentParser(description="Steady-state district-heating load flow")
    _paths.add_workspace_scene_args(parser)
    parser.add_argument("case", nargs="?", default=None)
    parser.add_argument("--tol", type=float)
    parser.add_argument("--max-iter", type=int)
    parser.add_argument("--result-mode", default="full", choices=("full", "summary", "array", "none"))
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)
    _paths.apply_workspace_scene_args(args)
    target_case = args.case or str(_paths.model_file("heat", DEFAULT_CASE.name))
    calc = HeatPowerFlowCalc(
        load_heat_network_from_e_file(target_case),
        tol=args.tol,
        max_iter=args.max_iter,
        result_mode=args.result_mode,
        verbose=args.verbose,
    )
    rc = calc.run()
    print_heat_result(calc, rc)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
