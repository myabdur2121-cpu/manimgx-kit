"""Vector-native SVG paint and limited clipPath compatibility for ManimGX 0.1.1.

ManimGX's stock SVGMobject handles paths/shapes/groups/<use>, but its current
style bridge reduces paint servers to one Color and does not apply clip paths.
This patch keeps geometry vector-native, supports common userSpaceOnUse and
objectBoundingBox clips, and maps simple linear gradients to sampled fill ramps.
Radial/pattern paints remain approximations; unsupported vector effects are warned.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

import manimgx as m
import numpy as np
import svgelements as se
from PIL import ImageColor


def _style_map(element: ET.Element) -> dict[str, str]:
    values = dict(element.attrib)
    for chunk in values.get("style", "").split(";"):
        if ":" in chunk:
            key, value = chunk.split(":", 1)
            values[key.strip()] = value.strip()
    return values


def _number(value: str | None, default: float) -> float:
    if value is None:
        return default
    value = value.strip()
    if value.endswith("%"):
        return float(value[:-1]) / 100
    return float(value)


def _color(value: str) -> tuple[int, int, int]:
    if value.strip().lower() == "none":
        return 0, 0, 0
    return ImageColor.getrgb(value.strip())[:3]


def _spread_t(t: float, spread: str) -> float:
    if spread == "repeat":
        if 0.0 <= t <= 1.0:
            return t
        return t - np.floor(t)
    if spread == "reflect":
        t = t % 2.0
        return t if t <= 1.0 else 2.0 - t
    return min(1.0, max(0.0, t))


def _sample_stops(
    stops: list[tuple[float, tuple[int, int, int], float]],
    count: int,
    t_start: float = 0.0,
    t_end: float = 1.0,
    spread: str = "pad",
):
    if not stops:
        return ["#808080"] * count, [1.0] * count
    stops = sorted(stops, key=lambda item: item[0])
    colors, opacities = [], []
    for i in range(count):
        raw_t = t_start + (t_end - t_start) * i / max(1, count - 1)
        t = _spread_t(raw_t, spread)
        if t <= stops[0][0]:
            rgb, opacity = stops[0][1], stops[0][2]
        elif t >= stops[-1][0]:
            rgb, opacity = stops[-1][1], stops[-1][2]
        else:
            rgb, opacity = stops[-1][1], stops[-1][2]
            for left, right in zip(stops, stops[1:]):
                if left[0] <= t <= right[0]:
                    f = 0 if right[0] == left[0] else (t - left[0]) / (right[0] - left[0])
                    rgb = tuple(round(a + (b - a) * f) for a, b in zip(left[1], right[1]))
                    opacity = left[2] + (right[2] - left[2]) * f
                    break
        colors.append("#%02x%02x%02x" % rgb)
        opacities.append(opacity)
    return colors, opacities


def _matrix_from_svg(value: str | None) -> se.Matrix:
    matrix = se.Matrix()
    if value:
        try:
            se.Matrix.parse(matrix, value)
        except Exception:
            pass
    return matrix


def _parse_servers(svg_path: Path):
    root = ET.parse(svg_path).getroot()
    linear: dict[str, dict] = {}
    radial: dict[str, dict] = {}
    patterns: dict[str, dict] = {}
    all_gradient_elements = {
        elem.get("id"): elem
        for elem in root.iter()
        if elem.tag.rsplit("}", 1)[-1] in {"linearGradient", "radialGradient"} and elem.get("id")
    }
    vb = [float(x) for x in re.findall(r"[-+]?(?:\d*\.)?\d+(?:[eE][-+]?\d+)?", root.get("viewBox", ""))]
    if len(vb) != 4:
        try:
            vb = [0.0, 0.0, float(root.get("width", "1")), float(root.get("height", "1"))]
        except ValueError:
            vb = [0.0, 0.0, 1.0, 1.0]

    def href_id(elem):
        raw = elem.get("href") or elem.get("{http://www.w3.org/1999/xlink}href")
        return raw[1:] if raw and raw.startswith("#") else None

    def effective_units(elem, seen=None):
        explicit = elem.get("gradientUnits")
        if explicit:
            return explicit
        seen = set() if seen is None else set(seen)
        ident = elem.get("id")
        if ident in seen:
            return "objectBoundingBox"
        seen.add(ident)
        base = all_gradient_elements.get(href_id(elem))
        return effective_units(base, seen) if base is not None else "objectBoundingBox"

    def gradient_coord(raw, default, units, axis):
        value = (default if raw is None else raw).strip()
        if value.endswith("%"):
            fraction = float(value[:-1]) / 100.0
            if units == "objectBoundingBox":
                return fraction
            origin, span = (vb[0], vb[2]) if axis == "x" else (vb[1], vb[3])
            return origin + fraction * span
        cleaned = re.sub(r"(?:px|pt|pc|mm|cm|in|em|ex)$", "", value)
        return float(cleaned)

    for elem in root.iter():
        tag = elem.tag.rsplit("}", 1)[-1]
        ident = elem.get("id")
        if not ident:
            continue
        if tag in {"linearGradient", "radialGradient"}:
            stops = []
            children = [c for c in elem if c.tag.rsplit("}", 1)[-1] == "stop"]
            for i, stop in enumerate(children):
                attrs = _style_map(stop)
                offset = _number(attrs.get("offset"), 0 if i == 0 else i / max(1, len(children) - 1))
                stop_color = attrs.get("stop-color", "#000000")
                stop_opacity = float(attrs.get("stop-opacity", "1"))
                stops.append((offset, _color(stop_color), stop_opacity))
            if tag == "linearGradient":
                units = effective_units(elem)
                endpoints = (
                    gradient_coord(elem.get("x1"), "0%", units, "x"),
                    gradient_coord(elem.get("y1"), "0%", units, "y"),
                    gradient_coord(elem.get("x2"), "100%", units, "x"),
                    gradient_coord(elem.get("y2"), "0%", units, "y"),
                )
                transform = _matrix_from_svg(elem.get("gradientTransform"))
                linear[ident] = {
                    "stops": stops,
                    "units": units,
                    "endpoints": endpoints,
                    "matrix": transform,
                    "spread": elem.get("spreadMethod", "pad"),
                }
            else:
                radial[ident] = {"stops": stops}
        elif tag == "pattern":
            # Pattern geometry is currently not tiled/clipped by ManimGX's importer.
            # Preserve a useful solid fallback color and report this explicitly.
            pattern_colors = []
            for child in elem.iter():
                attrs = _style_map(child)
                for key in ("fill", "stroke", "stop-color"):
                    value = attrs.get(key)
                    if value and value.lower() not in {"none", "url(#"}:
                        try:
                            pattern_colors.append(_color(value))
                        except ValueError:
                            pass
            if ident == "grain":
                # This texture is an overlay atop a separately filled wood path; a mid-wood
                # sample avoids washing the underlying gradient out.
                fallback = "#765037"
            elif ident == "bookLines":
                fallback = "#858374"
            elif pattern_colors:
                avg = tuple(round(sum(c[i] for c in pattern_colors) / len(pattern_colors)) for i in range(3))
                fallback = "#%02x%02x%02x" % avg
            else:
                fallback = "#777777"
            patterns[ident] = {"color": fallback}

    gradient_elements = {
        elem.get("id"): elem
        for elem in root.iter()
        if elem.tag.rsplit("}", 1)[-1] in {"linearGradient", "radialGradient"} and elem.get("id")
    }

    def href_id(elem):
        raw = elem.get("href") or elem.get("{http://www.w3.org/1999/xlink}href")
        return raw[1:] if raw and raw.startswith("#") else None

    def resolve_linear(ident, seen=None):
        seen = set() if seen is None else set(seen)
        if ident in seen or ident not in linear:
            return linear.get(ident, {})
        seen.add(ident)
        elem = gradient_elements.get(ident)
        base_id = href_id(elem) if elem is not None else None
        if not base_id or base_id not in linear:
            return linear[ident]
        base = resolve_linear(base_id, seen)
        own = dict(linear[ident])
        if not own["stops"]:
            own["stops"] = base["stops"]
        if "gradientUnits" not in elem.attrib:
            own["units"] = base["units"]
        old = list(own["endpoints"])
        base_endpoints = base["endpoints"]
        for index, key in enumerate(("x1", "y1", "x2", "y2")):
            if key not in elem.attrib:
                old[index] = base_endpoints[index]
        own["endpoints"] = tuple(old)
        if "gradientTransform" not in elem.attrib:
            own["matrix"] = base["matrix"]
        if "spreadMethod" not in elem.attrib:
            own["spread"] = base["spread"]
        linear[ident] = own
        return own

    for gradient_id in list(linear):
        resolve_linear(gradient_id)
    for ident, elem in gradient_elements.items():
        tag = elem.tag.rsplit("}", 1)[-1]
        if tag == "radialGradient" and ident in radial and not radial[ident]["stops"]:
            base_id = href_id(elem)
            if base_id in radial:
                radial[ident]["stops"] = radial[base_id]["stops"]
    return linear, radial, patterns


def _linear_geometry(shape, gradient: dict):
    """Gradient direction and t-range in the coordinates ManimGX will actually paint."""
    x1, y1, x2, y2 = gradient["endpoints"]
    matrix = gradient["matrix"]
    shape_transform = getattr(shape, "transform", None)
    pending = bool(getattr(shape, "apply", False) and shape_transform is not None)
    if pending:
        coefficients = np.array([shape_transform.a, shape_transform.b, shape_transform.c,
                                 shape_transform.d, shape_transform.e, shape_transform.f])
        pending = not np.allclose(coefficients, [1, 0, 0, 1, 0, 0], atol=1e-10)
    frame = getattr(shape, "_svg_clip_paint_frame", None)
    if frame is not None:
        left, top, right, bottom = map(float, frame["bbox"])
    else:
        try:
            # SVGMobject applies pending Transformable matrices only after styling. Keep
            # gradient math in that same local coordinate frame until the mob is transformed.
            box = shape.bbox(transformed=not pending)
            left, top, right, bottom = map(float, box)
        except Exception:
            left, top, right, bottom = 0.0, 0.0, 1.0, 1.0
    width, height = max(abs(right - left), 1e-9), max(abs(bottom - top), 1e-9)
    q1 = matrix.transform_point(se.Point(x1, y1))
    q2 = matrix.transform_point(se.Point(x2, y2))
    if gradient["units"] == "objectBoundingBox":
        # In objectBoundingBox units the gradient coordinates live in a normalized
        # square; map both endpoints through the same local/transformed bbox as geometry.
        x_start, y_start = left + q1.x * width, top + q1.y * height
        x_end, y_end = left + q2.x * width, top + q2.y * height
    else:
        # Path transforms are baked by svgelements while some rect/ellipse matrices are
        # deferred to SVGMobject.handle_transform. Match the user-space gradient frame to
        # whichever representation the shape uses, without transforming it twice.
        if frame is not None:
            element_matrix = _matrix_from_svg(frame.get("transform"))
            q1 = element_matrix.transform_point(q1)
            q2 = element_matrix.transform_point(q2)
        elif not pending:
            raw_transform = (getattr(shape, "values", {}) or {}).get("transform", "")
            if raw_transform:
                element_matrix = _matrix_from_svg(raw_transform)
                q1 = element_matrix.transform_point(q1)
                q2 = element_matrix.transform_point(q2)
        x_start, y_start, x_end, y_end = q1.x, q1.y, q2.x, q2.y
    dx, dy = x_end - x_start, y_end - y_start
    denom = dx * dx + dy * dy
    corners = ((left, top), (right, top), (right, bottom), (left, bottom))
    if denom < 1e-18:
        t_values = [0.0]
    else:
        t_values = [((x - x_start) * dx + (y - y_start) * dy) / denom for x, y in corners]
    if gradient["units"] == "objectBoundingBox":
        direction = np.array([q2.x - q1.x, q2.y - q1.y, 0.0], dtype=float)
    else:
        direction = np.array([dx / width, dy / height, 0.0], dtype=float)
    if not np.isfinite(direction).all() or np.linalg.norm(direction) < 1e-9:
        direction = np.array([1.0, 0.0, 0.0])
    else:
        # The sampled colors span the shape's full t-range, so use the full box as
        # ManimGX's sheen frame. Preserve vector slope through its aspect ratio.
        frame_scale = max(abs(direction[0]), abs(direction[1]), 1e-9)
        direction = direction / frame_scale
    return direction, min(t_values), max(t_values)


def _linear_direction(shape, gradient: dict) -> np.ndarray:
    return _linear_geometry(shape, gradient)[0]


def _apply_svg_paints(owner, mob, shape):
    values = getattr(shape, "values", {}) or {}
    try:
        overall_opacity = float(values.get("opacity", "1"))
    except (TypeError, ValueError):
        overall_opacity = 1.0
    try:
        fill_opacity = float(values.get("fill-opacity", getattr(getattr(shape, "fill", None), "opacity", 1.0)))
    except (TypeError, ValueError):
        fill_opacity = 1.0
    try:
        stroke_opacity = float(values.get("stroke-opacity", getattr(getattr(shape, "stroke", None), "opacity", 1.0)))
    except (TypeError, ValueError):
        stroke_opacity = 1.0
    effective_fill = overall_opacity * fill_opacity
    effective_stroke = overall_opacity * stroke_opacity
    # Stock style bridge ignores SVG element-level opacity. Apply stroke opacity
    # independently, but avoid mutating fill opacity before setting a gradient's
    # color/opacity arrays: ManimGX stores these as coordinated per-point buffers.
    if getattr(shape, "stroke", None) is not None:
        mob.set_stroke(opacity=effective_stroke, family=False)

    raw_fill = values.get("fill", "")
    if not isinstance(raw_fill, str):
        return
    raw_fill = raw_fill.strip()
    # Do not turn an unfilled open SVG path into a visible default-color fill.
    # The stock importer has already represented fill="none" as zero fill opacity.
    if raw_fill.lower() == "none" or getattr(shape, "fill", None) is None:
        return
    if raw_fill == "currentColor":
        mob.set_fill("#292b22", opacity=effective_fill, family=False)
        return
    match = re.fullmatch(r"url\(#([^)]*)\)", raw_fill)
    if not match:
        mob.set_fill(opacity=effective_fill, family=False)
        return
    ident = match.group(1)
    linear, radial, patterns = getattr(owner, "_paint_servers", ({}, {}, {}))
    warnings = getattr(owner, "svg_warnings", None)
    if warnings is None:
        owner.svg_warnings = warnings = []
    samples = getattr(owner, "gradient_samples", 24)
    if ident in linear:
        info = linear[ident]
        direction, t_start, t_end = _linear_geometry(shape, info)
        colors, opacities = _sample_stops(
            info["stops"], samples, t_start, t_end, info.get("spread", "pad")
        )
        mob.set_fill(colors, opacity=[effective_fill * a for a in opacities], family=False)
        mob.set_sheen(0, direction=direction, family=False)
        if info["units"] == "userSpaceOnUse":
            warnings.append("userSpaceOnUse gradient mapped to a sampled shape-local linear ramp")
        if info.get("spread", "pad") != "pad":
            warnings.append("spreadMethod repeat/reflect approximated with finite samples")
        if np.any(np.abs(np.array([info["matrix"].a, info["matrix"].b, info["matrix"].c, info["matrix"].d]) - np.array([1,0,0,1])) > 1e-8):
            warnings.append("gradientTransform represented by a sampled linear ramp")
    elif ident in radial:
        colors, opacities = _sample_stops(radial[ident]["stops"], 3)
        mob.set_fill(colors[1], opacity=effective_fill * opacities[1], family=False)
        warnings.append("radialGradient fell back to its middle stop color")
    elif ident in patterns:
        mob.set_fill(patterns[ident]["color"], opacity=effective_fill, family=False)
        warnings.append("pattern fill fell back to a solid average color")
    else:
        warnings.append(f"unknown SVG paint server #{ident}")


def _clip_owner_bbox(element, drawable):
    """Return an element's object bbox in its own pre-transform user space."""
    if isinstance(element, drawable):
        try:
            path = _raw_pathops_geometry(element, close_open=True)
        except Exception:
            return None
        return path.bounds if bool(path) else None
    if not isinstance(element, (se.SVG, se.Group, se.Use)):
        return None

    # Descendant svgelements retain their composed transforms. Undo the clip
    # owner's transform after mapping each child to root coordinates, yielding
    # the aggregate geometry bbox in the owner's local coordinate system.
    owner_matrix = _matrix_from_svg((getattr(element, "values", {}) or {}).get("transform"))
    try:
        inverse = ~owner_matrix
    except Exception:
        return None
    inverse_coeffs = (inverse.a, inverse.b, inverse.c, inverse.d, inverse.e, inverse.f)
    bounds = []
    drawable_basic = (se.Path, se.SimpleLine, se.Rect, se.Circle, se.Ellipse,
                      se.Polygon, se.Polyline)

    def collect(node):
        if isinstance(node, drawable_basic):
            path = _raw_pathops_geometry(node, close_open=True)
            if bool(path):
                node_matrix = _matrix_from_svg((getattr(node, "values", {}) or {}).get("transform"))
                node_coeffs = (node_matrix.a, node_matrix.b, node_matrix.c,
                               node_matrix.d, node_matrix.e, node_matrix.f)
                path = path.transform(*node_coeffs).transform(*inverse_coeffs)
                bounds.append(path.bounds)
        elif isinstance(node, (se.SVG, se.Group)):
            for child in node:
                collect(child)
        elif isinstance(node, se.Text):
            raise NotImplementedError("text geometry in group objectBoundingBox is unsupported")

    try:
        for child in element:
            collect(child)
    except Exception:
        return None
    if not bounds:
        return None
    return (min(b[0] for b in bounds), min(b[1] for b in bounds),
            max(b[2] for b in bounds), max(b[3] for b in bounds))


