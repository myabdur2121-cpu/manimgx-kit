"""Standalone regression smoke test: run with python test_svg_vector_plugin.py."""
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import manimgx as m
from svg_vector import install_svg_paint_patch

SVG = '''<svg xmlns="http://www.w3.org/2000/svg" width="240" height="120">
<defs><linearGradient id="base" x1="0" y1="0" x2="1" y2="0"><stop stop-color="#ff0000"/><stop offset="1" stop-color="#00ff00"/></linearGradient>
<clipPath id="window"><circle cx="120" cy="60" r="54"/></clipPath></defs>
<rect width="240" height="120" fill="url(#base)" clip-path="url(#window)"/>
</svg>'''

ADVANCED_SVG = '''<svg xmlns="http://www.w3.org/2000/svg" width="120" height="80">
<defs>
  <radialGradient id="glow"><stop stop-color="#fff"/><stop offset="1" stop-color="#0077cc"/></radialGradient>
  <pattern id="checks" width="12" height="12" patternUnits="userSpaceOnUse">
    <rect width="6" height="6" fill="#ffcc00"/><rect x="6" y="6" width="6" height="6" fill="#dd2255"/>
  </pattern>
</defs>
<rect width="40" height="40" fill="url(#checks)"/>
<circle cx="80" cy="24" r="20" fill="url(#glow)"/>
<text x="4" y="70" font-size="12" fill="#fff">Vector text</text>
</svg>'''


def test_isolated_vector_importer():
    with TemporaryDirectory() as directory:
        path = Path(directory) / "sample.svg"
        path.write_text(SVG)

        # Importing/configuring the plugin never modifies the stock SVGMobject class.
        stock_before = m.SVGMobject(str(path), height=2, use_svg_cache=True)
        assert not hasattr(stock_before, "gradient_samples")
        stock_class_before = m.SVGMobject

        VectorSVG = install_svg_paint_patch(gradient_samples=5)
        assert m.SVGMobject is stock_class_before
        enhanced = VectorSVG(str(path), height=2, use_svg_cache=True)
        assert enhanced.gradient_samples == 5
        assert len(enhanced[0].fill_rgbas) == 5
        assert np.allclose(enhanced[0].fill_rgbas[0, :3], [1, 0, 0], atol=1e-3)
        assert np.allclose(enhanced[0].fill_rgbas[-1, :3], [0, 1, 0], atol=1e-3)
        assert len(enhanced.svg_warnings) == 0, enhanced.svg_warnings

        # Stock SVG import after opt-in remains stock and independently constructible.
        stock_after = m.SVGMobject(str(path), height=2, use_svg_cache=True)
        assert not hasattr(stock_after, "gradient_samples")
        assert len(stock_after[0].fill_rgbas) == 1

        # Radial bands, tiled patterns, and basic SVG text stay vector-native.
        advanced_path = Path(directory) / "advanced.svg"
        advanced_path.write_text(ADVANCED_SVG)
        advanced = VectorSVG(str(advanced_path), height=2, use_svg_cache=False)
        assert len(advanced.svg_warnings) == 0, advanced.svg_warnings
        assert any(isinstance(part, m.Text) for part in advanced.get_family())
        assert not any(isinstance(part, m.ImageMobject) for part in advanced.get_family())
        assert len(advanced.get_family()) > 20  # many vector bands + repeated pattern cells

        # Reconfiguration affects only future VectorSVG instances and cache entries.
        VectorSVG = install_svg_paint_patch(gradient_samples=13)
        updated = VectorSVG(str(path), height=2, use_svg_cache=True)
        assert updated.gradient_samples == 13
        assert len(updated[0].fill_rgbas) == 13


if __name__ == "__main__":
    test_isolated_vector_importer()
    print("PASS: isolated VectorSVG, stock class unchanged, clip, gradients, cache update")
