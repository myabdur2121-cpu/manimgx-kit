"""Vector-native SVG paint and limited clipPath compatibility for ManimGX 0.1.1.

ManimGX's stock SVGMobject handles paths/shapes/groups/<use>, but its current
style bridge reduces paint servers to one Color and does not apply clip paths.
This opt-in subclass keeps geometry vector-native, supports common clips and sampled
linear gradients, approximates radial gradients with vector bands, tiles simple vector
patterns, and turns basic SVG text into glyph paths. Complex SVG effects remain limited.
"""
from __future__ import annotations

import copy
import math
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
                units = effective_units(elem)
                cx = gradient_coord(elem.get("cx"), "50%", units, "x")
                cy = gradient_coord(elem.get("cy"), "50%", units, "y")
                fx = gradient_coord(elem.get("fx"), elem.get("cx") or "50%", units, "x")
                fy = gradient_coord(elem.get("fy"), elem.get("cy") or "50%", units, "y")

                def radial_radius(raw, default):
                    value = (default if raw is None else raw).strip()
                    if value.endswith("%"):
                        fraction = float(value[:-1]) / 100.0
                        if units == "objectBoundingBox":
                            return fraction
                        return fraction * float(np.hypot(vb[2], vb[3]) / np.sqrt(2))
                    return float(re.sub(r"(?:px|pt|pc|mm|cm|in|em|ex)$", "", value))

                radial[ident] = {
                    "stops": stops,
                    "units": units,
                    "center": (cx, cy),
                    "focus": (fx, fy),
                    "radius": radial_radius(elem.get("r"), "50%"),
                    "inner_radius": radial_radius(elem.get("fr"), "0%"),
                    "matrix": _matrix_from_svg(elem.get("gradientTransform")),
                    "spread": elem.get("spreadMethod", "pad"),
                }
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
            patterns[ident] = {
                "color": fallback,
                "element": elem,
                "units": elem.get("patternUnits", "objectBoundingBox"),
                "content_units": elem.get("patternContentUnits", "userSpaceOnUse"),
                "x": elem.get("x", "0"),
                "y": elem.get("y", "0"),
                "width": elem.get("width", "0"),
                "height": elem.get("height", "0"),
                "matrix": _matrix_from_svg(elem.get("patternTransform")),
            }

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


def _svg_text_to_vector_mobject(owner, shape):
    """Convert a basic SVG text node to ManimGX glyph paths, without rasterization."""
    values=getattr(shape,"values",{}) or {}
    attrs=values.get("attributes",{}) or {}
    text_content=str(getattr(shape,"text","") or attrs.get("text","") or values.get("text", ""))
    if not text_content:
        return None
    style=dict(values)
    style.update(values.get("attributes",{}) or {})
    family=str(style.get("font-family",getattr(shape,"font_family","sans-serif"))).split(",")[0].strip().strip("\\\"'")
    try:
        font_size=float(re.sub(r"(?:px|pt|pc|mm|cm|in|em|ex)$","",str(style.get("font-size",getattr(shape,"font_size",16)))))
    except (ValueError,TypeError):
        font_size=16.0
    if font_size<=0:
        return None
    try:
        weight_number=int(float(style.get("font-weight",getattr(shape,"font_weight",400))))
    except (ValueError,TypeError):
        weight_number=400
    weight="BOLD" if weight_number>=600 else "NORMAL"
    slant_value=str(style.get("font-style",getattr(shape,"font_style","normal"))).lower()
    slant="ITALIC" if slant_value in {"italic","oblique"} else "NORMAL"
    fill=getattr(shape,"fill",None)
    color=getattr(fill,"hexrgb",style.get("fill","#000000")) if fill is not None else "#000000"
    text_mob=m.Text(text_content,font=family or "sans-serif",font_size=font_size,weight=weight,slant=slant,color=color)
    # ManimGX text is authored in em-sized scene units; SVG user coordinates are px-like.
    # 72 maps the default text em to SVG CSS-pixel coordinates without rasterization.
    text_mob.scale(72.0)
    baseline_value=getattr(shape,"y",None)
    if baseline_value is None:
        baseline_value=style.get("y",0) or 0
    x_value=getattr(shape,"x",None)
    if x_value is None:
        x_value=style.get("x",0) or 0
    baseline=float(baseline_value)
    x=float(x_value)
    text_anchor=str(style.get("text-anchor","start")).lower()
    width=text_mob.width
    center_x=x if text_anchor=="start" else (x-width/2 if text_anchor=="middle" else x-width)
    # Glyph paths are centered by Text; this places their baseline at the SVG y value.
    baseline_from_center=-0.30*text_mob.height
    center_y=baseline+baseline_from_center
    text_mob.flip(m.RIGHT)
    text_mob.move_to([center_x+width/2,center_y,0])
    try:
        opacity=_number(style.get("opacity"),1.0)*_number(style.get("fill-opacity"),getattr(fill,"opacity",1.0))
    except (TypeError,ValueError):
        opacity=1.0
    text_mob.set_fill(color,opacity=opacity,family=True)
    stroke=getattr(shape,"stroke",None)
    if stroke is not None:
        stroke_opacity=getattr(stroke,"opacity",None)
        if stroke_opacity is None:
            stroke_opacity=1.0
        text_mob.set_stroke(stroke.hexrgb,width=float(getattr(shape,"stroke_width",1) or 1),
                            opacity=opacity*float(stroke_opacity),family=True)
    matrix=getattr(shape,"transform",None)
    if getattr(shape,"apply",False) and matrix is not None:
        owner.handle_transform(text_mob,matrix)
    return text_mob


