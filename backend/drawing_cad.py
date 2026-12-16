"""
Drawing-to-CAD: the AI half.

Reads a 2D engineering drawing (PDF, image, or a DXF rendered to an image by the CAD service) with
Claude and turns it into a "part spec": one base body plus a list of machining features, in the
coordinate system the CAD service's part builder uses (see cad-service/part_builder.py).

The spec is never built blind: the ERP shows it on a review screen first, a person corrects any
number, and only then is the solid built. A second call ("cross-check") compares the drawing
with pictures of the built model and lists differences for the person to accept or ignore.

Configuration (backend environment):
  ANTHROPIC_API_KEY     required (already used by other AI features in the ERP)
  ANTHROPIC_BASE_URL    optional, default https://api.anthropic.com
  Difficulty levels (picked per drawing on the page) choose the model and how hard it thinks:
    simple  -> claude-haiku-5-5,  effort medium   (clean, simple parts; cheapest)
    normal  -> claude-sonnet-5-5, effort medium   (most drawings; the default)
    complex -> claude-opus-5-5,   effort high     (crowded or multi-view drawings)
  Each can be changed with DRAWING_CAD_MODEL_SIMPLE / _NORMAL / _COMPLEX and
  DRAWING_CAD_EFFORT_SIMPLE / _NORMAL / _COMPLEX. The older DRAWING_CAD_MODEL and DRAWING_CAD_EFFORT
  still set the complex level. "free" uses no AI at all: the person types the part in.
"""
import base64
import json
import os
from typing import Any, Dict, List, Optional, Tuple

FALLBACK_BETA = "server-side-fallback-2026-07-01"

LEVELS: Dict[str, Dict[str, str]] = {
    "simple": {"model": os.environ.get("DRAWING_CAD_MODEL_SIMPLE", "claude-haiku-5-5"),
               "effort": os.environ.get("DRAWING_CAD_EFFORT_SIMPLE", "medium")},
    "normal": {"model": os.environ.get("DRAWING_CAD_MODEL_NORMAL", "claude-sonnet-5-5"),
               "effort": os.environ.get("DRAWING_CAD_EFFORT_NORMAL", "medium")},
    "complex": {"model": os.environ.get("DRAWING_CAD_MODEL_COMPLEX", os.environ.get("DRAWING_CAD_MODEL", "claude-opus-5-5")),
                "effort": os.environ.get("DRAWING_CAD_EFFORT_COMPLEX", os.environ.get("DRAWING_CAD_EFFORT", "high"))},
}
DEFAULT_LEVEL = "normal"
# Models that support the server-side refusal fallback ("fallbacks": "default").
_FALLBACK_MODELS = ("claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5", "claude-fable-5-1", "claude-fable-5-2")


def level_config(level: Optional[str]) -> Tuple[str, Dict[str, str]]:
    lv = (level or DEFAULT_LEVEL).strip().lower()
    if lv not in LEVELS:
        lv = DEFAULT_LEVEL
    return lv, LEVELS[lv]

# Published per-million-token prices (USD) used only for the cost shown on screen.
PRICE_PER_MTOK = {
    "claude-opus-5-5": (4.0, 20.0), "claude-opus-5": (5.0, 25.0), "claude-sonnet-5-5": (2.0, 10.0),
    "claude-sonnet-5": (2.0, 10.0), "claude-haiku-5-5": (0.10, 0.50),
    "claude-fable-5-2": (8.0, 40.0), "claude-opus-4-8": (5.0, 25.0), "claude-sonnet-4-5": (3.0, 15.0),
}

FEATURE_TYPES = [
    "hole", "bore", "pocket", "slot", "boss", "cut_block", "chamfer", "fillet",
    "groove", "cross_hole", "flat", "keyway", "thread", "note", "surface_finish",
]
FACES = ["top", "bottom", "front", "back", "left", "right", "axial_start", "axial_end"]
EDGES = ["vertical_outer", "top_outer", "bottom_outer", "all_outer", "ends", "start", "end"]

NUM = {"type": ["number", "null"]}
INT = {"type": ["integer", "null"]}
STR = {"type": ["string", "null"]}