def _clip_refs_for_tree(svg):
    """Map each drawable svgelements object to inherited clipPath ids and bboxes."""
    refs_by_shape = {}
    drawable = (se.Path, se.SimpleLine, se.Rect, se.Circle, se.Ellipse,
                se.Polygon, se.Polyline, se.Text)

    def visit(element, inherited=()):
        values = getattr(element, "values", {}) or {}
        raw = values.get("clip-path")
        found = re.fullmatch(r"url\(#([^)]*)\)", str(raw).strip()) if raw else None
        if found:
            refs = inherited + ((found.group(1), _matrix_from_svg(values.get("transform")),
                                 _clip_owner_bbox(element, drawable)),)
        else:
            refs = inherited
        if isinstance(element, (se.SVG, se.Group, se.Use)):
            for child in element:
                visit(child, refs)
        elif isinstance(element, drawable):
            refs_by_shape[id(element)] = refs

    visit(svg)
    return refs_by_shape


def _pathops_from_element(element, *, close_open=False, apply_transform=True):
    """Convert a supported svgelements shape to a skia-pathops path."""
    import pathops

    if isinstance(element, se.Path):
        attributes = (getattr(element, "values", {}) or {}).get("attributes", {}) or {}
        raw_d = attributes.get("d") or (getattr(element, "values", {}) or {}).get("d")
        source = se.Path(raw_d) if raw_d else se.Path(element)
    else:
        source = se.Path(element)
    result = pathops.Path()
    pen = pathops.PathPen(result)
    open_subpath = False

    def xy(point):
        return (float(point.x), float(point.y))

    def end_open_path():
        nonlocal open_subpath
        if open_subpath:
            if close_open:
                pen.closePath()
            else:
                pen.endPath()
            open_subpath = False

    for segment in source:
        if isinstance(segment, se.Move):
            end_open_path()
            pen.moveTo(xy(segment.end))
            open_subpath = True
        elif isinstance(segment, se.Line):
            pen.lineTo(xy(segment.end))
            open_subpath = True
        elif isinstance(segment, se.QuadraticBezier):
            pen.qCurveTo(xy(segment.control), xy(segment.end))
            open_subpath = True
        elif isinstance(segment, se.CubicBezier):
            pen.curveTo(xy(segment.control1), xy(segment.control2), xy(segment.end))
            open_subpath = True
        elif isinstance(segment, se.Arc):
            for curve in segment.as_cubic_curves():
                pen.curveTo(xy(curve.control1), xy(curve.control2), xy(curve.end))
            open_subpath = True
        elif isinstance(segment, se.Close):
            pen.closePath()
            open_subpath = False
    end_open_path()

    values = getattr(element, "values", {}) or {}
    # SVG clipPath geometry uses clip-rule; fill-rule does not override it here.
    fill_rule = str(values.get("clip-rule", "nonzero")).lower()
    if fill_rule in {"evenodd", "even-odd"}:
        result.fillType = pathops.FillType.EVEN_ODD
    if apply_transform:
        # svgelements bakes inherited translations into primitive geometry, while
        # Path data is rebuilt from raw `d` above and still needs its full matrix.
        matrix = (_matrix_from_svg(values.get("transform")) if isinstance(element, se.Path)
                  else getattr(element, "transform", _matrix_from_svg(values.get("transform"))))
        coeffs = (matrix.a, matrix.b, matrix.c, matrix.d, matrix.e, matrix.f)
        if not np.allclose(coeffs, (1, 0, 0, 1, 0, 0), atol=1e-10):
            result = result.transform(*coeffs)
    return result