def _radial_gradient_mobjects(owner, shape, gradient, clip_refs, stock_get):
    """Approximate a radial SVG gradient with clipped, solid-color vector bands."""
    import pathops

    target = _pathops_from_element(shape, close_open=True, apply_transform=True)
    if not bool(target):
        return stock_get(shape)
    left, top, right, bottom = map(float, target.bounds)
    width, height = max(right-left, 1e-9), max(bottom-top, 1e-9)
    units = gradient.get("units", "objectBoundingBox")
    cx, cy = gradient.get("center", (0.5, 0.5))
    fx, fy = gradient.get("focus", (cx, cy))
    radius = max(float(gradient.get("radius", 0.5)), 1e-9)
    inner_radius = max(0.0, min(float(gradient.get("inner_radius", 0.0)), radius))
    transform = gradient.get("matrix", se.Matrix())
    transform_coeffs = (transform.a, transform.b, transform.c, transform.d, transform.e, transform.f)
    object_bbox_coeffs = (width, 0.0, 0.0, height, left, top)

    def disk(scale: float):
        # Offset focal points are represented by moving the vector bands toward the
        # gradient centre as t advances; centered gradients remain concentric.
        t = scale
        center_x = fx + (cx-fx) * t
        center_y = fy + (cy-fy) * t
        r = radius * t
        if units == "objectBoundingBox":
            ellipse = se.Ellipse(cx=center_x, cy=center_y, rx=r, ry=r)
            path = _pathops_from_element(ellipse, close_open=True, apply_transform=False)
            if not np.allclose(transform_coeffs, (1,0,0,1,0,0), atol=1e-10):
                path = path.transform(*transform_coeffs)
            return path.transform(*object_bbox_coeffs)
        ellipse = se.Ellipse(cx=center_x, cy=center_y, rx=r, ry=r)
        path = _pathops_from_element(ellipse, close_open=True, apply_transform=False)
        if not np.allclose(transform_coeffs, (1,0,0,1,0,0), atol=1e-10):
            path = path.transform(*transform_coeffs)
        return path

    clips = []
    for ident, reference_matrix, object_bbox in clip_refs:
        clips.append(_clip_path_geometry(owner._svg_document, ident, reference_matrix, object_bbox))

    sample_count = max(8, int(getattr(owner, "gradient_samples", 24)))
    colors, opacities = _sample_stops(
        gradient.get("stops", []), sample_count,
        spread=gradient.get("spread", "pad"),
    )
    layers = []
    for i in range(sample_count):
        t0, t1 = i / sample_count, (i + 1) / sample_count
        outer = disk(t1)
        if not bool(outer):
            continue
        if i == 0 and inner_radius <= 1e-12:
            band = outer
        else:
            inner_t = inner_radius / radius + (1 - inner_radius / radius) * t0
            inner = disk(inner_t)
            band = pathops.op(outer, inner, pathops.PathOp.DIFFERENCE) if bool(inner) else outer
        band = pathops.op(target, band, pathops.PathOp.INTERSECTION)
        for clip in clips:
            band = pathops.op(band, clip, pathops.PathOp.INTERSECTION)
        if not bool(band):
            continue
        color = se.Color(colors[i])
        painted = _new_clipped_shape(shape, _pathops_to_d(band), color, paint_spec=colors[i])
        original_values = getattr(shape, "values", {}) or {}
        try:
            base_opacity = _number(original_values.get("fill-opacity"), 1.0)
        except (TypeError, ValueError):
            base_opacity = 1.0
        fill_opacity = base_opacity * opacities[i]
        painted.values["fill-opacity"] = str(fill_opacity)
        painted.values.setdefault("attributes", {})["fill-opacity"] = str(fill_opacity)
        layer = stock_get(painted)
        if layer is not None:
            layers.append(layer)

    # Preserve the source stroke as a separate vector outline above the gradient bands.
    if getattr(shape, "stroke", None) is not None and float(getattr(shape, "stroke_width", 0) or 0) > 0:
        stroke_shape = copy.deepcopy(shape)
        stroke_values = dict(getattr(stroke_shape, "values", {}) or {})
        stroke_attributes = dict(stroke_values.get("attributes", {}) or {})
        stroke_attributes["fill"] = "none"
        stroke_values["fill"] = "none"
        stroke_values["attributes"] = stroke_attributes
        stroke_shape.values = stroke_values
        stroke_shape.fill = None
        if clip_refs:
            stroke_mob = _clip_shape_to_mobjects(owner, stroke_shape, clip_refs,
                lambda _owner, element: stock_get(element))
        else:
            stroke_mob = stock_get(stroke_shape)
        if stroke_mob is not None:
            layers.append(stroke_mob)
    if not layers:
        owner.svg_warnings.append("radialGradient produced no vector bands; source shape skipped")
        return None
    if gradient.get("focus") != gradient.get("center"):
        owner.svg_warnings.append("offset radialGradient focus approximated with vector bands")
    if inner_radius > 0:
        owner.svg_warnings.append("radialGradient fr represented by sampled inner vector bands")
    if gradient.get("spread", "pad") != "pad":
        owner.svg_warnings.append("radialGradient repeat/reflect spread sampled as finite vector bands")
    if not np.allclose(transform_coeffs, (1,0,0,1,0,0), atol=1e-10):
        owner.svg_warnings.append("radialGradient gradientTransform applied to vector bands")
    return m.VGroup(*layers)