def _obj(props: Dict[str, Any]) -> Dict[str, Any]:
    return {"type": "object", "properties": props, "required": list(props.keys()),
            "additionalProperties": False}


FEATURE_SCHEMA = _obj({
    "id": {"type": "string"},
    "type": {"type": "string", "enum": FEATURE_TYPES},
    "face": {"type": ["string", "null"], "enum": FACES + [None]},
    "x": NUM, "y": NUM, "z": NUM,
    "diameter": NUM, "depth": NUM, "through": {"type": ["boolean", "null"]},
    "length": NUM, "width": NUM, "height": NUM, "radius": NUM, "angle_deg": NUM,
    "count_u": INT, "count_v": INT, "pitch_u": NUM, "pitch_v": NUM,
    "pcd": NUM, "start_angle_deg": NUM,
    "thread": STR, "cbore_diameter": NUM, "cbore_depth": NUM,
    "csk_diameter": NUM, "csk_angle_deg": NUM,
    "edges": {"type": ["string", "null"], "enum": EDGES + [None]},
    "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
    "source": STR,
    "note": STR,
})

SPEC_SCHEMA = _obj({
    "part_name": STR,
    "drawing_number": STR,
    "material": STR,
    "projection": {"type": "string", "enum": ["first_angle", "third_angle", "unknown"]},
    "units": {"type": "string", "enum": ["mm", "inch"]},
    "drawing_readable": {"type": "boolean"},
    "base": _obj({
        "kind": {"type": "string", "enum": ["prismatic", "plate_profile", "turned"]},
        "length": NUM, "width": NUM, "height": NUM,
        "profile_points": {"type": ["array", "null"],
                           "items": {"type": "array", "items": {"type": "number"}}},
        "sections": {"type": ["array", "null"], "items": _obj({
            "length": {"type": "number"},
            "diameter_start": {"type": "number"},
            "diameter_end": {"type": "number"},
        })},
        "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
        "source": STR,
    }),
    "features": {"type": "array", "items": FEATURE_SCHEMA},
    "tolerances": {"type": "array", "items": _obj({
        "label": {"type": "string"},
        "nominal": NUM, "tol_upper": NUM, "tol_lower": NUM,
        "raw_spec": STR,
        "feature_id": STR,
    })},
    "assumptions": {"type": "array", "items": {"type": "string"}},
    "uncertain": {"type": "array", "items": {"type": "string"}},
    "not_modelled": {"type": "array", "items": {"type": "string"}},
})

CHECK_SCHEMA = _obj({
    "summary": {"type": "string"},
    "matches_drawing": {"type": "boolean"},
    "issues": {"type": "array", "items": _obj({
        "feature_id": STR,
        "problem": {"type": "string"},
        "field": STR,
        "suggested_value": {"type": ["number", "string", "boolean", "null"]},
        "severity": {"type": "string", "enum": ["high", "medium", "low"]},
    })},
})