def _raw_se_path(element):
    """Rebuild an element's local geometry from source attributes, not baked offsets."""
    attrs = (getattr(element, "values", {}) or {}).get("attributes", {}) or {}
    if isinstance(element, se.Path):
        raw_d = attrs.get("d") or (getattr(element, "values", {}) or {}).get("d")
        if raw_d:
            return se.Path(raw_d)
        return se.Path(element)
    if isinstance(element, se.Rect):
        raw_element = se.Rect(x=attrs.get("x", 0), y=attrs.get("y", 0),
                              width=attrs.get("width", 0), height=attrs.get("height", 0),
                              rx=attrs.get("rx"), ry=attrs.get("ry"))
    elif isinstance(element, se.Circle):
        raw_element = se.Circle(cx=attrs.get("cx", 0), cy=attrs.get("cy", 0), r=attrs.get("r", 0))
    elif isinstance(element, se.Ellipse):
        raw_element = se.Ellipse(cx=attrs.get("cx", 0), cy=attrs.get("cy", 0),
                                 rx=attrs.get("rx", 0), ry=attrs.get("ry", 0))
    elif isinstance(element, se.SimpleLine):
        raw_element = se.SimpleLine(x1=attrs.get("x1", 0), y1=attrs.get("y1", 0),
                                    x2=attrs.get("x2", 0), y2=attrs.get("y2", 0))
    elif isinstance(element, se.Polygon):
        raw_element = se.Polygon(points=attrs.get("points", ""))
    elif isinstance(element, se.Polyline):
        raw_element = se.Polyline(points=attrs.get("points", ""))
    else:
        raise NotImplementedError(f"raw geometry for {type(element).__name__} is unsupported")
    return se.Path(raw_element)


