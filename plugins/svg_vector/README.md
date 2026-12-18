# ManimGX SVG Vector Importer (opt-in plugin)

This plugin provides `install_svg_paint_patch()` and `VectorSVG` as a companion module.
It is deliberately **not** installed automatically: ManimGX's stock `SVGMobject` behavior
remains the default until a scene explicitly calls the installer.

## Google Colab setup

Run after the kit repository has been cloned and `gx_magic.setup()` has registered the
`%manimgx_plugins` magic:

```python
%manimgx_plugins add /content/manimgx-kit/plugins/svg_vector
```

Then in a scene cell:

```python
from manimgx import SVGMobject
from svg_vector import install_svg_paint_patch

install_svg_paint_patch()  # before constructing SVG mobjects
art = SVGMobject("/content/art.svg")
```

The importer patch is process-local. Calling it a second time updates the gradient sample
count without stacking another copy of the patch. Importing `svg_vector` alone has no effect.

## Regular Python / CLI usage

Add this directory to `PYTHONPATH` (or `sys.path`) before rendering:

```bash
PYTHONPATH=/path/to/manimgx-kit/plugins/svg_vector:$PYTHONPATH \
  manimgx render scene.py MyScene
```

The scene can use the same imports shown above.

## Scope and limitations

- SVG geometry remains vector-native; the patch does not rasterize the artwork.
- Linear gradients and a supported subset of SVG `clipPath` are handled.
- Radial gradients and patterns may be approximated; unsupported vector effects or SVG features
  produce warnings/fallbacks and are not promised to match a browser exactly.
- Clipping uses `skia-pathops` (`import pathops`), already present in normal native ManimGX
  installations; platforms without that dependency retain the stock fallback.
- `install_svg_paint_patch()` changes the `SVGMobject` class for the current Python process.
  Call it before making any SVG objects that should use the enhanced behavior.

The tests under `tests/` check the stock-default behavior, explicit installation, gradient
sampling, cache-key updates, and the legacy `VectorSVG` adapter.