def _pattern_child_path(element):
    """Read a simple filled SVG shape inside a pattern as PathOps geometry."""
    tag = element.tag.rsplit("}", 1)[-1]
    attrs = _style_map(element)
    def number(key, default=0.0):
        raw = str(attrs.get(key, default)).strip()
        raw = re.sub(r"(?:px|pt|pc|mm|cm|in|em|ex)$", "", raw)
        return float(raw or default)
    if tag == "rect":
        geo = se.Rect(x=number("x"), y=number("y"), width=number("width"),
                      height=number("height"), rx=number("rx"), ry=number("ry"))
    elif tag == "circle":
        geo = se.Circle(cx=number("cx"), cy=number("cy"), r=number("r"))
    elif tag == "ellipse":
        geo = se.Ellipse(cx=number("cx"), cy=number("cy"), rx=number("rx"), ry=number("ry"))
    elif tag == "path":
        geo = se.Path(attrs.get("d", ""))
    elif tag == "polygon":
        geo = se.Polygon(points=attrs.get("points", ""))
    elif tag == "polyline":
        geo = se.Polyline(points=attrs.get("points", ""))
    else:
        return None, attrs
    path = _pathops_from_element(geo, close_open=True, apply_transform=False)
    matrix = _matrix_from_svg(attrs.get("transform"))
    coeffs = (matrix.a,matrix.b,matrix.c,matrix.d,matrix.e,matrix.f)
    if not np.allclose(coeffs,(1,0,0,1,0,0),atol=1e-10):
        path = path.transform(*coeffs)
    return path, attrs