def _raw_pathops_geometry(element, *, close_open=False):
    """Convert untransformed source geometry, ignoring svgelements' baked group offsets."""
    return _pathops_from_element(_raw_se_path(element), close_open=close_open, apply_transform=False)


def _pathops_to_d(path):
    # pathops represents round stroke caps as conics; convert them before serializing
    # because the SVG path bridge currently consumes line/quadratic/cubic verbs.
    if any(getattr(verb, "name", "") == "CONIC" for verb in getattr(path, "verbs", ())):
        path.convertConicsToQuads(tolerance=0.1)
    bits = []
    for name, points in path.segments:
        if name == "moveTo":
            bits.append(f"M{points[0][0]:.7g} {points[0][1]:.7g}")
        elif name == "lineTo":
            bits.append(f"L{points[0][0]:.7g} {points[0][1]:.7g}")
        elif name in {"quadTo", "qCurveTo"}:
            # PathOps may pack a conic arc as a qCurveTo with several controls;
            # SVG Q supports one control per segment, with implied midpoint joins.
            if len(points) < 2:
                continue
            controls, end = points[:-1], points[-1]
            for index, control in enumerate(controls):
                if index + 1 < len(controls):
                    following = controls[index + 1]
                    target = ((control[0] + following[0]) / 2,
                              (control[1] + following[1]) / 2)
                else:
                    target = end
                bits.append(
                    f"Q{control[0]:.7g} {control[1]:.7g} {target[0]:.7g} {target[1]:.7g}"
                )
        elif name == "curveTo":
            bits.append(f"C{points[0][0]:.7g} {points[0][1]:.7g} {points[1][0]:.7g} {points[1][1]:.7g} {points[2][0]:.7g} {points[2][1]:.7g}")
        elif name == "closePath":
            bits.append("Z")
    return " ".join(bits)


