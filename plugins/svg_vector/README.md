# ManimGX SVG Vector Importer (isolated plugin)

This plugin provides a dedicated `VectorSVG` subclass for enhanced vector paint and clip
handling. It never replaces or monkey-patches `manimgx.SVGMobject`; stock imports and all other
ManimGX APIs remain untouched. SVG geometry stays vector-native: this plugin has no raster/image
fallback.

## Google Colab setup

After the kit repository has been cloned and `gx_magic.setup()` has registered the
`%manimgx_plugins` magic, add this plugin directory (adjust the path if your checkout uses a
different folder name):

```python
%manimgx_plugins add /content/manimgx-kit/plugins/svg_vector
```

Use the isolated class in a scene:

```python
from svg_vector import install_svg_paint_patch

VectorSVG = install_svg_paint_patch(gradient_samples=24)
art = VectorSVG("/content/art.svg", height=4)
```

Or import the class directly:

```python
from svg_vector import VectorSVG
art = VectorSVG("/content/art.svg", height=4)
```

`install_svg_paint_patch()` configures and returns the isolated class. It does not alter
`manimgx.SVGMobject`. Importing the plugin alone also changes nothing.

## Regular Python / CLI usage

Add this directory to `PYTHONPATH` (or `sys.path`) before rendering:

```bash
PYTHONPATH=/path/to/manimgx-kit/plugins/svg_vector:$PYTHONPATH \
  manimgx render scene.py MyScene
```

The scene can use the same `VectorSVG` imports shown above.

## Scope and limitations

- SVG geometry remains vector paths; no SVG is converted to PNG/JPEG.
- Linear gradients and a tested subset of `clipPath` are handled by the compatibility layer.
- Radial gradients are approximated with nested vector bands; simple pattern tiles are repeated as
  clipped vector paths. Neither is browser-identical for every SVG feature.
- Basic single-style `<text>` nodes are emitted as ManimGX glyph paths (vector geometry); complex
  text layout, per-span styling, and font matching are not fully covered. Unsupported effects and
  paint-server constructs may warn or use a vector fallback.
- Clipping uses `skia-pathops` (`import pathops`), present in normal native ManimGX installs.
- The patch only affects objects created as `VectorSVG`; stock `SVGMobject` and non-SVG ManimGX
  operations are left unchanged.

Run the smoke test in the ManimGX environment:

```bash
PYTHONPATH=plugins/svg_vector python plugins/svg_vector/tests/test_svg_vector_plugin.py
```