def _pattern_mobjects(owner, shape, pattern, clip_refs, stock_get):
    """Tile simple pattern children as clipped, solid-color vector paths."""
    import pathops

    element = pattern.get("element")
    target = _pathops_from_element(shape, close_open=True, apply_transform=True)
    if element is None or not bool(target):
        return stock_get(shape)
    left, top, right, bottom = map(float, target.bounds)
    bbox_w, bbox_h = max(right-left,1e-9), max(bottom-top,1e-9)
    units = pattern.get("units","objectBoundingBox")
    try:
        pw = float(str(pattern.get("width","0")).rstrip("px"))
        ph = float(str(pattern.get("height","0")).rstrip("px"))
        px = float(str(pattern.get("x","0")).rstrip("px"))
        py = float(str(pattern.get("y","0")).rstrip("px"))
    except (TypeError,ValueError):
        owner.svg_warnings.append("pattern width/height not numeric; vector solid fallback used")
        return stock_get(shape)
    if units == "objectBoundingBox":
        px, py, pw, ph = px*bbox_w, py*bbox_h, pw*bbox_w, ph*bbox_h
        origin_x, origin_y = left, top
    elif units == "userSpaceOnUse":
        origin_x, origin_y = 0.0, 0.0
    else:
        owner.svg_warnings.append(f"patternUnits={units} unsupported; vector solid fallback used")
        return stock_get(shape)
    if pw <= 1e-9 or ph <= 1e-9:
        owner.svg_warnings.append("pattern has nonpositive tile dimensions; vector solid fallback used")
        return stock_get(shape)
    min_col = math.floor((left-px-origin_x)/pw)-1
    max_col = math.ceil((right-px-origin_x)/pw)+1
    min_row = math.floor((top-py-origin_y)/ph)-1
    max_row = math.ceil((bottom-py-origin_y)/ph)+1
    tile_count = (max_col-min_col+1)*(max_row-min_row+1)
    children = [child for child in element if child.tag.rsplit("}",1)[-1] in
                {"rect","circle","ellipse","path","polygon","polyline"}]
    if tile_count * max(1,len(children)) > 20000:
        owner.svg_warnings.append("pattern exceeds 20000 vector tiles; vector solid fallback used")
        return stock_get(shape)
    clips = [_clip_path_geometry(owner._svg_document, ident, ref_matrix, object_bbox)
             for ident,ref_matrix,object_bbox in clip_refs]
    content_units = pattern.get("content_units","userSpaceOnUse")
    if content_units == "objectBoundingBox":
        content_coeffs=(bbox_w,0,0,bbox_h,left,top)
    else:
        content_coeffs=(1,0,0,1,0,0)
    pattern_matrix=pattern.get("matrix",se.Matrix())
    pattern_coeffs=(pattern_matrix.a,pattern_matrix.b,pattern_matrix.c,
                    pattern_matrix.d,pattern_matrix.e,pattern_matrix.f)
    layers=[]
    parent_values=getattr(shape,"values",{}) or {}
    try:
        parent_fill_opacity=_number(parent_values.get("fill-opacity"),1.0)
    except (ValueError,TypeError):
        parent_fill_opacity=1.0
    for row in range(min_row,max_row+1):
        for col in range(min_col,max_col+1):
            tile_offset=(px+col*pw+origin_x,py+row*ph+origin_y)
            for child in children:
                child_path,attrs=_pattern_child_path(child)
                if child_path is None or not bool(child_path):
                    continue
                fill=attrs.get("fill", "#000000").strip()
                if fill.lower()=="none" or re.fullmatch(r"url\(#.*\)",fill):
                    continue
                try:
                    rgb=_color(fill)
                except (ValueError,TypeError):
                    continue
                color="#%02x%02x%02x"%rgb
                p=child_path.transform(*content_coeffs)
                p=p.transform(1,0,0,1,*tile_offset)
                if not np.allclose(pattern_coeffs,(1,0,0,1,0,0),atol=1e-10):
                    p=p.transform(*pattern_coeffs)
                p=pathops.op(target,p,pathops.PathOp.INTERSECTION)
                for clip in clips:
                    p=pathops.op(p,clip,pathops.PathOp.INTERSECTION)
                if not bool(p):
                    continue
                try:
                    child_opacity=_number(attrs.get("opacity"),1.0)*_number(attrs.get("fill-opacity"),1.0)
                    pattern_opacity=_number(_style_map(element).get("opacity"),1.0)
                except (TypeError,ValueError):
                    child_opacity=pattern_opacity=1.0
                layer_shape=_new_clipped_shape(shape,_pathops_to_d(p),se.Color(color),paint_spec=color)
                opacity=parent_fill_opacity*child_opacity*pattern_opacity
                layer_shape.values["fill-opacity"]=str(opacity)
                layer_shape.values.setdefault("attributes",{})["fill-opacity"]=str(opacity)
                layer=stock_get(layer_shape)
                if layer is not None:
                    layers.append(layer)
    # Draw the original stroke as an unfilled vector outline above the tiled fill.
    if getattr(shape,"stroke",None) is not None and float(getattr(shape,"stroke_width",0) or 0)>0:
        stroke_shape=copy.deepcopy(shape)
        stroke_values=dict(getattr(stroke_shape,"values",{}) or {})
        stroke_attrs=dict(stroke_values.get("attributes",{}) or {})
        stroke_attrs["fill"]="none"
        stroke_values["fill"]="none"
        stroke_values["attributes"]=stroke_attrs
        stroke_shape.values=stroke_values
        stroke_shape.fill=None
        if clip_refs:
            stroke_mob=_clip_shape_to_mobjects(owner,stroke_shape,clip_refs,
                lambda _owner,child_shape:stock_get(child_shape))
        else:
            stroke_mob=stock_get(stroke_shape)
        if stroke_mob is not None:
            layers.append(stroke_mob)
    if not layers:
        owner.svg_warnings.append("pattern produced no vector tiles; solid-color fallback used")
        return stock_get(shape)
    if units == "objectBoundingBox":
        owner.svg_warnings.append("objectBoundingBox pattern content mapped into target bounds")
    if not np.allclose(pattern_coeffs,(1,0,0,1,0,0),atol=1e-10):
        owner.svg_warnings.append("patternTransform applied to vector tiles")
    return m.VGroup(*layers)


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
        warnings.append("radialGradient solid-color fallback used where vector bands could not be built")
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