EXTRACT_SYSTEM = """You read 2D mechanical engineering drawings for a precision machine shop (jigs, fixtures, machined parts) and describe the part so that a CAD program can model it exactly.

Return ONE part spec as JSON in the given schema. The model is built literally from your numbers, then a person checks every value on a review screen, so:
- Use only dimensions you can read on the drawing (or that follow by simple arithmetic from them: a total minus a step, a PCD from a radius, a position from chained dimensions). Never invent a size. If a value must be assumed, still give your best value, set confidence "low", and say what you assumed in "assumptions".
- For each feature put in "source" where its numbers come from, in a few words (e.g. "top view, 4x Ø8.5 THRU, 70 / 30 pitch").
- List anything unreadable or ambiguous in "uncertain". If the drawing is too unclear to model at all, set drawing_readable false and explain in "uncertain".
- Work in millimetres. If the drawing is in inches, set units "inch" but still convert every number to mm.
- Decide the projection (first angle is common in India; check the symbol) before relating views to each other.

COORDINATE SYSTEM (mm)
Prismatic and plate parts: origin at the bottom-left-front corner of the stock. X = length, left to right in the front view. Y = width, front to back (upwards in the top view). Z = height, bottom to top in the front view. The stock spans 0..length, 0..width, 0..height.
Turned parts (shafts, bushes, pins, flanges): the axis is Z. z = 0 is the LEFT end face as drawn ("axial_start"); the other end is "axial_end". The axis passes through x = 0, y = 0.
All x, y, z values are GLOBAL positions in this system, not offsets from a feature.

BASE BODY
- prismatic: a rectangular block. Give length, width, height of the finished outer size.
- plate_profile: a plate of constant thickness ("height") whose outline is not a rectangle. Give profile_points as [x, y] corners of the outline in order (top view, mm). Approximate a large outer radius with a few points and say so in assumptions; small corner radii go in a fillet feature instead.
- turned: give "sections" from axial_start to axial_end, each with its length and the diameter at its start and end (equal for a plain cylinder, different for a taper). Bores, grooves, holes etc. are features, not sections.

FEATURES (type, the fields that matter, everything else null)
- hole: face, position, diameter, through or depth. Tapped hole: thread (e.g. "M8" or "M8x1.25") and the thread depth as depth; leave diameter null and the tap drill is used. Counterbore: cbore_diameter, cbore_depth. Countersink: csk_diameter, csk_angle_deg (90 if not given). On top/bottom give x, y; on front/back give x, z; on left/right give y, z; on axial faces give x, y (0, 0 for a centre hole).
- bore: like hole, for a large plain bore (e.g. the bore of a bush on axial_start, through).
- Patterns of holes: give the FIRST hole's position and count_u / count_v with pitch_u / pitch_v along the face's two axes (top/bottom: u = X, v = Y; front/back: u = X, v = Z; left/right: u = Y, v = Z; axial: u = X, v = Y). Holes on a pitch circle: x, y = the circle's centre, pcd = its diameter, count_u = number of holes, start_angle_deg = angle of the first hole from the +X direction.
- pocket: face, x, y (or the face's two coordinates) = CENTRE of the pocket, length (along the face's u axis), width (along v), depth, radius = corner radius. Rotated pocket: angle_deg.
- slot: a rounded-end slot. Centre position, length = overall end-to-end length, width, depth (or through true), angle_deg from the face's u axis.
- boss: a round boss added on a face. Centre position, diameter, height (standing out from the face).
- cut_block: a rectangular step, notch or shoulder removed from a block. x, y, z = its MINIMUM corner, length / width / height = its size along X / Y / Z. Use it for steps, rebates and open slots that run off the part.
- chamfer / fillet on outer edges: edges = vertical_outer (the 4 vertical corners of a block), top_outer, bottom_outer, all_outer; for turned parts ends, start or end. Chamfer size in length, fillet size in radius.
- groove (turned): z = groove start from axial_start, width, diameter = groove root diameter.
- cross_hole (turned): z = position along the axis, diameter, through or depth, angle_deg around the axis from +X.
- flat (turned): z = start, length, depth from the outside diameter, count_u = 2 for two opposite flats (across-flats size AF on diameter D gives depth = (D - AF) / 2), angle_deg.
- keyway (turned): z = start, length, width, depth, angle_deg around the axis.
- thread (external thread on a turned diameter): thread spec and z / length in note. It is recorded, not modelled.
- note / surface_finish: anything that matters for manufacture but has no geometry (heat treatment, surface finish, "break all sharp edges", plating).
Give every feature a short id (F1, F2 ...). Put features that cannot be described with these types in "not_modelled" (freeform surfaces, sheet-metal bends, welds, castings, knurling, engraving, assemblies).

TOLERANCES
List each toleranced dimension, fit (H7, g6 ...), and geometric tolerance in "tolerances" with its nominal, upper and lower deviation where given, the raw text in raw_spec, and the feature id it belongs to. These are recorded for inspection; the model is built at nominal.

Check before answering: the stock size matches the overall dimensions in every view; every hole count matches the "nX" callouts; no position puts a feature outside the part."""