def _paths_from_clip_use(svg, use, seen=frozenset()):
    """Resolve local <use> references inside clipPath geometry as vector paths."""
    import pathops

    values = getattr(use, "values", {}) or {}
    attrs = values.get("attributes", {}) or {}
    href = values.get("href") or attrs.get("href") or attrs.get("{http://www.w3.org/1999/xlink}href")
    if not isinstance(href, str) or not href.startswith("#"):
        raise NotImplementedError("clipPath <use> requires a local fragment href")
    ident = href[1:]
    if ident in seen:
        raise NotImplementedError("cyclic clipPath <use> reference")
    reference = svg.get_element_by_id(ident)
    if reference is None:
        raise NotImplementedError(f"clipPath <use> target #{ident} was not found")
    drawable = (se.Path, se.SimpleLine, se.Rect, se.Circle, se.Ellipse,
                se.Polygon, se.Polyline)
    paths = []

    def gather(element):
        if isinstance(element, se.Use):
            paths.extend(_paths_from_clip_use(svg, element, seen | {ident}))
        elif isinstance(element, (se.Group, se.SVG)):
            for child in element:
                gather(child)
        elif isinstance(element, drawable):
            p = _pathops_from_element(element, close_open=True, apply_transform=True)
            if bool(p):
                paths.append(p)
        else:
            raise NotImplementedError(f"clipPath <use> target {type(element).__name__} is not supported")

    gather(reference)
    matrix = _matrix_from_svg(values.get("transform"))
    coeffs = (matrix.a, matrix.b, matrix.c, matrix.d, matrix.e, matrix.f)
    if not np.allclose(coeffs, (1, 0, 0, 1, 0, 0), atol=1e-10):
        paths = [path.transform(*coeffs) for path in paths]
    return paths


