"""Vector-only smoke scene for the bundled gradient/pattern fixture."""
from pathlib import Path

import manimgx as m
from svg_vector import install_svg_paint_patch


class AdvancedPaintsVectorSmoke(m.Scene):
    def construct(self):
        VectorSVG = install_svg_paint_patch(gradient_samples=48)
        fixture = Path(__file__).with_name("example_advanced_paints.svg")
        art = VectorSVG(str(fixture), height=4.0)
        self.add(art)
        self.wait(2)
