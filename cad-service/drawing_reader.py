"""
Free drawing reader: pulls a part's outline and holes out of a DXF, or a PDF exported straight from
CAD, with plain geometry code (no AI, no cost).

What it can do
  - Find the drawing's views (groups of connected lines), drop the sheet border and title block,
    and take the view with the most circles in it as the top (plan) view.
  - Turn that view's outer outline into a plate outline, or a block size when the outline is a
    rectangle, and every circle inside it into a hole. Concentric circles become one hole, with the
    bigger circle noted as a counterbore or thread to check.
  - Guess the thickness from the other views (a view with one side matching the plan view's length
    or width gives the other side as the thickness), and look for "THK 12"-style notes.
  - DXF: real sizes from the file's units. PDF: sizes from the sheet's SCALE note, or by matching the
    outline to the dimension numbers printed on the sheet; every guess is flagged.

What it cannot do
  - Scanned PDFs and photos are pictures with no lines inside, so there is nothing to read; the result
    says so and the person types the part in or uses an AI level.
  - Depths, threads, tolerances, pockets and steps are not read. Holes are set as through.

Everything it finds goes onto the same review screen as the AI's answer, with notes on what to check.
"""
import io
import math
import re
from collections import Counter
from typing import Any, Dict, List, Optional, Tuple

from shapely.geometry import LineString, Point, Polygon, MultiPolygon
from shapely.ops import polygonize, unary_union

# Layers and line types that never carry the part's outline.
_SKIP_LAYER = re.compile(r"dim|text|note|cent|hid|hatch|title|border|frame|sheet|anno|symbol|leader|defpoint|viewport",
                         re.I)
_SKIP_LTYPE = re.compile(r"cent|hid|dash|phantom|dot|divide|border", re.I)
_NUM = re.compile(r"(?<![\w.])[ØøR⌀]?\s*(\d+(?:[.,]\d+)?)")


# ----------------------------------------------------------------------------------------------
# Raw geometry: line segments (as point lists) and circles, in drawing units
# ----------------------------------------------------------------------------------------------