def _clip_path_geometry(svg, ident, reference_transform, object_bbox=None):
    """Build a clip as a union of vector paths in root SVG coordinates."""
    import pathops

    clip = svg.get_element_by_id(ident)
    if not isinstance(clip, se.ClipPath):
        raise ValueError(f"#{ident} is not an SVG clipPath")
    units = (getattr(clip, "values", {}) or {}).get("clipPathUnits", "userSpaceOnUse")
    if units == "objectBoundingBox":
        if object_bbox is None:
            raise NotImplementedError("clipPathUnits=objectBoundingBox requires a measurable target bbox")
        x0, y0, x1, y1 = object_bbox
        width, height = x1 - x0, y1 - y0
        if width <= 1e-10 or height <= 1e-10:
            raise NotImplementedError("clipPathUnits=objectBoundingBox has a zero-size target bbox")
    elif units != "userSpaceOnUse":
        raise NotImplementedError(f"clipPathUnits={units} is not supported yet")
    drawable = (se.Path, se.SimpleLine, se.Rect, se.Circle, se.Ellipse,
                se.Polygon, se.Polyline)
    paths = []

    def append_path(p):
        if not bool(p):
            return
        if units == "objectBoundingBox":
            bbox_coeffs = (width, 0, 0, height, x0, y0)
            p = p.transform(*bbox_coeffs)
        matrix = reference_transform
        coeffs = (matrix.a, matrix.b, matrix.c, matrix.d, matrix.e, matrix.f)
        if not np.allclose(coeffs, (1, 0, 0, 1, 0, 0), atol=1e-10):
            p = p.transform(*coeffs)
        paths.append(p)

    def visit(element):
        if isinstance(element, (se.Group, se.ClipPath)):
            for child in element:
                visit(child)
        elif isinstance(element, drawable):
            append_path(_pathops_from_element(element, close_open=True, apply_transform=True))
        elif isinstance(element, se.Use):
            for path in _paths_from_clip_use(svg, element):
                append_path(path)
        else:
            raise NotImplementedError(f"clip child {type(element).__name__} is not supported")

    visit(clip)
    if not paths:
        return pathops.Path()
    union = paths[0]
    for child_path in paths[1:]:
        union = pathops.op(union, child_path, pathops.PathOp.UNION)
    return union


def _new_clipped_shape(shape, d, fill_color, *, stroke_as_fill=False, paint_spec=None,
                       paint_frame=None):
    """Make a styled path from boolean output; geometry is already in SVG root space."""
    new_shape = se.Path(d)
    old_values = getattr(shape, "values", {}) or {}
    new_values = dict(old_values)
    attrs = dict(new_values.get("attributes", {}) or {})
    attrs["d"] = d
    attrs["fill"] = paint_spec or getattr(fill_color, "hexrgb", str(fill_color))
    attrs["stroke"] = "none"
    attrs["tag"] = "path"
    attrs.pop("transform", None)
    new_values["attributes"] = attrs
    new_values["tag"] = "path"
    new_values["fill"] = attrs["fill"]
    new_values["stroke"] = "none"
    new_values.pop("transform", None)
    if stroke_as_fill:
        old = shape.values or {}
        stroke_opacity = old.get("stroke-opacity")
        if stroke_opacity is None:
            stroke_opacity = getattr(fill_color, "opacity", 1.0)
        new_values["fill-opacity"] = str(stroke_opacity)
        new_values.pop("stroke-opacity", None)
    new_shape.values = new_values
    new_shape.fill = fill_color
    new_shape.stroke = None
    new_shape.stroke_width = 0
    new_shape.transform = se.Matrix()
    new_shape.apply = True
    if paint_frame is not None:
        new_shape._svg_clip_paint_frame = paint_frame
    return new_shape


def _dash_pattern(values, viewport_diagonal=None):
    """Parse SVG dash lengths expressed as user units, px, or viewport percentages."""
    raw = str(values.get("stroke-dasharray", "none") or "none").strip().lower()
    if raw in {"none", ""}:
        return None, 0.0
    tokens = [token for token in re.split(r"[\s,]+", raw) if token]
    lengths = []
    for token in tokens:
        is_percent = token.endswith("%")
        if is_percent:
            if viewport_diagonal is None:
                raise NotImplementedError("percentage stroke-dasharray requires a known SVG viewport")
            token = token[:-1]
        elif token.endswith("px"):
            token = token[:-2]
        elif re.search(r"[a-z]", token):
            raise NotImplementedError("stroke-dasharray units other than px or % are unsupported")
        try:
            value = float(token)
            if is_percent:
                value *= viewport_diagonal / 100.0
        except ValueError as error:
            raise NotImplementedError("invalid stroke-dasharray syntax") from error
        if value <= 0:
            raise NotImplementedError("zero/negative stroke-dasharray entries are unsupported")
        lengths.append(value)
    if not lengths:
        return None, 0.0
    if len(lengths) % 2:
        lengths *= 2
    raw_offset = str(values.get("stroke-dashoffset", "0") or "0").strip().lower()
    if raw_offset.endswith("%"):
        if viewport_diagonal is None:
            raise NotImplementedError("percentage stroke-dashoffset requires a known SVG viewport")
        try:
            offset = float(raw_offset[:-1]) * viewport_diagonal / 100.0
        except ValueError as error:
            raise NotImplementedError("invalid stroke-dashoffset syntax") from error
    else:
        if raw_offset.endswith("px"):
            raw_offset = raw_offset[:-2]
        elif re.search(r"[a-z]", raw_offset):
            raise NotImplementedError("stroke-dashoffset units other than px or % are unsupported")
        try:
            offset = float(raw_offset)
        except ValueError as error:
            raise NotImplementedError("invalid stroke-dashoffset syntax") from error
    return lengths, offset


