"""Time-bounded native-vector import soak; no raster fallback is used.

Example:
  PYTHONPATH=plugins/svg_vector python plugins/svg_vector/tests/soak_vector_svg.py \
      --fixtures /path/to/svg-fixtures --seconds 3600
"""
from __future__ import annotations

import argparse
import gc
import math
import random
import time
from pathlib import Path

import manimgx as m
from svg_vector import install_svg_paint_patch


def run_soak(fixtures: Path, seconds: int, seed: int) -> None:
    randomizer = random.Random(seed)
    svg_files = sorted(fixtures.glob("*.svg"))
    if not svg_files:
        raise SystemExit(f"No .svg fixtures found in {fixtures}")
    stock_class = m.SVGMobject
    deadline = time.monotonic() + seconds
    imports = 0
    stock_checks = 0
    warning_count = 0
    last_report = time.monotonic()

    while time.monotonic() < deadline:
        for svg_path in svg_files:
            if time.monotonic() >= deadline:
                break
            samples = randomizer.randint(8, 40)
            VectorSVG = install_svg_paint_patch(gradient_samples=samples)
            height = randomizer.uniform(0.7, 4.5)
            enhanced = VectorSVG(
                str(svg_path), height=height, use_svg_cache=False,
            )
            if m.SVGMobject is not stock_class:
                raise AssertionError("The plugin replaced the stock SVGMobject class")
            if not any(part.has_points() for part in enhanced.get_family()):
                raise AssertionError(f"No vector geometry imported: {svg_path.name}")
            for part in enhanced.get_family():
                points = part.get_all_points()
                if points.size and not all(math.isfinite(float(x)) for x in points.flat):
                    raise AssertionError(f"Non-finite vector coordinate: {svg_path.name}")
                if isinstance(part, m.ImageMobject):
                    raise AssertionError("Raster/image fallback was created")
            warning_count += len(enhanced.svg_warnings)
            imports += 1
            del enhanced

            # Periodically instantiate stock import without enabling the plugin.
            if imports % 7 == 0:
                stock = stock_class(str(svg_path), height=1.4, use_svg_cache=False)
                if hasattr(stock, "gradient_samples"):
                    raise AssertionError("Stock importer was unexpectedly patched")
                stock_checks += 1
                del stock

            now = time.monotonic()
            if now - last_report >= 60:
                elapsed = seconds - max(0, int(deadline - now))
                print(
                    f"SOAK_PROGRESS elapsed={elapsed}s imports={imports} "
                    f"stock_checks={stock_checks} warnings={warning_count}",
                    flush=True,
                )
                gc.collect()
                last_report = now

    gc.collect()
    print(
        f"SOAK_PASS seconds={seconds} fixtures={len(svg_files)} imports={imports} "
        f"stock_checks={stock_checks} warnings_observed={warning_count}",
        flush=True,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--fixtures", type=Path, required=True)
    parser.add_argument("--seconds", type=int, default=3600)
    parser.add_argument("--seed", type=int, default=260617)
    args = parser.parse_args()
    run_soak(args.fixtures, args.seconds, args.seed)