CHECK_SYSTEM = """You are checking a CAD model built from a 2D engineering drawing by a machine shop. You get the drawing, pictures of the built model (iso, front, top and right views, in the coordinate system described in the spec: X = length left to right, Y = width front to back, Z = height; turned parts have their axis along Z), the spec it was built from, and the build report.

Compare the model with the drawing, feature by feature: overall size, every hole (count, size, position, through or blind), pockets, slots, steps, chamfers, turned diameters and lengths. Report only real differences you can point to on the drawing. For each, give the feature id (null if a feature is missing), the problem in one plain sentence, and where possible the spec field and the value it should have, so it can be applied with one click. Include features marked failed in the build report. Do not report tolerances, threads or notes that are recorded but not modelled. If the model matches, say so and return no issues."""


def content_blocks_for_drawing(raw: bytes, mime: str, filename: str,
                               dxf_png_b64: Optional[str] = None,
                               dxf_dims: Optional[List[Dict[str, Any]]] = None,
                               dxf_texts: Optional[List[str]] = None) -> List[Dict[str, Any]]:
    """Message content blocks that show the drawing to the model."""
    name = (filename or "").lower()
    if dxf_png_b64:
        blocks = [{"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": dxf_png_b64}}]
        facts = {"dimension_values_in_file": (dxf_dims or [])[:300], "text_in_file": (dxf_texts or [])[:200]}
        blocks.append({"type": "text", "text": "This drawing is a DXF file, rendered above. The file itself also "
                       "carries these exact dimension values and texts; prefer them over digits read off the picture:\n"
                       + json.dumps(facts)})
        return blocks
    if mime == "application/pdf" or name.endswith(".pdf"):
        return [{"type": "document", "source": {"type": "base64", "media_type": "application/pdf",
                                                "data": base64.b64encode(raw).decode()}}]
    media = mime if mime in ("image/png", "image/jpeg", "image/webp", "image/gif") else (
        "image/png" if name.endswith(".png") else "image/jpeg")
    return [{"type": "image", "source": {"type": "base64", "media_type": media,
                                         "data": base64.b64encode(raw).decode()}}]


def cost_usd(model: str, usage: Dict[str, Any]) -> Optional[float]:
    price = PRICE_PER_MTOK.get(model)
    if not price or not usage:
        return None
    inp = (usage.get("input_tokens") or 0) + (usage.get("cache_creation_input_tokens") or 0) * 1.25 \
        + (usage.get("cache_read_input_tokens") or 0) * 0.1
    out = usage.get("output_tokens") or 0
    return round(inp / 1e6 * price[0] + out / 1e6 * price[1], 4)


class DrawingAIError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