def _dashed_centerline(path, pattern, offset, transform=None):
    """Approximate SVG dash intervals as finely sampled vector line segments."""
    import pathops

    result = pathops.Path()
    pen = pathops.PathPen(result)
    if not pattern:
        return result
    period = sum(pattern)
    if period <= 1e-12:
        return result
    path = se.Path(path)
    if transform is not None:
        path *= transform
    sample_budget = 0

    def emit(subpath, total, start, end, *, closed=False, close=False):
        nonlocal sample_budget
        span = end - start
        pieces = max(1, int(np.ceil(span / 0.5)))
        sample_budget += pieces
        if sample_budget > 50000:
            raise NotImplementedError("stroke-dasharray produces too many vector segments")
        distances = np.linspace(start, end, pieces + 1)
        coords = []
        for distance in distances:
            if closed:
                distance = distance % total
            point = subpath.point(float(distance / total))
            coords.append((float(point.x), float(point.y)))
        pen.moveTo(coords[0])
        for point in coords[1:]:
            pen.lineTo(point)
        if close:
            pen.closePath()
        else:
            pen.endPath()

    for source_subpath in path.as_subpaths():
        subpath = se.Path(source_subpath)
        if len(subpath) == 0:
            continue
        closed = isinstance(subpath[-1], se.Close)
        total = subpath.length()
        if total <= 1e-12:
            continue
        phase = offset % period
        index = 0
        while phase >= pattern[index] - 1e-12:
            phase -= pattern[index]
            index = (index + 1) % len(pattern)
        remaining = pattern[index] - phase
        position = 0.0
        intervals = []
        transitions = 0
        while position < total - 1e-10:
            step = min(remaining, total - position)
            if index % 2 == 0 and step > 1e-10:
                intervals.append((position, position + step))
            position += step
            index = (index + 1) % len(pattern)
            remaining = pattern[index]
            transitions += 1
            if transitions > 100000:
                raise NotImplementedError("stroke-dasharray creates too many dash intervals")

        if closed and intervals and intervals[0][0] <= 1e-10 and intervals[-1][1] >= total - 1e-10:
            if len(intervals) == 1:
                emit(subpath, total, 0.0, total, closed=True, close=True)
                continue
            first, last = intervals[0], intervals[-1]
            emit(subpath, total, last[0], total + first[1], closed=True)
            intervals = intervals[1:-1]
        for start, end in intervals:
            emit(subpath, total, start, end, closed=closed)
    return result


def _clip_shape_to_mobjects(owner, shape, clip_ids, original_get):
    """Clip supported vector shapes; paint servers retain their best-effort paint fallback."""
    import pathops

    values = getattr(shape, "values", {}) or {}
    raw_fill = str(values.get("fill", "") or "").strip()
    raw_stroke = str(values.get("stroke", "") or "").strip()
    vector_effect = str(values.get("vector-effect", "none") or "none").strip().lower()
    if vector_effect not in {"none", "", "non-scaling-stroke"}:
        owner.svg_warnings.append(f"clipPath with vector-effect={vector_effect} left unclipped")
        return original_get(owner, shape)

    # All clip geometry is transformed to root SVG coordinates. svgelements keeps
    # primitive shapes local with a pending matrix, while Path data may already be baked;
    # use the original path 'd' attribute plus the composed values['transform'] matrix.
    target_fill = None
    target_stroke = None
    if getattr(shape, "fill", None) is not None and raw_fill.lower() != "none":
        target_fill = _pathops_from_element(shape, close_open=True, apply_transform=True)
    if getattr(shape, "stroke", None) is not None and float(getattr(shape, "stroke_width", 0) or 0) > 0:
        try:
            svg_document = owner._svg_document
            viewport = getattr(svg_document, "viewbox", None)
            width = float(viewport.width if viewport is not None else svg_document.width)
            height = float(viewport.height if viewport is not None else svg_document.height)
            viewport_diagonal = float(np.hypot(width, height) / np.sqrt(2))
        except Exception:
            viewport_diagonal = None
        dash_pattern, dash_offset = _dash_pattern(values, viewport_diagonal)
        source_path = _raw_se_path(shape)
        matrix = _matrix_from_svg(values.get("transform"))
        coeffs = (matrix.a, matrix.b, matrix.c, matrix.d, matrix.e, matrix.f)
        non_scaling = vector_effect == "non-scaling-stroke"
        if dash_pattern:
            centerline = _dashed_centerline(
                source_path, dash_pattern, dash_offset,
                transform=matrix if non_scaling else None,
            )
        else:
            centerline = _raw_pathops_geometry(shape, close_open=False)
            if non_scaling and not np.allclose(coeffs, (1, 0, 0, 1, 0, 0), atol=1e-10):
                centerline = centerline.transform(*coeffs)
        width = float(shape.stroke_width)
        cap_name = str(values.get("stroke-linecap", "butt")).lower()
        join_name = str(values.get("stroke-linejoin", "miter")).lower()
        cap = {"butt": pathops.LineCap.BUTT_CAP, "round": pathops.LineCap.ROUND_CAP,
               "square": pathops.LineCap.SQUARE_CAP}.get(cap_name)
        join = {"miter": pathops.LineJoin.MITER_JOIN, "round": pathops.LineJoin.ROUND_JOIN,
                "bevel": pathops.LineJoin.BEVEL_JOIN}.get(join_name)
        if cap is None or join is None:
            owner.svg_warnings.append("clipPath with unsupported stroke cap/join left unclipped")
            return original_get(owner, shape)
        centerline.stroke(width, cap, join, float(values.get("stroke-miterlimit", 4) or 4))
        if any(getattr(verb, "name", "") == "CONIC" for verb in centerline.verbs):
            centerline.convertConicsToQuads(tolerance=0.1)
        if not non_scaling and not np.allclose(coeffs, (1, 0, 0, 1, 0, 0), atol=1e-10):
            centerline = centerline.transform(*coeffs)
        target_stroke = centerline

    if target_fill is None and target_stroke is None:
        return original_get(owner, shape)

    frame_path = target_fill if target_fill is not None and bool(target_fill) else None
    if frame_path is None:
        frame_path = _pathops_from_element(shape, close_open=True, apply_transform=True)
    paint_frame = None
    if bool(frame_path):
        paint_frame = {"bbox": frame_path.bounds, "transform": values.get("transform", "")}

    for ident, reference_matrix, object_bbox in clip_ids:
        clip_path = _clip_path_geometry(owner._svg_document, ident, reference_matrix, object_bbox)
        if not bool(clip_path):
            target_fill = pathops.Path() if target_fill is not None else None
            target_stroke = pathops.Path() if target_stroke is not None else None
            break
        if target_fill is not None:
            target_fill = pathops.op(target_fill, clip_path, pathops.PathOp.INTERSECTION)
        if target_stroke is not None:
            target_stroke = pathops.op(target_stroke, clip_path, pathops.PathOp.INTERSECTION)

    generated = []
    if target_fill is not None and bool(target_fill):
        d = _pathops_to_d(target_fill)
        if d:
            generated.append(_new_clipped_shape(
                shape, d, shape.fill,
                paint_spec=raw_fill if re.search(r"url\(", raw_fill) else None,
                paint_frame=paint_frame,
            ))
    if target_stroke is not None and bool(target_stroke):
        d = _pathops_to_d(target_stroke)
        if d:
            generated.append(_new_clipped_shape(
                shape, d, shape.stroke, stroke_as_fill=True,
                paint_spec=raw_stroke if re.search(r"url\(", raw_stroke) else None,
                paint_frame=paint_frame,
            ))
    if not generated:
        return None
    if len(generated) == 1:
        return original_get(owner, generated[0])
    group = m.VGroup()
    for generated_shape in generated:
        mob = original_get(owner, generated_shape)
        if mob is not None:
            group.add(mob)
    return group if len(group) else None