def _dxf_geometry(raw: bytes) -> Dict[str, Any]:
    import os
    import tempfile
    from ezdxf import recover

    tmp = tempfile.mkdtemp()
    p = os.path.join(tmp, "drawing.dxf")
    with open(p, "wb") as fh:
        fh.write(raw)
    doc, _aud = recover.readfile(p)
    msp = doc.modelspace()
    layer_ltype = {}
    for lay in doc.layers:
        try:
            layer_ltype[lay.dxf.name.lower()] = (lay.dxf.get("linetype") or "").lower()
        except Exception:
            pass

    paths: List[List[Tuple[float, float]]] = []
    circles: List[Tuple[float, float, float]] = []
    texts: List[str] = []
    dim_pairs: List[Tuple[float, float]] = []   # (displayed value, measured length)

    def skip(e) -> bool:
        layer = (e.dxf.get("layer") or "").lower()
        if _SKIP_LAYER.search(layer):
            return True
        lt = (e.dxf.get("linetype") or "bylayer").lower()
        if lt in ("bylayer", "byblock"):
            lt = layer_ltype.get(layer, "")
        return bool(_SKIP_LTYPE.search(lt))

    def take(e, depth=0):
        t = e.dxftype()
        try:
            if t == "INSERT" and depth < 4:
                if skip(e):
                    return
                for v in e.virtual_entities():
                    take(v, depth + 1)
                return
            if t in ("TEXT", "MTEXT"):
                s = e.plain_text() if t == "MTEXT" else e.dxf.text
                if s and s.strip():
                    texts.append(s.strip()[:200])
                return
            if t == "DIMENSION":
                try:
                    meas = e.get_measurement()
                    txt = (e.dxf.get("text") or "").strip()
                    m = _NUM.search(txt.replace("<>", "")) if txt and txt != "<>" else None
                    if isinstance(meas, (int, float)) and meas > 0 and m:
                        dim_pairs.append((float(m.group(1).replace(",", ".")), float(meas)))
                except Exception:
                    pass
                return
            if skip(e):
                return
            if t == "LINE":
                s, en = e.dxf.start, e.dxf.end
                paths.append([(s.x, s.y), (en.x, en.y)])
            elif t == "CIRCLE":
                c = e.dxf.center
                circles.append((c.x, c.y, float(e.dxf.radius)))
            elif t in ("ARC", "ELLIPSE", "SPLINE", "LWPOLYLINE", "POLYLINE"):
                if t == "ARC" and abs(((e.dxf.end_angle - e.dxf.start_angle) % 360)) < 1e-6:
                    c = e.dxf.center
                    circles.append((c.x, c.y, float(e.dxf.radius)))
                    return
                pts = [(v.x, v.y) for v in e.flattening(0.01)] if t != "LWPOLYLINE" and t != "POLYLINE" else None
                if pts is None:
                    from ezdxf import path as ezpath
                    pth = ezpath.make_path(e)
                    pts = [(v.x, v.y) for v in pth.flattening(0.01)]
                    if getattr(e, "closed", False) or (t == "LWPOLYLINE" and e.closed):
                        if pts and pts[0] != pts[-1]:
                            pts.append(pts[0])
                    # a closed polyline that is a circle (two bulged halves) counts as a circle
                    circ = _as_circle(pts)
                    if circ:
                        circles.append(circ)
                        return
                if len(pts) >= 2:
                    paths.append(pts)
        except Exception:
            return

    for e in msp:
        take(e)

    units = int(doc.header.get("$INSUNITS", 0) or 0)
    to_mm = {1: 25.4, 2: 304.8, 4: 1.0, 5: 10.0, 6: 1000.0}.get(units, 1.0)
    notes = []
    if units not in (1, 2, 4, 5, 6):
        notes.append("The DXF does not say its units, so millimetres were assumed.")
    # A drawing drawn at a scale shows dimension text that differs from the measured length.
    ratios = [v / m for v, m in dim_pairs if m > 0]
    if len(ratios) >= 2:
        ratios.sort()
        mid = ratios[len(ratios) // 2]
        close = [r for r in ratios if abs(r - mid) / mid < 0.01]
        if len(close) >= max(2, len(ratios) // 2) and abs(mid - 1.0) > 0.01:
            to_mm = mid if units in (0, 4) else to_mm
            notes.append(f"The dimension text is {mid:g} times the drawn length, so the drawing was scaled by {mid:g}.")
    return {"paths": paths, "circles": circles, "texts": texts, "to_mm": to_mm, "scale_notes": notes,
            "scale_sure": True}


def _pdf_geometry(raw: bytes) -> Dict[str, Any]:
    import pdfplumber

    best = None
    with pdfplumber.open(io.BytesIO(raw)) as pdf:
        for pno, page in enumerate(pdf.pages[:10]):
            H = float(page.height)
            items = []   # (points, width, dashed)
            for obj in list(page.lines) + list(page.curves) + list(page.rects):
                pts = obj.get("pts") or []
                if obj.get("object_type") == "rect":
                    x0, x1 = obj["x0"], obj["x1"]
                    t, b = obj["top"], obj["bottom"]
                    pts = [(x0, t), (x1, t), (x1, b), (x0, b), (x0, t)]
                if obj.get("object_type") == "curve" and obj.get("path"):
                    # keep only on-curve points of each segment, not Bezier control points
                    on = []
                    for seg in obj["path"]:
                        if not seg:
                            continue
                        op = seg[0]
                        if op == "c" and len(seg) >= 4 and on:
                            on.extend(_cubic(on[-1], seg[1], seg[2], seg[3]))
                        elif op in ("v", "y") and len(seg) >= 3 and on:
                            c1, c2 = (on[-1], seg[1]) if op == "v" else (seg[1], seg[2])
                            on.extend(_cubic(on[-1], c1, c2, seg[-1]))
                        elif op in ("m", "l") and len(seg) >= 2:
                            on.append(seg[-1])
                        elif op == "h" and on:
                            on.append(on[0])
                    if len(on) >= 2:
                        pts = on
                if len(pts) < 2:
                    continue
                if obj.get("fill") and not obj.get("stroke", True):
                    continue
                pts = [(float(x), H - float(y)) for x, y in pts]
                width = round(float(obj.get("linewidth") or 0), 3)
                dashed = bool(obj.get("dash") and obj["dash"][0])
                filled_small = obj.get("fill") and _bbox_diag(pts) < 6
                if dashed or filled_small:
                    continue
                items.append((pts, width))
            if len(items) < 4:
                continue
            words = page.extract_words() or []
            texts = [w["text"] for w in words]
            full = page.extract_text() or ""
            cand = {"items": items, "texts": texts, "full_text": full, "page": pno + 1,
                    "size": (float(page.width), float(page.height))}
            if best is None or len(items) > len(best["items"]):
                best = cand
    if best is None:
        return {"scanned": True}

    # Visible outlines are usually drawn with the thickest pen; keep that class when the sheet uses
    # several. Some sheets draw section hatching with the thickest pen instead, so when another pen
    # draws a much bigger closed view, that pen is the outline.
    def split(items):
        ps, cs = [], []
        for pts, _w in items:
            circ = _as_circle(pts)
            if circ:
                cs.append(circ)
            else:
                ps.append(pts)
        return ps, cs

    widths = Counter(w for _, w in best["items"] if w > 0)
    keep = best["items"]
    if len(widths) >= 2:
        wmax = max(widths)
        thick = [it for it in best["items"] if it[1] >= wmax * 0.8]
        if len(thick) >= 4:
            keep = thick
            ptol = math.hypot(*best["size"]) * 1e-4

            def score(items):
                ps, cs = split(items)
                vs = _drop_frames(_components(ps, ptol), best["size"], cs, ptol)
                top = 0.0
                for v in vs:
                    a, b, c, d = v["poly"].bounds
                    w_, h_ = c - a, d - b
                    if min(w_, h_) <= 0 or max(w_, h_) / min(w_, h_) > 6:
                        continue   # title-block rows and long table strips
                    top = max(top, v["poly"].area)
                for cx, cy, r in cs:
                    top = max(top, math.pi * r * r)
                return top

            base_score = score(thick)
            best_w, best_s = None, base_score
            for w in sorted(widths, reverse=True):
                if w >= wmax * 0.8 or widths[w] < 4:
                    continue
                s_ = score([it for it in best["items"] if it[1] == w])
                if s_ > 2 * base_score and s_ > best_s:
                    best_w, best_s = w, s_
            if best_w is not None:
                keep = [it for it in best["items"] if it[1] == best_w]
    paths, circles = split(keep)

    pt_to_mm = 25.4 / 72.0
    notes, sure = [], False
    k = None
    m = re.search(r"SCALE\s*[:\-]?\s*(\d+(?:\.\d+)?)\s*[:/]\s*(\d+(?:\.\d+)?)", best["full_text"], re.I)
    if m and float(m.group(1)) > 0:
        k = float(m.group(2)) / float(m.group(1))
        notes.append(f"Sheet scale {m.group(1)}:{m.group(2)} read from the title block.")
        sure = True
    return {"paths": paths, "circles": circles, "texts": best["texts"], "to_mm": pt_to_mm * (k or 1.0),
            "scale_notes": notes, "scale_sure": sure, "pdf_page": best["page"], "pdf_scale_known": k is not None,
            "page_size": best["size"]}


def _cubic(p0, p1, p2, p3, n: int = 8):
    """Points along a cubic Bezier segment (without its start point)."""
    out = []
    for i in range(1, n + 1):
        t = i / n
        a, b, c, d = (1 - t) ** 3, 3 * (1 - t) ** 2 * t, 3 * (1 - t) * t * t, t ** 3
        out.append((a * p0[0] + b * p1[0] + c * p2[0] + d * p3[0], a * p0[1] + b * p1[1] + c * p2[1] + d * p3[1]))
    return out


def _bbox_diag(pts) -> float:
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return math.hypot(max(xs) - min(xs), max(ys) - min(ys))


def _as_circle(pts) -> Optional[Tuple[float, float, float]]:
    """A closed path whose points all sit on one circle -> (cx, cy, r)."""
    if len(pts) < 4:
        return None
    if math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) > 1e-3 * max(1.0, _bbox_diag(pts)):
        return None
    ring = pts[:-1]
    xs = [p[0] for p in ring]
    ys = [p[1] for p in ring]
    w, h = max(xs) - min(xs), max(ys) - min(ys)
    if w <= 0 or abs(w - h) / w > 0.02:
        return None
    cx, cy = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2
    r = (w + h) / 4
    if any(abs(math.hypot(x - cx, y - cy) - r) > 0.02 * r for x, y in ring):
        return None
    return (cx, cy, r)


# ----------------------------------------------------------------------------------------------
# Views, plan view, outline, holes
# ----------------------------------------------------------------------------------------------

def _components(paths, tol):
    """Group paths that touch (within tol) into views."""
    # Snap to a fine grid first: CAD exports often leave 1e-13 gaps at corners, and polygonize needs
    # line ends that meet exactly.
    grid = max(tol / 4.0, 1e-9)
    lines = []
    for p in paths:
        q = [(round(x / grid) * grid, round(y / grid) * grid) for x, y in p]
        if len(q) >= 2:
            ln = LineString(q)
            if ln.length > 0:
                lines.append(ln)
    if not lines:
        return []
    blobs = unary_union([ln.buffer(tol) for ln in lines])
    parts = list(blobs.geoms) if isinstance(blobs, MultiPolygon) else [blobs]
    groups = [[] for _ in parts]
    for ln in lines:
        mid = ln.interpolate(0.5, normalized=True)
        for i, b in enumerate(parts):
            if b.contains(mid) or b.distance(mid) < tol:
                groups[i].append(ln)
                break
    out = []
    for g in groups:
        if not g:
            continue
        faces = [f for f in polygonize(unary_union(g)) if f.area > 0]
        if not faces:
            continue
        filled = unary_union([Polygon(f.exterior) for f in faces])
        if isinstance(filled, MultiPolygon):
            filled = max(filled.geoms, key=lambda q: q.area)
        out.append({"lines": g, "poly": Polygon(filled.exterior), "length": sum(x.length for x in g),
                    "faces": len(faces), "face_polys": faces})
    return out


def _axis_aligned(lines, tol) -> bool:
    for ln in lines:
        cs = list(ln.coords)
        for (x0, y0), (x1, y1) in zip(cs, cs[1:]):
            if abs(x0 - x1) > tol and abs(y0 - y1) > tol:
                return False
    return True


def _drop_frames(views, extent=None, circles=(), tol=1e-3):
    """Remove the sheet border, its title block and tables.

    A frame is a view that encloses two or more other views, or (on a PDF) a near-rectangle almost the
    size of the page that encloses another view (the border often has the same pen as the part).
    A table is a grid of straight horizontal and vertical lines with many cells and no circles."""
    def rectish(v):
        a, b, c, d = v["poly"].bounds
        return (c - a) * (d - b) > 0 and v["poly"].area / ((c - a) * (d - b)) > 0.97

    def sheet_sized(v):
        if not extent:
            return False
        a, b, c, d = v["poly"].bounds
        return (c - a) >= 0.85 * extent[0] and (d - b) >= 0.85 * extent[1]

    changed = True
    while changed and len(views) > 1:
        changed = False
        for v in sorted(views, key=lambda q: -q["poly"].area):
            inside = [w for w in views if w is not v and v["poly"].contains(w["poly"].representative_point())]
            top_inside = [w for w in inside
                          if not any(u is not w and u in inside and u["poly"].contains(w["poly"].representative_point())
                                     for u in inside)]
            if len(top_inside) >= 2 or (rectish(v) and sheet_sized(v) and inside):
                views = [w for w in views if w is not v]
                changed = True
                break
    views = [v for v in views
             if not (v.get("faces", 0) >= 8 and _axis_aligned(v["lines"], tol * 5)
                     and not any(v["poly"].contains(Point(c[0], c[1])) for c in circles))] or views
    # Views nested inside another view (an internal loop drawn apart from the outline) belong to it.
    return [v for v in views
            if not any(w is not v and w["poly"].area > v["poly"].area and w["poly"].contains(v["poly"])
                       for w in views)]


def _turned_from(plan, circles, k, tol):
    """A round part: the side view's height matches the biggest of a set of concentric circles drawn
    apart from it (the end view). Returns (sections, bore_diameters, along_x) or None."""
    minx, miny, maxx, maxy = plan["poly"].bounds
    outside = [c for c in circles if not plan["poly"].buffer(tol * 5).contains(Point(c[0], c[1]))]
    if not outside:
        return None
    big = max(outside, key=lambda c: c[2])
    group = [c for c in outside if math.hypot(c[0] - big[0], c[1] - big[1]) <= max(tol * 5, 0.01 * big[2])]
    D = 2 * big[2]
    W, L = maxy - miny, maxx - minx
    along_x = abs(W - D) <= max(tol * 5, 0.02 * D)
    if not along_x and abs(L - D) > max(tol * 5, 0.02 * D):
        return None
    poly = plan["poly"]
    lo, hi = (minx, maxx) if along_x else (miny, maxy)
    cuts = sorted({round(x if along_x else y, 6) for x, y in poly.exterior.coords} | {lo, hi})
    cuts = [c for c in cuts if lo <= c <= hi]

    def dia(at):
        ln = LineString([(at, miny - 1), (at, maxy + 1)] if along_x else [(minx - 1, at), (maxx + 1, at)])
        cut = poly.intersection(ln)
        return cut.length if not cut.is_empty else 0.0

    secs = []
    for a, b in zip(cuts, cuts[1:]):
        if b - a <= tol * 2:
            continue
        e = min((b - a) * 0.02, tol * 5)
        ds, de = dia(a + e), dia(b - e)
        if ds <= 0 or de <= 0:
            continue
        # sampled just inside the section; carry the straight line out to its ends
        span_in = (b - a) - 2 * e
        if span_in > 0:
            slope = (de - ds) / span_in
            ds, de = max(ds - slope * e, 0.0), max(de + slope * e, 0.0)
        if secs and abs(secs[-1]["de"] - ds) <= tol * 5 and abs(ds - de) <= tol * 5 and abs(secs[-1]["ds"] - secs[-1]["de"]) <= tol * 5:
            secs[-1]["len"] += b - a
            continue
        secs.append({"len": b - a, "ds": ds, "de": de})
    if not secs:
        return None
    # Bores: an empty area inside the side view (a section) that sits on the axis, opens at an end face
    # and is narrower than the part there.
    axis = (miny + maxy) / 2 if along_x else (minx + maxx) / 2
    found_bores = []
    for f in plan.get("face_polys") or []:
        fa, fb, fc, fd = f.bounds
        f_lo, f_hi, f_w0, f_w1 = (fa, fc, fb, fd) if along_x else (fb, fd, fa, fc)
        width = f_w1 - f_w0
        if width <= 0 or f.area / ((f_hi - f_lo) * width) < 0.9:
            continue
        if abs((f_w0 + f_w1) / 2 - axis) > max(tol * 10, 0.02 * D):
            continue
        at_lo, at_hi = abs(f_lo - lo) <= tol * 5, abs(f_hi - hi) <= tol * 5
        if not (at_lo or at_hi):
            continue
        mid = (f_lo + f_hi) / 2
        if width >= 0.95 * dia(mid):
            continue
        b_lo, b_hi = f_lo, f_hi
        grew = True
        while grew and not (at_lo and at_hi):
            grew = False
            for g2 in plan.get("face_polys") or []:
                ga, gb, gc, gd = g2.bounds
                g_lo, g_hi, g_w0, g_w1 = (ga, gc, gb, gd) if along_x else (gb, gd, ga, gc)
                gw = g_w1 - g_w0
                if gw <= 0 or abs(gw - width) > 0.05 * width or g2.area / ((g_hi - g_lo) * gw) < 0.9:
                    continue
                if abs((g_w0 + g_w1) / 2 - axis) > max(tol * 10, 0.02 * D):
                    continue
                if at_hi and abs(g_hi - b_lo) <= tol * 2 and g_lo < b_lo - tol:
                    b_lo, grew = g_lo, True
                elif at_lo and abs(g_lo - b_hi) <= tol * 2 and g_hi > b_hi + tol:
                    b_hi, grew = g_hi, True
        found_bores.append({"from_start": at_lo, "through": at_lo and at_hi,
                            "diameter": round(width * k, 3), "depth": round((b_hi - b_lo) * k, 3)})
    sections = [{"length": round(q["len"] * k, 3), "diameter_start": round(q["ds"] * k, 3),
                 "diameter_end": round(q["de"] * k, 3)} for q in secs]
    bores = sorted({round(2 * c[2] * k, 3) for c in group if c[2] < big[2] - tol * 5})
    return sections, bores, along_x, found_bores


def _simplify(poly: Polygon, tol: float) -> List[Tuple[float, float]]:
    s = poly.simplify(tol, preserve_topology=True)
    pts = list(s.exterior.coords)[:-1]
    if not Polygon(pts).exterior.is_ccw:   # counter-clockwise order for a tidy list
        pts = pts[::-1]
    return pts


def _is_rectangle(pts, tol) -> bool:
    if len(pts) != 4:
        return False
    for i in range(4):
        a, b = pts[i], pts[(i + 1) % 4]
        if abs(a[0] - b[0]) > tol and abs(a[1] - b[1]) > tol:
            return False
    return True


def _numbers(texts) -> List[float]:
    vals = []
    for t in texts:
        for m in _NUM.finditer(str(t)):
            try:
                v = float(m.group(1).replace(",", "."))
                if 0.2 <= v <= 5000:
                    vals.append(v)
            except ValueError:
                pass
    return vals


def _near(v, vals, rel=0.006, ab=0.06) -> bool:
    return any(abs(v - x) <= max(ab, rel * x) for x in vals)


def _fit_circle(pts):
    """Least-squares circle through (x, y) points: (cx, cy, r, worst_error)."""
    n = len(pts)
    sx = sum(x for x, _ in pts); sy = sum(y for _, y in pts)
    sxx = sum(x * x for x, _ in pts); syy = sum(y * y for _, y in pts); sxy = sum(x * y for x, y in pts)
    sz = [x * x + y * y for x, y in pts]
    b1 = sum(2 * x * z for (x, _), z in zip(pts, sz)) / 2; b2 = sum(2 * y * z for (_, y), z in zip(pts, sz)) / 2
    b3 = sum(sz)
    # normal equations for [2x 2y 1] . [cx cy c] = x^2 + y^2
    a = [[4 * sxx, 4 * sxy, 2 * sx], [4 * sxy, 4 * syy, 2 * sy], [2 * sx, 2 * sy, n]]
    rhs = [2 * b1, 2 * b2, b3]
    try:
        m = [row[:] + [v] for row, v in zip(a, rhs)]
        for i in range(3):
            piv = max(range(i, 3), key=lambda r_: abs(m[r_][i]))
            m[i], m[piv] = m[piv], m[i]
            if abs(m[i][i]) < 1e-12:
                return None
            for j in range(3):
                if j != i:
                    f = m[j][i] / m[i][i]
                    m[j] = [u - f * w for u, w in zip(m[j], m[i])]
        cx, cy, c = (m[i][3] / m[i][i] for i in range(3))
    except (ZeroDivisionError, OverflowError):
        return None
    r2 = c + cx * cx + cy * cy
    if r2 <= 0:
        return None
    r = math.sqrt(r2)
    return cx, cy, r, max(abs(math.hypot(x - cx, y - cy) - r) for x, y in pts)


def _arcs_in_sections(sections, radius_notes, total):
    """Runs of 3 or more short tapered sections that lie on one circle are a drawn radius (a domed end or
    a blend) that the PDF stored as short straight pieces. Join each run into one section with
    arc_radius; snap the radius to an R-size printed on the sheet when one is within 2%."""
    pts, z = [], 0.0
    for q in sections:
        pts.append((q["diameter_start"] / 2, z))
        z += q["length"]
        pts.append((q["diameter_end"] / 2, z))
    out, i, n = [], 0, len(sections)
    while i < n:
        best = None
        if sections[i]["diameter_start"] != sections[i]["diameter_end"]:
            j = i + 2
            while j < n and sections[j]["diameter_start"] != sections[j]["diameter_end"]:
                cand = [pts[2 * i]] + [pts[2 * t + 1] for t in range(i, j + 1)]
                fit = _fit_circle(cand)
                if not fit or fit[3] > max(0.01, 0.002 * fit[2]) or fit[2] > 20 * max(total, 1):
                    break
                best = (j, fit)
                j += 1
        if best:
            j, (cx, cy, r, _err) = best
            snap = [v for v in radius_notes if abs(v - r) <= 0.02 * v]
            if snap:
                r = min(snap, key=lambda v: abs(v - r))
            a, b = pts[2 * i], pts[2 * j + 1]
            # which side of the chord the centre lies on, seen against a point inside the part
            qx, qy = 0.0, total / 2
            side_c = (b[0] - a[0]) * (cy - a[1]) - (b[1] - a[1]) * (cx - a[0])
            side_q = (b[0] - a[0]) * (qy - a[1]) - (b[1] - a[1]) * (qx - a[0])
            out.append({"length": round(sum(sections[t]["length"] for t in range(i, j + 1)), 3),
                        "diameter_start": sections[i]["diameter_start"],
                        "diameter_end": sections[j]["diameter_end"],
                        "arc_radius": round(r, 3), "arc_bulge": "out" if side_c * side_q >= 0 else "in"})
            i = j + 1
        else:
            out.append(sections[i])
            i += 1
    return out


def _apply_chamfer_note(sections, size):
    """A chamfer note (45 x c) sets the length of a 45-degree end chamfer; the straight section next to
    it takes up the difference so the overall length stays as drawn. Returns True when applied."""
    done = False
    for end in (0, -1):
        if len(sections) < 2:
            break
        q = sections[end]
        nb = sections[1] if end == 0 else sections[-2]
        if q.get("arc_radius") or nb["diameter_start"] != nb["diameter_end"]:
            continue
        dr = abs(q["diameter_start"] - q["diameter_end"]) / 2
        if q["length"] <= 0 or not 0.7 <= dr / q["length"] <= 1.4:
            continue
        big = max(q["diameter_start"], q["diameter_end"])
        if size >= big / 2 or size >= q["length"] + nb["length"]:
            continue
        diff = size - q["length"]
        nb["length"] = round(nb["length"] - diff, 3)
        q["length"] = round(size, 3)
        small = round(big - 2 * size, 3)
        if q["diameter_start"] >= q["diameter_end"]:
            q["diameter_end"] = small
        else:
            q["diameter_start"] = small
        done = True
    return done


def _flat_from_notes(texts, nums, dmax):
    """A note 'W x L' where W is the chord a flat of a printed depth t leaves on the round
    (W = 2*sqrt(R^2 - (R - t)^2)) is a spanner flat W wide, L long and t deep. Vertical notes come
    out of the PDF reversed, so each note is also read backwards. Returns (depth, length, note) or None."""
    r = dmax / 2
    best = None
    for raw in texts:
        for cand in (raw, raw[::-1]):
            m = re.fullmatch(r"(\d+(?:[.,]\d+)?)\s*[xX×]\s*(\d+(?:[.,]\d+)?)", cand.strip())
            if not m:
                continue
            w, ln = (float(v.replace(",", ".")) for v in m.groups())
            if not 0 < w < dmax or ln <= 0:
                continue
            for t in set(nums):
                if not 0 < t < r:
                    continue
                chord = 2 * math.sqrt(r * r - (r - t) ** 2)
                err = abs(chord - w) / w
                if err <= 0.015 and (best is None or err < best[0]):
                    best = (err, t, ln, cand.strip())
    return best[1:] if best else None


def read_drawing(raw: bytes, kind: str, part_name: str = "", material: str = "") -> Dict[str, Any]:
    """Read a DXF or vector PDF into a draft part spec. Returns {"ok", "spec", "found", "message"}."""
    if kind == "dxf":
        g = _dxf_geometry(raw)
    elif kind == "pdf":
        g = _pdf_geometry(raw)
        if g.get("scanned"):
            return {"ok": False, "reason": "scanned",
                    "message": "This PDF is a scanned picture with no lines inside, so the free reader can't "
                               "read it. Type the part in below, or read it with an AI level."}
    else:
        return {"ok": False, "reason": "kind", "message": "The free reader works on DXF and CAD-exported PDF files."}

    paths, circles = g["paths"], g["circles"]
    if not paths and not circles:
        return {"ok": False, "reason": "empty", "message": "No outline lines were found in this file."}
    allpts = [p for pth in paths for p in pth] + [(c[0], c[1]) for c in circles]
    span = _bbox_diag(allpts) if len(allpts) >= 2 else 1.0
    tol = max(span * 1e-4, 1e-3)

    extent = g.get("page_size") if kind == "pdf" else None
    views = _drop_frames(_components(paths, tol), extent, circles, tol)
    if not views and circles:
        # A round part drawn only as circles: the biggest circle is the outline.
        cx, cy, r = max(circles, key=lambda c: c[2])
        views = [{"poly": Point(cx, cy).buffer(r, 64), "lines": [], "length": 2 * math.pi * r, "round": True}]
    if not views:
        return {"ok": False, "reason": "no_outline",
                "message": "No closed outline was found. The part may be drawn with gaps or on a layer the "
                           "reader skips; type it in below or use an AI level."}

    # An end view drawn as many short straight lines is a closed round view, not a circle object.
    for v in views:
        a, b, c, d = v["poly"].bounds
        w_, h_ = c - a, d - b
        if w_ <= 0 or abs(w_ - h_) / w_ > 0.03:
            continue
        r = (w_ + h_) / 4
        if abs(v["poly"].area / (math.pi * r * r) - 1) <= 0.03:
            cx, cy = (a + c) / 2, (b + d) / 2
            if not any(math.hypot(cx - q[0], cy - q[1]) < tol * 5 and abs(r - q[2]) < tol * 5 for q in circles):
                circles = circles + [(cx, cy, r)]
                v["round"] = True

    def circles_in(v):
        poly = v["poly"]
        return [c for c in circles if poly.contains(Point(c[0], c[1])) and c[2] < 0.49 * math.sqrt(poly.area)]

    # The top view is the biggest view. Another view at least 60% as big wins only with more circles.
    biggest = max(views, key=lambda v: v["poly"].area)
    rivals = [v for v in views if v["poly"].area >= 0.6 * biggest["poly"].area]
    plan = max(rivals, key=lambda v: (len(circles_in(v)), v["poly"].area))
    if plan.get("faces", 0) > 60 or len(plan.get("lines") or []) > 1500:
        return {"ok": False, "reason": "too_complex",
                "message": "This drawing looks like a welded frame, a wire mesh or an assembly (the main view has "
                           f"{plan.get('faces', 0)} separate areas). The 3D builder only makes one solid block, "
                           "plate or turned part, so it can't model this, with or without AI. If an outer block "
                           "is enough, type its length, width and height below and build that."}
    k = g["to_mm"]
    if kind == "dxf" and span * k > 5000 and span <= 5000:
        # Many files carry a template's metre or foot setting while the part is drawn in mm.
        k = 1.0
        g.setdefault("scale_notes", []).append("The DXF says its units are metres or feet, which would make the part "
                                               "several metres long, so millimetres were used instead.")
    notes_unclear: List[str] = []
    scale_unknown = False
    assumptions: List[str] = list(g.get("scale_notes") or [])

    # PDF without a scale note: match the outline's size to the numbers printed on the sheet.
    nums = _numbers(g.get("texts") or [])
    minx, miny, maxx, maxy = plan["poly"].bounds
    if kind == "pdf" and not g.get("pdf_scale_known"):
        Lp, Wp = (maxx - minx) * k, (maxy - miny) * k
        picked = None
        for s in (1, 2, 0.5, 5, 0.2, 10, 0.1, 2.5, 0.4, 4, 0.25, 1.5, 3, 20, 0.05):
            hits = _near(Lp * s, nums) + _near(Wp * s, nums)
            if hits == 2 or (hits == 1 and picked is None and s == 1):
                picked = (s, hits)
                if hits == 2:
                    break
        if not (picked and picked[1] == 2) and Lp > 0 and Wp > 0:
            # Fitted-to-page prints: any ratio that turns both sides into printed sizes.
            for n in sorted(set(nums), reverse=True):
                s2 = n / Lp
                if 0.02 <= s2 <= 50 and _near(Wp * s2, nums, rel=0.01):
                    picked = (s2, 2)
                    break
        if picked and picked[1] == 2:
            k *= picked[0]
            assumptions.append(f"The sheet has no scale note; the outline matches the printed sizes at scale "
                               f"{'1:' + format(round(picked[0], 3), 'g') if picked[0] >= 1 else format(round(1 / picked[0], 3), 'g') + ':1'}.")
        else:
            scale_unknown = True
            notes_unclear.append("The sheet scale is unknown, so sizes assume the PDF is printed full size (1:1). "
                                 "Check the length and width against the drawing.")

    def mm(v):
        return round(v * k, 3)

    poly = plan["poly"]
    ox, oy = minx, miny
    pts = [(mm(x - ox), mm(y - oy)) for x, y in _simplify(poly, tol * 5)]
    L, W = mm(maxx - minx), mm(maxy - miny)

    turned = _turned_from(plan, circles, k, tol)
    if turned:
        sections, bores, _ax, side_bores = turned
        # Tidy the scale: when the biggest diameter or the length is within 0.5% of a printed size,
        # use that size exactly and correct everything else by the same ratio.
        raw_d = max(max(q["diameter_start"], q["diameter_end"]) for q in sections)
        raw_l = sum(q["length"] for q in sections)
        fix = 1.0
        for v in (raw_d, raw_l):
            hit = [n for n in nums if v > 0 and abs(n - v) <= 0.005 * n]
            if hit:
                fix = min(hit, key=lambda n: abs(n - v)) / v
                break
        for q in sections:
            for key in ("length", "diameter_start", "diameter_end"):
                q[key] = round(q[key] * fix, 2)
        for b in side_bores:
            b["diameter"] = round(b["diameter"] * fix, 2)
            b["depth"] = round(b["depth"] * fix, 2)
        texts = [str(t) for t in (g.get("texts") or [])]
        joined = " ".join(texts)
        # Drawn radii stored as short straight pieces become one true arc.
        r_notes = [float(m.group(1).replace(",", ".")) for t in texts
                   for m in [re.fullmatch(r"R\s?(\d+(?:[.,]\d+)?)", t.strip())] if m]
        n_before = len(sections)
        sections = _arcs_in_sections(sections, r_notes, sum(q["length"] for q in sections))
        if len(sections) < n_before:
            assumptions.append("Short straight pieces on one circle were joined into a true radius"
                               + (f" (R{', R'.join(format(v, 'g') for v in r_notes)} on the drawing)."
                                  if r_notes else "."))
        # A chamfer note (CHA. 45° x 3, 3 x 45°) sets the chamfer size; the sheet may be drawn otherwise.
        cm = (re.search(r"\b45\s*[°ºv]?\s*[xX×]\s*(\d+(?:[.,]\d+)?)", joined)
              or re.search(r"(?<![\d.,])(\d+(?:[.,]\d+)?)\s*[xX×]\s*45\s*[°ºv]", joined))
        if cm:
            csize = float(cm.group(1).replace(",", "."))
            if _apply_chamfer_note(sections, csize):
                assumptions.append(f"The chamfer is {csize:g} x 45° from the note on the drawing.")
        for b in side_bores:
            hit = [n for n in nums if abs(n - b["depth"]) <= max(0.005 * n, 0.03)]
            if hit:
                b["depth"] = min(hit, key=lambda n: abs(n - b["depth"]))
        total = round(sum(q["length"] for q in sections), 3)
        threads = [m.group(0).upper().replace(" ", "") for m in
                   re.finditer(r"\bM\s?(\d+(?:[.,]\d+)?)(?:\s*[xX]\s*(\d+(?:[.,]\d+)?))?",
                               " ".join(g.get("texts") or []))]
        feats_t = []
        for i, b in enumerate(side_bores):
            f = {"id": f"B{i + 1}", "type": "bore", "face": "axial_start" if b["from_start"] else "axial_end",
                 "x": 0, "y": 0, "diameter": b["diameter"], "through": b["through"],
                 "depth": None if b["through"] else b["depth"], "confidence": "medium",
                 "source": "empty area on the axis of the side view (free reader)"}
            for t in threads:
                nom = float(re.match(r"M(\d+(?:[.,]\d+)?)", t).group(1).replace(",", "."))
                if b["diameter"] < nom <= 1.3 * b["diameter"]:
                    f["thread"] = t
                    f["note"] = f"{t} thread on the drawing; the model shows the tap-drill bore."
                    tm = re.search(re.escape(t) + r"[-–=:]*(\d+(?:[.,]\d+)?)DEEP",
                                   joined.upper().replace(" ", ""))
                    if tm:
                        td = float(tm.group(1).replace(",", "."))
                        if not b["through"] and 0 < td < b["depth"]:
                            f["thread_depth"] = td
                            f["note"] = (f"{t} thread {td:g} deep on the drawing, drilled {b['depth']:g} deep; "
                                         "the model shows the tap-drill bore.")
                    break
            feats_t.append(f)
        # A spanner flat given only by a 'W x L' note and its depth.
        dmax0 = max(max(q["diameter_start"], q["diameter_end"]) for q in sections)
        fl = _flat_from_notes(texts, nums, dmax0)
        if fl:
            fdepth, flen, _ftxt = fl
            straight = [(sum(q["length"] for q in sections[:i]), q) for i, q in enumerate(sections)
                        if q["diameter_start"] == q["diameter_end"] == dmax0]
            if straight:
                z0, q = max(straight, key=lambda zq: zq[1]["length"])
                if flen <= q["length"]:
                    feats_t.append({"id": f"F{len(feats_t) + 1}", "type": "flat",
                                    "z": round(z0 + (q["length"] - flen) / 2, 3), "length": flen,
                                    "depth": fdepth, "angle_deg": 0, "confidence": "low",
                                    "source": "flat size note (free reader)",
                                    "note": "Where the flat sits along the part is not dimensioned; "
                                            "it is placed in the middle of the Ø" + format(dmax0, "g") + "."})
                    notes_unclear.append(f"A flat {fdepth:g} deep and {flen:g} long is read from a size note. "
                                         "Its position along the part is not given, so it is in the middle. "
                                         "Move it below if needed.")
        dmax = max(max(q["diameter_start"], q["diameter_end"]) for q in sections)
        base = {"kind": "turned", "length": None, "width": None, "height": None, "profile_points": [],
                "sections": sections, "confidence": "medium",
                "source": "side view profile with a round end view (free reader)"}
        if bores and not feats_t:
            notes_unclear.append("The end view has smaller circles (" + ", ".join(f"Ø{b:g}" for b in bores)
                                 + "): a bore, a thread or a step seen end-on. Add a hole below if it is a bore.")
        if nums and kind == "pdf" and not _near(dmax, nums) and not _near(total, nums):
            notes_unclear.append(f"The length {total:g} and diameter {dmax:g} mm do not match sizes printed on the "
                                 "sheet. Check them.")
        notes_unclear.append("Grooves and tolerances are not read by the free reader, and chamfer, thread and "
                             "flat sizes only from their notes. Check them below.")
        spec = {"part_name": part_name or None, "drawing_number": None, "material": material or None,
                "projection": None, "units": "mm", "drawing_readable": True, "base": base, "features": feats_t,
                "tolerances": [], "assumptions": assumptions, "uncertain": notes_unclear, "not_modelled": []}
        found = {"outline": "turned", "holes": sum(1 for f in feats_t if f["type"] == "bore"), "length": total, "diameter": dmax,
                 "sections": len(sections), "views": len(views)}
        if kind == "pdf":
            found["page"] = g.get("pdf_page")
        bore_txt = "".join(f", with a Ø{b['diameter']:g} bore " + ("right through" if b["through"] else
                                                                     f"{b['depth']:g} deep")
                           for b in side_bores)
        bore_txt += "".join(f", a flat {f['depth']:g} deep x {f['length']:g} long" for f in feats_t
                            if f["type"] == "flat")
        msg = (f"Found a turned part {total:g} mm long, up to Ø{dmax:g}, in {len(sections)} "
               f"section{'s' if len(sections) != 1 else ''}{bore_txt}."
               + (" The sheet scale is unknown, so sizes may be wrong." if scale_unknown else "")
               + " Check the numbers below before building.")
        return {"ok": True, "spec": spec, "found": found, "message": msg}

    # Holes: concentric circles become one hole; the bigger circle is noted.
    inner = sorted(circles_in(plan), key=lambda c: c[2])
    holes: List[Dict[str, Any]] = []
    for cx, cy, r in inner:
        same = next((h for h in holes if math.hypot(h["_cx"] - cx, h["_cy"] - cy) < max(tol * 5, 0.01 * r)), None)
        if same:
            if abs(same["_r"] - r) > tol:
                same["_outer"].append(r)
            continue
        holes.append({"_cx": cx, "_cy": cy, "_r": r, "_outer": []})
    feats = []
    for i, h in enumerate(holes):
        f = {"id": f"H{i + 1}", "type": "hole", "face": "top", "x": mm(h["_cx"] - ox), "y": mm(h["_cy"] - oy),
             "diameter": mm(2 * h["_r"]), "through": True, "confidence": "medium",
             "source": "circle in the top view (free reader)"}
        if h["_outer"]:
            od = mm(2 * max(h["_outer"]))
            f["note"] = f"bigger circle Ø{od:g} on the same centre: a counterbore, countersink or thread. Check it."
            f["confidence"] = "low"
        feats.append(f)

    # Thickness: another view with one side equal to the plan's length or width.
    thick_c = Counter()
    for v in views:
        if v is plan:
            continue
        a, b, c2, d = v["poly"].bounds
        w, h = mm(c2 - a), mm(d - b)
        for side, other in ((w, h), (h, w)):
            if other > 0 and (abs(side - L) <= max(0.2, 0.01 * L) or abs(side - W) <= max(0.2, 0.01 * W)):
                if other < 0.95 * max(L, W):
                    thick_c[round(other, 2)] += 1
    thickness = None
    tsrc = None
    m = re.search(r"(?:\bTHK|\bTHICK(?:NESS)?|\bT\s*=)\s*[:=]?\s*(\d+(?:\.\d+)?)|(\d+(?:\.\d+)?)\s*(?:THK|THICK)",
                  " ".join(g.get("texts") or []), re.I)
    if m:
        thickness = float(m.group(1) or m.group(2))
        tsrc = "thickness note on the drawing"
    elif thick_c:
        thickness = thick_c.most_common(1)[0][0]
        tsrc = "height of the side view"
    if thickness is None:
        notes_unclear.append("Thickness was not found. Type it in as the height.")

    rect = _is_rectangle(pts, max(0.05, tol * k * 5))
    base: Dict[str, Any] = {"kind": "prismatic" if rect else "plate_profile",
                            "length": L if rect else None, "width": W if rect else None,
                            "height": thickness, "profile_points": [] if rect else [list(p) for p in pts],
                            "sections": [], "confidence": "medium",
                            "source": "outline of the top view (free reader)" + (f"; thickness from {tsrc}" if tsrc else "")}
    if not rect and len(pts) > 40:
        assumptions.append(f"Curved edges were turned into {len(pts)} short straight segments.")
    if len(views) > 1:
        assumptions.append(f"Found {len(views)} views; the biggest one was taken as the top view.")
    if feats:
        assumptions.append("Holes are set as through holes. Change depth for blind holes.")
    if nums and kind == "pdf":
        unmatched = [v for v in (L, W) if not _near(v, nums)]
        if unmatched:
            notes_unclear.append("The outline size " + " x ".join(f"{v:g}" for v in (L, W))
                                 + " mm does not match a size printed on the sheet. Check it.")
    notes_unclear.append("Steps, pockets, slots, threads and tolerances are not read by the free reader. Add them below.")

    spec = {"part_name": part_name or None, "drawing_number": None, "material": material or None,
            "projection": None, "units": "mm", "drawing_readable": True, "base": base, "features": feats,
            "tolerances": [], "assumptions": assumptions, "uncertain": notes_unclear, "not_modelled": []}
    found = {"outline": "rectangle" if rect else f"{len(pts)}-point outline", "holes": len(feats),
             "thickness": thickness, "length": L, "width": W, "views": len(views)}
    if kind == "pdf":
        found["page"] = g.get("pdf_page")
    msg = (f"Found a {L:g} x {W:g} mm outline and {len(feats)} hole{'s' if len(feats) != 1 else ''}"
           + (f", {thickness:g} mm thick" if thickness else "") + "."
           + (" The sheet scale is unknown, so sizes may be wrong." if scale_unknown else "")
           + " Check the numbers below before building.")
    return {"ok": True, "spec": spec, "found": found, "message": msg}