async def ask_claude_json(api_key: str, base_url: str, system: str, content: List[Dict[str, Any]],
                          schema: Dict[str, Any], max_tokens: int = 32000,
                          level: Optional[str] = None) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """One Claude call that must answer in `schema`, at the given difficulty level. Returns (data, usage_info)."""
    import anthropic

    client = anthropic.AsyncAnthropic(api_key=api_key, base_url=base_url or None,
                                      max_retries=2, timeout=900.0)
    level, cfg_level = level_config(level)
    model = cfg_level["model"]
    effort = cfg_level["effort"]
    output_config: Dict[str, Any] = {"format": {"type": "json_schema", "schema": schema}}
    if effort and not any(old in model for old in ("-4-5", "-4-1", "-4-0", "claude-3")):
        output_config["effort"] = effort
    fallback_kw: Dict[str, Any] = {}
    if model in _FALLBACK_MODELS:
        fallback_kw = {"betas": [FALLBACK_BETA], "fallbacks": "default"}

    async def _run(cfg: Dict[str, Any], sys_text: str):
        async with client.beta.messages.stream(
            model=model,
            max_tokens=max_tokens,
            system=sys_text,
            messages=[{"role": "user", "content": content}],
            output_config=cfg,
            **fallback_kw,
        ) as stream:
            return await stream.get_final_message()

    try:
        try:
            msg = await _run(output_config, system)
        except anthropic.BadRequestError as e:
            # If the schema itself is refused (e.g. a model without structured outputs), ask for the
            # same JSON in plain text instead and parse it ourselves.
            text = (getattr(e, "message", "") or str(e)).lower()
            if "schema" not in text and "format" not in text and "output_config" not in text:
                raise
            cfg = {k: v for k, v in output_config.items() if k != "format"}
            sys_text = system + "\n\nAnswer with ONE JSON object only, no other text, matching this JSON schema:\n" \
                + json.dumps(schema)
            msg = await _run(cfg, sys_text)
    except anthropic.AuthenticationError:
        raise DrawingAIError(503, "The Anthropic API key was refused. Check ANTHROPIC_API_KEY in the backend settings.")
    except anthropic.PermissionDeniedError:
        raise DrawingAIError(503, f"This API key cannot use the model {model}. Pick another difficulty, or set DRAWING_CAD_MODEL_" + level.upper() + " to a model it can use.")
    except anthropic.NotFoundError:
        raise DrawingAIError(503, f"The model {model} was not found. Pick another difficulty, or set DRAWING_CAD_MODEL_" + level.upper() + " to an available model.")
    except anthropic.RateLimitError:
        raise DrawingAIError(429, "The AI service is busy or the account's usage limit was reached. Try again in a minute.")
    except anthropic.BadRequestError as e:
        raise DrawingAIError(400, f"The AI service rejected the request: {(getattr(e, 'message', '') or str(e))[:300]}")
    except anthropic.APIConnectionError:
        raise DrawingAIError(502, "Could not reach the AI service. Try again.")
    except anthropic.APIStatusError as e:
        raise DrawingAIError(502, f"AI service error {e.status_code}. Try again.")

    usage = msg.usage.model_dump() if getattr(msg, "usage", None) else {}
    used_model = getattr(msg, "model", None) or model
    info = {"level": level, "model": used_model, "input_tokens": usage.get("input_tokens"),
            "output_tokens": usage.get("output_tokens"),
            "cost_usd": cost_usd(used_model, usage) or cost_usd(model, usage)}

    if msg.stop_reason == "refusal":
        raise DrawingAIError(422, "The AI declined to read this drawing. Try a clearer copy or a different file.")
    if msg.stop_reason == "max_tokens":
        raise DrawingAIError(422, "The drawing has more detail than one pass can describe. Split the sheet "
                                  "(one part per upload) and try again.")
    text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text").strip()
    if not text:
        raise DrawingAIError(502, "The AI returned no answer. Try again.")
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        try:
            data = json.loads(text[start:end + 1])
        except Exception:
            raise DrawingAIError(502, "The AI answer could not be read. Try again.")
    return data, info


def clean_spec(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Light tidy-up of a spec coming from the AI or the review screen: unique ids, numbers as
    numbers, nothing the builder doesn't use. Values are never changed."""
    spec = dict(spec or {})
    feats = []
    seen = set()
    for i, f in enumerate(spec.get("features") or []):
        if not isinstance(f, dict) or not f.get("type"):
            continue
        f = dict(f)
        fid = str(f.get("id") or f"F{i + 1}")
        while fid in seen:
            fid += "b"
        seen.add(fid)
        f["id"] = fid
        for k, v in list(f.items()):
            if isinstance(v, str) and k not in ("id", "type", "face", "thread", "edges", "confidence",
                                                "source", "note"):
                try:
                    f[k] = float(v) if v.strip() else None
                except ValueError:
                    pass
        feats.append(f)
    spec["features"] = feats
    return spec


def blank_spec(base_kind: str = "prismatic", part_name: str = "", material: str = "") -> Dict[str, Any]:
    """An empty spec for the free mode, where the person types the part in by hand (no AI)."""
    kind = base_kind if base_kind in ("prismatic", "plate_profile", "turned") else "prismatic"
    base: Dict[str, Any] = {"kind": kind, "length": None, "width": None, "height": None,
                            "profile_points": [], "sections": [], "confidence": "high", "source": "typed by hand"}
    if kind == "turned":
        base["sections"] = [{"length": None, "diameter_start": None, "diameter_end": None}]
    return {"part_name": part_name or None, "drawing_number": None, "material": material or None,
            "projection": None, "units": "mm", "drawing_readable": True, "base": base, "features": [],
            "tolerances": [], "assumptions": [], "uncertain": [], "not_modelled": []}