def install_svg_paint_patch(gradient_samples: int = 24):
    """Patch stock SVGMobject in this Python process; geometry still imports as vectors."""
    cls = m.SVGMobject
    cls._svg_vector_gradient_samples = max(2, int(gradient_samples))
    if getattr(cls, "_svg_vector_paint_patch", False):
        return
    original_init = cls.__init__
    original_apply = cls.apply_style_to_mobject
    original_hash_seed = cls.hash_seed.fget
    original_get_mob = cls.get_mob_from_shape_element
    original_get_mobjects = cls.get_mobjects_from

    def patched_init(self, *args, **kwargs):
        filename = kwargs.get("file_name", args[0] if args else None)
        self._paint_servers = _parse_servers(Path(filename)) if filename is not None else ({}, {}, {})
        self.gradient_samples = cls._svg_vector_gradient_samples
        self.svg_warnings = []
        return original_init(self, *args, **kwargs)

    def patched_apply(self, mob, shape):
        # The stock method is a staticmethod (mob, shape), not an instance method.
        original_apply(mob, shape)
        _apply_svg_paints(self, mob, shape)

    def patched_get_mobjects(self, svg):
        self._svg_document = svg
        self._svg_clip_refs = _clip_refs_for_tree(svg)
        return original_get_mobjects(self, svg)

    def patched_get_mob(self, shape):
        refs = getattr(self, "_svg_clip_refs", {}).get(id(shape), ())
        if not refs:
            return original_get_mob(self, shape)
        try:
            return _clip_shape_to_mobjects(self, shape, refs, original_get_mob)
        except NotImplementedError as error:
            if not hasattr(self, "svg_warnings"):
                self.svg_warnings = []
            self.svg_warnings.append(str(error))
            return original_get_mob(self, shape)
        except Exception as error:
            if not hasattr(self, "svg_warnings"):
                self.svg_warnings = []
            self.svg_warnings.append(f"clipPath left unclipped after vector conversion error: {error}")
            return original_get_mob(self, shape)

    def patched_hash_seed(self):
        # Prevent an earlier stock-style cache entry from bypassing this patch and
        # prevent cached ramps with a different sample count from being reused.
        return (*original_hash_seed(self), "svg-vector-paint-clip-v5", self.gradient_samples)

    cls.__init__ = patched_init
    cls.apply_style_to_mobject = patched_apply
    cls.get_mobjects_from = patched_get_mobjects
    cls.get_mob_from_shape_element = patched_get_mob
    cls.hash_seed = property(patched_hash_seed)
    cls._svg_vector_paint_patch = True


class VectorSVG(m.SVGMobject):
    """Direct SVG geometry import with best-effort linear gradients; never rasterizes."""

    def __init__(self, file_name: str | Path, gradient_samples: int = 24, **kwargs):
        self._paint_servers = _parse_servers(Path(file_name))
        self.gradient_samples = max(2, int(gradient_samples))
        self.svg_warnings: list[str] = []
        super().__init__(file_name=file_name, **kwargs)

    def _linear_direction(self, shape, gradient: dict) -> np.ndarray:
        return _linear_direction(shape, gradient)

    def apply_style_to_mobject(self, mob, shape):
        super().apply_style_to_mobject(mob, shape)
        # When the base class is globally patched, its method already applied paints.
        if not getattr(m.SVGMobject, "_svg_vector_paint_patch", False):
            _apply_svg_paints(self, mob, shape)
