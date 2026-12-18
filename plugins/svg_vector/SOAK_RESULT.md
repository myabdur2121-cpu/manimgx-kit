# One-hour native-vector importer soak result

- ManimGX: PyPI wheel `0.1.1` (Python 3.13)
- Fixture set: 31 SVG files from the workspace regression suite
- Elapsed: 3,600 seconds
- `VectorSVG` imports: 27,099
- Stock `SVGMobject` isolation checks: 3,871
- Importer warnings observed: 13,118 (non-fatal feature/fallback warnings)
- Exceptions/assertion failures: 0
- Raster/image mobjects detected: 0
- Non-finite vector coordinates: 0

This is a stability and isolation soak for the tested fixture set, not proof of full browser SVG
specification parity. This run predates the subsequent simple pattern-tiling and SVG-text vector
support additions; those later additions pass the plugin regression test and a 31-fixture import
sweep, but have not had a second one-hour soak. Radial gradients and patterns remain vector
approximations rather than exact browser reproductions; no raster fallback is used.