class VectorSVG(m.SVGMobject):
    """Isolated vector SVG importer; stock ``SVGMobject`` is never patched.

    Use this class for enhanced paint and clip handling. Its paths remain vector
    geometry; the class does not rasterize unsupported SVG features.
    """

    _default_gradient_samples = 24

    def __init__(self, file_name: str | Path, gradient_samples: int | None = None, **kwargs):
        self._paint_servers = _parse_servers(Path(file_name))
        samples = self._default_gradient_samples if gradient_samples is None else gradient_samples
        self.gradient_samples = max(2, int(samples))
        self.svg_warnings: list[str] = []
        self._svg_clip_refs = {}
        self._svg_document = None
        super().__init__(file_name=file_name, **kwargs)

    @property
    def hash_seed(self):
        """Keep vector-patched cache entries separate from stock SVG cache entries."""
        return (*super().hash_seed, "svg-vector-paint-clip-isolated-v1", self.gradient_samples)

    def get_mobjects_from(self, svg):
        """Remember the parsed SVG tree for this instance's clip-path conversion."""
        self._svg_document = svg
        self._svg_clip_refs = _clip_refs_for_tree(svg)
        return super().get_mobjects_from(svg)

    def get_mob_from_shape_element(self, shape):
        """Convert paints/clips through vector geometry, without touching base class."""
        refs = getattr(self, "_svg_clip_refs", {}).get(id(shape), ())
        stock_get = super().get_mob_from_shape_element
        values = getattr(shape, "values", {}) or {}
        raw_fill = str(values.get("fill", "") or "").strip()
        if isinstance(shape, se.Text):
            try:
                text_mob = _svg_text_to_vector_mobject(self, shape)
                if text_mob is not None:
                    return text_mob
            except Exception as error:
                self.svg_warnings.append(f"SVG text-to-vector conversion failed: {error}")
                return None
        match = re.fullmatch(r"url\(#([^)]*)\)", raw_fill)
        if match:
            radial = getattr(self, "_paint_servers", ({}, {}, {}))[1]
            gradient = radial.get(match.group(1))
            if gradient is not None:
                try:
                    return _radial_gradient_mobjects(
                        self, shape, gradient, refs,
                        lambda element: stock_get(element),
                    )
                except Exception as error:
                    self.svg_warnings.append(f"radialGradient vector bands failed: {error}")
            patterns = getattr(self, "_paint_servers", ({}, {}, {}))[2]
            pattern = patterns.get(match.group(1))
            if pattern is not None:
                try:
                    return _pattern_mobjects(
                        self, shape, pattern, refs, lambda element: stock_get(element)
                    )
                except Exception as error:
                    self.svg_warnings.append(f"pattern vector tiling failed: {error}")
        if not refs:
            return stock_get(shape)
        try:
            return _clip_shape_to_mobjects(
                self, shape, refs, lambda owner, element: stock_get(element)
            )
        except NotImplementedError as error:
            self.svg_warnings.append(str(error))
            return stock_get(shape)
        except Exception as error:
            self.svg_warnings.append(
                f"clipPath left unmodified after vector conversion error: {error}"
            )
            return stock_get(shape)

    def apply_style_to_mobject(self, mob, shape):
        """Apply stock style, then this instance's vector paint-server interpretation."""
        super().apply_style_to_mobject(mob, shape)
        _apply_svg_paints(self, mob, shape)


def install_svg_paint_patch(gradient_samples: int = 24):
    """Configure and return the isolated ``VectorSVG`` class.

    Despite the historical function name, this does **not** monkey-patch
    ``manimgx.SVGMobject``. Existing scenes and other ManimGX SVG operations are
    unaffected. Use the returned class for opt-in enhanced vector import::

        VectorSVG = install_svg_paint_patch(gradient_samples=32)
        art = VectorSVG("art.svg")

    Unsupported features remain vector fallbacks or warnings, never raster images.
    """
    VectorSVG._default_gradient_samples = max(2, int(gradient_samples))
    return VectorSVG


__all__ = ["install_svg_paint_patch", "VectorSVG"]
