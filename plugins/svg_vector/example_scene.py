"""Minimal example for the optional SVG vector-import plugin."""
from pathlib import Path

import manimgx as m
from svg_vector import install_svg_paint_patch


class EnhancedSVGExample(m.Scene):
    def construct(self):
        # Explicit opt-in. Omit this call to keep ManimGX's stock importer.
        install_svg_paint_patch(gradient_samples=24)
        svg_path = Path(__file__).with_name("example_gradient.svg")
        artwork = m.SVGMobject(str(svg_path), height=3.8)
        self.play(m.DrawBorderThenFill(artwork), run_time=2)
        self.wait(1)
