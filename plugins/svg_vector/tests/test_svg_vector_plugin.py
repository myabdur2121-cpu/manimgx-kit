"""Standalone regression smoke test: run with python test_svg_vector_plugin.py."""
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import manimgx as m
from svg_vector import VectorSVG, install_svg_paint_patch

SVG = '''<svg xmlns="http://www.w3.org/2000/svg" width="240" height="120">
<defs><linearGradient id="base" x1="0" y1="0" x2="1" y2="0"><stop stop-color="#ff0000"/><stop offset="1" stop-color="#00ff00"/></linearGradient></defs>
<rect width="240" height="120" fill="url(#base)"/>
</svg>'''


def test_opt_in_and_gradient_cache():
    with TemporaryDirectory() as directory:
        path = Path(directory) / "sample.svg"
        path.write_text(SVG)

        # Importing the plugin does not change stock behavior.
        stock = m.SVGMobject(str(path), height=2, use_svg_cache=True)
        assert not hasattr(stock, "gradient_samples")
        assert len(stock[0].fill_rgbas) == 1

        install_svg_paint_patch(gradient_samples=5)
        enhanced = m.SVGMobject(str(path), height=2, use_svg_cache=True)
        assert enhanced.gradient_samples == 5
        assert len(enhanced[0].fill_rgbas) == 5
        assert np.allclose(enhanced[0].fill_rgbas[0, :3], [1, 0, 0], atol=1e-3)
        assert np.allclose(enhanced[0].fill_rgbas[-1, :3], [0, 1, 0], atol=1e-3)

        # Re-installation changes samples and does not double-patch the class.
        install_svg_paint_patch(gradient_samples=13)
        updated = m.SVGMobject(str(path), height=2, use_svg_cache=True)
        assert updated.gradient_samples == 13
        assert len(updated[0].fill_rgbas) == 13
        assert not VectorSVG(str(path), height=2).svg_warnings


if __name__ == "__main__":
    test_opt_in_and_gradient_cache()
    print("PASS: SVG vector plugin opt-in, gradient ramps, cache update, legacy adapter")
