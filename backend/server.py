from fastapi import FastAPI, APIRouter, HTTPException, Depends, status, Query, Request, Response, UploadFile, File, Form, BackgroundTasks, Header
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from fastapi.responses import StreamingResponse, PlainTextResponse
from dotenv import load_dotenv
from starlette.middleware.cors import CORSMiddleware
from motor.motor_asyncio import AsyncIOMotorClient
from pymongo import UpdateOne
from pymongo.errors import BulkWriteError
import os
import logging
import bcrypt
import jwt
import uuid
import base64
import io
import gzip
import csv
import asyncio
import secrets
import pyotp
import phonenumbers
import httpx
from pathlib import Path
from pydantic import BaseModel, Field, EmailStr, ConfigDict
from typing import List, Optional, Literal, Any, Dict
from datetime import datetime, timezone, timedelta
from reportlab.lib.pagesizes import A4
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
from twilio.rest import Client as TwilioClient
from twilio.base.exceptions import TwilioRestException
from email.message import EmailMessage
from email.utils import parseaddr, parsedate_to_datetime
from email.header import decode_header
import smtplib
import imaplib
import email as emaillib
import re
import ssl
import hashlib
from bson import ObjectId
from io import BytesIO
from cryptography.fernet import Fernet, InvalidToken
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / '.env')

# ---------------- PDF font registration ----------------
# Helvetica (reportlab default) lacks proper rupee glyph + many UTF-8 symbols.
# Try DejaVuSans (present on most Ubuntu/Debian + Railway), then a bundled
# fallback in backend/fonts/, then give up and use Helvetica.
_PDF_FONT_REGULAR = "Helvetica"
_PDF_FONT_BOLD = "Helvetica-Bold"

# Selectable invoice font catalog (Settings > Invoice Template > Font). Each entry is tried
# in order: local system path(s) first (fast, no network), then a CDN download into
# backend/fonts/ as a fallback for environments (like a minimal Railway container) that don't
# ship these font packages. All CDN sources are Google Fonts' own OFL-licensed static TTFs,
# fetched via jsdelivr's GitHub mirror (same CDN domain already used for DejaVuSans below).
# Every font here was verified to include the ₹ (U+20B9) glyph except LiberationSans, which
# is kept only because it's the closest metric match to the old Vyapar look; DejaVuSans is
# aliased over Helvetica as a global safety net regardless of which one is picked.
_FONT_CATALOG = {
    "liberation_sans": {
        "label": "Liberation Sans (Arial-style) — current default",
        "system": [("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
                    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"),
                   ("/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
                    "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf")],
        "cdn": None,
    },
    "liberation_serif": {
        "label": "Liberation Serif (Times New Roman-style)",
        "system": [("/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf",
                    "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf"),
                   ("/usr/share/fonts/truetype/liberation2/LiberationSerif-Regular.ttf",
                    "/usr/share/fonts/truetype/liberation2/LiberationSerif-Bold.ttf")],
        # No reliable public CDN for Liberation fonts (Red Hat's family, not on Google Fonts),
        # so this ships bundled directly in backend/fonts/ instead of being fetched at runtime.
        "cdn": [("LiberationSerif-Regular.ttf", ""), ("LiberationSerif-Bold.ttf", "")],
    },
    "carlito": {
        "label": "Carlito (Calibri-style)",
        "system": [("/usr/share/fonts/truetype/crosextra/Carlito-Regular.ttf",
                    "/usr/share/fonts/truetype/crosextra/Carlito-Bold.ttf")],
        "cdn": [("Carlito-Regular.ttf", "https://cdn.jsdelivr.net/gh/google/fonts@main/ofl/carlito/Carlito-Regular.ttf"),
                ("Carlito-Bold.ttf", "https://cdn.jsdelivr.net/gh/google/fonts@main/ofl/carlito/Carlito-Bold.ttf")],
    },
    "caladea": {
        "label": "Caladea (Cambria-style, modern serif)",
        "system": [("/usr/share/fonts/truetype/crosextra/Caladea-Regular.ttf",
                    "/usr/share/fonts/truetype/crosextra/Caladea-Bold.ttf")],
        "cdn": [("Caladea-Regular.ttf", "https://cdn.jsdelivr.net/gh/google/fonts@main/ofl/caladea/Caladea-Regular.ttf"),
                ("Caladea-Bold.ttf", "https://cdn.jsdelivr.net/gh/google/fonts@main/ofl/caladea/Caladea-Bold.ttf")],
    },
    "lato_light": {
        "label": "Lato Light (closest open equivalent to Calibri Light) — recommended",
        "system": [("/usr/share/fonts/truetype/lato/Lato-Light.ttf",
                    "/usr/share/fonts/truetype/lato/Lato-Bold.ttf")],
        "cdn": [("Lato-Light.ttf", "https://cdn.jsdelivr.net/gh/google/fonts@main/ofl/lato/Lato-Light.ttf"),
                ("Lato-Bold.ttf", "https://cdn.jsdelivr.net/gh/google/fonts@main/ofl/lato/Lato-Bold.ttf")],
    },
    "lato_regular": {
        "label": "Lato Regular",
        "system": [("/usr/share/fonts/truetype/lato/Lato-Regular.ttf",
                    "/usr/share/fonts/truetype/lato/Lato-Bold.ttf")],
        "cdn": [("Lato-Regular.ttf", "https://cdn.jsdelivr.net/gh/google/fonts@main/ofl/lato/Lato-Regular.ttf"),
                ("Lato-Bold.ttf", "https://cdn.jsdelivr.net/gh/google/fonts@main/ofl/lato/Lato-Bold.ttf")],
    },
    "dejavu_sans": {
        "label": "DejaVu Sans",
        "system": [("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")],
        "cdn": [("DejaVuSans.ttf", "https://cdn.jsdelivr.net/npm/dejavu-fonts-ttf@2.37.3/ttf/DejaVuSans.ttf"),
                ("DejaVuSans-Bold.ttf", "https://cdn.jsdelivr.net/npm/dejavu-fonts-ttf@2.37.3/ttf/DejaVuSans-Bold.ttf")],
    },
    "noto_sans": {
        "label": "Noto Sans",
        "system": [(str(Path(__file__).parent / "fonts" / "NotoSans-Regular.ttf"),
                    str(Path(__file__).parent / "fonts" / "NotoSans-Bold.ttf"))],
        "cdn": None,
    },
}
_DEFAULT_FONT_KEY = "lato_light"
_registered_font_names: Dict[str, tuple] = {}  # font_key -> (regular_name, bold_name), cached per process
_registered_font_paths: Dict[str, tuple] = {}  # font_key -> (regular_path, bold_path) actually used

def _ensure_font_files_on_disk():
    """Best-effort: fetch any CDN-sourced catalog fonts not already present in backend/fonts/.
    Runs once at startup; idempotent. Failures are non-fatal (falls back to Helvetica/DejaVu)."""
    try:
        import urllib.request
        target_dir = Path(__file__).parent / "fonts"
        target_dir.mkdir(parents=True, exist_ok=True)
        for entry in _FONT_CATALOG.values():
            for fname, url in (entry.get("cdn") or []):
                tgt = target_dir / fname
                if tgt.exists() and tgt.stat().st_size > 20_000:
                    continue
                try:
                    urllib.request.urlretrieve(url, str(tgt))
                except Exception:
                    pass
    except Exception:
        pass

def _register_font_by_key(key: str, alias_helvetica: bool = False):
    """Register (if needed) and return (regular_name, bold_name) for a catalog font key.
    Tries system paths first, then the CDN-downloaded copy in backend/fonts/. Returns None
    if nothing for this key could be found, so the caller can fall back to the process default.
    If alias_helvetica=True, also re-registers the same TTF files under reportlab's built-in
    "Helvetica"/"Helvetica-Bold" names, so code paths that hardcode those names (e.g. table
    cell styles that inherit reportlab defaults) still pick up a ₹-capable font."""
    if key in _registered_font_names:
        names = _registered_font_names[key]
    else:
        entry = _FONT_CATALOG.get(key)
        if not entry:
            return None
        import os as _os
        candidates = list(entry.get("system") or [])
        if entry.get("cdn"):
            fonts_dir = Path(__file__).parent / "fonts"
            cdn_names = [fname for fname, _url in entry["cdn"]]
            if len(cdn_names) == 2:
                candidates.append((str(fonts_dir / cdn_names[0]), str(fonts_dir / cdn_names[1])))
        reg_name, bold_name = f"Inv_{key}", f"Inv_{key}_B"
        names = None
        for reg_path, bold_path in candidates:
            try:
                if _os.path.exists(reg_path) and _os.path.exists(bold_path):
                    pdfmetrics.registerFont(TTFont(reg_name, reg_path))
                    pdfmetrics.registerFont(TTFont(bold_name, bold_path))
                    names = (reg_name, bold_name)
                    _registered_font_names[key] = names
                    _registered_font_paths[key] = (reg_path, bold_path)
                    break
            except Exception:
                continue
        if not names:
            return None
    if alias_helvetica and key in _registered_font_paths:
        try:
            reg_path, bold_path = _registered_font_paths[key]
            pdfmetrics.registerFont(TTFont("Helvetica", reg_path))
            pdfmetrics.registerFont(TTFont("Helvetica-Bold", bold_path))
        except Exception:
            pass
    return names

def _try_register_pdf_fonts():
    """Startup default: register whichever catalog font is actually available on this host,
    in priority order, and alias it over Helvetica so any code path using the reportlab
    built-in name still gets a ₹-capable font. This sets the process-wide fallback used
    whenever a specific invoice's chosen font_family isn't available on this host."""
    global _PDF_FONT_REGULAR, _PDF_FONT_BOLD
    for key in ("liberation_sans", "dejavu_sans", "lato_light", "noto_sans"):
        names = _register_font_by_key(key, alias_helvetica=True)
        if not names:
            continue
        _PDF_FONT_REGULAR, _PDF_FONT_BOLD = names
        try:
            import logging as _l
            _l.getLogger(__name__).info("PDF fonts registered (default): %s / %s", *names)
        except Exception:
            pass
        return names[0]
    return _PDF_FONT_REGULAR

def _font_for_invoice(font_key: Optional[str]):
    """Resolve the (regular, bold) font names to use for one PDF render: the Settings-chosen
    font_family if it's available on this host, else the process-wide default resolved at
    startup by _try_register_pdf_fonts(). Never raises — always returns a usable pair."""
    if font_key:
        names = _register_font_by_key(font_key)
        if names:
            return names
    return (_PDF_FONT_REGULAR, _PDF_FONT_BOLD)

# Order matters: try to download then register the startup default
_ensure_font_files_on_disk()
_try_register_pdf_fonts()

MONGO_URL = os.environ['MONGO_URL']
DB_NAME = os.environ['DB_NAME']
# Never fall back to a hardcoded default: 'dev-secret' is published in this public repo, so a
# missing or renamed env var would silently let anyone forge an admin token. A random
# per-process key is secure and fails loudly (sessions drop) rather than failing silently.
JWT_SECRET = os.environ.get('JWT_SECRET') or ''
if not JWT_SECRET:
    JWT_SECRET = secrets.token_urlsafe(48)
    logging.error("JWT_SECRET is not set - using a random per-process key. All sessions are "
                  "invalidated now and on every restart. Set JWT_SECRET in the environment.")
EMERGENT_LLM_KEY = os.environ.get('EMERGENT_LLM_KEY', '')

client = AsyncIOMotorClient(MONGO_URL)
db = client[DB_NAME]

app = FastAPI(title="Denplex ERP")
api = APIRouter(prefix="/api")
security = HTTPBearer(auto_error=False)

# Trial role write-guard middleware: trial users cannot mutate (DELETE/PUT/PATCH) on /api/*
@app.middleware("http")
async def trial_write_guard(request: Request, call_next):
    if request.url.path.startswith("/api") and request.method in ("DELETE", "PUT", "PATCH"):
        auth = request.headers.get("authorization", "")
        if auth.lower().startswith("bearer "):
            try:
                token = auth.split(" ", 1)[1]
                payload = jwt.decode(token, JWT_SECRET, algorithms=["HS256"])
                if payload.get("role") == "trial":
                    from fastapi.responses import JSONResponse
                    return JSONResponse(
                        status_code=403,
                        content={"detail": "Trial accounts have view + create access only. Editing and deleting are disabled during the 1-month trial. Please contact admin@denplex.co for a full license."},
                    )
            except Exception:
                pass
    return await call_next(request)

# Audit middleware: log all successful writes (POST/PUT/PATCH/DELETE) on /api/* by authenticated users
@app.middleware("http")
async def audit_writes_mw(request: Request, call_next):
    response = await call_next(request)
    try:
        path = request.url.path
        method = request.method
        if (method in ("POST", "PUT", "PATCH", "DELETE")
                and path.startswith("/api/")
                and not path.startswith("/api/auth/")
                and not path.startswith("/api/audit")
                and response.status_code < 400):
            auth = request.headers.get("authorization", "")
            user_name = "anonymous"
            if auth.lower().startswith("bearer "):
                try:
                    token = auth.split(" ", 1)[1]
                    p = jwt.decode(token, JWT_SECRET, algorithms=["HS256"])
                    u = await db.users.find_one({"id": p["sub"]}, {"_id": 0, "name": 1, "email": 1})
                    if u:
                        user_name = u.get("name") or u.get("email") or "unknown"
                except Exception:
                    pass
            fwd = request.headers.get("x-forwarded-for", "")
            ip = fwd.split(",")[0].strip() if fwd else (request.client.host if request.client else "")
            await db.audit_logs.insert_one({
                "id": str(uuid.uuid4()),
                "user": user_name,
                "action": method.lower(),
                "entity": "api",
                "entity_id": path,
                "details": {"status": response.status_code},
                "ip": ip,
                "user_agent": (request.headers.get("user-agent", "") or "")[:300],
                "created_at": datetime.now(timezone.utc).isoformat(),
            })
    except Exception as e:
        logger.warning("audit writes mw failed: %s", e)
    return response

ROLES = ["admin", "manager", "production", "qc", "accountant", "ca", "sales", "marketing", "design", "employee", "trial"]

# ---------------- helpers ----------------
def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()

def new_id() -> str:
    return str(uuid.uuid4())

def hash_password(pw: str) -> str:
    return bcrypt.hashpw(pw.encode(), bcrypt.gensalt()).decode()

def verify_password(pw: str, h: str) -> bool:
    try:
        return bcrypt.checkpw(pw.encode(), h.encode())
    except Exception:
        return False

def create_token(uid: str, role: str) -> str:
    payload = {"sub": uid, "role": role, "exp": datetime.now(timezone.utc) + timedelta(days=7)}
    return jwt.encode(payload, JWT_SECRET, algorithm="HS256")

def _normalize_phone(raw: str) -> str:
    """Parse a phone number into E.164 (e.g. +919876543210). Defaults to India ("IN") when
    no country code is given, since Denplex's user base is India-only. Raises ValueError with
    a user-facing message on anything unparseable."""
    raw = (raw or "").strip()
    if not raw:
        raise ValueError("Phone number required")
    try:
        parsed = phonenumbers.parse(raw, None if raw.startswith("+") else "IN")
        if not phonenumbers.is_valid_number(parsed):
            raise ValueError("Invalid phone number")
        return phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)
    except phonenumbers.NumberParseException as ex:
        raise ValueError(f"Phone parse error: {ex}")

# ---------------------------------------------------------------------------
# Per-user module access
# ---------------------------------------------------------------------------
# An admin can toggle individual modules on/off per user in Users & Permissions. Until now that
# map only hid nav groups in the browser (AppLayout.jsx / MobileMenu.jsx), so anyone who knew a
# URL could still call the API directly and get the data the toggle was meant to withhold. The
# table below maps an API path back to the module whose toggle governs it, using the same eight
# keys the sidebar uses.
#
# Only paths belonging to EXACTLY ONE module are listed. Shared masters are deliberately absent:
# /parts is read by a salesperson building a quotation, /suppliers by a production user raising a
# job-work-out challan, /parties and /settings by every page that renders a document, /registers
# by whoever keeps that log book. Mapping those would turn "no production access" into "cannot
# quote", which is not what the toggle means. Same for /email and /google — they configure the
# mail integration but also send documents out of Sales and Procurement.
#
# Matching is longest-prefix-first, so /reports/pnl resolves to accounts while /reports/grir
# resolves to procurement.
MODULE_PATHS = [
    # sales
    ("/api/leads", "sales"),
    ("/api/quotations", "sales"),
    ("/api/proforma-invoices", "sales"),
    ("/api/sale-orders", "sales"),
    ("/api/delivery-challans", "sales"),
    ("/api/invoices", "sales"),
    ("/api/credit-notes", "sales"),
    ("/api/sale-returns", "sales"),
    ("/api/payments-in", "sales"),
    ("/api/email-docs", "sales"),
    # accounts
    ("/api/accounting", "accounts"),
    ("/api/accounts", "accounts"),
    ("/api/bank-statements", "accounts"),
    ("/api/costing", "accounts"),
    ("/api/cheques", "accounts"),
    ("/api/reports/pnl", "accounts"),
    ("/api/reports/balance-sheet", "accounts"),
    ("/api/reports/gst", "accounts"),
    ("/api/reports/overdue", "accounts"),
    # production
    ("/api/part-library", "production"),
    ("/api/fixture", "production"),
    ("/api/cad", "production"),
    ("/api/drawing-cad", "production"),
    ("/api/machining", "production"),
    ("/api/bom", "production"),
    ("/api/work-orders", "production"),
    ("/api/machines", "production"),
    ("/api/planning", "production"),
    ("/api/job-cards", "production"),
    ("/api/job-work-out", "production"),
    ("/api/material-states", "production"),
    # procurement
    ("/api/purchase-orders", "procurement"),
    ("/api/goods-receipts", "procurement"),
    ("/api/vendor-bills", "procurement"),
    ("/api/payments-out", "procurement"),
    ("/api/purchase-returns", "procurement"),
    ("/api/expenses", "procurement"),
    ("/api/expense-categories", "procurement"),
    ("/api/reports/grir", "procurement"),
    ("/api/reports/purchase-spend", "procurement"),
    # quality
    ("/api/qc-inspections", "quality"),
    ("/api/qc-reports", "quality"),
    ("/api/ncrs", "quality"),
    ("/api/capas", "quality"),
    ("/api/instruments", "quality"),
    ("/api/iso-documents", "quality"),
    # marketing
    ("/api/campaigns", "marketing"),
    ("/api/marketing", "marketing"),
    # hr
    ("/api/employees", "hr"),
    ("/api/attendance", "hr"),
    # administration
    ("/api/users", "administration"),
    ("/api/admin", "administration"),
    ("/api/audit-logs", "administration"),
    ("/api/recycle-bin", "administration"),
    ("/api/webhooks", "administration"),
    ("/api/integrations", "administration"),
]

# Longest first so a more specific prefix always wins over its parent.
_MODULE_PATHS_SORTED = sorted(MODULE_PATHS, key=lambda kv: len(kv[0]), reverse=True)


# Who may touch a module when the user has NO explicit toggle for it (the DEFAULT state).
#
# Until this existed, DEFAULT meant "fall through to the route's own role check" — and 98 of the
# module-mapped GET routes have no role check at all, so in practice any signed-in user could
# read another module's data by typing the URL: P&L, balance sheet, every payment and expense,
# vendor bills, purchase orders. The sidebar hid those menus but the API never enforced it.
#
# This is NOT the sidebar's role list copied over. The sidebar lists who the menu is FOR, which
# is narrower than who needs the data: an accountant can create an invoice (POST /invoices) while
# Sales is listed as manager+sales only, so copying the menu table literally would let someone
# write a document they cannot read. Each entry below is the union of the menu's roles and every
# role allowed to write anywhere in that module — if you are trusted to write it, you are trusted
# to read it. That construction also guarantees this check can never refuse a write that
# require_roles permits.
#
# Additions beyond that union, both deliberate:
#   - qc reads production: an inspection is raised against a work order, so QC.jsx and
#     RoutingPanel fetch /work-orders and /machines. Without it the QC screens render empty.
#   - trial and employee keep the modules they can write in, so neither loses a screen it had.
#
# Shared data is NOT mapped to a module at all and so never reaches this check — /parts,
# /suppliers, /parties, /settings, /registers, /masters, /dashboard, /search, /email, /google,
# and (added when this landed) /inventory and /documents. Stock levels are picked from the sales
# invoice screen and the purchase bill screen; /documents is the generic attachment store behind
# AttachmentsPopover on Payment-In and Payment-Out. Gating either one breaks working pages.
MODULE_DEFAULT_ROLES = {
    "sales":          {"manager", "sales", "accountant", "ca", "trial"},
    "accounts":       {"manager", "accountant", "ca", "trial"},
    "production":     {"manager", "production", "design", "accountant", "qc", "trial", "employee"},
    "procurement":    {"manager", "accountant", "ca", "production", "trial"},
    "quality":        {"manager", "qc", "production", "trial", "employee"},
    # Marketing has its own role since Dec 2026; sales no longer gets it by default (an admin can
    # still switch it on per person in Users & Permissions).
    "marketing":      {"manager", "marketing", "trial"},
    "hr":             {"manager", "trial"},
    "administration": set(),   # admin only; its own routes carry the exceptions
}


def _module_for_path(path: str) -> Optional[str]:
    p = (path or "").split("?")[0].rstrip("/")
    for prefix, mod in _MODULE_PATHS_SORTED:
        if p == prefix or p.startswith(prefix + "/"):
            return mod
    return None


def _route_has_role_gate(request: Optional[Request]) -> bool:
    """True if the matched route carries its own require_roles dependency.

    FastAPI resolves the route before solving dependencies, so request.scope["route"] is already
    populated by the time get_current_user runs. require_roles tags its checker with
    _required_roles, which is what we look for while walking the dependency tree.

    Returns False if anything is missing or unexpected, which makes the module default MORE
    restrictive rather than less — the safe direction for a permission check.
    """
    try:
        route = request.scope.get("route") if request is not None else None
        dependant = getattr(route, "dependant", None)
        if dependant is None:
            return False
        stack = [dependant]
        while stack:
            d = stack.pop()
            if getattr(getattr(d, "call", None), "_required_roles", None):
                return True
            stack.extend(getattr(d, "dependencies", ()) or ())
    except Exception:
        return False
    return False


def _enforce_module_access(request: Optional[Request], user: Dict[str, Any]) -> None:
    """403 unless this user may reach the module this path belongs to.

    The three states Users & Permissions offers, enforced here:
      OFF     (key present, not True)  -> refused outright
      ON      (key present, True)      -> permitted; require_roles then force-allows too
      DEFAULT (key absent)             -> permitted only if the role is in MODULE_DEFAULT_ROLES

    DEFAULT used to mean "defer to the route's own role check", which was no check at all on the
    98 module GET routes that are login-only — so a salesperson could read the P&L by typing the
    URL even though the menu hid it. DEFAULT now means what the sidebar always implied.

    Paths that belong to no module (shared masters) never reach either branch.
    """
    if request is None or user.get("role") == "admin":
        return
    mod = _module_for_path(request.url.path)
    if mod is None:
        return
    overrides = user.get("module_access") or {}
    if mod in overrides:
        if overrides[mod] is not True:
            raise HTTPException(
                403,
                f"Your account does not have access to the {mod} module. "
                "Ask an admin to enable it in Users & Permissions.",
            )
        return
    # A route carrying its own require_roles is already gated, and that list is the authority on
    # who may call it — the module table must never contradict it. Manager restoring from the
    # recycle bin and sales syncing IndiaMART are both administration routes whose own role list
    # permits them; refusing those here would break working features. So the module default only
    # covers the gap: routes with no role check of their own.
    if _route_has_role_gate(request):
        return
    if user.get("role") not in MODULE_DEFAULT_ROLES.get(mod, set()):
        raise HTTPException(
            403,
            f"Your role does not have access to the {mod} module. "
            "An admin can switch it on for you in Users & Permissions.",
        )


# Modules an explicit ON may grant, overriding the caller's role. Users & Permissions documents
# the three states as "Default = follows their role's normal access · On = force allow · Off =
# force block", so an ON has to actually grant something or the label is a lie.
#
# "administration" is deliberately NOT grantable. That module covers /users, /admin (reset-data,
# seed), /audit-logs, /recycle-bin, /webhooks and /integrations — switching it on for a
# non-admin would hand out user creation and password resets, i.e. make the toggle a quiet route
# to full admin. Administration stays role-only; to give someone that, change their role.
GRANTABLE_MODULES = {
    "sales", "accounts", "production", "procurement", "quality", "marketing", "hr",
}


def _module_force_allowed(request: Optional[Request], user: Dict[str, Any]) -> bool:
    """True if this user has an explicit ON for the module this path belongs to.

    Only an explicit True grants. A missing key is "no override" and an explicit False is a
    block, both of which leave the role checks in charge.
    """
    if request is None:
        return False
    overrides = user.get("module_access") or {}
    if not overrides:
        return False
    mod = _module_for_path(request.url.path)
    if mod is None or mod not in GRANTABLE_MODULES:
        return False
    return overrides.get(mod) is True


async def get_current_user(
    request: Request,
    creds: Optional[HTTPAuthorizationCredentials] = Depends(security),
) -> Dict[str, Any]:
    if not creds:
        raise HTTPException(401, "Not authenticated")
    try:
        payload = jwt.decode(creds.credentials, JWT_SECRET, algorithms=["HS256"])
    except Exception:
        raise HTTPException(401, "Invalid token")
    user = await db.users.find_one({"id": payload["sub"]}, {"_id": 0, "password": 0, "totp_secret": 0})
    if not user:
        raise HTTPException(401, "User not found")
    # enforce trial expiry
    exp = user.get("trial_expires_at")
    if exp:
        try:
            exp_dt = datetime.fromisoformat(exp.replace("Z", "+00:00"))
            if datetime.now(timezone.utc) > exp_dt:
                raise HTTPException(403, "Trial expired. Please contact admin@denplex.co to extend your access.")
        except HTTPException:
            raise
        except Exception:
            pass
    _enforce_module_access(request, user)
    return user

async def require_can_edit(request: Request, user=Depends(get_current_user)) -> Dict[str, Any]:
    # Trial users cannot DELETE/PUT/PATCH on most endpoints
    if user.get("role") == "trial" and request.method in ("DELETE", "PUT", "PATCH"):
        raise HTTPException(403, "Trial accounts have view + create access only. Editing and deleting are disabled during the 1-month trial.")
    return user

# ---------------------------------------------------------------------------
# Rate limiting
# ---------------------------------------------------------------------------
# Mongo-backed rather than in-process, deliberately: Railway restarts on every deploy and an
# in-memory counter would reset with it, handing an attacker a clean slate each time. A capped
# document per key with a TTL index is enough here — this is brute-force protection for a
# single-tenant ERP, not a distributed quota system.
#
# Fails OPEN. If Mongo is unreachable the limiter cannot be the thing that stops people logging
# in to their own ERP; the risk of a lockout from an infrastructure blip is worse than the risk
# of an unthrottled window during one.
RATE_LIMITS = {
    "login":           (8,  300),    # 8 attempts / 5 min — a person who forgot their password
    "forgot_password": (5,  900),    # 5 / 15 min — each one sends a real email
    "reset_password":  (10, 900),
    "otp_request":     (5,  900),    # each sends a real WhatsApp message
    "otp_verify":      (10, 900),
    "login_email":     (15, 900),    # FAILED logins per account — looser than the IP bucket
                                     # so locking someone out on purpose costs more effort
    "portal_track":    (30, 300),    # public, unauthenticated — stops code enumeration
}


TRUSTED_PROXY_HOPS = int(os.environ.get("TRUSTED_PROXY_HOPS", "1"))


def _client_ip(request: Request) -> str:
    """The caller's IP, taken from the RIGHT of X-Forwarded-For.

    The earlier version read the LEFTMOST entry, which is attacker-controlled and made the
    IP-based limits useless: send `X-Forwarded-For: 1.2.3.4` and every request lands in a fresh
    bucket. Each proxy APPENDS the address it received the connection from, so the trustworthy
    entries are at the right-hand end — the leftmost is whatever the client chose to claim.

    TRUSTED_PROXY_HOPS is how many proxies sit in front of this app (Railway's edge = 1). With
    one hop the last entry is the real client. If a CDN is ever put in front, raise it to 2, or
    the limiter will bucket every caller together under the CDN's address — over-restrictive
    rather than bypassable, which is the safer way to be wrong.

    To confirm what Railway actually sends, log `request.headers.get("x-forwarded-for")` on any
    route and compare it against your own public IP.
    """
    parts = [p.strip() for p in (request.headers.get("x-forwarded-for") or "").split(",") if p.strip()]
    if parts:
        idx = max(len(parts) - TRUSTED_PROXY_HOPS, 0)
        return parts[idx]
    return request.client.host if request.client else "unknown"


async def enforce_rate_limit(bucket: str, ident: str, increment: bool = True) -> None:
    """Raise 429 when `ident` has exceeded the bucket's allowance. Call before doing the work.

    `increment=False` checks the counter without adding to it, so a caller can decide afterwards
    whether the attempt deserves a strike — used by login, which counts only failed attempts
    against an email address.
    """
    limit, window = RATE_LIMITS.get(bucket, (20, 300))
    key = f"{bucket}:{ident}"
    now = datetime.now(timezone.utc)
    try:
        if increment:
            doc = await db.rate_limits.find_one_and_update(
                {"_id": key},
                {"$inc": {"n": 1}, "$setOnInsert": {"start": now, "expires_at": now + timedelta(seconds=window)}},
                upsert=True, return_document=True,
            )
        else:
            doc = await db.rate_limits.find_one({"_id": key}) or {}

        start = doc.get("start")
        if start and start.tzinfo is None:
            start = start.replace(tzinfo=timezone.utc)
        # Window elapsed: reset rather than wait for the TTL sweep, which only runs once a minute.
        if start and (now - start).total_seconds() > window:
            if increment:
                await db.rate_limits.update_one(
                    {"_id": key},
                    {"$set": {"n": 1, "start": now, "expires_at": now + timedelta(seconds=window)}})
            return
    except Exception as e:
        # The WHOLE body is guarded, not just the first call: a Mongo error on the window-reset
        # write would otherwise surface as a 500 and lock people out — the opposite of the
        # fail-open behaviour this is supposed to have.
        logging.warning("rate limit check failed for %s, allowing: %s", key, e)
        return

    if doc.get("n", 0) > limit:
        retry = window - int((now - start).total_seconds()) if start else window
        raise HTTPException(429, f"Too many attempts. Try again in {max(retry, 1)} seconds.")


async def bump_rate_limit(bucket: str, ident: str) -> None:
    """Add one strike without checking. For counting failures after the fact."""
    limit, window = RATE_LIMITS.get(bucket, (20, 300))
    now = datetime.now(timezone.utc)
    try:
        await db.rate_limits.update_one(
            {"_id": f"{bucket}:{ident}"},
            {"$inc": {"n": 1},
             "$setOnInsert": {"start": now, "expires_at": now + timedelta(seconds=window)}},
            upsert=True)
    except Exception as e:
        logging.warning("rate limit bump failed for %s:%s: %s", bucket, ident, e)


async def clear_rate_limit(bucket: str, ident: str) -> None:
    """Drop the counter after a SUCCESSFUL attempt, so a legitimate user who mistyped twice and
    then got in isn't still carrying strikes against them."""
    try:
        await db.rate_limits.delete_one({"_id": f"{bucket}:{ident}"})
    except Exception:
        pass


def require_roles(*allowed: str):
    async def checker(request: Request, user: Dict[str, Any] = Depends(get_current_user)):
        if user["role"] == "admin" or user["role"] in allowed:
            return user
        # An admin can hand a single module to someone whose role would not normally get it,
        # via the ON state in Users & Permissions. An OFF has already been refused inside
        # get_current_user, so reaching here means the toggle is either absent or ON.
        #
        # A module toggle never unlocks a route that was admin-only to begin with. Without this,
        # switching HR on would also hand over DELETE /employees/{eid}, which is deliberately
        # stricter than the rest of its module. An ON grants the module, not admin powers.
        if tuple(allowed) != ("admin",) and _module_force_allowed(request, user):
            return user
        raise HTTPException(403, "Insufficient permissions")
    # Tag so _route_has_role_gate can tell a role-gated route from a login-only one.
    checker._required_roles = allowed
    return checker

async def next_seq(name: str) -> int:
    doc = await db.counters.find_one_and_update(
        {"_id": name},
        {"$inc": {"seq": 1}},
        upsert=True,
        return_document=True,
    )
    return doc["seq"] if doc else 1

async def gen_code(prefix: str, name: str) -> str:
    n = await next_seq(name)
    year = datetime.now(timezone.utc).strftime("%y")
    # Use the saved Document-Masters prefix for this doc type when configured (e.g. "2627/" -> "2627/0001")
    try:
        doc = await db.settings.find_one({"_id": "masters_prefixes"}, {"_id": 0})
        pref = ((doc or {}).get("value") or {}).get(name)
        if pref:
            return f"{pref}{n:04d}"
    except Exception:
        pass
    return f"{prefix}-{year}-{n:04d}"

# ---------------- Models ----------------
class RegisterIn(BaseModel):
    name: str
    email: EmailStr
    password: str
    role: Literal["admin", "manager", "production", "qc", "accountant", "ca", "sales", "marketing", "design", "employee", "trial"] = "employee"
    unit: Optional[str] = "Unit 1"

class TrialRequestIn(BaseModel):
    name: str
    company: str
    phone: str
    email: EmailStr
    gstin: Optional[str] = ""
    business_type: Optional[str] = ""
    purpose: Optional[str] = ""

class TrialApproveIn(BaseModel):
    note: Optional[str] = ""

class LoginIn(BaseModel):
    email: EmailStr
    password: str
    totp_code: Optional[str] = ""

class ProfileUpdateIn(BaseModel):
    """Self-service profile fields any logged-in user may edit about themselves.
    Phone is what enables the mobile-OTP forgot-password flow for that account."""
    name: Optional[str] = None
    phone: Optional[str] = None

class ForgotPasswordIn(BaseModel):
    email: EmailStr

class ResetPasswordIn(BaseModel):
    token: str
    new_password: str

class OtpRequestIn(BaseModel):
    phone: str

class OtpVerifyIn(BaseModel):
    phone: str
    otp: str
    new_password: str

class Customer(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=new_id)
    code: Optional[str] = None
    name: str
    contact_person: Optional[str] = ""
    phone: Optional[str] = ""
    email: Optional[str] = ""
    gstin: Optional[str] = ""
    address: Optional[str] = ""
    customer_type: Literal["repeat", "one_time"] = "one_time"
    orders_count: int = 0
    created_at: str = Field(default_factory=now_iso)

class Lead(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=new_id)
    name: str
    company: Optional[str] = ""
    phone: Optional[str] = ""
    email: Optional[str] = ""
    source: Optional[str] = "manual"  # manual, b2b, website
    requirement: Optional[str] = ""
    status: Literal["new", "contacted", "qualified", "converted", "lost"] = "new"
    notes: Optional[str] = ""
    # Filled for enquiries pulled from IndiaMART / TradeIndia (marketplace_leads.py); editable too.
    product: Optional[str] = None
    quantity: Optional[str] = None
    city: Optional[str] = None
    state: Optional[str] = None
    created_at: str = Field(default_factory=now_iso)

class Supplier(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=new_id)
    name: str
    contact_person: Optional[str] = ""
    phone: Optional[str] = ""
    email: Optional[str] = ""
    gstin: Optional[str] = ""
    address: Optional[str] = ""
    contract_expiry: Optional[str] = ""  # Vendor & Supplier Management (Procurement tab) — contract renewal date
    created_at: str = Field(default_factory=now_iso)

class PartRevision(BaseModel):
    """A single revision entry in a Part's history."""
    revision: str                              # Internal revision (e.g. "Rev A", "01", "B2")
    customer_revision: Optional[str] = ""      # Customer's revision label for the same change (e.g. "ECN 1234 / Rev D")
    customer_change_ref: Optional[str] = ""    # Customer's ECN/PCO/change document reference
    effective_date: str = Field(default_factory=now_iso)
    change_reason: Optional[str] = ""          # Why this rev was made (customer change, internal optimization, etc.)
    drawing_pdf_b64: Optional[str] = ""        # Snapshot of drawing at this rev (base64)
    step_file_b64: Optional[str] = ""          # Snapshot of STEP at this rev (base64)
    drawing_filename: Optional[str] = ""       # Original filename for reference
    step_filename: Optional[str] = ""
    created_by: Optional[str] = ""
    notes: Optional[str] = ""

class PartMaster(BaseModel):
    """Central part identity. Every WO, BOM, inventory entry references a Part.
    The single source of truth for what each component IS."""
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=new_id)
    part_number: str                                       # Internal Denplex part number — primary identifier
    customer_part_number: Optional[str] = ""               # Customer's part number for cross-reference
    name: str                                              # Descriptive name
    description: Optional[str] = ""
    customer_id: Optional[str] = ""
    customer_name: Optional[str] = ""
    # Engineering specs
    material: Optional[str] = ""                           # e.g. "EN31", "SS316", "AISI 4140"
    material_grade: Optional[str] = ""                     # e.g. "Hardened", "Forged", "Annealed"
    process: List[str] = []                                # ["Turning", "Milling", "Grinding", "Heat Treatment"]
    cycle_time_minutes: float = 0                          # Standard cycle time per piece
    weight_kg: float = 0                                   # Finished piece weight
    raw_material_size: Optional[str] = ""                  # e.g. "Ø50 x 200mm bar", "Plate 100x100x10"
    raw_material_qty_per_part: float = 0                   # For material planning (e.g. 0.5 kg / part)
    # Inspection & tooling
    inspection_plan: Optional[str] = ""                    # Critical dimensions, gauges, tolerances
    critical_dimensions: List[Dict[str, str]] = []         # [{dim: "Ø25 ±0.01", gauge: "Snap gauge G1"}]
    tools_required: List[str] = []                         # Tools/fixtures/inserts needed
    # Revisions
    current_revision: Optional[str] = ""                   # e.g. "Rev B"
    revisions: List[PartRevision] = []                     # Full history
    # Current revision files (also stored in latest revision but mirrored here for fast access)
    drawing_pdf_b64: Optional[str] = ""
    step_file_b64: Optional[str] = ""
    drawing_filename: Optional[str] = ""
    step_filename: Optional[str] = ""
    # Sourcing — how the part is produced
    sourcing: Literal["manufactured", "bought_out", "ready_made"] = "manufactured"
    # Status
    is_active: bool = True
    notes: Optional[str] = ""
    created_at: str = Field(default_factory=now_iso)

class InventoryItem(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=new_id)
    sku: str
    name: str
    category: Optional[str] = "raw"  # raw, wip, finished, tool, consumable
    uom: str = "pcs"                 # base unit
    secondary_unit: Optional[str] = ""        # optional alternate unit (e.g. Box)
    conversion_factor: float = 0              # 1 secondary unit = conversion_factor base units
    qty_on_hand: float = 0
    qty_in_process: float = 0
    qty_by_location: dict = Field(default_factory=dict)   # {"Vatva": 12, "Santej": 3} — per-location on-hand
    reorder_level: float = 0
    unit_cost: float = 0
    sale_price: float = 0             # default selling rate — line items can pull from this instead of manual entry
    purchase_price: float = 0         # default buying rate
    hsn: Optional[str] = ""
    gst_rate: float = 18.0
    location: Optional[str] = ""
    created_at: str = Field(default_factory=now_iso)

class StockMovement(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=new_id)
    item_id: str
    item_sku: str
    item_name: str
    type: Literal["in", "out", "adjust", "in_process", "transfer"]
    qty: float
    location: Optional[str] = ""          # which location this movement affects
    to_location: Optional[str] = ""       # for transfers: destination
    ref: Optional[str] = ""
    notes: Optional[str] = ""
    by_user: Optional[str] = ""
    created_at: str = Field(default_factory=now_iso)

class StockTransfer(BaseModel):
    model_config = ConfigDict(extra="ignore")
    item_id: str
    from_location: str
    to_location: str
    qty: float
    notes: Optional[str] = ""

DEFAULT_LOCATIONS = ["Vatva", "Santej"]

# ---------------------------------------------------------------------------
# Standard Parts Library — reusable catalog of common bought-out components
# (fasteners, pneumatics, bearings, standard hardware) so they don't have to
# be re-typed for every BOM / inventory entry. Seeded once on first read.
# ---------------------------------------------------------------------------
PART_LIB_CATEGORIES = ["Fastener", "Pneumatic", "Bearing", "Standard", "Electrical", "Other"]

class PartLibraryItem(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=new_id)
    category: str = "Standard"          # one of PART_LIB_CATEGORIES
    name: str                            # e.g. "Socket Head Cap Screw M6x20"
    standard: Optional[str] = ""         # e.g. "ISO 4762", "DIN 625"
    size: Optional[str] = ""             # e.g. "M6x20", "6205", "1/4\" BSP"
    material: Optional[str] = ""         # e.g. "SS304", "Grade 12.9", "Brass"
    uom: str = "Nos"
    hsn: Optional[str] = ""
    gst_rate: float = 18.0
    unit_cost: float = 0
    notes: Optional[str] = ""
    seeded: bool = False                 # True for built-in catalog rows
    created_at: str = Field(default_factory=now_iso)

def _seed_part(category, name, standard="", size="", material="", uom="Nos", hsn="", gst_rate=18.0, unit_cost=0):
    return {"id": new_id(), "category": category, "name": name, "standard": standard, "size": size,
            "material": material, "uom": uom, "hsn": hsn, "gst_rate": gst_rate, "unit_cost": unit_cost,
            "notes": "", "seeded": True, "created_at": now_iso()}

STANDARD_PARTS_SEED = [
    # Fasteners (HSN 7318 typical)
    _seed_part("Fastener", "Socket Head Cap Screw M5x16", "ISO 4762", "M5x16", "Grade 12.9", hsn="7318", unit_cost=3),
    _seed_part("Fastener", "Socket Head Cap Screw M6x20", "ISO 4762", "M6x20", "Grade 12.9", hsn="7318", unit_cost=4),
    _seed_part("Fastener", "Socket Head Cap Screw M8x25", "ISO 4762", "M8x25", "Grade 12.9", hsn="7318", unit_cost=6),
    _seed_part("Fastener", "Socket Head Cap Screw M10x30", "ISO 4762", "M10x30", "Grade 12.9", hsn="7318", unit_cost=9),
    _seed_part("Fastener", "Hex Bolt M8x40", "ISO 4014", "M8x40", "Grade 8.8", hsn="7318", unit_cost=5),
    _seed_part("Fastener", "Hex Bolt M10x50", "ISO 4014", "M10x50", "Grade 8.8", hsn="7318", unit_cost=8),
    _seed_part("Fastener", "Hex Nut M8", "ISO 4032", "M8", "Grade 8", hsn="7318", unit_cost=2),
    _seed_part("Fastener", "Hex Nut M10", "ISO 4032", "M10", "Grade 8", hsn="7318", unit_cost=3),
    _seed_part("Fastener", "Plain Washer M8", "ISO 7089", "M8", "SS304", hsn="7318", unit_cost=1),
    _seed_part("Fastener", "Spring Washer M8", "IS 3063", "M8", "Spring Steel", hsn="7318", unit_cost=1),
    _seed_part("Fastener", "Dowel Pin Ø6x20", "ISO 2338", "Ø6x20", "Hardened Steel", hsn="7318", unit_cost=7),
    _seed_part("Fastener", "Dowel Pin Ø8x25", "ISO 2338", "Ø8x25", "Hardened Steel", hsn="7318", unit_cost=9),
    _seed_part("Fastener", "Grub Screw M6x10", "ISO 4029", "M6x10", "Grade 45H", hsn="7318", unit_cost=3),
    # Pneumatics (HSN 8412 / 8481 typical)
    _seed_part("Pneumatic", "Pneumatic Cylinder Ø32x100 (DA)", "ISO 15552", "Ø32x100", "Aluminium", uom="Nos", hsn="8412", unit_cost=1200),
    _seed_part("Pneumatic", "Pneumatic Cylinder Ø40x150 (DA)", "ISO 15552", "Ø40x150", "Aluminium", uom="Nos", hsn="8412", unit_cost=1650),
    _seed_part("Pneumatic", "5/2 Solenoid Valve 1/4\" BSP", "", "1/4\" BSP", "Aluminium", uom="Nos", hsn="8481", unit_cost=900),
    _seed_part("Pneumatic", "One-Touch Fitting 6mm-1/8\"", "", "6mm-1/8\"", "Brass", uom="Nos", hsn="8481", unit_cost=35),
    _seed_part("Pneumatic", "One-Touch Fitting 8mm-1/4\"", "", "8mm-1/4\"", "Brass", uom="Nos", hsn="8481", unit_cost=45),
    _seed_part("Pneumatic", "Polyurethane Tube 6mm OD", "", "6mm OD", "PU", uom="Mtr", hsn="3917", unit_cost=18),
    _seed_part("Pneumatic", "Polyurethane Tube 8mm OD", "", "8mm OD", "PU", uom="Mtr", hsn="3917", unit_cost=24),
    _seed_part("Pneumatic", "Flow Control Valve 1/4\" BSP", "", "1/4\" BSP", "Brass", uom="Nos", hsn="8481", unit_cost=140),
    _seed_part("Pneumatic", "FRL Unit 1/4\"", "", "1/4\"", "Aluminium", uom="Nos", hsn="8421", unit_cost=1400),
    # Bearings (HSN 8482)
    _seed_part("Bearing", "Deep Groove Ball Bearing 6200", "DIN 625", "6200", "Chrome Steel", uom="Nos", hsn="8482", unit_cost=90),
    _seed_part("Bearing", "Deep Groove Ball Bearing 6202", "DIN 625", "6202", "Chrome Steel", uom="Nos", hsn="8482", unit_cost=110),
    _seed_part("Bearing", "Deep Groove Ball Bearing 6205", "DIN 625", "6205", "Chrome Steel", uom="Nos", hsn="8482", unit_cost=160),
    _seed_part("Bearing", "Linear Bearing LM12UU", "", "LM12UU", "Chrome Steel", uom="Nos", hsn="8482", unit_cost=180),
    _seed_part("Bearing", "Thrust Bearing 51105", "DIN 711", "51105", "Chrome Steel", uom="Nos", hsn="8482", unit_cost=210),
    # Standard hardware / locating
    _seed_part("Standard", "Toggle Clamp Horizontal 200kg", "", "GH-201", "Steel", uom="Nos", hsn="8205", unit_cost=320),
    _seed_part("Standard", "Toggle Clamp Vertical 340kg", "", "GH-101", "Steel", uom="Nos", hsn="8205", unit_cost=360),
    _seed_part("Standard", "Locating Pin (Diamond) Ø10", "", "Ø10", "Hardened Steel", uom="Nos", hsn="8466", unit_cost=240),
    _seed_part("Standard", "Locating Pin (Round) Ø10", "", "Ø10", "Hardened Steel", uom="Nos", hsn="8466", unit_cost=220),
    _seed_part("Standard", "Rest Pad Flat Ø16", "", "Ø16", "Hardened Steel", uom="Nos", hsn="8466", unit_cost=150),
    _seed_part("Standard", "Compression Spring Ø10x30", "", "Ø10x30", "Spring Steel", uom="Nos", hsn="7320", unit_cost=12),
    _seed_part("Standard", "Knob / Hand Lever M10", "", "M10", "Thermoplastic", uom="Nos", hsn="3926", unit_cost=85),
    _seed_part("Electrical", "Proximity Sensor M12 PNP NO", "", "M12", "", uom="Nos", hsn="8536", unit_cost=420),
    _seed_part("Electrical", "Limit Switch (Roller Lever)", "", "", "", uom="Nos", hsn="8536", unit_cost=180),
]

class BOMLine(BaseModel):
    # Either reference a legacy inventory item (item_id) OR a Part Master entry (component_part_id).
    # Going forward, component_part_id is preferred. item_id is kept for back-compat.
    item_id: Optional[str] = ""
    item_name: Optional[str] = ""
    component_part_id: Optional[str] = ""      # Reference to PartMaster
    component_part_number: Optional[str] = ""
    component_part_name: Optional[str] = ""
    qty: float
    uom: str = "pcs"
    scrap_factor_pct: float = 0                # Extra material allowance (5% = 5)
    sourcing: Optional[str] = ""               # Mirror of Part's sourcing; helps UI
    notes: Optional[str] = ""

class BOMRevision(BaseModel):
    """A single revision entry in a BOM's history. Snapshots the lines at the time."""
    revision: str                              # e.g. "Rev A", "01", "B"
    effective_date: str = Field(default_factory=now_iso)
    change_reason: Optional[str] = ""
    lines_snapshot: List[Dict[str, Any]] = []  # Frozen copy of BOM lines at this revision
    drawing_pdf_b64: Optional[str] = ""        # Optional assembly drawing for this rev
    drawing_filename: Optional[str] = ""
    customer_revision: Optional[str] = ""      # Customer's matching rev label, if any
    customer_change_ref: Optional[str] = ""
    created_by: Optional[str] = ""
    notes: Optional[str] = ""

class BOM(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=new_id)
    code: Optional[str] = None
    product_name: str
    description: Optional[str] = ""
    design_code: Optional[str] = ""
    solidworks_url: Optional[str] = ""
    parent_part_id: Optional[str] = ""
    parent_part_number: Optional[str] = ""
    revision: Optional[str] = "Rev A"          # Current/active BOM revision label
    revision_history: List[BOMRevision] = []   # Full audit trail
    is_default: bool = True
    bom_type: Literal["assembly", "subassembly", "standard_lib"] = "assembly"
    is_active: bool = True
    drawing_pdf_b64: Optional[str] = ""        # Current assembly drawing
    drawing_filename: Optional[str] = ""
    lines: List[BOMLine] = []
    created_at: str = Field(default_factory=now_iso)

class WorkOrder(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=new_id)
    code: Optional[str] = None
    customer_id: Optional[str] = ""
    customer_name: Optional[str] = ""
    bom_id: Optional[str] = ""
    product: str
    part_number: Optional[str] = ""
    qty: float
    po_ref: Optional[str] = ""
    status: Literal["planned", "in_progress", "qc", "completed", "on_hold", "cancelled"] = "planned"
    priority: Literal["low", "medium", "high"] = "medium"
    start_date: Optional[str] = ""
    due_date: Optional[str] = ""
    notes: Optional[str] = ""
    progress: int = 0
    created_at: str = Field(default_factory=now_iso)

class JobCard(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=new_id)
    code: Optional[str] = None
    work_order_id: str
    work_order_code: Optional[str] = ""
    operation: str
    machine: Optional[str] = ""
    operator: Optional[str] = ""
    qty_planned: float = 0
    qty_done: float = 0
    status: Literal["pending", "in_progress", "done"] = "pending"
    started_at: Optional[str] = ""
    finished_at: Optional[str] = ""
    notes: Optional[str] = ""
    created_at: str = Field(default_factory=now_iso)

class QuoteLine(BaseModel):
    description: str
    qty: float
    rate: float
    gst_rate: float = 18.0
    # Both carried on the customer's own drawings, and both optional because a quotation
    # typed by hand has neither. They are what lets a quotation line be matched back to an
    # invoice line, which is how quote-to-order conversion gets measured at all.
    part_no: Optional[str] = ""
    item_code: Optional[str] = ""
    # A scope line that is genuinely zero-value — "part of the assembly of item 11368344".
    # Distinct from a line priced at 0 by mistake, so it must not be inferred from rate==0.
    priced: bool = True

class ExtraCharge(BaseModel):
    """Document-level additional charge — Freight, Packing & Forwarding, Insurance, Adjustment.

    Either a flat amount or a percentage of the line subtotal, and optionally taxable.

    `pct` and `gst_rate` both default to 0, which reproduces the original behaviour exactly: a
    lump sum added after tax. Every charge already stored has neither field, so no existing
    document's total can move.

    On GST: freight or P&F billed along with a taxable supply is part of the value of that
    supply (a composite supply) and carries the SAME rate as the principal goods — it is not a
    separate exempt line. So gst_rate is normally set to the highest line rate on the document.
    It stays an explicit field rather than being inferred here, because zero-rated and exempt
    supplies exist and silently taxing them would be worse than asking.
    """
    name: str
    amount: float = 0      # flat amount; also where a pct-derived amount is stored back
    pct: float = 0         # if > 0, amount is computed as this % of the line subtotal
    gst_rate: float = 0    # 0 = non-taxable (legacy behaviour)

class Quotation(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=new_id)
    code: Optional[str] = None
    customer_id: str
    customer_name: str
    date: str = Field(default_factory=now_iso)
    valid_until: Optional[str] = ""
    lines: List[QuoteLine] = []
    extra_charges: List[ExtraCharge] = []
    charges_total: float = 0
    charges_gst: float = 0            # GST on freight/P&F; already folded into the tax total
    subtotal: float = 0
    gst_total: float = 0
    total: float = 0
    status: Literal["draft", "sent", "accepted", "rejected"] = "draft"
    notes: Optional[str] = ""
    created_at: str = Field(default_factory=now_iso)

    # ---- Drive-imported quotations -------------------------------------------------
    # source "drive" marks a record the sync owns: re-running the sync may update it,
    # and nothing else should. "" (the default) is a quotation created in the ERP, which
    # the sync never touches. Same discipline as the bank-reconcile entry tagging.
    source: Optional[str] = ""
    drive_file_id: Optional[str] = ""        # the .docx that was parsed
    drive_pdf_id: Optional[str] = ""         # the .pdf the customer actually received
    drive_view_url: Optional[str] = ""
    drive_file_name: Optional[str] = ""
    drive_modified: Optional[str] = ""       # used to skip unchanged files on re-sync
    contact_person: Optional[str] = ""
    scope: Optional[str] = ""                # "Line Brazing Fixtures"

    # What the DOCUMENT claims, kept beside what the lines actually add up to. Storing
    # both is the point: a quotation whose footer disagrees with its own table is a real
    # business fact, and overwriting it with the computed figure would destroy the
    # evidence. `total` above stays the document's own grand total, because that is the
    # number the customer holds and will raise a PO against.
    stated_subtotal: Optional[float] = None
    stated_count: Optional[float] = None
    computed_subtotal: Optional[float] = None
    computed_count: Optional[float] = None
    import_warnings: List[str] = []

class POLine(BaseModel):
    description: str
    item_code: Optional[str] = ""
    hsn: Optional[str] = ""
    qty: float
    unit: Optional[str] = "Nos"
    rate: float
    discount_pct: float = 0.0
    discount_amount: float = 0.0
    gst_rate: float = 18.0

class PurchaseOrder(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=new_id)
    code: Optional[str] = None
    supplier_id: str = ""
    supplier_name: str = ""
    supplier_gstin: Optional[str] = ""
    date: str = Field(default_factory=now_iso)
    delivery_date: Optional[str] = ""
    reference: Optional[str] = ""
    place_of_supply: Optional[str] = ""
    is_interstate: bool = False
    terms_text: Optional[str] = ""
    round_off: float = 0
    lines: List[POLine] = []
    extra_charges: List[ExtraCharge] = []
    charges_total: float = 0
    charges_gst: float = 0            # GST on freight/P&F; already folded into the tax total
    subtotal: float = 0
    gst_total: float = 0
    total: float = 0
    status: Literal["draft", "sent", "received", "cancelled"] = "draft"
    notes: Optional[str] = ""
    created_at: str = Field(default_factory=now_iso)
    # WhatsApp/AI-drafted PO provenance (blank for normal manually-created POs)
    source: Optional[str] = ""
    whatsapp_message_id: Optional[str] = ""
    whatsapp_raw_text: Optional[str] = ""
    ai_confidence: Optional[str] = ""

class SaleOrder(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=new_id)
    code: Optional[str] = None
    customer_id: str
    customer_name: str
    customer_gstin: Optional[str] = ""
    date: str = Field(default_factory=now_iso)
    due_date: Optional[str] = ""
    delivery_date: Optional[str] = ""
    po_number: Optional[str] = ""
    reference: Optional[str] = ""
    place_of_supply: Optional[str] = ""
    is_interstate: bool = False
    terms_text: Optional[str] = ""
    round_off: float = 0
    lines: List[POLine] = []
    extra_charges: List[ExtraCharge] = []
    charges_total: float = 0
    charges_gst: float = 0            # GST on freight/P&F; already folded into the tax total
    subtotal: float = 0
    cgst: float = 0
    sgst: float = 0
    igst: float = 0
    gst_total: float = 0
    total: float = 0
    status: Literal["draft", "sent", "confirmed", "cancelled"] = "draft"
    notes: Optional[str] = ""
    created_at: str = Field(default_factory=now_iso)

class VendorBill(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=new_id)
    code: Optional[str] = None              # supplier's bill number (editable; else auto)
    supplier_id: str
    supplier_name: str
    supplier_gstin: Optional[str] = ""
    date: str = Field(default_factory=now_iso)
    due_date: Optional[str] = ""
    reference: Optional[str] = ""
    po_id: Optional[str] = ""  # real link to PurchaseOrder.id (Goods Receipt / GRIR 3-way matching) — `reference` above stays free-text for manual PO No. entry
    place_of_supply: Optional[str] = ""
    is_interstate: bool = False
    terms_text: Optional[str] = ""
    round_off: float = 0
    tds: float = 0
    tds_rate: float = 0
    tds_section: Optional[str] = ""
    tcs: float = 0
    tcs_rate: float = 0
    extra_charges: List[ExtraCharge] = []
    charges_total: float = 0
    charges_gst: float = 0            # GST on freight/P&F; already folded into cgst/sgst/igst
    lines: List[POLine] = []
    subtotal: float = 0
    cgst: float = 0
    sgst: float = 0
    igst: float = 0
    gst_total: float = 0
    total: float = 0
    status: Literal["unpaid", "paid", "partial", "overdue"] = "unpaid"
    notes: Optional[str] = ""
    created_at: str = Field(default_factory=now_iso)

class GoodsReceiptLine(BaseModel):
    line_no: int                          # index into the source PO's `lines` array at receipt time
    description: str
    item_code: Optional[str] = ""
    hsn: Optional[str] = ""
    unit: Optional[str] = "Nos"
    ordered_qty: float = 0
    rate: float = 0
    received_qty: float = 0
    quality_status: Literal["accepted", "rejected", "partial"] = "accepted"
    remarks: Optional[str] = ""

class GoodsReceipt(BaseModel):
    """GRN — a single delivery event logged against a Purchase Order. A PO can have multiple GRNs
    (partial deliveries); GRIR matching sums received value across all of a PO's GRNs and compares
    it against billed value from any VendorBill linked via po_id."""
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=new_id)
    code: Optional[str] = None
    po_id: str
    po_code: Optional[str] = ""
    supplier_id: Optional[str] = ""
    supplier_name: Optional[str] = ""
    date: str = Field(default_factory=now_iso)
    lines: List[GoodsReceiptLine] = []
    notes: Optional[str] = ""
    created_at: str = Field(default_factory=now_iso)

class InvoiceLine(BaseModel):
    description: str
    item_code: Optional[str] = ""        # SKU / part number, shown as "Item Code" col
    hsn: Optional[str] = ""
    qty: float
    unit: Optional[str] = "Nos"          # Mtr, Kg, Nos, etc.
    rate: float
    discount_pct: float = 0.0
    discount_amount: float = 0.0
    gst_rate: float = 18.0

class JobWorkOutLine(BaseModel):
    """One part sent out for an operation, and how much of it has come back.

    Quantities are tracked three ways because a job worker rarely returns exactly what was sent:
    some comes back good, some scrapped, some still sitting with them. Outstanding is derived
    (sent - returned - rejected) rather than stored, so it cannot drift out of step."""
    description: str
    item_code: Optional[str] = ""
    hsn: Optional[str] = ""
    process: Optional[str] = ""          # grinding, zinc plating, heat treatment, wire-cut...
    qty_sent: float
    unit: Optional[str] = "Nos"
    rate: float = 0                      # agreed job-work charge per unit; 0 = rate not settled yet
    material_value: float = 0            # declared value of OUR material, per unit — see class note
    qty_returned: float = 0
    qty_rejected: float = 0
    remarks: Optional[str] = ""


class JobWorkOut(BaseModel):
    """Job Work Out challan — our material physically leaving the shop for an outside operation.

    This is NOT a purchase. Under GST (Rule 55 / ITC-04) material sent for job work travels on a
    delivery challan, not an invoice: no tax is charged on the material because it stays ours
    throughout. `material_value` on each line is a DECLARED value for transit and reconciliation
    only — it must never be posted as a sale or a purchase. The job worker invoices us separately
    for their labour, and that bill is an ordinary Vendor Bill.

    The job worker is a SUPPLIER here (Neel's decision, 2026-10-12): Jyoti, Venus and the rest are
    people Denplex pays, and keeping them in one party list avoids a second place to maintain the
    same vendor. Note the existing Job Work Out PDF route originally resolved the party from
    customers — that is fixed alongside this model.

    The point of the document is the outstanding figure: what is sitting at whose place right now.
    """
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=new_id)
    code: Optional[str] = None
    date: str = Field(default_factory=now_iso)
    supplier_id: Optional[str] = ""
    supplier_name: Optional[str] = ""
    process: Optional[str] = ""              # document-level operation when every line shares one
    expected_return_date: Optional[str] = ""
    lines: List[JobWorkOutLine] = []
    status: Literal["draft", "sent", "partially_returned", "returned", "closed", "cancelled"] = "draft"
    # Set on anything the WhatsApp capture drafted, so an AI-parsed challan is visibly different
    # from one a person typed — same convention as the WhatsApp purchase orders.
    needs_review: bool = False
    source: Optional[str] = ""               # "whatsapp" | "" (manual)
    ai_confidence: Optional[str] = ""
    reference: Optional[str] = ""            # their DC no., our work order, etc.
    notes: Optional[str] = ""
    terms_text: Optional[str] = ""
    # Computed on write by _job_work_totals — stored so lists and dashboards don't recompute.
    labour_total: float = 0
    material_value_total: float = 0
    qty_sent_total: float = 0
    qty_outstanding_total: float = 0
    created_at: str = Field(default_factory=now_iso)


class Invoice(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=new_id)
    code: Optional[str] = None
    customer_id: str
    customer_name: str
    customer_gstin: Optional[str] = ""
    place_of_supply: Optional[str] = ""
    is_interstate: bool = False
    date: str = Field(default_factory=now_iso)
    due_date: Optional[str] = ""
    # Optional Ship To override (when shipping address ≠ billing address)
    ship_to_name: Optional[str] = ""
    ship_to_address: Optional[str] = ""
    ship_to_gstin: Optional[str] = ""
    # Optional Bill From / Ship From overrides (defaults derived from company settings)
    bill_from_name: Optional[str] = ""
    bill_from_address: Optional[str] = ""
    ship_from_name: Optional[str] = ""        # e.g. "Unit - 1"
    ship_from_address: Optional[str] = ""
    # Optional PO meta fields
    po_number: Optional[str] = ""
    po_date: Optional[str] = ""
    purchaser_name: Optional[str] = ""
    purchaser_phone: Optional[str] = ""
    payment_mode: Optional[str] = ""
    eway_bill_no: Optional[str] = ""
    eway_generated_at: Optional[str] = ""      # date the e-way bill was generated
    eway_distance_km: float = 0
    eway_over_dimensional: bool = False
    eway_valid_until: Optional[str] = ""        # auto-computed: generated + days (1 day / 200km, ODC 1/20)
    eway_details: dict = Field(default_factory=dict)   # full NIC form payload (dispatch/ship/transport/Part-B/value)
    # ---- e-Invoice (IRP / IRN) ----
    irn: Optional[str] = ""                     # Invoice Reference Number from the IRP
    ack_no: Optional[str] = ""                  # acknowledgement number
    ack_date: Optional[str] = ""                # acknowledgement date
    signed_qr: Optional[str] = ""               # signed QR payload (rendered as QR on the PDF)
    einvoice_status: Optional[str] = ""         # ""/"generated"/"cancelled"
    einvoice_details: dict = Field(default_factory=dict)
    invoice_type: Literal["gst", "non_gst", "export"] = "gst"
    payment_terms: Optional[str] = ""       # e.g. "Net 30"
    godown: Optional[str] = ""              # dispatch location (Vatva / Santej)
    custom_fields: dict = Field(default_factory=dict)   # configurable doc fields (Transport Name, Vehicle No, etc.)
    terms_text: Optional[str] = ""         # Terms & Conditions body
    round_off: float = 0
    tds: float = 0                         # TDS amount deducted (reduces total)
    tds_rate: float = 0
    tds_section: Optional[str] = ""
    tcs: float = 0                         # TCS amount collected (adds to total)
    tcs_rate: float = 0
    extra_charges: List[ExtraCharge] = []
    charges_total: float = 0
    charges_gst: float = 0            # GST on freight/P&F; already folded into cgst/sgst/igst
    lines: List[InvoiceLine] = []
    subtotal: float = 0
    cgst: float = 0
    sgst: float = 0
    igst: float = 0
    total: float = 0
    status: Literal["draft", "sent", "paid", "overdue"] = "draft"
    notes: Optional[str] = ""
    created_at: str = Field(default_factory=now_iso)

# ---------------- Payment In / Out + Expenses (Money flow Phase A) ----------------
class ProformaInvoice(BaseModel):
    """Formal pre-invoice with terms — distinct from informal Estimate/Quotation.
    Convertible into a Sale Invoice once accepted."""
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=new_id)
    code: Optional[str] = None
    customer_id: str
    customer_name: str
    customer_gstin: Optional[str] = ""
    place_of_supply: Optional[str] = ""
    is_interstate: bool = False
    date: str = Field(default_factory=now_iso)
    valid_until: Optional[str] = ""
    ship_to_name: Optional[str] = ""
    ship_to_address: Optional[str] = ""
    ship_to_gstin: Optional[str] = ""
    po_number: Optional[str] = ""
    po_date: Optional[str] = ""
    purchaser_name: Optional[str] = ""
    purchaser_phone: Optional[str] = ""
    payment_mode: Optional[str] = ""
    lines: List[InvoiceLine] = []
    extra_charges: List[ExtraCharge] = []
    charges_total: float = 0
    charges_gst: float = 0            # GST on freight/P&F; already folded into the tax total
    subtotal: float = 0
    cgst: float = 0
    sgst: float = 0
    igst: float = 0
    total: float = 0
    status: Literal["draft", "sent", "accepted", "rejected", "converted"] = "draft"
    converted_invoice_id: Optional[str] = ""
    notes: Optional[str] = ""
    created_at: str = Field(default_factory=now_iso)

class ReturnLine(BaseModel):
    description: str
    item_code: Optional[str] = ""
    hsn: Optional[str] = ""
    qty: float
    unit: Optional[str] = "Nos"
    rate: float
    gst_rate: float = 18.0
    reason: Optional[str] = ""

class SaleReturn(BaseModel):
    """Inventory + accounting reversal for sold goods returned by customer.
    Creates a Credit Note + optionally restores inventory."""
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=new_id)
    code: Optional[str] = None
    customer_id: str
    customer_name: str
    customer_gstin: Optional[str] = ""
    original_invoice_id: Optional[str] = ""
    original_invoice_code: Optional[str] = ""
    date: str = Field(default_factory=now_iso)
    lines: List[ReturnLine] = []
    subtotal: float = 0
    cgst: float = 0
    sgst: float = 0
    igst: float = 0
    total: float = 0
    restore_inventory: bool = True
    credit_note_id: Optional[str] = ""
    reason: Optional[str] = ""
    status: Literal["draft", "issued", "settled"] = "draft"
    notes: Optional[str] = ""
    created_at: str = Field(default_factory=now_iso)

class PurchaseReturn(BaseModel):
    """Reversal for goods returned to supplier. Creates a Debit Note + reduces inventory."""
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=new_id)
    code: Optional[str] = None
    supplier_id: str
    supplier_name: str
    supplier_gstin: Optional[str] = ""
    original_bill_id: Optional[str] = ""
    original_bill_code: Optional[str] = ""
    date: str = Field(default_factory=now_iso)
    lines: List[ReturnLine] = []
    subtotal: float = 0
    cgst: float = 0
    sgst: float = 0
    igst: float = 0
    total: float = 0
    reduce_inventory: bool = True
    debit_note_id: Optional[str] = ""
    reason: Optional[str] = ""
    status: Literal["draft", "issued", "settled"] = "draft"
    notes: Optional[str] = ""
    created_at: str = Field(default_factory=now_iso)

class PaymentAllocation(BaseModel):
    """A single allocation of a payment to an invoice/bill."""
    document_id: str
    document_code: Optional[str] = ""
    document_type: Literal["invoice", "vendor_bill", "expense", "credit_note", "debit_note"] = "invoice"
    amount: float                                 # cash applied to this document
    tds_amount: float = 0                         # TDS deducted by the party — settles the doc but is not cash received

class PaymentIn(BaseModel):
    """Money received from a customer. Can be unallocated, partially allocated,
    or fully allocated to one or more sale invoices / credit notes."""
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=new_id)
    code: Optional[str] = None  # e.g. PMT-IN-26-0001
    party_id: str
    party_name: str
    date: str = Field(default_factory=now_iso)
    amount: float                                # Total received in this payment
    allocated_amount: float = 0                  # Sum of allocations applied
    payment_type: Literal["Cash", "Bank Transfer", "UPI", "Cheque", "Card", "Other"] = "Cash"
    ref_no: Optional[str] = ""                   # cheque no / UPI ref / txn id
    bank_name: Optional[str] = ""
    notes: Optional[str] = ""
    allocations: List[PaymentAllocation] = []
    status: Literal["Unused", "Partially Used", "Used"] = "Unused"
    created_at: str = Field(default_factory=now_iso)

class PaymentOut(BaseModel):
    """Money paid to a supplier or for an expense. Same shape as PaymentIn."""
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=new_id)
    code: Optional[str] = None
    party_id: str
    party_name: str
    date: str = Field(default_factory=now_iso)
    amount: float
    allocated_amount: float = 0
    payment_type: Literal["Cash", "Bank Transfer", "UPI", "Cheque", "Card", "Other"] = "Cash"
    ref_no: Optional[str] = ""
    bank_name: Optional[str] = ""
    notes: Optional[str] = ""
    allocations: List[PaymentAllocation] = []
    status: Literal["Unused", "Partially Used", "Used"] = "Unused"
    created_at: str = Field(default_factory=now_iso)

class ExpenseCategory(BaseModel):
    """An expense bucket (Courier, Salary, Rent, etc.). Direct vs Indirect for accounting."""
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=new_id)
    name: str
    classification: Literal["direct", "indirect"] = "indirect"
    created_at: str = Field(default_factory=now_iso)

class Expense(BaseModel):
    """A business expense entry."""
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=new_id)
    code: Optional[str] = None
    category_id: str
    category_name: Optional[str] = ""
    party_id: Optional[str] = ""                 # Optional vendor
    party_name: Optional[str] = ""
    date: str = Field(default_factory=now_iso)
    amount: float
    paid_amount: float = 0                       # 0 = Unpaid, == amount = Paid
    payment_type: Literal["Cash", "Bank Transfer", "UPI", "Cheque", "Card", "Other"] = "Cash"
    ref_no: Optional[str] = ""
    notes: Optional[str] = ""
    status: Literal["Paid", "Unpaid", "Partial"] = "Unpaid"
    created_at: str = Field(default_factory=now_iso)


class QCReport(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=new_id)
    code: Optional[str] = None
    work_order_id: Optional[str] = ""
    work_order_code: Optional[str] = ""
    customer_id: Optional[str] = ""
    customer_name: Optional[str] = ""
    inspector: Optional[str] = ""
    inspection_date: str = Field(default_factory=now_iso)
    parameter: str
    spec: Optional[str] = ""
    measured: Optional[str] = ""
    result: Literal["pass", "fail", "rework"] = "pass"
    photos: List[str] = []  # base64 strings
    notes: Optional[str] = ""
    created_at: str = Field(default_factory=now_iso)

# ============================================================================
# PHASE Q.QC.1 — DIMENSIONAL QC INSPECTION REPORTS (Backend Models + Endpoints)
# ============================================================================
# Add this section to backend/server.py after the existing QCReport model (around line 500)
# Includes: models, CRUD endpoints, PDF/Excel export helpers

# --- Models ---
class QCDimensionSpec(BaseModel):
    """One column/parameter in the dimensional QC report."""
    label: str                          # e.g., "250", "120 (+0.17/-0.12)", "Ø130 H7"
    nominal: Optional[float] = None     # parsed nominal value (250, 120, 130)
    tol_upper: Optional[float] = None   # upper tolerance (+0.17, +0.04, etc.)
    tol_lower: Optional[float] = None   # lower tolerance (-0.12, 0, etc.)
    unit: str = "mm"                    # measurement unit
    raw_spec: str                       # original spec string from drawing

class QCSampleRow(BaseModel):
    """One row of measurements (one sample piece, all dimensions)."""
    sample_no: int                      # 1-10
    measurements: List[Optional[float]] = []  # parallel array to dimensions
    result: Optional[str] = ""          # "pass" | "fail" | "" (unset)
    sign: Optional[str] = ""            # inspector signature/initials
    note: Optional[str] = ""            # per-row note

class QCInspection(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=new_id)
    code: Optional[str] = None          # auto-generated QCI-0001, QCI-0002, etc.
    # --- Header ---
    report_no: Optional[str] = ""
    inspection_date: str = Field(default_factory=now_iso)
    supplier_name: Optional[str] = ""   # supplier/vendor name
    invoice_no: Optional[str] = ""
    invoice_date: Optional[str] = ""
    part_number: Optional[str] = ""
    part_name: str                      # BEARING HOUSING, SHAFT, etc.
    drawing_name: Optional[str] = ""    # 600NL-0441-1, BRMG0100H01CHAS010
    drawing_pdf_b64: Optional[str] = None  # uploaded PDF (base64, optional)
    # --- Inspection Data ---
    dimensions: List[QCDimensionSpec] = []  # column headers (specs)
    samples: List[QCSampleRow] = []     # 10 sample rows with measurements
    # --- Overall ---
    overall_result: Optional[str] = "pending"  # pass | fail | pending
    inspector_name: Optional[str] = ""
    notes: Optional[str] = ""
    created_at: str = Field(default_factory=now_iso)
    created_by: Optional[str] = ""
    updated_at: Optional[str] = None

# --- Helpers: Tolerance Parsing ---
def parse_tolerance_spec(spec: str) -> tuple[Optional[float], Optional[float]]:
    """Parse tolerance string: '+0.17/-0.12', '±0.2', '+0.04/0', '-0.5', etc.
    Returns: (tol_upper, tol_lower)
    """
    if not spec or not spec.strip():
        return None, None
    spec = spec.strip().replace(" ", "")
    try:
        if "±" in spec:
            val = float(spec.split("±")[1])
            return val, -val
        elif "/" in spec:
            parts = spec.split("/")
            upper = float(parts[0].replace("+", "")) if parts[0] else 0
            lower = float(parts[1]) if len(parts) > 1 else 0
            return upper, lower
        else:
            val = float(spec.replace("+", ""))
            return val, 0
    except:
        return None, None

def extract_nominal_from_label(label: str) -> Optional[float]:
    """Try to extract nominal value from label like '120 (+0.17/-0.12)' → 120.0"""
    try:
        base = label.split("(")[0].strip() if "(" in label else label.strip()
        base = base.replace("Ø", "").replace("M", "").replace("H", "").replace("E", "").strip()
        if base and base[0].isdigit():
            return float(base.split()[0])
    except:
        pass
    return None

def check_tolerance(measured: Optional[float], nominal: Optional[float], tol_upper: Optional[float], tol_lower: Optional[float]) -> str:
    """Return 'pass' or 'fail' based on tolerance check. Returns '' if any value is None."""
    if measured is None or nominal is None or tol_upper is None or tol_lower is None:
        return ""
    try:
        upper_bound = nominal + tol_upper
        lower_bound = nominal + tol_lower
        if lower_bound <= measured <= upper_bound:
            return "pass"
        else:
            return "fail"
    except:
        return ""

# --- Q.QC.1 helper: Mongo doc normalization ---
def fixup(doc):
    """Normalize a MongoDB document for JSON return: stringify _id and mirror to id."""
    if not doc:
        return doc
    if "_id" in doc:
        doc["_id"] = str(doc["_id"])
        doc["id"] = doc["_id"]
    return doc

# --- Q.QC.3 helpers: dimension enrichment + auto pass/fail ---
def enrich_dimensions(dims):
    """Fill nominal + tolerances from the label / raw_spec when left blank by the user."""
    out = []
    for d in (dims or []):
        d = dict(d)
        if d.get("nominal") in (None, ""):
            nom = extract_nominal_from_label(d.get("label", "") or "")
            if nom is not None:
                d["nominal"] = nom
        if d.get("tol_upper") in (None, "") and d.get("tol_lower") in (None, ""):
            tu, tl = parse_tolerance_spec((d.get("raw_spec") or d.get("label") or ""))
            if tu is not None:
                d["tol_upper"] = tu
            if tl is not None:
                d["tol_lower"] = tl
        out.append(d)
    return out

def validate_inspection(doc):
    """Compute per-sample pass/fail and the overall result from measurements vs tolerances.
    Mutates and returns doc. Samples with no measurements are left untouched."""
    dims = doc.get("dimensions", []) or []
    samples = doc.get("samples", []) or []
    any_fail = False
    any_measured = False
    for s in samples:
        meas = s.get("measurements", []) or []
        has_val = False
        sample_fail = False
        for i, d in enumerate(dims):
            m = meas[i] if i < len(meas) else None
            if m is None or m == "":
                continue
            try:
                mv = float(m)
            except (TypeError, ValueError):
                continue
            has_val = True
            if check_tolerance(mv, d.get("nominal"), d.get("tol_upper"), d.get("tol_lower")) == "fail":
                sample_fail = True
        if has_val:
            any_measured = True
            s["result"] = "fail" if sample_fail else "pass"
            if sample_fail:
                any_fail = True
    doc["overall_result"] = ("fail" if any_fail else "pass") if any_measured else "pending"
    return doc

# --- Q.QC.2 config: AI drawing extraction (Claude vision) ---
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
ANTHROPIC_BASE_URL = os.environ.get("ANTHROPIC_BASE_URL", "https://api.anthropic.com").rstrip("/")
CAD_SERVICE_URL = os.environ.get("CAD_SERVICE_URL", "").rstrip("/")   # optional STEP geometry microservice
MACHINING_SERVICE_URL = os.environ.get("MACHINING_SERVICE_URL", "").rstrip("/")   # optional FreeCAD-based machining-quote microservice
QC_VISION_MODEL = os.environ.get("QC_VISION_MODEL", "claude-sonnet-4-5")

QC_EXTRACT_PROMPT = (
    "You are a precision-machining QC engineer. Read this engineering drawing and extract every "
    "controlled dimension/parameter that should be inspected. Return ONLY a JSON array, no prose. "
    "Each element: {\"label\": str, \"nominal\": number|null, \"tol_upper\": number|null, "
    "\"tol_lower\": number|null, \"unit\": str, \"raw_spec\": str}. "
    "nominal is the basic size; tol_upper/tol_lower are signed deviations (e.g. +0.04 and -0.00, "
    "or +/-0.1 => +0.1/-0.1). For a fit code like H7/g6, convert to numeric deviations if the drawing "
    "shows them, otherwise leave tolerances null and keep the fit code in raw_spec. unit defaults to "
    "\"mm\". raw_spec is the exact text as drawn. Skip surface-finish/notes that are not measurable dimensions."
)

def _parse_dims_json(text: str):
    """Parse the model's JSON array out of its reply and normalize to QCDimensionSpec dicts."""
    import json
    t = (text or "").strip()
    if "```" in t:
        for p in t.split("```"):
            p = p.strip()
            if p.startswith("json"):
                p = p[4:].strip()
            if p.startswith("[") or p.startswith("{"):
                t = p
                break
    if not t.startswith("[") and "[" in t and "]" in t:
        t = t[t.index("["): t.rindex("]") + 1]
    try:
        raw = json.loads(t)
    except Exception:
        return []
    if isinstance(raw, dict):
        raw = raw.get("dimensions") or raw.get("data") or []
    dims = []
    for d in (raw if isinstance(raw, list) else []):
        if not isinstance(d, dict):
            continue
        dims.append({
            "label": str(d.get("label") or d.get("name") or "").strip(),
            "nominal": d.get("nominal"),
            "tol_upper": d.get("tol_upper"),
            "tol_lower": d.get("tol_lower"),
            "unit": d.get("unit") or "mm",
            "raw_spec": str(d.get("raw_spec") or d.get("label") or "").strip(),
        })
    return enrich_dimensions([d for d in dims if d["label"]])

# --- Auto-code generation ---
async def get_next_qc_inspection_code() -> str:
    """Generate next QCI code: QCI-0001, QCI-0002, etc."""
    last = await db.qc_inspections.find_one({}, sort=[("code", -1)])
    if not last or not last.get("code"):
        return "QCI-0001"
    try:
        num = int(last["code"].split("-")[1]) + 1
        return f"QCI-{num:04d}"
    except:
        return "QCI-0001"

# --- Endpoints ---
@api.post("/qc-inspections")
async def create_qc_inspection(req: QCInspection, claims: dict = Depends(require_roles("admin", "manager", "qc", "trial", "employee"))):
    """Create a new dimensional QC inspection."""
    req.created_by = claims.get("sub", "unknown")
    req.code = await get_next_qc_inspection_code()
    req.created_at = now_iso()
    data = req.model_dump(by_alias=False)
    data["dimensions"] = enrich_dimensions(data.get("dimensions"))
    validate_inspection(data)  # Q.QC.3 auto pass/fail
    result = await db.qc_inspections.insert_one(data)
    return {"id": str(result.inserted_id), "code": req.code, "overall_result": data.get("overall_result")}

@api.get("/qc-inspections")
async def list_qc_inspections(claims: dict = Depends(get_current_user)):
    """List all dimensional QC inspections."""
    items = await db.qc_inspections.find().to_list(1000)
    return [fixup(i) for i in items]

@api.get("/qc-inspections/{qid}")
async def get_qc_inspection(qid: str, claims: dict = Depends(get_current_user)):
    """Get a single dimensional QC inspection (includes drawing PDF if present)."""
    doc = await db.qc_inspections.find_one({"_id": ObjectId(qid)})
    if not doc:
        raise HTTPException(status_code=404, detail="QC inspection not found")
    return fixup(doc)

@api.put("/qc-inspections/{qid}")
async def update_qc_inspection(qid: str, req: QCInspection, claims: dict = Depends(require_roles("admin", "manager", "qc"))):
    """Update a dimensional QC inspection."""
    req.updated_at = now_iso()
    data = req.model_dump(by_alias=False)
    data["dimensions"] = enrich_dimensions(data.get("dimensions"))
    validate_inspection(data)  # Q.QC.3 auto pass/fail
    await db.qc_inspections.update_one({"_id": ObjectId(qid)}, {"$set": data})
    return {"ok": True, "overall_result": data.get("overall_result")}

@api.delete("/qc-inspections/{qid}")
async def delete_qc_inspection(qid: str, claims: dict = Depends(require_roles("admin", "manager", "qc"))):
    """Delete a dimensional QC inspection."""
    await db.qc_inspections.delete_one({"_id": ObjectId(qid)})
    return {"ok": True}

@api.post("/qc-inspections/{qid}/drawing")
async def upload_qc_drawing(qid: str, file: UploadFile = File(...), claims: dict = Depends(require_roles("admin", "manager", "qc", "trial", "employee"))):
    """Upload a drawing PDF to a QC inspection. Stores as base64."""
    content = await file.read()
    b64 = base64.b64encode(content).decode("utf-8")
    await db.qc_inspections.update_one(
        {"_id": ObjectId(qid)},
        {"$set": {"drawing_pdf_b64": b64}}
    )
    return {"ok": True, "size": len(content)}

@api.post("/qc-inspections/{qid}/validate")
async def validate_qc_inspection_endpoint(qid: str, claims: dict = Depends(require_roles("admin", "manager", "qc", "trial", "employee"))):
    """Q.QC.3 - recompute per-sample pass/fail + overall result for a saved inspection."""
    doc = await db.qc_inspections.find_one({"_id": ObjectId(qid)})
    if not doc:
        raise HTTPException(status_code=404, detail="QC inspection not found")
    doc["dimensions"] = enrich_dimensions(doc.get("dimensions"))
    validate_inspection(doc)
    await db.qc_inspections.update_one(
        {"_id": ObjectId(qid)},
        {"$set": {"dimensions": doc["dimensions"], "samples": doc.get("samples", []),
                  "overall_result": doc.get("overall_result"), "updated_at": now_iso()}},
    )
    return fixup(doc)

@api.post("/qc-inspections/extract-dimensions")
async def extract_qc_dimensions(file: UploadFile = File(...), claims: dict = Depends(require_roles("admin", "manager", "qc", "trial", "employee"))):
    """Q.QC.2 - read an engineering drawing (PDF or image) with Claude vision and return a list
    of inspectable dimensions to pre-fill a new inspection."""
    if not ANTHROPIC_API_KEY:
        raise HTTPException(503, "AI drawing extraction is not configured. Set ANTHROPIC_API_KEY "
                                 "(optionally QC_VISION_MODEL / ANTHROPIC_BASE_URL) in the backend environment.")
    content = await file.read()
    if not content:
        raise HTTPException(400, "Empty file.")
    b64 = base64.b64encode(content).decode("utf-8")
    ctype = (file.content_type or "").lower()
    fname = (file.filename or "").lower()
    if "pdf" in ctype or fname.endswith(".pdf"):
        media_block = {"type": "document", "source": {"type": "base64", "media_type": "application/pdf", "data": b64}}
    else:
        media = ctype if ctype.startswith("image/") else "image/png"
        media_block = {"type": "image", "source": {"type": "base64", "media_type": media, "data": b64}}
    payload = {
        "model": QC_VISION_MODEL,
        "max_tokens": 2500,
        "messages": [{"role": "user", "content": [media_block, {"type": "text", "text": QC_EXTRACT_PROMPT}]}],
    }
    headers = {"x-api-key": ANTHROPIC_API_KEY, "anthropic-version": "2023-06-01", "content-type": "application/json"}
    try:
        async with httpx.AsyncClient(timeout=120) as cx:
            r = await cx.post(f"{ANTHROPIC_BASE_URL}/v1/messages", json=payload, headers=headers)
    except Exception as e:
        raise HTTPException(502, f"Could not reach the vision API: {e}")
    if r.status_code >= 400:
        raise HTTPException(502, f"Vision API error {r.status_code}: {r.text[:300]}")
    try:
        body = r.json()
        text = "".join(b.get("text", "") for b in body.get("content", []) if b.get("type") == "text")
    except Exception as e:
        raise HTTPException(502, f"Unexpected vision API response: {e}")
    dims = _parse_dims_json(text)
    return {"dimensions": dims, "count": len(dims)}

# --- Export Helpers ---
def _qc_header_footer(canvas, doc):
    """Denplex letterhead header + footer drawn on every QC report page."""
    from reportlab.lib.units import mm
    from reportlab.lib.utils import ImageReader
    from reportlab.lib.colors import HexColor
    W, H = doc.pagesize
    RED = HexColor("#CC0000"); BLACK = HexColor("#1A1A1A"); GREY = HexColor("#333333")
    canvas.saveState()
    # ---- HEADER ----
    try:
        logo = ImageReader(str(ROOT_DIR / "logo.png"))
        lw = 24*mm; lh = lw * 658.0/767.0
        canvas.drawImage(logo, 12*mm, H - 8*mm - lh, width=lw, height=lh,
                         preserveAspectRatio=True, mask='auto')
    except Exception:
        pass
    cx = 40*mm
    canvas.setFillColor(BLACK); canvas.setFont(_PDF_FONT_BOLD, 16)
    canvas.drawString(cx, H - 13*mm, "DENPLEX ENGINEERING COMPANY")
    canvas.setFillColor(GREY); canvas.setFont(_PDF_FONT_REGULAR, 8)
    canvas.drawString(cx, H - 17*mm, "Complete Engineering Solutions  -  Since 2015")
    canvas.setFillColor(RED); canvas.setFont(_PDF_FONT_BOLD, 7.5)
    canvas.drawString(cx, H - 21*mm, "JIGS & FIXTURES   |   3D PRINTING   |   CAD/CAM   |   PRECISION MACHINING")
    # right-aligned contact block
    canvas.setFillColor(BLACK); canvas.setFont(_PDF_FONT_REGULAR, 7)
    rx = W - 12*mm
    canvas.drawRightString(rx, H - 11*mm, "Shed No.20, Pushkar Mahadev Estate-1, Vatva, Ahmedabad-382445")
    canvas.drawRightString(rx, H - 14.5*mm, "+91 90333 38999   |   contact@denplex.co   |   www.denplex.co")
    canvas.setFont(_PDF_FONT_BOLD, 7)
    canvas.drawRightString(rx, H - 18*mm, "GST: 24AALFD1671P1Z2")
    # red rule under header
    canvas.setStrokeColor(RED); canvas.setLineWidth(1.4)
    canvas.line(12*mm, H - 24*mm, W - 12*mm, H - 24*mm)
    # ---- FOOTER ----
    canvas.setFillColor(BLACK)
    canvas.rect(0, 8*mm, W, 11*mm, stroke=0, fill=1)
    canvas.setFillColor(HexColor("#DDDDDD")); canvas.setFont(_PDF_FONT_REGULAR, 7)
    canvas.drawString(12*mm, 13.6*mm,
        "Reg. Office: Shed No.4, Shriram Estate, Santej, Gandhinagar-382721")
    canvas.drawCentredString(W/2.0, 13.6*mm,
        "+91 90333 38999  -  contact@denplex.co  -  www.denplex.co")
    canvas.setFillColor(RED); canvas.setFont(_PDF_FONT_BOLD, 7)
    canvas.drawRightString(W - 12*mm, 13.6*mm, "GST: 24AALFD1671P1Z2")
    canvas.setFillColor(HexColor("#444444")); canvas.setFont(_PDF_FONT_REGULAR, 7)
    canvas.drawCentredString(W/2.0, 10*mm, "Complete Engineering Solutions  -  Since 2015  -  600+ Clients Served   |   Page %d" % canvas.getPageNumber())
    canvas.restoreState()


def build_qc_pdf(inspection: dict) -> bytes:
    """Denplex-branded dimensional Quality Inspection Report.
    Letterhead header/footer + sample-format table (specified dims row + up to 10
    actual-measurement rows + QC Result + Sign). Dimensions paginate in chunks."""
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.units import mm
    from reportlab.platypus import Table, TableStyle, Paragraph, Spacer, SimpleDocTemplate
    from reportlab.lib import colors
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle

    W, H = landscape(A4)
    RED = colors.HexColor("#CC0000"); BLACK = colors.HexColor("#1A1A1A")
    LGREY = colors.HexColor("#EFEFEF")
    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=landscape(A4),
        topMargin=27*mm, bottomMargin=22*mm, leftMargin=10*mm, rightMargin=10*mm,
        title="Quality Inspection Report",
    )
    styles = getSampleStyleSheet()
    P = lambda t, s=8, b=False, c=BLACK, a=0: Paragraph(
        str(t), ParagraphStyle("p", parent=styles["Normal"], fontSize=s,
            leading=s+2, fontName=(_PDF_FONT_BOLD if b else _PDF_FONT_REGULAR),
            textColor=c, alignment=a))
    story = []

    # ---- Title ----
    story.append(Paragraph("Quality Inspection Report",
        ParagraphStyle("t", parent=styles["Title"], fontSize=15,
            fontName=_PDF_FONT_BOLD, textColor=BLACK, alignment=1, spaceAfter=4)))

    # ---- Report header grid ----
    hdr = [
        [P("Report No.", 8, True), P(inspection.get("report_no") or inspection.get("code") or "-"),
         P("Date", 8, True), P(inspection.get("inspection_date", "-"))],
        [P("Supplier", 8, True), P(inspection.get("supplier_name", "-")),
         P("Invoice No. & Date", 8, True),
         P(f"{inspection.get('invoice_no','-')}  /  {inspection.get('invoice_date','-')}")],
        [P("Part Name", 8, True), P(inspection.get("part_name", "-")),
         P("Part Number", 8, True), P(inspection.get("part_number", "-"))],
        [P("Drawing Name", 8, True), P(inspection.get("drawing_name", "-")),
         P("Inspector", 8, True), P(inspection.get("inspector_name", "-"))],
    ]
    htab = Table(hdr, colWidths=[34*mm, 95*mm, 38*mm, (W-20*mm-167*mm)])
    htab.setStyle(TableStyle([
        ("FONT", (0,0), (-1,-1), _PDF_FONT_REGULAR, 8),
        ("GRID", (0,0), (-1,-1), 0.5, colors.black),
        ("BACKGROUND", (0,0), (0,-1), LGREY),
        ("BACKGROUND", (2,0), (2,-1), LGREY),
        ("VALIGN", (0,0), (-1,-1), "MIDDLE"),
        ("LEFTPADDING", (0,0), (-1,-1), 4), ("RIGHTPADDING", (0,0), (-1,-1), 4),
        ("TOPPADDING", (0,0), (-1,-1), 3), ("BOTTOMPADDING", (0,0), (-1,-1), 3),
    ]))
    story.append(htab); story.append(Spacer(1, 4*mm))

    dims = inspection.get("dimensions", []) or []
    samples = (inspection.get("samples", []) or [])[:10]
    if not dims:
        dims = []
    CHUNK = 9
    chunks = [dims[i:i+CHUNK] for i in range(0, len(dims), CHUNK)] or [[]]

    for ci, chunk in enumerate(chunks):
        ndim = len(chunk)
        # header row: label + dim labels + QC Result + Sign
        row0 = [P("Dimensions & Tolerances<br/>Specified in the Drawing", 7.5, True, a=1)]
        row0 += [P(d.get("label", "-"), 8, True, a=1) for d in chunk]
        row0 += [P("QC Result<br/>PASS / FAIL", 7.5, True, a=1), P("Sign", 7.5, True, a=1)]
        # spec/tolerance row
        rowspec = [P("ACTUAL MEASURED DIMENSIONS", 7.5, True, RED, a=1)]
        rowspec += [P(d.get("raw_spec") or "-", 7, a=1) for d in chunk]
        rowspec += [P("", 7), P("", 7)]
        data = [row0, rowspec]
        # 10 sample rows
        for si in range(10):
            s = samples[si] if si < len(samples) else {}
            meas = s.get("measurements", []) or []
            cells = [P(str(si+1), 8, True, a=1)]
            for di in range(ndim):
                gi = ci*CHUNK + di
                v = meas[gi] if gi < len(meas) else None
                cells.append(P("" if v is None else str(v), 8, a=1))
            res = (s.get("result") or "").upper()
            rc = colors.green if res == "PASS" else (RED if res == "FAIL" else BLACK)
            cells.append(P(res or "", 8, True, rc, a=1))
            cells.append(P(s.get("sign") or "", 8, a=1))
            data.append(cells)

        label_w = 42*mm; tail_w = 24*mm + 16*mm
        dim_w = (W - 20*mm - label_w - tail_w) / max(ndim, 1)
        col_w = [label_w] + [dim_w]*ndim + [24*mm, 16*mm]
        t = Table(data, colWidths=col_w, rowHeights=[12*mm, 7*mm] + [7.6*mm]*10)
        t.setStyle(TableStyle([
            ("FONT", (0,0), (-1,-1), _PDF_FONT_REGULAR, 8),
            ("GRID", (0,0), (-1,-1), 0.5, colors.black),
            ("BACKGROUND", (0,0), (-1,0), LGREY),
            ("BACKGROUND", (0,1), (0,1), colors.HexColor("#FBE9E9")),
            ("SPAN", (0,1), (0,1)),
            ("VALIGN", (0,0), (-1,-1), "MIDDLE"),
            ("ALIGN", (0,0), (-1,-1), "CENTER"),
        ]))
        story.append(t)
        # overall result under last chunk
        if ci == len(chunks) - 1:
            overall = (inspection.get("overall_result") or "pending").upper()
            oc = colors.green if overall == "PASS" else (RED if overall == "FAIL" else colors.HexColor("#B8860B"))
            story.append(Spacer(1, 3*mm))
            story.append(Paragraph(f"Overall Result: {overall}",
                ParagraphStyle("ov", parent=styles["Normal"], fontSize=12,
                    fontName=_PDF_FONT_BOLD, textColor=oc)))
        if ci < len(chunks) - 1:
            from reportlab.platypus import PageBreak
            story.append(PageBreak())

    doc.build(story, onFirstPage=_qc_header_footer, onLaterPages=_qc_header_footer)
    return buffer.getvalue()


def build_qc_excel(inspection: dict) -> bytes:
    """Generate Excel file matching the Denplex QC report template."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

    wb = Workbook()
    ws = wb.active
    ws.title = "QC Report"

    row = 1
    # --- Header ---
    ws[f"A{row}"] = "DENPLEX — Quality Inspection Report"
    ws[f"A{row}"].font = Font(bold=True, size=12)
    row += 2

    # Header info
    header_fields = [
        ("Report No.", inspection.get("report_no", "—")),
        ("Date", inspection.get("inspection_date", "—")),
        ("Supplier", inspection.get("supplier_name", "—")),
        ("Invoice No & Date", f"{inspection.get('invoice_no', '—')} / {inspection.get('invoice_date', '—')}"),
        ("Part Name", inspection.get("part_name", "—")),
        ("Part Number", inspection.get("part_number", "—")),
        ("Drawing Name", inspection.get("drawing_name", "—")),
        ("Inspector", inspection.get("inspector_name", "—")),
    ]
    for label, value in header_fields:
        ws[f"A{row}"] = label
        ws[f"B{row}"] = value
        ws[f"A{row}"].font = Font(bold=True, size=10)
        row += 1

    row += 1
    # --- Measurements Table ---
    dims = inspection.get("dimensions", [])
    samples = inspection.get("samples", [])

    # Headers
    headers = ["Sample #"] + [d.get("label", "?") for d in dims] + ["QC Result", "Sign"]
    for col_idx, header in enumerate(headers, start=1):
        cell = ws.cell(row=row, column=col_idx, value=header)
        cell.font = Font(bold=True, size=10)
        cell.fill = PatternFill(start_color="CCCCCC", end_color="CCCCCC", fill_type="solid")
    row += 1

    # Specs row
    specs = ["SPEC"] + [d.get("raw_spec", "—") for d in dims] + ["", ""]
    for col_idx, spec in enumerate(specs, start=1):
        cell = ws.cell(row=row, column=col_idx, value=spec)
        cell.font = Font(bold=True, size=9)
        cell.fill = PatternFill(start_color="E8E8E8", end_color="E8E8E8", fill_type="solid")
    row += 1

    # Sample rows
    for sample in samples[:10]:
        measurements = sample.get("measurements", [])
        result = sample.get("result", "")
        sign = sample.get("sign", "")
        sample_no = sample.get("sample_no", "")

        ws.cell(row=row, column=1, value=sample_no)
        for col_idx, m in enumerate(measurements, start=2):
            ws.cell(row=row, column=col_idx, value=m)
        ws.cell(row=row, column=len(dims) + 2, value=result.upper() if result else "")
        ws.cell(row=row, column=len(dims) + 3, value=sign)
        row += 1

    # Pad to 10 rows
    while row < 13 + len(header_fields):
        row += 1

    # Overall result
    row += 1
    ws[f"A{row}"] = "Overall Result:"
    ws[f"B{row}"] = inspection.get("overall_result", "pending").upper()
    ws[f"A{row}"].font = Font(bold=True, size=11)
    ws[f"B{row}"].font = Font(bold=True, size=11, color="FF0000" if inspection.get("overall_result") == "fail" else "00AA00")

    # Adjust column widths
    ws.column_dimensions["A"].width = 15
    for col_idx in range(2, len(headers) + 1):
        ws.column_dimensions[chr(64 + col_idx)].width = 12

    buffer = BytesIO()
    wb.save(buffer)
    return buffer.getvalue()

@api.get("/qc-inspections/{qid}/pdf")
async def export_qc_pdf(qid: str, claims: dict = Depends(get_current_user)):
    """Export QC inspection as PDF (Denplex template format)."""
    doc = await db.qc_inspections.find_one({"_id": ObjectId(qid)})
    if not doc:
        raise HTTPException(status_code=404, detail="QC inspection not found")

    pdf_bytes = build_qc_pdf(doc)
    return StreamingResponse(
        BytesIO(pdf_bytes),
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename=qc-{doc.get('code', 'report')}.pdf"}
    )

@api.get("/qc-inspections/{qid}/xlsx")
async def export_qc_xlsx(qid: str, claims: dict = Depends(get_current_user)):
    """Export QC inspection as Excel (Denplex template format)."""
    doc = await db.qc_inspections.find_one({"_id": ObjectId(qid)})
    if not doc:
        raise HTTPException(status_code=404, detail="QC inspection not found")

    xlsx_bytes = build_qc_excel(doc)
    return StreamingResponse(
        BytesIO(xlsx_bytes),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename=qc-{doc.get('code', 'report')}.xlsx"}
    )


class DocumentMeta(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=new_id)
    name: str
    category: Optional[str] = "general"  # general, iso, drawing, qc, packaging
    linked_to: Optional[str] = ""  # work_order_id / invoice_id etc
    linked_type: Optional[str] = ""
    file_base64: str  # data URL
    mime: Optional[str] = ""
    size: int = 0
    uploaded_by: Optional[str] = ""
    created_at: str = Field(default_factory=now_iso)

class BillScanIn(BaseModel):
    image_base64: str  # raw base64 (no data URL prefix) or data URL
    mime: str = "image/jpeg"

# ---------------- P1: Accounting / HR / Marketing models ----------------
class Expense(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=new_id)
    date: str = Field(default_factory=now_iso)
    category: str = "general"
    description: str
    vendor: Optional[str] = ""
    amount: float = 0
    gst_rate: float = 0
    gst_amount: float = 0
    total: float = 0
    payment_mode: Optional[str] = "bank"
    notes: Optional[str] = ""
    created_at: str = Field(default_factory=now_iso)

class Employee(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=new_id)
    code: Optional[str] = None
    name: str
    designation: Optional[str] = ""
    department: Optional[str] = ""
    phone: Optional[str] = ""
    email: Optional[str] = ""
    join_date: Optional[str] = ""
    monthly_salary: float = 0
    status: Literal["active", "inactive"] = "active"
    notes: Optional[str] = ""
    created_at: str = Field(default_factory=now_iso)

class Attendance(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=new_id)
    employee_id: str
    employee_name: Optional[str] = ""
    date: str
    status: Literal["present", "absent", "half_day", "leave"] = "present"
    hours: float = 8
    notes: Optional[str] = ""
    created_at: str = Field(default_factory=now_iso)

class Campaign(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=new_id)
    title: str
    channel: Literal["whatsapp", "instagram", "linkedin", "facebook", "email", "other"] = "whatsapp"
    content: Optional[str] = ""
    scheduled_for: Optional[str] = ""
    status: Literal["draft", "scheduled", "published"] = "draft"
    metrics: Optional[str] = ""
    created_at: str = Field(default_factory=now_iso)

class DocRevIn(BaseModel):
    file_base64: str
    notes: Optional[str] = ""

# ---------------- Auth ----------------
@api.post("/auth/register")
async def register(payload: RegisterIn, request: Request, current=Depends(require_roles("admin"))):
    if current["role"] != "admin":
        raise HTTPException(403, "Only admin can register users")
    if await db.users.find_one({"email": payload.email.lower()}):
        raise HTTPException(400, "Email already exists")
    user = {
        "id": new_id(),
        "name": payload.name,
        "email": payload.email.lower(),
        "role": payload.role,
        "unit": (payload.unit or "Unit 1"),
        "password": hash_password(payload.password),
        "phone": "",
        "created_at": now_iso(),
    }
    await db.users.insert_one(user)
    await write_audit(
        current.get("name", "admin"),
        "user_created",
        "user",
        user["id"],
        {"email": user["email"], "role": user["role"], "unit": user["unit"]},
        request=request,
    )
    user.pop("_id", None); user.pop("password", None)
    return user

@api.post("/auth/login")
async def login(payload: LoginIn, request: Request):
    _ip = _client_ip(request)
    _em = payload.email.lower()
    # IP counts every attempt. Email counts only FAILURES, checked without incrementing:
    # otherwise a user who signs in normally all day burns their own allowance, and the
    # account-lockout nuisance gets cheaper for an attacker. It does not remove that
    # nuisance — someone who knows the address can still spend failures to lock it — so
    # the email window is deliberately looser than the IP one.
    await enforce_rate_limit("login", _ip)
    await enforce_rate_limit("login_email", _em, increment=False)
    user = await db.users.find_one({"email": _em})
    if not user or not verify_password(payload.password, user["password"]):
        await bump_rate_limit("login_email", _em)
        await write_audit(payload.email.lower(), "login_failed", "auth", "", {"reason": "invalid_credentials"}, request=request)
        raise HTTPException(401, "Invalid credentials")
    # Trial expiry check at login
    exp = user.get("trial_expires_at")
    if exp:
        try:
            exp_dt = datetime.fromisoformat(exp.replace("Z", "+00:00"))
            if datetime.now(timezone.utc) > exp_dt:
                await write_audit(user.get("name") or payload.email.lower(), "login_failed", "auth", user["id"], {"reason": "trial_expired"}, request=request)
                raise HTTPException(403, "Trial expired. Please contact admin@denplex.co to extend your access.")
        except HTTPException:
            raise
        except Exception:
            pass
    if user.get("totp_enabled"):
        if not payload.totp_code:
            raise HTTPException(401, "TOTP code required", headers={"X-2FA-Required": "1"})
        if not pyotp.TOTP(user.get("totp_secret", "")).verify(payload.totp_code, valid_window=1):
            await bump_rate_limit("login_email", _em)
            await write_audit(user.get("name") or payload.email.lower(), "login_failed", "auth", user["id"], {"reason": "invalid_totp"}, request=request)
            raise HTTPException(401, "Invalid TOTP code")
    token = create_token(user["id"], user["role"])
    # Successful login clears the strikes, so someone who mistyped twice then got in is not
    # still carrying a near-lockout for the rest of the window.
    await clear_rate_limit("login", _ip)
    await clear_rate_limit("login_email", _em)
    await write_audit(user.get("name") or payload.email.lower(), "login_success", "auth", user["id"], {"role": user["role"]}, request=request)
    return {
        "token": token,
        "user": {
            "id": user["id"], "name": user["name"], "email": user["email"], "role": user["role"],
            "trial_expires_at": user.get("trial_expires_at", ""),
            "module_access": user.get("module_access") or {},
        }
    }

@api.get("/auth/me")
async def me(user=Depends(get_current_user)):
    return user

class ChangePwIn(BaseModel):
    current_password: str
    new_password: str

@api.post("/auth/change-password")
async def change_password(payload: ChangePwIn, request: Request, user=Depends(get_current_user)):
    if len(payload.new_password) < 8:
        raise HTTPException(400, "New password must be at least 8 characters")
    u = await db.users.find_one({"id": user["id"]})
    if not u or not verify_password(payload.current_password, u["password"]):
        raise HTTPException(401, "Current password is incorrect")
    await db.users.update_one({"id": user["id"]}, {"$set": {"password": hash_password(payload.new_password)}})
    await write_audit(user["name"], "password_changed", "user", user["id"], request=request)
    return {"ok": True}

@api.put("/auth/profile")
async def update_profile(payload: ProfileUpdateIn, request: Request, user=Depends(get_current_user)):
    """Self-service profile update. Any logged-in user can set their own display name and
    mobile number — the phone is what makes the WhatsApp-OTP forgot-password option available
    for their account. Email/role changes are deliberately not exposed here (admin-only via
    /auth/register semantics)."""
    updates: Dict[str, Any] = {}
    if payload.name is not None:
        name = payload.name.strip()
        if not name:
            raise HTTPException(400, "Name cannot be empty")
        updates["name"] = name
    if payload.phone is not None:
        phone = payload.phone.strip()
        if phone:
            try:
                e164 = _normalize_phone(phone)
            except ValueError as e:
                raise HTTPException(422, str(e))
            existing = await db.users.find_one({"phone": e164, "id": {"$ne": user["id"]}})
            if existing:
                raise HTTPException(400, "This phone number is already linked to another account")
            updates["phone"] = e164
        else:
            updates["phone"] = ""
    if not updates:
        raise HTTPException(400, "Nothing to update")
    await db.users.update_one({"id": user["id"]}, {"$set": updates})
    await write_audit(user["name"], "profile_updated", "user", user["id"], updates, request=request)
    u = await db.users.find_one({"id": user["id"]}, {"_id": 0, "password": 0, "totp_secret": 0})
    return u

# ---------------- Forgot password: email link ----------------
_PASSWORD_RESET_TTL_MIN = 30

@api.post("/auth/forgot-password")
async def forgot_password(payload: ForgotPasswordIn, request: Request):
    """Always returns the same generic message regardless of whether the email is registered,
    so this endpoint can't be used to enumerate valid accounts."""
    await enforce_rate_limit("forgot_password", _client_ip(request))
    await enforce_rate_limit("forgot_password", payload.email.lower())
    generic = {"ok": True, "message": "If that email is registered, we've sent a password reset link. It expires in 30 minutes."}
    user = await db.users.find_one({"email": payload.email.lower()})
    if not user:
        return generic
    token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    await db.password_resets.insert_one({
        "id": new_id(),
        "user_id": user["id"],
        "token_hash": token_hash,
        "created_at": now_iso(),
        "expires_at": (datetime.now(timezone.utc) + timedelta(minutes=_PASSWORD_RESET_TTL_MIN)).isoformat(),
        "used": False,
    })
    reset_link = f"{QR_BASE_URL}/reset-password?token={token}"
    try:
        await _send_system_email(
            to=user["email"],
            subject="Reset your Denplex ERP password",
            html=(
                f"<p>Hi {user.get('name') or ''},</p>"
                f"<p>We received a request to reset your Denplex ERP password. This link is valid for {_PASSWORD_RESET_TTL_MIN} minutes.</p>"
                f"<p><a href='{reset_link}' style='display:inline-block;padding:10px 18px;background:#dc2626;color:#fff;"
                f"text-decoration:none;border-radius:4px;'>Reset your password</a></p>"
                f"<p style='color:#64748b;font-size:12px;'>Or paste this link into your browser:<br>{reset_link}</p>"
                f"<p style='color:#64748b;font-size:12px;'>If you didn't request this, you can safely ignore this email — your password won't change.</p>"
            ),
        )
        await write_audit(user.get("name") or user["email"], "password_reset_requested", "auth", user["id"], request=request)
    except Exception as e:
        logger.exception("forgot-password email send failed: %s", e)
        # Deliberately not surfaced to the (unauthenticated) caller — avoids leaking SMTP
        # config details, and keeps the response identical whether or not the email exists.
    return generic

@api.post("/auth/reset-password")
async def reset_password(payload: ResetPasswordIn, request: Request):
    await enforce_rate_limit("reset_password", _client_ip(request))
    if len(payload.new_password) < 8:
        raise HTTPException(400, "New password must be at least 8 characters")
    token_hash = hashlib.sha256(payload.token.encode()).hexdigest()
    rec = await db.password_resets.find_one({"token_hash": token_hash, "used": False})
    if not rec:
        raise HTTPException(400, "Invalid or already-used reset link. Please request a new one.")
    if datetime.fromisoformat(rec["expires_at"]) < datetime.now(timezone.utc):
        raise HTTPException(400, "This reset link has expired. Please request a new one.")
    u = await db.users.find_one({"id": rec["user_id"]})
    if not u:
        raise HTTPException(400, "Account not found")
    await db.users.update_one({"id": rec["user_id"]}, {"$set": {"password": hash_password(payload.new_password)}})
    await db.password_resets.update_one({"id": rec["id"]}, {"$set": {"used": True}})
    await write_audit(u.get("name") or u.get("email") or "", "password_reset_completed", "auth", rec["user_id"], request=request)
    return {"ok": True}

# ---------------- Forgot password: mobile OTP via WhatsApp ----------------
_OTP_TTL_MIN = 10
_OTP_MAX_REQUESTS_PER_WINDOW = 3
_OTP_MAX_VERIFY_ATTEMPTS = 5

@api.post("/auth/otp/request")
async def otp_request(payload: OtpRequestIn, request: Request):
    """Sends a 6-digit OTP over WhatsApp (via the Twilio integration already configured in
    Settings) to the mobile number on file for that account. Always returns the same generic
    message so this can't be used to enumerate which numbers are registered."""
    generic = {"ok": True, "message": "If that mobile number is registered, we've sent an OTP on WhatsApp. It expires in 10 minutes."}
    await enforce_rate_limit("otp_request", _client_ip(request))
    # Per-number too: every one of these sends a real WhatsApp message to a real person,
    # so an IP-only limit still lets a spread-out caller harass one number.
    await enforce_rate_limit("otp_request", (payload.phone or "").strip())
    try:
        phone = _normalize_phone(payload.phone)
    except ValueError:
        return generic
    user = await db.users.find_one({"phone": phone})
    if not user:
        return generic
    window_start = (datetime.now(timezone.utc) - timedelta(minutes=_OTP_TTL_MIN)).isoformat()
    recent_count = await db.otp_codes.count_documents({"phone": phone, "created_at": {"$gte": window_start}})
    if recent_count >= _OTP_MAX_REQUESTS_PER_WINDOW:
        raise HTTPException(429, "Too many OTP requests for this number. Please wait a few minutes and try again.")
    cfg = await get_setting("integrations")
    sid = cfg.get("twilio_account_sid"); tok = cfg.get("twilio_auth_token"); frm = cfg.get("twilio_whatsapp_from")
    if not (sid and tok and frm):
        logger.warning("OTP requested for %s but Twilio WhatsApp is not configured", phone)
        return generic
    otp = f"{secrets.randbelow(1_000_000):06d}"
    otp_hash = hashlib.sha256(otp.encode()).hexdigest()
    await db.otp_codes.insert_one({
        "id": new_id(),
        "phone": phone,
        "otp_hash": otp_hash,
        "created_at": now_iso(),
        "expires_at": (datetime.now(timezone.utc) + timedelta(minutes=_OTP_TTL_MIN)).isoformat(),
        "attempts": 0,
        "used": False,
    })
    otp_body = f"Your Denplex ERP password reset OTP is {otp}. It's valid for {_OTP_TTL_MIN} minutes. Don't share this code with anyone."

    def _send():
        client = TwilioClient(sid, tok)
        return client.messages.create(
            body=otp_body,
            from_=frm, to=f"whatsapp:{phone}",
        )

    def _send_via_template():
        # Some WhatsApp sandbox/business accounts reject freeform sends outside an
        # active session (Twilio error 21654 "ContentSid Required") and require an
        # approved Content Template instead. Fall back to the account's existing
        # sample template, stuffing the OTP into its first variable slot so the
        # code is still visible even though the template wording won't match.
        import json
        content_sid = cfg.get("twilio_content_sid") or "HXfe5ab5f00277942d4d4200328b4d403c"
        client = TwilioClient(sid, tok)
        return client.messages.create(
            content_sid=content_sid,
            content_variables=json.dumps({"1": otp, "2": f"{_OTP_TTL_MIN} min"}),
            from_=frm, to=f"whatsapp:{phone}",
        )

    try:
        try:
            await asyncio.to_thread(_send)
        except TwilioRestException as e:
            if getattr(e, "code", None) == 21654:
                await asyncio.to_thread(_send_via_template)
            else:
                raise
        await write_audit(user.get("name") or phone, "otp_requested", "auth", user["id"], request=request)
    except TwilioRestException as e:
        logger.exception("OTP WhatsApp send failed for %s: %s", phone, e.msg)
    return generic

@api.post("/auth/otp/verify")
async def otp_verify(payload: OtpVerifyIn, request: Request):
    await enforce_rate_limit("otp_verify", _client_ip(request))
    if len(payload.new_password) < 8:
        raise HTTPException(400, "New password must be at least 8 characters")
    try:
        phone = _normalize_phone(payload.phone)
    except ValueError as e:
        raise HTTPException(422, str(e))
    rec = await db.otp_codes.find_one({"phone": phone, "used": False}, sort=[("created_at", -1)])
    if not rec:
        raise HTTPException(400, "No active OTP for this number. Please request a new one.")
    if datetime.fromisoformat(rec["expires_at"]) < datetime.now(timezone.utc):
        raise HTTPException(400, "This OTP has expired. Please request a new one.")
    if rec.get("attempts", 0) >= _OTP_MAX_VERIFY_ATTEMPTS:
        raise HTTPException(429, "Too many incorrect attempts. Please request a new OTP.")
    otp_hash = hashlib.sha256(payload.otp.strip().encode()).hexdigest()
    if otp_hash != rec["otp_hash"]:
        await db.otp_codes.update_one({"id": rec["id"]}, {"$inc": {"attempts": 1}})
        raise HTTPException(400, "Incorrect OTP")
    user = await db.users.find_one({"phone": phone})
    if not user:
        raise HTTPException(400, "Account not found")
    await db.users.update_one({"id": user["id"]}, {"$set": {"password": hash_password(payload.new_password)}})
    await db.otp_codes.update_one({"id": rec["id"]}, {"$set": {"used": True}})
    await write_audit(user.get("name") or phone, "password_reset_completed_otp", "auth", user["id"], request=request)
    return {"ok": True}

@api.get("/users")
async def list_users(user=Depends(require_roles("admin"))):
    return await db.users.find({}, {"_id": 0, "password": 0, "totp_secret": 0}).to_list(500)

class UserUpdateIn(BaseModel):
    """Admin-only edit of another user's account. All fields optional — only what's sent gets
    changed. `module_access` is a per-user override map (e.g. {"quality": true}) layered on top of
    the coarse role-based nav gating already in AppLayout.jsx/MobileMenu.jsx: a key set to True shows
    that module even if the role wouldn't normally get it, False hides it even if the role would."""
    name: Optional[str] = None
    email: Optional[EmailStr] = None
    role: Optional[Literal["admin", "manager", "production", "qc", "accountant", "ca", "sales", "marketing", "design", "employee", "trial"]] = None
    unit: Optional[str] = None
    module_access: Optional[Dict[str, bool]] = None

class UserPasswordResetIn(BaseModel):
    new_password: str

@api.put("/users/{uid}")
async def update_user(uid: str, payload: UserUpdateIn, request: Request, current=Depends(require_roles("admin"))):
    target = await db.users.find_one({"id": uid})
    if not target:
        raise HTTPException(404, "User not found")
    data = payload.model_dump(exclude_unset=True)
    if "email" in data and data["email"]:
        data["email"] = data["email"].lower()
        dup = await db.users.find_one({"email": data["email"], "id": {"$ne": uid}})
        if dup:
            raise HTTPException(400, "Email already exists")
    if data.get("role") and data["role"] != "admin" and target.get("role") == "admin":
        # Guard against locking everyone out by demoting the last remaining admin
        admin_count = await db.users.count_documents({"role": "admin"})
        if admin_count <= 1:
            raise HTTPException(400, "Cannot demote the last remaining admin")
    if data:
        await db.users.update_one({"id": uid}, {"$set": data})
    await write_audit(current.get("name", "admin"), "user_updated", "user", uid, data, request=request)
    return await db.users.find_one({"id": uid}, {"_id": 0, "password": 0, "totp_secret": 0})

@api.delete("/users/{uid}")
async def delete_user(uid: str, request: Request, current=Depends(require_roles("admin"))):
    if uid == current["id"]:
        raise HTTPException(400, "You cannot delete your own account")
    target = await db.users.find_one({"id": uid})
    if not target:
        raise HTTPException(404, "User not found")
    if target.get("role") == "admin":
        admin_count = await db.users.count_documents({"role": "admin"})
        if admin_count <= 1:
            raise HTTPException(400, "Cannot delete the last remaining admin")
    await db.users.delete_one({"id": uid})
    await write_audit(current.get("name", "admin"), "user_deleted", "user", uid, {"email": target.get("email")}, request=request)
    return {"ok": True}

@api.put("/users/{uid}/password")
async def admin_reset_user_password(uid: str, payload: UserPasswordResetIn, request: Request, current=Depends(require_roles("admin"))):
    """Lets an admin set a new password for another user directly (they've lost access to their
    email/phone, forgot their password, etc.) — separate from /auth/change-password, which only
    lets a user change their own password with the old one as proof."""
    if len(payload.new_password) < 8:
        raise HTTPException(400, "New password must be at least 8 characters")
    target = await db.users.find_one({"id": uid})
    if not target:
        raise HTTPException(404, "User not found")
    await db.users.update_one({"id": uid}, {"$set": {"password": hash_password(payload.new_password)}})
    await write_audit(current.get("name", "admin"), "user_password_reset_by_admin", "user", uid, {}, request=request)
    return {"ok": True}

# ---------------- Generic CRUD helpers ----------------
def serialize(d: Dict[str, Any]) -> Dict[str, Any]:
    d.pop("_id", None)
    return d

async def list_collection(coll, query: Dict = None, sort_key: str = "created_at", limit: int = 5000):
    cursor = coll.find(query or {}, {"_id": 0}).sort(sort_key, -1)
    return await cursor.to_list(limit)

# ---------------- Customers ----------------
@api.post("/customers")
async def create_customer(c: Customer, user=Depends(require_roles("admin", "manager", "sales", "accountant", "trial"))):
    doc = c.model_dump()
    doc["code"] = await gen_code("CUST", "customer")
    await db.customers.insert_one(doc)
    return serialize(doc)

@api.get("/customers")
async def list_customers(user=Depends(get_current_user)):
    return await list_collection(db.customers)

@api.put("/customers/{cid}")
async def update_customer(cid: str, c: Customer, user=Depends(require_roles("admin", "manager", "sales", "accountant"))):
    data = c.model_dump(); data.pop("id", None); data.pop("created_at", None)
    await db.customers.update_one({"id": cid}, {"$set": data})
    return {"ok": True}

# ---------------- Recycle bin (soft delete + restore) ----------------
RECYCLE_TITLE_FIELDS = ["code", "name", "part_number", "sku", "title", "id"]
async def _recycle(coll: str, label: str, doc, user):
    """Snapshot a document into recycle_bin before it is hard-deleted, so it can be restored."""
    if not doc:
        return
    snap = {k: v for k, v in doc.items() if k != "_id"}
    title = next((str(snap[f]) for f in RECYCLE_TITLE_FIELDS if snap.get(f)), snap.get("id", ""))
    await db.recycle_bin.insert_one({
        "id": new_id(), "coll": coll, "label": label, "title": title,
        "doc": snap, "deleted_at": now_iso(),
        "deleted_by": (user.get("name") or user.get("email", "")) if isinstance(user, dict) else "",
    })

@api.get("/recycle-bin")
async def list_recycle_bin(user=Depends(get_current_user)):
    return await db.recycle_bin.find({}, {"_id": 0, "doc": 0}).sort("deleted_at", -1).to_list(2000)

@api.post("/recycle-bin/{rid}/restore")
async def restore_recycled(rid: str, user=Depends(require_roles("admin", "manager"))):
    rec = await db.recycle_bin.find_one({"id": rid})
    if not rec:
        raise HTTPException(404, "Item not found in recycle bin")
    coll = rec.get("coll")
    doc = {k: v for k, v in (rec.get("doc") or {}).items() if k != "_id"}
    if doc.get("id") and await db[coll].find_one({"id": doc["id"]}):
        raise HTTPException(400, "A live record with this id already exists")
    entries_backup = doc.pop("_entries_backup", None)
    await db[coll].insert_one(doc)
    if entries_backup:   # registers carry their rows along with the template
        clean = [{k: v for k, v in e.items() if k != "_id"} for e in entries_backup]
        if clean:
            await db.register_entries.insert_many(clean)
    await db.recycle_bin.delete_one({"id": rid})
    return {"ok": True, "restored_to": coll}

@api.delete("/recycle-bin/{rid}")
async def purge_recycled(rid: str, user=Depends(require_roles("admin", "manager"))):
    await db.recycle_bin.delete_one({"id": rid})
    return {"ok": True}

@api.delete("/recycle-bin")
async def empty_recycle_bin(user=Depends(require_roles("admin"))):
    r = await db.recycle_bin.delete_many({})
    return {"deleted": r.deleted_count}

@api.delete("/customers/{cid}")
async def del_customer(cid: str, user=Depends(require_roles("admin", "manager"))):
    doc = await db.customers.find_one({"id": cid}, {"_id": 0})
    await _recycle("customers", "Customer", doc, user)
    await db.customers.delete_one({"id": cid})
    return {"ok": True}

# ---------------- Leads ----------------
@api.post("/leads")
async def create_lead(l: Lead, user=Depends(require_roles("admin", "manager", "sales", "trial"))):
    doc = l.model_dump()
    await db.leads.insert_one(doc)
    return serialize(doc)

@api.get("/leads")
async def list_leads(user=Depends(get_current_user)):
    return await list_collection(db.leads)

@api.put("/leads/{lid}")
async def update_lead(lid: str, l: Lead, user=Depends(require_roles("admin", "manager", "sales"))):
    # exclude_none: the marketplace fields (product, quantity, city, state) stay as they are when a
    # screen that doesn't know about them saves the lead.
    data = l.model_dump(exclude_none=True); data.pop("id", None); data.pop("created_at", None)
    await db.leads.update_one({"id": lid}, {"$set": data})
    return {"ok": True}

@api.delete("/leads/{lid}")
async def del_lead(lid: str, user=Depends(require_roles("admin", "manager", "sales"))):
    await db.leads.delete_one({"id": lid})
    return {"ok": True}

# ---------------- Suppliers ----------------
@api.post("/suppliers")
async def create_supplier(s: Supplier, user=Depends(require_roles("admin", "manager", "accountant", "trial"))):
    doc = s.model_dump()
    await db.suppliers.insert_one(doc)
    return serialize(doc)

@api.get("/suppliers")
async def list_suppliers(user=Depends(get_current_user)):
    return await list_collection(db.suppliers)

@api.put("/suppliers/{sid}")
async def update_supplier(sid: str, s: Supplier, user=Depends(require_roles("admin", "manager", "accountant"))):
    data = s.model_dump(); data.pop("id", None); data.pop("created_at", None)
    await db.suppliers.update_one({"id": sid}, {"$set": data})
    return {"ok": True}

@api.delete("/suppliers/{sid}")
async def del_supplier(sid: str, user=Depends(require_roles("admin", "manager", "accountant"))):
    doc = await db.suppliers.find_one({"id": sid}, {"_id": 0})
    await _recycle("suppliers", "Supplier", doc, user)
    await db.suppliers.delete_one({"id": sid})
    return {"ok": True}

# ---------------- Inventory ----------------
@api.post("/inventory/items")
async def create_item(it: InventoryItem, user=Depends(require_roles("admin", "manager", "trial"))):
    if await db.items.find_one({"sku": it.sku}):
        raise HTTPException(400, "SKU already exists")
    doc = it.model_dump()
    await db.items.insert_one(doc)
    return serialize(doc)

@api.get("/inventory/items")
async def list_items(user=Depends(get_current_user)):
    return await list_collection(db.items, sort_key="name")

@api.put("/inventory/items/{iid}")
async def update_item(iid: str, it: InventoryItem, user=Depends(require_roles("admin", "manager", "production", "accountant"))):
    data = it.model_dump(); data.pop("id", None); data.pop("created_at", None)
    await db.items.update_one({"id": iid}, {"$set": data})
    return {"ok": True}

@api.post("/inventory/items/bulk-update")
async def bulk_update_items(body: dict, user=Depends(require_roles("admin", "manager"))):
    """Update many items at once (price / stock / reorder / hsn / gst). Body: {updates:[{id, ...fields}]}."""
    updates = body.get("updates") or []
    allowed = {"name", "category", "uom", "unit_cost", "sale_price", "purchase_price", "reorder_level", "hsn", "gst_rate", "qty_on_hand"}
    n = 0
    for u in updates:
        iid = u.get("id")
        if not iid:
            continue
        data = {k: v for k, v in u.items() if k in allowed}
        if not data:
            continue
        await db.items.update_one({"id": iid}, {"$set": data})
        n += 1
    return {"updated": n}

@api.delete("/inventory/items/{iid}")
async def del_item(iid: str, user=Depends(require_roles("admin", "manager"))):
    doc = await db.items.find_one({"id": iid}, {"_id": 0})
    await _recycle("items", "Inventory Item", doc, user)
    await db.items.delete_one({"id": iid})
    return {"ok": True}

@api.get("/inventory/items/{iid}/ledger")
async def item_ledger(iid: str, user=Depends(get_current_user)):
    """Document-centric detail view for one item, backing the Items dual-pane drill-down (mirrors
    the /parties/{pid}/transactions pattern): merges StockMovement + StockAdjustment (both keyed on
    item_id) into one Type/Number/Date/Quantity/Price-per-Unit/Status list, newest first, plus a
    read-only "used in BOM(s)" summary. BOM linkage is discovered by querying db.boms where any
    line's item_id matches (there is no reverse-reference field stored on the item itself) — an item
    with no BOM matches simply gets an empty list back, never an error, since most raw/consumable
    items are never used in an assembly."""
    item = await db.items.find_one({"id": iid}, {"_id": 0})
    if not item:
        raise HTTPException(404, "Item not found")

    rows = []
    for m in await db.movements.find({"item_id": iid}, {"_id": 0}).to_list(5000):
        qty = float(m.get("qty", 0) or 0)
        mtype = m.get("type")
        label = {"in": "Stock In", "out": "Stock Out", "adjust": "Adjustment",
                  "in_process": "In Process", "transfer": "Transfer"}.get(mtype, mtype or "Movement")
        rows.append({"type": label, "number": m.get("ref") or "", "date": m.get("created_at"),
                     "quantity": qty, "price_per_unit": float(item.get("unit_cost", 0) or 0),
                     "status": m.get("notes") or "", "doc_type": "movement", "id": m.get("id"),
                     "location": m.get("location"), "to_location": m.get("to_location")})
    for a in await db.stock_adjustments.find({"item_id": iid}, {"_id": 0}).to_list(5000):
        qty = float(a.get("qty", 0) or 0)
        rows.append({"type": "Adjustment", "number": a.get("code") or "", "date": a.get("created_at"),
                     "quantity": qty, "price_per_unit": float(a.get("at_price", item.get("unit_cost", 0)) or 0),
                     "status": a.get("reason") or "", "doc_type": "stock_adjustment", "id": a.get("id"),
                     "location": a.get("location")})
    rows.sort(key=lambda r: str(r.get("date") or ""), reverse=True)

    used_in_boms = []
    async for b in db.boms.find({"lines.item_id": iid}, {"_id": 0}):
        used_in_boms.append({"id": b.get("id"), "code": b.get("code"), "product_name": b.get("product_name"),
                              "revision": b.get("revision"), "bom_type": b.get("bom_type"),
                              "is_active": b.get("is_active")})

    return {
        "item": {"id": item.get("id"), "sku": item.get("sku"), "name": item.get("name"),
                  "category": item.get("category"), "uom": item.get("uom"),
                  "qty_on_hand": item.get("qty_on_hand", 0), "qty_in_process": item.get("qty_in_process", 0),
                  "qty_by_location": item.get("qty_by_location", {}), "reorder_level": item.get("reorder_level", 0),
                  "unit_cost": item.get("unit_cost", 0), "sale_price": item.get("sale_price", 0),
                  "purchase_price": item.get("purchase_price", 0), "hsn": item.get("hsn"),
                  "gst_rate": item.get("gst_rate"), "location": item.get("location")},
        "transactions": rows,
        "used_in_boms": used_in_boms,
    }

# ---------------------------------------------------------------------------
# Standard Parts Library endpoints
# ---------------------------------------------------------------------------
async def _ensure_part_lib_seeded():
    if await db.part_library.count_documents({}) == 0:
        await db.part_library.insert_many([dict(p) for p in STANDARD_PARTS_SEED])

@api.get("/part-library")
async def list_part_library(category: Optional[str] = None, q: Optional[str] = None, user=Depends(get_current_user)):
    await _ensure_part_lib_seeded()
    query = {}
    if category and category != "All":
        query["category"] = category
    rows = await list_collection(db.part_library, query=query, sort_key="name")
    if q:
        ql = q.lower()
        rows = [r for r in rows if ql in (r.get("name", "") + " " + r.get("standard", "") + " " + r.get("size", "") + " " + r.get("material", "")).lower()]
    rows.sort(key=lambda r: (r.get("category", ""), r.get("name", "")))
    return rows

@api.get("/part-library/categories")
async def part_library_categories(user=Depends(get_current_user)):
    return PART_LIB_CATEGORIES

@api.post("/part-library")
async def create_part_library(p: PartLibraryItem, user=Depends(require_roles("admin", "manager", "production", "design", "trial"))):
    p.seeded = False
    doc = p.model_dump()
    await db.part_library.insert_one(doc)
    return serialize(doc)

@api.put("/part-library/{pid}")
async def update_part_library(pid: str, p: PartLibraryItem, user=Depends(require_roles("admin", "manager", "production", "design"))):
    data = p.model_dump(); data.pop("id", None); data.pop("created_at", None); data.pop("seeded", None)
    await db.part_library.update_one({"id": pid}, {"$set": data})
    return {"ok": True}

@api.delete("/part-library/{pid}")
async def del_part_library(pid: str, user=Depends(require_roles("admin", "manager"))):
    doc = await db.part_library.find_one({"id": pid}, {"_id": 0})
    if doc:
        await _recycle("part_library", "Part Library Item", doc, user)
    await db.part_library.delete_one({"id": pid})
    return {"ok": True}

@api.post("/part-library/{pid}/to-inventory")
async def part_library_to_inventory(pid: str, body: Optional[dict] = None, user=Depends(require_roles("admin", "manager", "production", "design", "trial"))):
    """Create an inventory item from a library part. Optional body: {sku, qty_on_hand, location}."""
    p = await db.part_library.find_one({"id": pid}, {"_id": 0})
    if not p:
        raise HTTPException(404, "Part not found")
    body = body or {}
    sku = (body.get("sku") or "").strip()
    if not sku:
        base = "".join(ch for ch in (p.get("size") or p.get("name") or "PRT").upper() if ch.isalnum())[:10] or "PRT"
        sku = f"{p.get('category','STD')[:3].upper()}-{base}"
        n = 1
        while await db.items.find_one({"sku": sku}):
            n += 1; sku = f"{p.get('category','STD')[:3].upper()}-{base}-{n}"
    elif await db.items.find_one({"sku": sku}):
        raise HTTPException(400, "SKU already exists")
    qty = float(body.get("qty_on_hand") or 0)
    loc = (body.get("location") or "").strip()
    item = InventoryItem(
        sku=sku, name=p["name"], category="consumable" if p.get("category") == "Fastener" else "raw",
        uom=p.get("uom", "Nos"), qty_on_hand=qty, unit_cost=float(p.get("unit_cost") or 0),
        hsn=p.get("hsn", ""), gst_rate=float(p.get("gst_rate") or 18.0), location=loc,
        qty_by_location=({loc: qty} if loc and qty else {}),
    )
    doc = item.model_dump()
    await db.items.insert_one(doc)
    return serialize(doc)

# ---------------------------------------------------------------------------
# Admin: Reset Trial Data — hard-purge selected groups (for clean re-import).
# Protects system collections (users, settings, counters, ISO docs, registers,
# email accounts, etc.) — they can never be touched by this tool.
# ---------------------------------------------------------------------------
RESET_GROUPS = {
    "parties":    {"label": "Parties (Customers, Suppliers, Leads)",
                   "cols": ["customers", "suppliers", "leads"]},
    "inventory":  {"label": "Inventory items & stock movements",
                   "cols": ["items", "movements", "material_state_movements"]},
    "sales":      {"label": "Sales (Quotations, Sale Orders, Invoices, Proforma, Sale Returns, Payments-In, Credit Notes, Delivery Challans)",
                   "cols": ["quotations", "sale_orders", "invoices", "proforma_invoices", "sale_returns", "payments_in", "credit_notes", "delivery_challans"]},
    "purchase":   {"label": "Purchase (POs, Vendor Bills, Purchase Returns, Payments-Out, Expenses, Debit Notes)",
                   "cols": ["purchase_orders", "vendor_bills", "purchase_returns", "payments_out", "expenses", "debit_notes"]},
    "production": {"label": "Production (Work Orders, Operations, Job Cards, BOMs, Part Master, QC, NCR, CAPA, Job-Work-Out)",
                   "cols": ["work_orders", "wo_operations", "job_cards", "boms", "parts", "qc_inspections", "qc_reports", "ncrs", "capas", "job_work_out"]},
}
RESET_PROTECTED = {"users", "settings", "counters", "audit_logs", "email_accounts", "iso_documents",
                   "register_templates", "register_entries", "trial_requests", "recycle_bin",
                   "webhook_events", "machines", "instruments", "employees", "attendance"}

@api.get("/admin/reset-data/preview")
async def reset_data_preview(user=Depends(require_roles("admin"))):
    out = []
    for key, g in RESET_GROUPS.items():
        counts = {}
        total = 0
        for c in g["cols"]:
            n = await db[c].count_documents({})
            counts[c] = n
            total += n
        out.append({"key": key, "label": g["label"], "cols": g["cols"], "counts": counts, "total": total})
    return {"groups": out}

@api.post("/admin/reset-data")
async def reset_data(body: dict, user=Depends(require_roles("admin"))):
    """Hard-purge chosen groups. Body: {groups:[...], confirm:"RESET"}. Irreversible."""
    if (body or {}).get("confirm") != "RESET":
        raise HTTPException(400, "Confirmation text must be exactly RESET")
    groups = (body or {}).get("groups") or []
    if not groups:
        raise HTTPException(400, "No groups selected")
    deleted = {}
    cols_done = set()
    for key in groups:
        g = RESET_GROUPS.get(key)
        if not g:
            continue
        for c in g["cols"]:
            if c in RESET_PROTECTED or c in cols_done:
                continue
            res = await db[c].delete_many({})
            deleted[c] = res.deleted_count
            cols_done.add(c)
    # also clear recycle-bin entries for the wiped collections so nothing lingers
    if cols_done:
        await db.recycle_bin.delete_many({"collection": {"$in": list(cols_done)}})
    try:
        await db.audit_logs.insert_one({
            "id": new_id(), "action": "reset_trial_data", "by_user": (user or {}).get("email", ""),
            "groups": groups, "deleted": deleted, "created_at": now_iso(),
        })
    except Exception:
        pass
    return {"ok": True, "deleted": deleted, "total": sum(deleted.values())}

@api.post("/admin/seed-sample")
async def seed_sample_data(body: Optional[dict] = None, user=Depends(require_roles("admin"))):
    """Insert a coherent SAMPLE dataset (realistic items/HSN, fictional parties) across
    sales, purchase, payments, orders & expenses so every screen can be verified. Idempotent
    unless force=true. All docs carry seeded_demo=True."""
    body = body or {}
    if not body.get("force") and await db.invoices.count_documents({}) > 0:
        raise HTTPException(400, "ERP already has invoices. Pass force=true to seed anyway, or Reset first.")
    from datetime import timedelta as _td
    D = lambda days: (datetime.utcnow().date() - _td(days=days)).isoformat()
    tag = {"seeded_demo": True}

    def line(desc, code, hsn, qty, unit, rate, gst):
        return {"description": desc, "item_code": code, "hsn": hsn, "qty": qty, "unit": unit,
                "rate": rate, "discount_pct": 0, "discount_amount": 0, "gst_rate": gst}

    def amt(l):
        a = float(l["qty"]) * float(l["rate"]); a -= a * float(l.get("discount_pct", 0)) / 100; a -= float(l.get("discount_amount", 0))
        return a if a > 0 else 0

    def totals(lines, itype, inter, round_off=0):
        sub = sum(amt(l) for l in lines)
        tax = sum(amt(l) * float(l["gst_rate"]) / 100 for l in lines) if itype == "gst" else 0.0
        out = {"subtotal": round(sub, 2), "cgst": 0.0, "sgst": 0.0, "igst": 0.0, "gst_total": round(tax, 2), "total": round(sub + tax + round_off, 2)}
        if itype == "gst":
            if inter: out["igst"] = round(tax, 2)
            else: out["cgst"] = round(tax / 2, 2); out["sgst"] = round(tax / 2, 2)
        return out

    # ---- Items (real catalogue) ----
    items_spec = [
        ("ALU-ROD-50", "ROD ALU Ø50.8MM", "7604", "Kg", 533, 420, 18),
        ("HYD-ROD-80", "HYD CYL PISTON ROD 80MM", "7222", "Nos", 8870, 7000, 18),
        ("CAGE-SS304", "CAGE ARM - SS304", "8487", "Nos", 12760, 9500, 5),
        ("MS-PLT-16", "MS PLATE 600X600X16MM", "72082630", "Kg", 90, 70, 18),
        ("PEEK-FLAT", "PEEK FLAT 1240X62X25MM", "8483", "Nos", 38500, 31000, 5),
        ("BRASS-P8", "BRASS PIPE Ø8MM", "7412", "Mtr", 650, 480, 12),
        ("EN24-45", "ROUND BAR EN24 Ø45MM", "7228", "Kg", 225, 180, 18),
        ("MS-CH-100", "MS CHANNEL 100X50X6MM", "72163100", "Kg", 66, 52, 18),
        ("JOBWORK", "VMC Machining Job Work", "9988", "Nos", 5000, 0, 18),
        ("FREIGHT", "Freight", "9965", "Nos", 2000, 0, 18),
    ]
    items = []
    for sku, name, hsn, uom, sale, cost, gst in items_spec:
        it = {"id": new_id(), "sku": sku, "name": name, "category": "raw", "uom": uom,
              "qty_on_hand": 100, "qty_in_process": 0, "qty_by_location": {"Vatva": 60, "Santej": 40},
              "reorder_level": 10, "unit_cost": cost, "hsn": hsn, "gst_rate": gst, "location": "Vatva",
              "created_at": now_iso(), **tag}
        items.append(it)
    await db.items.insert_many([dict(i) for i in items])

    # ---- Customers (mix intra Gujarat / interstate / export) ----
    cust_spec = [
        ("Shakti Auto Components", "24ABCFS1234A1Z5", "Gujarat", False, "gst"),
        ("Anand Engineering Works", "24AAECA5678B1Z2", "Gujarat", False, "gst"),
        ("Deccan Hydraulics Pvt Ltd", "36AADCD9012C1Z8", "Telangana", True, "gst"),
        ("Northern Tooling Co", "06AAFCN3456D1Z1", "Haryana", True, "gst"),
        ("Surya Fabricators", "", "Gujarat", False, "non_gst"),
        ("Global Exports FZE", "", "Other Territory", True, "export"),
    ]
    customers = []
    for nm, gstin, state, inter, itype in cust_spec:
        customers.append({"id": new_id(), "name": nm, "gstin": gstin, "address": state,
                          "phone": "90000000" + str(10 + len(customers)), "email": "", "customer_type": "repeat",
                          "orders_count": 0, "created_at": now_iso(), "_state": state, "_inter": inter, "_itype": itype, **tag})
    await db.customers.insert_many([{k: v for k, v in c.items() if not k.startswith("_")} for c in customers])

    # ---- Suppliers ----
    sup_spec = [
        ("Maruti Steel Traders", "24AAACM1111E1Z3", "Gujarat", False),
        ("Bombay Alloys & Metals", "27AABCB2222F1Z9", "Maharashtra", True),
        ("Sanghvi Hardware", "24AAGFS3333G1Z7", "Gujarat", False),
    ]
    suppliers = []
    for nm, gstin, state, inter in sup_spec:
        suppliers.append({"id": new_id(), "name": nm, "gstin": gstin, "address": state,
                          "phone": "98000000" + str(10 + len(suppliers)), "email": "", "created_at": now_iso(),
                          "_state": state, "_inter": inter, **tag})
    await db.suppliers.insert_many([{k: v for k, v in s.items() if not k.startswith("_")} for s in suppliers])

    I = {i["sku"]: i for i in items}
    sale_price = {sku: sp for (sku, _n, _h, _u, sp, _c, _g) in items_spec}
    def SL(sku, qty):
        it = I[sku]; return line(it["name"], sku, it["hsn"], qty, it["uom"], sale_price[sku], it["gst_rate"])

    # ---- Sale Invoices ----
    inv_plan = [
        ("DEMO/26-0001", 0, [("HYD-ROD-80", 4), ("FREIGHT", 1)], 22),
        ("DEMO/26-0002", 1, [("MS-PLT-16", 120), ("MS-CH-100", 80)], 18),
        ("DEMO/26-0003", 2, [("CAGE-SS304", 6)], 14),     # interstate, 5%
        ("DEMO/26-0004", 3, [("EN24-45", 200), ("JOBWORK", 3)], 10),  # interstate 18%
        ("DEMO/26-0005", 0, [("BRASS-P8", 50)], 7),
        ("DEMO/26-0006", 1, [("ALU-ROD-50", 90)], 30),    # older -> overdue
        ("DEMO/26-0007", 4, [("MS-PLT-16", 60)], 5),      # non-GST customer
        ("DEMO/26-0008", 5, [("PEEK-FLAT", 2)], 12),      # export
    ]
    invoices = []
    for code, ci, lns, ago in inv_plan:
        c = customers[ci]; itype = c["_itype"]; inter = c["_inter"]
        lines = [SL(sku, q) for sku, q in lns]
        t = totals(lines, itype, inter)
        inv = {"id": new_id(), "code": code, "customer_id": c["id"], "customer_name": c["name"],
               "customer_gstin": c["gstin"], "place_of_supply": c["_state"], "is_interstate": inter,
               "invoice_type": itype, "date": D(ago), "due_date": D(ago - 30), "lines": lines,
               "round_off": 0, "tds": 0, "status": "sent", "godown": "Vatva", "created_at": now_iso(), **t, **tag}
        invoices.append(inv)
    await db.invoices.insert_many([dict(i) for i in invoices])

    # ---- Purchase Bills ----
    bill_plan = [
        ("BILL-MS-7781", 0, [("MS-PLT-16", 300), ("MS-CH-100", 150)], 20),
        ("BILL-ALY-552", 1, [("HYD-ROD-80", 5)], 16),       # interstate
        ("BILL-HW-1043", 2, [("BRASS-P8", 100), ("EN24-45", 250)], 9),
        ("BILL-MS-7802", 0, [("ALU-ROD-50", 120)], 6),
        ("BILL-ALY-560", 1, [("PEEK-FLAT", 2)], 3),         # interstate 5%
    ]
    bills = []
    for code, si, lns, ago in bill_plan:
        s = suppliers[si]; inter = s["_inter"]
        lines = [line(I[sku]["name"], sku, I[sku]["hsn"], q, I[sku]["uom"], I[sku]["unit_cost"], I[sku]["gst_rate"]) for sku, q in lns]
        t = totals(lines, "gst", inter)
        bills.append({"id": new_id(), "code": code, "supplier_id": s["id"], "supplier_name": s["name"],
                      "supplier_gstin": s["gstin"], "place_of_supply": s["_state"], "is_interstate": inter,
                      "date": D(ago), "due_date": D(ago - 30), "lines": lines, "round_off": 0,
                      "status": "unpaid", "created_at": now_iso(), **t, **tag})
    await db.vendor_bills.insert_many([dict(b) for b in bills])

    # ---- Payments In (with allocations -> bill-to-bill) ----
    def alloc(doc, amount, dtype="invoice"):
        return {"document_id": doc["id"], "document_code": doc["code"], "document_type": dtype, "amount": round(amount, 2)}
    pays_in = []
    # full settle inv1; partial inv2; full inv3
    plan_in = [(invoices[0], invoices[0]["total"], 20), (invoices[1], round(invoices[1]["total"] * 0.5, 2), 15), (invoices[2], invoices[2]["total"], 12)]
    for inv, amount, ago in plan_in:
        c = next(x for x in customers if x["id"] == inv["customer_id"])
        pays_in.append({"id": new_id(), "code": f"PMT-IN-{len(pays_in)+1:04d}", "party_id": c["id"], "party_name": c["name"],
                        "date": D(ago), "amount": amount, "allocated_amount": amount, "payment_type": "Bank Transfer",
                        "bank_name": "IndusInd", "allocations": [alloc(inv, amount)],
                        "status": "Used" if abs(amount - inv["total"]) < 0.01 else "Partially Used", "created_at": now_iso(), **tag})
    await db.payments_in.insert_many([dict(p) for p in pays_in])

    # ---- Payments Out ----
    pays_out = []
    plan_out = [(bills[0], bills[0]["total"], 18), (bills[2], round(bills[2]["total"] * 0.6, 2), 7)]
    for b, amount, ago in plan_out:
        s = next(x for x in suppliers if x["id"] == b["supplier_id"])
        pays_out.append({"id": new_id(), "code": f"PMT-OUT-{len(pays_out)+1:04d}", "party_id": s["id"], "party_name": s["name"],
                         "date": D(ago), "amount": amount, "allocated_amount": amount, "payment_type": "Bank Transfer",
                         "bank_name": "IndusInd", "allocations": [alloc(b, amount, "vendor_bill")],
                         "status": "Used" if abs(amount - b["total"]) < 0.01 else "Partially Used", "created_at": now_iso(), **tag})
    await db.payments_out.insert_many([dict(p) for p in pays_out])

    # ---- A Quotation, Proforma, Sale Order, Purchase Order, Expenses ----
    c0, c1 = customers[0], customers[1]; s0 = suppliers[0]
    q_lines = [SL("HYD-ROD-80", 4)]; qt = totals(q_lines, "gst", False)
    await db.quotations.insert_one({"id": new_id(), "code": "QT-26-0001", "customer_id": c0["id"], "customer_name": c0["name"],
        "customer_gstin": c0["gstin"], "place_of_supply": "Gujarat", "is_interstate": False, "date": D(25),
        "lines": q_lines, "status": "sent", "created_at": now_iso(), **qt, **tag})
    pf_lines = [SL("CAGE-SS304", 6)]; pft = totals(pf_lines, "gst", True)
    await db.proforma_invoices.insert_one({"id": new_id(), "code": "PI-26-0001", "customer_id": customers[2]["id"], "customer_name": customers[2]["name"],
        "customer_gstin": customers[2]["gstin"], "place_of_supply": "Telangana", "is_interstate": True, "date": D(20),
        "lines": pf_lines, "status": "sent", "created_at": now_iso(), **pft, **tag})
    so_lines = [SL("EN24-45", 150)]; sot = totals(so_lines, "gst", False)
    await db.sale_orders.insert_one({"id": new_id(), "code": "SO-26-0001", "customer_id": c1["id"], "customer_name": c1["name"],
        "customer_gstin": c1["gstin"], "place_of_supply": "Gujarat", "is_interstate": False, "date": D(18),
        "lines": so_lines, "status": "confirmed", "created_at": now_iso(), **sot, **tag})
    po_lines = [line(I["MS-PLT-16"]["name"], "MS-PLT-16", I["MS-PLT-16"]["hsn"], 500, "Kg", I["MS-PLT-16"]["unit_cost"], 18)]
    pot = totals(po_lines, "gst", False)
    await db.purchase_orders.insert_one({"id": new_id(), "code": "PO-26-0001", "supplier_id": s0["id"], "supplier_name": s0["name"],
        "supplier_gstin": s0["gstin"], "place_of_supply": "Gujarat", "is_interstate": False, "date": D(15),
        "lines": po_lines, "status": "sent", "created_at": now_iso(), **pot, **tag})
    await db.expenses.insert_many([
        {"id": new_id(), "code": "EXP-0001", "category": "Power & Fuel", "party_name": "Torrent Power", "date": D(12),
         "amount": 28500, "total": 28500, "notes": "Electricity - Vatva", "created_at": now_iso(), **tag},
        {"id": new_id(), "code": "EXP-0002", "category": "Consumables", "party_name": "Local Hardware", "date": D(6),
         "amount": 7400, "total": 7400, "notes": "Cutting tools & inserts", "created_at": now_iso(), **tag},
    ])

    return {"ok": True, "seeded": {
        "items": len(items), "customers": len(customers), "suppliers": len(suppliers),
        "invoices": len(invoices), "vendor_bills": len(bills), "payments_in": len(pays_in),
        "payments_out": len(pays_out), "quotations": 1, "proforma": 1, "sale_orders": 1,
        "purchase_orders": 1, "expenses": 2,
    }}

# ===========================================================================
# Bank & Cash Accounts  +  Document Masters  (Vyapar full-replacement modules)
# ===========================================================================
class FinAccount(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=new_id)
    name: str
    type: Literal["bank", "cash"] = "bank"
    opening_balance: float = 0
    opening_date: Optional[str] = ""
    bank_name: Optional[str] = ""
    account_no: Optional[str] = ""
    ifsc: Optional[str] = ""
    upi: Optional[str] = ""
    is_default: bool = False
    created_at: str = Field(default_factory=now_iso)

async def _ensure_accounts_seeded():
    if await db.fin_accounts.count_documents({}) == 0:
        await db.fin_accounts.insert_one(FinAccount(name="Cash", type="cash", is_default=True).model_dump())

def _acct_matches(p, acct):
    return p.get("account_id") == acct["id"] or (p.get("bank_name") and p.get("bank_name") == acct.get("name")) \
        or (acct.get("type") == "cash" and (p.get("payment_type") == "Cash") and not p.get("account_id") and not p.get("bank_name"))

async def _account_balance(acct):
    pin = await db.payments_in.find({}, {"_id": 0}).to_list(50000)
    pout = await db.payments_out.find({}, {"_id": 0}).to_list(50000)
    bal = float(acct.get("opening_balance", 0))
    for p in pin:
        if _acct_matches(p, acct): bal += float(p.get("amount", 0))
    for p in pout:
        if _acct_matches(p, acct): bal -= float(p.get("amount", 0))
    return round(bal, 2)

@api.get("/accounts")
async def list_accounts(user=Depends(get_current_user)):
    await _ensure_accounts_seeded()
    accts = await list_collection(db.fin_accounts, sort_key="name")
    for a in accts:
        a["balance"] = await _account_balance(a)
    return accts

@api.post("/accounts")
async def create_account(a: FinAccount, user=Depends(require_roles("admin", "accountant", "ca", "trial"))):
    doc = a.model_dump()
    if doc.get("is_default"):
        await db.fin_accounts.update_many({}, {"$set": {"is_default": False}})
    await db.fin_accounts.insert_one(doc)
    return serialize(doc)

@api.put("/accounts/{aid}")
async def update_account(aid: str, a: FinAccount, user=Depends(require_roles("admin", "accountant", "ca"))):
    data = a.model_dump(); data.pop("id", None); data.pop("created_at", None)
    if data.get("is_default"):
        await db.fin_accounts.update_many({}, {"$set": {"is_default": False}})
    await db.fin_accounts.update_one({"id": aid}, {"$set": data})
    return {"ok": True}

@api.delete("/accounts/{aid}")
async def delete_account(aid: str, user=Depends(require_roles("admin", "manager"))):
    doc = await db.fin_accounts.find_one({"id": aid}, {"_id": 0})
    if doc:
        await _recycle("fin_accounts", "Account", doc, user)
    await db.fin_accounts.delete_one({"id": aid})
    return {"ok": True}

@api.get("/accounts/{aid}/ledger")
async def account_ledger(aid: str, date_from: str = "", date_to: str = "", user=Depends(get_current_user)):
    acct = await db.fin_accounts.find_one({"id": aid}, {"_id": 0})
    if not acct:
        raise HTTPException(404, "Account not found")
    pin = await db.payments_in.find({}, {"_id": 0}).to_list(50000)
    pout = await db.payments_out.find({}, {"_id": 0}).to_list(50000)
    rows = []
    for p in pin:
        if _acct_matches(p, acct):
            rows.append({"date": _date10(p.get("date")), "ref": p.get("code", ""), "particulars": p.get("party_name", ""),
                         "mode": p.get("payment_type", ""), "credit": float(p.get("amount", 0)), "debit": 0})
    for p in pout:
        if _acct_matches(p, acct):
            rows.append({"date": _date10(p.get("date")), "ref": p.get("code", ""), "particulars": p.get("party_name", ""),
                         "mode": p.get("payment_type", ""), "credit": 0, "debit": float(p.get("amount", 0))})
    if date_from: rows = [r for r in rows if r["date"] >= date_from]
    if date_to: rows = [r for r in rows if r["date"] <= date_to]
    rows.sort(key=lambda r: r["date"])
    bal = float(acct.get("opening_balance", 0))
    for r in rows:
        bal += r["credit"] - r["debit"]; r["balance"] = round(bal, 2)
    return {"account": acct, "opening_balance": float(acct.get("opening_balance", 0)), "rows": rows, "closing_balance": round(bal, 2)}

@api.get("/cheques")
async def cheque_register(user=Depends(get_current_user)):
    out = []
    for coll, kind in (("payments_in", "in"), ("payments_out", "out")):
        for p in await db[coll].find({"payment_type": "Cheque"}, {"_id": 0}).to_list(20000):
            out.append({"id": p.get("id"), "coll": coll, "direction": kind, "code": p.get("code", ""),
                        "date": _date10(p.get("date")), "party": p.get("party_name", ""), "amount": float(p.get("amount", 0)),
                        "ref_no": p.get("ref_no", ""), "bank_name": p.get("bank_name", ""),
                        "cheque_status": p.get("cheque_status", "Pending")})
    out.sort(key=lambda r: r["date"], reverse=True)
    return out

@api.put("/cheques/{coll}/{pid}/status")
async def update_cheque_status(coll: str, pid: str, body: dict,
                               user=Depends(require_roles("admin", "accountant"))):
    # Marking a cheque cleared/bounced moves money in the books — accounts or admin only.
    if coll not in ("payments_in", "payments_out"):
        raise HTTPException(400, "Bad collection")
    status = (body or {}).get("cheque_status")
    if status not in ("Pending", "Cleared", "Bounced"):
        raise HTTPException(400, "Bad status")
    await db[coll].update_one({"id": pid}, {"$set": {"cheque_status": status}})
    return {"ok": True}

# ---------------- Bank statements ----------------
# Upload a bank statement against a FinAccount, parse every line, and show where the money went.
#
# This deliberately does NOT touch the ledger. Nothing here creates a payment, an expense or a
# journal entry — it is a read-only lens over what the bank says happened. A statement is an
# outside document that can be mis-parsed; letting a mis-read row write into the books would be
# the worst kind of bug to find later. Matching these rows against payments-in/out is a separate
# feature and a separate decision.
#
# pandas / openpyxl / pdfplumber are imported lazily inside the parser rather than at module
# scope: if one is ever missing from the image, this one endpoint returns a clear 503 instead of
# the whole ERP failing to boot.

BANK_TXN_CATEGORIES = [
    "Revenue/Income", "Vendor & Supplier Payments", "Salaries & Staff", "Rent & Utilities",
    "EMI & Loan Payments", "Bank Charges & Fees", "Subscriptions & Software", "Travel & Fuel",
    "Food & Entertainment", "Taxes & Statutory", "Personal Withdrawals", "Cash Withdrawals",
    "Transfers (self)", "Unclear",
]

# Keyword -> category, matched against the lowercased narration. Longest keyword wins, so
# "credit card" beats "credit". Anything matching nothing stays "Unclear" ON PURPOSE: a money
# report is worthless if a category was a guess, so unmatched rows are surfaced for a human to
# label rather than quietly bucketed to make the pie chart look complete.
BANK_CATEGORY_KEYWORDS = {
    "salary": "Salaries & Staff", "payroll": "Salaries & Staff", "wages": "Salaries & Staff",
    "pf ": "Salaries & Staff", "esic": "Salaries & Staff", "gratuity": "Salaries & Staff",
    "rent": "Rent & Utilities", "electricity": "Rent & Utilities", "torrent power": "Rent & Utilities",
    "gebnet": "Rent & Utilities", "water bill": "Rent & Utilities", "gas bill": "Rent & Utilities",
    "broadband": "Rent & Utilities", "jio": "Rent & Utilities", "airtel": "Rent & Utilities",
    "vodafone": "Rent & Utilities", "bsnl": "Rent & Utilities",
    "emi": "EMI & Loan Payments", "loan": "EMI & Loan Payments", "lease": "EMI & Loan Payments",
    "hdfc ltd": "EMI & Loan Payments", "bajaj fin": "EMI & Loan Payments",
    "int.pd": "EMI & Loan Payments", "interest paid": "EMI & Loan Payments",
    "chrg": "Bank Charges & Fees", "charge": "Bank Charges & Fees", "chgs": "Bank Charges & Fees",
    "gst on": "Bank Charges & Fees", "sms alert": "Bank Charges & Fees", "amc": "Bank Charges & Fees",
    "annual fee": "Bank Charges & Fees", "penalty": "Bank Charges & Fees",
    "min bal": "Bank Charges & Fees", "neft chg": "Bank Charges & Fees",
    "rtgs chg": "Bank Charges & Fees", "imps chg": "Bank Charges & Fees",
    "aws": "Subscriptions & Software", "google": "Subscriptions & Software",
    "microsoft": "Subscriptions & Software", "adobe": "Subscriptions & Software",
    "zoho": "Subscriptions & Software", "tally": "Subscriptions & Software",
    "razorpay": "Subscriptions & Software", "godaddy": "Subscriptions & Software",
    "hostinger": "Subscriptions & Software", "railway": "Subscriptions & Software",
    "vercel": "Subscriptions & Software", "openai": "Subscriptions & Software",
    "anthropic": "Subscriptions & Software", "subscription": "Subscriptions & Software",
    "petrol": "Travel & Fuel", "diesel": "Travel & Fuel", "fuel": "Travel & Fuel",
    "hpcl": "Travel & Fuel", "iocl": "Travel & Fuel", "bpcl": "Travel & Fuel",
    "indian oil": "Travel & Fuel", "uber": "Travel & Fuel", "ola": "Travel & Fuel",
    "irctc": "Travel & Fuel", "makemytrip": "Travel & Fuel", "indigo": "Travel & Fuel",
    "toll": "Travel & Fuel", "fastag": "Travel & Fuel",
    "swiggy": "Food & Entertainment", "zomato": "Food & Entertainment",
    "restaurant": "Food & Entertainment", "cafe": "Food & Entertainment",
    "hotel": "Food & Entertainment", "netflix": "Food & Entertainment",
    "spotify": "Food & Entertainment", "bookmyshow": "Food & Entertainment",
    "gst payment": "Taxes & Statutory", "gstin": "Taxes & Statutory", "gst challan": "Taxes & Statutory",
    "tds": "Taxes & Statutory", "advance tax": "Taxes & Statutory", "income tax": "Taxes & Statutory",
    "challan": "Taxes & Statutory", "profession tax": "Taxes & Statutory",
    "maintenance fee": "Bank Charges & Fees", "acct maintenance": "Bank Charges & Fees",
    "folio": "Bank Charges & Fees", "service charge": "Bank Charges & Fees",
    "personal": "Personal Withdrawals", "schoolfee": "Personal Withdrawals",
    "school fee": "Personal Withdrawals", "tuition": "Personal Withdrawals",
    "jewell": "Personal Withdrawals", "insurance prem": "Personal Withdrawals",
    "atm": "Cash Withdrawals", "cash wdl": "Cash Withdrawals", "cash withdrawal": "Cash Withdrawals",
    "self": "Transfers (self)", "own account": "Transfers (self)",
}
_BANK_KEYWORDS_SORTED = sorted(BANK_CATEGORY_KEYWORDS.items(), key=lambda kv: -len(kv[0]))


class BankStatement(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=new_id)
    account_id: str = ""
    account_name: str = ""
    file_name: str = ""
    source: str = "csv"              # csv | xlsx | pdf | pdf-ai
    period_from: str = ""
    period_to: str = ""
    opening_date: str = ""
    opening_balance: float = 0
    closing_balance: float = 0
    total_credit: float = 0
    total_debit: float = 0
    row_count: int = 0
    unclear_count: int = 0
    reconciled: bool = False
    reconcile_note: str = ""
    uploaded_by: str = ""
    created_at: str = Field(default_factory=now_iso)


class BankTxn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=new_id)
    statement_id: str = ""
    account_id: str = ""
    date: str = ""                   # ISO yyyy-mm-dd
    description: str = ""
    ref: str = ""
    counterparty: str = ""
    debit: float = 0
    credit: float = 0
    balance: Optional[float] = None
    category: str = "Unclear"
    # --- reconciliation ---
    # unmatched  : looked, found nothing yet
    # suggested  : the engine proposes a link, waiting on a human
    # approved   : a human confirmed it; the ERP record now carries bank_txn_id
    # suspense   : no party and no entry — needs classifying before it can be posted
    # ignored    : self transfers and the like, deliberately out of scope
    status: Literal["unmatched", "suggested", "approved", "suspense", "ignored"] = "unmatched"
    match_type: str = ""             # payment_in | payment_out | expense
    match_id: str = ""
    match_code: str = ""
    match_confidence: int = 0        # 0-100, why it was proposed
    match_reason: str = ""
    # --- settlement (one bank row answering several ERP payments) ---
    # A customer with one GST registration settles many invoices in a single transfer, so the
    # credit equals a SET of payments rather than any one of them. match_ids holds the whole set;
    # match_id stays populated with the first for anything that still reads a single link.
    match_ids: List[str] = Field(default_factory=list)
    match_codes: List[str] = Field(default_factory=list)
    settlement_total: float = 0      # what the matched set adds up to
    short_by: float = 0              # settlement_total - bank amount, when the payer deducted
    short_reason: str = ""           # "TDS 194Q @0.1%" | "rounding" | "" when unexplained
    party_id: str = ""
    party_type: str = ""             # customer | supplier
    party_name: str = ""
    approved_by: str = ""
    approved_at: str = ""


class BankRule(BaseModel):
    """A narration -> party link a human confirmed once, reused on later statements.

    Only ever SUGGESTS. A rule pre-fills the proposal so a repeat supplier arrives already
    matched, but the approval step is never skipped — a rule is a memory aid, not an authority.
    """
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=new_id)
    key: str = ""                    # normalised counterparty name from the narration
    sample_narration: str = ""
    party_id: str = ""
    party_type: str = ""
    party_name: str = ""
    category: str = ""
    hits: int = 0
    created_by: str = ""
    created_at: str = Field(default_factory=now_iso)


class BankStatementParseIn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    file_base64: str
    file_name: str = ""
    mime: str = ""
    account_id: str = ""
    # Optional manual override when auto-detection picks the wrong columns.
    column_map: Optional[Dict[str, str]] = None
    opening_balance: Optional[float] = None
    closing_balance: Optional[float] = None
    # The date the opening balance is AS OF, so successive uploads chain. The route has always
    # read this; the field was missing here, and extra="ignore" swallowed what the UI sent, so
    # every parse of a well-formed file died on AttributeError before it could return.
    opening_date: str = ""


class BankStatementCommitIn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    account_id: str
    file_name: str = ""
    source: str = "csv"
    opening_date: str = ""
    opening_balance: float = 0
    closing_balance: float = 0
    rows: List[Dict[str, Any]] = Field(default_factory=list)


def _bank_num(v) -> float:
    """Parse an amount out of a bank cell. Returns 0.0 for blanks and unparseable junk.

    Handles the shapes Indian statements actually use: '1,23,456.78', '1234.56 Dr', '(500.00)'
    for negatives, a bare '-' for empty, and stray currency symbols.
    """
    if v is None:
        return 0.0
    s = str(v).strip()
    if not s or s in {"-", "--", "nan", "NaN", "None"}:
        return 0.0
    neg = s.startswith("(") and s.endswith(")")
    s = re.sub(r"(?i)\b(dr|cr)\b", "", s)
    s = re.sub(r"[^0-9.\-]", "", s)
    if not s or s in {"-", "."}:
        return 0.0
    try:
        n = float(s)
    except Exception:
        return 0.0
    return -abs(n) if neg else n


def _bank_date(v) -> str:
    """Normalise a statement date to ISO. Indian statements are day-first; '' if unreadable.

    Real-world shapes this has to survive, all seen in one IndusInd export:
      "03 Nov 2026"          spaces, not separators — splitting on " " used to yield "03"
      "'03-NOV-26 13:35:40"  Excel's leading apostrophe, uppercase month, trailing time
      "01/06/2026"           the ordinary day-first case
    """
    if v is None:
        return ""
    s = str(v).strip().lstrip("'’\"").strip()
    if not s or s.lower() in {"nan", "none", "nat"}:
        return ""
    # Drop a trailing clock time ("03-NOV-26 13:35:40" / "2026-11-03T13:35")
    m = re.match(r"^(.*?)[ T]\d{1,2}:\d{2}", s)
    if m:
        s = m.group(1).strip()
    s = s.replace(".", "-").replace("/", "-").replace(" ", "-")
    # "NOV" -> "Nov" so %b matches regardless of the bank's capitalisation
    s = re.sub(r"[A-Za-z]+", lambda x: x.group(0).title(), s)
    for fmt in ("%d-%m-%Y", "%d-%m-%y", "%Y-%m-%d", "%d-%b-%Y", "%d-%b-%y",
                "%b-%d-%Y", "%d-%B-%Y", "%Y-%b-%d"):
        try:
            return datetime.strptime(s, fmt).strftime("%Y-%m-%d")
        except Exception:
            continue
    return ""


_BANK_COLS = {
    "date": {"date", "txndate", "transactiondate", "valuedate", "postingdate", "trandate"},
    "description": {"description", "narration", "particulars", "remarks", "transactiondetails",
                    "details", "transactionremarks", "transactiondescription", "paymentnarration"},
    "ref": {"ref", "refno", "referenceno", "chequeno", "chqrefno", "chqno", "chequerefno",
            "utrno", "transactionid", "refchequeno", "bankreference"},
    "debit": {"debit", "withdrawal", "withdrawalamt", "withdrawals", "debitamount",
              "withdrawalamount", "withdrawaldr", "paymentsdebit"},
    "credit": {"credit", "deposit", "depositamt", "deposits", "creditamount",
               "depositamount", "depositcr", "receiptscredit"},
    "balance": {"balance", "closingbalance", "runningbalance", "balanceamt", "availablebalance"},
    "amount": {"amount", "txnamount", "transactionamount"},
    "drcr": {"type", "drcr", "crdr", "transactiontype", "indicator", "debitcredit"},
}

# Headers that must NEVER be taken for a field, however well they otherwise match. Without this,
# IndusInd's "Debit_Account" (which holds the account NUMBER) wins the debit slot over the real
# "Debit" column, and "FromDate"/"Todate" (the statement period, identical on every row) win the
# date slot over the actual transaction date.
_BANK_COL_REJECT = {
    "date": ("fromdate", "todate", "from", "to", "printdate", "statementdate", "duedate"),
    "debit": ("account", "acct", "accountno", "ac"),
    "credit": ("account", "acct", "accountno", "ac"),
    "balance": ("account", "acct"),
    "amount": ("account", "acct"),
    "ref": ("account", "acct"),
}


def _bank_norm_header(h) -> str:
    return re.sub(r"[^a-z0-9]", "", str(h or "").lower())


def _bank_detect_columns(headers: List[Any]) -> Dict[str, Any]:
    """Map a statement's own column names onto our field names.

    Scored rather than first-match: a header is compared against every field and the best
    (field, column) pairs win. Exact beats contained beats prefix, and a longer matched name
    beats a shorter one — so "Payment_Narration" maps to description via "narration", while
    "Debit_Account" is rejected outright for debit because it names an account, not an amount.
    """
    cands = []       # (score, field, idx)
    for idx, h in enumerate(headers):
        n = _bank_norm_header(h)
        if not n:
            continue
        for field, names in _BANK_COLS.items():
            if any(bad in n for bad in _BANK_COL_REJECT.get(field, ())):
                continue
            best = 0
            for name in names:
                if n == name:
                    best = max(best, 1000)
                elif name in n and len(name) > 3:
                    best = max(best, 500 + len(name))
                elif n.startswith(name) and len(name) > 4:
                    best = max(best, 200 + len(name))
            if best:
                cands.append((best, field, idx))
    found: Dict[str, Any] = {}
    used = set()
    for score, field, idx in sorted(cands, key=lambda c: -c[0]):
        if field in found or idx in used:
            continue
        found[field] = idx
        used.add(idx)
    return found


def _bank_rows_from_table(table: List[List[Any]], column_map: Optional[Dict[str, str]] = None,
                          parties=None):
    """Turn a raw table (list of rows, first useful row = header) into normalised transactions.

    Banks put a preamble above the real header (account no, address, period), so the header row
    is found by scanning for the first row that yields both a date and a description column
    rather than assuming row 0.
    """
    header_idx, cols = -1, {}
    limit = min(len(table), 30)
    for i in range(limit):
        c = _bank_detect_columns(table[i])
        if "date" in c and ("description" in c or "ref" in c) and (
                "debit" in c or "credit" in c or "amount" in c):
            header_idx, cols = i, c
            break
    if header_idx < 0:
        return [], {}, "Could not find a header row with a date and an amount column."
    if column_map:
        hdr = table[header_idx]
        for field, colname in column_map.items():
            want = _bank_norm_header(colname)
            for idx, h in enumerate(hdr):
                if _bank_norm_header(h) == want:
                    cols[field] = idx
                    break

    def cell(row, field):
        i = cols.get(field)
        if i is None or i >= len(row):
            return ""
        v = row[i]
        return "" if v is None else v

    out = []
    for row in table[header_idx + 1:]:
        if not any(str(x or "").strip() for x in row):
            continue
        d = _bank_date(cell(row, "date"))
        if not d:
            continue          # totals rows, repeated headers, page footers
        debit = credit = 0.0
        if "debit" in cols or "credit" in cols:
            debit, credit = abs(_bank_num(cell(row, "debit"))), abs(_bank_num(cell(row, "credit")))
        elif "amount" in cols:
            amt = _bank_num(cell(row, "amount"))
            ind = str(cell(row, "drcr") or "").strip().lower()
            if ind.startswith("d") or ind in {"w", "withdrawal"}:
                debit = abs(amt)
            elif ind.startswith("c") or ind in {"d2", "deposit"}:
                credit = abs(amt)
            elif amt < 0:
                debit = abs(amt)
            else:
                credit = abs(amt)
        if debit == 0 and credit == 0:
            continue
        desc = str(cell(row, "description") or "").strip()
        bal = cell(row, "balance")
        out.append({
            "date": d,
            "description": desc,
            "ref": str(cell(row, "ref") or "").strip(),
            "debit": round(debit, 2),
            "credit": round(credit, 2),
            "balance": _bank_num(bal) if str(bal).strip() else None,
            "counterparty": _bank_counterparty(desc),
            "category": _bank_categorise(desc, debit, credit, parties),
        })
    headers = [str(x or "") for x in table[header_idx]]
    return out, {"header_row": header_idx, "columns": {k: headers[v] if v < len(headers) else ""
                                                       for k, v in cols.items()},
                 "available_columns": headers}, ""


# Reference tokens inside a narration: UTR numbers, IFSC codes, long digit strings. These are
# never the payee, so they are skipped when hunting for the counterparty name.
_BANK_REF_TOKEN = re.compile(r"^(?:[A-Z]{2,6}\d{6,}|\d{5,}|[A-Z]{4}0[A-Z0-9]{6}|[A-Z]{2,4}\d{2,}[A-Z]*)$", re.I)


def _bank_counterparty(desc: str) -> str:
    """Pull the other party's name out of a bank narration.

    Indian bank exports are slash-delimited codes, not prose:
        N/inv27/NYALKARAN INDU/INDBH03112846841/
        UPI/667242904542/DR/DSP /KKBK/673365212kotak/DSP WORKS
        N/IN42630258641973/ICIC0SF0002/HIGHLY ELECTRICAL A/PPLIANCES INDIA PVT LTD/...
    The name is in there; the surrounding fields are UTRs, IFSCs and invoice refs. Banks also
    truncate a long name at a fixed width and spill the rest into the next field, which is why
    adjacent all-caps fragments are rejoined.
    """
    s = (desc or "").strip()
    if not s:
        return ""
    parts = [p.strip() for p in s.split("/") if p.strip()]
    if len(parts) < 2:
        return ""
    idx, cands = [], []
    for i, p in enumerate(parts[1:], start=1):
        if _BANK_REF_TOKEN.match(p.replace(" ", "")):
            continue
        letters = sum(ch.isalpha() for ch in p)
        if letters < 3 or letters / max(len(p), 1) < 0.5:
            continue
        idx.append(i); cands.append(p)
    if not cands:
        return ""
    best_i = max(range(len(cands)), key=lambda k: sum(ch.isalpha() for ch in cands[k]))
    name = cands[best_i]
    # Rejoin a name the bank chopped across two consecutive fields.
    if best_i > 0 and idx[best_i] == idx[best_i - 1] + 1:
        prev = cands[best_i - 1]
        if len(prev) >= 15 and prev.upper() == prev and name.upper() == name:
            name = prev + name
    return re.sub(r"\s+", " ", name).strip()[:60]


_BANK_NAME_NOISE = re.compile(r"\b(PVT|PRIVATE|LTD|LIMITED|LLP|INC|CO|COMPANY|AND|THE)\b", re.I)


def _bank_name_key(n: str) -> str:
    """Normalise a party name for matching — banks truncate and punctuate inconsistently.

    Bracketed text goes first. A master is kept per GST registration, so the same customer is
    several records distinguished by a branch suffix — "ASTRAL LIMITED (Dholka)". Keeping that
    suffix normalises to ASTRALDHOLKA while the bank's truncation gives ASTRALLIMITE, and neither
    is a prefix of the other, so the real customer on the account never matched at all. The
    location belongs to the record, not to the identity; PAN tells the plants apart later.
    """
    n = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", (n or "").upper())
    n = _BANK_NAME_NOISE.sub(" ", n)
    return re.sub(r"[^A-Z0-9]", "", n)


def _bank_match_party(name: str, keys) -> bool:
    """True if this narration name matches a known party. Either may be the truncated one."""
    k = _bank_name_key(name)
    if len(k) < 5:
        return False
    for pk in keys:
        if len(pk) < 5:
            continue
        if k == pk or k.startswith(pk) or pk.startswith(k):
            return True
    return False


def _bank_categorise(desc: str, debit: float, credit: float, parties=None) -> str:
    """Categorise one row. Unmatched -> 'Unclear'; never a guess to fill the table.

    `parties` is {"suppliers": set_of_keys, "customers": set_of_keys} from the ERP's own masters.
    Matching the payee against people you actually trade with beats any keyword list: IndusInd
    writes "N/inv27/NYALKARAN INDU/..." with no word a keyword list could catch, but the name is
    right there and it is in the supplier master.
    """
    d = (desc or "").lower()
    if not d:
        return "Unclear"
    parties = parties or {}
    who = _bank_counterparty(desc)

    # Self transfers first — these are not spending at all and would otherwise look like a vendor.
    if any(k in d for k in ("internalbanktran", "trf to", "self", "own account")):
        return "Transfers (self)"

    for kw, cat in _BANK_KEYWORDS_SORTED:
        if kw in d:
            # A credit that matched an expense keyword is a refund/reversal, not that expense.
            if credit > 0 and cat not in ("Revenue/Income", "Transfers (self)"):
                return "Unclear"
            return cat

    if who:
        if credit > 0 and _bank_match_party(who, parties.get("customers") or ()):
            return "Revenue/Income"
        if debit > 0 and _bank_match_party(who, parties.get("suppliers") or ()):
            return "Vendor & Supplier Payments"

    # "N/" is how NEFT appears in IndusInd exports — the literal word "neft" never shows up.
    neft_like = d.startswith("n/") or any(k in d for k in ("neft", "rtgs", "ecs", "ach"))
    if credit > 0:
        if neft_like or any(k in d for k in ("imps", "upi", "chq", "cheque", "clg", "inward", "deposit")):
            return "Revenue/Income"
        return "Unclear"
    # NEFT/RTGS out of a business account are the B2B rails, so vendor is a fair default.
    # UPI and IMPS deliberately are NOT: they mix suppliers with school fees and jewellers, and
    # calling all of it "vendor payments" buries the personal spending this report exists to
    # surface. Unmatched UPI stays Unclear for a human to label.
    if neft_like:
        return "Vendor & Supplier Payments"
    return "Unclear"


def _bank_parse_bytes(blob: bytes, name: str, mime: str, column_map=None, parties=None):
    """Parse CSV/XLSX/PDF bytes into rows. Returns (rows, meta, error). Runs off the event loop."""
    lname = (name or "").lower()
    is_excel = lname.endswith((".xlsx", ".xls", ".xlsm")) or "excel" in mime or "spreadsheet" in mime
    is_pdf = lname.endswith(".pdf") or "pdf" in mime
    if is_excel:
        try:
            import pandas as pd
        except Exception:
            return [], {}, "Excel parsing is unavailable on the server (pandas missing)."
        try:
            df = pd.read_excel(io.BytesIO(blob), header=None, dtype=str)
        except Exception as e:
            return [], {}, f"Could not read the Excel file: {e}"
        table = df.where(df.notna(), "").values.tolist()
        rows, meta, err = _bank_rows_from_table(table, column_map, parties)
        meta["source"] = "xlsx"
        return rows, meta, err
    if is_pdf:
        try:
            import pdfplumber
        except Exception:
            return [], {}, "PDF parsing is unavailable on the server (pdfplumber missing)."
        table: List[List[Any]] = []
        try:
            with pdfplumber.open(io.BytesIO(blob)) as pdf:
                for page in pdf.pages:
                    for t in (page.extract_tables() or []):
                        table.extend(t)
        except Exception as e:
            return [], {}, f"Could not read the PDF: {e}"
        if len(table) >= 3:
            rows, meta, err = _bank_rows_from_table(table, column_map, parties)
            if rows:
                meta["source"] = "pdf"
                return rows, meta, err
        return [], {"source": "pdf", "needs_ai": True}, "NO_TABLE"
    # default: CSV / text
    for enc in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            text = blob.decode(enc)
            break
        except Exception:
            text = ""
    if not text:
        return [], {}, "Could not decode the file as text. Try the Excel or PDF export instead."
    try:
        dialect = csv.Sniffer().sniff(text[:4000], delimiters=",;\t|")
        reader = csv.reader(io.StringIO(text), dialect)
    except Exception:
        reader = csv.reader(io.StringIO(text))
    table = [r for r in reader]
    rows, meta, err = _bank_rows_from_table(table, column_map, parties)
    meta["source"] = "csv"
    return rows, meta, err


BANK_STMT_AI_PROMPT = (
    "This is a bank statement. Extract EVERY transaction row as strict JSON, no prose, no markdown.\n"
    'Return {"opening_balance": number|null, "closing_balance": number|null, "rows": [...]} where each row is\n'
    '{"date":"YYYY-MM-DD","description":"...","ref":"","debit":0,"credit":0,"balance":null}.\n'
    "Rules: money OUT goes in debit, money IN goes in credit, never both on one row. Strip commas from\n"
    "numbers. Dates are day-first (Indian format). If a row is unreadable, omit it rather than guessing.\n"
    "Do not invent, round or total anything — copy the figures exactly as printed."
)


async def _bank_parse_pdf_ai(blob: bytes):
    """Fall back to Claude vision for PDFs whose tables will not extract (scanned/flattened)."""
    if not ANTHROPIC_API_KEY:
        raise HTTPException(503, "This PDF has no extractable table and AI reading is not configured. "
                                 "Set ANTHROPIC_API_KEY, or upload the CSV/Excel export instead.")
    b64 = base64.b64encode(blob).decode()
    body = {"model": QC_VISION_MODEL, "max_tokens": 8000,
            "messages": [{"role": "user", "content": [
                {"type": "document", "source": {"type": "base64", "media_type": "application/pdf", "data": b64}},
                {"type": "text", "text": BANK_STMT_AI_PROMPT}]}]}
    headers = {"x-api-key": ANTHROPIC_API_KEY, "anthropic-version": "2023-06-01",
               "content-type": "application/json"}
    try:
        async with httpx.AsyncClient(timeout=180) as cx:
            r = await cx.post(f"{ANTHROPIC_BASE_URL}/v1/messages", json=body, headers=headers)
    except Exception as e:
        raise HTTPException(502, f"Could not reach the AI reader: {e}")
    if r.status_code >= 400:
        raise HTTPException(502, f"AI reader error {r.status_code}: {r.text[:300]}")
    text = "".join(b.get("text", "") for b in r.json().get("content", []) if b.get("type") == "text")
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise HTTPException(502, "The AI reader did not return usable rows for this PDF.")
    import json
    try:
        data = json.loads(m.group(0))
    except Exception as e:
        raise HTTPException(502, f"The AI reader returned malformed data: {e}")
    rows = []
    for r0 in (data.get("rows") or []):
        d = _bank_date(r0.get("date"))
        if not d:
            continue
        debit, credit = abs(_bank_num(r0.get("debit"))), abs(_bank_num(r0.get("credit")))
        if debit == 0 and credit == 0:
            continue
        desc = str(r0.get("description") or "").strip()
        bal = r0.get("balance")
        rows.append({"date": d, "description": desc, "ref": str(r0.get("ref") or "").strip(),
                     "debit": round(debit, 2), "credit": round(credit, 2),
                     "balance": _bank_num(bal) if bal not in (None, "") else None,
                     "counterparty": _bank_counterparty(desc),
                     "category": _bank_categorise(desc, debit, credit)})
    return rows, {"source": "pdf-ai", "ai_opening": data.get("opening_balance"),
                  "ai_closing": data.get("closing_balance")}


def _bank_reconcile(rows, opening, closing):
    """opening + credits - debits must equal closing, or the parse is not trustworthy."""
    tc = round(sum(r.get("credit", 0) or 0 for r in rows), 2)
    td = round(sum(r.get("debit", 0) or 0 for r in rows), 2)
    if opening in (None, "") or closing in (None, ""):
        return False, tc, td, "No opening/closing balance given, so the parse could not be reconciled."
    expected = round(float(opening) + tc - td, 2)
    diff = round(expected - float(closing), 2)
    if abs(diff) <= 1.0:          # a rupee of rounding across hundreds of rows is acceptable
        return True, tc, td, ""
    return False, tc, td, (
        f"Does not reconcile: opening {opening} + credits {tc} - debits {td} = {expected}, "
        f"but the closing balance says {closing} (out by {diff}). Rows were probably missed or "
        "mis-read - check the preview before saving."
    )


@api.post("/bank-statements/parse")
async def parse_bank_statement(body: BankStatementParseIn,
                               user=Depends(require_roles("admin", "manager", "accountant", "ca"))):
    """Parse a statement and return a PREVIEW. Saves nothing — commit is a separate call."""
    raw = (body.file_base64 or "").split(",")[-1].strip()
    if not raw:
        raise HTTPException(400, "No file received.")
    try:
        blob = base64.b64decode(raw)
    except Exception:
        raise HTTPException(400, "The uploaded file could not be decoded.")
    # The ERP already knows who you trade with — far better than any keyword list at telling a
    # supplier payment from a personal one, especially with narrations like "N/inv27/NYALKARAN
    # INDU/..." where no keyword could ever match.
    sup = await db.suppliers.find({}, {"_id": 0, "name": 1}).to_list(5000)
    cus = await db.customers.find({}, {"_id": 0, "name": 1}).to_list(5000)
    parties = {
        "suppliers": {k for k in (_bank_name_key(x.get("name", "")) for x in sup) if k},
        "customers": {k for k in (_bank_name_key(x.get("name", "")) for x in cus) if k},
    }
    rows, meta, err = await asyncio.to_thread(
        _bank_parse_bytes, blob, body.file_name or "", (body.mime or "").lower(),
        body.column_map, parties)
    if err == "NO_TABLE":
        rows, meta = await _bank_parse_pdf_ai(blob)
        err = ""
    if err:
        raise HTTPException(400, err)
    if not rows:
        raise HTTPException(400, "No transactions were found in that file. If it is a PDF, try the "
                                 "CSV or Excel export from your net banking instead.")
    # Many banks export newest-first. A stable sort alone would keep same-day rows in reverse
    # order, so the earliest row (used to derive the opening balance) could be the wrong one.
    if rows[0]["date"] > rows[-1]["date"]:
        rows.reverse()
    rows.sort(key=lambda r: r["date"])
    opening = body.opening_balance
    closing = body.closing_balance
    # If the statement carries a running balance we can derive both ends ourselves.
    if opening is None and rows[0].get("balance") is not None:
        opening = round(rows[0]["balance"] - rows[0]["credit"] + rows[0]["debit"], 2)
    if closing is None and rows[-1].get("balance") is not None:
        closing = rows[-1]["balance"]
    if opening is None and meta.get("ai_opening") is not None:
        opening = _bank_num(meta["ai_opening"])
    if closing is None and meta.get("ai_closing") is not None:
        closing = _bank_num(meta["ai_closing"])
    # Chain from the previous statement so successive uploads line up: its closing balance IS
    # this one's opening. Only offered when the periods actually abut — a gap means transactions
    # are missing in between and silently carrying the balance over would hide that.
    prev = None
    if body.account_id:
        prev = await db.bank_statements.find_one(
            {"account_id": body.account_id, "period_to": {"$lte": rows[0]["date"]}},
            {"_id": 0, "id": 1, "period_to": 1, "closing_balance": 1, "file_name": 1},
            sort=[("period_to", -1)])
    suggested = None
    if prev:
        suggested = {"balance": prev.get("closing_balance"), "as_of": prev.get("period_to"),
                     "from_file": prev.get("file_name") or "", "statement_id": prev.get("id")}
        if opening is None:
            opening = prev.get("closing_balance")
    opening_date = body.opening_date or (prev.get("period_to") if prev else "")
    ok, tc, td, note = _bank_reconcile(rows, opening, closing)
    return {
        "rows": rows,
        "opening_date": opening_date,
        "suggested_opening": suggested,
        "meta": meta,
        "period_from": rows[0]["date"],
        "period_to": rows[-1]["date"],
        "opening_balance": opening,
        "closing_balance": closing,
        "total_credit": tc,
        "total_debit": td,
        "row_count": len(rows),
        "unclear_count": sum(1 for r in rows if r["category"] == "Unclear"),
        "reconciled": ok,
        "reconcile_note": note,
        "categories": BANK_TXN_CATEGORIES,
    }


@api.post("/bank-statements")
async def create_bank_statement(body: BankStatementCommitIn,
                                user=Depends(require_roles("admin", "manager", "accountant", "ca"))):
    """Commit a previewed statement. Rows are stored as-is — the user has seen them."""
    if not body.rows:
        raise HTTPException(400, "No rows to save.")
    # fin_accounts, NOT accounts: that is the collection /accounts lists and writes to. Querying a
    # collection that does not exist returns None rather than erroring, so this reported "pick a
    # bank account" for an account the dropdown had just supplied from that very list.
    acct = await db.fin_accounts.find_one({"id": body.account_id}, {"_id": 0, "name": 1})
    if not acct:
        raise HTTPException(400, "Pick which bank account this statement belongs to.")
    rows = sorted(body.rows, key=lambda r: str(r.get("date") or ""))
    ok, tc, td, note = _bank_reconcile(rows, body.opening_balance, body.closing_balance)
    stmt = BankStatement(
        account_id=body.account_id, account_name=acct.get("name", ""),
        file_name=body.file_name, source=body.source,
        period_from=str(rows[0].get("date") or ""), period_to=str(rows[-1].get("date") or ""),
        opening_date=body.opening_date, opening_balance=body.opening_balance,
        closing_balance=body.closing_balance,
        total_credit=tc, total_debit=td, row_count=len(rows),
        unclear_count=sum(1 for r in rows if (r.get("category") or "Unclear") == "Unclear"),
        reconciled=ok, reconcile_note=note,
        uploaded_by=user.get("name") or user.get("email") or "",
    ).model_dump()
    docs = []
    for r in rows:
        docs.append(BankTxn(
            statement_id=stmt["id"], account_id=body.account_id,
            date=str(r.get("date") or ""), description=str(r.get("description") or ""),
            ref=str(r.get("ref") or ""), counterparty=str(r.get("counterparty") or ""),
            debit=round(float(r.get("debit") or 0), 2),
            credit=round(float(r.get("credit") or 0), 2),
            balance=r.get("balance"),
            category=(r.get("category") if r.get("category") in BANK_TXN_CATEGORIES else "Unclear"),
        ).model_dump())
    await db.bank_statements.insert_one(stmt)
    if docs:
        await db.bank_txns.insert_many(docs)
    return serialize(stmt)


@api.get("/bank-statements")
async def list_bank_statements(account_id: str = "", user=Depends(get_current_user)):
    q = {"account_id": account_id} if account_id else {}
    return await list_collection(db.bank_statements, q)


@api.get("/bank-statements/{sid}")
async def get_bank_statement(sid: str, user=Depends(get_current_user)):
    stmt = await db.bank_statements.find_one({"id": sid}, {"_id": 0})
    if not stmt:
        raise HTTPException(404, "Statement not found")
    txns = await db.bank_txns.find({"statement_id": sid}, {"_id": 0}).sort("date", 1).to_list(20000)
    return {"statement": stmt, "transactions": txns}


@api.get("/bank-statements/{sid}/analysis")
async def analyse_bank_statement(sid: str, user=Depends(get_current_user)):
    """Where the money went. Every figure is computed from the stored rows — nothing estimated."""
    stmt = await db.bank_statements.find_one({"id": sid}, {"_id": 0})
    if not stmt:
        raise HTTPException(404, "Statement not found")
    txns = await db.bank_txns.find({"statement_id": sid}, {"_id": 0}).sort("date", 1).to_list(20000)
    if not txns:
        raise HTTPException(400, "This statement has no transactions.")

    inflow = round(sum(t["credit"] for t in txns), 2)
    outflow = round(sum(t["debit"] for t in txns), 2)
    debits = [t for t in txns if t["debit"] > 0]
    credits = [t for t in txns if t["credit"] > 0]

    by_cat: Dict[str, Dict[str, float]] = {}
    for t in debits:
        c = by_cat.setdefault(t["category"], {"amount": 0.0, "count": 0})
        c["amount"] = round(c["amount"] + t["debit"], 2)
        c["count"] += 1
    categories = sorted(
        [{"category": k, "amount": v["amount"], "count": v["count"],
          "pct": round(v["amount"] * 100.0 / outflow, 1) if outflow else 0.0}
         for k, v in by_cat.items()], key=lambda x: -x["amount"])

    top5 = sorted(debits, key=lambda t: -t["debit"])[:5]
    # The "leak" is the small stuff nobody adds up, so it has to be defined by SIZE, not by
    # count: taking the smallest 20 of a 14-row statement returns every debit and reports the
    # leak as the entire outflow, which is worse than useless. Anything under 1% of outflow.
    leak_cap = outflow * 0.01
    smallest = sorted([t for t in debits if t["debit"] <= leak_cap], key=lambda t: t["debit"])
    leak_total = round(sum(t["debit"] for t in smallest), 2)

    dow_names = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    by_dow = {n: 0.0 for n in dow_names}
    by_week = {1: 0.0, 2: 0.0, 3: 0.0, 4: 0.0, 5: 0.0}
    weekend = 0.0
    for t in debits:
        try:
            dt = datetime.strptime(t["date"], "%Y-%m-%d")
        except Exception:
            continue
        by_dow[dow_names[dt.weekday()]] = round(by_dow[dow_names[dt.weekday()]] + t["debit"], 2)
        wk = min((dt.day - 1) // 7 + 1, 5)
        by_week[wk] = round(by_week[wk] + t["debit"], 2)
        if dt.weekday() >= 5:
            weekend = round(weekend + t["debit"], 2)

    # How much of a big credit leaves within 72 hours — the clearest "money doesn't stay" signal.
    # Count each debit ONCE however many big credits it falls near — summing per credit
    # double-counts a debit that sits inside two windows and can exceed total outflow.
    big_dates = []
    avg_credit_size = inflow / max(len(credits), 1)
    for c in credits:
        if c["credit"] >= avg_credit_size:
            try:
                big_dates.append(datetime.strptime(c["date"], "%Y-%m-%d"))
            except Exception:
                pass
    hit_ids = set()
    for t in debits:
        try:
            d1 = datetime.strptime(t["date"], "%Y-%m-%d")
        except Exception:
            continue
        if any(0 <= (d1 - d0).days <= 3 for d0 in big_dates):
            hit_ids.add(t["id"])
    after_credit = round(sum(t["debit"] for t in debits if t["id"] in hit_ids), 2)

    # Duplicates: same day, same amount, same narration — the classic double-payment.
    seen, dupes = {}, []
    for t in debits:
        k = (t["date"], t["debit"], (t["description"] or "")[:40].lower())
        if k in seen:
            dupes.append({"date": t["date"], "amount": t["debit"], "description": t["description"]})
        seen[k] = True

    # Burn is per CALENDAR day of the statement period, not per day-that-had-a-transaction.
    # Dividing by transaction-days inflates the rate (16 active days in a 30-day month nearly
    # doubles it) and so understates runway — the one number nobody should be optimistic about.
    try:
        d_from = datetime.strptime(stmt.get("period_from") or txns[0]["date"], "%Y-%m-%d")
        d_to = datetime.strptime(stmt.get("period_to") or txns[-1]["date"], "%Y-%m-%d")
        days = max((d_to - d_from).days + 1, 1)
    except Exception:
        days = len({t["date"] for t in txns}) or 1
    burn = round(outflow / days, 2)
    charges = round(sum(t["debit"] for t in debits if t["category"] == "Bank Charges & Fees"), 2)
    emi = round(sum(t["debit"] for t in debits if t["category"] == "EMI & Loan Payments"), 2)
    personal = round(sum(t["debit"] for t in debits
                         if t["category"] in ("Personal Withdrawals", "Food & Entertainment")), 2)

    danger = []
    week_outflow = burn * 7
    for t in txns:
        if t.get("balance") is not None and t["balance"] < week_outflow:
            danger.append({"date": t["date"], "balance": t["balance"]})

    return {
        "statement": stmt,
        "currency_note": "Figures are exactly as parsed from the statement; nothing is estimated.",
        "inflow": inflow, "outflow": outflow,
        "net": round(inflow - outflow, 2),
        "savings_rate_pct": round((inflow - outflow) * 100.0 / inflow, 1) if inflow else 0.0,
        "expense_to_income_pct": round(outflow * 100.0 / inflow, 1) if inflow else 0.0,
        "credit_count": len(credits), "debit_count": len(debits),
        "avg_credit": round(inflow / len(credits), 2) if credits else 0.0,
        "largest_credit": max((c["credit"] for c in credits), default=0.0),
        "income_concentration_pct": (round(max((c["credit"] for c in credits), default=0.0) * 100.0 / inflow, 1)
                                     if inflow else 0.0),
        "categories": categories,
        "top_expenses": [{"date": t["date"], "description": t["description"], "amount": t["debit"],
                          "category": t["category"]} for t in top5],
        "leak_total": leak_total, "leak_count": len(smallest),
        "by_day_of_week": by_dow, "by_week_of_month": by_week,
        "weekend_spend": weekend,
        "spent_within_72h_of_credit": after_credit,
        "duplicates": dupes,
        "bank_charges": charges, "bank_charges_annualised": round(charges * 12, 2),
        "emi_total": emi,
        "emi_pct_of_inflow": round(emi * 100.0 / inflow, 1) if inflow else 0.0,
        "personal_spend": personal,
        "daily_burn": burn,
        "runway_days": (round(stmt.get("closing_balance", 0) / burn, 1) if burn else None),
        "danger_days": danger,
        "unclear_count": sum(1 for t in txns if t["category"] == "Unclear"),
        "unclear_total": round(sum(t["debit"] for t in txns if t["category"] == "Unclear"), 2),
        "projected_closing_next_month": round(stmt.get("closing_balance", 0) + inflow - outflow, 2),
    }


@api.put("/bank-statements/{sid}/transactions/{tid}")
async def recategorise_bank_txn(sid: str, tid: str, body: dict,
                                user=Depends(require_roles("admin", "manager", "accountant", "ca"))):
    """Let a human fix a category. This is how 'Unclear' rows get resolved — never auto-guessed."""
    cat = (body or {}).get("category")
    if cat not in BANK_TXN_CATEGORIES:
        raise HTTPException(400, "Unknown category")
    res = await db.bank_txns.update_one({"id": tid, "statement_id": sid}, {"$set": {"category": cat}})
    if not res.matched_count:
        raise HTTPException(404, "Transaction not found")
    n = await db.bank_txns.count_documents({"statement_id": sid, "category": "Unclear"})
    await db.bank_statements.update_one({"id": sid}, {"$set": {"unclear_count": n}})
    return {"ok": True, "unclear_count": n}


@api.delete("/bank-statements/{sid}")
async def delete_bank_statement(sid: str,
                                user=Depends(require_roles("admin", "manager", "accountant", "ca"))):
    # Release any ERP records this statement had claimed, or they stay locked forever.
    async for t in db.bank_txns.find({"statement_id": sid, "status": "approved"},
                                     {"_id": 0, "match_type": 1, "match_id": 1}):
        coll = _bank_match_coll(t.get("match_type"))
        if coll is not None and t.get("match_id"):
            await coll.update_one({"id": t["match_id"]}, {"$set": {"bank_txn_id": ""}})
    await db.bank_txns.delete_many({"statement_id": sid})
    res = await db.bank_statements.delete_one({"id": sid})
    if not res.deleted_count:
        raise HTTPException(404, "Statement not found")
    return {"ok": True}


# ---------------- Bank reconciliation ----------------
# Stage 1: match each statement row to an entry that ALREADY exists in the ERP, and let a human
# approve the link. Nothing new is written to the ledger here.
#
# The rule that matters: a bank row and an ERP payment are the SAME event, not two. Your books
# already hold the payment you keyed in; the statement is the bank's account of it. So matching
# always comes before creating, and a link is strictly one-to-one — approving stamps bank_txn_id
# onto the ERP record, and any record already carrying one is refused. Without that lock two
# bank rows can claim the same payment and the books silently double.
#
# Date tolerance exists because the bank's value date and the date somebody typed in rarely
# agree to the day; amount never has a tolerance, because two different payments of the same
# value days apart are exactly what a fuzzy amount match would merge by mistake.
_BANK_MATCH_WINDOW_DAYS = 5


def _bank_match_coll(kind: str):
    """Which collection a match_type points at. None for anything unrecognised."""
    return {"payment_in": db.payments_in,
            "payment_out": db.payments_out,
            "expense": db.expenses}.get(kind or "")


def _bank_days_apart(a: str, b: str) -> Optional[int]:
    try:
        return abs((datetime.strptime(a, "%Y-%m-%d") - datetime.strptime(b, "%Y-%m-%d")).days)
    except Exception:
        return None


async def _bank_candidates(txn: Dict[str, Any],
                           pool: Optional[Dict[str, List[Dict[str, Any]]]] = None) -> List[Dict[str, Any]]:
    """Every ERP entry that could be this bank row, scored. Highest first.

    Amount must be exact; direction must agree; the date must be within the window. Everything
    else only moves the confidence, so a human can see WHY something is proposed.
    """
    debit = float(txn.get("debit") or 0)
    credit = float(txn.get("credit") or 0)
    amount = round(debit or credit, 2)
    if amount <= 0:
        return []
    d0 = txn.get("date") or ""
    try:
        base = datetime.strptime(d0, "%Y-%m-%d")
    except Exception:
        return []
    lo = (base - timedelta(days=_BANK_MATCH_WINDOW_DAYS)).strftime("%Y-%m-%d")
    hi = (base + timedelta(days=_BANK_MATCH_WINDOW_DAYS)).strftime("%Y-%m-%d")
    who_key = _bank_name_key(txn.get("counterparty") or "")

    sources = []
    if credit > 0:
        sources.append(("payment_in", db.payments_in, "amount"))
    if debit > 0:
        sources.append(("payment_out", db.payments_out, "amount"))
        # The live Expense model stores the vendor as free text with no party_id, so an expense
        # can only ever be matched on name — it is scored lower on purpose and says so.
        sources.append(("expense", db.expenses, "total"))

    out = []
    for kind, coll, amt_field in sources:
        if pool is not None:
            # Bulk path: the caller fetched every unreconciled entry for the statement's period
            # once. 266 rows x 3 collections was 700-odd sequential round trips to Atlas, which is
            # where the match run spent its minutes — the queries were never the slow part, the
            # latency was.
            rows = [r for r in pool.get(kind, ()) if lo <= str(r.get("date") or "") <= hi]
        else:
            q = {"date": {"$gte": lo, "$lte": hi},
                 "$or": [{"bank_txn_id": {"$exists": False}}, {"bank_txn_id": ""}]}
            try:
                rows = await coll.find(q, {"_id": 0}).to_list(500)
            except Exception:
                rows = []
        for r in rows:
            val = round(float(r.get(amt_field) or r.get("amount") or 0), 2)
            if val != amount:
                continue
            gap = _bank_days_apart(d0, r.get("date") or "")
            if gap is None:
                continue
            score = 60 - min(gap, _BANK_MATCH_WINDOW_DAYS) * 5
            why = [f"exact amount {amount}", f"{gap} day(s) apart"]
            pname = r.get("party_name") or r.get("vendor") or ""
            if who_key and pname and _bank_match_party(txn.get("counterparty") or "", {_bank_name_key(pname)}):
                score += 30
                why.append(f"party matches '{pname}'")
            if r.get("ref_no") and txn.get("ref") and str(r["ref_no"]).strip() == str(txn["ref"]).strip():
                score += 15
                why.append("reference matches")
            if kind == "expense":
                score = min(score, 70)
                why.append("expense: vendor is free text, so this is a weaker match")
            out.append({
                "match_type": kind, "match_id": r.get("id"), "match_code": r.get("code") or "",
                "party_id": r.get("party_id") or "", "party_name": pname,
                "date": r.get("date"), "amount": val,
                "confidence": max(0, min(100, score)), "reason": "; ".join(why),
            })
    out.sort(key=lambda c: -c["confidence"])
    return out[:5]


# --- settlements: one bank row answering several ERP payments -------------------------------
#
# A customer with one GST registration pays many invoices in a single transfer, so the credit
# matches a SET of payments and no single one of them. Two things make that set hard to find:
#
#   1. The same company is several party records. ASTRAL is seven masters, one per state GSTIN
#      (Santej 24AABCA2951N1ZO, Hosur 33..., Indore 23...), all sharing PAN AABCA2951N. Matching
#      on the name fails outright — the master reads "ASTRAL LIMITED (Dholka)" while the bank
#      truncates to "ASTRAL LIMITE", and neither is a prefix of the other once the branch suffix
#      survives normalisation. The PAN inside the GSTIN is the real identity, so group on that.
#   2. The payer deducts tax at source. Observed on this account: a credit of 1,35,845 against
#      payments of 1,35,960 — short by 115, which is 0.0847%. That is not a fuzzy amount, it is
#      0.1% (194Q) levied on the taxable value while the payment record carries the GST-inclusive
#      figure: 0.001 / 1.18 = 0.000847. Deducting without explaining it would be a fuzzy match;
#      naming the section and the rupees is a reconciliation.
#
# The SUM is still exact. Tolerance exists only for accumulated paise and for a deduction this
# code can name. Anything short by an amount it cannot explain is reported, never quietly matched.

_BANK_SETTLE_WINDOW_DAYS = 10    # a lump settlement spans invoices; wider than a single match
_BANK_SETTLE_MAX_ITEMS = 12      # beyond this the subsets stop being evidence and start being noise
_BANK_SETTLE_MAX_POOL = 18       # 2**18 bounded worst case, and pruning cuts it far below
_BANK_SETTLE_MAX_NODES = 20000   # hard ceiling on the search; past this the row stays suspense

# section -> rate on the TAXABLE value. The payment record holds the gross, so the shortfall is
# rate / (1 + gst). Both are tried against the GST rates Indian invoices actually carry.
_BANK_TDS_RATES = [("194Q", 0.001), ("194C", 0.01), ("194C", 0.02), ("194H", 0.05), ("194J", 0.10)]
_BANK_GST_RATES = [0.18, 0.28, 0.12, 0.05, 0.0]


def _bank_pan(gstin: str) -> str:
    """The PAN inside a GSTIN — characters 3-12. One company, however many state registrations."""
    g = (gstin or "").strip().upper()
    return g[2:12] if len(g) >= 12 and g[2:12].isalnum() else ""


def _bank_explain_short(total: float, bank: float, n: int) -> Optional[str]:
    """Name the deduction, or return None. Never invents a reason to force a match."""
    gap = round(total - bank, 2)
    if gap < 0:
        return None                                   # paid MORE than invoiced is not a deduction
    if gap <= 1.0 + 0.05 * n:
        return "rounding" if gap else ""
    for section, rate in _BANK_TDS_RATES:
        for gst in _BANK_GST_RATES:
            if abs(gap - total * rate / (1 + gst)) <= max(2.0, total * 0.00002):
                pct = f"{rate * 100:g}%"
                return f"TDS {section} @{pct} = {gap:.2f}"
    return None


def _bank_settlement(amount: float, cands: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Smallest set of this party's payments that adds up to the bank row, deduction explained.

    Prefers fewer records, then the smaller unexplained remainder — an accountant checking four
    invoices against one credit is doing real work; checking eleven is being handed a puzzle.
    """
    if len(cands) < 2:
        return None
    cands = sorted(cands, key=lambda c: -c["amount"])[:_BANK_SETTLE_MAX_POOL]
    target = round(amount, 2)
    best: Optional[Dict[str, Any]] = None
    ceiling = target * 1.12 + 2        # no plausible deduction exceeds this
    # A hard node budget. The pathological case is many similar small amounts with no reachable
    # total: nothing prunes, and 2**18 branches cost a fifth of a second per row, which across a
    # statement is half a minute spent proving a negative. Giving up returns the row to the human
    # as suspense, which is where an unexplainable row belongs anyway.
    budget = [_BANK_SETTLE_MAX_NODES]

    def walk(i: int, total: float, picked: List[Dict[str, Any]]) -> None:
        nonlocal best
        budget[0] -= 1
        if budget[0] <= 0:
            return
        if len(picked) >= 2:
            why = _bank_explain_short(total, target, len(picked))
            if why is not None and (best is None or len(picked) < best["count"]):
                best = {"items": list(picked), "count": len(picked),
                        "total": round(total, 2), "short_by": round(total - target, 2),
                        "reason": why}
        if i >= len(cands) or total > ceiling or len(picked) >= _BANK_SETTLE_MAX_ITEMS:
            return
        if best is not None and len(picked) + 1 >= best["count"]:
            return                      # cannot beat what we have; stop widening this branch
        picked.append(cands[i])
        walk(i + 1, total + cands[i]["amount"], picked)
        picked.pop()
        walk(i + 1, total, picked)

    walk(0, 0.0, [])
    return best


def _bank_settlement_for(txn: Dict[str, Any], pool: Dict[str, List[Dict[str, Any]]],
                         party_of: Dict[str, str]) -> Optional[Dict[str, Any]]:
    """A settlement proposal for this bank row, or None. Returns a patch for the txn document."""
    credit = float(txn.get("credit") or 0)
    debit = float(txn.get("debit") or 0)
    amount = round(credit or debit, 2)
    who = txn.get("counterparty") or ""
    if amount <= 0 or not who:
        return None
    kind = "payment_in" if credit > 0 else "payment_out"
    d0 = txn.get("date") or ""
    try:
        base = datetime.strptime(d0, "%Y-%m-%d")
    except Exception:
        return None
    lo = (base - timedelta(days=_BANK_SETTLE_WINDOW_DAYS)).strftime("%Y-%m-%d")
    hi = (base + timedelta(days=_BANK_SETTLE_WINDOW_DAYS)).strftime("%Y-%m-%d")

    # Which party group is this row? Resolve the bank's truncated name against the masters ONCE,
    # then collect every payment belonging to any record in the same group — that is what lets
    # one credit answer invoices raised on ASTRAL Santej and ASTRAL Dholka together.
    groups: Dict[str, List[Dict[str, Any]]] = {}
    for r in pool.get(kind, ()):
        d = str(r.get("date") or "")
        if not (lo <= d <= hi):
            continue
        pname = r.get("party_name") or ""
        if not _bank_match_party(who, {_bank_name_key(pname)}):
            continue
        g = party_of.get(r.get("party_id") or "") or _bank_name_key(pname)
        groups.setdefault(g, []).append({
            "id": r.get("id"), "code": r.get("code") or "", "date": d,
            "amount": round(float(r.get("amount") or 0), 2),
            "party_id": r.get("party_id") or "", "party_name": pname,
        })
    if not groups:
        return None

    best = None
    for g, items in groups.items():
        s = _bank_settlement(amount, items)
        if s and (best is None or s["count"] < best["count"]):
            best = s
    if not best:
        return None

    items = sorted(best["items"], key=lambda c: c["date"])
    codes = [c["code"] for c in items if c["code"]]
    names = {c["party_name"] for c in items if c["party_name"]}
    why = [f"{best['count']} payments totalling {best['total']:.2f}"]
    if len(names) > 1:
        why.append(f"across {len(names)} locations of the same GST/PAN group")
    if best["reason"] == "rounding":
        why.append(f"rounding {best['short_by']:.2f}")
    elif best["reason"]:
        why.append(best["reason"])
    why.append(f"within {_BANK_SETTLE_WINDOW_DAYS} days")
    # A named deduction is still a deduction: confidence sits below an exact single match so the
    # accountant looks at it rather than waving it through.
    conf = 88 if best["reason"] in ("", "rounding") else 78
    return {
        "status": "suggested", "match_type": kind,
        "match_id": items[0]["id"], "match_code": codes[0] if codes else "",
        "match_ids": [c["id"] for c in items], "match_codes": codes,
        "settlement_total": best["total"], "short_by": best["short_by"],
        "short_reason": best["reason"],
        "match_confidence": conf, "match_reason": "; ".join(why),
        "party_id": items[0]["party_id"], "party_name": items[0]["party_name"],
        "party_type": "customer" if kind == "payment_in" else "supplier",
    }


async def _bank_fetch_pool(lo: str, hi: str) -> Dict[str, List[Dict[str, Any]]]:
    """Every unreconciled entry in the period, fetched once for the whole statement."""
    q = {"date": {"$gte": lo, "$lte": hi},
         "$or": [{"bank_txn_id": {"$exists": False}}, {"bank_txn_id": ""}]}
    pin, pout, exp = await asyncio.gather(
        db.payments_in.find(q, {"_id": 0}).to_list(20000),
        db.payments_out.find(q, {"_id": 0}).to_list(20000),
        db.expenses.find(q, {"_id": 0}).to_list(20000),
    )
    return {"payment_in": pin, "payment_out": pout, "expense": exp}


async def _bank_party_index() -> Dict[str, str]:
    """party_id -> group key. PAN where there is a GSTIN, else the normalised name."""
    idx: Dict[str, str] = {}
    cus, sup = await asyncio.gather(
        db.customers.find({}, {"_id": 0, "id": 1, "name": 1, "gstin": 1}).to_list(20000),
        db.suppliers.find({}, {"_id": 0, "id": 1, "name": 1, "gstin": 1}).to_list(20000),
    )
    for p in list(cus) + list(sup):
        pid = p.get("id") or ""
        if not pid:
            continue
        idx[pid] = _bank_pan(p.get("gstin") or "") or _bank_name_key(p.get("name") or "")
    return idx


@api.post("/bank-statements/{sid}/match")
async def match_bank_statement(sid: str,
                               user=Depends(require_roles("admin", "accountant"))):
    """Propose a link for every unapproved row. Writes nothing to the ledger."""
    stmt = await db.bank_statements.find_one({"id": sid}, {"_id": 0, "id": 1})
    if not stmt:
        raise HTTPException(404, "Statement not found")
    txns = await db.bank_txns.find({"statement_id": sid}, {"_id": 0}).to_list(20000)
    rules = {r["key"]: r for r in await db.bank_rules.find({}, {"_id": 0}).to_list(5000)}
    counts = {"suggested": 0, "suspense": 0, "approved": 0, "ignored": 0, "settlement": 0}
    ops: List[UpdateOne] = []
    # One fetch for the whole statement rather than three per row.
    dates = sorted(str(t.get("date") or "") for t in txns if t.get("date"))
    pool: Dict[str, List[Dict[str, Any]]] = {"payment_in": [], "payment_out": [], "expense": []}
    party_of: Dict[str, str] = {}
    if dates:
        span = max(_BANK_MATCH_WINDOW_DAYS, _BANK_SETTLE_WINDOW_DAYS)
        lo = (datetime.strptime(dates[0], "%Y-%m-%d") - timedelta(days=span)).strftime("%Y-%m-%d")
        hi = (datetime.strptime(dates[-1], "%Y-%m-%d") + timedelta(days=span)).strftime("%Y-%m-%d")
        pool, party_of = await asyncio.gather(_bank_fetch_pool(lo, hi), _bank_party_index())
    for t in txns:
        if t.get("status") == "approved":
            counts["approved"] += 1
            continue
        if t.get("category") == "Transfers (self)":
            ops.append(UpdateOne({"id": t["id"]}, {"$set": {"status": "ignored"}}))
            counts["ignored"] += 1
            continue
        patch: Dict[str, Any] = {"match_type": "", "match_id": "", "match_code": "",
                                 "match_confidence": 0, "match_reason": "",
                                 "match_ids": [], "match_codes": [],
                                 "settlement_total": 0, "short_by": 0, "short_reason": ""}
        # A remembered rule fills in WHO before we look for the entry.
        rule = rules.get(_bank_name_key(t.get("counterparty") or ""))
        if rule:
            patch.update({"party_id": rule.get("party_id", ""), "party_type": rule.get("party_type", ""),
                          "party_name": rule.get("party_name", "")})
        cands = await _bank_candidates(t, pool)
        if not cands:
            # No single entry at this amount — try a settlement: several of THIS party's payments
            # adding up to the row. Only ever offered when the party is identified, so a sum is
            # never assembled out of unrelated records that happen to total the right figure.
            settle = _bank_settlement_for(t, pool, party_of)
            if settle:
                patch.update(settle)
                counts["suggested"] += 1
                counts["settlement"] += 1
                ops.append(UpdateOne({"id": t["id"]}, {"$set": patch}))
                continue
        if cands:
            best = cands[0]
            patch.update({"status": "suggested", "match_type": best["match_type"],
                          "match_id": best["match_id"], "match_code": best["match_code"],
                          "match_confidence": best["confidence"], "match_reason": best["reason"]})
            if best.get("party_id") and not patch.get("party_id"):
                patch["party_id"] = best["party_id"]
            if best.get("party_name") and not patch.get("party_name"):
                patch["party_name"] = best["party_name"]
            counts["suggested"] += 1
        else:
            patch["status"] = "suspense"
            counts["suspense"] += 1
        ops.append(UpdateOne({"id": t["id"]}, {"$set": patch}))
    # One round trip for the writes too. 266 separate update_one calls at Atlas latency was the
    # rest of the minute — the reads were only half the problem.
    if ops:
        await db.bank_txns.bulk_write(ops, ordered=False)
    return {"ok": True, "counts": counts, "total": len(txns)}


@api.get("/bank-statements/{sid}/reconcile")
async def reconcile_bank_statement(sid: str, user=Depends(get_current_user)):
    """Rows plus their candidate matches, for the approval screen."""
    stmt = await db.bank_statements.find_one({"id": sid}, {"_id": 0})
    if not stmt:
        raise HTTPException(404, "Statement not found")
    txns = await db.bank_txns.find({"statement_id": sid}, {"_id": 0}).sort("date", 1).to_list(20000)
    counts: Dict[str, int] = {}
    for t in txns:
        counts[t.get("status", "unmatched")] = counts.get(t.get("status", "unmatched"), 0) + 1
    return {"statement": stmt, "transactions": txns, "counts": counts,
            "window_days": _BANK_MATCH_WINDOW_DAYS}


@api.get("/bank-statements/{sid}/transactions/{tid}/candidates")
async def bank_txn_candidates(sid: str, tid: str, user=Depends(get_current_user)):
    t = await db.bank_txns.find_one({"id": tid, "statement_id": sid}, {"_id": 0})
    if not t:
        raise HTTPException(404, "Transaction not found")
    return {"transaction": t, "candidates": await _bank_candidates(t)}


class BankApproveIn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    match_type: str = ""             # payment_in | payment_out | expense
    match_id: str = ""
    match_ids: List[str] = Field(default_factory=list)   # a settlement: approve the whole set
    party_id: str = ""
    party_type: str = ""
    party_name: str = ""
    save_rule: bool = True


@api.post("/bank-statements/{sid}/transactions/{tid}/approve")
async def approve_bank_match(sid: str, tid: str, body: BankApproveIn,
                             user=Depends(require_roles("admin", "accountant"))):
    """Confirm a link. Stamps the ERP record so nothing else can claim the same payment."""
    t = await db.bank_txns.find_one({"id": tid, "statement_id": sid}, {"_id": 0})
    if not t:
        raise HTTPException(404, "Transaction not found")
    mtype = body.match_type or t.get("match_type") or ""
    mid = body.match_id or t.get("match_id") or ""
    coll = _bank_match_coll(mtype)
    if coll is None or not mid:
        raise HTTPException(400, "Pick which entry this row belongs to.")
    # A settlement approves as one unit: every payment in the set is stamped, or none is. Half a
    # settlement on the books is worse than none, because the remainder looks like an open item.
    mids = list(body.match_ids or t.get("match_ids") or [])
    if not mids:
        mids = [mid]
    if mid not in mids:
        mids.insert(0, mid)
    recs = await coll.find({"id": {"$in": mids}}, {"_id": 0}).to_list(len(mids) + 1)
    if len(recs) != len(mids):
        raise HTTPException(404, "That entry no longer exists.")
    for r in recs:
        claimed = (r.get("bank_txn_id") or "").strip()
        if claimed and claimed != tid:
            raise HTTPException(409, f"{r.get('code') or 'That entry'} is already reconciled "
                                     "against another bank row. Unlink it there first — one "
                                     "payment cannot answer two rows.")
    rec = next((r for r in recs if r.get("id") == mid), recs[0])
    await coll.update_many({"id": {"$in": mids}},
                           {"$set": {"bank_txn_id": tid, "reconciled_on": t.get("date", "")}})
    pname = body.party_name or rec.get("party_name") or rec.get("vendor") or t.get("party_name") or ""
    await db.bank_txns.update_one({"id": tid}, {"$set": {
        "status": "approved", "match_type": mtype, "match_id": mid,
        "match_ids": mids, "match_codes": [r.get("code") or "" for r in recs],
        "match_code": rec.get("code") or "",
        "party_id": body.party_id or rec.get("party_id") or "",
        "party_type": body.party_type or ("customer" if mtype == "payment_in" else "supplier"),
        "party_name": pname,
        "approved_by": user.get("name") or user.get("email") or "", "approved_at": now_iso(),
    }})
    # Remember the narration -> party link so next month's statement arrives pre-matched.
    saved_rule = False
    key = _bank_name_key(t.get("counterparty") or "")
    if body.save_rule and key and len(key) >= 5 and pname:
        await db.bank_rules.update_one({"key": key}, {
            "$set": {"party_id": body.party_id or rec.get("party_id") or "",
                     "party_type": body.party_type or ("customer" if mtype == "payment_in" else "supplier"),
                     "party_name": pname, "sample_narration": (t.get("description") or "")[:140],
                     "category": t.get("category") or ""},
            "$setOnInsert": {"id": new_id(), "key": key, "created_at": now_iso(),
                             "created_by": user.get("name") or user.get("email") or ""},
            "$inc": {"hits": 1},
        }, upsert=True)
        saved_rule = True
    left = await db.bank_txns.count_documents({"statement_id": sid, "status": {"$in": ["suggested", "suspense", "unmatched"]}})
    return {"ok": True, "rule_saved": saved_rule, "remaining": left}


_BANK_ENTRY_SOURCE = "bank_reconcile"   # stamped on anything this screen creates, so it can be undone


class BankCreateEntryIn(BaseModel):
    """Create the missing ERP entry FROM a bank row, then link the two in one step."""
    model_config = ConfigDict(extra="ignore")
    kind: Literal["expense", "payment_in", "payment_out", "loan_repayment"] = "expense"
    party_id: str = ""
    party_name: str = ""               # free text is fine for an expense vendor
    category: str = ""                 # expense category; defaults to the row's own
    description: str = ""
    notes: str = ""
    save_rule: bool = True
    tids: List[str] = Field(default_factory=list)   # bulk: do the same for these rows too


def _bank_entry_doc(kind: str, t: Dict[str, Any], body: "BankCreateEntryIn",
                    code: str, user: Dict[str, Any]) -> tuple:
    """Build the ERP document for one bank row. Returns (collection, doc)."""
    amount = round(float(t.get("debit") or 0) or float(t.get("credit") or 0), 2)
    date = t.get("date") or ""
    who = body.party_name or t.get("party_name") or t.get("counterparty") or ""
    narration = (t.get("description") or "")[:300]
    note = body.notes or f"Created from bank statement row {t.get('id', '')[:8]}: {narration}"
    if kind in ("expense", "loan_repayment"):
        # No loan module exists, so a repayment is an expense under its own category. That keeps
        # the cash flow honest today; it does NOT split principal from interest, and it does not
        # amortise anything. Named here so nobody later mistakes it for loan accounting.
        cat = body.category or ("Loan & Interest" if kind == "loan_repayment"
                                else (t.get("category") or "general"))
        return db.expenses, Expense(
            date=date, category=cat, description=body.description or narration or who,
            vendor=who, amount=amount, gst_rate=0, gst_amount=0, total=amount,
            payment_mode="bank", notes=note,
        ).model_dump()
    model = PaymentIn if kind == "payment_in" else PaymentOut
    return (db.payments_in if kind == "payment_in" else db.payments_out), model(
        code=code, party_id=body.party_id or t.get("party_id") or "", party_name=who,
        date=date, amount=amount, payment_type="Bank Transfer",
        ref_no=(t.get("ref") or "")[:40], bank_name=t.get("account_name") or "",
        notes=note,
    ).model_dump()


@api.post("/bank-statements/{sid}/transactions/{tid}/create-entry")
async def create_entry_from_bank_txn(sid: str, tid: str, body: BankCreateEntryIn,
                                     user=Depends(require_roles("admin", "accountant"))):
    """Create the missing entry for a suspense row — and for its siblings, if asked.

    Suspense does not mean "no match found", it means "this never got written down". Approving
    cannot help, because there is nothing to approve. This writes the entry the bank row implies
    and links the two atomically, so the row leaves the queue in the state it should have been in
    all along. It is the one place in this feature that creates a ledger record, which is why it
    is admin/accountant only and why every document it writes says where it came from.
    """
    tids = [tid] + [x for x in (body.tids or []) if x and x != tid]
    rows = await db.bank_txns.find({"id": {"$in": tids}, "statement_id": sid}, {"_id": 0}).to_list(500)
    if not rows:
        raise HTTPException(404, "Transaction not found")
    found = {r["id"] for r in rows}
    missing = [x for x in tids if x not in found]
    if missing:
        raise HTTPException(404, f"{len(missing)} of those rows are not on this statement.")
    already = [r for r in rows if r.get("status") == "approved"]
    if already:
        raise HTTPException(409, f"{len(already)} of those rows are already linked. Unlink them first.")

    kind = body.kind
    # Validate EVERY row before writing ANY of them. These are ledger records: a bulk run that
    # fails halfway would leave real entries created for the first few rows and nothing linking
    # the rest, which is the kind of mess that is far harder to find than an outright refusal.
    for t in rows:
        amount = round(float(t.get("debit") or 0) or float(t.get("credit") or 0), 2)
        if amount <= 0:
            raise HTTPException(400, "A row with no amount cannot become an entry.")
        # A credit is money IN: it can only ever be a receipt, never an expense. Getting this
        # wrong would post a payment on the wrong side of the books, so it is checked, not trusted.
        if float(t.get("credit") or 0) > 0 and kind in ("expense", "loan_repayment", "payment_out"):
            raise HTTPException(400, f"{t.get('date')} {amount} is money received — "
                                     "record it as a receipt, not a payment or expense.")
        if float(t.get("debit") or 0) > 0 and kind == "payment_in":
            raise HTTPException(400, f"{t.get('date')} {amount} is money paid out — "
                                     "record it as a payment or expense, not a receipt.")

    created, ops, rule_key = [], [], ""
    for t in rows:
        amount = round(float(t.get("debit") or 0) or float(t.get("credit") or 0), 2)
        code = ""
        if kind == "payment_in":
            code = await gen_code("PMT-IN", "payment_in")
        elif kind == "payment_out":
            code = await gen_code("PMT-OUT", "payment_out")
        coll, doc = _bank_entry_doc(kind, t, body, code, user)
        doc["bank_txn_id"] = t["id"]
        doc["reconciled_on"] = t.get("date", "")
        # Tag it. Everything else on the reconcile screen is reversible, and this was not: Unlink
        # released the link and left the entry behind in the books, indistinguishable from one
        # somebody typed in. The tag is what lets Unlink take back what this feature created —
        # and ONLY what it created.
        doc["source"] = _BANK_ENTRY_SOURCE
        doc["created_from_bank_txn"] = t["id"]
        await coll.insert_one(doc)
        mtype = "expense" if kind in ("expense", "loan_repayment") else kind
        ops.append(UpdateOne({"id": t["id"]}, {"$set": {
            "status": "approved", "match_type": mtype, "match_id": doc["id"],
            "match_ids": [doc["id"]], "match_codes": [doc.get("code") or ""],
            "match_code": doc.get("code") or "",
            "match_confidence": 100,
            "match_reason": f"entry created from this row ({kind.replace('_', ' ')})",
            "party_id": body.party_id or t.get("party_id") or "",
            "party_name": body.party_name or t.get("party_name") or t.get("counterparty") or "",
            "party_type": "customer" if kind == "payment_in" else "supplier",
            "approved_by": user.get("name") or user.get("email") or "", "approved_at": now_iso(),
        }}))
        created.append({"id": doc["id"], "code": doc.get("code") or "", "amount": amount,
                        "date": t.get("date")})
        rule_key = rule_key or _bank_name_key(t.get("counterparty") or "")
    if ops:
        await db.bank_txns.bulk_write(ops, ordered=False)
    saved_rule = False
    name = body.party_name or (rows[0].get("counterparty") or "")
    if body.save_rule and rule_key and len(rule_key) >= 5 and name:
        await db.bank_rules.update_one({"key": rule_key}, {
            "$set": {"party_id": body.party_id or "", "party_type": "customer" if kind == "payment_in" else "supplier",
                     "party_name": name, "sample_narration": (rows[0].get("description") or "")[:140],
                     "category": body.category or rows[0].get("category") or ""},
            "$setOnInsert": {"id": new_id(), "key": rule_key, "created_at": now_iso(),
                             "created_by": user.get("name") or user.get("email") or ""},
            "$inc": {"hits": len(rows)},
        }, upsert=True)
        saved_rule = True
    await write_audit(user.get("name", ""), "bank_entries_created", "bank_statement", sid,
                      {"kind": kind, "rows": len(rows),
                       "total": round(sum(c["amount"] for c in created), 2)})
    left = await db.bank_txns.count_documents(
        {"statement_id": sid, "status": {"$in": ["suggested", "suspense", "unmatched"]}})
    return {"ok": True, "kind": kind, "created": created, "count": len(created),
            "rule_saved": saved_rule, "remaining": left}


@api.post("/bank-statements/{sid}/transactions/{tid}/unlink")
async def unlink_bank_match(sid: str, tid: str,
                            user=Depends(require_roles("admin", "accountant"))):
    """Undo an approval and release the ERP record. Links are reversible by design."""
    t = await db.bank_txns.find_one({"id": tid, "statement_id": sid}, {"_id": 0})
    if not t:
        raise HTTPException(404, "Transaction not found")
    coll = _bank_match_coll(t.get("match_type"))
    # Release every record the row claimed, not just the first — a settlement that unlinks
    # partially would strand the rest as reconciled against a row that no longer points at them.
    mids = [m for m in (list(t.get("match_ids") or []) + [t.get("match_id") or ""]) if m]
    removed = []
    if coll is not None and mids:
        mids = list(set(mids))
        # An entry this screen CREATED has no life of its own — it exists only because the bank
        # row did. Undoing the link has to take it with it, or Unlink quietly leaves a real
        # expense in the books that nobody typed and nothing points at. An entry that was merely
        # MATCHED is somebody else's record and is only released, never touched.
        born_here = await coll.find(
            {"id": {"$in": mids}, "source": _BANK_ENTRY_SOURCE, "created_from_bank_txn": tid},
            {"_id": 0, "id": 1, "code": 1, "amount": 1, "total": 1}).to_list(len(mids) + 1)
        born_ids = [r["id"] for r in born_here]
        if born_ids:
            await coll.delete_many({"id": {"$in": born_ids}})
            removed = [{"id": r["id"], "code": r.get("code") or "",
                        "amount": r.get("total") if r.get("total") is not None else r.get("amount")}
                       for r in born_here]
        rest = [m for m in mids if m not in set(born_ids)]
        if rest:
            await coll.update_many({"id": {"$in": rest}}, {"$set": {"bank_txn_id": ""}})
    await db.bank_txns.update_one({"id": tid}, {"$set": {
        "status": "unmatched", "match_type": "", "match_id": "", "match_code": "",
        "match_ids": [], "match_codes": [], "settlement_total": 0,
        "short_by": 0, "short_reason": "",
        "match_confidence": 0, "match_reason": "", "approved_by": "", "approved_at": "",
    }})
    if removed:
        await write_audit(user.get("name", ""), "bank_entry_deleted_on_unlink",
                          t.get("match_type") or "entry", tid,
                          {"removed": removed, "statement_id": sid})
    return {"ok": True, "deleted_entries": removed}


@api.post("/bank-statements/{sid}/transactions/{tid}/ignore")
async def ignore_bank_txn(sid: str, tid: str,
                          user=Depends(require_roles("admin", "accountant"))):
    res = await db.bank_txns.update_one({"id": tid, "statement_id": sid},
                                        {"$set": {"status": "ignored"}})
    if not res.matched_count:
        raise HTTPException(404, "Transaction not found")
    return {"ok": True}


@api.get("/bank-rules")
async def list_bank_rules(user=Depends(get_current_user)):
    return await list_collection(db.bank_rules, sort_key="hits")


@api.delete("/bank-rules/{rid}")
async def delete_bank_rule(rid: str,
                           user=Depends(require_roles("admin", "accountant"))):
    res = await db.bank_rules.delete_one({"id": rid})
    if not res.deleted_count:
        raise HTTPException(404, "Rule not found")
    return {"ok": True}

# ---- Document Masters (Terms & Conditions, prefixes, payment terms, bank) ----
async def _get_setting(key, default):
    doc = await db.settings.find_one({"_id": key}, {"_id": 0})
    return doc.get("value", default) if doc else default

async def _put_setting(key, value):
    await db.settings.update_one({"_id": key}, {"$set": {"value": value}}, upsert=True)

MASTER_KEYS = {"doc_terms": "masters_doc_terms", "payment_terms": "masters_payment_terms",
               "prefixes": "masters_prefixes", "company_bank": "masters_company_bank",
               "tds_sections": "masters_tds_sections", "doc_custom_fields": "masters_doc_custom_fields",
               "currency": "masters_currency", "theme": "masters_theme"}

# Company currency. Stored per company rather than per browser so screens, PDFs and exports all
# agree. `locale` matters as much as the symbol: en-IN groups 4290878 as 42,90,878 (lakh/crore)
# while en-US gives 4,290,878, and an Indian invoice with Western grouping reads as foreign.
DEFAULT_CURRENCY = {"code": "INR", "symbol": "\u20b9", "locale": "en-IN"}

# Theme colour. One hex; the frontend derives hover/active/border shades from it.
DEFAULT_THEME = {"hex": "#D1001C", "name": "Blood Orange"}

DEFAULT_DOC_CUSTOM_FIELDS = [
    {"name": "Transport Name", "enabled": True, "type": "text"},
    {"name": "Vehicle Number", "enabled": True, "type": "text"},
    {"name": "Delivery Date", "enabled": True, "type": "date"},
    {"name": "Delivery Location", "enabled": True, "type": "text"},
]

DEFAULT_TDS_SECTIONS = [
    {"section": "192", "name": "Payment of salary", "rate": 1.0},
    {"section": "194C", "name": "Contractors — HUF/Individual", "rate": 1.0},
    {"section": "194C", "name": "Contractors — Others", "rate": 2.0},
    {"section": "194J", "name": "Technical services", "rate": 2.0},
    {"section": "194J", "name": "Professional services", "rate": 10.0},
]

@api.get("/masters")
async def get_masters(user=Depends(get_current_user)):
    """Every masters section in ONE query instead of eight.

    This returns about a kilobyte but was taking 2.3 seconds, because eight sequential
    _get_setting() calls are eight separate round-trips to Atlas at roughly 280ms each. The
    latency was the entire cost; the data was never the problem. Same response shape as before.
    """
    wanted = {
        "doc_terms": (MASTER_KEYS["doc_terms"], {}),
        "payment_terms": (MASTER_KEYS["payment_terms"], []),
        "prefixes": (MASTER_KEYS["prefixes"], {}),
        "company_bank": (MASTER_KEYS["company_bank"], {}),
        "tds_sections": (MASTER_KEYS["tds_sections"], DEFAULT_TDS_SECTIONS),
        "doc_custom_fields": (MASTER_KEYS["doc_custom_fields"], DEFAULT_DOC_CUSTOM_FIELDS),
        "currency": (MASTER_KEYS["currency"], DEFAULT_CURRENCY),
        "theme": (MASTER_KEYS["theme"], DEFAULT_THEME),
    }
    found: Dict[str, Any] = {}
    async for d in db.settings.find({"_id": {"$in": [k for k, _ in wanted.values()]}}):
        found[d["_id"]] = d.get("value")
    # A stored doc with no "value" falls back to the default, matching _get_setting exactly.
    return {name: (found[key] if found.get(key) is not None else default)
            for name, (key, default) in wanted.items()}

@api.put("/masters/{section}")
async def put_masters(section: str, body: dict,
                      user=Depends(require_roles("admin"))):
    # Masters holds the bank details printed on every invoice. Admin only: a compromised
    # or disgruntled staff login must not be able to redirect customer payments.
    if section not in MASTER_KEYS:
        raise HTTPException(400, "Unknown masters section")
    await _put_setting(MASTER_KEYS[section], (body or {}).get("value"))
    return {"ok": True}

@api.get("/settings/opening-balances")
async def get_opening_balances(user=Depends(get_current_user)):
    return await _get_setting("opening_balances", {"capital": 0, "opening_stock": 0, "as_of": ""})

@api.put("/settings/opening-balances")
async def put_opening_balances(body: dict, user=Depends(require_roles("admin", "manager", "accountant", "ca"))):
    b = body or {}
    await _put_setting("opening_balances", {
        "capital": float(b.get("capital", 0) or 0),
        "opening_stock": float(b.get("opening_stock", 0) or 0),
        "as_of": b.get("as_of", "") or "",
    })
    return {"ok": True}

@api.post("/admin/seed-masters")
async def seed_masters(user=Depends(require_roles("admin", "manager"))):
    """Load Denplex's real Vyapar masters (T&C library, FY prefixes, payment terms, bank) as ERP defaults."""
    doc_terms = {
        "Sale Invoice": "*Subject to Ahmedabad jurisdiction only\n1) The bill must be paid within due date otherwise interest @18% will be charged extra\n2) Goods once sold will not be taken back.\n3) Our responsibility ceases on delivery the goods to the carrier.\n4) Payment requested by CASH/CHEQUE/Bank Transfer only\n5) If any rejection or rework occurs please notify within 10 days of material receipt; after that it won't be accepted.",
        "Sale Order": "Thanks for doing business with us!",
        "Delivery Challan": "1. Handle the equipment with care and take all necessary precautions to prevent damage.\n2. Keep the equipment in good working condition and perform routine cleaning and maintenance.\n3. Do not modify, tamper with, or repair the equipment without prior written consent.\n4. If the equipment is damaged, a damage fee will be charged based on the extent of damage.",
        "Estimate Quotation": "•\tPayment Terms : 50% advance, 50% against delivery\n•\tDelivery Time : 15-20 working days\n•\tFreight : Extra at actual\n•\tStock : Ex-works Ahmedabad",
        "Proforma Invoice": "Thanks for doing business with us!",
        "Purchase Bill": "Thanks for doing business with us!",
        "Purchase Order": "1. All consignments must carry proper documents, like invoices, test certificates etc.\n2. Invoice must have PO No., Material No., HSN/SAC Code, Vendor No., full address with our PAN & GSTIN.\n3. Test certificate does not relieve responsibility for product quality; results from our QA dept. shall be final.\n4. If goods are not delivered as per schedule, Denplex may buy elsewhere and supplier shall be liable for actual costs and damages.\n5. On any non-compliance of GST provisions (Returns/E-way/E-invoice) resulting in ITC loss, the supplier shall indemnify such loss with interest & penalty.",
    }
    payment_terms = [
        {"name": "Due on Receipt", "days": 0, "is_default": False},
        {"name": "Net 15", "days": 15, "is_default": False},
        {"name": "Net 30", "days": 30, "is_default": True},
        {"name": "Net 45", "days": 45, "is_default": False},
        {"name": "Net 60", "days": 60, "is_default": False},
    ]
    prefixes = {"invoice": "2627/", "purchase_order": "2025-26/", "proforma": "202526",
                "sale_order": "SO-26-", "credit_note": "CN-26-", "delivery_challan": "DC-26-"}
    company_bank = {"account_name": "Denplex Engineering Company", "bank_name": "IndusInd Bank, Bodakdev",
                    "account_no": "259033338999", "ifsc": "INDB0000232", "upi": "denplexengineering-1@okicici"}
    await _put_setting(MASTER_KEYS["doc_terms"], doc_terms)
    await _put_setting(MASTER_KEYS["payment_terms"], payment_terms)
    await _put_setting(MASTER_KEYS["prefixes"], prefixes)
    await _put_setting(MASTER_KEYS["company_bank"], company_bank)
    await _put_setting(MASTER_KEYS["tds_sections"], DEFAULT_TDS_SECTIONS)
    await _put_setting(MASTER_KEYS["doc_custom_fields"], DEFAULT_DOC_CUSTOM_FIELDS)
    # also create a Bank account from these details if none exists yet
    await _ensure_accounts_seeded()
    if not await db.fin_accounts.find_one({"name": company_bank["account_name"]}):
        await db.fin_accounts.insert_one(FinAccount(
            name=company_bank["account_name"], type="bank", opening_balance=1066594.5,
            bank_name=company_bank["bank_name"], account_no=company_bank["account_no"],
            ifsc=company_bank["ifsc"], upi=company_bank["upi"], is_default=True).model_dump())
    return {"ok": True, "doc_terms": len(doc_terms), "payment_terms": len(payment_terms), "prefixes": len(prefixes)}

@api.post("/inventory/movements")
async def create_movement(m: StockMovement, user=Depends(require_roles("admin", "manager", "trial", "employee"))):
    item = await db.items.find_one({"id": m.item_id}, {"_id": 0})
    if not item:
        raise HTTPException(404, "Item not found")
    qty = float(m.qty)
    new_oh = item["qty_on_hand"]
    new_ip = item.get("qty_in_process", 0)
    loc = (m.location or "").strip()
    by_loc = dict(item.get("qty_by_location") or {})
    cur_loc = float(by_loc.get(loc, 0)) if loc else 0
    if m.type == "in":
        new_oh += qty
        if loc: by_loc[loc] = cur_loc + qty
    elif m.type == "out":
        new_oh -= qty
        if loc: by_loc[loc] = cur_loc - qty
    elif m.type == "adjust":
        # set the chosen location to qty (or the grand total if no location given)
        if loc:
            by_loc[loc] = qty
            new_oh = sum(float(v) for v in by_loc.values())
        else:
            new_oh = qty
    elif m.type == "in_process":
        new_ip += qty
        new_oh -= qty
        if loc: by_loc[loc] = cur_loc - qty
    await db.items.update_one({"id": m.item_id}, {"$set": {"qty_on_hand": new_oh, "qty_in_process": new_ip, "qty_by_location": by_loc}})
    doc = m.model_dump()
    doc["item_sku"] = item["sku"]
    doc["item_name"] = item["name"]
    doc["by_user"] = user["name"]
    await db.movements.insert_one(doc)

    # ===== M.4b hook: auto-record material state movement =====
    try:
        state_from, state_to = "", ""
        if m.type == "in":
            state_to = "raw"
        elif m.type == "out":
            state_from = "raw"
        elif m.type == "in_process":
            state_from = "raw"
            state_to = "wip"
        # "adjust" sets qty directly — no state movement recorded
        if state_from or state_to:
            await record_state_movement(
                item_id=m.item_id,
                item_sku=item["sku"],
                item_name=item["name"],
                qty=qty,
                from_state=state_from,
                to_state=state_to,
                ref_type="StockMovement",
                ref_id=doc.get("id", ""),
                ref_code=(m.ref or "") if hasattr(m, "ref") else "",
                note=(m.notes or "") if hasattr(m, "notes") else "",
                user_email=user.get("email", "") if isinstance(user, dict) else "",
            )
    except Exception as _e:
        # Non-fatal — never fail the main movement because of state tracking
        try: logger.warning(f"Material state hook failed (non-fatal): {_e}")
        except Exception: pass
    # ===== end M.4b hook =====

    return serialize(doc)

@api.get("/inventory/movements")
async def list_movements(user=Depends(get_current_user)):
    return await list_collection(db.movements)

@api.get("/inventory/locations")
async def get_inventory_locations(user=Depends(get_current_user)):
    s = await db.settings.find_one({"_id": "inventory_locations"})
    return {"locations": (s or {}).get("locations", DEFAULT_LOCATIONS)}

@api.put("/inventory/locations")
async def set_inventory_locations(body: dict, user=Depends(require_roles("admin", "manager"))):
    locs = [str(x).strip() for x in (body.get("locations") or []) if str(x).strip()]
    if not locs:
        locs = list(DEFAULT_LOCATIONS)
    await db.settings.update_one({"_id": "inventory_locations"}, {"$set": {"locations": locs}}, upsert=True)
    return {"locations": locs}

@api.post("/inventory/transfer")
async def transfer_stock(t: StockTransfer, user=Depends(require_roles("admin", "manager", "trial", "employee"))):
    """Move qty of an item from one location to another. Grand total qty_on_hand
    is unchanged; only the per-location split shifts. Records a 'transfer' movement."""
    item = await db.items.find_one({"id": t.item_id}, {"_id": 0})
    if not item:
        raise HTTPException(404, "Item not found")
    frm = (t.from_location or "").strip(); to = (t.to_location or "").strip()
    qty = float(t.qty)
    if not frm or not to:
        raise HTTPException(400, "from_location and to_location are required")
    if frm == to:
        raise HTTPException(400, "Source and destination must differ")
    if qty <= 0:
        raise HTTPException(400, "Quantity must be greater than zero")
    by_loc = dict(item.get("qty_by_location") or {})
    if float(by_loc.get(frm, 0)) < qty:
        raise HTTPException(400, f"Not enough stock at {frm} (have {by_loc.get(frm, 0)}, need {qty})")
    by_loc[frm] = float(by_loc.get(frm, 0)) - qty
    by_loc[to] = float(by_loc.get(to, 0)) + qty
    await db.items.update_one({"id": t.item_id}, {"$set": {"qty_by_location": by_loc}})
    doc = StockMovement(item_id=t.item_id, item_sku=item["sku"], item_name=item["name"],
                        type="transfer", qty=qty, location=frm, to_location=to,
                        notes=t.notes or "", by_user=user.get("name", "")).model_dump()
    await db.movements.insert_one(doc)
    return {"ok": True, "qty_by_location": by_loc}

# ---------------------------------------------------------------------------
# Stock Adjustments — add/reduce stock WITH A REASON (Vyapar parity: opening
# stock, damage, correction, scrap...). Auditable register + movement trail.
# ---------------------------------------------------------------------------
STOCK_ADJ_REASONS = ["Opening Stock", "Physical Count Correction", "Damaged", "Lost / Theft",
                     "Scrap", "Sample / Testing", "Internal Use", "Other"]

class StockAdjustmentIn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    item_id: str
    adj_type: Literal["add", "reduce"]
    qty: float
    reason: str = "Other"
    at_price: float = 0            # optional value per unit for the adjustment
    location: Optional[str] = ""
    date: Optional[str] = ""
    notes: Optional[str] = ""

@api.get("/inventory/adjustment-reasons")
async def get_adjustment_reasons(user=Depends(get_current_user)):
    return {"reasons": STOCK_ADJ_REASONS}

@api.post("/inventory/adjustments")
async def create_stock_adjustment(a: StockAdjustmentIn, user=Depends(require_roles("admin", "manager", "trial"))):
    item = await db.items.find_one({"id": a.item_id}, {"_id": 0})
    if not item:
        raise HTTPException(404, "Item not found")
    qty = float(a.qty)
    if qty <= 0:
        raise HTTPException(400, "Quantity must be greater than zero")
    signed = qty if a.adj_type == "add" else -qty
    new_oh = float(item.get("qty_on_hand") or 0) + signed
    by_loc = dict(item.get("qty_by_location") or {})
    loc = (a.location or "").strip()
    if loc:
        by_loc[loc] = float(by_loc.get(loc, 0)) + signed
    code = await gen_code("ADJ", "stock_adjustment")
    doc = {"id": new_id(), "code": code, "item_id": a.item_id, "item_sku": item["sku"],
           "item_name": item["name"], "adj_type": a.adj_type, "qty": qty,
           "reason": (a.reason or "Other").strip(), "at_price": float(a.at_price or 0),
           "value": round(qty * float(a.at_price or 0), 2), "location": loc,
           "date": (a.date or now_iso()[:10]), "notes": (a.notes or "").strip(),
           "qty_before": float(item.get("qty_on_hand") or 0), "qty_after": new_oh,
           "by_user": user.get("name", ""), "created_at": now_iso()}
    await db.items.update_one({"id": a.item_id}, {"$set": {"qty_on_hand": new_oh, "qty_by_location": by_loc}})
    await db.stock_adjustments.insert_one(doc)
    # movement trail entry
    mv = StockMovement(item_id=a.item_id, item_sku=item["sku"], item_name=item["name"],
                       type=("in" if a.adj_type == "add" else "out"), qty=qty, location=loc,
                       ref=code, notes=f"Stock adjustment: {doc['reason']}",
                       by_user=user.get("name", "")).model_dump()
    await db.movements.insert_one(mv)
    await write_audit(user.get("name", ""), "stock_adjustment", "inventory", doc["id"],
                      {"item": item["name"], "type": a.adj_type, "qty": qty, "reason": doc["reason"]})
    return serialize(doc)

@api.get("/inventory/adjustments")
async def list_stock_adjustments(q: Optional[str] = None, user=Depends(get_current_user)):
    docs = await db.stock_adjustments.find({}, {"_id": 0}).sort("created_at", -1).to_list(5000)
    if q:
        ql = q.lower()
        docs = [d for d in docs if ql in (d.get("item_name", "") + d.get("item_sku", "") + d.get("reason", "") + d.get("code", "")).lower()]
    return docs

@api.delete("/inventory/adjustments/{aid}")
async def delete_stock_adjustment(aid: str, user=Depends(require_roles("admin", "manager"))):
    doc = await db.stock_adjustments.find_one({"id": aid}, {"_id": 0})
    if not doc:
        raise HTTPException(404, "Adjustment not found")
    # reverse the stock effect so delete = undo
    item = await db.items.find_one({"id": doc["item_id"]}, {"_id": 0})
    if item:
        signed = -float(doc["qty"]) if doc["adj_type"] == "add" else float(doc["qty"])
        by_loc = dict(item.get("qty_by_location") or {})
        if doc.get("location"):
            by_loc[doc["location"]] = float(by_loc.get(doc["location"], 0)) + signed
        await db.items.update_one({"id": doc["item_id"]},
                                  {"$set": {"qty_on_hand": float(item.get("qty_on_hand") or 0) + signed,
                                            "qty_by_location": by_loc}})
    _ = await _recycle("stock_adjustments", "Stock Adjustment", doc, user) if "_recycle" in globals() else None
    await db.stock_adjustments.delete_one({"id": aid})
    await write_audit(user.get("name", ""), "stock_adjustment_deleted", "inventory", aid,
                      {"item": doc.get("item_name"), "qty": doc.get("qty"), "reversed": True})
    return {"ok": True, "reversed": True}

BILL_EXTRACT_PROMPT = (
    "You are an accounts clerk for a precision-machining company. Read this purchase bill / "
    "tax invoice and extract its data. Return ONLY a JSON object, no prose: "
    "{\"supplier_name\":str, \"gstin\":str, \"bill_number\":str, \"bill_date\":str, "
    "\"items\":[{\"description\":str, \"hsn\":str, \"qty\":number, \"uom\":str, "
    "\"rate\":number, \"gst_rate\":number, \"amount\":number}], "
    "\"sub_total\":number, \"tax\":number, \"total\":number}. "
    "rate = price per unit before tax; gst_rate = the GST percent (e.g. 18); amount = line total. "
    "Use empty string or 0 when a field is missing. Capture every line item."
)

def _parse_bill_json(text: str):
    import json
    t = (text or "").strip()
    if "```" in t:
        for part in t.split("```"):
            part = part.strip()
            if part.startswith("json"):
                part = part[4:].strip()
            if part.startswith("{") or part.startswith("["):
                t = part; break
    if not t.startswith("{") and "{" in t and "}" in t:
        t = t[t.index("{"): t.rindex("}") + 1]
    try:
        raw = json.loads(t)
    except Exception:
        return {"supplier_name": "", "bill_number": "", "items": []}
    items = []
    for it in (raw.get("items") or []):
        if not isinstance(it, dict):
            continue
        desc = str(it.get("description") or it.get("name") or "").strip()
        if not desc:
            continue
        items.append({
            "description": desc,
            "hsn": str(it.get("hsn") or "").strip(),
            "qty": it.get("qty") or it.get("quantity") or 0,
            "uom": it.get("uom") or "pcs",
            "rate": it.get("rate") or it.get("price") or 0,
            "gst_rate": it.get("gst_rate") or it.get("gst") or 18,
            "amount": it.get("amount") or 0,
        })
    return {
        "supplier_name": str(raw.get("supplier_name") or "").strip(),
        "gstin": str(raw.get("gstin") or "").strip(),
        "bill_number": str(raw.get("bill_number") or raw.get("invoice_no") or "").strip(),
        "bill_date": str(raw.get("bill_date") or "").strip(),
        "items": items,
        "sub_total": raw.get("sub_total") or 0,
        "tax": raw.get("tax") or 0,
        "total": raw.get("total") or 0,
    }

@api.post("/inventory/scan-bill")
async def scan_bill(payload: BillScanIn, user=Depends(require_roles("admin", "manager", "trial"))):
    """AI bill OCR via Claude vision. Returns {extracted:{supplier_name, bill_number, items:[...]}}."""
    if not ANTHROPIC_API_KEY:
        raise HTTPException(503, "AI bill scanning is not configured. Set ANTHROPIC_API_KEY in the backend environment.")
    raw = (payload.image_base64 or "").split(",")[-1].strip()
    if not raw:
        raise HTTPException(400, "Empty image")
    mime = (payload.mime or "image/jpeg").lower()
    if "pdf" in mime:
        block = {"type": "document", "source": {"type": "base64", "media_type": "application/pdf", "data": raw}}
    else:
        media = mime if mime.startswith("image/") else "image/jpeg"
        block = {"type": "image", "source": {"type": "base64", "media_type": media, "data": raw}}
    body = {"model": QC_VISION_MODEL, "max_tokens": 3000,
            "messages": [{"role": "user", "content": [block, {"type": "text", "text": BILL_EXTRACT_PROMPT}]}]}
    headers = {"x-api-key": ANTHROPIC_API_KEY, "anthropic-version": "2023-06-01", "content-type": "application/json"}
    try:
        async with httpx.AsyncClient(timeout=120) as cx:
            r = await cx.post(f"{ANTHROPIC_BASE_URL}/v1/messages", json=body, headers=headers)
    except Exception as e:
        raise HTTPException(502, f"Could not reach the vision API: {e}")
    if r.status_code >= 400:
        raise HTTPException(502, f"Vision API error {r.status_code}: {r.text[:300]}")
    try:
        data = r.json()
        text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
    except Exception as e:
        raise HTTPException(502, f"Unexpected vision API response: {e}")
    return {"extracted": _parse_bill_json(text)}

# ---------------- BOM ----------------
@api.post("/bom")
async def create_bom(b: BOM, user=Depends(require_roles("admin", "manager", "production", "design", "trial"))):
    doc = b.model_dump()
    doc["code"] = await gen_code("BOM", "bom")
    # Back-fill parent part name + lines from PartMaster references
    if doc.get("parent_part_id") and not doc.get("parent_part_number"):
        p = await db.parts.find_one({"id": doc["parent_part_id"]}, {"_id": 0, "part_number": 1, "name": 1})
        if p:
            doc["parent_part_number"] = p.get("part_number", "")
            if not doc.get("product_name"): doc["product_name"] = p.get("name", "")
    for line in doc.get("lines", []):
        if line.get("component_part_id") and not line.get("component_part_number"):
            p = await db.parts.find_one({"id": line["component_part_id"]}, {"_id": 0, "part_number": 1, "name": 1, "sourcing": 1})
            if p:
                line["component_part_number"] = p.get("part_number", "")
                line["component_part_name"] = p.get("name", "")
                if not line.get("sourcing"): line["sourcing"] = p.get("sourcing", "")
    if not doc.get("design_code"):
        doc["design_code"] = f"DSGN-{datetime.now(timezone.utc).strftime('%y%m')}-{await next_seq('design'):04d}"
    await db.boms.insert_one(doc)
    return serialize(doc)

@api.get("/bom")
async def list_bom(user=Depends(get_current_user)):
    return await list_collection(db.boms)

@api.put("/bom/{bid}")
async def update_bom(bid: str, b: BOM, user=Depends(require_roles("admin", "manager", "production", "design"))):
    data = b.model_dump(); data.pop("id", None); data.pop("created_at", None)
    await db.boms.update_one({"id": bid}, {"$set": data})
    return {"ok": True}

@api.delete("/bom/{bid}")
async def del_bom(bid: str, user=Depends(require_roles("admin", "manager", "production", "design"))):
    await db.boms.delete_one({"id": bid})
    return {"ok": True}

# ---------------- Work Orders ----------------
@api.post("/work-orders")
async def create_wo(w: WorkOrder, user=Depends(require_roles("admin", "manager", "production", "trial", "employee"))):
    doc = w.model_dump()
    doc["code"] = await gen_code("WO", "wo")
    await db.work_orders.insert_one(doc)
    if doc.get("customer_id"):
        await db.customers.update_one({"id": doc["customer_id"]}, {"$inc": {"orders_count": 1}})
        cust = await db.customers.find_one({"id": doc["customer_id"]}, {"_id": 0})
        if cust and cust.get("orders_count", 0) >= 2:
            await db.customers.update_one({"id": doc["customer_id"]}, {"$set": {"customer_type": "repeat"}})
    return serialize(doc)

@api.get("/work-orders")
async def list_wo(user=Depends(get_current_user)):
    return await list_collection(db.work_orders)

async def _wo_status_hook(wid, prev, data, user):
    try:
        old_status = (prev or {}).get("status", "")
        new_status = data.get("status", "")
        TRANSITIONS = {
            ("planned", "in_progress"): ("raw", "wip"),
            ("in_progress", "qc"):       ("wip", "inspection_hold"),
        }
        if old_status == new_status:
            return
        trans = (old_status, new_status)
        if trans not in TRANSITIONS:
            return
        from_state, to_state = TRANSITIONS[trans]
        qty = float(data.get("qty") or (prev or {}).get("qty", 0) or 0)
        if qty <= 0:
            return
        await record_state_movement(
            item_name=(data.get("product") or (prev or {}).get("product", "")),
            part_number=(data.get("part_number") or (prev or {}).get("part_number", "")),
            qty=qty, from_state=from_state, to_state=to_state,
            ref_type="WO", ref_id=wid,
            ref_code=(prev or {}).get("code", "") or wid,
            note=f"WO status: {old_status} -> {new_status}",
            user_email=user.get("email", "") if isinstance(user, dict) else "",
        )
    except Exception as _e:
        try: logger.warning(f"WO hook failed: {_e}")
        except Exception: pass

@api.put("/work-orders/{wid}")
async def update_wo(wid: str, w: WorkOrder, user=Depends(require_roles("admin", "manager", "production"))):
    prev = await db.work_orders.find_one({"id": wid}, {"_id": 0})
    data = w.model_dump(); data.pop("id", None); data.pop("created_at", None)
    await db.work_orders.update_one({"id": wid}, {"$set": data})
    await _wo_status_hook(wid, prev, data, user)
    return {"ok": True}

@api.delete("/work-orders/{wid}")
async def del_wo(wid: str, user=Depends(require_roles("admin", "manager"))):
    doc = await db.work_orders.find_one({"id": wid}, {"_id": 0})
    await _recycle("work_orders", "Work Order", doc, user)
    await db.work_orders.delete_one({"id": wid})
    return {"ok": True}

# ---------------- Job Cards ----------------
@api.post("/job-cards")
async def create_jc(j: JobCard, user=Depends(require_roles("admin", "manager", "production", "trial", "employee"))):
    doc = j.model_dump()
    doc["code"] = await gen_code("JC", "jc")
    wo = await db.work_orders.find_one({"id": j.work_order_id}, {"_id": 0})
    if wo:
        doc["work_order_code"] = wo.get("code", "")
    await db.job_cards.insert_one(doc)
    return serialize(doc)

@api.get("/job-cards")
async def list_jc(user=Depends(get_current_user)):
    return await list_collection(db.job_cards)

@api.put("/job-cards/{jid}")
async def update_jc(jid: str, j: JobCard, user=Depends(require_roles("admin", "manager", "production"))):
    data = j.model_dump(); data.pop("id", None); data.pop("created_at", None)
    await db.job_cards.update_one({"id": jid}, {"$set": data})
    return {"ok": True}

@api.delete("/job-cards/{jid}")
async def del_jc(jid: str, user=Depends(require_roles("admin", "manager", "production"))):
    await db.job_cards.delete_one({"id": jid})
    return {"ok": True}

# ---------------- Machines (master) ----------------
class Machine(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=new_id)
    code: Optional[str] = None
    name: str
    machine_type: Optional[str] = ""        # CNC Turning, VMC, Surface Grinder, Bandsaw ...
    group: Optional[str] = ""               # work-center group (for future capacity planning)
    status: Literal["available", "running", "maintenance", "idle"] = "available"
    hourly_rate: float = 0                  # machine-hour cost (used as default $/hr for machining quotes)
    location: Optional[str] = ""
    is_active: bool = True
    notes: Optional[str] = ""
    # ---- Machining-quote fields (added for STEP-upload cycle-time/cost estimator) ----
    axes: int = 3                           # TOTAL physical axes: 3, 4, or 5 (indexed positioning count, not simultaneous)
    simultaneous_axes: int = 3              # how many of those axes interpolate together in one continuous cut.
                                             # axes=5, simultaneous_axes=4 = a "4+1" machine (4-axis simultaneous +
                                             # 5th-axis indexed-only, e.g. COSMOS VMC 1370 w/ AUTOCAM rotary table).
                                             # axes==simultaneous_axes = true N-axis-simultaneous.
    controller_type: Optional[str] = ""     # Fanuc, Siemens, Haas, Mach3, LinuxCNC, GRBL, Heidenhain, Mitsubishi ...
    travel_x_mm: float = 0                  # mill work envelope; 0 = not set
    travel_y_mm: float = 0
    travel_z_mm: float = 0
    turning_dia_mm: float = 0               # lathe swing/turning diameter; 0 = not a lathe
    turning_length_mm: float = 0            # lathe between-centers length
    rotary_axis: Optional[str] = ""         # free-text notes, e.g. "trunnion table" or "" if none
    rotary_table_model: Optional[str] = ""  # e.g. "AUTOCAM ROTARY 250 ACR"
    rotary_table_dia_mm: float = 0          # rotary/indexing table diameter, 0 = not set
    rotary_angle_min_deg: float = 0         # e.g. -30
    rotary_angle_max_deg: float = 0         # e.g. 110
    spindle_max_rpm: float = 0
    rapid_feed_mm_min: float = 10000        # rapid traverse rate, used for non-cutting move time in cycle estimate
    # ---- Ownership: our own machine, or a supplier's that we subcontract to ----
    # Defaults to in_house so every machine already on file keeps its current meaning.
    ownership: Literal["in_house", "supplier"] = "in_house"
    supplier_id: Optional[str] = ""
    supplier_name: Optional[str] = ""
    # A subcontract job-work rate is ALL-IN: the supplier's quote already covers their machine,
    # operator, power, factory overhead and margin. Our costing adds overhead on top of the
    # machine cost, so for a supplier machine that would double-count — the quote endpoint
    # forces overhead to 0 when this is true. An in-house rate is normally machine-only.
    rate_is_all_inclusive: bool = False
    created_at: str = Field(default_factory=now_iso)


# ---------------------------------------------------------------------------
# Machine type presets — starting points for "add a machine I don't own yet"
# ---------------------------------------------------------------------------
# WHERE THESE NUMBERS COME FROM, AND HOW MUCH TO TRUST THEM:
#
# The CNC figures are anchored on advertised Indian job-work listings (IndiaMART / TradeIndia,
# checked Oct 2026): VMC job work ₹250-600/hr depending on material and part size, CNC turning
# ₹300-450/hr. Those are ASKING prices on a lead-generation site — real quotes move with batch
# size, material, tolerance, city and how much the supplier wants the work, and they tend to sit
# at the low end of what a job actually costs once setup and rejections are counted.
#
# The conventional-machine figures (manual lathe, milling, drilling, grinding) are NOT from
# published data — there is no reliable public source for them. They are ordinary market
# expectation for a small Gujarat shop and should be treated as the weakest numbers here.
#
# So: these are seeds to get a quote moving, not prices. Every one is editable, and the moment
# Neel has two or three real supplier quotes for a machine type, those should replace the seed.
# The UI says as much rather than presenting these as authoritative.
MACHINE_TYPE_PRESETS = [
    # key, label, suggested ₹/hr, axes, simultaneous, sensible envelope defaults
    {"key": "vmc_small",      "label": "VMC / CNC Milling — small (up to 600×400)",
     "machine_type": "VMC", "hourly_rate": 450, "axes": 3, "simultaneous_axes": 3,
     "travel_x_mm": 600, "travel_y_mm": 400, "travel_z_mm": 450, "spindle_max_rpm": 8000,
     "confidence": "listing-anchored"},
    {"key": "vmc_large",      "label": "VMC / CNC Milling — large (1000×500+)",
     "machine_type": "VMC", "hourly_rate": 650, "axes": 3, "simultaneous_axes": 3,
     "travel_x_mm": 1300, "travel_y_mm": 700, "travel_z_mm": 600, "spindle_max_rpm": 8000,
     "confidence": "listing-anchored"},
    {"key": "vmc_4axis",      "label": "VMC with 4th axis (rotary table)",
     "machine_type": "VMC", "hourly_rate": 800, "axes": 4, "simultaneous_axes": 4,
     "travel_x_mm": 800, "travel_y_mm": 500, "travel_z_mm": 500, "spindle_max_rpm": 10000,
     "confidence": "estimate"},
    {"key": "vmc_5axis",      "label": "5-axis machining centre",
     "machine_type": "VMC", "hourly_rate": 1800, "axes": 5, "simultaneous_axes": 5,
     "travel_x_mm": 600, "travel_y_mm": 500, "travel_z_mm": 450, "spindle_max_rpm": 12000,
     "confidence": "estimate — few in the region, rate varies widely"},
    {"key": "cnc_turning",    "label": "CNC Turning centre / CNC lathe",
     "machine_type": "CNC Turning", "hourly_rate": 400, "axes": 2, "simultaneous_axes": 2,
     "turning_dia_mm": 250, "turning_length_mm": 500, "spindle_max_rpm": 3500,
     "confidence": "listing-anchored"},
    {"key": "cnc_turnmill",   "label": "CNC Turn-mill (driven tools / Y-axis)",
     "machine_type": "CNC Turning", "hourly_rate": 750, "axes": 4, "simultaneous_axes": 3,
     "turning_dia_mm": 200, "turning_length_mm": 450, "spindle_max_rpm": 4000,
     "confidence": "estimate"},
    {"key": "lathe_manual",   "label": "Conventional / manual lathe",
     "machine_type": "Lathe", "hourly_rate": 220, "axes": 2, "simultaneous_axes": 2,
     "turning_dia_mm": 300, "turning_length_mm": 1000, "spindle_max_rpm": 1500,
     "confidence": "weak — no public source"},
    {"key": "milling_manual", "label": "Conventional milling machine",
     "machine_type": "Milling", "hourly_rate": 250, "axes": 3, "simultaneous_axes": 1,
     "travel_x_mm": 700, "travel_y_mm": 300, "travel_z_mm": 350, "spindle_max_rpm": 1800,
     "confidence": "weak — no public source"},
    {"key": "drilling",       "label": "Radial / pillar drilling machine",
     "machine_type": "Drilling", "hourly_rate": 180, "axes": 1, "simultaneous_axes": 1,
     "spindle_max_rpm": 2000,
     "confidence": "weak — no public source"},
    {"key": "surface_grind",  "label": "Surface grinder",
     "machine_type": "Surface Grinder", "hourly_rate": 350, "axes": 3, "simultaneous_axes": 1,
     "travel_x_mm": 600, "travel_y_mm": 300, "travel_z_mm": 300,
     "confidence": "weak — no public source"},
    {"key": "cylindrical_grind", "label": "Cylindrical grinder",
     "machine_type": "Cylindrical Grinder", "hourly_rate": 450, "axes": 2, "simultaneous_axes": 1,
     "turning_dia_mm": 200, "turning_length_mm": 600,
     "confidence": "weak — no public source"},
    {"key": "edm_wirecut",    "label": "Wire-cut EDM",
     "machine_type": "Wire EDM", "hourly_rate": 600, "axes": 4, "simultaneous_axes": 4,
     "travel_x_mm": 400, "travel_y_mm": 300, "travel_z_mm": 250,
     "confidence": "estimate"},
    {"key": "edm_sinker",     "label": "Sinker / die-sinking EDM",
     "machine_type": "EDM", "hourly_rate": 700, "axes": 3, "simultaneous_axes": 1,
     "travel_x_mm": 400, "travel_y_mm": 300, "travel_z_mm": 300,
     "confidence": "estimate"},
    {"key": "bandsaw",        "label": "Bandsaw / cutting",
     "machine_type": "Bandsaw", "hourly_rate": 150, "axes": 1, "simultaneous_axes": 1,
     "confidence": "weak — no public source"},
]


@api.get("/machines/presets")
async def machine_type_presets(user=Depends(get_current_user)):
    """Starting-point machine profiles for adding a supplier's machine.

    Returned with their confidence label so the UI can show how much to trust each rate
    rather than presenting all of them as equally solid."""
    return {
        "presets": MACHINE_TYPE_PRESETS,
        "note": ("Suggested rates are starting points for an Indian SME shop, not quotations. "
                 "CNC figures are anchored on advertised job-work listings (Oct 2026); "
                 "conventional-machine figures have no reliable public source. Replace each one "
                 "with your own supplier's quoted rate as soon as you have it."),
    }

@api.post("/machines")
async def create_machine(m: Machine, user=Depends(require_roles("admin", "manager", "production", "trial"))):
    doc = m.model_dump()
    if not doc.get("code"):
        doc["code"] = await gen_code("MC", "machine")
    await db.machines.insert_one(doc)
    return serialize(doc)

@api.get("/machines")
async def list_machines(user=Depends(get_current_user)):
    return await list_collection(db.machines)

@api.put("/machines/{mid}")
async def update_machine(mid: str, m: Machine, user=Depends(require_roles("admin", "manager", "production"))):
    data = m.model_dump(); data.pop("id", None); data.pop("created_at", None)
    await db.machines.update_one({"id": mid}, {"$set": data})
    return {"ok": True}

@api.delete("/machines/{mid}")
async def del_machine(mid: str, user=Depends(require_roles("admin", "manager"))):
    await db.machines.delete_one({"id": mid})
    return {"ok": True}

# ---------------- Machining-quote cutting parameters (per material) ----------------
# Conservative carbide-tooling assumptions for a small job shop; NOT a substitute for real
# feeds/speeds tuning per job. Deliberately kept in the main backend (not the machining-service
# microservice) so the numbers can be tuned without touching/redeploying the FreeCAD service.
# vc = cutting speed (surface speed, m/min). fz = feed per tooth (mm, milling).
# f_drill / f_turn = feed per revolution (mm, drilling / turning). density = g/cm3 (for weight est.).
MATERIAL_CUTTING_PARAMS: Dict[str, Dict[str, float]] = {
    "MS":         {"vc_mill": 90,  "vc_drill": 25, "vc_turn": 110, "fz_mill": 0.08, "f_drill": 0.15, "f_turn": 0.20, "density": 7.85},
    "Mild Steel": {"vc_mill": 90,  "vc_drill": 25, "vc_turn": 110, "fz_mill": 0.08, "f_drill": 0.15, "f_turn": 0.20, "density": 7.85},
    "SS304":      {"vc_mill": 60,  "vc_drill": 18, "vc_turn": 80,  "fz_mill": 0.06, "f_drill": 0.12, "f_turn": 0.15, "density": 8.00},
    "SS316":      {"vc_mill": 55,  "vc_drill": 15, "vc_turn": 70,  "fz_mill": 0.06, "f_drill": 0.10, "f_turn": 0.13, "density": 8.00},
    "Aluminium":  {"vc_mill": 300, "vc_drill": 90, "vc_turn": 350, "fz_mill": 0.12, "f_drill": 0.20, "f_turn": 0.25, "density": 2.70},
    "Brass":      {"vc_mill": 200, "vc_drill": 60, "vc_turn": 250, "fz_mill": 0.10, "f_drill": 0.18, "f_turn": 0.22, "density": 8.50},
    "Gun Metal":  {"vc_mill": 150, "vc_drill": 45, "vc_turn": 180, "fz_mill": 0.10, "f_drill": 0.15, "f_turn": 0.20, "density": 8.72},
    "Nylon":      {"vc_mill": 250, "vc_drill": 80, "vc_turn": 300, "fz_mill": 0.15, "f_drill": 0.20, "f_turn": 0.25, "density": 1.15},
    "Teflon":     {"vc_mill": 180, "vc_drill": 60, "vc_turn": 220, "fz_mill": 0.12, "f_drill": 0.18, "f_turn": 0.22, "density": 2.20},
    "Delrin":     {"vc_mill": 250, "vc_drill": 80, "vc_turn": 300, "fz_mill": 0.15, "f_drill": 0.20, "f_turn": 0.25, "density": 1.41},
    "Titanium":   {"vc_mill": 35,  "vc_drill": 12, "vc_turn": 45,  "fz_mill": 0.05, "f_drill": 0.08, "f_turn": 0.10, "density": 4.43},
}
MATERIAL_TYPES = list(MATERIAL_CUTTING_PARAMS.keys())


# ---------------- Work Order Operations (MES routing) ----------------
class WOOperation(BaseModel):
    """A single routing operation on a Work Order — the MES layer.
    Operation -> Machine -> Operator -> Status -> Time."""
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=new_id)
    work_order_id: str = ""
    work_order_code: Optional[str] = ""
    seq: int = 0                              # routing sequence (10, 20, 30 ...)
    operation: str                            # Cutting, CNC Turning, Grinding, QC ...
    machine: Optional[str] = ""               # machine name / code
    machine_id: Optional[str] = ""
    operator: Optional[str] = ""              # operator name
    operator_id: Optional[str] = ""
    status: Literal["pending", "running", "done", "hold"] = "pending"
    planned_minutes: float = 0
    actual_minutes: float = 0
    qty_done: float = 0
    started_at: Optional[str] = ""
    finished_at: Optional[str] = ""
    notes: Optional[str] = ""
    photos: List[str] = []                    # base64 inspection photos from shopfloor
    created_at: str = Field(default_factory=now_iso)

def _op_minutes(start_iso: str, end_iso: str) -> float:
    try:
        s = datetime.fromisoformat((start_iso or "").replace("Z", "+00:00"))
        e = datetime.fromisoformat((end_iso or "").replace("Z", "+00:00"))
        return round(max(0.0, (e - s).total_seconds() / 60.0), 1)
    except Exception:
        return 0.0

async def _wo_or_404(wid: str):
    wo = await db.work_orders.find_one({"id": wid}, {"_id": 0})
    if not wo:
        raise HTTPException(404, "Work order not found")
    return wo

@api.get("/work-orders/{wid}/operations")
async def list_wo_operations(wid: str, user=Depends(get_current_user)):
    ops = await db.wo_operations.find({"work_order_id": wid}, {"_id": 0}).to_list(500)
    ops.sort(key=lambda o: (o.get("seq", 0), o.get("created_at", "")))
    return ops

@api.post("/work-orders/{wid}/operations")
async def add_wo_operation(wid: str, op: WOOperation, user=Depends(require_roles("admin", "manager", "production", "trial", "employee"))):
    wo = await _wo_or_404(wid)
    doc = op.model_dump()
    doc["work_order_id"] = wid
    doc["work_order_code"] = wo.get("code", "")
    if not doc.get("seq"):
        last = await db.wo_operations.find(
            {"work_order_id": wid}, {"_id": 0, "seq": 1}).sort("seq", -1).to_list(1)
        doc["seq"] = (last[0]["seq"] + 10) if last else 10
    await db.wo_operations.insert_one(doc)
    return serialize(doc)

@api.put("/work-orders/{wid}/operations/{op_id}")
async def update_wo_operation(wid: str, op_id: str, op: WOOperation, user=Depends(require_roles("admin", "manager", "production"))):
    data = op.model_dump(); data.pop("id", None); data.pop("created_at", None)
    data.pop("work_order_id", None); data.pop("work_order_code", None)
    if data.get("started_at") and data.get("finished_at"):
        data["actual_minutes"] = _op_minutes(data["started_at"], data["finished_at"])
    await db.wo_operations.update_one({"id": op_id, "work_order_id": wid}, {"$set": data})
    return {"ok": True}

@api.delete("/work-orders/{wid}/operations/{op_id}")
async def del_wo_operation(wid: str, op_id: str, user=Depends(require_roles("admin", "manager", "production"))):
    await db.wo_operations.delete_one({"id": op_id, "work_order_id": wid})
    return {"ok": True}

@api.post("/work-orders/{wid}/operations/{op_id}/start")
async def start_wo_operation(wid: str, op_id: str, user=Depends(require_roles("admin", "manager", "production", "trial", "employee"))):
    now = now_iso()
    await db.wo_operations.update_one(
        {"id": op_id, "work_order_id": wid},
        {"$set": {"status": "running", "started_at": now}},
    )
    wo = await db.work_orders.find_one({"id": wid}, {"_id": 0})
    if wo and wo.get("status") == "planned":
        await db.work_orders.update_one({"id": wid}, {"$set": {"status": "in_progress"}})
    return {"ok": True, "started_at": now}

@api.post("/work-orders/{wid}/operations/{op_id}/complete")
async def complete_wo_operation(wid: str, op_id: str, qty_done: Optional[float] = None,
                                user=Depends(require_roles("admin", "manager", "production", "trial", "employee"))):
    op = await db.wo_operations.find_one({"id": op_id, "work_order_id": wid}, {"_id": 0})
    if not op:
        raise HTTPException(404, "Operation not found")
    now = now_iso()
    started = op.get("started_at") or now
    upd = {"status": "done", "finished_at": now, "started_at": started,
           "actual_minutes": _op_minutes(started, now)}
    if qty_done is not None:
        upd["qty_done"] = qty_done
    await db.wo_operations.update_one({"id": op_id, "work_order_id": wid}, {"$set": upd})
    remaining = await db.wo_operations.count_documents(
        {"work_order_id": wid, "status": {"$ne": "done"}})
    if remaining == 0:
        wo = await db.work_orders.find_one({"id": wid}, {"_id": 0})
        if wo and wo.get("status") in ("planned", "in_progress"):
            await db.work_orders.update_one({"id": wid}, {"$set": {"status": "qc"}})
    return {"ok": True, "finished_at": now, "actual_minutes": upd["actual_minutes"]}

@api.post("/work-orders/{wid}/operations/{op_id}/hold")
async def hold_wo_operation(wid: str, op_id: str, user=Depends(require_roles("admin", "manager", "production", "trial", "employee"))):
    """Put an operation on hold (status only — preserves photos/timings)."""
    res = await db.wo_operations.update_one(
        {"id": op_id, "work_order_id": wid}, {"$set": {"status": "hold"}})
    if res.matched_count == 0:
        raise HTTPException(404, "Operation not found")
    return {"ok": True}

class OpPhotoIn(BaseModel):
    photo: str  # base64 (data URL or raw)

@api.post("/work-orders/{wid}/operations/{op_id}/photo")
async def add_op_photo(wid: str, op_id: str, body: OpPhotoIn, user=Depends(require_roles("admin", "manager", "production", "trial", "employee"))):
    """Shopfloor: attach an inspection photo to an operation (mobile)."""
    photo = (body.photo or "").split(",")[-1].strip()  # strip data-URL prefix if present
    if not photo:
        raise HTTPException(400, "Empty photo")
    op = await db.wo_operations.find_one({"id": op_id, "work_order_id": wid}, {"_id": 0, "photos": 1})
    if op is None:
        raise HTTPException(404, "Operation not found")
    photos = (op.get("photos") or [])[:19]  # cap at 20 total
    photos.append(await _drive_offload(photo, f"shopfloor-{wid}-{op_id}-{len(photos)}.jpg", "image/jpeg", "Shopfloor Photos"))
    await db.wo_operations.update_one({"id": op_id, "work_order_id": wid}, {"$set": {"photos": photos}})
    return {"ok": True, "photo_count": len(photos)}

@api.get("/work-orders/{wid}/operations/{op_id}/photos")
async def get_op_photos(wid: str, op_id: str, user=Depends(get_current_user)):
    op = await db.wo_operations.find_one({"id": op_id, "work_order_id": wid}, {"_id": 0, "photos": 1})
    if op is None:
        raise HTTPException(404, "Operation not found")
    out = []
    for ph in (op.get("photos") or []):
        if isinstance(ph, str) and ph.startswith("gdrive:"):
            try:
                data = await _resolve_b64_or_drive(ph)
                out.append("data:image/jpeg;base64," + base64.b64encode(data).decode())
            except Exception:
                out.append("")
        elif isinstance(ph, str) and ph.startswith("data:"):
            out.append(ph)
        else:
            out.append("data:image/jpeg;base64," + str(ph))
    return {"photos": out}

@api.post("/work-orders/{wid}/operations/seed-from-part")
async def seed_operations_from_part(wid: str, user=Depends(require_roles("admin", "manager", "production", "trial", "employee"))):
    """Generate routing operations from the WO part's Part Master process list."""
    wo = await _wo_or_404(wid)
    part = None
    pn = wo.get("part_number") or ""
    if pn:
        part = await db.parts.find_one({"part_number": pn}, {"_id": 0})
    if not part:
        raise HTTPException(404, "No Part Master matches this work order's part number. "
                                 "Create the part (with a process list) first.")
    processes = part.get("process") or []
    if not processes:
        raise HTTPException(400, "The matched Part Master has no process list to seed from.")
    existing = await db.wo_operations.count_documents({"work_order_id": wid})
    if existing:
        raise HTTPException(400, "This work order already has operations. Delete them to re-seed.")
    created = []
    seq = 10
    cyc = float(part.get("cycle_time_minutes") or 0)
    qty = float(wo.get("qty") or 0)
    for p in processes:
        doc = WOOperation(
            work_order_id=wid, work_order_code=wo.get("code", ""),
            seq=seq, operation=str(p),
            planned_minutes=round(cyc * qty, 1) if (cyc and qty) else 0,
        ).model_dump()
        await db.wo_operations.insert_one(doc)
        created.append(serialize(doc))
        seq += 10
    return {"ok": True, "created": created, "count": len(created)}


# ---------------- Helper: totals ----------------
def _resolve_charges(extra_charges: Optional[List[Dict[str, Any]]], subtotal: float) -> tuple:
    """Resolve freight / P&F charges against a line subtotal.

    Shared by both totals functions so a charge behaves identically on a quotation, an order,
    a bill and an invoice — the figure must not change as a document is converted downstream.

    Each charge is either a flat `amount` or `pct` of the pre-tax subtotal, and may carry its own
    `gst_rate`. A percentage resolves to an amount which is written back onto the charge, so
    everything reading `amount` keeps working without knowing percentages exist.

    Returns (charges_total, charges_gst). Both are 0 for a charge carrying neither field, which
    is every charge stored before this existed — so no historical total can move.
    """
    charges_total = 0.0
    charges_gst = 0.0
    for c in (extra_charges or []):
        pct = float(c.get("pct", 0) or 0)
        amt = round(subtotal * pct / 100.0, 2) if pct else round(float(c.get("amount", 0) or 0), 2)
        if pct:
            c["amount"] = amt
        charges_total += amt
        charges_gst += amt * float(c.get("gst_rate", 0) or 0) / 100.0
    return round(charges_total, 2), round(charges_gst, 2)


def compute_totals(lines: List[Dict[str, Any]], round_off: float = 0,
                   extra_charges: Optional[List[Dict[str, Any]]] = None) -> Dict[str, float]:
    subtotal = 0.0; gst_total = 0.0
    for l in lines:
        amt = float(l.get("qty", 0)) * float(l.get("rate", 0))
        amt -= amt * float(l.get("discount_pct", 0) or 0) / 100.0
        amt -= float(l.get("discount_amount", 0) or 0)
        if amt < 0:
            amt = 0.0
        gst = amt * float(l.get("gst_rate", 0)) / 100.0
        subtotal += amt; gst_total += gst
    # Charge GST joins gst_total rather than standing apart, for the same reason as on an
    # invoice: it is tax on this document and the PDF's tax line has to agree with the total.
    charges_total, charges_gst = _resolve_charges(extra_charges, subtotal)
    gst_total += charges_gst
    return {"subtotal": round(subtotal, 2), "gst_total": round(gst_total, 2),
            "charges_total": charges_total, "charges_gst": charges_gst,
            "total": round(subtotal + gst_total + charges_total + float(round_off or 0), 2)}

# ---------------- Quotations ----------------
class QuoteEstimateIn(BaseModel):
    image_base64: str = ""
    mime: str = "image/png"
    material: str = ""
    qty: float = 1
    part_name: str = ""

QUOTE_ESTIMATE_PROMPT = (
    "You are a senior estimator at a precision-machining / jigs & fixtures company. From this "
    "engineering drawing, estimate a manufacturing quote AND draft techno-commercial content. "
    "Return ONLY JSON, no prose: {\"part_name\":str, \"process_sequence\":[str], "
    "\"machining_minutes_per_pc\":number, \"material_cost_per_pc\":number, \"machining_cost_per_pc\":number, "
    "\"suggested_unit_price\":number, \"assumptions\":str, \"key_highlights\":[str], "
    "\"technical_specifications\":[str], \"cycle_of_operation\":[str], \"inspection_criteria\":[str], "
    "\"scope_of_buyer\":[str]}. All money in INR. suggested_unit_price = (material + machining) per piece "
    "plus a reasonable margin (~25-35%). key_highlights: 3-5 selling points. technical_specifications: key "
    "material/tolerances/specs. cycle_of_operation: ordered manufacturing or usage steps. inspection_criteria: "
    "what is checked. scope_of_buyer: what the customer must provide. Be realistic for an Indian SME shop."
)

def _loads_tolerant(t):
    """Parse JSON, salvaging truncated output by closing open strings/arrays/objects."""
    import json, re
    t = (t or "").strip()
    if "```" in t:
        for part in t.split("```"):
            part = part.strip()
            if part.startswith("json"):
                part = part[4:].strip()
            if part.startswith("{"):
                t = part; break
    if not t.startswith("{") and "{" in t:
        t = t[t.index("{"):]
    try:
        return json.loads(t)
    except Exception:
        pass
    instr = False; esc = False; depth_obj = 0; depth_arr = 0
    for ch in t:
        if esc: esc = False; continue
        if ch == "\\": esc = True; continue
        if ch == '"': instr = not instr; continue
        if instr: continue
        if ch == '{': depth_obj += 1
        elif ch == '}': depth_obj -= 1
        elif ch == '[': depth_arr += 1
        elif ch == ']': depth_arr -= 1
    s2 = t + ('"' if instr else "")
    s2 = re.sub(r',\s*$', '', s2.rstrip())
    s2 = s2 + ("]" * max(0, depth_arr)) + ("}" * max(0, depth_obj))
    try:
        return json.loads(s2)
    except Exception:
        return {}

def _parse_quote_json(text: str):
    raw = _loads_tolerant(text)
    if not isinstance(raw, dict) or not raw:
        return {}
    return {
        "part_name": str(raw.get("part_name") or "").strip(),
        "process_sequence": [str(x) for x in (raw.get("process_sequence") or []) if str(x).strip()],
        "machining_minutes_per_pc": raw.get("machining_minutes_per_pc") or 0,
        "material_cost_per_pc": raw.get("material_cost_per_pc") or 0,
        "machining_cost_per_pc": raw.get("machining_cost_per_pc") or 0,
        "suggested_unit_price": raw.get("suggested_unit_price") or 0,
        "assumptions": str(raw.get("assumptions") or "").strip(),
        "key_highlights": [str(x) for x in (raw.get("key_highlights") or []) if str(x).strip()],
        "technical_specifications": [str(x) for x in (raw.get("technical_specifications") or []) if str(x).strip()],
        "cycle_of_operation": [str(x) for x in (raw.get("cycle_of_operation") or []) if str(x).strip()],
        "inspection_criteria": [str(x) for x in (raw.get("inspection_criteria") or []) if str(x).strip()],
        "scope_of_buyer": [str(x) for x in (raw.get("scope_of_buyer") or []) if str(x).strip()],
    }

@api.post("/quotations/ai-estimate")
async def ai_quote_estimate(body: QuoteEstimateIn, user=Depends(require_roles("admin", "manager", "sales", "trial"))):
    """AI Quote Generator: drawing + material -> machining time, costs, process, suggested price."""
    if not ANTHROPIC_API_KEY:
        raise HTTPException(503, "AI quote estimation is not configured. Set ANTHROPIC_API_KEY in the backend environment.")
    raw = (body.image_base64 or "").split(",")[-1].strip()
    if not raw:
        raise HTTPException(400, "Please attach a drawing (PDF or image).")
    mime = (body.mime or "image/png").lower()
    if "pdf" in mime:
        block = {"type": "document", "source": {"type": "base64", "media_type": "application/pdf", "data": raw}}
    else:
        media = mime if mime.startswith("image/") else "image/png"
        block = {"type": "image", "source": {"type": "base64", "media_type": media, "data": raw}}
    ctx = f"Material: {body.material or 'unspecified'}. Quantity: {body.qty or 1} pcs. Part name: {body.part_name or '(read from drawing)'}.\n"
    payload = {"model": QC_VISION_MODEL, "max_tokens": 4000,
               "messages": [{"role": "user", "content": [block, {"type": "text", "text": ctx + QUOTE_ESTIMATE_PROMPT}]}]}
    headers = {"x-api-key": ANTHROPIC_API_KEY, "anthropic-version": "2023-06-01", "content-type": "application/json"}
    try:
        async with httpx.AsyncClient(timeout=120) as cx:
            r = await cx.post(f"{ANTHROPIC_BASE_URL}/v1/messages", json=payload, headers=headers)
    except Exception as e:
        raise HTTPException(502, f"Could not reach the vision API: {e}")
    if r.status_code >= 400:
        raise HTTPException(502, f"Vision API error {r.status_code}: {r.text[:300]}")
    try:
        data = r.json()
        text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
    except Exception as e:
        raise HTTPException(502, f"Unexpected vision API response: {e}")
    est = _parse_quote_json(text)
    if not est:
        raise HTTPException(502, "Could not parse an estimate from the drawing.")
    return {"estimate": est}


# ---------------- Quotation Word (.docx) generator ----------------
_QD_BANK = [("GST No.", "24AALFD1671P1Z2"), ("PAN Card No.", "AALFD1671P"),
            ("MSME UDYAM No.", "UDYAM-GJ-09-0005351"), ("Account Name", "DENPLEX ENGINEERING COMPANY"),
            ("Bank Name", "INDUSIND BANK"), ("Branch", "BODAKDEV BRANCH"),
            ("IFSC Code", "INDB0000232"), ("A/C Number", "259033338999")]
_QD_TERMS = [("Payment Terms", "{payment}"),
             ("Delivery Timeline", "Within 35-45 working days from date of PO and receipt of advance payment."),
             ("Installation & Commissioning (I&C)", "{ic}"),
             ("Standard Warranty", "1 year / standard warranty for electronic parts provided by manufacturer."),
             ("Packaging & Forwarding (P&F)", "Charges applicable at actuals."),
             ("Freight", "To be borne by the buyer at actuals."),
             ("GST", "18% applicable as per prevailing tax laws."),
             ("Offer Validity", "{validity} days from the date of quotation."),
             ("Site Visit", "{sitevisit}"),
             ("Jurisdiction", "All disputes are subject to Ahmedabad jurisdiction only.")]

def build_quotation_docx(d, fmt="general"):
    """Render a Denplex-letterhead quotation as editable .docx (general | techno)."""
    import io as _io
    from docx import Document
    from docx.shared import Pt, RGBColor, Mm
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml.ns import qn
    from docx.oxml import OxmlElement
    RED = RGBColor(0xCC, 0x00, 0x00); BLACK = RGBColor(0x1A, 0x1A, 0x1A)
    GREY = RGBColor(0x55, 0x55, 0x55); WHITE = RGBColor(0xFF, 0xFF, 0xFF)
    LETTERHEAD = str(ROOT_DIR / "letterhead.docx")

    def shade(cell, hexc):
        tcPr = cell._tc.get_or_add_tcPr(); sh = OxmlElement('w:shd')
        sh.set(qn('w:val'), 'clear'); sh.set(qn('w:fill'), hexc); tcPr.append(sh)
    def borders(table, color="999999", sz="4"):
        tblPr = table._tbl.tblPr; b = OxmlElement('w:tblBorders')
        for edge in ('top', 'left', 'bottom', 'right', 'insideH', 'insideV'):
            e = OxmlElement('w:' + edge); e.set(qn('w:val'), 'single'); e.set(qn('w:sz'), sz)
            e.set(qn('w:space'), '0'); e.set(qn('w:color'), color); b.append(e)
        tblPr.append(b)
    def run(par, text, size=10, bold=False, color=BLACK):
        r = par.add_run(text); r.font.size = Pt(size); r.font.bold = bold
        r.font.color.rgb = color; r.font.name = "Arial"; return r
    def li(doc, marker="•  "):
        par = doc.add_paragraph(); par.paragraph_format.left_indent = Mm(5)
        par.paragraph_format.space_after = Pt(2); run(par, marker, 9); return par
    def kv(doc, k, v):
        par = li(doc); run(par, f"{k}: ", 9, True); run(par, v, 9)
    def heading(doc, text):
        par = doc.add_paragraph(); par.paragraph_format.space_before = Pt(6)
        par.paragraph_format.space_after = Pt(2); run(par, text, 12, True, RED); return par
    def inr(n):
        try: return f"₹ {float(n):,.0f}/-"
        except Exception: return str(n)

    try:
        doc = Document(LETTERHEAD)
    except Exception:
        doc = Document()
    doc._body.clear_content()
    try:
        nrm = doc.styles["Normal"].font; nrm.name = "Arial"; nrm.size = Pt(10)
    except Exception:
        pass

    t = doc.add_table(rows=3, cols=2); borders(t)
    run(t.cell(0, 0).paragraphs[0], "TO,", 9, True); run(t.cell(0, 1).paragraphs[0], f"Date: {d['date']}", 9, True)
    run(t.cell(1, 0).paragraphs[0], d.get('attn', ''), 9); run(t.cell(1, 1).paragraphs[0], f"Qtn. No.: {d.get('qtn_no','')}", 9)
    run(t.cell(2, 0).paragraphs[0], d.get('customer', ''), 9, True); run(t.cell(2, 1).paragraphs[0], d.get('customer_addr', ''), 8)
    doc.add_paragraph()

    par = doc.add_paragraph(); par.alignment = WD_ALIGN_PARAGRAPH.CENTER; run(par, d.get('title', 'Quotation'), 14, True, BLACK)
    if d.get('subtitle'):
        ps = doc.add_paragraph(); ps.alignment = WD_ALIGN_PARAGRAPH.CENTER; run(ps, d['subtitle'], 10, False, GREY)
    doc.add_paragraph()

    def pricing():
        tb = doc.add_table(rows=1, cols=5); borders(tb)
        for i, cn in enumerate(["Sr.", "Description", "Qty", "Rate (INR)", "Total (INR)"]):
            run(tb.rows[0].cells[i].paragraphs[0], cn, 9, True, WHITE); shade(tb.rows[0].cells[i], "1A1A1A")
        sub = 0
        for i, line in enumerate(d['lines'], 1):
            row = tb.add_row().cells; tot = float(line['qty']) * float(line['rate']); sub += tot
            run(row[0].paragraphs[0], str(i), 9); run(row[1].paragraphs[0], line['description'], 9)
            run(row[2].paragraphs[0], str(line['qty']), 9)
            run(row[3].paragraphs[0], inr(line['rate']) if float(line['rate']) else "Included", 9)
            run(row[4].paragraphs[0], inr(tot) if tot else "Included", 9)
        gst = sub * 0.18
        for label, val, hexc, white in [("Sub Total", sub, "EFEFEF", False), ("GST @ 18%", gst, "EFEFEF", False), ("GRAND TOTAL (INR)", sub + gst, "CC0000", True)]:
            row = tb.add_row().cells; m = row[0].merge(row[1]).merge(row[2]).merge(row[3])
            run(m.paragraphs[0], label, 9, True, WHITE if white else BLACK); m.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.RIGHT
            run(row[4].paragraphs[0], inr(val), 9, True, WHITE if white else BLACK)
            for cc in row: shade(cc, hexc)

    def photos():
        if d.get('photos'):
            heading(doc, "Concept Image (For Reference)")
            for ph in d['photos'][:3]:
                try: doc.add_paragraph().add_run().add_picture(_io.BytesIO(ph), width=Mm(120))
                except Exception: pass

    def terms(num=""):
        heading(doc, f"{num}Terms & Conditions")
        tv = {"payment": d.get('payment', "50% advance, balance before dispatch"), "ic": d.get('ic', "Not applicable"),
              "validity": str(d.get('validity', 7)), "sitevisit": d.get('sitevisit', "Not applicable")}
        for k, v in _QD_TERMS: kv(doc, k, v.format(**tv))

    def bank(num=""):
        heading(doc, f"{num}Company Details & Bank Details")
        for k, v in _QD_BANK: kv(doc, k, v)

    if fmt == "techno":
        if d.get('highlights'):
            box = doc.add_table(rows=1, cols=1); borders(box, "CC0000"); shade(box.cell(0, 0), "FBE9E9")
            run(box.cell(0, 0).paragraphs[0], "KEY HIGHLIGHTS", 10, True, RED)
            for hl in d['highlights']: run(box.cell(0, 0).add_paragraph(), f"•  {hl}", 9)
            doc.add_paragraph()
        heading(doc, "1.  Pricing Summary"); pricing(); doc.add_paragraph()
        heading(doc, "2.  Technical Specifications")
        for x in d.get('specs', []): run(li(doc), x, 9)
        heading(doc, "3.  Standard Proposed Cycle of Operation")
        for i, x in enumerate(d.get('cycle', []), 1): run(li(doc, f"{i}.  "), x, 9)
        heading(doc, "4.  Inspection Criteria")
        for x in d.get('inspection', []): run(li(doc), x, 9)
        heading(doc, "5.  Scope of Buyer")
        for x in d.get('scope', []): run(li(doc), x, 9)
        photos(); terms("6.  "); bank("7.  ")
    else:
        photos(); pricing(); doc.add_paragraph(); terms(); bank()

    doc.add_paragraph(); run(doc.add_paragraph(), "Looking forward to your kind acknowledgement.", 9, True)
    run(doc.add_paragraph(), "\nFor DENPLEX ENGINEERING COMPANY\n\n\nAuthorised Signatory", 9, True)
    out = _io.BytesIO(); doc.save(out); return out.getvalue()


class QuoteDocLine(BaseModel):
    description: str = ""
    qty: float = 1
    rate: float = 0

class QuoteDocIn(BaseModel):
    format: str = "general"
    date: str = ""
    qtn_no: str = ""
    attn: str = ""
    customer: str = ""
    customer_addr: str = ""
    title: str = "Quotation"
    subtitle: str = ""
    lines: List[QuoteDocLine] = []
    highlights: List[str] = []
    specs: List[str] = []
    cycle: List[str] = []
    inspection: List[str] = []
    scope: List[str] = []
    photos: List[str] = []
    payment: str = ""
    ic: str = ""
    validity: int = 7
    sitevisit: str = ""

@api.post("/quotations/docx")
async def quotation_docx(body: QuoteDocIn, user=Depends(require_roles("admin", "manager", "sales", "trial"))):
    """Generate an editable Word quotation (general | techno) on the Denplex letterhead."""
    photos = []
    for ph in (body.photos or []):
        try: photos.append(base64.b64decode((ph or "").split(",")[-1]))
        except Exception: pass
    data = {
        "date": body.date or datetime.now(timezone.utc).strftime("%d-%m-%Y"),
        "qtn_no": body.qtn_no or "", "attn": body.attn or "",
        "customer": body.customer or "", "customer_addr": body.customer_addr or "",
        "title": body.title or "Quotation", "subtitle": body.subtitle or "",
        "lines": [{"description": l.description, "qty": l.qty, "rate": l.rate} for l in body.lines] or [{"description": "Item", "qty": 1, "rate": 0}],
        "highlights": body.highlights, "specs": body.specs, "cycle": body.cycle,
        "inspection": body.inspection, "scope": body.scope, "photos": photos,
        "payment": body.payment or "50% advance with PO, balance before dispatch",
        "ic": body.ic or "As applicable", "validity": body.validity or 7,
        "sitevisit": body.sitevisit or "As applicable",
    }
    fmt = "techno" if (body.format or "").lower().startswith("techno") else "general"
    try:
        blob = build_quotation_docx(data, fmt)
    except Exception as e:
        raise HTTPException(500, f"Could not generate the Word document: {e}")
    fname = f"Quotation-{(body.qtn_no or 'draft').replace('/', '-')}.docx"
    return Response(content=blob,
                    media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    headers={"Content-Disposition": f"attachment; filename={fname}"})

@api.post("/quotations")
async def create_quote(q: Quotation, user=Depends(require_roles("admin", "manager", "sales", "trial"))):
    doc = q.model_dump()
    doc["code"] = await gen_code("QT", "quote")
    t = compute_totals([l for l in doc["lines"]], 0, doc.get("extra_charges"))
    doc.update(t)
    await db.quotations.insert_one(doc)
    return serialize(doc)

@api.get("/quotations")
async def list_quotes(user=Depends(get_current_user)):
    return await list_collection(db.quotations)

@api.put("/quotations/{qid}")
async def update_quote(qid: str, q: Quotation, user=Depends(require_roles("admin", "manager", "sales"))):
    data = q.model_dump(); data.pop("id", None); data.pop("created_at", None)
    t = compute_totals(data["lines"], 0, data.get("extra_charges")); data.update(t)
    await db.quotations.update_one({"id": qid}, {"$set": data})
    return {"ok": True}

@api.delete("/quotations/{qid}")
async def del_quote(qid: str, user=Depends(require_roles("admin", "manager", "sales"))):
    doc = await db.quotations.find_one({"id": qid}, {"_id": 0})
    await _recycle("quotations", "Quotation", doc, user)
    await db.quotations.delete_one({"id": qid})
    return {"ok": True}

# ---------------- Purchase Orders ----------------
@api.post("/purchase-orders")
async def create_po(p: PurchaseOrder, user=Depends(require_roles("admin", "manager", "accountant", "trial"))):
    doc = p.model_dump()
    doc["code"] = (p.code or "").strip() or await gen_code("PO", "po")
    t = compute_totals(doc["lines"], doc.get("round_off", 0), doc.get("extra_charges")); doc.update(t)
    await db.purchase_orders.insert_one(doc)
    return serialize(doc)

@api.get("/purchase-orders")
async def list_po(user=Depends(get_current_user)):
    return await list_collection(db.purchase_orders)

@api.get("/purchase-orders/{pid}")
async def get_po(pid: str, user=Depends(get_current_user)):
    doc = await db.purchase_orders.find_one({"id": pid}, {"_id": 0})
    if not doc:
        raise HTTPException(404, "Purchase Order not found")
    return serialize(doc)

@api.put("/purchase-orders/{pid}")
async def update_po(pid: str, p: PurchaseOrder, user=Depends(require_roles("admin", "manager", "accountant"))):
    data = p.model_dump(); data.pop("id", None); data.pop("created_at", None)
    t = compute_totals(data["lines"], 0, data.get("extra_charges")); data.update(t)
    await db.purchase_orders.update_one({"id": pid}, {"$set": data})
    return {"ok": True}

@api.delete("/purchase-orders/{pid}")
async def del_po(pid: str, user=Depends(require_roles("admin", "manager"))):
    doc = await db.purchase_orders.find_one({"id": pid}, {"_id": 0})
    await _recycle("purchase_orders", "Purchase Order", doc, user)
    await db.purchase_orders.delete_one({"id": pid})
    return {"ok": True}

@api.get("/purchase-orders/{pid}/receipts")
async def po_receipts_summary(pid: str, user=Depends(get_current_user)):
    """PO lines annotated with cumulative received qty across all its Goods Receipts, plus the list
    of those receipts. Powers the 'New Goods Receipt' form (shows remaining qty per line) and any
    PO-level received-status display."""
    po = await db.purchase_orders.find_one({"id": pid}, {"_id": 0})
    if not po:
        raise HTTPException(404, "Purchase Order not found")
    grns = await db.goods_receipts.find({"po_id": pid}, {"_id": 0}).sort("date", -1).to_list(1000)
    received_by_line: Dict[int, float] = {}
    for g in grns:
        for l in (g.get("lines") or []):
            ln = int(l.get("line_no", -1))
            received_by_line[ln] = received_by_line.get(ln, 0) + float(l.get("received_qty", 0) or 0)
    lines_out = []
    for i, l in enumerate(po.get("lines") or []):
        ordered = float(l.get("qty", 0) or 0)
        received = round(received_by_line.get(i, 0.0), 3)
        lines_out.append({**l, "line_no": i, "ordered_qty": ordered, "received_qty": received,
                           "remaining_qty": round(max(ordered - received, 0), 3)})
    return {"po_id": pid, "po_code": po.get("code"), "supplier_id": po.get("supplier_id"),
            "supplier_name": po.get("supplier_name"), "lines": lines_out, "receipts": grns}

@api.post("/goods-receipts")
async def create_goods_receipt(g: GoodsReceipt, user=Depends(require_roles("admin", "manager", "accountant", "ca", "production", "trial"))):
    po = await db.purchase_orders.find_one({"id": g.po_id}, {"_id": 0})
    if not po:
        raise HTTPException(404, "Purchase Order not found")
    doc = g.model_dump()
    doc["code"] = (g.code or "").strip() or await gen_code("GRN", "goods_receipt")
    doc["po_code"] = po.get("code", "")
    doc["supplier_id"] = po.get("supplier_id", "")
    doc["supplier_name"] = po.get("supplier_name", "")
    await db.goods_receipts.insert_one(doc)
    return serialize(doc)

@api.get("/goods-receipts")
async def list_goods_receipts(user=Depends(get_current_user)):
    return await list_collection(db.goods_receipts, sort_key="date")

@api.get("/goods-receipts/{gid}")
async def get_goods_receipt(gid: str, user=Depends(get_current_user)):
    doc = await db.goods_receipts.find_one({"id": gid}, {"_id": 0})
    if not doc:
        raise HTTPException(404, "Goods Receipt not found")
    return doc

@api.delete("/goods-receipts/{gid}")
async def del_goods_receipt(gid: str, user=Depends(require_roles("admin", "manager", "accountant", "ca", "production"))):
    doc = await db.goods_receipts.find_one({"id": gid}, {"_id": 0})
    await _recycle("goods_receipts", "Goods Receipt", doc, user)
    await db.goods_receipts.delete_one({"id": gid})
    return {"ok": True}

@api.get("/reports/grir")
async def grir_report(date_from: str = "", date_to: str = "", user=Depends(get_current_user)):
    """3-way match: Purchase Order vs Goods Receipt vs Vendor Bill (linked via VendorBill.po_id).
    Everything is compared on a pre-tax (subtotal) basis so GST timing doesn't distort the clearing
    number. For each PO that has at least one Goods Receipt or one linked bill:
      - received_value: sum(received_qty * rate) across all its GRN lines
      - billed_value: sum(subtotal) of vendor_bills whose po_id matches this PO
      - clearing = received_value - billed_value
        (positive => goods received but not yet billed — an accrued-liability gap to chase down;
         negative => billed but goods not fully received — flag before paying)
    """
    pos = await db.purchase_orders.find({}, {"_id": 0}).to_list(20000)
    grns = await db.goods_receipts.find({}, {"_id": 0}).to_list(20000)
    bills = await db.vendor_bills.find({"po_id": {"$exists": True, "$nin": ["", None]}}, {"_id": 0}).to_list(20000)

    received_by_po: Dict[str, float] = {}
    for g in grns:
        pid = g.get("po_id")
        if not pid:
            continue
        for l in (g.get("lines") or []):
            received_by_po[pid] = received_by_po.get(pid, 0) + float(l.get("received_qty", 0) or 0) * float(l.get("rate", 0) or 0)

    billed_by_po: Dict[str, float] = {}
    for b in bills:
        pid = b.get("po_id")
        billed_by_po[pid] = billed_by_po.get(pid, 0) + float(b.get("subtotal", 0) or 0)

    relevant_po_ids = set(received_by_po) | set(billed_by_po)
    rows = []
    for po in pos:
        pid = po.get("id")
        if pid not in relevant_po_ids:
            continue
        if date_from and date_to and not _in_range(po.get("date"), date_from, date_to):
            continue
        received_value = round(received_by_po.get(pid, 0.0), 2)
        billed_value = round(billed_by_po.get(pid, 0.0), 2)
        clearing = round(received_value - billed_value, 2)
        if received_value <= 0.01 and billed_value > 0.01:
            status = "billed_not_received"
        elif billed_value <= 0.01 and received_value > 0.01:
            status = "gr_not_billed"
        elif abs(clearing) <= 1:
            status = "matched"
        else:
            status = "gr_not_billed" if clearing > 0 else "billed_not_received"
        rows.append({
            "po_id": pid, "po_code": po.get("code"), "supplier_name": po.get("supplier_name"),
            "po_date": po.get("date"), "ordered_value": round(float(po.get("subtotal", 0) or 0), 2),
            "received_value": received_value, "billed_value": billed_value,
            "clearing": clearing, "status": status,
        })
    rows.sort(key=lambda r: -abs(r["clearing"]))
    totals = {
        "received_value": round(sum(r["received_value"] for r in rows), 2),
        "billed_value": round(sum(r["billed_value"] for r in rows), 2),
        "clearing": round(sum(r["clearing"] for r in rows), 2),
    }
    return {"rows": rows, "totals": totals}

# ---------------- Invoices ----------------
def compute_invoice_totals(lines: List[Dict[str, Any]], interstate: bool, round_off: float = 0, tds: float = 0,
                           extra_charges: Optional[List[Dict[str, Any]]] = None, tcs: float = 0) -> Dict[str, float]:
    subtotal = 0.0; gst = 0.0
    for l in lines:
        amt = float(l.get("qty", 0)) * float(l.get("rate", 0))
        # per-line discount: percentage first, then a flat amount
        amt -= amt * float(l.get("discount_pct", 0) or 0) / 100.0
        amt -= float(l.get("discount_amount", 0) or 0)
        if amt < 0:
            amt = 0.0
        g = amt * float(l.get("gst_rate", 0)) / 100.0
        subtotal += amt; gst += g
    # Additional charges (freight, P&F, insurance). A charge is either a flat amount or a
    # percentage of the line subtotal, and may itself carry GST.
    #
    # Percentages are taken on the LINE SUBTOTAL — after per-line discounts, before tax. That is
    # what "2% P&F" means on an Indian invoice, and charging a percentage of a tax-inclusive
    # figure would tax the tax.
    #
    # The resolved amount is written back onto the charge dict so everything downstream that
    # reads `amount` — the PDF totals block, exports, the e-invoice payload — keeps working
    # without knowing percentages exist.
    charges_total, charges_gst = _resolve_charges(extra_charges, subtotal)

    # Charge GST is folded into the SAME cgst/sgst/igst buckets as the line tax rather than
    # being reported separately. It is output tax on this invoice: keeping it outside the split
    # would understate GSTR-1 and make the PDF's tax summary disagree with the total.
    gst += charges_gst

    total = subtotal + gst + charges_total + float(round_off or 0) - float(tds or 0) + float(tcs or 0)
    extra = {
        "charges_total": round(charges_total, 2),
        "charges_gst": round(charges_gst, 2),
        "tds": round(float(tds or 0), 2),
        "tcs": round(float(tcs or 0), 2),
    }
    if interstate:
        return {"subtotal": round(subtotal, 2), "cgst": 0.0, "sgst": 0.0, "igst": round(gst, 2), "total": round(total, 2), **extra}
    return {"subtotal": round(subtotal, 2), "cgst": round(gst/2, 2), "sgst": round(gst/2, 2), "igst": 0.0, "total": round(total, 2), **extra}

@api.post("/invoices")
async def create_invoice(inv: Invoice, user=Depends(require_roles("admin", "manager", "accountant", "ca", "trial"))):
    from datetime import timedelta
    doc = inv.model_dump()
    doc["code"] = (inv.code or "").strip() or await gen_code("INV", "invoice")
    doc.update(compute_invoice_totals(doc["lines"], doc.get("is_interstate", False), doc.get("round_off", 0), doc.get("tds", 0), doc.get("extra_charges"), doc.get("tcs", 0)))
    # If an e-way bill number is entered at creation, compute its validity window.
    if doc.get("eway_bill_no") and not doc.get("eway_valid_until"):
        gen = (doc.get("eway_generated_at") or str(doc.get("date", ""))[:10] or datetime.utcnow().date().isoformat())[:10]
        try:
            gen_d = datetime.strptime(gen, "%Y-%m-%d").date()
        except Exception:
            gen_d = datetime.utcnow().date(); gen = gen_d.isoformat()
        days = _eway_validity_days(doc.get("eway_distance_km", 0), doc.get("eway_over_dimensional", False))
        doc["eway_generated_at"] = gen
        doc["eway_valid_until"] = (gen_d + timedelta(days=days)).isoformat()
    await db.invoices.insert_one(doc)
    return serialize(doc)

@api.get("/invoices")
async def list_invoices(user=Depends(get_current_user)):
    return await list_collection(db.invoices)

def _eway_validity_days(distance_km: float, over_dimensional: bool = False) -> int:
    """E-way bill validity: 1 day per 200 km (normal cargo), 1 day per 20 km (over-dimensional). Min 1 day."""
    import math
    per = 20 if over_dimensional else 200
    dist = float(distance_km or 0)
    return max(1, math.ceil(dist / per)) if dist > 0 else 1

def _eway_edit_locked(inv: Dict[str, Any]) -> bool:
    """True when an invoice carries an e-way bill whose validity period has ended → editing is locked."""
    vu = (inv or {}).get("eway_valid_until")
    if (inv or {}).get("eway_bill_no") and vu:
        try:
            return datetime.strptime(str(vu)[:10], "%Y-%m-%d").date() < datetime.utcnow().date()
        except Exception:
            return False
    return False

class EwayBillIn(BaseModel):
    eway_bill_no: Optional[str] = ""
    distance_km: float = 0
    generated_at: Optional[str] = ""           # ISO date; defaults to today
    over_dimensional: bool = False
    details: dict = Field(default_factory=dict)   # full NIC form: dispatch/ship/transport/Part-B/value

@api.post("/invoices/{iid}/eway-bill")
async def record_eway_bill(iid: str, body: EwayBillIn, user=Depends(require_roles("admin", "manager", "accountant", "ca", "trial"))):
    """Record an e-way bill (and its full NIC form data) against an invoice + auto-compute validity.
    NOTE: actually filing to the government NIC system needs a GSP API connection; until then this
    captures the prepared payload and the number you generate on the NIC portal."""
    from datetime import timedelta
    inv = await db.invoices.find_one({"id": iid}, {"_id": 0})
    if not inv:
        raise HTTPException(404, "Invoice not found")
    gen = (body.generated_at or datetime.utcnow().date().isoformat())[:10]
    try:
        gen_d = datetime.strptime(gen, "%Y-%m-%d").date()
    except Exception:
        gen_d = datetime.utcnow().date(); gen = gen_d.isoformat()
    days = _eway_validity_days(body.distance_km, body.over_dimensional)
    valid_until = (gen_d + timedelta(days=days)).isoformat()
    upd = {"eway_bill_no": (body.eway_bill_no or "").strip(), "eway_generated_at": gen,
           "eway_distance_km": float(body.distance_km or 0), "eway_over_dimensional": bool(body.over_dimensional),
           "eway_valid_until": valid_until, "eway_details": body.details or {}}
    await db.invoices.update_one({"id": iid}, {"$set": upd})
    return {"ok": True, "valid_days": days, **upd}

@api.get("/invoices/settled-summary")
async def invoices_settled_summary(user=Depends(get_current_user)):
    """Bulk invoice_id -> settled amount map (reuses _settled_per_invoice with no filter) — powers
    the Sales report page's Total/Received/Balance summary cards + per-row Balance column without
    an N+1 call per invoice. MUST be registered before /invoices/{iid} — FastAPI matches routes in
    registration order, so a literal path like this needs to come first or the {iid} pattern below
    swallows it (iid="settled-summary") and returns a false 404. Hit this bug once already; if you
    add another literal /invoices/<word> route, put it up here too."""
    return await _settled_per_invoice()

@api.get("/invoices/{iid}")
async def get_invoice(iid: str, user=Depends(get_current_user)):
    inv = await db.invoices.find_one({"id": iid}, {"_id": 0})
    if not inv:
        raise HTTPException(404, "Invoice not found")
    return inv

@api.get("/invoices/{iid}/payments")
async def invoice_payments(iid: str, user=Depends(get_current_user)):
    """Payment-In records allocated against this invoice, plus settled/balance — the data behind the
    Invoice dual-pane detail's payment history (mirrors the party-transactions merge pattern, scoped
    to a single invoice instead of a whole party). Reuses the same allocations shape as
    _settled_per_invoice / the payments-in module."""
    inv = await db.invoices.find_one({"id": iid}, {"_id": 0})
    if not inv:
        raise HTTPException(404, "Invoice not found")
    pays = await db.payments_in.find({"allocations.document_id": iid}, {"_id": 0}).to_list(2000)
    rows = []
    settled = 0.0
    for p in pays:
        for a in (p.get("allocations") or []):
            if a.get("document_id") == iid and a.get("document_type") == "invoice":
                amt = float(a.get("amount") or 0) + float(a.get("tds_amount") or 0)
                settled += amt
                rows.append({"payment_id": p.get("id"), "payment_code": p.get("code"), "date": p.get("date"),
                             "amount": round(amt, 2), "payment_type": p.get("payment_type")})
    rows.sort(key=lambda r: str(r.get("date") or ""), reverse=True)
    total = float(inv.get("total", 0) or 0)
    return {"total": round(total, 2), "settled": round(settled, 2), "balance": round(total - settled, 2), "payments": rows}

# ---------------- E-way bill / e-Invoice — Adaequare GSP (Enriched APIs) ----------------
# Adaequare Info Pvt Ltd is our chosen GSP (confirmed July 2026). Enriched APIs handle NIC/IRP
# encryption+session management for us — we call Adaequare's own gateway with plain JSON.
# SECRETS are read from Railway env vars (never stored in code/db):
#   EWAY_GSP_CLIENT_ID      -> Adaequare "gspappid"      (from the App created on gsp.adaequare.com)
#   EWAY_GSP_CLIENT_SECRET  -> Adaequare "gspappsecret"
#   EWAY_GSP_USERNAME       -> the API username created on einvoice1.gst.gov.in / ewaybillgst.gov.in
#                              (Registration -> For GSP -> select "Adaequare Info Private Limited")
#   EWAY_GSP_PASSWORD       -> that API user's password
#   EWAY_GSP_ENV            -> "staging" (default, sandbox) or "live" (production)
#   COMPANY_GSTIN           -> falls back to Settings > company_gstin if unset
# Non-secret overrides (rarely needed) may be tuned in db.settings id="eway_gsp".
ADQ_BASE_URL = "https://gsp.adaequare.com"

async def _eway_gsp_config() -> Dict[str, Any]:
    s = await get_setting("eway_gsp") or {}
    company = await get_setting("integrations") or {}
    env = os.getenv("EWAY_GSP_ENV", s.get("env", "staging")).strip().lower()
    return {
        "base_url": os.getenv("EWAY_GSP_BASE_URL", s.get("base_url", ADQ_BASE_URL)).rstrip("/"),
        "env": "live" if env == "live" else "staging",
        "prefix": "/enriched" if env == "live" else "/test/enriched",
        "client_id": os.getenv("EWAY_GSP_CLIENT_ID", s.get("client_id", "")),        # gspappid
        "client_secret": os.getenv("EWAY_GSP_CLIENT_SECRET", s.get("client_secret", "")),  # gspappsecret
        "username": os.getenv("EWAY_GSP_USERNAME", s.get("username", "")),           # API username on govt portal
        "password": os.getenv("EWAY_GSP_PASSWORD", s.get("password", "")),
        "gstin": os.getenv("COMPANY_GSTIN", company.get("company_gstin", "")),
        "provider": "Adaequare",
    }

def _gsp_ready(c: Dict[str, Any]) -> bool:
    return bool(c.get("base_url") and c.get("client_id") and c.get("client_secret")
                and c.get("username") and c.get("password") and c.get("gstin"))

@api.get("/eway/gsp-status")
async def eway_gsp_status(user=Depends(get_current_user)):
    c = await _eway_gsp_config()
    return {"configured": _gsp_ready(c), "provider": c.get("provider", ""), "gstin": c.get("gstin", ""), "env": c.get("env", "")}

async def _adq_token(c: Dict[str, Any]) -> str:
    """Get an Adaequare GSP access token, cached in db.settings until near expiry.
    Per their docs the token is valid ~6h for Enriched API calls; we refresh 5 min early."""
    cached = await get_setting("eway_gsp_token") or {}
    if cached.get("token") and cached.get("expires_at", "") > now_iso():
        return cached["token"]
    async with httpx.AsyncClient(timeout=30) as cl:
        r = await cl.post(f"{c['base_url']}/gsp/authenticate?action=GSP&grant_type=token",
                          headers={"gspappid": c["client_id"], "gspappsecret": c["client_secret"]})
        r.raise_for_status()
        j = r.json()
    token = j.get("access_token", "")
    if not token:
        raise HTTPException(502, f"Adaequare auth did not return a token: {str(j)[:300]}")
    expires_in = int(j.get("expires_in") or 21600)  # default 6h
    expires_at = (datetime.utcnow() + timedelta(seconds=max(expires_in - 300, 60))).isoformat()
    await set_setting("eway_gsp_token", {"token": token, "expires_at": expires_at})
    return token

def _adq_ewb_headers(c: Dict[str, Any], token: str) -> Dict[str, str]:
    return {"Content-Type": "application/json", "username": c["username"], "password": c["password"],
            "gstin": c["gstin"], "requestid": new_id(), "Authorization": f"Bearer {token}"}

def _adq_ei_headers(c: Dict[str, Any], token: str) -> Dict[str, str]:
    # E-Invoice APIs use "user_name" (underscore) per Adaequare docs, unlike EWB's "username"
    return {"Content-Type": "application/json", "user_name": c["username"], "password": c["password"],
            "gstin": c["gstin"], "requestid": new_id(), "Authorization": f"Bearer {token}"}

def _ddmmyyyy(s: str) -> str:
    try:
        return datetime.strptime(str(s)[:10], "%Y-%m-%d").strftime("%d/%m/%Y")
    except Exception:
        return datetime.utcnow().strftime("%d/%m/%Y")

def _gstin_state_code(gstin: str) -> int:
    """First 2 digits of a GSTIN are the numeric state code (e.g. 24 = Gujarat)."""
    g = (gstin or "").strip()
    try:
        return int(g[:2])
    except Exception:
        return 0

def _build_nic_ewb_payload(inv: Dict[str, Any], d: Dict[str, Any], company: Dict[str, Any]) -> Dict[str, Any]:
    """Adaequare enRiched EWB 'GENEWAYBILL' JSON — field names verified against their API doc sample."""
    inter = bool(inv.get("is_interstate"))
    from_gstin = company.get("company_gstin", "")
    to_gstin = inv.get("customer_gstin", "") or d.get("ship_gstin", "")
    from_state = _gstin_state_code(from_gstin)
    to_state = _gstin_state_code(to_gstin) or from_state
    items = [{
        "productName": (l.get("description", "") or "")[:100], "productDesc": (l.get("description", "") or "")[:100],
        "hsnCode": int(re.sub(r"\D", "", str(l.get("hsn", "") or "0")) or 0),
        "quantity": float(l.get("qty", 0)), "qtyUnit": (l.get("unit", "NOS") or "NOS").upper()[:3],
        "taxableAmount": round(float(l.get("qty", 0)) * float(l.get("rate", 0)), 2),
        "sgstRate": (0 if inter else float(l.get("gst_rate", 0)) / 2),
        "cgstRate": (0 if inter else float(l.get("gst_rate", 0)) / 2),
        "igstRate": (float(l.get("gst_rate", 0)) if inter else 0),
        "cessRate": 0, "cessAdvol": 0,
    } for l in (inv.get("lines", []) or [])]
    return {
        "supplyType": "O", "subSupplyType": "1", "subSupplyDesc": "",
        "docType": "INV", "docNo": inv.get("code", ""), "docDate": _ddmmyyyy(inv.get("date", "")),
        "fromGstin": from_gstin, "fromTrdName": company.get("company_name", ""),
        "fromAddr1": (d.get("dispatch_address", "") or company.get("company_address", ""))[:120], "fromAddr2": "",
        "fromPlace": d.get("dispatch_place", "") or d.get("dispatch_state", ""),
        "fromPincode": int(re.sub(r"\D", "", str(d.get("dispatch_pin", "") or "0")) or 0),
        "actFromStateCode": from_state, "fromStateCode": from_state,
        "toGstin": to_gstin, "toTrdName": inv.get("customer_name", ""),
        "toAddr1": (d.get("ship_address", "") or "")[:120], "toAddr2": "",
        "toPlace": d.get("ship_place", "") or d.get("ship_state", ""),
        "toPincode": int(re.sub(r"\D", "", str(d.get("ship_pin", "") or "0")) or 0),
        "actToStateCode": to_state, "toStateCode": to_state,
        "totalValue": inv.get("subtotal", 0), "cgstValue": inv.get("cgst", 0), "sgstValue": inv.get("sgst", 0),
        "igstValue": inv.get("igst", 0), "cessValue": 0, "totInvValue": inv.get("total", 0),
        "transporterId": d.get("transporter_id", ""), "transporterName": d.get("transporter_name", ""),
        "transMode": {"Road": "1", "Rail": "2", "Air": "3", "Ship": "4"}.get(d.get("mode", "Road"), "1"),
        "transDistance": str(int(float(d.get("distance_km", 0) or 0))),
        "vehicleNo": d.get("vehicle_no", ""),
        "vehicleType": "O" if d.get("vehicle_type") == "Over Dimensional Cargo" else "R",
        "transDocNo": d.get("trans_doc_no", ""),
        "transDocDate": _ddmmyyyy(d.get("trans_doc_date", "")) if d.get("trans_doc_date") else "",
        "itemList": items,
    }

@api.post("/invoices/{iid}/eway-bill/file")
async def file_eway_to_nic(iid: str, user=Depends(require_roles("admin", "manager", "accountant", "ca"))):
    """One-click file an e-way bill via Adaequare GSP (enRiched EWB API, action=GENEWAYBILL)."""
    c = await _eway_gsp_config()
    if not _gsp_ready(c):
        raise HTTPException(400, "GSP not configured. Add Adaequare credentials (client id/secret + API "
                                 "username/password + GSTIN) in Railway env vars, then retry.")
    inv = await db.invoices.find_one({"id": iid}, {"_id": 0})
    if not inv:
        raise HTTPException(404, "Invoice not found")
    if inv.get("eway_bill_no"):
        raise HTTPException(400, "This invoice already has an e-way bill number. Cancel it first to regenerate.")
    company = await get_setting("integrations") or {}
    details = inv.get("eway_details", {}) or {}
    payload = _build_nic_ewb_payload(inv, details, company)
    try:
        token = await _adq_token(c)
        async with httpx.AsyncClient(timeout=30) as cl:
            gen = await cl.post(f"{c['base_url']}{c['prefix']}/ewb/ewayapi?action=GENEWAYBILL",
                                headers=_adq_ewb_headers(c, token), json=payload)
            gd = gen.json() if gen.content else {}
            gen.raise_for_status()
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(502, f"Adaequare EWB call failed: {e}. Response: {str(locals().get('gd', ''))[:300]}")
    if not gd.get("success"):
        raise HTTPException(502, f"Adaequare rejected the e-way bill: {gd.get('message') or gd}")
    result = gd.get("result") or {}
    ewb_no = str(result.get("ewayBillNo") or "")
    valid_upto = str(result.get("validUpto") or "")
    if not ewb_no:
        raise HTTPException(502, f"GSP did not return an e-way bill number. Response: {str(gd)[:300]}")
    upd = {"eway_bill_no": ewb_no, "eway_generated_at": datetime.utcnow().date().isoformat(),
           "eway_valid_until": valid_upto[:10] if valid_upto else "", "eway_details": {**details, "gsp_response": gd}}
    await db.invoices.update_one({"id": iid}, {"$set": upd})
    await write_audit(user.get("name", ""), "eway_bill_filed", "invoice", iid, {"eway_bill_no": ewb_no, "via": "Adaequare"})
    return {"ok": True, "eway_bill_no": ewb_no, "valid_upto": valid_upto, "filed_via": "Adaequare"}

class EwayCancelIn(BaseModel):
    reason_code: str = "1"   # 1=Duplicate, 2=Data Entry Mistake, 3=Order Cancelled, 4=Other
    reason_remark: str = ""

@api.post("/invoices/{iid}/eway-bill/cancel")
async def cancel_eway_via_gsp(iid: str, body: EwayCancelIn, user=Depends(require_roles("admin", "manager", "accountant", "ca"))):
    """Cancel an already-filed e-way bill via Adaequare GSP (action=CANEWB). NIC only allows
    cancellation within 24 hours of generation and only if not yet verified in transit."""
    c = await _eway_gsp_config()
    if not _gsp_ready(c):
        raise HTTPException(400, "GSP not configured.")
    inv = await db.invoices.find_one({"id": iid}, {"_id": 0})
    if not inv or not inv.get("eway_bill_no"):
        raise HTTPException(404, "No e-way bill on file for this invoice.")
    try:
        token = await _adq_token(c)
        async with httpx.AsyncClient(timeout=30) as cl:
            r = await cl.post(f"{c['base_url']}{c['prefix']}/ewb/ewayapi?action=CANEWB",
                              headers=_adq_ewb_headers(c, token),
                              json={"ewbNo": int(inv["eway_bill_no"]), "cancelRsnCode": int(body.reason_code),
                                    "cancelRmrk": body.reason_remark or "Cancelled via ERP"})
            gd = r.json() if r.content else {}
            r.raise_for_status()
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(502, f"Adaequare cancel call failed: {e}")
    if not gd.get("success"):
        raise HTTPException(502, f"Adaequare rejected the cancellation: {gd.get('message') or gd}")
    await db.invoices.update_one({"id": iid}, {"$set": {"eway_bill_no": "", "eway_valid_until": "",
                                                        "eway_details": {**(inv.get("eway_details") or {}), "cancel_response": gd}}})
    await write_audit(user.get("name", ""), "eway_bill_cancelled", "invoice", iid, {"via": "Adaequare"})
    return {"ok": True}

# ---------------- e-Invoice (IRN + signed QR) ----------------
def _gstin_state(gstin: str) -> str:
    return (gstin or "")[:2] if gstin else ""

def _build_irp_einvoice_payload(inv: Dict[str, Any], company: Dict[str, Any], d: Dict[str, Any]) -> Dict[str, Any]:
    """IRP e-invoice schema 1.1 JSON for Adaequare's 'EI - Generate IRN' API — field names/casing
    verified against their sample request (SlNo/PrdDesc/HsnCd/Qty/UnitPrice/AssAmt/GstRt.. camel-caps)."""
    inter = bool(inv.get("is_interstate"))
    seller_gstin = company.get("company_gstin", ""); buyer_gstin = inv.get("customer_gstin", "")
    items = []
    for i, l in enumerate(inv.get("lines", []) or [], 1):
        qty = float(l.get("qty", 0)); rate = float(l.get("rate", 0)); gross = round(qty * rate, 2)
        ass = round(gross - (gross * float(l.get("discount_pct", 0) or 0) / 100) - float(l.get("discount_amount", 0) or 0), 2)
        if ass < 0: ass = 0.0
        gstrt = float(l.get("gst_rate", 0)); gst = round(ass * gstrt / 100, 2)
        items.append({"SlNo": str(i), "PrdDesc": (l.get("description", "") or "")[:300], "IsServc": "N",
            "HsnCd": str(l.get("hsn", "") or ""), "Qty": qty, "Unit": (l.get("unit", "NOS") or "NOS").upper()[:3],
            "UnitPrice": rate, "TotAmt": gross, "Discount": 0, "AssAmt": ass, "GstRt": gstrt,
            "IgstAmt": (gst if inter else 0), "CgstAmt": (0 if inter else round(gst / 2, 2)),
            "SgstAmt": (0 if inter else round(gst / 2, 2)), "CesRt": 0, "CesAmt": 0, "CesNonAdvlAmt": 0,
            "StateCesRt": 0, "StateCesAmt": 0, "OthChrg": 0, "TotItemVal": round(ass + gst, 2)})
    pin = lambda v: int(re.sub(r"\D", "", str(v or "0")) or 0)
    return {
        "Version": "1.1",
        "TranDtls": {"TaxSch": "GST", "SupTyp": "B2B", "RegRev": "N", "EcmGstin": None, "IgstOnIntra": "N"},
        "DocDtls": {"Typ": "INV", "No": inv.get("code", ""), "Dt": _ddmmyyyy(inv.get("date", ""))},
        "SellerDtls": {"Gstin": seller_gstin, "LglNm": company.get("company_name", ""), "TrdNm": company.get("company_name", ""),
            "Addr1": (d.get("dispatch_address", "") or company.get("company_address", ""))[:100],
            "Loc": d.get("dispatch_place", "") or d.get("dispatch_state", "") or "",
            "Pin": pin(d.get("dispatch_pin")), "Stcd": _gstin_state(seller_gstin),
            # The GST schema caps Ph at 6-12 chars. Blind-truncating a FORMATTED number silently
            # corrupted it - "+917041065333" is 13 chars, so [:12] shipped "+91704106533" with the
            # last digit missing, and the "+" is not valid in that field either. Strip to digits
            # and take the subscriber number.
            "Ph": _gst_phone(company.get("company_phone", "")), "Em": company.get("company_email", "")},
        "BuyerDtls": {"Gstin": buyer_gstin, "LglNm": inv.get("customer_name", ""), "TrdNm": inv.get("customer_name", ""),
            "Pos": _gstin_state(buyer_gstin) or _gstin_state(seller_gstin),
            "Addr1": (d.get("ship_address", "") or "")[:100],
            "Loc": d.get("ship_place", "") or d.get("ship_state", "") or "",
            "Pin": pin(d.get("ship_pin")), "Stcd": _gstin_state(buyer_gstin)},
        "ItemList": items,
        "ValDtls": {"AssVal": inv.get("subtotal", 0), "CgstVal": inv.get("cgst", 0), "SgstVal": inv.get("sgst", 0),
            "IgstVal": inv.get("igst", 0), "CesVal": 0, "StCesVal": 0, "Discount": 0, "OthChrg": 0,
            "RndOffAmt": inv.get("round_off", 0) or 0, "TotInvVal": inv.get("total", 0)},
    }

class EInvoiceRecordIn(BaseModel):
    irn: Optional[str] = ""
    ack_no: Optional[str] = ""
    ack_date: Optional[str] = ""
    signed_qr: Optional[str] = ""

@api.post("/invoices/{iid}/e-invoice/record")
async def record_einvoice(iid: str, body: EInvoiceRecordIn, user=Depends(require_roles("admin", "manager", "accountant", "ca", "trial"))):
    """Manually record an IRN / Ack / signed-QR generated on the IRP portal (used until the GSP API is wired)."""
    inv = await db.invoices.find_one({"id": iid}, {"_id": 0})
    if not inv:
        raise HTTPException(404, "Invoice not found")
    upd = {"irn": (body.irn or "").strip(), "ack_no": (body.ack_no or "").strip(),
           "ack_date": (body.ack_date or "").strip(), "signed_qr": (body.signed_qr or "").strip(),
           "einvoice_status": "generated" if (body.irn or "").strip() else ""}
    await db.invoices.update_one({"id": iid}, {"$set": upd})
    return {"ok": True, **upd}

@api.post("/invoices/{iid}/e-invoice/file")
async def file_einvoice(iid: str, user=Depends(require_roles("admin", "manager", "accountant", "ca"))):
    """One-click generate an e-invoice IRN via Adaequare GSP (EI - Generate IRN API)."""
    c = await _eway_gsp_config()
    if not _gsp_ready(c):
        raise HTTPException(400, "GSP not configured. Add Adaequare credentials in Railway env vars to enable e-invoice filing.")
    inv = await db.invoices.find_one({"id": iid}, {"_id": 0})
    if not inv:
        raise HTTPException(404, "Invoice not found")
    if inv.get("invoice_type", "gst") != "gst":
        raise HTTPException(400, "e-Invoice applies to GST invoices only.")
    if inv.get("irn"):
        raise HTTPException(400, "This invoice already has an IRN. Cancel it first to regenerate.")
    company = await get_setting("integrations") or {}
    payload = _build_irp_einvoice_payload(inv, company, inv.get("eway_details", {}) or {})
    try:
        token = await _adq_token(c)
        async with httpx.AsyncClient(timeout=30) as cl:
            gen = await cl.post(f"{c['base_url']}{c['prefix']}/ei/api/invoice",
                                headers=_adq_ei_headers(c, token), json=payload)
            gd = gen.json() if gen.content else {}
            gen.raise_for_status()
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(502, f"Adaequare e-invoice call failed: {e}. Response: {str(locals().get('gd', ''))[:300]}")
    if not gd.get("success"):
        raise HTTPException(502, f"Adaequare rejected the e-invoice: {gd.get('message') or gd}")
    result = gd.get("result") or {}
    irn = str(result.get("Irn") or "")
    if not irn:
        raise HTTPException(502, f"IRP did not return an IRN. Response: {str(gd)[:300]}")
    upd = {"irn": irn, "ack_no": str(result.get("AckNo") or ""), "ack_date": str(result.get("AckDt") or ""),
           "signed_qr": str(result.get("SignedQRCode") or ""),
           "einvoice_status": "generated", "einvoice_details": gd}
    # If NIC also returned an e-way bill as part of IRN generation (EwbDtls was supplied), capture it
    if result.get("EwbNo"):
        upd["eway_bill_no"] = str(result.get("EwbNo"))
        upd["eway_valid_until"] = str(result.get("EwbValidTill") or "")[:10]
    await db.invoices.update_one({"id": iid}, {"$set": upd})
    await write_audit(user.get("name", ""), "einvoice_filed", "invoice", iid, {"irn": irn, "via": "Adaequare"})
    return {"ok": True, "irn": irn, "ack_no": upd["ack_no"], "ack_date": upd["ack_date"]}

class EInvoiceCancelIn(BaseModel):
    reason_code: str = "1"   # 1=Duplicate, 2=Data Entry Mistake, 3=Order Cancelled, 4=Other
    reason_remark: str = ""

@api.post("/invoices/{iid}/e-invoice/cancel")
async def cancel_einvoice_via_gsp(iid: str, body: EInvoiceCancelIn, user=Depends(require_roles("admin", "manager", "accountant", "ca"))):
    """Cancel an IRN via Adaequare GSP. NIC only allows cancellation within 24 hours of generation."""
    c = await _eway_gsp_config()
    if not _gsp_ready(c):
        raise HTTPException(400, "GSP not configured.")
    inv = await db.invoices.find_one({"id": iid}, {"_id": 0})
    if not inv or not inv.get("irn"):
        raise HTTPException(404, "No IRN on file for this invoice.")
    try:
        token = await _adq_token(c)
        async with httpx.AsyncClient(timeout=30) as cl:
            r = await cl.post(f"{c['base_url']}{c['prefix']}/ei/api/invoice/cancel",
                              headers=_adq_ei_headers(c, token),
                              json={"irn": inv["irn"], "cnlrsn": body.reason_code,
                                    "cnlrem": body.reason_remark or "Cancelled via ERP"})
            gd = r.json() if r.content else {}
            r.raise_for_status()
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(502, f"Adaequare cancel call failed: {e}")
    if not gd.get("success"):
        raise HTTPException(502, f"Adaequare rejected the cancellation: {gd.get('message') or gd}")
    await db.invoices.update_one({"id": iid}, {"$set": {"irn": "", "ack_no": "", "ack_date": "", "signed_qr": "",
                                                        "einvoice_status": "cancelled",
                                                        "einvoice_details": {**(inv.get("einvoice_details") or {}), "cancel_response": gd}}})
    await write_audit(user.get("name", ""), "einvoice_cancelled", "invoice", iid, {"via": "Adaequare"})
    return {"ok": True}

# ---------------- Inbound webhooks (HR/attendance e.g. Mewurk) ----------------
WEBHOOK_BASE = os.getenv("API_PUBLIC_URL", "https://denplex-erp-production.up.railway.app")

async def _process_webhook(source: str, body: Any) -> str:
    """Best-effort map an inbound HR/attendance payload into the attendance collection.
    Tolerant of field names — refined once a real Mewurk payload is seen in the event log."""
    if isinstance(body, list):
        records = body
    elif isinstance(body, dict):
        records = body.get("data") or body.get("records") or body.get("attendance") or body.get("items") or [body]
    else:
        records = []
    if isinstance(records, dict):
        records = [records]
    n = 0
    for r in records:
        if not isinstance(r, dict):
            continue
        emp_code = str(r.get("employee_code") or r.get("emp_code") or r.get("employee_id") or r.get("empId")
                       or r.get("emp_id") or r.get("code") or "").strip()
        date = str(r.get("date") or r.get("attendance_date") or r.get("day") or "")[:10]
        if not (emp_code and date):
            continue
        emp = await db.employees.find_one({"code": emp_code}) or await db.employees.find_one({"id": emp_code})
        sraw = str(r.get("status") or r.get("attendance_status") or "present").lower()
        if "absent" in sraw or sraw == "a":
            st = "absent"
        elif "half" in sraw:
            st = "half_day"
        elif "leave" in sraw:
            st = "leave"
        else:
            st = "present"
        try:
            hours = float(r.get("hours") or r.get("working_hours") or (8 if st == "present" else 0))
        except Exception:
            hours = 8 if st == "present" else 0
        doc = {"id": new_id(), "employee_id": (emp.get("id") if emp else emp_code),
               "employee_name": (emp.get("name") if emp else str(r.get("employee_name") or r.get("name") or "")),
               "date": date, "status": st, "hours": hours, "notes": f"via {source}",
               "created_at": now_iso(), "source": source}
        await db.attendance.update_one({"employee_id": doc["employee_id"], "date": date}, {"$set": doc}, upsert=True)
        n += 1
    return f"attendance upserted: {n}"

_PROCESS_STARTED_AT = now_iso()


@api.get("/version")
async def version():
    """Which build is actually running. Public and unauthenticated on purpose - after a commit we
    used to have to guess whether Railway had redeployed, which matters before kicking off a
    ten-minute import against what might be the old code. Railway injects the commit SHA."""
    sha = (os.environ.get("RAILWAY_GIT_COMMIT_SHA")
           or os.environ.get("SOURCE_COMMIT")
           or os.environ.get("GIT_COMMIT") or "")
    return {
        "commit": sha[:12],
        "commit_full": sha,
        "started_at": _PROCESS_STARTED_AT,
        "environment": os.environ.get("RAILWAY_ENVIRONMENT_NAME", ""),
    }


import db_backup  # streaming database export; format and rationale live in that module

# --------------------------------------------------------------------------- #
# Database backup
#
# The Atlas cluster is on the M0 free tier, which takes no snapshots at all —
# there is no Atlas-side copy of the books and on M0 there never will be. This
# endpoint is the replacement, and it is deliberately built into the ERP rather
# than bought from Atlas so it keeps working when Denplex moves to its own
# servers. Format and the reasoning behind it: db_backup.py.
#
# There is no matching restore ENDPOINT, on purpose. A route that can overwrite
# the live database is a far bigger risk than one that reads it. Restoring goes
# through restore_backup.py, run by hand, by someone who meant it.
# --------------------------------------------------------------------------- #

async def _backup_caller(
    request: Request,
    x_backup_token: Optional[str] = Header(None, alias="X-Backup-Token"),
    creds: Optional[HTTPAuthorizationCredentials] = Depends(security),
) -> str:
    """Who is allowed to pull a full database dump.

    Two ways in: an admin's normal JWT, for pulling one by hand, or a shared
    BACKUP_TOKEN for the unattended scheduled job, which has no user to log in as.

    Fails CLOSED. If BACKUP_TOKEN is not configured, presenting one is an error
    rather than a free pass — the dangerous shape of this check would be
    `if token == os.environ.get("BACKUP_TOKEN", "")`, which an empty env var and
    an empty header satisfy together, handing the whole database to anyone.
    Compared with secrets.compare_digest so a wrong token cannot be found one
    character at a time by timing the responses.
    """
    if x_backup_token is not None:
        configured = os.environ.get("BACKUP_TOKEN") or ""
        if not configured:
            raise HTTPException(503, "Backup token auth is not configured on this server.")
        if not secrets.compare_digest(x_backup_token, configured):
            raise HTTPException(401, "Invalid backup token.")
        return "backup-token"

    user = await get_current_user(request, creds)
    if user.get("role") != "admin":
        raise HTTPException(403, "Only an admin can export the database.")
    return user.get("name") or user.get("email") or "admin"


@api.get("/admin/backup/export")
async def backup_export(request: Request, actor: str = Depends(_backup_caller)):
    """Stream the entire database as gzipped Extended-JSON NDJSON.

    Streamed, not assembled: memory stays flat whatever the database grows to.
    The audit row is written BEFORE the first byte goes out, so an export that
    dies halfway still leaves a record that somebody asked for one — this
    endpoint hands over every invoice, every payment and the contents of
    `users` and `settings`, and its use should never be invisible.
    """
    sha = (os.environ.get("RAILWAY_GIT_COMMIT_SHA")
           or os.environ.get("SOURCE_COMMIT")
           or os.environ.get("GIT_COMMIT") or "")
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d-%H%M%S")
    filename = f"denplex-erp-db-{stamp}.ndjson.gz"

    await write_audit(actor, "db_backup_export", "database", None,
                      {"filename": filename, "commit": sha[:12]}, request)

    return StreamingResponse(
        db_backup.stream_backup(db, app_commit=sha, database_name=DB_NAME),
        media_type="application/gzip",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Backup-Format": str(db_backup.FORMAT_VERSION),
        },
    )


@api.get("/webhooks/config")
async def get_webhook_config(user=Depends(require_roles("admin", "manager"))):
    cfg = await get_setting("webhooks") or {}
    src = cfg.get("mewurk") or {}
    if not src.get("secret"):
        src = {"secret": secrets.token_urlsafe(24), "enabled": True}
        await db.settings.update_one({"_id": "webhooks"}, {"$set": {"mewurk": src}}, upsert=True)
    return {"mewurk": {"enabled": src.get("enabled", True),
                       "url": f"{WEBHOOK_BASE}/api/webhooks/mewurk/{src['secret']}",
                       "secret": src["secret"]}}

@api.post("/webhooks/config")
async def set_webhook_config(body: dict, user=Depends(require_roles("admin", "manager"))):
    cfg = await get_setting("webhooks") or {}
    src = cfg.get("mewurk") or {}
    if body.get("rotate") or not src.get("secret"):
        src["secret"] = secrets.token_urlsafe(24)
    if "enabled" in body:
        src["enabled"] = bool(body["enabled"])
    if "secret" not in src:
        src["secret"] = secrets.token_urlsafe(24)
    await db.settings.update_one({"_id": "webhooks"}, {"$set": {"mewurk": src}}, upsert=True)
    return {"ok": True, "url": f"{WEBHOOK_BASE}/api/webhooks/mewurk/{src['secret']}", "secret": src["secret"]}

@api.get("/webhooks/aisensy/config")
async def get_aisensy_config(user=Depends(require_roles("admin", "manager"))):
    cfg = await get_setting("webhooks") or {}
    src = cfg.get("aisensy") or {}
    if not src.get("secret"):
        src["secret"] = secrets.token_urlsafe(24)
        src.setdefault("enabled", True)
        await db.settings.update_one({"_id": "webhooks"}, {"$set": {"aisensy": src}}, upsert=True)
    return {"enabled": src.get("enabled", True),
            "url": f"{WEBHOOK_BASE}/api/webhooks/aisensy/{src['secret']}",
            "secret": src["secret"],
            "signing_secret": src.get("signing_secret", ""),
            "api_key": src.get("api_key", "")}

@api.post("/webhooks/aisensy/config")
async def set_aisensy_config(body: dict, user=Depends(require_roles("admin", "manager"))):
    cfg = await get_setting("webhooks") or {}
    src = cfg.get("aisensy") or {}
    if body.get("rotate") or not src.get("secret"):
        src["secret"] = secrets.token_urlsafe(24)
    if "enabled" in body:
        src["enabled"] = bool(body["enabled"])
    if "signing_secret" in body:
        src["signing_secret"] = str(body["signing_secret"] or "").strip()
    if "api_key" in body:
        src["api_key"] = str(body["api_key"] or "").strip()
    if "secret" not in src:
        src["secret"] = secrets.token_urlsafe(24)
    await db.settings.update_one({"_id": "webhooks"}, {"$set": {"aisensy": src}}, upsert=True)
    return {"ok": True, "url": f"{WEBHOOK_BASE}/api/webhooks/aisensy/{src['secret']}", "secret": src["secret"]}

@api.get("/webhooks/meta/config")
async def get_meta_config(user=Depends(require_roles("admin", "manager"))):
    cfg = await get_setting("webhooks") or {}
    src = cfg.get("meta") or {}
    changed = False
    if not src.get("secret"):
        src["secret"] = secrets.token_urlsafe(24); changed = True
    if not src.get("verify_token"):
        # We generate this so it can't be a weak hand-typed value; it gets pasted into Meta's
        # "Verify token" box when the callback URL is saved.
        src["verify_token"] = secrets.token_urlsafe(18); changed = True
    if changed:
        src.setdefault("enabled", True)
        await db.settings.update_one({"_id": "webhooks"}, {"$set": {"meta": src}}, upsert=True)
    return {"enabled": src.get("enabled", True),
            "url": f"{WEBHOOK_BASE}/api/webhooks/meta/{src['secret']}",
            "verify_token": src["verify_token"],
            # Never echo the app secret back. Nothing needs to read it except the signature
            # check, and a value that is only ever written can't leak through a screenshot,
            # a browser cache, or an over-broad admin role later.
            "app_secret_set": bool(src.get("app_secret")),
            "waba_id": src.get("waba_id", "")}


@api.post("/webhooks/meta/config")
async def set_meta_config(body: dict, user=Depends(require_roles("admin", "manager"))):
    cfg = await get_setting("webhooks") or {}
    src = cfg.get("meta") or {}
    if body.get("rotate") or not src.get("secret"):
        src["secret"] = secrets.token_urlsafe(24)
    if body.get("rotate") or not src.get("verify_token"):
        src["verify_token"] = secrets.token_urlsafe(18)
    for k in ("app_secret", "waba_id"):
        if k in body:
            src[k] = str(body[k] or "").strip()
    if "enabled" in body:
        src["enabled"] = bool(body["enabled"])
    await db.settings.update_one({"_id": "webhooks"}, {"$set": {"meta": src}}, upsert=True)
    return {"ok": True,
            "url": f"{WEBHOOK_BASE}/api/webhooks/meta/{src['secret']}",
            "verify_token": src["verify_token"]}


def _gst_phone(raw: str) -> str:
    """Phone for the GST e-invoice SellerDtls.Ph field, which accepts 6-12 characters and expects
    digits. Returns the 10-digit subscriber number, dropping any country code or formatting."""
    d = re.sub(r"\D", "", str(raw or "")).lstrip("0")
    if len(d) > 10 and d.startswith("91"):
        d = d[2:]
    return d[-10:] if len(d) >= 10 else d


def _verify_aisensy_signature(raw: bytes, signature: str, shared_secret: str) -> bool:
    """AiSensy signs webhook deliveries with HMAC-SHA256(shared_secret, raw_body), sent in the
    X-AiSensy-Signature header. Verified against the raw bytes, not the re-serialized JSON."""
    import hmac
    if not signature:
        return False
    mac = hmac.new(shared_secret.encode("utf-8"), raw, hashlib.sha256).hexdigest()
    return hmac.compare_digest(mac, signature.strip())

# --- AiSensy capture gates -------------------------------------------------------------------
# Both of these are deliberately env-driven so they can be corrected from Railway after the trial
# captures a real payload, WITHOUT another code deploy.
#
# AISENSY_TOPIC: AiSensy confirmed (2026-09-13) the topic is "message.created". The default below
#   is left at the old value so that, until the trial confirms the payload, every event is LOGGED
#   by receive_webhook but NONE is processed into a PO. That is intentional, not a bug.
# AISENSY_AGENT_SENDERS: comma-separated list of Message.sender values that mean "we sent this".
#   AiSensy confirmed message.created fires for BOTH directions but has not yet told us the exact
#   enum values. Until this is set, no PO is drafted — otherwise a supplier's reply would be
#   parsed into a duplicate purchase order.
AISENSY_TOPIC = os.environ.get("AISENSY_TOPIC", "message.sender.user")
AISENSY_AGENT_SENDERS = [s.strip().upper() for s in os.environ.get("AISENSY_AGENT_SENDERS", "").split(",") if s.strip()]

def _aisensy_norm_phone(v) -> str:
    """Reduce a number to its last 10 digits so '918062358338', '+91 80623 58338' and
    '8062358338' all compare equal. Returns '' when there aren't 10 digits to compare."""
    d = "".join(ch for ch in str(v or "") if ch.isdigit())
    return d[-10:] if len(d) >= 10 else ""

async def _aisensy_supplier_by_phone(phone: str) -> tuple:
    """Deterministic supplier match on the contact's WhatsApp number. Preferred over
    _match_supplier_name, which is fuzzy and can mismatch. Returns ('', '') if nothing matches."""
    key = _aisensy_norm_phone(phone)
    if not key:
        return "", ""
    for s in await db.suppliers.find({}, {"_id": 0, "id": 1, "name": 1, "phone": 1}).to_list(5000):
        if _aisensy_norm_phone(s.get("phone")) == key:
            return s["id"], s["name"]
    return "", ""

def _aisensy_extract_text(message_content) -> str:
    """Message content shape isn't fully documented — stay tolerant of the plausible shapes for
    plain text (a string, {"text": "..."}, {"text": {"body": "..."}}, {"body": "..."}) AND for
    templates, where the typed content lives in the variable values rather than a body.

    The template path matters: the first message to any supplier with no open 24-hour session has
    to go out as an approved template, so if templates aren't parsed, the message that starts every
    new supplier conversation is the one we drop. AiSensy confirmed 2026-09-13 that template sends
    are captured together with the values entered into the template variables."""
    if isinstance(message_content, str):
        return message_content
    if not isinstance(message_content, dict):
        return ""
    t = message_content.get("text")
    if isinstance(t, dict) and t.get("body"):
        return str(t["body"])
    if isinstance(t, str) and t.strip():
        return t
    for k in ("body", "caption"):
        if message_content.get(k):
            return str(message_content[k])

    # Template shapes: collect every free-text parameter value, in order.
    parts: list = []

    def _collect(v):
        if isinstance(v, str):
            if v.strip():
                parts.append(v.strip())
        elif isinstance(v, dict):
            for kk in ("text", "value", "parameter", "body"):
                if isinstance(v.get(kk), str) and v[kk].strip():
                    parts.append(v[kk].strip())
                    return
            for kk in ("parameters", "components", "variables", "params"):
                if kk in v:
                    _collect(v[kk])
        elif isinstance(v, list):
            for x in v:
                _collect(x)

    for container in (message_content.get("template"), message_content.get("templateData"), message_content):
        if not isinstance(container, dict):
            continue
        for kk in ("parameters", "components", "variables", "params", "bodyValues", "templateParams"):
            if kk in container:
                _collect(container[kk])
        if parts:
            break
    return " ".join(parts).strip()

def _match_supplier_name(name_hint: str, suppliers: list) -> tuple:
    """Best-effort match of an AI-extracted supplier name against the real suppliers list.
    Returns (supplier_id, supplier_name) — supplier_id is "" if nothing matched confidently,
    in which case supplier_name keeps the AI's raw text so the human reviewer has a starting point."""
    if not name_hint:
        return "", ""
    h = name_hint.strip().lower()
    for s in suppliers:
        if (s.get("name") or "").strip().lower() == h:
            return s["id"], s["name"]
    for s in suppliers:
        sn = (s.get("name") or "").strip().lower()
        if sn and (h in sn or sn in h):
            return s["id"], s["name"]
    import difflib
    names = [s.get("name") or "" for s in suppliers]
    close = difflib.get_close_matches(name_hint, names, n=1, cutoff=0.6)
    if close:
        for s in suppliers:
            if s.get("name") == close[0]:
                return s["id"], s["name"]
    return "", name_hint

async def _ai_parse_po_from_text(text: str) -> Optional[dict]:
    """Sends a WhatsApp message's text to Claude and asks it to decide whether it's a purchase
    order request, extracting supplier + line items if so. Returns None if AI isn't configured or
    the call/parse fails — caller treats that as 'skip, don't draft a PO'."""
    import json
    if not ANTHROPIC_API_KEY:
        return None
    prompt = (
        "You are helping a manufacturing ERP decide if a WhatsApp message is a request to create "
        "a Purchase Order (an order for materials/items to buy from a supplier). The message was "
        "typed by the business owner themselves as a note to raise a PO — not sent by a supplier.\n\n"
        f"Message:\n\"\"\"\n{text}\n\"\"\"\n\n"
        "Decide if this describes items to purchase, or if it's unrelated (chit-chat, a question, "
        "a status update, etc). If it IS a PO request, extract the supplier name if mentioned and "
        "each line item with quantity, unit, and rate (price) if mentioned.\n\n"
        "The business is in Gujarat, India. Messages are often Gujarati or Hindi written in "
        "English letters, mixed with English technical terms — for example \"50 nag mokli dejo\" "
        "(send 50 pieces), \"20 nos bearing joiye chhe\" (20 bearings are needed), \"aa material "
        "kal sudhi pahonchado\" (deliver this material by tomorrow). Read these as orders. "
        "\"nag\"/\"nug\" means pieces (use unit \"Nos\"), \"jodi\" means pairs, \"peti\" a box, "
        "\"thela\"/\"bori\" a bag. Keep item descriptions in the words the message used — do not "
        "translate a part name or a grade, and keep dimensions exactly as written.\n\n"
        "Be strict about what counts. A question about an existing order, a payment or delivery "
        "status update, a request for a quotation, drawings, invoices or documents, and anything "
        "not being bought for the business are all is_po_request: false.\n\n"
        "NEVER use a verb as an item description. \"mokli\", \"mokljo\", \"bhejo\", \"joiye\", "
        "\"aapjo\", \"send\" are how the order is asked for, not what is being ordered. If a "
        "quantity is given but the item itself is never named — \"aa 50 nag mokli dejo\" means "
        "\"send 50 pieces of THIS\", referring to a photo or an earlier message you cannot see — "
        "return an empty lines array rather than guessing a description. A line naming no real "
        "item is worse than no line: someone has to notice it is wrong and delete it.\n\n"
        "Respond with ONLY strict JSON, no markdown fencing, no explanation, in exactly this shape:\n"
        '{"is_po_request": true or false, "supplier_name": string or null, '
        '"lines": [{"description": string, "qty": number, "unit": string, "rate": number or null}], '
        '"confidence": "high" or "medium" or "low"}'
    )
    payload = {
        "model": os.environ.get("PO_PARSE_MODEL", "claude-sonnet-4-5"),
        "max_tokens": 1024,
        "messages": [{"role": "user", "content": prompt}],
    }
    headers = {"x-api-key": ANTHROPIC_API_KEY, "anthropic-version": "2023-06-01", "content-type": "application/json"}
    try:
        async with httpx.AsyncClient(timeout=30) as cx:
            r = await cx.post(f"{ANTHROPIC_BASE_URL}/v1/messages", json=payload, headers=headers)
        r.raise_for_status()
        blocks = r.json().get("content", [])
        raw = "".join(b.get("text", "") for b in blocks if b.get("type") == "text").strip()
        if raw.startswith("```"):
            raw = raw.strip("`")
            if raw.lower().startswith("json"):
                raw = raw[4:]
        return json.loads(raw.strip())
    except Exception as e:
        logging.warning(f"AiSensy PO parse failed: {e}")
        return None

# --- Deciding which outgoing messages are orders -----------------------------------------------
# 7041065333 is a business number, so most of what goes out is work — but not all of it is an
# order, and the first version sent EVERY outgoing message to the AI and drafted a PO from
# whatever came back. Three gates now stand in front of that, cheapest first.

# 1. The explicit signal. Typing "PO" at the start is the owner saying "this one is an order",
#    which is the decision point WhatsApp itself gives us — there is no hook to ask before a
#    message is sent, so the marker has to be part of the message. Several spellings are accepted
#    because a marker that only works one way is a marker you will eventually type wrong.
# After the PO token, accept EITHER a separator (": " / ":" / "-" / "—") OR whitespace.
#
# The previous pattern ended in a bare `\s+`, which demanded a space after the marker even when
# a colon was already there. A real order typed as "PO:For santej 600L" therefore failed to
# match: the AI still read it correctly (4 lines, high confidence) but it was filed as a
# suggestion needing a click instead of being drafted automatically — the feature looking broken
# for the most natural way to type the marker.
#
# "po" must still be followed by a separator or a space, so ordinary words that merely begin
# with those letters — post, police, potli, pouch — cannot trigger it.
PO_KEYWORD_RE = re.compile(r"^\s*[#*]?\s*p\.?\s?o\.?\s*(?:[:\-–—]\s*|\s+)", re.IGNORECASE)

# 2. The cheap local filter, for messages with no marker. A purchase order needs a number and
#    some notion of how much — "ok", "thanks", "call me at 5" can never be one. This runs before
#    any AI call, so the common case of ordinary chat costs nothing and is never sent anywhere.
#
#    Orders here get typed in Gujarati written with English letters ("50 nag mokli dejo"), so the
#    word lists below carry the romanised forms as well. Romanisation is inconsistent by nature —
#    mokljo / moklo / mokalje / moklavjo are all the same word — so these match on stems rather
#    than trying to enumerate spellings. Over-matching is cheap: it only buys an AI call, and the
#    AI still has to agree it is an order.
_ORDER_UNIT_RE = re.compile(
    r"\b("
    # English
    r"nos?|pcs?|pieces?|kgs?|kilo(?:gram)?s?|gms?|grams?|tons?|tonnes?|mtrs?|meters?|metres?|"
    r"mm|cm|ft|feet|inch(?:es)?|sets?|boxes?|box|packs?|bags?|rolls?|sheets?|bundles?|drums?|"
    r"litre?s?|liters?|ltrs?|units?|qty|quantity|dozen|coils?|bars?|rods?|plates?|"
    # Gujarati / Hindi units in Latin script. "nag" (નંગ) is the everyday word for "piece" and is
    # far more common than "nos" in a spoken order.
    r"nag|nang|naga|jodi|jod|peti|pettti|petti|thela|thelo|thaila|dabba|daba|"
    r"kilo|kilos|mitar|mitr|futt|fut|gaadi|gadi|truck|tempo|katta|bora|bori|"
    r"nug|nuga|vajan|weight"
    r")\b", re.IGNORECASE)

#    A message can name a quantity without naming a unit — "20 bearing mokli dejo". The verb is
#    then the signal. These are the ask-for-something verbs, English and romanised Gujarati/Hindi.
_ORDER_VERB_RE = re.compile(
    r"\b("
    # English
    r"order|orders|supply|dispatch|deliver|delivery|send|require[ds]?|requirement|"
    r"need(?:ed|s)?|want(?:ed)?|arrange|procure|purchase|"
    # mokalvu / mokljo / moklo / mokalje / moklavjo / mokalso  (to send)
    r"mok[al]*[jlvs]\w*|"
    # bhejvu / bhejo / bhejna / bhejdo  (to send, Hindi)
    r"bhej\w*|"
    # joie / joiye / joishe / joiye chhe  (needed / wanted)
    r"joi\w*|"
    # aapjo / apjo / aapo / aapva  (give)  and  lavjo / laavjo / lai aavjo  (bring)
    r"a+pj?o|a+pva|la+vj?o|la+vo|"
    # banavjo / banavo  (make)
    r"banav\w*|"
    # pahonchadjo / pohchado  (deliver)
    r"p[ao]h[oa]n?ch\w*|"
    # jarur / jaruri  (need)   chahiye / chaiye  (needed, Hindi)
    r"jaruri?|cha+h?iye|"
    # taiyar / tayar karo  (prepare)
    r"ta[iy]+ar"
    r")\b", re.IGNORECASE)

# Gujarati and Devanagari digits, in case an order is typed in native script.
_ANY_DIGIT_RE = re.compile(r"[0-9૦-૯०-९]")

#    Native-script messages (ગુજરાતી / हिन्दी) can't be word-matched without enumerating a
#    vocabulary, and a wrong list would silently drop real orders. Presence of the script is
#    treated as signal enough on its own — combined with the digit requirement that is roughly
#    as selective as the Latin word lists, and the AI still decides.
_INDIC_SCRIPT_RE = re.compile(r"[઀-૿ऀ-ॿ]")


def _strip_po_keyword(text: str) -> tuple:
    """(explicit, text_without_marker). The marker is removed so the AI reads the order itself
    rather than a prefix it has to explain away."""
    m = PO_KEYWORD_RE.match(text or "")
    return (True, text[m.end():].strip()) if m else (False, (text or "").strip())


def _looks_like_order(text: str) -> bool:
    """Cheap pre-filter: a quantity AND either a unit or an ask-for-something verb.

    The digit is non-negotiable — a purchase order line needs a quantity, so a message without
    one ("aa mokli dejo") can only ever produce an empty parse. If such a message really is an
    order, the "PO" marker forces it through regardless, which is what the marker is for.

    Deliberately generous on the word side: it only decides whether a message is worth an AI
    call, and the AI still has the final say."""
    t = text or ""
    if not _ANY_DIGIT_RE.search(t):
        return False
    if _INDIC_SCRIPT_RE.search(t):
        return True
    return bool(_ORDER_UNIT_RE.search(t)) or bool(_ORDER_VERB_RE.search(t))


async def _draft_po_from_text(text: str, phone: str, message_id: str, event_id: str = "") -> str:
    """Shared by both webhook routes (Meta and AiSensy).

    Two outcomes, depending on whether the owner marked the message as an order:

      "PO: 50 nos MS plate"  -> explicit. A draft PurchaseOrder is created immediately.
      "50 nos MS plate"      -> implicit. Nothing is created; the parse is stored on the
                                webhook_events row as a SUGGESTION with a one-click "Create PO"
                                button on the Webhooks page.

    The implicit path exists so forgetting the marker loses nothing, which was the one real cost
    of requiring a keyword. Neither path ever finalises a PO — both stop at draft.
    """
    explicit, body_text = _strip_po_keyword(text)
    if not explicit and not _looks_like_order(body_text):
        # Never reaches the AI. Ordinary chat on a business number stays ordinary chat.
        return "skipped (no order signal — add \"PO\" at the start to force one)"
    result = await _ai_parse_po_from_text(body_text)
    if not result:
        return "skipped (AI parse unavailable/failed)"
    if not result.get("is_po_request"):
        return "skipped (not a PO request)"
    raw_lines = result.get("lines") or []
    if not raw_lines:
        return "skipped (no items extracted)"
    # Phone match first — it's deterministic. Fall back to the AI's name guess only if the
    # contact's number isn't on any supplier record.
    supplier_id, supplier_name = await _aisensy_supplier_by_phone(phone)
    matched_by = "phone" if supplier_id else ""
    if not supplier_id:
        suppliers = await db.suppliers.find({}, {"_id": 0, "id": 1, "name": 1}).to_list(2000)
        supplier_id, supplier_name = _match_supplier_name(result.get("supplier_name") or "", suppliers)
        matched_by = "name" if supplier_id else "unmatched"
    po_lines = []
    for l in raw_lines:
        try:
            po_lines.append(POLine(
                description=str(l.get("description") or "Item").strip(),
                item_code="", hsn="",
                qty=float(l.get("qty") or 1), unit=str(l.get("unit") or "Nos"),
                rate=float(l.get("rate") or 0), gst_rate=18.0,
            ).model_dump())
        except Exception:
            continue
    if not po_lines:
        return "skipped (no valid items after parsing)"
    confidence = str(result.get("confidence") or "")

    if not explicit:
        # No marker: park it as a suggestion instead of creating anything. Stored on the event row
        # rather than in purchase_orders, so an unwanted guess never appears in the PO list and
        # never consumes a PO number.
        if event_id:
            await db.webhook_events.update_one({"id": event_id}, {"$set": {"suggested_po": {
                "lines": po_lines, "supplier_id": supplier_id, "supplier_name": supplier_name,
                "matched_by": matched_by, "confidence": confidence,
                "phone": phone, "message_id": message_id, "text": text, "created": False,
            }}})
            return (f"possible order — {len(po_lines)} line(s), confidence={confidence}. "
                    f"Not created: no \"PO\" marker. Use Create PO on the Webhooks page.")
        return "possible order, but no event row to attach it to — not created"

    doc = PurchaseOrder(
        supplier_id=supplier_id, supplier_name=supplier_name,
        lines=[POLine(**pl) for pl in po_lines],
        status="draft", source="whatsapp_ai",
        whatsapp_message_id=message_id, whatsapp_raw_text=text,
        ai_confidence=confidence,
        notes=f'Auto-drafted from {("WhatsApp " + phone) if phone else "WhatsApp"} '
              f'(supplier matched by {matched_by}): "{text}"',
    ).model_dump()
    doc["code"] = await gen_code("PO", "po")
    # Anything the AI wasn't sure about is drafted anyway, but carries a flag so it can be shown
    # differently rather than sitting in the list looking as trustworthy as a clean parse.
    doc["needs_review"] = confidence.lower() != "high" or matched_by == "unmatched"
    doc.update(compute_totals(doc["lines"], 0))
    await db.purchase_orders.insert_one(doc)
    return f"draft PO {doc['code']} created ({len(po_lines)} line(s), confidence={confidence}, supplier by {matched_by})"


@api.post("/webhooks/events/{event_id}/create-po")
async def create_po_from_suggestion(event_id: str, user=Depends(require_roles("admin", "manager"))):
    """Turn a parked suggestion into a real draft PO. This is the one-click path for a message
    that was an order but wasn't marked with "PO"."""
    ev = await db.webhook_events.find_one({"id": event_id}, {"_id": 0})
    if not ev:
        raise HTTPException(404, "Event not found")
    s = ev.get("suggested_po") or {}
    if not s:
        raise HTTPException(400, "No suggestion on this event")
    if s.get("created"):
        raise HTTPException(400, f"Already created as {s.get('code')}")
    # Same guard the webhook path uses: the same WhatsApp message must not produce two POs, even
    # if this endpoint is called twice or the message is redelivered later.
    if s.get("message_id"):
        dup = await db.purchase_orders.find_one({"whatsapp_message_id": s["message_id"]}, {"_id": 0, "code": 1})
        if dup:
            raise HTTPException(400, f"A PO already exists for this message ({dup.get('code')})")
    doc = PurchaseOrder(
        supplier_id=s.get("supplier_id", ""), supplier_name=s.get("supplier_name", ""),
        lines=[POLine(**pl) for pl in (s.get("lines") or [])],
        status="draft", source="whatsapp_ai",
        whatsapp_message_id=s.get("message_id", ""), whatsapp_raw_text=s.get("text", ""),
        ai_confidence=s.get("confidence", ""),
        notes=f'Created from a WhatsApp suggestion {s.get("phone") or ""} '
              f'(supplier matched by {s.get("matched_by")}): "{s.get("text","")}"',
    ).model_dump()
    doc["code"] = await gen_code("PO", "po")
    doc["needs_review"] = True  # it reached here without an explicit marker
    doc.update(compute_totals(doc["lines"], 0))
    await db.purchase_orders.insert_one(doc)
    await db.webhook_events.update_one({"id": event_id}, {"$set": {
        "suggested_po.created": True, "suggested_po.code": doc["code"],
        "result": f"draft PO {doc['code']} created from suggestion"}})
    return {"ok": True, "code": doc["code"], "id": doc["id"]}


@api.post("/webhooks/events/{event_id}/dismiss")
async def dismiss_suggestion(event_id: str, user=Depends(require_roles("admin", "manager"))):
    """Discard a suggestion that wasn't an order. Keeps the event row and its payload — only the
    pending prompt goes away."""
    r = await db.webhook_events.update_one({"id": event_id}, {"$set": {
        "suggested_po.created": True, "suggested_po.dismissed": True,
        "result": "suggestion dismissed"}})
    if not r.matched_count:
        raise HTTPException(404, "Event not found")
    return {"ok": True}


# --- Meta WhatsApp Cloud API ------------------------------------------------------------------
# Denplex owns WABA 3147719758764391 (number +91 70410 65333) in its OWN Meta Business portfolio,
# with AiSensy holding partner access. That means we can subscribe our own Meta app to the same
# WABA and receive webhooks DIRECTLY from Meta, free, while AiSensy keeps working. It also avoids
# AiSensy's Rs 2,000 + GST per month webhook charge.
#
# The decisive advantage over the AiSensy route: Meta splits the two directions into separate
# webhook FIELDS, so direction is structural rather than guessed —
#   "messages"           -> what the supplier sent US    (never becomes a PO)
#   "smb_message_echoes" -> what WE typed in the WhatsApp Business app on the phone. "SMB" is
#                           Meta's label for coexistence (a number on the Business app AND the
#                           Platform at once), which is exactly 7041065333. THIS is the field
#                           that carries Neel's own outgoing orders.
#   "message_echoes"     -> what WE sent through the Cloud API from some other app. Subscribed as
#                           well: it costs nothing and covers a future ERP-sends-the-PO flow.
# AiSensy could never tell us which `sender` values meant "agent-sent", which is what killed that
# approach — a supplier replying "ok, 50 confirmed" would have been parsed into a duplicate PO.
#
# Both echo fields are accepted. Subscribing to only "message_echoes" would have looked correct
# and delivered nothing, because a coexistence number's Business-app sends never use that field.
META_ECHO_FIELDS = {"message_echoes", "smb_message_echoes"}

def _meta_extract_text(m: dict) -> str:
    """Text out of a Meta message object. Covers plain text, captions on media, button/interactive
    replies, and a template's filled body — a first message to a supplier with no open 24-hour
    session has to go out as a template, so that path matters."""
    if not isinstance(m, dict):
        return ""
    t = m.get("type") or ""
    if t == "text":
        return str((m.get("text") or {}).get("body") or "")
    for k in ("image", "video", "document", "audio"):
        cap = (m.get(k) or {}).get("caption")
        if cap:
            return str(cap)
    if t == "button":
        return str((m.get("button") or {}).get("text") or "")
    if t == "interactive":
        i = m.get("interactive") or {}
        for k in ("button_reply", "list_reply"):
            if i.get(k):
                return str(i[k].get("title") or "")
    # Template sends arrive with the filled parameter values in components.
    parts = []
    for comp in ((m.get("template") or {}).get("components") or []):
        for p in (comp.get("parameters") or []):
            v = p.get("text") or (p.get("*") if isinstance(p.get("*"), str) else "")
            if v:
                parts.append(str(v))
    return " ".join(parts).strip()


def _meta_iter_messages(body: Any):
    """Yield (field, message, contact_wa_id) for every message in a Meta webhook payload.

    The array holding the messages is NOT always called "messages" — the key depends on the
    field, and getting this wrong is silent (an empty list reads exactly like "nothing to do"):

        field "messages"            -> value["messages"]         inbound, from the supplier
        field "smb_message_echoes"  -> value["message_echoes"]   what we typed in the Business app
        field "message_echoes"      -> value["message_echoes"]   what we sent via the Cloud API

    Confirmed against a real captured payload on 2026-09-25, after the first live test logged
    "no messages in payload" for an echo that in fact carried the full order text. Both keys are
    read for every field rather than mapped one-to-one, so a field that changes key, or carries
    both, still parses.

    Other keys seen on these payloads and correctly ignored: "statuses" (sent/delivered/read
    receipts, several per message) and "state_sync" (smb_app_state_sync). Neither holds a message.
    """
    for entry in ((body or {}).get("entry") or []):
        for change in (entry.get("changes") or []):
            field = str(change.get("field") or "")
            value = change.get("value") or {}
            contacts = value.get("contacts") or []
            wa_id = str((contacts[0] or {}).get("wa_id") or "") if contacts else ""
            for key in ("messages", "message_echoes"):
                for m in (value.get(key) or []):
                    yield field, m, wa_id


async def _process_meta_webhook(body: Any, event_id: str = "") -> str:
    """Turn a message WE sent into a DRAFT PurchaseOrder. Never auto-finalises one.

    Only the echo fields (META_ECHO_FIELDS) are parsed. `messages` (the supplier's side) is logged
    and ignored — that is what stops a reply becoming a duplicate PO."""
    results = []
    for field, m, wa_id in _meta_iter_messages(body):
        if field not in META_ECHO_FIELDS:
            results.append(f"skipped ({field}: inbound, not ours)")
            continue
        text = _meta_extract_text(m).strip()
        if not text:
            results.append(f"skipped (no text in {m.get('type') or 'message'})")
            continue
        message_id = str(m.get("id") or "")
        # On an echo, `to` is the supplier. Fall back to the contact wa_id. `from` is deliberately
        # NOT a fallback: on an echo that is OUR own number, which would file every PO against
        # Denplex itself.
        phone = str(m.get("to") or (m.get("recipient_id") or "") or wa_id or "")
        if message_id:
            dup = await db.purchase_orders.find_one({"whatsapp_message_id": message_id},
                                                    {"_id": 0, "id": 1, "code": 1})
            if dup:
                results.append(f"duplicate (already {dup.get('code') or dup.get('id')})")
                continue
        results.append(await _draft_po_from_text(text, phone, message_id, event_id))
    return "; ".join(results) if results else "no messages in payload"


async def _process_aisensy_webhook(body: Any, event_id: str = "") -> str:
    """Turns an agent-sent WhatsApp message into a DRAFT PurchaseOrder for review — never
    auto-finalizes one. Gated by AISENSY_TOPIC and AISENSY_AGENT_SENDERS (see above): until those
    are set from a real captured payload, this deliberately drafts nothing. Every event is still
    logged by receive_webhook, which is what the trial needs."""
    topic = str((body or {}).get("topic") or "")
    if topic and topic != AISENSY_TOPIC:
        return f"skipped (topic={topic}; expecting {AISENSY_TOPIC} — set the AISENSY_TOPIC env var once the real payload is confirmed)"
    msg = ((body or {}).get("data") or {}).get("message") or (body or {}).get("message") or {}
    if not isinstance(msg, dict) or not msg:
        return "skipped (no message object)"
    # Direction gate. message.created fires for both directions, so without this a supplier's
    # reply gets parsed into a second, duplicate PO.
    sender = str(msg.get("sender") or "").upper()
    if not AISENSY_AGENT_SENDERS:
        return f"skipped (sender={sender or 'unknown'}; AISENSY_AGENT_SENDERS is not set — refusing to draft a PO until we know which sender values mean agent-sent)"
    if sender not in AISENSY_AGENT_SENDERS:
        return f"skipped (sender={sender or 'unknown'} — not an agent-sent message)"
    mtype = str(msg.get("message_type") or "").upper()
    if mtype and mtype not in ("TEXT", "TEMPLATE"):
        return f"skipped (type={mtype})"
    text = _aisensy_extract_text(msg.get("message_content")).strip()
    if not text:
        return f"skipped (no text found in {mtype or 'message'})"
    message_id = str(msg.get("id") or msg.get("messageId") or "")
    # phone_number is the CONTACT's number regardless of direction. Never fall back to `sender` —
    # that is a role enum (e.g. "AGENT"), not a phone number.
    phone = str(msg.get("phone_number") or "")
    if message_id:
        dup = await db.purchase_orders.find_one({"whatsapp_message_id": message_id}, {"_id": 0, "id": 1, "code": 1})
        if dup:
            return f"duplicate (already {dup.get('code') or dup.get('id')})"
    return await _draft_po_from_text(text, phone, message_id, event_id)

async def _process_meta_background(event_id: str, body: Any):
    """Meta expects a fast 2xx; the AI parse takes a few seconds, so it runs here after the ack
    and updates the same webhook_events row with the real outcome."""
    try:
        result = await _process_meta_webhook(body, event_id)
        await db.webhook_events.update_one({"id": event_id}, {"$set": {"result": result, "processed": True}})
    except Exception as e:
        await db.webhook_events.update_one({"id": event_id}, {"$set": {"result": f"error: {e}", "processed": False}})


async def _process_aisensy_background(event_id: str, body: Any):
    """AiSensy expects a 2xx ack within 5s; the AI parse call can take a few seconds, so it runs
    here as a background task after the webhook has already been ack'd, updating the same
    webhook_events row with the real result once done."""
    try:
        result = await _process_aisensy_webhook(body, event_id)
        await db.webhook_events.update_one({"id": event_id}, {"$set": {"result": result, "processed": True}})
    except Exception as e:
        await db.webhook_events.update_one({"id": event_id}, {"$set": {"result": f"error: {e}", "processed": False}})

@api.get("/webhooks/{source}/{token}")
async def verify_webhook(source: str, token: str, request: Request):
    """Meta's webhook verification handshake.

    When you save a callback URL in the Meta app dashboard, Meta sends a GET with hub.mode,
    hub.verify_token and hub.challenge, and expects the challenge echoed back as PLAIN TEXT.
    Our receiver was POST-only, so Meta's setup would have failed at the first step.

    Two secrets, doing different jobs: the URL `token` proves the caller found our address, and
    `hub.verify_token` is what we typed into Meta's dashboard. Both must match."""
    cfg = await get_setting("webhooks") or {}
    src = cfg.get(source) or {}
    if not token or token != src.get("secret"):
        raise HTTPException(401, "Invalid webhook token")
    params = request.query_params
    mode = params.get("hub.mode")
    challenge = params.get("hub.challenge") or ""
    verify = params.get("hub.verify_token") or ""
    expected = src.get("verify_token") or ""
    if mode == "subscribe" and expected and verify == expected:
        # Plain text, not JSON - Meta compares the body byte for byte.
        return PlainTextResponse(challenge)
    raise HTTPException(403, "Verification failed")


@api.get("/webhooks/events")
async def list_webhook_events(user=Depends(require_roles("admin", "manager"))):
    return await db.webhook_events.find({}, {"_id": 0}).sort("received_at", -1).to_list(100)

@api.post("/webhooks/{source}/{token}")
async def receive_webhook(source: str, token: str, request: Request, background_tasks: BackgroundTasks):
    """Public inbound webhook (no JWT) — authenticated by the secret token in the URL.
    Logs every event raw so the real payload format can be inspected, then best-effort maps it."""
    cfg = await get_setting("webhooks") or {}
    src = cfg.get(source) or {}
    # Token first: a wrong token means this isn't the caller we think it is, so 401 is correct
    # and does not risk disabling a legitimate integration.
    if not token or token != src.get("secret"):
        raise HTTPException(401, "Invalid webhook token")
    if not src.get("enabled", True):
        # Valid token, source toggled off in the ERP. AiSensy disables a webhook after repeated
        # failures, so returning 4xx here would let a temporary toggle-off break it permanently.
        if source == "aisensy":
            return {"ok": True, "received": True, "result": "ignored (source disabled in ERP)"}
        raise HTTPException(404, "Webhook source not enabled")
    raw = await request.body()
    try:
        import json
        body = json.loads(raw.decode("utf-8", "ignore")) if raw else {}
    except Exception:
        body = {"_raw": raw.decode("utf-8", "ignore")[:5000]}
    if source == "meta":
        # Meta signs with HMAC-SHA256 over the raw body, sent as "sha256=<hex>" in
        # X-Hub-Signature-256. The app secret is the key.
        app_secret = src.get("app_secret") or ""
        sig = request.headers.get("X-Hub-Signature-256", "")
        sig_ok = True
        if app_secret:
            import hmac as _hmac
            expected = "sha256=" + _hmac.new(app_secret.encode("utf-8"), raw, hashlib.sha256).hexdigest()
            sig_ok = _hmac.compare_digest(expected, sig.strip())
        ev = {"id": new_id(), "source": source, "received_at": now_iso(), "body": body,
              "processed": False,
              "result": "queued" if sig_ok else "signature mismatch — logged, not processed",
              "sig_header": sig[:200]}
        await db.webhook_events.insert_one(dict(ev))
        if sig_ok:
            background_tasks.add_task(_process_meta_background, ev["id"], body)
            # Same delivery also feeds the Marketing dashboard (counts, comments, Lead Ads).
            background_tasks.add_task(_record_marketing_events, body)
        # Always 2xx. Meta retries on non-2xx and disables a webhook that keeps failing, so a
        # signature-format mismatch or a cold start must never surface as an error.
        return {"ok": True, "received": True, "result": ev["result"]}

    if source == "aisensy":
        shared = src.get("signing_secret") or ""
        sig = request.headers.get("X-AiSensy-Signature", "")
        sig_ok = (not shared) or _verify_aisensy_signature(raw, sig, shared)
        ev = {"id": new_id(), "source": source, "received_at": now_iso(), "body": body,
              "processed": False,
              "result": "queued" if sig_ok else "signature mismatch — logged, not processed",
              # Kept so the real signing format can be derived from a live delivery if our
              # HMAC-SHA256-hex assumption turns out to be wrong.
              "sig_header": sig[:200]}
        await db.webhook_events.insert_one(dict(ev))
        if sig_ok:
            background_tasks.add_task(_process_aisensy_background, ev["id"], body)
        # ALWAYS 2xx. AiSensy retries once after 5 minutes and disables the webhook outright after
        # repeated failures, so a signature-format mismatch, a cold start, or a parse fault must
        # never reach them as an error. The event row above records what actually happened.
        return {"ok": True, "received": True, "result": ev["result"]}
    ev = {"id": new_id(), "source": source, "received_at": now_iso(), "body": body, "processed": False, "result": ""}
    try:
        ev["result"] = await _process_webhook(source, body)
        ev["processed"] = True
    except Exception as e:
        ev["result"] = f"map-skipped: {e}"
    await db.webhook_events.insert_one(dict(ev))
    return {"ok": True, "received": True, "result": ev["result"]}

@api.put("/invoices/{iid}")
async def update_invoice(iid: str, inv: Invoice, user=Depends(require_roles("admin", "accountant"))):
    existing = await db.invoices.find_one({"id": iid}, {"_id": 0})
    if existing and _eway_edit_locked(existing):
        raise HTTPException(423, "Invoice locked: its e-way bill validity period has ended, so it can no longer be edited.")
    data = inv.model_dump(); data.pop("id", None); data.pop("created_at", None)
    data.update(compute_invoice_totals(data["lines"], data.get("is_interstate", False), data.get("round_off", 0), data.get("tds", 0), data.get("extra_charges"), data.get("tcs", 0)))
    await db.invoices.update_one({"id": iid}, {"$set": data})
    return {"ok": True}

@api.delete("/invoices/{iid}")
async def del_invoice(iid: str, user=Depends(require_roles("admin", "accountant"))):
    doc = await db.invoices.find_one({"id": iid}, {"_id": 0})
    # The edit lock applied to PUT but not here, so a locked invoice could still be deleted
    # outright — a bigger hole than editing it. Once the e-way validity has passed the
    # document is with the GST portal; it should be reversed by a credit note, not removed.
    if doc and _eway_edit_locked(doc):
        raise HTTPException(423, "Invoice locked: its e-way bill validity period has ended. Issue a credit note instead of deleting it.")
    await _recycle("invoices", "Invoice", doc, user)
    await db.invoices.delete_one({"id": iid})
    return {"ok": True}

# ---------------- QC Reports ----------------
@api.post("/qc-reports")
async def create_qc(q: QCReport, user=Depends(require_roles("admin", "manager", "qc", "trial", "employee"))):
    doc = q.model_dump()
    doc["code"] = await gen_code("QC", "qc")
    if q.work_order_id:
        wo = await db.work_orders.find_one({"id": q.work_order_id}, {"_id": 0})
        if wo:
            doc["work_order_code"] = wo.get("code", "")
            doc["customer_id"] = doc.get("customer_id") or wo.get("customer_id", "")
            doc["customer_name"] = doc.get("customer_name") or wo.get("customer_name", "")
    if doc.get("photos"):
        doc["photos"] = [await _drive_offload(ph, f"qc-{doc.get('code','')}-{i}.jpg", "image/jpeg", "QC Photos") for i, ph in enumerate(doc["photos"])]
    await db.qc_reports.insert_one(doc)
    return serialize(doc)

@api.get("/qc-reports")
async def list_qc(user=Depends(get_current_user)):
    return await list_collection(db.qc_reports)

@api.delete("/qc-reports/{qid}")
async def del_qc(qid: str, user=Depends(require_roles("admin", "manager", "qc"))):
    await db.qc_reports.delete_one({"id": qid})
    return {"ok": True}

# ---------------- Documents ----------------
def _doc_mime(name):
    import mimetypes
    return mimetypes.guess_type(name or "")[0] or "application/octet-stream"

@api.post("/documents")
async def upload_doc(d: DocumentMeta, user=Depends(require_roles("admin", "manager", "trial"))):
    doc = d.model_dump()
    doc["uploaded_by"] = user["name"]
    doc["file_base64"] = await _drive_offload(doc.get("file_base64"), doc.get("name") or "document", _doc_mime(doc.get("name")), "Documents")
    await db.documents.insert_one(doc)
    return serialize(doc)

@api.get("/documents")
async def list_docs(linked_to: Optional[str] = None, user=Depends(get_current_user)):
    q = {"linked_to": linked_to} if linked_to else {}
    docs = await db.documents.find(q, {"_id": 0, "file_base64": 0}).sort("created_at", -1).to_list(500)
    for d in docs:
        d["has_file"] = True
    return docs

@api.get("/documents/{did}/download")
async def download_doc(did: str, user=Depends(get_current_user)):
    doc = await db.documents.find_one({"id": did}, {"_id": 0})
    if not doc or not doc.get("file_base64"):
        raise HTTPException(404, "No file on this document")
    data = await _resolve_b64_or_drive(doc["file_base64"])
    return Response(content=data, media_type=_doc_mime(doc.get("name")),
        headers={"Content-Disposition": f'attachment; filename="{doc.get("name","document")}"'})

@api.get("/documents/{did}/revisions/{rev_no}/download")
async def download_doc_rev(did: str, rev_no: int, user=Depends(get_current_user)):
    doc = await db.documents.find_one({"id": did}, {"_id": 0})
    if not doc:
        raise HTTPException(404, "Document not found")
    rev = next((r for r in doc.get("revisions", []) if int(r.get("rev_no", -1)) == rev_no), None)
    if not rev or not rev.get("file_base64"):
        raise HTTPException(404, "No file for this revision")
    data = await _resolve_b64_or_drive(rev["file_base64"])
    return Response(content=data, media_type=_doc_mime(doc.get("name")),
        headers={"Content-Disposition": f'attachment; filename="{doc.get("name","document")}-rev{rev_no}"'})

@api.delete("/documents/{did}")
async def del_doc(did: str, user=Depends(require_roles("admin", "manager"))):
    await db.documents.delete_one({"id": did})
    return {"ok": True}

# ---------------- Dashboard ----------------
@api.get("/dashboard/stats")
async def dashboard_stats(user=Depends(get_current_user)):
    # Nine independent queries, so they go CONCURRENTLY rather than one after another. Awaiting
    # them in sequence meant nine round-trips to Atlas at ~280ms each — 3.4 seconds to return a
    # single kilobyte. None of them depends on another's result, so gather costs one round-trip
    # of wall time instead of nine. Projections stay as they were.
    rev_pipeline = [
        {"$match": {"status": {"$in": ["paid", "sent"]}}},
        {"$group": {"_id": None, "total": {"$sum": "$total"}}},
    ]
    (items, open_wo, qc_pending, leads_open, customers,
     rev_doc, items_count, repeat_customers, recent) = await asyncio.gather(
        db.items.find(
            {}, {"_id": 0, "id": 1, "sku": 1, "name": 1, "qty_on_hand": 1, "reorder_level": 1, "uom": 1}
        ).to_list(5000),
        db.work_orders.count_documents({"status": {"$in": ["planned", "in_progress"]}}),
        db.work_orders.count_documents({"status": "qc"}),
        db.leads.count_documents({"status": {"$in": ["new", "contacted", "qualified"]}}),
        db.customers.count_documents({}),
        db.invoices.aggregate(rev_pipeline).to_list(1),
        db.items.count_documents({}),
        db.customers.count_documents({"customer_type": "repeat"}),
        db.work_orders.find({}, {"_id": 0}).sort("created_at", -1).to_list(8),
    )
    low_stock = [i for i in items if i.get("qty_on_hand", 0) <= i.get("reorder_level", 0)]
    revenue = float(rev_doc[0]["total"]) if rev_doc else 0.0
    return {
        "open_wo": open_wo,
        "qc_pending": qc_pending,
        "low_stock_count": len(low_stock),
        "low_stock_items": low_stock[:10],
        "leads_open": leads_open,
        "customers": customers,
        "repeat_customers": repeat_customers,
        "revenue": round(revenue, 2),
        "items_count": items_count,
        "recent_wo": recent,
    }

# ---------------- P1: Accounting (Expenses + GST Report) ----------------
@api.post("/expenses")
async def create_expense(e: Expense, user=Depends(require_roles("admin", "manager", "accountant", "ca", "trial"))):
    doc = e.model_dump()
    amt = float(doc.get("amount") or 0)
    rate = float(doc.get("gst_rate") or 0)
    doc["gst_amount"] = round(amt * rate / 100.0, 2)
    doc["total"] = round(amt + doc["gst_amount"], 2)
    await db.expenses.insert_one(doc)
    return serialize(doc)

@api.get("/expenses")
async def list_expenses(user=Depends(require_roles("admin", "manager", "accountant", "ca"))):
    return await list_collection(db.expenses)

@api.delete("/expenses/{eid}")
async def del_expense(eid: str, user=Depends(require_roles("admin", "accountant", "ca"))):
    await db.expenses.delete_one({"id": eid})
    return {"ok": True}

@api.get("/accounting/gst-report")
async def gst_report(period_from: Optional[str] = None, period_to: Optional[str] = None,
                     user=Depends(require_roles("admin", "manager", "accountant", "ca"))):
    invq = {}
    if period_from or period_to:
        invq["date"] = {}
        if period_from: invq["date"]["$gte"] = period_from
        if period_to: invq["date"]["$lte"] = period_to
    invs = await db.invoices.find(invq, {"_id": 0}).to_list(5000)
    output_cgst = sum(i.get("cgst", 0) for i in invs)
    output_sgst = sum(i.get("sgst", 0) for i in invs)
    output_igst = sum(i.get("igst", 0) for i in invs)
    output_taxable = sum(i.get("subtotal", 0) for i in invs)

    exq = {}
    if period_from or period_to:
        exq["date"] = {}
        if period_from: exq["date"]["$gte"] = period_from
        if period_to: exq["date"]["$lte"] = period_to
    expenses = await db.expenses.find(exq, {"_id": 0}).to_list(5000)
    input_gst = sum(e.get("gst_amount", 0) for e in expenses)
    input_taxable = sum(e.get("amount", 0) for e in expenses)

    return {
        "period_from": period_from or "",
        "period_to": period_to or "",
        "output": {
            "taxable": round(output_taxable, 2),
            "cgst": round(output_cgst, 2),
            "sgst": round(output_sgst, 2),
            "igst": round(output_igst, 2),
            "total_gst": round(output_cgst + output_sgst + output_igst, 2),
            "invoice_count": len(invs),
        },
        "input": {
            "taxable": round(input_taxable, 2),
            "total_gst": round(input_gst, 2),
            "expense_count": len(expenses),
        },
        "net_liability": round((output_cgst + output_sgst + output_igst) - input_gst, 2),
    }

# ---------------- P1: HR (Employees + Attendance) ----------------
@api.post("/employees")
async def create_emp(e: Employee, user=Depends(require_roles("admin", "manager"))):
    doc = e.model_dump()
    doc["code"] = await gen_code("EMP", "employee")
    await db.employees.insert_one(doc)
    return serialize(doc)

@api.get("/employees")
async def list_emp(user=Depends(get_current_user)):
    return await list_collection(db.employees)

@api.put("/employees/{eid}")
async def upd_emp(eid: str, e: Employee, user=Depends(require_roles("admin", "manager"))):
    data = e.model_dump(); data.pop("id", None); data.pop("created_at", None)
    await db.employees.update_one({"id": eid}, {"$set": data})
    return {"ok": True}

@api.delete("/employees/{eid}")
async def del_emp(eid: str, user=Depends(require_roles("admin"))):
    await db.employees.delete_one({"id": eid})
    return {"ok": True}

@api.post("/attendance")
async def create_att(a: Attendance, user=Depends(require_roles("admin", "manager"))):
    emp = await db.employees.find_one({"id": a.employee_id}, {"_id": 0})
    doc = a.model_dump()
    if emp: doc["employee_name"] = emp.get("name", "")
    await db.attendance.insert_one(doc)
    return serialize(doc)

@api.get("/attendance")
async def list_att(user=Depends(get_current_user)):
    return await list_collection(db.attendance, sort_key="date")

@api.delete("/attendance/{aid}")
async def del_att(aid: str, user=Depends(require_roles("admin", "manager"))):
    await db.attendance.delete_one({"id": aid})
    return {"ok": True}

# ---------------- P1: Marketing / Social Campaigns ----------------
@api.post("/campaigns")
async def create_camp(c: Campaign, user=Depends(require_roles("admin", "manager", "sales", "marketing", "trial"))):
    doc = c.model_dump()
    await db.campaigns.insert_one(doc)
    return serialize(doc)

@api.get("/campaigns")
async def list_camp(user=Depends(get_current_user)):
    return await list_collection(db.campaigns)

@api.put("/campaigns/{cid}")
async def upd_camp(cid: str, c: Campaign, user=Depends(require_roles("admin", "manager", "sales", "marketing"))):
    data = c.model_dump(); data.pop("id", None); data.pop("created_at", None)
    await db.campaigns.update_one({"id": cid}, {"$set": data})
    return {"ok": True}

@api.delete("/campaigns/{cid}")
async def del_camp(cid: str, user=Depends(require_roles("admin", "manager", "sales", "marketing"))):
    await db.campaigns.delete_one({"id": cid})
    return {"ok": True}

# ---------------- Marketing: live Meta data (Facebook Page, Instagram, WhatsApp) ----------------
# Pure Graph API / webhook parsing lives in meta_marketing.py. Here: storage, cache and routes.
# Events (WhatsApp messages, comments, mentions, Lead Ads) arrive by webhook within seconds and are
# stored in db.marketing_events. Follower and reach numbers are not pushed by Meta, so they are read
# from the Graph API and cached in settings for META_REFRESH_SECONDS (default 15 minutes).
import meta_marketing as _mm

_MKT_CACHE_KEY = "marketing_meta_cache"
_mkt_lock = asyncio.Lock()
MKT_REFRESH_SECONDS = int(os.environ.get("META_REFRESH_SECONDS", "900") or 900)

# Facebook Page and Instagram connection, set by an admin in Settings, Facebook and Instagram.
# Stored in db.settings _id "meta_marketing". Secrets are kept encrypted (same Fernet key as the
# mailbox passwords) and never sent back to the browser:
#   app_id, login_config_id              the Meta app the ERP signs in through (not secret)
#   app_secret_encrypted                 optional; the WhatsApp webhook's App Secret is used if empty
#   user_token_encrypted, user_token_expires_at   long-lived user token from Connect with Facebook
#   page_id, page_name, page_token_encrypted       the chosen Page and its own token (doesn't expire)
#   ig_user_id, ig_username, pages[]     linked Instagram account; Pages the user could pick from
#   system_token_encrypted               a pasted System User token, the other way to connect
# The META_ACCESS_TOKEN / META_FB_PAGE_ID variables still work and are used only when nothing is
# connected here.
_META_SETTINGS_KEY = "meta_marketing"


def _meta_redirect_uri() -> str:
    explicit = os.environ.get("META_OAUTH_REDIRECT_URI", "").strip()
    if explicit:
        return explicit
    base = GOOGLE_OAUTH_REDIRECT_URI.split("/api/", 1)[0]
    return f"{base}/api/marketing/meta/oauth/callback"


async def _meta_app_secret(cfg: Dict[str, Any]) -> str:
    if cfg.get("app_secret_encrypted"):
        return _dec(cfg["app_secret_encrypted"])
    return ((await get_setting("webhooks") or {}).get("meta") or {}).get("app_secret", "") or ""


async def _meta_env() -> Dict[str, str]:
    env = _mm.meta_env()
    cfg = await get_setting(_META_SETTINGS_KEY) or {}
    page_token = _dec(cfg["page_token_encrypted"]) if cfg.get("page_token_encrypted") else ""
    user_token = _dec(cfg["user_token_encrypted"]) if cfg.get("user_token_encrypted") else ""
    system_token = _dec(cfg["system_token_encrypted"]) if cfg.get("system_token_encrypted") else ""
    if page_token or user_token or system_token:
        env.update({
            "token": system_token or user_token,
            "page_token": page_token,
            "page_id": cfg.get("page_id", "") or env["page_id"],
            "ig_user_id": cfg.get("ig_user_id", "") or env["ig_user_id"],
            "source": "settings",
        })
    elif env["token"]:
        env["source"] = "railway"
    return env


def _meta_connected(env: Dict[str, str]) -> bool:
    return bool(env.get("token") or (env.get("page_token") and env.get("page_id")))


async def _meta_pick_page(cl: "httpx.AsyncClient", token: str, page_id: str = "") -> Dict[str, Any]:
    """Pages the token can see, and the one chosen (page_id, or the only/first one)."""
    acc = await _mm.graph_get(cl, "me/accounts", token, fields="id,name,access_token,instagram_business_account", limit=50)
    rows = acc.get("data") or []
    if not rows:
        raise _mm.GraphError("No Facebook Page came back. Choose the Denplex Page when Facebook asks which Pages to share.")
    chosen = next((r for r in rows if str(r.get("id")) == str(page_id)), None) or rows[0]
    ig_id = str(((chosen.get("instagram_business_account") or {}).get("id")) or "")
    ig_username = ""
    if ig_id:
        try:
            ig = await _mm.graph_get(cl, ig_id, chosen.get("access_token") or token, fields="username")
            ig_username = ig.get("username", "")
        except _mm.GraphError:
            pass
    return {
        "pages": [{"id": str(r.get("id")), "name": r.get("name", "")} for r in rows],
        "page_id": str(chosen.get("id")), "page_name": chosen.get("name", ""),
        "page_token_encrypted": _enc(chosen.get("access_token") or token),
        "ig_user_id": ig_id, "ig_username": ig_username,
    }


async def _meta_missing_perms(cl: "httpx.AsyncClient", token: str) -> List[Dict[str, str]]:
    """Permissions the ERP asks for that this token doesn't hold (empty if Meta won't say)."""
    try:
        rows = (await _mm.graph_get(cl, "me/permissions", token)).get("data") or []
    except _mm.GraphError:
        return []
    return _mm.missing_permissions(rows) if rows else []


async def _meta_after_connect(user_name: str, how: str):
    """Fresh numbers next time the dashboard opens, Page events switched on, and an audit line."""
    await db.settings.delete_one({"_id": _MKT_CACHE_KEY})
    env = await _meta_env()
    try:
        async with httpx.AsyncClient(timeout=20) as cl:
            await _mm.graph_post(cl, f'{env["page_id"]}/subscribed_apps', env["page_token"],
                                 subscribed_fields=",".join(_mm.PAGE_WEBHOOK_FIELDS))
        await db.settings.update_one({"_id": _META_SETTINGS_KEY}, {"$set": {"subscribe_error": ""}})
    except Exception as e:
        await db.settings.update_one({"_id": _META_SETTINGS_KEY}, {"$set": {"subscribe_error": str(e)[:300]}})
    await write_audit(user_name, "meta_connect", "settings", env.get("page_id", ""), {"how": how})


class MetaSettingsIn(BaseModel):
    app_id: Optional[str] = None
    login_config_id: Optional[str] = None
    app_secret: Optional[str] = ""      # write-only; blank keeps what is saved
    system_token: Optional[str] = ""    # write-only; blank keeps what is saved
    page_id: Optional[str] = None       # switch to another Page the saved token can see


@api.get("/settings/meta")
async def get_meta_settings(user=Depends(require_roles("admin"))):
    cfg = await get_setting(_META_SETTINGS_KEY) or {}
    env = await _meta_env()
    wh_secret = bool(((await get_setting("webhooks") or {}).get("meta") or {}).get("app_secret"))
    return {
        "app_id": cfg.get("app_id", ""), "login_config_id": cfg.get("login_config_id", ""),
        "app_secret_set": bool(cfg.get("app_secret_encrypted")), "webhook_app_secret_set": wh_secret,
        "redirect_uri": _meta_redirect_uri(),
        "connected": _meta_connected(env), "source": env.get("source", ""),
        "how": cfg.get("how", ""), "page": {"id": cfg.get("page_id", ""), "name": cfg.get("page_name", "")} if cfg.get("page_id") else None,
        "instagram": {"id": cfg.get("ig_user_id", ""), "username": cfg.get("ig_username", "")} if cfg.get("ig_user_id") else None,
        "pages": cfg.get("pages", []), "user_token_expires_at": cfg.get("user_token_expires_at", ""),
        "connected_at": cfg.get("connected_at", ""), "connected_by": cfg.get("connected_by", ""),
        "subscribe_error": cfg.get("subscribe_error", ""),
        "missing_permissions": cfg.get("missing_permissions", []) if _meta_connected(env) and env.get("source") == "settings" else [],
        "last_error": cfg.get("last_error", ""),
    }


@api.put("/settings/meta")
async def put_meta_settings(body: MetaSettingsIn, user=Depends(require_roles("admin"))):
    cfg = await get_setting(_META_SETTINGS_KEY) or {}
    upd: Dict[str, Any] = {}
    if body.app_id is not None:
        upd["app_id"] = body.app_id.strip()
    if body.login_config_id is not None:
        upd["login_config_id"] = body.login_config_id.strip()
    if (body.app_secret or "").strip():
        upd["app_secret_encrypted"] = _enc(body.app_secret.strip())
    token = (body.system_token or "").strip()
    new_page = (body.page_id or "").strip()
    if token or (new_page and new_page != cfg.get("page_id")):
        if token:
            use = token
        elif cfg.get("system_token_encrypted"):
            use = _dec(cfg["system_token_encrypted"])
        elif cfg.get("user_token_encrypted"):
            use = _dec(cfg["user_token_encrypted"])
        else:
            raise HTTPException(400, "Connect with Facebook first, then pick the Page")
        try:
            async with httpx.AsyncClient(timeout=20) as cl:
                picked = await _meta_pick_page(cl, use, new_page)
                if token:
                    picked["missing_permissions"] = await _meta_missing_perms(cl, token)
        except _mm.GraphError as e:
            raise HTTPException(400, f"Meta didn't accept that: {e}")
        upd.update(picked)
        if token:
            upd.update({"system_token_encrypted": _enc(token), "how": "system_user",
                        "user_token_encrypted": "", "user_token_expires_at": ""})
        upd.update({"connected_at": now_iso(), "connected_by": user["name"]})
    if upd:
        await db.settings.update_one({"_id": _META_SETTINGS_KEY}, {"$set": upd}, upsert=True)
    if "page_token_encrypted" in upd:
        await _meta_after_connect(user["name"], "system_user" if token else "page_change")
    return await get_meta_settings(user)


@api.get("/settings/meta/oauth/start")
async def meta_oauth_start(user=Depends(require_roles("admin"))):
    cfg = await get_setting(_META_SETTINGS_KEY) or {}
    if not cfg.get("app_id"):
        raise HTTPException(400, "Enter the Meta App ID first")
    if not await _meta_app_secret(cfg):
        raise HTTPException(400, "Enter the Meta App Secret first")
    state = secrets.token_urlsafe(16)
    await db.settings.update_one({"_id": _META_SETTINGS_KEY},
                                 {"$set": {"oauth_state": state, "oauth_by": user["name"]}}, upsert=True)
    return {"auth_url": _mm.oauth_dialog_url(cfg["app_id"], _meta_redirect_uri(), state, cfg.get("login_config_id", ""))}


@api.get("/marketing/meta/oauth/callback")
async def meta_oauth_callback(code: str = "", state: str = "", error: str = "", error_reason: str = ""):
    from fastapi.responses import RedirectResponse
    from urllib.parse import quote
    back = f"{QR_BASE_URL}/app/settings?tab=meta&meta="
    cfg = await get_setting(_META_SETTINGS_KEY) or {}
    if error or not code:
        return RedirectResponse(back + ("cancelled" if error_reason == "user_denied" else "error"))
    if not state or state != cfg.get("oauth_state"):
        return RedirectResponse(back + "error")
    secret = await _meta_app_secret(cfg)
    try:
        async with httpx.AsyncClient(timeout=20) as cl:
            short = await _mm.oauth_token(cl, client_id=cfg.get("app_id", ""), client_secret=secret,
                                          redirect_uri=_meta_redirect_uri(), code=code)
            long = await _mm.oauth_token(cl, grant_type="fb_exchange_token", client_id=cfg.get("app_id", ""),
                                         client_secret=secret, fb_exchange_token=short.get("access_token", ""))
            user_token = long.get("access_token") or short.get("access_token") or ""
            picked = await _meta_pick_page(cl, user_token, cfg.get("page_id", ""))
            missing = await _meta_missing_perms(cl, user_token)
    except _mm.GraphError as e:
        await db.settings.update_one({"_id": _META_SETTINGS_KEY},
                                     {"$set": {"last_error": str(e)[:300]}, "$unset": {"oauth_state": ""}})
        return RedirectResponse(back + "error&reason=" + quote(str(e)[:160]))
    expires = ""
    if long.get("expires_in"):
        expires = (datetime.now(timezone.utc) + timedelta(seconds=int(long["expires_in"]))).isoformat()
    who = cfg.get("oauth_by", "")
    await db.settings.update_one({"_id": _META_SETTINGS_KEY}, {
        "$set": {**picked, "user_token_encrypted": _enc(user_token), "user_token_expires_at": expires,
                 "system_token_encrypted": "", "how": "facebook_login", "missing_permissions": missing,
                 "connected_at": now_iso(), "connected_by": who, "last_error": ""},
        "$unset": {"oauth_state": "", "oauth_by": ""}}, upsert=True)
    await _meta_after_connect(who or "admin", "facebook_login")
    return RedirectResponse(back + ("partial" if missing else "connected"))


@api.post("/settings/meta/disconnect")
async def meta_disconnect(user=Depends(require_roles("admin"))):
    keep = ("app_id", "login_config_id", "app_secret_encrypted")
    cfg = await get_setting(_META_SETTINGS_KEY) or {}
    await db.settings.replace_one({"_id": _META_SETTINGS_KEY},
                                  {"_id": _META_SETTINGS_KEY, **{k: cfg[k] for k in keep if k in cfg}}, upsert=True)
    await db.settings.delete_one({"_id": _MKT_CACHE_KEY})
    await write_audit(user["name"], "meta_disconnect", "settings", cfg.get("page_id", ""), {})
    return {"ok": True}



async def _record_marketing_events(body: Any):
    """Store marketing events from one Meta webhook delivery. Runs after the webhook has been
    acknowledged, so a failure here never makes Meta retry or disable the webhook."""
    try:
        rows = _mm.normalize_webhook(body)
    except Exception as e:  # a payload shape we don't know must not break the PO capture
        logging.warning("marketing webhook parse failed: %s", e)
        return
    for r in rows:
        key = f'{r["channel"]}:{r["kind"]}:{r.get("ref") or new_id()}'
        doc = {**r, "id": key, "received_at": now_iso()}
        try:
            res = await db.marketing_events.update_one({"id": key}, {"$setOnInsert": doc}, upsert=True)
            if r["kind"] == "lead" and res.upserted_id is not None:
                await _import_meta_lead(r)
        except Exception as e:
            logging.warning("marketing event %s not stored: %s", key, e)


async def _import_meta_lead(ev: Dict[str, Any]):
    """A Lead Ad form was filled: read the answers from the Graph API and add a NEW lead to Sales →
    Leads (source meta_ads). Without a token only the event is kept; the lead can't be read."""
    env = await _meta_env()
    lead_id = (ev.get("extra") or {}).get("leadgen_id") or ""
    if not _meta_connected(env) or not lead_id:
        return
    if await db.leads.find_one({"meta_leadgen_id": lead_id}, {"_id": 1}):
        return
    try:
        async with httpx.AsyncClient(timeout=20) as cl:
            ids = await _mm.resolve_ids(cl, env)
            lead = await _mm.graph_get(cl, lead_id, ids["page_token"],
                                       fields="field_data,created_time,ad_name,campaign_name,form_id")
    except _mm.GraphError as e:
        await db.marketing_events.update_one({"id": f"facebook:lead:{lead_id}"}, {"$set": {"import_error": str(e)}})
        logging.warning("Meta lead %s could not be read: %s", lead_id, e)
        return
    f = _mm.lead_fields(lead)
    doc = Lead(name=f["name"], company=f["company"], phone=f["phone"], email=f["email"],
               source="meta_ads", requirement=f["requirement"], notes=f["notes"]).model_dump()
    doc["meta_leadgen_id"] = lead_id
    await db.leads.insert_one(doc)
    await db.marketing_events.update_one({"id": f"facebook:lead:{lead_id}"},
                                         {"$set": {"who": f["name"], "lead_id": doc["id"]}})


async def _marketing_snapshot(days: int, force: bool) -> Dict[str, Any]:
    """Cached Graph API numbers. Returns {} when Meta isn't connected."""
    env = await _meta_env()
    if not _meta_connected(env):
        return {}
    cache = await get_setting(_MKT_CACHE_KEY)
    fresh = False
    if cache.get("fetched_at") and cache.get("days") == days:
        try:
            age = (datetime.now(timezone.utc) - datetime.fromisoformat(cache["fetched_at"])).total_seconds()
            fresh = age < MKT_REFRESH_SECONDS
        except ValueError:
            pass
    if fresh and not force:
        return cache
    async with _mkt_lock:
        cache = await get_setting(_MKT_CACHE_KEY)  # another request may have refreshed it
        try:
            snap = await _mm.fetch_snapshot(days, env=env)
            snap["error"] = ""
            await db.settings.update_one({"_id": _MKT_CACHE_KEY}, {"$set": snap}, upsert=True)
            return snap
        except _mm.GraphError as e:
            # Keep showing the last good numbers, with the reason they are not current.
            await db.settings.update_one({"_id": _MKT_CACHE_KEY}, {"$set": {"error": str(e), "error_at": now_iso()}}, upsert=True)
            cache["error"] = str(e)
            return cache
        except Exception as e:
            logging.warning("Meta snapshot failed: %s", e)
            cache["error"] = "Could not reach Meta just now"
            return cache


@api.get("/marketing/dashboard")
async def marketing_dashboard(days: int = 28, refresh: bool = False, user=Depends(get_current_user)):
    days = max(7, min(int(days or 28), 30))
    now = datetime.now(timezone.utc)
    since = (now - timedelta(days=days)).isoformat()
    events = await db.marketing_events.find({"at": {"$gte": since}}, {"_id": 0}).to_list(50000)
    token_set = _meta_connected(await _meta_env())
    if not token_set and not events:
        # Nothing connected yet: show the layout with clearly labelled sample numbers.
        return _mm.sample_dashboard(days, now)

    snap = await _marketing_snapshot(days, force=bool(refresh) and user.get("role") in ("admin", "manager", "marketing"))
    supplier_keys = {k for k in (_aisensy_norm_phone(s.get("phone")) for s in
                     await db.suppliers.find({}, {"_id": 0, "phone": 1}).to_list(5000)) if k}
    wa = _mm.whatsapp_summary(events, min(days, 7), now, supplier_keys)
    wa["connected"] = any(e.get("channel") == "whatsapp" for e in events)

    feed = [e for e in events if e.get("kind") not in ("wa_status", "wa_out")]
    feed.sort(key=lambda e: e.get("at") or "", reverse=True)
    activity = [{k: e.get(k) for k in ("channel", "kind", "at", "who", "detail", "extra", "lead_id")} for e in feed[:30]]
    for a in activity:  # never send more of a WhatsApp number than its last four digits
        if a.get("extra"):
            a["extra"] = {k: v for k, v in a["extra"].items() if k in ("phone_tail", "status")}

    meta_leads = await db.leads.find({"source": "meta_ads", "created_at": {"$gte": since}},
                                     {"_id": 0, "id": 1, "name": 1, "company": 1, "status": 1, "created_at": 1}
                                     ).sort("created_at", -1).to_list(500)
    return {
        "sample": False,
        "token_set": token_set,
        "facebook": snap.get("facebook") or {"connected": False},
        "instagram": snap.get("instagram") or {"connected": False},
        "whatsapp": wa,
        "activity": activity,
        "comments": sum(1 for e in events if e.get("kind") == "comment"),
        "leads": {"meta_ads": len(meta_leads), "recent": meta_leads[:5]},
        "error": snap.get("error", ""),
        "days": days,
        "fetched_at": snap.get("fetched_at") or "",
        "refresh_seconds": MKT_REFRESH_SECONDS,
        "server_time": now.isoformat(),
    }


@api.get("/marketing/meta/status")
async def marketing_meta_status(user=Depends(require_roles("admin", "manager", "marketing"))):
    env = await _meta_env()
    meta_cfg = (await get_setting("webhooks") or {}).get("meta") or {}
    out: Dict[str, Any] = {
        "token_set": _meta_connected(env), "graph_version": env["version"], "source": env.get("source", ""),
        "page": None, "instagram": None, "page_subscribed_fields": [],
        "whatsapp": {"waba_id": meta_cfg.get("waba_id", ""), "webhook_enabled": meta_cfg.get("enabled", True),
                     "app_secret_set": bool(meta_cfg.get("app_secret"))},
        "webhook_url_set": bool(meta_cfg.get("secret")),
        "last_event": {}, "error": "",
    }
    for ch in ("whatsapp", "facebook", "instagram"):
        last = await db.marketing_events.find({"channel": ch}, {"_id": 0, "at": 1}).sort("at", -1).to_list(1)
        out["last_event"][ch] = last[0]["at"] if last else ""
    if _meta_connected(env):
        try:
            async with httpx.AsyncClient(timeout=20) as cl:
                ids = await _mm.resolve_ids(cl, env)
                out["page"] = {"id": ids["page_id"], "name": ids["page_name"]}
                if ids["ig_user_id"]:
                    ig = await _mm.graph_get(cl, ids["ig_user_id"], ids["page_token"], fields="username")
                    out["instagram"] = {"id": ids["ig_user_id"], "username": ig.get("username", "")}
                subs = await _mm.graph_get(cl, f'{ids["page_id"]}/subscribed_apps', ids["page_token"])
                for app_row in (subs.get("data") or []):
                    out["page_subscribed_fields"].extend(app_row.get("subscribed_fields") or [])
        except _mm.GraphError as e:
            out["error"] = str(e)
    return out


@api.post("/marketing/meta/subscribe-page")
async def marketing_subscribe_page(user=Depends(require_roles("admin", "manager"))):
    """Ask Meta to send this Page's comments, mentions and Lead Ads to the ERP's webhook. The app's
    callback URL for the Page product must already be set in the Meta app dashboard."""
    env = await _meta_env()
    if not _meta_connected(env):
        raise HTTPException(400, "Meta is not connected yet. An admin can connect it in Settings, Facebook and Instagram.")
    try:
        async with httpx.AsyncClient(timeout=20) as cl:
            ids = await _mm.resolve_ids(cl, env)
            await _mm.graph_post(cl, f'{ids["page_id"]}/subscribed_apps', ids["page_token"],
                                 subscribed_fields=",".join(_mm.PAGE_WEBHOOK_FIELDS))
    except _mm.GraphError as e:
        raise HTTPException(400, f"Meta refused: {e}")
    await write_audit(user["name"], "meta_page_subscribe", "settings", ids["page_id"],
                      {"fields": _mm.PAGE_WEBHOOK_FIELDS})
    return {"ok": True, "page_id": ids["page_id"], "fields": _mm.PAGE_WEBHOOK_FIELDS}

# ---------------- P1: Document Revisions (ISO 9001 etc.) ----------------
@api.post("/documents/{did}/revisions")
async def add_revision(did: str, payload: DocRevIn, user=Depends(require_roles("admin", "manager", "trial"))):
    doc = await db.documents.find_one({"id": did}, {"_id": 0})
    if not doc:
        raise HTTPException(404, "Document not found")
    revs = doc.get("revisions", [])
    if not revs:
        revs.append({
            "rev_no": 0,
            "file_base64": doc.get("file_base64", ""),
            "notes": "Initial version",
            "by": doc.get("uploaded_by", ""),
            "created_at": doc.get("created_at", now_iso()),
        })
    new_rev_no = max([r.get("rev_no", 0) for r in revs]) + 1
    new_file = await _drive_offload(payload.file_base64, f"{doc.get('name','document')}-rev{new_rev_no}", _doc_mime(doc.get("name")), "Documents")
    revs.append({
        "rev_no": new_rev_no,
        "file_base64": new_file,
        "notes": payload.notes or "",
        "by": user["name"],
        "created_at": now_iso(),
    })
    await db.documents.update_one(
        {"id": did},
        {"$set": {"revisions": revs, "file_base64": new_file, "current_revision": new_rev_no}},
    )
    return {"ok": True, "current_revision": new_rev_no}

@api.get("/documents/{did}/revisions")
async def get_revisions(did: str, user=Depends(get_current_user)):
    doc = await db.documents.find_one({"id": did}, {"_id": 0})
    if not doc:
        raise HTTPException(404, "Document not found")
    return {"current_revision": doc.get("current_revision", 0), "revisions": doc.get("revisions", [])}



# ---------------- Customer Portal (public) ----------------
@api.get("/portal/track")
async def portal_track(request: Request, ref: str = Query(..., min_length=2)):
    """Public order tracking. No login, so treat everything here as published to the internet.

    Two things matter: the work order is found by a code a customer could guess, and whatever is
    returned is readable by anyone who guesses it. The work_order was already field-limited, but
    job_cards and qc_reports were returned as WHOLE documents — operator names, machine numbers,
    internal notes, every measured QC value. Those are now whitelisted down to what a customer
    legitimately needs to see: is my job moving, and did it pass.

    The real fix is a random per-work-order token instead of a guessable code; that changes the
    links customers already hold, so it is a separate decision. Rate limiting plus a much smaller
    payload closes most of the exposure in the meantime."""
    await enforce_rate_limit("portal_track", _client_ip(request))
    ref_u = ref.strip()
    wo = await db.work_orders.find_one({"$or": [{"code": ref_u}, {"po_ref": ref_u}]}, {"_id": 0})
    if not wo:
        raise HTTPException(404, "Reference not found")
    jcs = await db.job_cards.find({"work_order_id": wo["id"]}, {"_id": 0}).to_list(200)
    qcs = await db.qc_reports.find({"work_order_id": wo["id"]}, {"_id": 0, "photos": 0}).to_list(200)
    # Progress, not internals: no operator, no machine, no notes.
    JC_PUBLIC = ["code", "operation", "qty_planned", "qty_done", "status", "started_at", "finished_at"]
    # Pass/fail and when, not the measurements or who inspected.
    QC_PUBLIC = ["code", "inspection_date", "parameter", "result"]
    return {
        # customer_name, po_ref and priority removed: this endpoint needs no login, so
        # anyone who guesses a code would learn who the customer is and their PO number.
        "work_order": {k: wo.get(k) for k in ["code", "product", "qty", "status", "progress", "start_date", "due_date", "created_at"]},
        "job_cards": [{k: j.get(k) for k in JC_PUBLIC} for j in jcs],
        "qc_reports": [{k: q.get(k) for k in QC_PUBLIC} for q in qcs],
    }

# ---------------- Health ----------------
@api.get("/")
async def root():
    return {"ok": True, "service": "precision-erp"}


# ================ P2: Settings, Twilio WhatsApp, Resend, Indiamart, TradeIndia, GSTR, 2FA, Audit ================

async def get_setting(key: str) -> Dict[str, Any]:
    doc = await db.settings.find_one({"_id": key}, {"_id": 0})
    return doc or {}

async def set_setting(key: str, data: Dict[str, Any]):
    await db.settings.replace_one({"_id": key}, {"_id": key, **data}, upsert=True)

# ---------------------------------------------------------------------------
# Public marketing site config — makes the Landing page (pre-login homepage)
# config-driven instead of hardcoded, so the SAME codebase can be redeployed
# for a future client by editing this settings doc (company name/tagline/
# features/modules/branding), and Denplex can turn the "Free Trial / sandbox"
# sales pitch off (trial_enabled=false) while using the ERP internally.
# PUBLIC endpoint — never put secrets (GSTIN, bank, API keys) in this doc.
# ---------------------------------------------------------------------------
DEFAULT_SITE_CONFIG: Dict[str, Any] = {
    "brand_name": "DENPLEX ERP",
    "logo_url": "/denplex-logo.png",
    "overline": "Denplex Engineering Company · Jig & Fixtures · Precision Job Work",
    "heading_prefix": "Run your workshop with",
    "heading_highlight": "±0.001 mm",
    "heading_suffix": "cut.",
    "subheading": "One operating system for your inventory, BOM, work orders, job cards, QC, quotations, GST invoices, leads, and customer portal — built for small-scale precision engineering businesses.",
    "hero_image": "https://static.prod-images.emergentagent.com/jobs/7f514505-bc8d-48ed-954b-5815c5f6170a/images/0475821f5ac9696210216b4d7b8fd14a0f3b01c44be9da7e3b33a4e81d154066.png",
    "feature_image": "https://images.unsplash.com/photo-1666634157070-6fd830fb5672?crop=entropy&cs=srgb&fm=jpg&ixid=M3w4NjA1OTN8MHwxfHNlYXJjaHwxfHxwcmVjaXNpb24lMjBjbmMlMjBtYWNoaW5pbmclMjBtZXRhbHxlbnwwfHx8fDE3NzkxMjY0NDR8MA&ixlib=rb-4.1.0&q=85",
    "hero_badge_line1": "Live · Workshop floor",
    "hero_badge_line2": "Open WO #WO-26-0042",
    "hero_badge_line3": "SS-316 Drill Jig · Qty 24 · Stage: Milling",
    "stats": [{"k": "16+", "v": "Modules"}, {"k": "ISO", "v": "9001 ready"}, {"k": "GST", "v": "CGST/SGST/IGST"}],
    "features": [
        {"icon": "Boxes", "title": "Inventory & AI bill scan", "desc": "Stock in/out, in-process tracking, adjustments. Scan a paper or digital bill and Claude reads it into your system."},
        {"icon": "Layers", "title": "Work Orders & Job Cards", "desc": "Plan production, assign machines and operators, track progress in real time."},
        {"icon": "ShieldCheck", "title": "QC reports with photos", "desc": "Capture parameters, measurements, pass/fail. Link to work orders & customers forever."},
        {"icon": "BarChart3", "title": "GST invoices & quotations", "desc": "CGST / SGST / IGST automatically. Quotations, POs, invoices in one place."},
        {"icon": "Users", "title": "CRM + WhatsApp", "desc": "Leads, repeat vs one-time customers, click-to-WhatsApp to send POs, quotes, and follow-ups."},
        {"icon": "Cog", "title": "Customer portal", "desc": "Customers track their order with a PO or reference number. Public, branded, mobile-friendly."},
    ],
    "modules": ["Inventory", "BOM", "Work Orders", "Job Cards", "Quotations", "Purchase Orders", "Invoices",
                "QC Reports", "CRM / Leads", "Suppliers", "Customers", "Documents", "Dashboard",
                "Customer Portal", "User Roles", "GST"],
    "footer_cta_heading": "Ready to run a tighter shop?",
    "footer_copyright": "© 2026 Denplex Engineering Company",
    "footer_version": "Denplex ERP v0.3 · Built for MSMEs",
    # --- Trial/sales pitch toggle: OFF by default while Denplex is the only user of its own ERP.
    # Flip to true (via PUT /settings/marketing-site, admin only) when onboarding an external client.
    "trial_enabled": False,
    "footer_cta_sub": "Start a 30-day free trial — no card needed. We verify and email you in 24 hours.",
    "sandbox_note": "",   # e.g. "Or try the sandbox: admin@erp.com · Admin@123" — leave blank in production
}

@api.get("/public/site-config")
async def get_public_site_config():
    """Unauthenticated — powers the pre-login marketing Landing page. Never returns secrets."""
    s = await get_setting("marketing_site")
    return {**DEFAULT_SITE_CONFIG, **s}

@api.put("/settings/marketing-site")
async def update_marketing_site(body: dict, user=Depends(require_roles("admin"))):
    clean = {k: v for k, v in (body or {}).items() if k in DEFAULT_SITE_CONFIG}
    await set_setting("marketing_site", clean)
    return {**DEFAULT_SITE_CONFIG, **clean}

class IntegrationSettingsIn(BaseModel):
    twilio_account_sid: Optional[str] = ""
    twilio_auth_token: Optional[str] = ""
    twilio_whatsapp_from: Optional[str] = ""
    # indiamart_crm_key used to live here in plain text; it now lives encrypted in Settings,
    # IndiaMART & TradeIndia (db.settings "marketplace_leads"), moved there at startup.
    tradeindia_webhook_secret: Optional[str] = ""
    company_name: Optional[str] = "Denplex Engineering Company"
    company_gstin: Optional[str] = ""
    company_state: Optional[str] = ""
    company_address: Optional[str] = ""
    # Multi-unit support: list of {name, address} dicts. Renders one block per unit
    # in the PDF header. If empty, falls back to company_address.
    company_units: Optional[List[Dict[str, str]]] = []
    company_tagline: Optional[str] = "Precision Engineered Solutions"
    company_phone: Optional[str] = ""
    company_email: Optional[str] = ""
    company_udyam: Optional[str] = ""  # UDYAM / MSME registration shown on letterhead
    # Logo sizing (mm), editable in Settings > Invoice Template. Clamped to safe min/max at render
    # time in _build_doc_pdf so a bad value can never distort or blow out the header layout.
    # Denplex logo defaults preserve the source file's real 767x658 aspect ratio (was hardcoded
    # to a stretched 22x22 square before).
    denplex_logo_width_mm: Optional[float] = 22.0
    denplex_logo_height_mm: Optional[float] = 18.9
    # ISO 9001:2015 (or other) certification logo — optional, printed to the right of the
    # company address once uploaded. Stored as base64 (same pattern as signatory_image_b64).
    iso_logo_b64: Optional[str] = ""
    iso_logo_width_mm: Optional[float] = 18.0
    iso_logo_height_mm: Optional[float] = 18.0
    # PDF font choice — see _FONT_CATALOG in the PDF-generation section for the full list
    # of keys/labels. Falls back to whatever _try_register_pdf_fonts() resolved at startup
    # if the chosen font's files aren't available on this host.
    font_family: Optional[str] = "lato_light"
    # Bank / UPI block (printed on every invoice per standard tax-invoice layout)
    bank_name: Optional[str] = ""
    bank_account_no: Optional[str] = ""
    bank_ifsc: Optional[str] = ""
    bank_branch: Optional[str] = ""
    upi_id: Optional[str] = ""  # e.g. denplex@axisbank — used to auto-generate QR
    # Signatory image (base64 PNG/JPG, optional)
    signatory_image_b64: Optional[str] = ""
    signatory_label: Optional[str] = "Authorised Signatory"
    # Terms & default sale description
    invoice_terms: Optional[str] = ("*Subject to Ahmedabad jurisdiction only\n"
                                    "1) The bill must be paid within due date otherwise interest @18% will be charged extra\n"
                                    "2) Goods once sold will not be taken back.\n"
                                    "3) Our responsibility ceases on delivery the goods to the carries.\n"
                                    "4) Payment requested by CASH/CHEQUE/Bank Transfer only\n"
                                    "5) If any rejection or rework occurs please notify withing 10 days of material receipt after that it won't be accepted.")
    invoice_description: Optional[str] = ""
    # System email sender — used ONLY for transactional/system mail (password-reset links),
    # kept separate from personal mailboxes connected under Settings > Email Accounts so
    # resets keep working even if an individual's connected inbox is removed/disconnected.
    system_smtp_email: Optional[str] = ""
    system_smtp_app_password: Optional[str] = ""  # write-only: never echoed back by GET
    system_smtp_host: Optional[str] = ""           # blank = autodetect from email domain
    system_smtp_port: Optional[int] = 0             # blank/0 = autodetect from email domain
    system_smtp_label: Optional[str] = "Denplex ERP"

@api.get("/settings/integrations")
async def get_integrations(user=Depends(require_roles("admin"))):
    s = await get_setting("integrations")
    out = dict(s)
    # Never return the real secret; expose only whether one is on file so the Settings UI can
    # show "configured" and leave the field blank (blank on save = keep existing password).
    out["system_smtp_configured"] = bool(out.get("system_smtp_app_password_encrypted"))
    out["system_smtp_app_password"] = ""
    out.pop("system_smtp_app_password_encrypted", None)
    out.pop("indiamart_crm_key", None)
    return out

@api.put("/settings/integrations")
async def update_integrations(payload: IntegrationSettingsIn, user=Depends(require_roles("admin"))):
    data = payload.model_dump()
    raw_pw = (data.pop("system_smtp_app_password", "") or "").strip()
    if raw_pw:
        data["system_smtp_app_password_encrypted"] = _enc(raw_pw)
    else:
        # Blank field on save means "keep whatever's already configured" — don't wipe it out.
        existing = await get_setting("integrations")
        data["system_smtp_app_password_encrypted"] = existing.get("system_smtp_app_password_encrypted", "")
    await set_setting("integrations", data)
    out = dict(data)
    out["system_smtp_configured"] = bool(out.get("system_smtp_app_password_encrypted"))
    out["system_smtp_app_password"] = ""
    out.pop("system_smtp_app_password_encrypted", None)
    return out

# ---------- Invoice Template (per-section visibility toggles) ----------
class InvoiceTemplateIn(BaseModel):
    """Per-section visibility flags for the printed PDF."""
    show_company_logo: bool = True
    show_company_address: bool = True
    show_company_gstin: bool = True
    show_company_email: bool = True
    show_company_phone: bool = True
    show_company_udyam: bool = True
    show_iso_logo: bool = True               # Print ISO/certification logo next to address (if uploaded)
    show_ship_to: bool = True
    show_bill_from: bool = False             # Off by default; auto-on when invoice has explicit bill_from
    show_ship_from: bool = False             # Off by default; auto-on when invoice has explicit ship_from
    show_due_date: bool = True
    show_place_of_supply: bool = True
    show_hsn_column: bool = True
    show_item_code_column: bool = True       # Item Code column
    show_po_meta: bool = True                # PO Date / PO No / Purchaser Name in meta box
    show_discount_column: bool = True
    show_tax_summary: bool = True            # HSN-wise CGST/SGST/IGST breakup
    show_totals_sidebar: bool = True         # Sub Total / Discount / Tax / TCS / Total
    show_amount_in_words: bool = True
    show_payment_mode: bool = True
    show_description: bool = True
    show_terms: bool = True
    show_bank_details: bool = True
    show_upi_qr: bool = True
    show_signatory_image: bool = True
    show_bank_on_new_page: bool = True       # Move bank details + signature to a new page
    show_unit_column: bool = True            # Unit column in items table (Mtr/Nos/Kg)
    show_inline_gst_column: bool = False     # Off by default — GST shown only in Tax Summary
    show_split_tax_in_sidebar: bool = False  # Off = single "Tax (X%)" line; on = CGST + SGST split
    print_original_duplicate: bool = True
    paper_size: Literal["A4", "A5"] = "A4"
    orientation: Literal["portrait", "landscape"] = "portrait"
    amount_in_words_locale: Literal["en_IN", "en"] = "en_IN"
    # Style preset: "standard" = full tax-invoice layout, "compact" = single-page minimal,
    # "modern" = clean serif with accent lines and more whitespace.
    template_style: Literal["standard", "compact", "modern"] = "standard"

    # ---- Template Editor (Settings > Invoice Template > Template Editor) ----
    # Colors: hex strings (e.g. "#1A1A1A"); empty/invalid silently falls back to the built-in
    # default in _build_doc_pdf, so a bad value here can never break the PDF.
    color_heading: Optional[str] = ""   # "Tax Invoice" title, company name — default near-black
    color_body: Optional[str] = ""      # table/body text — default slate
    color_accent: Optional[str] = ""    # Grand Total highlight, title underline, borders — default brand red
    # Table/block widths (mm). 0/missing = use the built-in default; all are clamped in
    # _build_doc_pdf so a bad value can distort but never overflow the page.
    item_col_name_mm: float = 0         # Item table "Item name" column
    item_col_amount_mm: float = 0       # Item table "Amount" column
    billto_split_mm: float = 0          # Bill To box width; Invoice Details gets the remainder (190mm total)
    totals_split_mm: float = 0          # Totals sidebar width; Tax Summary gets the remainder (190mm total)

@api.get("/settings/invoice-template")
async def get_invoice_template(doc_type: Optional[str] = None, user=Depends(get_current_user)):
    """Return template settings. If `doc_type` is supplied, returns the merged
    {default + doc_type override} flags. Otherwise returns the full map keyed by doc_type."""
    s = await get_setting("invoice_template") or {}
    defaults = InvoiceTemplateIn().model_dump()
    base = {**defaults, **(s.get("default") or {})}
    if doc_type:
        override = (s.get(doc_type) or {})
        return {**base, **override}
    # Return full map for the UI
    KNOWN = ["default", "invoice", "quotation", "purchase_order", "sale_order",
            "delivery_challan", "job_work_out", "credit_note", "vendor_bill"]
    out: Dict[str, Any] = {}
    for k in KNOWN:
        out[k] = {**base, **((s.get(k) or {}))}
    return out

@api.put("/settings/invoice-template")
async def update_invoice_template(payload: Dict[str, Any], user=Depends(require_roles("admin"))):
    """Accepts either a flat `InvoiceTemplateIn` (treated as `default`) or a map
    {doc_type: {flags...}}. Storing only the overrides keeps each doc_type small."""
    # Validate by passing through model where possible
    allowed = set(InvoiceTemplateIn().model_dump().keys())
    s = await get_setting("invoice_template") or {}
    if any(k in payload for k in allowed):
        # Flat payload → save as `default`
        clean = {k: v for k, v in payload.items() if k in allowed}
        s["default"] = clean
    else:
        # Map payload → merge each doc_type.
        #
        # Overrides are stored SPARSELY: only keys that actually differ from the resolved default
        # are kept. GET hands the UI every doc type already merged with the default, and the UI
        # PUTs all of them back, so storing them verbatim wrote a full frozen copy of the default
        # into all nine doc types on the first save. From then on "Default (all docs)" changed
        # nothing — every type had its own copy that won. Diffing here keeps inheritance alive.
        incoming_default = payload.get("default")
        if isinstance(incoming_default, dict):
            s["default"] = {k: v for k, v in incoming_default.items() if k in allowed}
        base = {**InvoiceTemplateIn().model_dump(), **(s.get("default") or {})}
        for dt, flags in payload.items():
            if dt == "default" or not isinstance(flags, dict):
                continue
            s[dt] = {k: v for k, v in flags.items() if k in allowed and v != base.get(k)}
    await set_setting("invoice_template", s)
    return s

# ---------- Audit log ----------
def get_client_ip(request: Optional[Request]) -> str:
    if not request:
        return ""
    fwd = request.headers.get("x-forwarded-for", "")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else ""

async def write_audit(user_name: str, action: str, entity: str, entity_id: Optional[str] = None, details: Optional[Dict] = None, request: Optional[Request] = None):
    try:
        ip = get_client_ip(request)
        ua = (request.headers.get("user-agent", "") if request else "")[:300]
        await db.audit_logs.insert_one({
            "id": new_id(),
            "user": user_name,
            "action": action,
            "entity": entity,
            "entity_id": entity_id or "",
            "details": details or {},
            "ip": ip,
            "user_agent": ua,
            "created_at": now_iso(),
        })
    except Exception as e:
        logger.exception("audit failed: %s", e)

@api.get("/audit-logs")
async def list_audit(limit: int = 200, user=Depends(require_roles("admin"))):
    rows = await db.audit_logs.find({}, {"_id": 0}).sort("created_at", -1).to_list(min(limit, 1000))
    return rows

# ---------- Twilio WhatsApp ----------
def _format_in_whatsapp(raw: str) -> str:
    raw = (raw or "").strip()
    if not raw:
        raise ValueError("Empty phone number")
    if raw.lower().startswith("whatsapp:"):
        return raw
    return f"whatsapp:{_normalize_phone(raw)}"

class WhatsAppSendIn(BaseModel):
    to_phone: str
    body: str
    media_url: Optional[str] = ""

@api.post("/whatsapp/send")
async def whatsapp_send(payload: WhatsAppSendIn, user=Depends(require_roles("admin", "manager", "sales", "accountant", "trial"))):
    cfg = await get_setting("integrations")
    sid = cfg.get("twilio_account_sid"); tok = cfg.get("twilio_auth_token"); frm = cfg.get("twilio_whatsapp_from")
    if not (sid and tok and frm):
        raise HTTPException(400, "Twilio not configured. Set credentials in Settings → Integrations.")
    try:
        to = _format_in_whatsapp(payload.to_phone)
    except ValueError as e:
        raise HTTPException(422, str(e))
    def _send():
        client = TwilioClient(sid, tok)
        kwargs = {"body": payload.body, "from_": frm, "to": to}
        if payload.media_url:
            kwargs["media_url"] = [payload.media_url]
        return client.messages.create(**kwargs)
    try:
        msg = await asyncio.to_thread(_send)
    except TwilioRestException as e:
        raise HTTPException(502, f"Twilio: {e.msg}")
    await write_audit(user["name"], "whatsapp_send", "message", msg.sid, {"to": to})
    return {"sid": msg.sid, "status": msg.status}

# ---------- Resend deprecated — using Gmail / Outlook OAuth instead ----------

# ---------- PDF builders (Denplex Red/Black branding) ----------
def _money(n) -> str:
    try:
        return f"Rs. {float(n):,.2f}"
    except Exception:
        return f"Rs. {n}"

def _amount_in_words(n: float, locale: str = "en_IN") -> str:
    try:
        from num2words import num2words
        rupees = int(n)
        paise = round((float(n) - rupees) * 100)
        words_r = num2words(rupees, lang="en_IN" if locale == "en_IN" else "en").title()
        out = f"{words_r} Rupees"
        if paise:
            out += f" and {num2words(paise, lang='en').title()} Paise"
        return out + " only"
    except Exception:
        return ""

def _upi_qr_png(upi_id: str, payee_name: str, amount: float = 0.0, note: str = "") -> Optional[bytes]:
    """Generate UPI QR (BHIM/PhonePe/GPay scannable) as PNG bytes."""
    if not upi_id:
        return None
    try:
        import qrcode
        from urllib.parse import urlencode, quote
        params = {"pa": upi_id, "pn": payee_name or "Denplex", "cu": "INR"}
        if amount and amount > 0:
            params["am"] = f"{amount:.2f}"
        if note:
            params["tn"] = note[:50]
        # Use quote_via to keep & encoded correctly
        upi_url = "upi://pay?" + urlencode(params, quote_via=quote)
        qr = qrcode.QRCode(box_size=3, border=1)
        qr.add_data(upi_url); qr.make(fit=True)
        img = qr.make_image(fill_color="#0A0A0A", back_color="#FFFFFF")
        out = io.BytesIO(); img.save(out, format="PNG")
        return out.getvalue()
    except Exception:
        return None


# ---------------- QR codes (scan to open WO / Part / Inventory) ----------------
QR_BASE_URL = os.environ.get("FRONTEND_URL", "https://erp.denplex.co").rstrip("/")
# entity -> (collection name, code field, title field)
_QR_ENTITIES = {
    "work-order": ("work_orders", "code", "product"),
    "part":       ("parts", "part_number", "name"),
    "inventory":  ("items", "sku", "name"),
}

def _entity_qr_png(data: str) -> bytes:
    import qrcode
    qr = qrcode.QRCode(box_size=8, border=2,
                       error_correction=qrcode.constants.ERROR_CORRECT_M)
    qr.add_data(data); qr.make(fit=True)
    img = qr.make_image(fill_color="#0A0A0A", back_color="#FFFFFF")
    out = io.BytesIO(); img.save(out, format="PNG"); return out.getvalue()

def _qr_spec(entity: str):
    spec = _QR_ENTITIES.get(entity)
    if not spec:
        raise HTTPException(404, "Unknown QR entity")
    return spec

@api.get("/qr/{entity}/{eid}.png")
async def entity_qr_png(entity: str, eid: str, user=Depends(get_current_user)):
    _qr_spec(entity)
    url = f"{QR_BASE_URL}/app/scan/{entity}/{eid}"
    return Response(content=_entity_qr_png(url), media_type="image/png",
                    headers={"Cache-Control": "public, max-age=86400"})

@api.get("/scan/{entity}/{eid}")
async def scan_resolve(entity: str, eid: str, user=Depends(get_current_user)):
    cname, code_field, title_field = _qr_spec(entity)
    coll = db[cname]
    doc = await coll.find_one({"id": eid}, {"_id": 0})
    if not doc:
        raise HTTPException(404, "Record not found for this QR code")
    out = {
        "entity": entity,
        "id": eid,
        "code": doc.get(code_field) or doc.get("code") or eid,
        "title": doc.get(title_field) or "",
        "record": doc,
    }
    if entity == "work-order":
        ops = await db.wo_operations.find(
            {"work_order_id": eid}, {"_id": 0}).to_list(200)
        ops.sort(key=lambda o: (o.get("seq", 0), o.get("created_at", "")))
        light = []
        for o in ops:
            pc = len(o.get("photos") or [])
            o2 = {k: v for k, v in o.items() if k != "photos"}
            o2["photo_count"] = pc
            light.append(o2)
        out["operations"] = light
    return out


# ---------------- Planning & Scheduling ----------------
@api.get("/planning/overview")
async def planning_overview(user=Depends(get_current_user)):
    """Machine loading (from open operation minutes) + due-date schedule buckets."""
    from datetime import date as _date, timedelta as _td
    today = _date.today()

    # Machine load: sum planned minutes of non-done operations, grouped by machine
    pipeline = [
        {"$match": {"status": {"$in": ["pending", "running", "hold"]}}},
        {"$group": {
            "_id": {"$ifNull": ["$machine", ""]},
            "ops": {"$sum": 1},
            "minutes": {"$sum": {"$ifNull": ["$planned_minutes", 0]}},
            "running": {"$sum": {"$cond": [{"$eq": ["$status", "running"]}, 1, 0]}},
        }},
    ]
    rows = await db.wo_operations.aggregate(pipeline).to_list(300)
    machine_load = [{
        "machine": (r["_id"] or "Unassigned"),
        "ops": r["ops"],
        "minutes": round(r.get("minutes", 0) or 0, 1),
        "hours": round((r.get("minutes", 0) or 0) / 60.0, 1),
        "running": r.get("running", 0),
    } for r in rows]
    machine_load.sort(key=lambda x: x["minutes"], reverse=True)

    # Known machines with zero load still listed (so planners see idle capacity)
    loaded_names = {m["machine"] for m in machine_load}
    masters = await db.machines.find({"is_active": {"$ne": False}},
                                     {"_id": 0, "name": 1, "group": 1, "status": 1}).to_list(500)
    for m in masters:
        nm = m.get("name") or ""
        if nm and nm not in loaded_names:
            machine_load.append({"machine": nm, "ops": 0, "minutes": 0, "hours": 0, "running": 0})

    # Due-date buckets for active work orders
    wos = await db.work_orders.find(
        {"status": {"$nin": ["completed", "cancelled"]}},
        {"_id": 0, "code": 1, "product": 1, "part_number": 1, "customer_name": 1,
         "due_date": 1, "status": 1, "priority": 1, "id": 1, "qty": 1},
    ).to_list(3000)

    def which(d):
        if not d:
            return "no_date"
        try:
            dd = _date.fromisoformat(str(d)[:10])
        except Exception:
            return "no_date"
        if dd < today:
            return "overdue"
        if dd == today:
            return "today"
        if dd <= today + _td(days=7):
            return "this_week"
        return "later"

    buckets = {"overdue": [], "today": [], "this_week": [], "later": [], "no_date": []}
    for w in wos:
        buckets[which(w.get("due_date"))].append(w)
    for k in buckets:
        buckets[k].sort(key=lambda w: (str(w.get("due_date") or "9999"),
                                       {"high": 0, "medium": 1, "low": 2}.get(w.get("priority"), 1)))

    return {
        "today": today.isoformat(),
        "machine_load": machine_load,
        "buckets": {k: {"count": len(v), "items": v[:60]} for k, v in buckets.items()},
        "active_wo": len(wos),
    }


# ---------------- Costing & Profitability ----------------
COSTING_DEFAULT_MACHINE_RATE = float(os.environ.get("COSTING_MACHINE_RATE", "400"))
COSTING_DEFAULT_LABOUR_RATE = float(os.environ.get("COSTING_LABOUR_RATE", "120"))

async def _costing_rates():
    doc = await db.settings.find_one({"_id": "costing"}, {"_id": 0}) or {}
    mr = float(doc.get("default_machine_rate") or 0) or COSTING_DEFAULT_MACHINE_RATE
    lr = float(doc.get("default_labour_rate") or 0) or COSTING_DEFAULT_LABOUR_RATE
    return mr, lr

class CostingRatesIn(BaseModel):
    default_machine_rate: float = 400
    default_labour_rate: float = 120

@api.put("/costing/rates")
async def set_costing_rates(body: CostingRatesIn, user=Depends(require_roles("admin", "manager"))):
    await db.settings.replace_one({"_id": "costing"},
        {"_id": "costing", "default_machine_rate": body.default_machine_rate,
         "default_labour_rate": body.default_labour_rate}, upsert=True)
    return {"ok": True}

@api.get("/costing/overview")
async def costing_overview(user=Depends(get_current_user)):
    """Job costing per WO + machine/operator/customer profitability, from operation minutes x rates."""
    mrate_default, lrate_default = await _costing_rates()

    machines = await db.machines.find({}, {"_id": 0, "name": 1, "hourly_rate": 1}).to_list(500)
    mrate = {m["name"]: (float(m.get("hourly_rate") or 0) or mrate_default) for m in machines if m.get("name")}
    emps = await db.employees.find({}, {"_id": 0, "name": 1, "monthly_salary": 1}).to_list(2000)
    erate = {}
    for e in emps:
        nm = (e.get("name") or "").strip().lower()
        if nm:
            erate[nm] = (float(e.get("monthly_salary") or 0) / 208.0) if e.get("monthly_salary") else lrate_default
    items = await db.items.find({}, {"_id": 0, "name": 1, "unit_cost": 1}).to_list(8000)
    icost = {(i.get("name") or "").strip().lower(): float(i.get("unit_cost") or 0) for i in items}

    def op_minutes(o):
        a = float(o.get("actual_minutes") or 0)
        return a if a > 0 else float(o.get("planned_minutes") or 0)
    def mrate_for(name):
        return mrate.get(name, mrate_default) if name else mrate_default
    def lrate_for(name):
        return erate.get((name or "").strip().lower(), lrate_default) if name else lrate_default

    ops = await db.wo_operations.find({}, {"_id": 0}).to_list(30000)
    per_machine = {}; per_operator = {}; by_wo = {}
    for o in ops:
        mins = op_minutes(o)
        mc = mins * mrate_for(o.get("machine")) / 60.0
        lc = mins * lrate_for(o.get("operator")) / 60.0
        mn = o.get("machine") or "Unassigned"
        pm = per_machine.setdefault(mn, {"machine": mn, "minutes": 0, "cost": 0, "ops": 0})
        pm["minutes"] += mins; pm["cost"] += mc; pm["ops"] += 1
        on = o.get("operator") or "Unassigned"
        po = per_operator.setdefault(on, {"operator": on, "minutes": 0, "ops": 0, "done": 0})
        po["minutes"] += mins; po["ops"] += 1; po["done"] += 1 if o.get("status") == "done" else 0
        w = by_wo.setdefault(o.get("work_order_id"), {"machining": 0, "labour": 0, "minutes": 0, "ops": 0})
        w["machining"] += mc; w["labour"] += lc; w["minutes"] += mins; w["ops"] += 1

    movs = await db.material_state_movements.find({"ref_type": "WO"}, {"_id": 0, "ref_id": 1, "item_name": 1, "qty": 1}).to_list(30000)
    wo_material = {}
    for mv in movs:
        c = icost.get((mv.get("item_name") or "").strip().lower(), 0) * float(mv.get("qty") or 0)
        rid = mv.get("ref_id")
        wo_material[rid] = wo_material.get(rid, 0) + c

    wos = await db.work_orders.find({}, {"_id": 0, "id": 1, "code": 1, "product": 1, "customer_name": 1, "qty": 1, "status": 1}).to_list(5000)
    per_wo = []
    for w in wos:
        c = by_wo.get(w["id"], {"machining": 0, "labour": 0, "minutes": 0, "ops": 0})
        mat = wo_material.get(w["id"], 0)
        total = c["machining"] + c["labour"] + mat
        qty = float(w.get("qty") or 0)
        per_wo.append({"id": w["id"], "code": w.get("code"), "product": w.get("product"),
            "customer": w.get("customer_name"), "qty": w.get("qty"), "status": w.get("status"),
            "machining_cost": round(c["machining"], 1), "labour_cost": round(c["labour"], 1),
            "material_cost": round(mat, 1), "total_cost": round(total, 1),
            "cost_per_pc": round(total / qty, 2) if qty else 0, "ops": c["ops"]})
    per_wo.sort(key=lambda x: x["total_cost"], reverse=True)

    for d in per_machine.values():
        d["hours"] = round(d["minutes"] / 60, 1); d["cost"] = round(d["cost"], 0)
    for d in per_operator.values():
        d["hours"] = round(d["minutes"] / 60, 1)
    pm = sorted(per_machine.values(), key=lambda x: x["cost"], reverse=True)
    po = sorted(per_operator.values(), key=lambda x: x["minutes"], reverse=True)

    invs = await db.invoices.find({}, {"_id": 0, "customer_name": 1, "total": 1}).to_list(15000)
    rev = {}
    for iv in invs:
        nm = iv.get("customer_name") or "—"; rev[nm] = rev.get(nm, 0) + float(iv.get("total") or 0)
    wcost = {}
    for w in per_wo:
        nm = w.get("customer") or "—"; wcost[nm] = wcost.get(nm, 0) + w["total_cost"]
    per_customer = []
    for nm in set(list(rev.keys()) + list(wcost.keys())):
        r = round(rev.get(nm, 0), 0); c = round(wcost.get(nm, 0), 0)
        per_customer.append({"customer": nm, "revenue": r, "work_cost": c, "margin": round(r - c, 0)})
    per_customer.sort(key=lambda x: x["revenue"], reverse=True)

    return {
        "rates": {"machine": mrate_default, "labour": lrate_default},
        "totals": {"wip_cost": round(sum(w["total_cost"] for w in per_wo), 0), "wo_count": len(per_wo)},
        "per_wo": per_wo[:100], "per_machine": pm, "per_operator": po, "per_customer": per_customer[:50],
    }


# ---------------- Google Drive (OAuth: file store + data backup) ----------------
GOOGLE_OAUTH_CLIENT_ID = os.environ.get("GOOGLE_OAUTH_CLIENT_ID", "")
GOOGLE_OAUTH_CLIENT_SECRET = os.environ.get("GOOGLE_OAUTH_CLIENT_SECRET", "")
GOOGLE_OAUTH_REDIRECT_URI = os.environ.get(
    "GOOGLE_OAUTH_REDIRECT_URI",
    "https://denplex-erp-production.up.railway.app/api/google/oauth/callback")
# drive.file alone only ever grants access to files THIS app created, so it cannot read
# the pre-existing "Quotation 26-27" folders that the quotation sync imports. drive.readonly
# is added for that. Both are requested: readonly cannot write, so dropping drive.file would
# break the Drive backup and upload paths above.
# Widening the scope invalidates nothing stored, but an existing refresh_token keeps the
# scopes it was granted with — so Drive must be re-connected once for the sync to work.
# _gdrive_has_scope() below turns that into a clear instruction instead of a bare 403.
GOOGLE_DRIVE_READONLY_SCOPE = "https://www.googleapis.com/auth/drive.readonly"
GOOGLE_DRIVE_SCOPE = ("https://www.googleapis.com/auth/drive.file "
                      + GOOGLE_DRIVE_READONLY_SCOPE + " "
                      "https://www.googleapis.com/auth/userinfo.email")
_GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"

async def _gdrive_cfg():
    return await db.settings.find_one({"_id": "google_drive"}, {"_id": 0}) or {}

async def _gdrive_access_token():
    cfg = await _gdrive_cfg()
    rt = cfg.get("refresh_token")
    if not rt:
        raise HTTPException(400, "Google Drive is not connected.")
    if not (GOOGLE_OAUTH_CLIENT_ID and GOOGLE_OAUTH_CLIENT_SECRET):
        raise HTTPException(503, "Google OAuth not configured (missing client id/secret).")
    async with httpx.AsyncClient(timeout=30) as cx:
        r = await cx.post(_GOOGLE_TOKEN_URL, data={
            "client_id": GOOGLE_OAUTH_CLIENT_ID, "client_secret": GOOGLE_OAUTH_CLIENT_SECRET,
            "refresh_token": rt, "grant_type": "refresh_token"})
    if r.status_code >= 400:
        raise HTTPException(502, f"Google token refresh failed: {r.text[:200]}")
    return r.json().get("access_token")

async def _drive_ensure_folder(name, parent=None):
    token = await _gdrive_access_token()
    q = f"name='{name}' and mimeType='application/vnd.google-apps.folder' and trashed=false"
    if parent:
        q += f" and '{parent}' in parents"
    async with httpx.AsyncClient(timeout=30) as cx:
        r = await cx.get("https://www.googleapis.com/drive/v3/files",
            params={"q": q, "fields": "files(id,name)", "spaces": "drive"},
            headers={"Authorization": f"Bearer {token}"})
        files = r.json().get("files", []) if r.status_code < 400 else []
        if files:
            return files[0]["id"]
        meta = {"name": name, "mimeType": "application/vnd.google-apps.folder"}
        if parent:
            meta["parents"] = [parent]
        c = await cx.post("https://www.googleapis.com/drive/v3/files",
            json=meta, headers={"Authorization": f"Bearer {token}"})
        if c.status_code >= 400:
            raise HTTPException(502, f"Drive folder create failed: {c.text[:200]}")
        return c.json()["id"]

async def _drive_upload(name, mime, data: bytes, parent=None):
    import json as _json
    token = await _gdrive_access_token()
    meta = {"name": name}
    if parent:
        meta["parents"] = [parent]
    boundary = "denplexerpboundary"
    body = (f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n"
            f"{_json.dumps(meta)}\r\n--{boundary}\r\nContent-Type: {mime}\r\n\r\n").encode() + data + f"\r\n--{boundary}--".encode()
    async with httpx.AsyncClient(timeout=180) as cx:
        r = await cx.post("https://www.googleapis.com/upload/drive/v3/files",
            params={"uploadType": "multipart", "fields": "id,name,webViewLink"},
            content=body, headers={"Authorization": f"Bearer {token}",
                "Content-Type": f"multipart/related; boundary={boundary}"})
    if r.status_code >= 400:
        raise HTTPException(502, f"Drive upload failed: {r.text[:200]}")
    return r.json()

@api.get("/google/status")
async def google_status(user=Depends(get_current_user)):
    cfg = await _gdrive_cfg()
    return {"connected": bool(cfg.get("refresh_token")), "email": cfg.get("email", ""),
            "configured": bool(GOOGLE_OAUTH_CLIENT_ID and GOOGLE_OAUTH_CLIENT_SECRET),
            "last_backup": cfg.get("last_backup", ""), "auto_backup": cfg.get("auto_backup", True)}

@api.get("/google/oauth/start")
async def google_oauth_start(user=Depends(get_current_user)):
    if not GOOGLE_OAUTH_CLIENT_ID:
        raise HTTPException(503, "Google OAuth not configured. Set GOOGLE_OAUTH_CLIENT_ID / SECRET in the backend.")
    from urllib.parse import urlencode
    state = secrets.token_urlsafe(16)
    await db.settings.update_one({"_id": "google_drive"}, {"$set": {"oauth_state": state}}, upsert=True)
    params = {"client_id": GOOGLE_OAUTH_CLIENT_ID, "redirect_uri": GOOGLE_OAUTH_REDIRECT_URI,
              "response_type": "code", "scope": GOOGLE_DRIVE_SCOPE,
              "access_type": "offline", "prompt": "consent", "state": state}
    return {"auth_url": "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(params)}

@api.get("/google/oauth/callback")
async def google_oauth_callback(code: str = "", state: str = "", error: str = ""):
    from fastapi.responses import RedirectResponse
    front = QR_BASE_URL
    if error or not code:
        return RedirectResponse(f"{front}/app/settings?gdrive=error")
    cfg = await _gdrive_cfg()
    if state and cfg.get("oauth_state") and state != cfg.get("oauth_state"):
        return RedirectResponse(f"{front}/app/settings?gdrive=error")
    async with httpx.AsyncClient(timeout=30) as cx:
        r = await cx.post(_GOOGLE_TOKEN_URL, data={
            "client_id": GOOGLE_OAUTH_CLIENT_ID, "client_secret": GOOGLE_OAUTH_CLIENT_SECRET,
            "code": code, "redirect_uri": GOOGLE_OAUTH_REDIRECT_URI, "grant_type": "authorization_code"})
    if r.status_code >= 400:
        return RedirectResponse(f"{front}/app/settings?gdrive=error")
    tok = r.json(); rt = tok.get("refresh_token"); email = ""
    try:
        async with httpx.AsyncClient(timeout=20) as cx:
            ui = await cx.get("https://www.googleapis.com/oauth2/v2/userinfo",
                headers={"Authorization": f"Bearer {tok.get('access_token')}"})
            if ui.status_code < 400:
                email = ui.json().get("email", "")
    except Exception:
        pass
    upd = {"connected": True, "email": email}
    if rt:
        upd["refresh_token"] = rt
    # Record what Google actually granted. A token minted before drive.readonly was added
    # keeps the old, narrower scopes, and Drive then returns 404 for files the ERP did not
    # create — which reads like "folder not found" rather than "insufficient permission".
    # Storing the grant lets the sync say "reconnect Google Drive" instead.
    upd["scopes"] = (tok.get("scope") or "").split()
    upd["connected_at"] = now_iso()
    await db.settings.update_one({"_id": "google_drive"}, {"$set": upd, "$unset": {"oauth_state": ""}}, upsert=True)
    return RedirectResponse(f"{front}/app/settings?gdrive=connected")

@api.post("/google/disconnect")
async def google_disconnect(user=Depends(require_roles("admin"))):
    await db.settings.update_one({"_id": "google_drive"},
        {"$unset": {"refresh_token": "", "email": "", "connected": "", "scopes": ""}}, upsert=True)
    return {"ok": True}


# ---------------- Quotation sync from Google Drive (read-only) ----------------
# Reads the existing "Quotation <FY>" folders and turns each quotation document into a
# Quotation record. Nothing is written back to Drive and nothing in Drive is modified.
#
# Two rules this module is built around:
#
#   1. The quote number comes from INSIDE the document, never from the filename. In the
#      real folder "086-2627 Bosch Quotation.docx" carries "Qtn. No. : 083/2627" in its
#      body, and 083/2627 is already Erhardt + Leimer's number. Keying on the filename
#      would have hidden that; keying on the body surfaces it as a collision.
#   2. Only folders listed in settings are ever read. Even though the OAuth grant allows
#      reading the whole Drive, the sync has no path that reaches any other folder — the
#      folder ids come from config, never from a filename or document content.

# Single definition lives in quote_parser, which stamps it onto every record it shapes.
from quote_parser import QUOTE_SOURCE_DRIVE as _QUOTE_SOURCE_DRIVE

# Vyapar writes a settlement link in either direction; reading only one of them hid 53 real
# payments. Lives in its own tested module because the logic is three lines that quietly decide
# whether a payment exists at all. See vyapar_links.py.
from vyapar_links import pair_payment_link as _pair_payment_link


def _gdrive_scopes(cfg: Dict[str, Any]) -> List[str]:
    return list(cfg.get("scopes") or [])


def _gdrive_can_read_all(cfg: Dict[str, Any]) -> bool:
    """True when the stored grant includes drive.readonly.

    A refresh token issued before that scope was added still works, but Drive answers 404
    for any file the ERP did not create — indistinguishable from a wrong folder id. So the
    check happens up front and the message says what to do.
    """
    sc = _gdrive_scopes(cfg)
    return any(s == GOOGLE_DRIVE_READONLY_SCOPE or s.endswith("/auth/drive") for s in sc)


async def _drive_list_folder(folder_id: str) -> List[Dict[str, Any]]:
    """Every non-trashed file directly inside one folder, following pagination.

    Without the pageToken loop this silently returns only the first 100 files, which for a
    year with ~90 quotes (each a .docx plus a .pdf) would drop half the folder and look
    like a successful sync.
    """
    token = await _gdrive_access_token()
    out: List[Dict[str, Any]] = []
    page = None
    async with httpx.AsyncClient(timeout=60) as cx:
        while True:
            params = {
                "q": f"'{folder_id}' in parents and trashed=false",
                "fields": "nextPageToken, files(id,name,mimeType,modifiedTime,size,webViewLink)",
                "pageSize": 200, "spaces": "drive",
                "supportsAllDrives": "true", "includeItemsFromAllDrives": "true",
            }
            if page:
                params["pageToken"] = page
            r = await cx.get("https://www.googleapis.com/drive/v3/files", params=params,
                             headers={"Authorization": f"Bearer {token}"})
            if r.status_code == 404:
                raise HTTPException(404, f"Drive folder {folder_id} not found or not readable.")
            if r.status_code >= 400:
                raise HTTPException(502, f"Drive list failed: {r.text[:200]}")
            j = r.json()
            out.extend(j.get("files", []))
            page = j.get("nextPageToken")
            if not page:
                break
    return out


async def _drive_get_bytes(file_id: str, max_mb: int = 25) -> bytes:
    token = await _gdrive_access_token()
    async with httpx.AsyncClient(timeout=120) as cx:
        r = await cx.get(f"https://www.googleapis.com/drive/v3/files/{file_id}",
                         params={"alt": "media", "supportsAllDrives": "true"},
                         headers={"Authorization": f"Bearer {token}"})
    if r.status_code >= 400:
        raise HTTPException(502, f"Drive download failed: {r.text[:200]}")
    if len(r.content) > max_mb * 1024 * 1024:
        raise HTTPException(413, f"File {file_id} is larger than {max_mb} MB")
    return r.content


class QuoteDriveFolderIn(BaseModel):
    fy: str                      # "2627"
    folder_id: str
    label: Optional[str] = ""    # "Quotation 26-27"


class QuoteDriveConfigIn(BaseModel):
    folders: List[QuoteDriveFolderIn] = []


@api.get("/quotations/drive/config")
async def quote_drive_config(user=Depends(require_roles("admin", "manager"))):
    cfg = await get_setting("quote_drive")
    gd = await _gdrive_cfg()
    return {
        "folders": cfg.get("folders", []),
        "last_sync": cfg.get("last_sync", ""),
        "last_sync_summary": cfg.get("last_sync_summary", {}),
        "drive_connected": bool(gd.get("refresh_token")),
        "drive_email": gd.get("email", ""),
        "can_read_existing_files": _gdrive_can_read_all(gd),
        "reconnect_required": bool(gd.get("refresh_token")) and not _gdrive_can_read_all(gd),
    }


@api.put("/quotations/drive/config")
async def set_quote_drive_config(payload: QuoteDriveConfigIn,
                                 user=Depends(require_roles("admin"))):
    folders = []
    for f in payload.folders:
        fid = (f.folder_id or "").strip()
        # Accept a pasted Drive URL as well as a bare id — the folder id is what someone
        # copies out of the address bar, and it arrives wrapped in a URL more often than not.
        m = re.search(r"/folders/([A-Za-z0-9_-]{10,})", fid)
        if m:
            fid = m.group(1)
        if not fid:
            continue
        folders.append({"fy": (f.fy or "").strip(), "folder_id": fid,
                        "label": (f.label or "").strip()})
    existing = await get_setting("quote_drive")
    existing["folders"] = folders
    await set_setting("quote_drive", existing)
    return {"folders": folders}


@api.post("/quotations/drive/sync")
async def quote_drive_sync(dry_run: bool = True, force: bool = False,
                           fy: str = "", user=Depends(require_roles("admin", "manager"))):
    """Import quotations from the configured Drive folders.

    dry_run defaults to True on purpose: the first thing anyone wants from this is a
    report of what it found and what looks wrong, not 90 new records.
    """
    from quote_parser import (extract_docx, group_quote_files, parse_quote_header,
                              parse_quote_tables, quote_doc_from_parse)

    gd = await _gdrive_cfg()
    if not gd.get("refresh_token"):
        raise HTTPException(400, "Google Drive is not connected. Connect it in Settings first.")
    if not _gdrive_can_read_all(gd):
        raise HTTPException(
            400, "Google Drive needs to be reconnected: the current authorisation predates "
                 "read access to your existing files, so the quotation folders cannot be "
                 "opened. Disconnect and reconnect Google Drive in Settings, then retry.")

    cfg = await get_setting("quote_drive")
    folders = [f for f in cfg.get("folders", []) if not fy or f.get("fy") == fy]
    if not folders:
        raise HTTPException(400, "No quotation folders configured. Add a folder id first.")

    # Existing Drive-sourced quotations, keyed by quote number, so a re-sync updates rather
    # than duplicates. Quotations created inside the ERP are deliberately excluded: the sync
    # must never overwrite something a person typed.
    # Keyed on the DRIVE FILE ID, not the quote number. Quote numbers are not unique in this
    # data -- 083/2627 is on both a Bosch quotation and an Erhardt + Leimer one -- and the
    # `code` index is not unique either. Keying on the number would make the second document
    # of a collision overwrite the first and silently lose a real quotation, which is the
    # exact fault the import is supposed to expose. One Drive document = one record.
    existing: Dict[str, Dict[str, Any]] = {}
    async for q in db.quotations.find({"source": _QUOTE_SOURCE_DRIVE},
                                      {"_id": 0, "id": 1, "code": 1, "drive_modified": 1,
                                       "drive_file_id": 1}):
        if q.get("drive_file_id"):
            existing[q["drive_file_id"]] = q

    # Customer master, indexed on the same normalised key the bank reconciler uses, so
    # "Bosch Home Comfort Solution Ltd." finds the record however it is punctuated.
    cust_index: Dict[str, Dict[str, str]] = {}
    async for c in db.customers.find({}, {"_id": 0, "id": 1, "name": 1}):
        k = _bank_name_key(c.get("name", ""))
        if k:
            cust_index.setdefault(k, {"id": c["id"], "name": c["name"]})

    rows: List[Dict[str, Any]] = []
    skipped: List[Dict[str, str]] = []
    # qtn_no -> the quotes that claim it, for collision reporting.
    by_qtn: Dict[str, List[Dict[str, Any]]] = {}
    scanned = []

    for folder in folders:
        files = await _drive_list_folder(folder["folder_id"])
        groups = group_quote_files(files)
        scanned.append({"fy": folder.get("fy", ""), "label": folder.get("label", ""),
                        "folder_id": folder["folder_id"],
                        "files": len(files), "quotes": len(groups)})

        for key, grp in sorted(groups.items()):
            docx = grp.get("docx")
            if not docx:
                # PDF-only quote. Reported rather than parsed: PDF text extraction of these
                # layouts is far less reliable than the .docx, and a wrong figure imported
                # silently is worse than a row saying "needs attention".
                skipped.append({"file": (grp.get("pdf") or {}).get("name", key),
                                "reason": "no .docx to parse (PDF only)"})
                continue

            prev = None
            try:
                data = await _drive_get_bytes(docx["id"])
                # python-docx is CPU-bound; parsing ~90 documents on the event loop would
                # stall every other request for the duration.
                paras, tables = await asyncio.to_thread(extract_docx, data)
                header = await asyncio.to_thread(parse_quote_header, paras)
                parsed = await asyncio.to_thread(parse_quote_tables, tables)
            except HTTPException:
                raise
            except Exception as e:
                skipped.append({"file": docx.get("name", key),
                                "reason": f"could not parse: {type(e).__name__}: {e}"[:200]})
                continue

            if not header.get("qtn_no"):
                skipped.append({"file": docx.get("name", key),
                                "reason": "no 'Qtn. No.' found in the document body"})
                continue

            doc = quote_doc_from_parse(header, parsed, grp)
            qtn = doc["code"]
            warnings = list(doc["import_warnings"])

            # The filename and the body disagreeing is how the Bosch/E+L collision shows up.
            if grp.get("docx", {}).get("file_qtn_no") and qtn != grp["docx"]["file_qtn_no"]:
                warnings.append(
                    f"filename says {grp['docx']['file_qtn_no']} but the document body "
                    f"says {qtn}")

            ck = _bank_name_key(doc["customer_name"])
            hit = cust_index.get(ck)
            if hit:
                doc["customer_id"] = hit["id"]
            else:
                doc["customer_id"] = ""
                # Deliberately NOT auto-creating a customer: a master record invented from a
                # quotation header would pollute the ledger and the GST data behind it.
                warnings.append(f"no customer master matches '{doc['customer_name']}'")

            doc["import_warnings"] = warnings
            prev = existing.get(docx["id"])
            if prev and not force and prev.get("drive_modified") and \
                    prev["drive_modified"] == doc["drive_modified"]:
                action = "unchanged"
            elif prev:
                action = "update"
            else:
                action = "create"

            by_qtn.setdefault(qtn, []).append(
                {"file": docx.get("name", ""), "customer": doc["customer_name"],
                 "total": doc["total"], "date": doc["date"]})

            rows.append({"action": action, "qtn_no": qtn, "doc": doc,
                         "existing_id": (prev or {}).get("id", "")})

    # One quote number used by two different customers — the thing a numbered register is
    # supposed to prevent, and invisible while the quotes live as loose files.
    collisions = []
    for qtn, claims in by_qtn.items():
        names = {_bank_name_key(c["customer"]) for c in claims if c["customer"]}
        if len(names) > 1:
            collisions.append({"qtn_no": qtn, "claims": claims})
            for r in rows:
                if r["qtn_no"] == qtn:
                    others = [c["customer"] for c in claims if c["customer"] != r["doc"]["customer_name"]]
                    r["doc"]["import_warnings"].append(
                        f"quote number {qtn} is also used by {', '.join(sorted(set(others)))}")

    summary = {
        "folders": scanned,
        "quotes_found": len(rows),
        "create": sum(1 for r in rows if r["action"] == "create"),
        "update": sum(1 for r in rows if r["action"] == "update"),
        "unchanged": sum(1 for r in rows if r["action"] == "unchanged"),
        "skipped": skipped,
        "collisions": collisions,
        "with_warnings": sum(1 for r in rows if r["doc"]["import_warnings"]),
        "total_quoted_value": round(sum(r["doc"]["total"] for r in rows), 2),
    }

    if not dry_run:
        ops = []
        for r in rows:
            if r["action"] == "unchanged":
                continue
            doc = dict(r["doc"])
            if r["existing_id"]:
                doc["id"] = r["existing_id"]
                ops.append(UpdateOne({"id": r["existing_id"], "source": _QUOTE_SOURCE_DRIVE},
                                     {"$set": doc}))
            else:
                doc["id"] = new_id()
                doc["created_at"] = now_iso()
                doc.setdefault("status", "sent")   # it exists as a PDF, so it went out
                # Upsert on the Drive file id, never on the quote code: two documents
                # legitimately share 083/2627, and matching on the code would make the
                # second overwrite the first and lose a quotation outright.
                ops.append(UpdateOne({"drive_file_id": doc["drive_file_id"],
                                      "source": _QUOTE_SOURCE_DRIVE},
                                     {"$set": doc}, upsert=True))
        if ops:
            res = await db.quotations.bulk_write(ops, ordered=False)
            summary["written"] = {"matched": res.matched_count, "modified": res.modified_count,
                                  "upserted": len(res.upserted_ids or {})}
        cfg["last_sync"] = now_iso()
        cfg["last_sync_summary"] = {k: v for k, v in summary.items() if k != "folders"}
        await set_setting("quote_drive", cfg)

    return {
        "dry_run": dry_run,
        **summary,
        # Trimmed per-quote view for the UI; the full line detail is in the record itself.
        "rows": [{
            "action": r["action"], "qtn_no": r["qtn_no"],
            "date": r["doc"]["date"], "customer_name": r["doc"]["customer_name"],
            "customer_matched": bool(r["doc"]["customer_id"]),
            "scope": r["doc"]["scope"],
            "lines": len(r["doc"]["lines"]),
            "priced_lines": sum(1 for l in r["doc"]["lines"] if l["priced"]),
            "total": r["doc"]["total"],
            "stated_subtotal": r["doc"]["stated_subtotal"],
            "computed_subtotal": r["doc"]["computed_subtotal"],
            "file": r["doc"]["drive_file_name"],
            "view_url": r["doc"]["drive_view_url"],
            "warnings": r["doc"]["import_warnings"],
        } for r in sorted(rows, key=lambda x: x["qtn_no"])],
    }

async def _run_backup():
    """Back the whole database up to Drive, completely and restorably.

    REWRITTEN 2026-12-18. What this used to do, every night, for months:

      * iterate a HARDCODED list of 21 collections. The database has 55. It was
        written when the ERP was smaller and no module added since — purchases,
        banking, registers, goods receipt, drawing-to-CAD — was ever added to it.
        Measured on the live data: 5,143 of 12,582 documents were not in the file,
        including ALL 1,986 vendor_bills, the entire bank reconciliation, every
        ISO register entry, `settings` (company profile, invoice templates,
        integrations) and `counters` (document numbering).
      * project away `_id`, so nothing could be restored to the record it came from.
      * serialise with `default=str`, silently turning every datetime and Decimal128
        into a string. A restored invoice date would come back as text.
      * drop `password` and `totp_secret` from users, so restoring from it would
        lock every user out of the system.

    It ran reliably and produced a byte-identical file for eleven days running
    without anyone noticing — which is what an unverified backup looks like from
    the outside. A backup that cannot be restored is not a backup; it is a daily
    reminder of a decision nobody revisited.

    Now it uses db_backup.stream_backup: collections enumerated from the database
    itself, canonical Extended JSON so types survive, `_id` included, and a
    trailing end-marker. restore_backup.py reads exactly this format and is
    mutation-tested against it.

    The dump is VERIFIED before upload — parsed back and checked for the
    end-marker and consistent counts. An unverified file is never recorded as a
    good backup, because the whole failure mode above was nobody checking.

    Memory: the dump is assembled in RAM to hash and verify it (~3 MB compressed,
    ~21 MB expanded today). If this database grows an order of magnitude, switch
    to a resumable Drive upload and verify from a spooled temp file instead.
    """
    root = await _drive_ensure_folder("Denplex ERP")
    backups = await _drive_ensure_folder("Backups", root)

    sha = (os.environ.get("RAILWAY_GIT_COMMIT_SHA")
           or os.environ.get("SOURCE_COMMIT")
           or os.environ.get("GIT_COMMIT") or "")

    chunks = []
    async for chunk in db_backup.stream_backup(db, app_commit=sha, database_name=DB_NAME):
        chunks.append(chunk)
    payload = b"".join(chunks)

    # Verify before it counts as a backup. gzip.decompress raises on a truncated
    # or corrupt stream, which is itself part of the check.
    report = db_backup.verify_backup(io.StringIO(gzip.decompress(payload).decode("utf-8")))
    if not report.ok:
        await db.settings.update_one({"_id": "google_drive"},
            {"$set": {"last_backup_error": "; ".join(report.errors)[:500],
                      "last_backup_error_at": now_iso()}}, upsert=True)
        raise HTTPException(500, "Backup failed verification and was not uploaded: "
                                 + "; ".join(report.errors)[:300])

    fname = f"denplex-erp-db-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}.ndjson.gz"
    res = await _drive_upload(fname, "application/gzip", payload, backups)
    await db.settings.update_one({"_id": "google_drive"},
        {"$set": {"last_backup": now_iso(),
                  "last_backup_file": fname,
                  "last_backup_documents": report.total,
                  "last_backup_collections": len(report.written),
                  "last_backup_bytes": len(payload),
                  "last_backup_error": "", "last_backup_error_at": ""}}, upsert=True)
    return {"ok": True, "file": res.get("name"), "link": res.get("webViewLink"),
            "size_kb": round(len(payload) / 1024, 1),
            "collections": len(report.written), "documents": report.total,
            "verified": True}

@api.post("/google/backup")
async def google_backup(user=Depends(require_roles("admin"))):
    """Export ERP data to JSON and upload to Google Drive (Denplex ERP / Backups)."""
    return await _run_backup()

class AutoBackupIn(BaseModel):
    enabled: bool = True
    interval_hours: int = 24

@api.put("/google/auto-backup")
async def google_auto_backup(body: AutoBackupIn, user=Depends(require_roles("admin"))):
    await db.settings.update_one({"_id": "google_drive"},
        {"$set": {"auto_backup": bool(body.enabled),
                  "auto_backup_interval_hours": max(1, int(body.interval_hours or 24))}}, upsert=True)
    return {"ok": True}

# ---- Drive file storage: transparent base64 <-> Drive offload ----
async def _drive_offload(b64, filename, mime, category):
    """If Drive is connected, upload a base64 blob to Drive and return 'gdrive:<id>'.
    Returns the original value unchanged on any failure / if not connected / already offloaded."""
    if not b64 or (isinstance(b64, str) and b64.startswith("gdrive:")):
        return b64
    try:
        cfg = await _gdrive_cfg()
        if not cfg.get("refresh_token"):
            return b64
        raw = b64.split(",", 1)[1] if isinstance(b64, str) and b64.startswith("data:") else b64
        data = base64.b64decode(raw)
        root = await _drive_ensure_folder("Denplex ERP")
        folder = await _drive_ensure_folder(category, root)
        res = await _drive_upload(filename or "file", mime, data, folder)
        return "gdrive:" + res.get("id")
    except Exception as e:
        try: logger.warning("drive offload failed: %s", e)
        except Exception: pass
        return b64

async def _resolve_b64_or_drive(value):
    """Return raw bytes for a stored field that is either base64 or 'gdrive:<id>'."""
    if isinstance(value, str) and value.startswith("gdrive:"):
        token = await _gdrive_access_token()
        async with httpx.AsyncClient(timeout=120) as cx:
            r = await cx.get(f"https://www.googleapis.com/drive/v3/files/{value[len('gdrive:'):]}",
                params={"alt": "media"}, headers={"Authorization": f"Bearer {token}"})
        if r.status_code >= 400:
            raise HTTPException(502, f"Drive download failed: {r.text[:120]}")
        return r.content
    raw = value.split(",", 1)[1] if isinstance(value, str) and value.startswith("data:") else value
    return base64.b64decode(raw)

# ---- Automatic backup background loop ----
async def _backup_loop():
    await asyncio.sleep(90)
    while True:
        try:
            cfg = await _gdrive_cfg()
            if cfg.get("refresh_token") and cfg.get("auto_backup", True):
                last = cfg.get("last_backup")
                interval = float(cfg.get("auto_backup_interval_hours", 24) or 24)
                due = True
                if last:
                    try:
                        lt = datetime.fromisoformat(str(last).replace("Z", "+00:00"))
                        due = (datetime.now(timezone.utc) - lt).total_seconds() >= interval * 3600
                    except Exception:
                        due = True
                if due:
                    await _run_backup()
                    logger.info("Auto Drive backup completed")
        except Exception as e:
            try: logger.warning("auto backup loop error: %s", e)
            except Exception: pass
        await asyncio.sleep(1800)

@app.on_event("startup")
async def _start_backup_loop():
    try:
        asyncio.create_task(_backup_loop())
    except Exception:
        pass


# ---------------- ISO QMS: NCR + CAPA registers ----------------
class NCR(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=new_id)
    code: Optional[str] = None
    date: str = Field(default_factory=now_iso)
    source: str = "production"      # production | internal_audit | customer_complaint | supplier | other
    work_order_id: Optional[str] = ""
    work_order_code: Optional[str] = ""
    process_name: Optional[str] = ""
    product: Optional[str] = ""
    part_number: Optional[str] = ""
    customer_name: Optional[str] = ""
    supplier_name: Optional[str] = ""
    qty: float = 0
    description: str = ""           # non-conformity description (F/PRD/03)
    root_cause: Optional[str] = ""
    correction: Optional[str] = ""  # immediate correction
    disposition: str = "rework"     # rework | repair | regrade | scrap | use_as_is | return_to_supplier
    capa_id: Optional[str] = ""
    capa_code: Optional[str] = ""
    status: Literal["open", "closed"] = "open"
    raised_by: Optional[str] = ""
    closed_by: Optional[str] = ""
    closed_date: Optional[str] = ""
    remarks: Optional[str] = ""
    created_at: str = Field(default_factory=now_iso)

class CAPA(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=new_id)
    code: Optional[str] = None
    date: str = Field(default_factory=now_iso)
    source: str = "ncr"            # ncr | internal_audit | customer_complaint | management_review | other
    ncr_id: Optional[str] = ""
    ncr_code: Optional[str] = ""
    nonconformity: str = ""
    root_cause: Optional[str] = ""
    corrective_action: Optional[str] = ""
    preventive_action: Optional[str] = ""
    responsibility: Optional[str] = ""
    target_date: Optional[str] = ""
    risk_assessment: Optional[str] = ""
    effectiveness: Optional[str] = ""   # verification of effectiveness
    verified_by: Optional[str] = ""
    verified_date: Optional[str] = ""
    iso_clause: Optional[str] = "8.7, 10.2"
    status: Literal["open", "in_progress", "verified", "closed"] = "open"
    raised_by: Optional[str] = ""
    remarks: Optional[str] = ""
    created_at: str = Field(default_factory=now_iso)

@api.post("/ncrs")
async def create_ncr(n: NCR, user=Depends(require_roles("admin", "manager", "qc", "trial"))):
    doc = n.model_dump(); doc["code"] = await gen_code("NCR", "ncr")
    if not doc.get("raised_by"): doc["raised_by"] = user.get("name", "")
    if doc.get("work_order_id"):
        wo = await db.work_orders.find_one({"id": doc["work_order_id"]}, {"_id": 0})
        if wo: doc["work_order_code"] = wo.get("code", "")
    await db.ncrs.insert_one(doc)
    return serialize(doc)

@api.get("/ncrs")
async def list_ncrs(user=Depends(get_current_user)):
    return await list_collection(db.ncrs)

@api.put("/ncrs/{nid}")
async def update_ncr(nid: str, n: NCR, user=Depends(require_roles("admin", "manager", "qc"))):
    data = n.model_dump(); data.pop("id", None); data.pop("created_at", None)
    if data.get("status") == "closed" and not data.get("closed_date"):
        data["closed_date"] = now_iso(); data["closed_by"] = user.get("name", "")
    await db.ncrs.update_one({"id": nid}, {"$set": data})
    return {"ok": True}

@api.delete("/ncrs/{nid}")
async def del_ncr(nid: str, user=Depends(require_roles("admin", "manager", "qc"))):
    await db.ncrs.delete_one({"id": nid})
    return {"ok": True}

@api.post("/capas")
async def create_capa(c: CAPA, user=Depends(require_roles("admin", "manager", "qc", "trial"))):
    doc = c.model_dump(); doc["code"] = await gen_code("CAPA", "capa")
    if not doc.get("raised_by"): doc["raised_by"] = user.get("name", "")
    if doc.get("ncr_id"):
        ncr = await db.ncrs.find_one({"id": doc["ncr_id"]}, {"_id": 0})
        if ncr:
            doc["ncr_code"] = ncr.get("code", "")
            await db.ncrs.update_one({"id": doc["ncr_id"]}, {"$set": {"capa_id": doc["id"], "capa_code": doc["code"]}})
    await db.capas.insert_one(doc)
    return serialize(doc)

@api.get("/capas")
async def list_capas(user=Depends(get_current_user)):
    return await list_collection(db.capas)

@api.put("/capas/{cid}")
async def update_capa(cid: str, c: CAPA, user=Depends(require_roles("admin", "manager", "qc"))):
    data = c.model_dump(); data.pop("id", None); data.pop("created_at", None)
    if data.get("status") in ("verified", "closed") and not data.get("verified_date"):
        data["verified_date"] = now_iso(); data["verified_by"] = user.get("name", "")
    await db.capas.update_one({"id": cid}, {"$set": data})
    return {"ok": True}

@api.delete("/capas/{cid}")
async def del_capa(cid: str, user=Depends(require_roles("admin", "manager", "qc"))):
    await db.capas.delete_one({"id": cid})
    return {"ok": True}


# ---------------- ISO: Calibration + Supplier Quality + ISO form PDFs ----------------
class Instrument(BaseModel):                       # F/QCD/03 Calibration
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=new_id)
    instrument_name: str
    make: Optional[str] = ""
    range: Optional[str] = ""
    identification_no: Optional[str] = ""
    location: Optional[str] = ""                   # Vatva / Santej
    calibration_date: Optional[str] = ""
    due_date: Optional[str] = ""
    calibrated_by: Optional[str] = ""
    frequency_months: int = 12
    remarks: Optional[str] = ""
    created_at: str = Field(default_factory=now_iso)

class ApprovedSupplier(BaseModel):                 # F/PUR/03
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=new_id)
    name: str
    address: Optional[str] = ""
    material_service: Optional[str] = ""
    supplier_type: str = "trader"                  # manufacturer | trader | job_work | service
    approval_criteria: List[str] = []              # A..G codes
    approval_date: Optional[str] = ""
    status: Literal["approved", "on_hold", "removed"] = "approved"
    remarks: Optional[str] = ""
    created_at: str = Field(default_factory=now_iso)

class SupplierEvaluation(BaseModel):               # F/PUR/04
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=new_id)
    supplier_name: str
    period: Optional[str] = ""
    quality_score: float = 0
    delivery_score: float = 0
    cost_score: float = 0
    responsiveness_score: float = 0
    system_score: float = 0
    total_pct: float = 0
    rating: Optional[str] = ""                     # A | B | C
    evaluated_by: Optional[str] = ""
    date: str = Field(default_factory=now_iso)
    remarks: Optional[str] = ""
    created_at: str = Field(default_factory=now_iso)

# --- Calibration / Instruments ---
@api.post("/instruments")
async def create_instrument(i: Instrument, user=Depends(require_roles("admin", "manager", "qc", "trial"))):
    doc = i.model_dump(); await db.instruments.insert_one(doc); return serialize(doc)
@api.get("/instruments")
async def list_instruments(user=Depends(get_current_user)):
    return await list_collection(db.instruments, sort_key="due_date")
@api.put("/instruments/{iid}")
async def update_instrument(iid: str, i: Instrument, user=Depends(require_roles("admin", "manager", "qc"))):
    data = i.model_dump(); data.pop("id", None); data.pop("created_at", None)
    await db.instruments.update_one({"id": iid}, {"$set": data}); return {"ok": True}
@api.delete("/instruments/{iid}")
async def del_instrument(iid: str, user=Depends(require_roles("admin","manager","qc"))):
    await db.instruments.delete_one({"id": iid}); return {"ok": True}

# --- Approved suppliers ---
@api.post("/approved-suppliers")
async def create_apsup(a: ApprovedSupplier, user=Depends(require_roles("admin", "manager", "qc", "trial"))):
    doc = a.model_dump(); await db.approved_suppliers.insert_one(doc); return serialize(doc)
@api.get("/approved-suppliers")
async def list_apsup(user=Depends(get_current_user)):
    return await list_collection(db.approved_suppliers, sort_key="name")
@api.put("/approved-suppliers/{sid}")
async def update_apsup(sid: str, a: ApprovedSupplier, user=Depends(require_roles("admin", "manager", "qc"))):
    data = a.model_dump(); data.pop("id", None); data.pop("created_at", None)
    await db.approved_suppliers.update_one({"id": sid}, {"$set": data}); return {"ok": True}
@api.delete("/approved-suppliers/{sid}")
async def del_apsup(sid: str, user=Depends(require_roles("admin","manager"))):
    await db.approved_suppliers.delete_one({"id": sid}); return {"ok": True}

# --- Supplier evaluations ---
@api.post("/supplier-evaluations")
async def create_supeval(e: SupplierEvaluation, user=Depends(require_roles("admin", "manager", "qc", "trial"))):
    doc = e.model_dump()
    scores = [doc["quality_score"], doc["delivery_score"], doc["cost_score"], doc["responsiveness_score"], doc["system_score"]]
    if not doc.get("total_pct"):
        doc["total_pct"] = round(sum(float(x or 0) for x in scores) / (5 * 10) * 100, 1) if any(scores) else 0
    if not doc.get("rating"):
        t = doc["total_pct"]; doc["rating"] = "A" if t >= 85 else "B" if t >= 60 else "C"
    if not doc.get("evaluated_by"): doc["evaluated_by"] = user.get("name", "")
    await db.supplier_evaluations.insert_one(doc); return serialize(doc)
@api.get("/supplier-evaluations")
async def list_supeval(user=Depends(get_current_user)):
    return await list_collection(db.supplier_evaluations)
@api.put("/supplier-evaluations/{eid}")
async def update_supeval(eid: str, e: SupplierEvaluation, user=Depends(require_roles("admin", "manager", "qc"))):
    data = e.model_dump(); data.pop("id", None); data.pop("created_at", None)
    scores = [data["quality_score"], data["delivery_score"], data["cost_score"], data["responsiveness_score"], data["system_score"]]
    data["total_pct"] = round(sum(float(x or 0) for x in scores) / (5 * 10) * 100, 1) if any(scores) else 0
    data["rating"] = "A" if data["total_pct"] >= 85 else "B" if data["total_pct"] >= 60 else "C"
    await db.supplier_evaluations.update_one({"id": eid}, {"$set": data}); return {"ok": True}
@api.delete("/supplier-evaluations/{eid}")
async def del_supeval(eid: str, user=Depends(require_roles("admin","manager"))):
    await db.supplier_evaluations.delete_one({"id": eid}); return {"ok": True}

# --- ISO record PDF (Denplex letterhead) for NCR / CAPA ---
def _iso_record_pdf(title, code, doc_no, sections):
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
    from reportlab.lib import colors
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, topMargin=27*mm, bottomMargin=22*mm, leftMargin=14*mm, rightMargin=14*mm, title=title)
    styles = getSampleStyleSheet()
    BLACK = colors.HexColor("#1A1A1A"); RED = colors.HexColor("#CC0000")
    story = []
    story.append(Paragraph(title, ParagraphStyle("t", parent=styles["Title"], fontSize=14, fontName=_PDF_FONT_BOLD, textColor=BLACK, alignment=1)))
    head = Table([[f"Doc No: {doc_no}", f"No: {code or '-'}"]], colWidths=[(doc.width)/2.0]*2)
    head.setStyle(TableStyle([("FONT",(0,0),(-1,-1),_PDF_FONT_BOLD,9),("TEXTCOLOR",(0,0),(-1,-1),RED),("BOTTOMPADDING",(0,0),(-1,-1),4)]))
    story.append(head); story.append(Spacer(1, 3*mm))
    for heading, rows in sections:
        if heading:
            story.append(Paragraph(heading, ParagraphStyle("h", parent=styles["Normal"], fontSize=10, fontName=_PDF_FONT_BOLD, textColor=RED, spaceBefore=6, spaceAfter=2)))
        data = [[Paragraph(f"<b>{k}</b>", ParagraphStyle("k", parent=styles["Normal"], fontSize=9, fontName=_PDF_FONT_REGULAR)),
                 Paragraph(str(v or "-"), ParagraphStyle("v", parent=styles["Normal"], fontSize=9, fontName=_PDF_FONT_REGULAR))] for k, v in rows]
        t = Table(data, colWidths=[55*mm, doc.width - 55*mm])
        t.setStyle(TableStyle([("GRID",(0,0),(-1,-1),0.5,colors.HexColor("#CCCCCC")),
            ("BACKGROUND",(0,0),(0,-1),colors.HexColor("#F5F5F5")),("VALIGN",(0,0),(-1,-1),"TOP"),
            ("LEFTPADDING",(0,0),(-1,-1),4),("RIGHTPADDING",(0,0),(-1,-1),4),("TOPPADDING",(0,0),(-1,-1),3),("BOTTOMPADDING",(0,0),(-1,-1),3)]))
        story.append(t)
    story.append(Spacer(1, 8*mm))
    story.append(Table([["Prepared By", "Approved By"]], colWidths=[doc.width/2.0]*2,
        style=TableStyle([("FONT",(0,0),(-1,-1),_PDF_FONT_BOLD,9),("TOPPADDING",(0,0),(-1,-1),18),("ALIGN",(0,0),(-1,-1),"CENTER")])))
    doc.build(story, onFirstPage=_qc_header_footer, onLaterPages=_qc_header_footer)
    return buf.getvalue()

@api.get("/ncrs/{nid}/pdf")
async def ncr_pdf(nid: str, user=Depends(get_current_user)):
    n = await db.ncrs.find_one({"id": nid}, {"_id": 0})
    if not n: raise HTTPException(404, "NCR not found")
    sections = [("", [("Date", (n.get("date") or "")[:10]), ("Source", (n.get("source") or "").replace("_", " ").title()),
        ("Process", n.get("process_name")), ("Product / Part", f"{n.get('product','')}  {n.get('part_number','')}"),
        ("Qty", n.get("qty")), ("Customer / Supplier", n.get("customer_name") or n.get("supplier_name"))]),
        ("Non-Conformity", [("Description", n.get("description")), ("Root Cause", n.get("root_cause")),
        ("Correction", n.get("correction")), ("Disposition", (n.get("disposition") or "").replace("_", " ").title()),
        ("Linked CAPA", n.get("capa_code")), ("Status", (n.get("status") or "").title()), ("Remarks", n.get("remarks"))])]
    pdf = _iso_record_pdf("Non-Conformance Report", n.get("code"), "F/PRD/03", sections)
    return Response(content=pdf, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{n.get("code","NCR")}.pdf"'})

@api.get("/capas/{cid}/pdf")
async def capa_pdf(cid: str, user=Depends(get_current_user)):
    c = await db.capas.find_one({"id": cid}, {"_id": 0})
    if not c: raise HTTPException(404, "CAPA not found")
    sections = [("", [("Date", (c.get("date") or "")[:10]), ("Source", (c.get("source") or "").replace("_", " ").title()),
        ("Linked NCR", c.get("ncr_code")), ("ISO Clause", c.get("iso_clause"))]),
        ("Analysis & Action", [("Non-Conformity", c.get("nonconformity")), ("Root Cause", c.get("root_cause")),
        ("Corrective Action", c.get("corrective_action")), ("Preventive Action", c.get("preventive_action")),
        ("Responsibility", c.get("responsibility")), ("Target Date", (c.get("target_date") or "")[:10]),
        ("Risk Assessment", c.get("risk_assessment")), ("Effectiveness Verification", c.get("effectiveness")),
        ("Status", (c.get("status") or "").replace("_", " ").title())])]
    pdf = _iso_record_pdf("Corrective & Preventive Action", c.get("code"), "F/QMS/10", sections)
    return Response(content=pdf, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{c.get("code","CAPA")}.pdf"'})


# ==================== ISO Documents Library (F/QMS docs, procedures, policies) ====================
# Stores QMS documents imported from the company's ISO Google-Drive folder so they can be
# browsed, edited in-app (rich text) and downloaded as Denplex-letterhead DOCX / PDF.
# - doc_type "text"  -> editable html_content, exports to docx/pdf
# - doc_type "file"  -> binary original (register/annexure/EHS pdf) streamed from Drive by source_drive_id
class ISODocument(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=new_id)
    code: Optional[str] = ""            # e.g. PR/QAC/01, F/QMS/05
    title: str
    category: str = "General"           # Manual, QMS Procedure, Department Procedure, Work Instruction, Policy, Quality Objective, Master List, Annexure, Register, EHS, Inspection
    scope: Literal["master", "fy26-27"] = "master"
    doc_type: Literal["text", "file"] = "text"
    html_content: Optional[str] = ""
    source_drive_id: Optional[str] = ""
    source_url: Optional[str] = ""
    file_name: Optional[str] = ""
    mime: Optional[str] = ""
    revision: int = 0
    department: Optional[str] = ""       # Production, QC, Design, Purchase, Store, HR, Marketing, Maintenance, Management
    status: Literal["approved", "pending_approval"] = "approved"
    pending_html: Optional[str] = None   # proposed edit awaiting approval
    submitted_by: Optional[str] = ""
    submitted_at: Optional[str] = ""
    approved_by: Optional[str] = ""
    approved_at: Optional[str] = ""
    history: List[Dict[str, Any]] = []   # [{revision, html_content, updated_by, updated_at}]
    updated_at: str = Field(default_factory=now_iso)
    created_at: str = Field(default_factory=now_iso)

class ISODocBulkIn(BaseModel):
    documents: List[ISODocument] = []
    replace_all: bool = False           # if true, wipe the collection first (clean re-seed)

import html as _htmlmod
from html.parser import HTMLParser as _HTMLParser

_ISO_INLINE = {"b": "b", "strong": "b", "i": "i", "em": "i", "u": "u"}
_ISO_BLOCK = {"p", "div", "h1", "h2", "h3", "h4", "h5", "li", "tr", "br"}

class _ISOBlockParser(_HTMLParser):
    """Convert a subset of HTML into an ordered list of blocks:
       ('h', level, inline_html) | ('p', inline_html) | ('li', ordered_bool, inline_html) | ('table', [[cell_html,...],...])"""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks = []
        self.buf = ""
        self.pending = None          # ('h', level) or ('li', ordered)
        self.list_stack = []         # 'ul' | 'ol'
        self.in_table = False
        self.table_rows = []
        self.cur_row = None
        self.cur_cell = None
    def _flush(self):
        txt = self.buf.strip()
        if txt:
            if self.pending and self.pending[0] == "h":
                self.blocks.append(("h", self.pending[1], txt))
            elif self.pending and self.pending[0] == "li":
                self.blocks.append(("li", self.pending[1], txt))
            else:
                self.blocks.append(("p", txt))
        self.buf = ""
        self.pending = None
    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag == "table":
            self._flush(); self.in_table = True; self.table_rows = []; return
        if self.in_table:
            if tag == "tr": self.cur_row = []
            elif tag in ("td", "th"): self.cur_cell = ""
            elif tag in _ISO_INLINE and self.cur_cell is not None: self.cur_cell += f"<{_ISO_INLINE[tag]}>"
            return
        if tag in ("ul", "ol"): self._flush(); self.list_stack.append(tag)
        elif tag == "li": self._flush(); self.pending = ("li", (self.list_stack[-1] == "ol") if self.list_stack else False)
        elif tag in ("h1", "h2", "h3", "h4", "h5"): self._flush(); self.pending = ("h", min(int(tag[1]), 3))
        elif tag in ("p", "div"): self._flush()
        elif tag == "br": self.buf += "\n"
        elif tag in _ISO_INLINE: self.buf += f"<{_ISO_INLINE[tag]}>"
    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag == "table":
            if self.cur_row: self.table_rows.append(self.cur_row)
            if self.table_rows: self.blocks.append(("table", self.table_rows))
            self.in_table = False; self.table_rows = []; self.cur_row = None; self.cur_cell = None; return
        if self.in_table:
            if tag == "tr":
                if self.cur_row is not None: self.table_rows.append(self.cur_row); self.cur_row = None
            elif tag in ("td", "th"):
                if self.cur_row is not None: self.cur_row.append((self.cur_cell or "").strip()); self.cur_cell = None
            elif tag in _ISO_INLINE and self.cur_cell is not None: self.cur_cell += f"</{_ISO_INLINE[tag]}>"
            return
        if tag in ("ul", "ol"):
            self._flush()
            if self.list_stack: self.list_stack.pop()
        elif tag in ("li", "p", "div", "h1", "h2", "h3", "h4", "h5"): self._flush()
        elif tag in _ISO_INLINE: self.buf += f"</{_ISO_INLINE[tag]}>"
    def handle_data(self, data):
        if self.in_table:
            if self.cur_cell is not None: self.cur_cell += _htmlmod.escape(data)
        else:
            self.buf += _htmlmod.escape(data)
    def close(self):
        super().close(); self._flush()
        return self.blocks

def _iso_blocks(html_content: str):
    p = _ISOBlockParser()
    try:
        p.feed(html_content or "")
        return p.close()
    except Exception:
        # fall back to plain text paragraphs
        txt = re.sub("<[^>]+>", "", html_content or "")
        return [("p", _htmlmod.escape(line)) for line in txt.splitlines() if line.strip()]

_ISO_INLINE_RE = re.compile(r"(</?[biu]>)")
def _iso_inline_runs(inline_html: str):
    """Yield (text, bold, italic, underline) runs from inline html with <b>/<i>/<u>."""
    bold = ital = und = 0
    for tok in _ISO_INLINE_RE.split(inline_html or ""):
        if not tok: continue
        if tok == "<b>": bold += 1
        elif tok == "</b>": bold = max(0, bold - 1)
        elif tok == "<i>": ital += 1
        elif tok == "</i>": ital = max(0, ital - 1)
        elif tok == "<u>": und += 1
        elif tok == "</u>": und = max(0, und - 1)
        else:
            yield (_htmlmod.unescape(tok), bold > 0, ital > 0, und > 0)

def _iso_inline_to_rl(inline_html: str) -> str:
    """Sanitize inline html for a reportlab Paragraph (keeps b/i/u, escapes the rest, \\n -> <br/>)."""
    out = []
    for text, b, i, u in _iso_inline_runs(inline_html):
        t = _htmlmod.escape(text).replace("\n", "<br/>")
        if u: t = f"<u>{t}</u>"
        if i: t = f"<i>{t}</i>"
        if b: t = f"<b>{t}</b>"
        out.append(t)
    return "".join(out) or "&nbsp;"

def build_iso_doc_docx(d: Dict[str, Any]) -> bytes:
    """Render an ISO text document as an editable Denplex-letterhead .docx."""
    import io as _io
    from docx import Document
    from docx.shared import Pt, RGBColor, Mm
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml.ns import qn
    from docx.oxml import OxmlElement
    RED = RGBColor(0xCC, 0x00, 0x00); BLACK = RGBColor(0x1A, 0x1A, 0x1A)
    LETTERHEAD = str(ROOT_DIR / "letterhead.docx")
    try: doc = Document(LETTERHEAD)
    except Exception: doc = Document()
    doc._body.clear_content()
    try:
        nrm = doc.styles["Normal"].font; nrm.name = "Arial"; nrm.size = Pt(10)
    except Exception: pass

    def shade(cell, hexc):
        tcPr = cell._tc.get_or_add_tcPr(); sh = OxmlElement('w:shd')
        sh.set(qn('w:val'), 'clear'); sh.set(qn('w:fill'), hexc); tcPr.append(sh)
    def borders(table, color="999999"):
        tblPr = table._tbl.tblPr; b = OxmlElement('w:tblBorders')
        for edge in ('top','left','bottom','right','insideH','insideV'):
            e = OxmlElement('w:'+edge); e.set(qn('w:val'),'single'); e.set(qn('w:sz'),'4')
            e.set(qn('w:space'),'0'); e.set(qn('w:color'),color); b.append(e)
        tblPr.append(b)
    def add_inline(par, inline_html, size=10, base_bold=False, color=BLACK):
        any_run = False
        for text, b, i, u in _iso_inline_runs(inline_html):
            for j, seg in enumerate(text.split("\n")):
                if j > 0: par.add_run().add_break()
                if not seg: continue
                r = par.add_run(seg); r.font.size = Pt(size); r.font.name = "Arial"
                r.font.bold = bool(b or base_bold); r.font.italic = bool(i); r.font.underline = bool(u)
                r.font.color.rgb = color; any_run = True
        return any_run

    # Title header block
    head = doc.add_table(rows=1, cols=2); borders(head, "CC0000")
    c0 = head.cell(0, 0).paragraphs[0]; r = c0.add_run(d.get("title", "Document")); r.font.bold = True; r.font.size = Pt(13); r.font.color.rgb = BLACK; r.font.name = "Arial"
    c1 = head.cell(0, 1).paragraphs[0]; c1.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    meta = []
    if d.get("code"): meta.append(f"Doc No: {d['code']}")
    if d.get("category"): meta.append(d["category"])
    meta.append(f"Rev: {d.get('revision', 0)}")
    rr = c1.add_run("\n".join(meta)); rr.font.size = Pt(8); rr.font.color.rgb = RED; rr.font.bold = True; rr.font.name = "Arial"
    doc.add_paragraph()

    for blk in _iso_blocks(d.get("html_content", "")):
        if blk[0] == "h":
            par = doc.add_paragraph(); par.paragraph_format.space_before = Pt(6); par.paragraph_format.space_after = Pt(2)
            sizes = {1: 13, 2: 11.5, 3: 10.5}
            add_inline(par, blk[2], size=sizes.get(blk[1], 11), base_bold=True, color=RED)
        elif blk[0] == "p":
            par = doc.add_paragraph(); par.paragraph_format.space_after = Pt(3); add_inline(par, blk[1], 10)
        elif blk[0] == "li":
            par = doc.add_paragraph(style=None); par.paragraph_format.left_indent = Mm(6); par.paragraph_format.space_after = Pt(2)
            par.add_run("•  ").font.name = "Arial"; add_inline(par, blk[2], 10)
        elif blk[0] == "table":
            rows = blk[1]; cols = max((len(r) for r in rows), default=1)
            if cols and rows:
                tb = doc.add_table(rows=0, cols=cols); borders(tb)
                for ri, row in enumerate(rows):
                    cells = tb.add_row().cells
                    for ci in range(cols):
                        cell_html = row[ci] if ci < len(row) else ""
                        add_inline(cells[ci].paragraphs[0], cell_html, 9, base_bold=(ri == 0))
                        if ri == 0: shade(cells[ci], "F0F0F0")
            doc.add_paragraph()
    out = _io.BytesIO(); doc.save(out); return out.getvalue()

def build_iso_doc_pdf(d: Dict[str, Any]) -> bytes:
    """Render an ISO text document as a Denplex-letterhead PDF."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
    from reportlab.lib import colors
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, topMargin=27*mm, bottomMargin=22*mm, leftMargin=14*mm, rightMargin=14*mm, title=d.get("title", "Document"))
    styles = getSampleStyleSheet()
    BLACK = colors.HexColor("#1A1A1A"); RED = colors.HexColor("#CC0000")
    body = ParagraphStyle("b", parent=styles["Normal"], fontName=_PDF_FONT_REGULAR, fontSize=9.5, leading=13, textColor=BLACK, spaceAfter=3)
    h_styles = {1: ParagraphStyle("h1", parent=body, fontName=_PDF_FONT_BOLD, fontSize=12, textColor=RED, spaceBefore=8, spaceAfter=3),
                2: ParagraphStyle("h2", parent=body, fontName=_PDF_FONT_BOLD, fontSize=10.5, textColor=RED, spaceBefore=6, spaceAfter=2),
                3: ParagraphStyle("h3", parent=body, fontName=_PDF_FONT_BOLD, fontSize=10, textColor=BLACK, spaceBefore=5, spaceAfter=2)}
    bullet = ParagraphStyle("bul", parent=body, leftIndent=10, bulletIndent=0)
    story = []
    story.append(Paragraph(d.get("title", "Document"), ParagraphStyle("t", parent=styles["Title"], fontSize=14, fontName=_PDF_FONT_BOLD, textColor=BLACK, alignment=1)))
    meta = " · ".join([x for x in [f"Doc No: {d.get('code')}" if d.get('code') else "", d.get("category", ""), f"Rev: {d.get('revision', 0)}"] if x])
    head = Table([[meta]], colWidths=[doc.width])
    head.setStyle(TableStyle([("FONT", (0,0), (-1,-1), _PDF_FONT_BOLD, 8), ("TEXTCOLOR", (0,0), (-1,-1), RED), ("BOTTOMPADDING", (0,0), (-1,-1), 6)]))
    story.append(head)
    for blk in _iso_blocks(d.get("html_content", "")):
        try:
            if blk[0] == "h":
                story.append(Paragraph(_iso_inline_to_rl(blk[2]), h_styles.get(blk[1], h_styles[2])))
            elif blk[0] == "p":
                story.append(Paragraph(_iso_inline_to_rl(blk[1]), body))
            elif blk[0] == "li":
                story.append(Paragraph("•&nbsp;&nbsp;" + _iso_inline_to_rl(blk[2]), bullet))
            elif blk[0] == "table":
                rows = blk[1]; cols = max((len(r) for r in rows), default=1)
                data = [[Paragraph(_iso_inline_to_rl(c), body) for c in (r + [""] * (cols - len(r)))] for r in rows]
                t = Table(data, colWidths=[doc.width / cols] * cols)
                t.setStyle(TableStyle([("GRID", (0,0), (-1,-1), 0.5, colors.HexColor("#CCCCCC")),
                    ("BACKGROUND", (0,0), (-1,0), colors.HexColor("#F0F0F0")), ("VALIGN", (0,0), (-1,-1), "TOP"),
                    ("LEFTPADDING", (0,0), (-1,-1), 4), ("RIGHTPADDING", (0,0), (-1,-1), 4), ("TOPPADDING", (0,0), (-1,-1), 3), ("BOTTOMPADDING", (0,0), (-1,-1), 3)]))
                story.append(Spacer(1, 2*mm)); story.append(t); story.append(Spacer(1, 2*mm))
        except Exception:
            continue
    doc.build(story, onFirstPage=_qc_header_footer, onLaterPages=_qc_header_footer)
    return buf.getvalue()

@api.post("/iso-documents")
async def create_iso_document(d: ISODocument, user=Depends(require_roles("admin", "manager", "qc", "trial"))):
    doc = d.model_dump(); doc["updated_at"] = now_iso()
    await db.iso_documents.insert_one(doc)
    return serialize(doc)

@api.post("/iso-documents/bulk")
async def bulk_iso_documents(body: ISODocBulkIn, user=Depends(require_roles("admin", "manager", "qc", "trial"))):
    if user.get("role") not in ("admin", "manager"):
        raise HTTPException(403, "Only admin/manager can bulk import")
    if body.replace_all:
        await db.iso_documents.delete_many({})
    n = 0
    for d in body.documents:
        doc = d.model_dump(); doc["updated_at"] = now_iso()
        # upsert by (code, scope, title) so re-seeding is idempotent
        key = {"scope": doc["scope"], "title": doc["title"]}
        if doc.get("code"): key = {"scope": doc["scope"], "code": doc["code"], "title": doc["title"]}
        existing = await db.iso_documents.find_one(key)
        if existing:
            doc["id"] = existing["id"]; doc["created_at"] = existing.get("created_at", doc["created_at"])
            await db.iso_documents.replace_one({"id": existing["id"]}, doc)
        else:
            await db.iso_documents.insert_one(doc)
        n += 1
    return {"imported": n}

@api.get("/iso-documents")
async def list_iso_documents(scope: Optional[str] = None, category: Optional[str] = None,
                             department: Optional[str] = None, status: Optional[str] = None,
                             user=Depends(get_current_user)):
    q = {}
    if scope: q["scope"] = scope
    if category: q["category"] = category
    if department: q["department"] = department
    if status: q["status"] = status
    cursor = db.iso_documents.find(q, {"_id": 0, "html_content": 0, "pending_html": 0, "history": 0}).sort([("category", 1), ("code", 1), ("title", 1)])
    return await cursor.to_list(5000)

@api.get("/iso-documents/{did}")
async def get_iso_document(did: str, user=Depends(get_current_user)):
    d = await db.iso_documents.find_one({"id": did}, {"_id": 0})
    if not d: raise HTTPException(404, "Document not found")
    return d

_ISO_APPROVERS = ("admin", "manager")

@api.put("/iso-documents/{did}")
async def update_iso_document(did: str, payload: Dict[str, Any], user=Depends(require_roles("admin", "manager", "qc"))):
    """Metadata edits apply immediately. Content (html_content) edits by admin/manager apply immediately
    and bump the revision; content edits by other roles are queued as pending_approval."""
    d = await db.iso_documents.find_one({"id": did})
    if not d: raise HTTPException(404, "Document not found")
    set_fields = {k: payload[k] for k in ("title", "code", "category", "scope", "department") if k in payload}
    set_fields["updated_at"] = now_iso()
    is_approver = user.get("role") in _ISO_APPROVERS
    if "html_content" in payload and payload["html_content"] != d.get("html_content"):
        if is_approver:
            hist = d.get("history", [])
            hist.append({"revision": d.get("revision", 0), "html_content": d.get("html_content", ""),
                         "updated_by": d.get("approved_by") or d.get("submitted_by") or "", "updated_at": d.get("updated_at", "")})
            set_fields.update({"html_content": payload["html_content"], "revision": int(d.get("revision", 0)) + 1,
                               "status": "approved", "approved_by": user.get("name") or user.get("email", ""),
                               "approved_at": now_iso(), "pending_html": None, "history": hist[-30:]})
        else:
            set_fields.update({"pending_html": payload["html_content"], "status": "pending_approval",
                               "submitted_by": user.get("name") or user.get("email", ""), "submitted_at": now_iso()})
    await db.iso_documents.update_one({"id": did}, {"$set": set_fields})
    return await db.iso_documents.find_one({"id": did}, {"_id": 0})

@api.post("/iso-documents/{did}/approve")
async def approve_iso_document(did: str, user=Depends(require_roles("admin", "manager"))):
    d = await db.iso_documents.find_one({"id": did})
    if not d: raise HTTPException(404, "Document not found")
    if not d.get("pending_html"): raise HTTPException(400, "No pending change to approve")
    hist = d.get("history", [])
    hist.append({"revision": d.get("revision", 0), "html_content": d.get("html_content", ""),
                 "updated_by": d.get("approved_by") or "", "updated_at": d.get("updated_at", "")})
    await db.iso_documents.update_one({"id": did}, {"$set": {
        "html_content": d["pending_html"], "revision": int(d.get("revision", 0)) + 1, "status": "approved",
        "pending_html": None, "approved_by": user.get("name") or user.get("email", ""),
        "approved_at": now_iso(), "updated_at": now_iso(), "history": hist[-30:]}})
    return await db.iso_documents.find_one({"id": did}, {"_id": 0})

@api.post("/iso-documents/{did}/reject")
async def reject_iso_document(did: str, user=Depends(require_roles("admin", "manager"))):
    d = await db.iso_documents.find_one({"id": did})
    if not d: raise HTTPException(404, "Document not found")
    await db.iso_documents.update_one({"id": did}, {"$set": {
        "pending_html": None, "status": "approved", "updated_at": now_iso()}})
    return {"ok": True}

@api.delete("/iso-documents/{did}")
async def delete_iso_document(did: str, user=Depends(require_roles("admin", "manager", "qc"))):
    doc = await db.iso_documents.find_one({"id": did}, {"_id": 0})
    await _recycle("iso_documents", "ISO Document", doc, user)
    await db.iso_documents.delete_one({"id": did})
    return {"ok": True}

@api.get("/iso-documents/{did}/docx")
async def iso_document_docx(did: str, user=Depends(get_current_user)):
    d = await db.iso_documents.find_one({"id": did}, {"_id": 0})
    if not d: raise HTTPException(404, "Document not found")
    data = build_iso_doc_docx(d)
    fn = (d.get("code") or d.get("title") or "document").replace("/", "-")
    return Response(content=data, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="{fn}.docx"'})

@api.get("/iso-documents/{did}/pdf")
async def iso_document_pdf(did: str, user=Depends(get_current_user)):
    d = await db.iso_documents.find_one({"id": did}, {"_id": 0})
    if not d: raise HTTPException(404, "Document not found")
    data = build_iso_doc_pdf(d)
    fn = (d.get("code") or d.get("title") or "document").replace("/", "-")
    return Response(content=data, media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{fn}.pdf"'})

@api.get("/iso-documents/{did}/file")
async def iso_document_file(did: str, user=Depends(get_current_user)):
    """Stream the original binary (register/annexure/EHS pdf) from Google Drive by source_drive_id."""
    d = await db.iso_documents.find_one({"id": did}, {"_id": 0})
    if not d: raise HTTPException(404, "Document not found")
    fid = d.get("source_drive_id")
    if not fid: raise HTTPException(404, "No original file linked")
    token = await _gdrive_access_token()
    async with httpx.AsyncClient(timeout=120) as cx:
        r = await cx.get(f"https://www.googleapis.com/drive/v3/files/{fid}",
            params={"alt": "media"}, headers={"Authorization": f"Bearer {token}"})
    if r.status_code >= 400:
        raise HTTPException(502, f"Drive download failed: {r.text[:120]}")
    fn = d.get("file_name") or (d.get("title") or "file")
    return Response(content=r.content, media_type=d.get("mime") or "application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{fn}"'})


# ==================== Registers (periodic data-entry forms: daily/weekly/monthly) ====================
# A generic, configurable register engine. Each RegisterTemplate defines columns; users add dated
# RegisterEntry rows (free data entry), exportable to Excel and Denplex-letterhead PDF.
class RegisterColumn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    key: str
    label: str
    # "customer" renders a typeahead against the Customer master (suggest-as-you-type, free text still allowed)
    # "supplier" renders a typeahead against the Supplier master (same behavior, points at /suppliers)
    # "suggest" renders a typeahead sourced from this column's own historical values in the register (no master, no forced pick)
    type: Literal["text", "number", "date", "select", "textarea", "customer", "supplier", "suggest"] = "text"
    options: List[str] = []

class RegisterTemplate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=new_id)
    code: Optional[str] = ""             # e.g. F/PRD/02
    name: str
    department: str = "General"
    frequency: Literal["daily", "weekly", "monthly", "quarterly", "yearly", "as_required"] = "as_required"
    description: Optional[str] = ""
    columns: List[RegisterColumn] = []
    active: bool = True
    created_at: str = Field(default_factory=now_iso)

class RegisterEntry(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=new_id)
    template_id: Optional[str] = ""      # taken from the URL path, not required in the body
    date: str = Field(default_factory=lambda: now_iso()[:10])
    data: Dict[str, Any] = {}
    created_by: Optional[str] = ""
    created_at: str = Field(default_factory=now_iso)
    updated_at: str = Field(default_factory=now_iso)

class RegisterBulkIn(BaseModel):
    templates: List[RegisterTemplate] = []
    replace_all: bool = False

class RegisterEntryBulkIn(BaseModel):
    entries: List[RegisterEntry] = []
    replace_all: bool = False           # wipe this register's existing entries first

@api.post("/registers")
async def create_register(t: RegisterTemplate, user=Depends(require_roles("admin", "manager"))):
    doc = t.model_dump(); await db.register_templates.insert_one(doc); return serialize(doc)

@api.post("/registers/bulk")
async def bulk_registers(body: RegisterBulkIn, user=Depends(require_roles("admin", "manager"))):
    if body.replace_all:
        await db.register_templates.delete_many({})
    n = 0
    for t in body.templates:
        doc = t.model_dump()
        existing = await db.register_templates.find_one({"name": doc["name"], "department": doc["department"]})
        if existing:
            doc["id"] = existing["id"]; doc["created_at"] = existing.get("created_at", doc["created_at"])
            await db.register_templates.replace_one({"id": existing["id"]}, doc)
        else:
            await db.register_templates.insert_one(doc)
        n += 1
    return {"imported": n}

@api.get("/registers")
async def list_registers(department: Optional[str] = None, user=Depends(get_current_user)):
    q = {}
    if department: q["department"] = department
    cur = db.register_templates.find(q, {"_id": 0}).sort([("department", 1), ("name", 1)])
    return await cur.to_list(2000)

@api.get("/registers/{tid}")
async def get_register(tid: str, user=Depends(get_current_user)):
    t = await db.register_templates.find_one({"id": tid}, {"_id": 0})
    if not t: raise HTTPException(404, "Register not found")
    return t

@api.put("/registers/{tid}")
async def update_register(tid: str, payload: Dict[str, Any], user=Depends(require_roles("admin", "manager"))):
    payload.pop("id", None); payload.pop("_id", None)
    await db.register_templates.update_one({"id": tid}, {"$set": payload})
    return await db.register_templates.find_one({"id": tid}, {"_id": 0})

@api.delete("/registers/{tid}")
async def delete_register(tid: str, user=Depends(require_roles("admin", "manager"))):
    doc = await db.register_templates.find_one({"id": tid}, {"_id": 0})
    if doc:
        entries = await db.register_entries.find({"template_id": tid}, {"_id": 0}).to_list(20000)
        doc["_entries_backup"] = entries   # keep entries with the snapshot so a restore brings data back
        await _recycle("register_templates", "Register", doc, user)
    await db.register_templates.delete_one({"id": tid})
    await db.register_entries.delete_many({"template_id": tid})
    return {"ok": True}

@api.get("/registers/{tid}/entries")
async def list_register_entries(tid: str, user=Depends(get_current_user)):
    cur = db.register_entries.find({"template_id": tid}, {"_id": 0}).sort([("date", -1), ("created_at", -1)])
    return await cur.to_list(20000)

@api.post("/registers/{tid}/entries")
async def create_register_entry(tid: str, e: RegisterEntry, user=Depends(require_roles("admin", "manager", "trial", "employee"))):
    t = await db.register_templates.find_one({"id": tid})
    if not t: raise HTTPException(404, "Register not found")
    doc = e.model_dump(); doc["template_id"] = tid
    doc["created_by"] = user.get("name") or user.get("email", "")
    await db.register_entries.insert_one(doc); return serialize(doc)

@api.post("/registers/{tid}/entries/bulk")
async def bulk_register_entries(tid: str, body: RegisterEntryBulkIn, user=Depends(require_roles("admin", "manager", "trial", "employee"))):
    """Insert many entries in one request (used for historical data import)."""
    t = await db.register_templates.find_one({"id": tid})
    if not t: raise HTTPException(404, "Register not found")
    if body.replace_all:
        await db.register_entries.delete_many({"template_id": tid})
    by = user.get("name") or user.get("email", "")
    docs = []
    for e in body.entries:
        d = e.model_dump(); d["template_id"] = tid; d["created_by"] = by
        docs.append(d)
    if docs:
        await db.register_entries.insert_many(docs)
    return {"imported": len(docs)}

@api.put("/registers/{tid}/entries/{eid}")
async def update_register_entry(tid: str, eid: str, payload: Dict[str, Any], user=Depends(require_roles("admin", "manager", "production", "qc"))):
    upd = {k: payload[k] for k in ("date", "data") if k in payload}
    upd["updated_at"] = now_iso()
    await db.register_entries.update_one({"id": eid, "template_id": tid}, {"$set": upd})
    return await db.register_entries.find_one({"id": eid}, {"_id": 0})

@api.delete("/registers/{tid}/entries/{eid}")
async def delete_register_entry(tid: str, eid: str, user=Depends(require_roles("admin", "manager", "production", "qc"))):
    await db.register_entries.delete_one({"id": eid, "template_id": tid})
    return {"ok": True}

async def _register_rows(tid: str):
    t = await db.register_templates.find_one({"id": tid}, {"_id": 0})
    if not t: raise HTTPException(404, "Register not found")
    entries = await db.register_entries.find({"template_id": tid}, {"_id": 0}).sort([("date", 1), ("created_at", 1)]).to_list(20000)
    cols = t.get("columns", [])
    return t, cols, entries

def _matches_date_range(date_val: str, date_from: str, date_to: str) -> bool:
    """Mirrors the frontend's matchesDateRange() so exports agree with the on-screen Sales-Invoice-style
    Date column filter (From/To range, applied on demand via Apply)."""
    if not date_from and not date_to:
        return True
    if not date_val:
        return False
    d = str(date_val)[:10]
    if date_from and d < date_from: return False
    if date_to and d > date_to: return False
    return True

def _filter_register_entries(cols, entries, location: str = "", date_from: str = "", date_to: str = "", q: str = "", extra: str = ""):
    """Apply the same filters the UI shows (location / date range / search / the auto-detected
    quick-filter selects like Machine or Operator) so an export reflects exactly what the user is looking
    at, not the whole register."""
    loc_col = next((c for c in cols if c.get("key") == "location" or str(c.get("label", "")).lower() == "location"), None)
    location = (location or "").strip(); date_from = (date_from or "").strip(); date_to = (date_to or "").strip(); q = (q or "").strip().lower()
    extra_filters = {}
    if extra:
        try: extra_filters = json.loads(extra) or {}
        except Exception: extra_filters = {}
    out = []
    for e in entries:
        data = e.get("data", {}) or {}
        if loc_col and location and str(data.get(loc_col.get("key"), "")).strip() != location:
            continue
        if extra_filters and any(str(data.get(k, "")).strip().lower() != str(v).strip().lower() for k, v in extra_filters.items()):
            continue
        if not _matches_date_range(e.get("date", ""), date_from, date_to):
            continue
        if q:
            hay = (str(e.get("date", "")) + " " + " ".join(str(data.get(c.get("key"), "")) for c in cols)).lower()
            if q not in hay:
                continue
        out.append(e)
    return out

@api.get("/registers/{tid}/export/xlsx")
async def register_export_xlsx(tid: str, location: str = "", date_from: str = "", date_to: str = "", q: str = "", extra: str = "", user=Depends(get_current_user)):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    t, cols, entries = await _register_rows(tid)
    entries = _filter_register_entries(cols, entries, location, date_from, date_to, q, extra)
    wb = Workbook(); ws = wb.active
    ws.title = re.sub(r"[\\/*?:\[\]]", "-", (t.get("code") or t.get("name") or "Register"))[:31]
    RED = "CC0000"; thin = Side(style="thin", color="CCCCCC"); border = Border(thin, thin, thin, thin)
    ncol = max(1, len(cols) + 1)
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=ncol)
    c = ws.cell(1, 1, "DENPLEX ENGINEERING COMPANY"); c.font = Font(bold=True, size=14, color=RED); c.alignment = Alignment(horizontal="center")
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=ncol)
    c = ws.cell(2, 1, f"{t.get('name','')}" + (f"   ·   Doc No: {t.get('code')}" if t.get("code") else "") + f"   ·   Frequency: {t.get('frequency','')}")
    c.font = Font(bold=True, size=10); c.alignment = Alignment(horizontal="center")
    hdr_row = 4
    headers = ["Date"] + [col.get("label", col.get("key", "")) for col in cols]
    for j, h in enumerate(headers, 1):
        cell = ws.cell(hdr_row, j, h); cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="1A1A1A"); cell.alignment = Alignment(horizontal="center", wrap_text=True); cell.border = border
    r = hdr_row + 1
    for e in entries:
        ws.cell(r, 1, (e.get("date") or "")[:10]).border = border
        for j, col in enumerate(cols, 2):
            ws.cell(r, j, e.get("data", {}).get(col.get("key"), "")).border = border
        r += 1
    for j in range(1, len(headers) + 1):
        ws.column_dimensions[ws.cell(hdr_row, j).column_letter].width = 20
    buf = BytesIO(); wb.save(buf)
    fn = (t.get("code") or t.get("name") or "register").replace("/", "-")
    return Response(content=buf.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{fn}.xlsx"'})

@api.get("/registers/{tid}/export/pdf")
async def register_export_pdf(tid: str, location: str = "", date_from: str = "", date_to: str = "", q: str = "", extra: str = "", user=Depends(get_current_user)):
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
    from reportlab.lib import colors
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    t, cols, entries = await _register_rows(tid)
    entries = _filter_register_entries(cols, entries, location, date_from, date_to, q, extra)  # was previously never applied — PDF export ignored all on-screen filters
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), topMargin=27*mm, bottomMargin=18*mm, leftMargin=10*mm, rightMargin=10*mm, title=t.get("name", "Register"))
    styles = getSampleStyleSheet()
    BLACK = colors.HexColor("#1A1A1A"); RED = colors.HexColor("#CC0000")
    cell = ParagraphStyle("c", parent=styles["Normal"], fontName=_PDF_FONT_REGULAR, fontSize=7.5, leading=9)
    hcell = ParagraphStyle("hc", parent=cell, fontName=_PDF_FONT_BOLD, textColor=colors.white)
    story = [Paragraph(t.get("name", "Register"), ParagraphStyle("t", parent=styles["Title"], fontSize=13, fontName=_PDF_FONT_BOLD, textColor=BLACK, alignment=1))]
    meta = " · ".join([x for x in [f"Doc No: {t.get('code')}" if t.get("code") else "", f"Dept: {t.get('department','')}", f"Frequency: {t.get('frequency','')}"] if x])
    story.append(Paragraph(meta, ParagraphStyle("m", parent=cell, fontName=_PDF_FONT_BOLD, textColor=RED, alignment=1, spaceAfter=4)))
    headers = ["Date"] + [c.get("label", c.get("key", "")) for c in cols]
    data = [[Paragraph(h, hcell) for h in headers]]
    for e in entries:
        row = [Paragraph((e.get("date") or "")[:10], cell)]
        for col in cols:
            row.append(Paragraph(str(e.get("data", {}).get(col.get("key"), "") or ""), cell))
        data.append(row)
    if len(data) == 1:
        data.append([Paragraph("No entries yet", cell)] + [Paragraph("", cell) for _ in cols])
    tbl = Table(data, colWidths=[doc.width / len(headers)] * len(headers), repeatRows=1)
    tbl.setStyle(TableStyle([("GRID", (0,0), (-1,-1), 0.4, colors.HexColor("#CCCCCC")),
        ("BACKGROUND", (0,0), (-1,0), colors.HexColor("#1A1A1A")), ("VALIGN", (0,0), (-1,-1), "TOP"),
        ("LEFTPADDING", (0,0), (-1,-1), 3), ("RIGHTPADDING", (0,0), (-1,-1), 3), ("TOPPADDING", (0,0), (-1,-1), 2), ("BOTTOMPADDING", (0,0), (-1,-1), 2),
        ("ROWBACKGROUNDS", (0,1), (-1,-1), [colors.white, colors.HexColor("#F7F7F7")])]))
    story.append(tbl)
    doc.build(story, onFirstPage=_qc_header_footer, onLaterPages=_qc_header_footer)
    fn = (t.get("code") or t.get("name") or "register").replace("/", "-")
    return Response(content=buf.getvalue(), media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{fn}.pdf"'})


def _hsn_tax_summary(lines: List[Dict[str, Any]], is_interstate: bool) -> List[Dict[str, Any]]:
    """Aggregate per-HSN tax breakup for the Tax Summary block."""
    bucket: Dict[str, Dict[str, float]] = {}
    for l in lines or []:
        hsn = str(l.get("hsn") or "")
        qty = float(l.get("qty", 0) or 0)
        rate = float(l.get("rate", 0) or 0)
        gst_rate = float(l.get("gst_rate", 0) or 0)
        taxable = qty * rate
        b = bucket.setdefault(hsn, {"taxable": 0.0, "cgst_amt": 0.0, "sgst_amt": 0.0, "igst_amt": 0.0, "cgst_rate": 0.0, "sgst_rate": 0.0, "igst_rate": 0.0})
        b["taxable"] += taxable
        if is_interstate:
            b["igst_rate"] = gst_rate
            b["igst_amt"] += taxable * gst_rate / 100
        else:
            b["cgst_rate"] = gst_rate / 2
            b["sgst_rate"] = gst_rate / 2
            b["cgst_amt"] += taxable * gst_rate / 200
            b["sgst_amt"] += taxable * gst_rate / 200
    rows = []
    for hsn, v in bucket.items():
        rows.append({"hsn": hsn, **v, "total_tax": v["cgst_amt"] + v["sgst_amt"] + v["igst_amt"]})
    return rows

def _clamp_mm(v, lo: float, hi: float, default: float) -> float:
    """Clamp a Settings-supplied logo width/height (mm) to a safe range so a bad value can
    never distort or blow out the PDF header layout. Falls back to `default` if missing/invalid."""
    try:
        v = float(v)
        if v <= 0:
            return default
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, v))

def _fmt_ddmmyyyy(s) -> str:
    """Normalize a date string (ISO 'YYYY-MM-DD', or already 'DD/MM/YYYY' etc — invoice data
    comes from both the ERP's own ISO dates and Vyapar-imported records in mixed formats) into
    a consistent 'DD-MM-YYYY' for printing. Returns the original string unparsed if it doesn't
    match any known format, so we never blank out a value we can't confidently reformat."""
    raw = str(s or "").strip()
    if not raw:
        return raw
    for cand in dict.fromkeys([raw, raw[:10]]):
        for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d", "%d %b %Y", "%d-%b-%Y", "%d %B %Y"):
            try:
                return datetime.strptime(cand, fmt).strftime("%d-%m-%Y")
            except ValueError:
                continue
    return raw

def _build_doc_pdf(title: str, code: str, party_label: str, party_name: str, date_s: str,
                   lines: List[Dict[str, Any]], totals: Dict[str, float], gst_breakup: Optional[Dict[str, float]] = None,
                   company: Optional[Dict[str, Any]] = None, notes: str = "",
                   tpl: Optional[Dict[str, Any]] = None,
                   party_extra: Optional[Dict[str, Any]] = None,
                   ship_to: Optional[Dict[str, Any]] = None,
                   doc_meta: Optional[Dict[str, Any]] = None,
                   copy_label: str = "ORIGINAL FOR RECIPIENT",
                   bill_from: Optional[Dict[str, Any]] = None,
                   ship_from: Optional[Dict[str, Any]] = None) -> bytes:
    """Tax-invoice/quotation/PO PDF — Denplex Red+Black branded.
    `tpl` overrides which sections are visible (defaults to all-on).
    `party_extra` carries gstin/phone/state/address for the Bill-To party.
    `ship_to` is an optional shipping address dict.
    `doc_meta` may contain {due_date, place_of_supply, payment_mode, time}.
    """
    from reportlab.platypus import Image as RLImage
    tpl = tpl or {}
    # Compact preset turns off heavy blocks by default; user toggles still win.
    _COMPACT_OFF_BY_DEFAULT = {"show_tax_summary", "show_bank_details", "show_upi_qr",
                                "show_signatory_image", "show_description", "show_terms"}
    _style_default = (tpl.get("template_style") or "standard").lower()
    def show(k: str, default: bool = True) -> bool:
        v = tpl.get(k)
        if v is None and _style_default == "compact" and k in _COMPACT_OFF_BY_DEFAULT:
            return False
        return default if v is None else bool(v)
    party_extra = party_extra or {}
    doc_meta = doc_meta or {}
    company = company or {}
    is_interstate = bool((doc_meta or {}).get("is_interstate")) or bool(gst_breakup and gst_breakup.get("igst"))
    _taxable_doc = ((doc_meta or {}).get("invoice_type", "gst") == "gst")   # non_gst / export → no GST blocks

    def _hex_or(v, default):
        """Parse a Settings-supplied hex color string ('#rrggbb' or '#rgb'); fall back to the
        built-in default on anything missing/invalid so a bad value can never break the PDF."""
        try:
            if isinstance(v, str) and v.strip().startswith("#") and len(v.strip()) in (4, 7):
                return colors.HexColor(v.strip())
        except Exception:
            pass
        return default

    # Font colors — editable in Settings > Invoice Template > Template Editor. RED doubles as
    # the "accent" color (Grand Total highlight, and _accent below for modern/compact presets).
    RED = _hex_or(tpl.get("color_accent"), colors.HexColor("#DC2626"))
    BLACK = _hex_or(tpl.get("color_heading"), colors.HexColor("#0A0A0A"))
    # Body text: everything that is not a heading — party addresses, item descriptions, terms,
    # bank details. Was slate-700 (#334155), which reads as blue-grey and prints washed out on a
    # mono laser; a posted invoice was noticeably harder to read than the company name above it.
    # Now the same near-black as the headings, so all text on the document prints at one solid
    # weight. NOTE: a colour saved in Settings > Invoice Template overrides this default.
    INK = _hex_or(tpl.get("color_body"), colors.HexColor("#0A0A0A"))
    # Near-black, not slate. #475569 looks fine on a screen and prints washed out at 7pt on an
    # office laser — addresses and footers were hard to read on a posted invoice. Kept a shade
    # off pure black so there is still a hierarchy against the headings.
    GREY = colors.HexColor("#1A1A1A")
    LIGHTGREY = colors.HexColor("#F4F6F8")
    BORDER = colors.HexColor("#D7DEE7")

    # ---- Style preset (standard / compact / modern) ----
    style_preset = (tpl.get("template_style") or "standard").lower()
    _custom_accent = tpl.get("color_accent")  # explicit user choice overrides every preset's own accent
    if style_preset == "compact":
        _margin = 6*mm; _body = 7.5; _title_sz = 16; _company_sz = 12; _border_w = 0.4
        _accent = RED if _custom_accent else colors.HexColor("#475569")  # slate grey accent
    elif style_preset == "modern":
        _margin = 14*mm; _body = 9.0; _title_sz = 22; _company_sz = 14; _border_w = 0.0  # no full borders
        _accent = RED if _custom_accent else colors.HexColor("#1E293B")  # near-black accent
    else:  # standard — kept deliberately light/subtle
        _margin = 10*mm; _body = 7.5; _title_sz = 13.5; _company_sz = 11; _border_w = 0.4
        _accent = RED

    # Pick fonts: the company's chosen font_family (Settings > Invoice Template > Font) if
    # available on this host, else the process-wide default resolved at startup.
    _FONT, _FONT_B = _font_for_invoice((company or {}).get("font_family"))
    _TITLE_FONT = _FONT_B if style_preset != "modern" else (_FONT_B)  # serif if available later

    buf = io.BytesIO()
    page_size = A4
    _base_top_margin = max(_margin - 2*mm, 6*mm)
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("ttl", parent=styles["Heading1"], fontName=_TITLE_FONT,
                                 fontSize=_title_sz, textColor=BLACK, leading=_title_sz+2,
                                 alignment=(0 if style_preset == "modern" else 1), spaceAfter=0)
    h2_style = ParagraphStyle("h2", parent=styles["Heading2"], fontName=_FONT_B,
                              fontSize=14, textColor=BLACK, leading=16, spaceAfter=0)
    small = ParagraphStyle("sm", parent=styles["Normal"], fontName=_FONT,
                           fontSize=_body, textColor=INK, leading=_body+2.5)
    smallb = ParagraphStyle("smb", parent=small, fontName=_FONT_B)
    tiny = ParagraphStyle("ti", parent=styles["Normal"], fontName=_FONT,
                          fontSize=max(_body-1, 6.5), textColor=GREY, leading=max(_body, 8.5))
    box_label = ParagraphStyle("bl", parent=smallb, fontSize=_body+0.5, textColor=BLACK)
    copy_lbl = ParagraphStyle("cl", parent=small, fontSize=_body-0.5, textColor=GREY, alignment=2)
    flow = []

    # Modern style: render an accent line under title later
    _is_modern = (style_preset == "modern")
    _is_compact = (style_preset == "compact")

    # ---------- Page header (repeats identically on every page — see _draw_repeating_header
    # below). Built into `_page_header_flow` instead of `flow` so it isn't drawn twice; the
    # rest of the document (Bill To onward) just continues flowing under it on every page. ----------
    _page_header_flow = []
    if show("print_original_duplicate") and copy_label:
        _page_header_flow.append(Paragraph(copy_label.upper(), copy_lbl))

    # ---------- Title ----------
    _page_header_flow.append(Paragraph(f"<b>{title}</b>", title_style))
    if _is_modern:
        # Accent line beneath the title
        from reportlab.platypus import HRFlowable
        _page_header_flow.append(HRFlowable(width="100%", thickness=1.2, color=_accent, spaceBefore=1, spaceAfter=2))
    else:
        _page_header_flow.append(Spacer(1, 1.5*mm))

    # ---------- Company header card ----------
    logo_cell = ""
    if show("show_company_logo"):
        logo_path = str(ROOT_DIR / "logo.png")
        try:
            _denplex_lw = _clamp_mm(company.get("denplex_logo_width_mm"), 10, 35, 22)
            _denplex_lh = _clamp_mm(company.get("denplex_logo_height_mm"), 10, 35, 18.9)
            logo_cell = RLImage(logo_path, width=_denplex_lw*mm, height=_denplex_lh*mm)
        except Exception:
            logo_cell = Paragraph("<b>DENPLEX</b>", h2_style)
    # Optional ISO/certification logo — prints to the right of the address once uploaded in
    # Settings > Invoice Template. Width/height come from Settings, clamped to a safe range.
    iso_cell = None
    if show("show_iso_logo") and company.get("iso_logo_b64"):
        try:
            _iso_raw = company["iso_logo_b64"]
            if isinstance(_iso_raw, str) and _iso_raw.startswith("data:") and "," in _iso_raw:
                _iso_raw = _iso_raw.split(",", 1)[1]
            _iso_bytes = base64.b64decode(_iso_raw)
            _iso_w = _clamp_mm(company.get("iso_logo_width_mm"), 10, 30, 18)
            _iso_h = _clamp_mm(company.get("iso_logo_height_mm"), 10, 30, 18)
            iso_cell = RLImage(io.BytesIO(_iso_bytes), width=_iso_w*mm, height=_iso_h*mm)
        except Exception:
            iso_cell = None
    company_lines = [Paragraph(f"<font size=11><b>{company.get('company_name','Denplex Engineering Company')}</b></font>", smallb)]
    if show("show_company_udyam") and company.get("company_udyam"):
        company_lines.append(Spacer(1, 1.5*mm))
        # No inline colour: the `tiny` style supplies it, like every other line on the document.
        # This used to hardcode color='#475569', which beat the paragraph style and survived every
        # attempt to darken the PDF — it is why this line stayed grey after INK went near-black.
        company_lines.append(Paragraph(f"<font size=8>UDYAM REGISTRATION NUMBER - <b>{company['company_udyam']}</b></font>", tiny))
        company_lines.append(Spacer(1, 1*mm))
    # Multi-unit address takes priority; fall back to single company_address
    _units = company.get("company_units") or []
    if show("show_company_address"):
        if _units and isinstance(_units, list):
            for u in _units:
                if not isinstance(u, dict): continue
                u_name = (u.get("name") or "").strip()
                u_addr = (u.get("address") or "").strip()
                if not (u_name or u_addr):
                    continue
                if u_name:
                    company_lines.append(Paragraph(f"<b>{u_name}:</b> {u_addr}", tiny))
                else:
                    company_lines.append(Paragraph(u_addr, tiny))
        elif company.get("company_address"):
            company_lines.append(Paragraph(company["company_address"], tiny))
    # Phone + Email + State row
    contact_bits = []
    if show("show_company_phone") and company.get("company_phone"):
        contact_bits.append(f"<b>Phone:</b> {company['company_phone']}")
    if show("show_company_gstin") and company.get("company_gstin"):
        contact_bits.append(f"<b>GSTIN:</b> {company['company_gstin']}")
    if contact_bits:
        company_lines.append(Paragraph(" &nbsp;&nbsp; ".join(contact_bits), tiny))
    contact2 = []
    if show("show_company_email") and company.get("company_email"):
        contact2.append(f"<b>Email:</b> {company['company_email']}")
    if company.get("company_state"):
        contact2.append(f"<b>State:</b> {company['company_state']}")
    if contact2:
        company_lines.append(Paragraph(" &nbsp;&nbsp; ".join(contact2), tiny))

    if iso_cell is not None:
        header_tbl = Table([[logo_cell, company_lines, iso_cell]], colWidths=[28*mm, 136*mm, 26*mm])
    else:
        header_tbl = Table([[logo_cell, company_lines]], colWidths=[28*mm, 162*mm])
    header_tbl.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ALIGN", (-1, 0), (-1, -1), "CENTER"),
        ("BOX", (0, 0), (-1, -1), _border_w, BORDER) if _border_w > 0 else
        ("LINEBELOW", (0, 0), (-1, -1), 0.5, BORDER),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    _page_header_flow.append(header_tbl)
    _page_header_flow.append(Spacer(1, 3*mm))

    # ---------- Document + repeating page header ----------
    # The header above (title + company card) is measured once and redrawn on the canvas at
    # the top of every page via onFirstPage/onLaterPages, so a multi-page invoice repeats the
    # same letterhead on page 2, 3, etc. instead of leaving continuation pages bare. The main
    # `flow` (Bill To onward) then just continues under it — topMargin is grown by the header's
    # measured height so the body Frame never overlaps it, on every page uniformly.
    _content_width = page_size[0] - 2*_margin
    _header_total_h = 0.0
    for _hf in _page_header_flow:
        try:
            _, _fh = _hf.wrap(_content_width, page_size[1])
            _header_total_h += _fh
        except Exception:
            pass

    def _draw_repeating_header(canvas, _doc):
        canvas.saveState()
        y = page_size[1] - _base_top_margin
        for _hf in _page_header_flow:
            try:
                _, _fh = _hf.wrap(_content_width, page_size[1])
                _hf.drawOn(canvas, _margin, y - _fh)
                y -= _fh
            except Exception:
                pass
        # Page number — only meaningful now that content can genuinely span multiple pages.
        canvas.setFont(_FONT, 7)
        canvas.setFillColor(GREY)
        canvas.drawRightString(page_size[0] - _margin, _margin/2.0, f"Page {canvas.getPageNumber()}")
        canvas.restoreState()

    # Explicit PDF metadata — without this, some viewers (Chrome's built-in PDF viewer,
    # Windows/macOS file previews) show the document as "anonymous"/untitled since reportlab
    # doesn't set a default Title/Author on its own.
    _doc_display_title = f"{title} {code}".strip() if code else title
    _doc_author = (company or {}).get("company_name") or "Denplex Engineering Company"
    doc = SimpleDocTemplate(buf, pagesize=page_size,
                            rightMargin=_margin, leftMargin=_margin,
                            topMargin=_base_top_margin + _header_total_h,
                            bottomMargin=_margin,
                            title=_doc_display_title, author=_doc_author,
                            creator="Denplex ERP", subject=_doc_display_title)

    # ---------- e-Invoice IRN + signed QR (shown at top when present) ----------
    if doc_meta.get("irn"):
        qr_cell = Paragraph("", tiny)
        try:
            import qrcode as _qr
            _qimg = _qr.make(doc_meta.get("signed_qr") or doc_meta.get("irn"))
            _bio = io.BytesIO(); _qimg.save(_bio, format="PNG"); _bio.seek(0)
            qr_cell = RLImage(_bio, width=20*mm, height=20*mm)
        except Exception:
            qr_cell = Paragraph("", tiny)
        einv_txt = [Paragraph("<b>e-Invoice</b>", smallb), Paragraph(f"IRN: {doc_meta['irn']}", tiny)]
        if doc_meta.get("ack_no"):
            einv_txt.append(Paragraph(f"Ack No: {doc_meta['ack_no']} &nbsp; Ack Date: {doc_meta.get('ack_date','')}", tiny))
        einv_tbl = Table([[einv_txt, qr_cell]], colWidths=[160*mm, 30*mm])
        einv_tbl.setStyle(TableStyle([("VALIGN", (0,0), (-1,-1), "TOP"), ("BOX", (0,0), (-1,-1), 0.5, BORDER),
            ("ALIGN", (1,0), (1,-1), "RIGHT"), ("LEFTPADDING", (0,0), (-1,-1), 6), ("RIGHTPADDING", (0,0), (-1,-1), 6),
            ("TOPPADDING", (0,0), (-1,-1), 4), ("BOTTOMPADDING", (0,0), (-1,-1), 4)]))
        flow.append(einv_tbl)

    # ---------- Bill To / Invoice Details (two-column box) ----------
    # Slightly looser line spacing than the default `tiny` style so multi-line addresses
    # don't look cramped underneath the (bold) party name.
    tiny_addr = ParagraphStyle("tiAddr", parent=tiny, leading=tiny.leading + 1.5)
    bill_lines = [Paragraph(f"<b>{party_label}:</b>", box_label),
                  Paragraph(f"<font size=10><b>{party_name}</b></font>", smallb)]
    if party_extra.get("address"):
        bill_lines.append(Spacer(1, 1*mm))
        bill_lines.append(Paragraph(party_extra["address"], tiny_addr))
    if party_extra.get("phone"):   bill_lines.append(Paragraph(f"Contact No.: <b>{party_extra['phone']}</b>", tiny))
    if party_extra.get("gstin"):   bill_lines.append(Paragraph(f"GSTIN: <b>{party_extra['gstin']}</b>", tiny))
    if party_extra.get("state"):   bill_lines.append(Paragraph(f"State: <b>{party_extra['state']}</b>", tiny))

    # The right-hand meta box's noun ("Invoice", "Order", "Bill", ...) used to come from
    # title.split()[0] — which mangled two-word titles like "Tax Invoice" -> "Tax Details:" /
    # "Tax No.:" instead of "Invoice Details:" / "Invoice No.:". Map known titles explicitly;
    # fall back to the title's last word (still better than the first for "Purchase Order" ->
    # "Order", "Purchase Bill" -> "Bill", etc.) for any doc type not listed.
    _DOC_NOUN = {
        "Tax Invoice": "Invoice", "Export Invoice": "Invoice", "Bill of Supply": "Invoice",
        "Proforma Invoice": "Invoice", "Purchase Order": "Order", "Purchase Bill": "Bill",
        "Sale Order": "Order", "Delivery Challan": "Challan", "Credit Note": "Note",
    }
    _doc_noun = _DOC_NOUN.get(title, title.split()[-1] if title.split() else title)

    # 2-column meta: main fields on left, PO/purchaser on right
    meta_main = [Paragraph(f"<b>{_doc_noun} Details:</b>", box_label),
                 Paragraph(f"{_doc_noun} No.: <b>{code}</b>", smallb),
                 Paragraph(f"{_doc_noun} Date: <b>{_fmt_ddmmyyyy(date_s)}</b>", smallb)]
    if show("show_due_date") and doc_meta.get("due_date"):
        meta_main.append(Paragraph(f"{_doc_noun} Due Date: <b>{_fmt_ddmmyyyy(doc_meta['due_date'])}</b>", smallb))
    if show("show_place_of_supply") and doc_meta.get("place_of_supply"):
        meta_main.append(Paragraph(f"Place of Supply: <b>{doc_meta['place_of_supply']}</b>", smallb))
    if doc_meta.get("eway_bill_no"):
        meta_main.append(Paragraph(f"E-Way Bill No: <b>{doc_meta['eway_bill_no']}</b>", smallb))
    for _cfn, _cfv in (doc_meta.get("custom_fields") or {}).items():
        if str(_cfv or "").strip():
            meta_main.append(Paragraph(f"{_cfn}: <b>{_cfv}</b>", smallb))
    meta_po = []
    if show("show_po_meta"):
        if doc_meta.get("po_date"):
            meta_po.append(Paragraph(f"PO Date: <b>{doc_meta['po_date']}</b>", smallb))
        if doc_meta.get("po_number") or doc_meta.get("po_no"):
            meta_po.append(Paragraph(f"PO No: <b>{doc_meta.get('po_number') or doc_meta.get('po_no')}</b>", smallb))
        # Purchaser Details get their own sub-heading, separate from PO Date/No above, so
        # they read as a distinct block rather than being buried in the PO meta.
        _purch_bits = []
        if doc_meta.get("purchaser_name"):
            _purch_bits.append(Paragraph(f"Name: <b>{doc_meta['purchaser_name']}</b>", smallb))
        if doc_meta.get("purchaser_phone"):
            _purch_bits.append(Paragraph(f"Phone: <b>{doc_meta['purchaser_phone']}</b>", smallb))
        if _purch_bits:
            if meta_po:
                meta_po.append(Spacer(1, 1.5*mm))
            meta_po.append(Paragraph("<b>Purchaser Details:</b>", box_label))
            meta_po.extend(_purch_bits)
    # Compose meta_lines: either flat list or nested 2-column table when PO meta is present
    if meta_po:
        meta_inner = Table([[meta_main, meta_po]], colWidths=[46*mm, 47*mm])
        meta_inner.setStyle(TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 0),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
        ]))
        meta_lines = [meta_inner]
    else:
        meta_lines = meta_main

    _billto_w = _clamp_mm(tpl.get("billto_split_mm"), 70, 130, 95) * mm
    bd_tbl = Table([[bill_lines, meta_lines]], colWidths=[_billto_w, 190*mm - _billto_w])
    bd_tbl.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BOX", (0, 0), (-1, -1), 0.75, BORDER),
        ("LINEAFTER", (0, 0), (0, -1), 0.5, BORDER),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    flow.append(bd_tbl)

    # ---------- Ship To ----------
    if show("show_ship_to") and ship_to and (ship_to.get("name") or ship_to.get("address")):
        ship_block = [Paragraph("<b>Ship To:</b>", box_label),
                      Paragraph(ship_to.get("name", ""), smallb)]
        if ship_to.get("address"):
            ship_block.append(Paragraph(ship_to["address"], tiny))
        ship_tbl = Table([[ship_block]], colWidths=[190*mm])
        ship_tbl.setStyle(TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("BOX", (0, 0), (-1, -1), 0.75, BORDER),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]))
        flow.append(ship_tbl)

    # ---------- Bill From / Ship From (purchase docs or multi-unit shipments) ----------
    def _addr_block(label, payload):
        block = [Paragraph(f"<b>{label}:</b>", box_label),
                 Paragraph(payload.get("name", ""), smallb)]
        if payload.get("address"):
            block.append(Paragraph(payload["address"], tiny))
        tbl = Table([[block]], colWidths=[190*mm])
        tbl.setStyle(TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("BOX", (0, 0), (-1, -1), 0.75, BORDER),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]))
        return tbl
    if show("show_bill_from", False) and bill_from and (bill_from.get("name") or bill_from.get("address")):
        flow.append(_addr_block("Bill From", bill_from))
    if show("show_ship_from", False) and ship_from and (ship_from.get("name") or ship_from.get("address")):
        flow.append(_addr_block("Ship From", ship_from))

    # ---------- Line items ----------
    show_hsn = show("show_hsn_column")
    # Smart-show columns: explicit toggle wins; else auto-detect data presence
    def _resolve_show(toggle_name, predicate, default_when_no_data=False):
        explicit = tpl.get(toggle_name)
        if explicit is not None:
            return bool(explicit)
        any_data = any(predicate(l) for l in (lines or []))
        return any_data if any_data else default_when_no_data
    show_code = _resolve_show("show_item_code_column", lambda l: l.get("item_code") or l.get("code"))
    show_unit = _resolve_show("show_unit_column", lambda l: l.get("unit"), default_when_no_data=True)
    show_disc = _resolve_show("show_discount_column", lambda l: float(l.get("discount_amount") or 0) > 0 or float(l.get("discount_pct") or 0) > 0)
    show_inline_gst = bool(tpl.get("show_inline_gst_column"))  # default off — GST shown only in Tax Summary
    # "Item name" and "Amount" widths are Template Editor-adjustable; every other column is
    # fixed. To guarantee the row can never overflow the page regardless of which optional
    # columns happen to be showing, the two adjustable widths are scaled down together if the
    # user's requested sum doesn't fit what's actually left over.
    _fixed_col_w = 7*mm + 14*mm + 22*mm  # "#" + Qty + Price/Unit (always shown)
    if show_code: _fixed_col_w += 22*mm
    if show_hsn: _fixed_col_w += 18*mm
    if show_unit: _fixed_col_w += 14*mm
    if show_disc: _fixed_col_w += 22*mm
    if show_inline_gst: _fixed_col_w += 22*mm
    _flex_budget = max((page_size[0] - 2*_margin) - _fixed_col_w, 40*mm)
    _name_w = _clamp_mm(tpl.get("item_col_name_mm"), 30, 100, 56) * mm
    _amount_w = _clamp_mm(tpl.get("item_col_amount_mm"), 16, 40, 24) * mm
    if _name_w + _amount_w > _flex_budget:
        _scale = _flex_budget / (_name_w + _amount_w)
        _name_w *= _scale
        _amount_w *= _scale

    # Default columns: # | Item name | Item Code | HSN/SAC | Qty | Unit | Price/Unit | Amount
    cols = ["#", "Item name"]
    widths = [7*mm, _name_w]
    if show_code:
        cols.append("Item Code"); widths.append(22*mm)
    if show_hsn:
        cols.append("HSN/SAC"); widths.append(18*mm)
    cols.append("Qty"); widths.append(14*mm)
    if show_unit:
        cols.append("Unit"); widths.append(14*mm)
    cols.append("Price/Unit"); widths.append(22*mm)
    if show_disc:
        cols.append("Discount"); widths.append(22*mm)
    if show_inline_gst:
        cols.append("GST"); widths.append(22*mm)
    cols.append("Amount"); widths.append(_amount_w)

    data = [cols]
    subtotal = 0.0; total_discount = 0.0; total_gst = 0.0; total_amount = 0.0
    for i, l in enumerate(lines or [], 1):
        qty = float(l.get("qty", 0) or 0)
        rate = float(l.get("rate", 0) or 0)
        disc_amt = float(l.get("discount_amount") or 0)
        disc_pct = float(l.get("discount_pct") or 0)
        # If percent provided, derive amount; else, percent for display
        gross = qty * rate
        if disc_amt == 0 and disc_pct:
            disc_amt = gross * disc_pct / 100
        net = max(gross - disc_amt, 0)
        gst_rate = float(l.get("gst_rate", 0) or 0)
        gst_amt = net * gst_rate / 100
        # Amount = net (qty*rate - disc). GST captured separately in Tax Summary.
        # When inline GST column is on, Amount = net + GST (optional behavior).
        amt_display = (net + gst_amt) if tpl.get("show_inline_gst_column") else net
        subtotal += gross
        total_discount += disc_amt
        total_gst += gst_amt
        total_amount += amt_display
        row = [str(i), Paragraph(l.get("description", ""), small)]
        if show_code:
            row.append(str(l.get("item_code") or l.get("code") or ""))
        if show_hsn:
            row.append(str(l.get("hsn") or ""))
        row.append(f"{qty:g}")
        if show_unit:
            row.append(str(l.get("unit") or "Nos"))
        row.append(f"₹ {rate:,.2f}")
        if show_disc:
            row.append(f"₹ {disc_amt:,.2f} ({disc_pct:g}%)" if disc_amt else "—")
        if show_inline_gst:
            row.append(f"₹ {gst_amt:,.2f} ({gst_rate:g}%)" if gst_amt else "—")
        row.append(f"₹ {amt_display:,.2f}")
        data.append(row)
    # Total row
    tot_row = ["", Paragraph("<b>Total</b>", smallb)]
    if show_code: tot_row.append("")
    if show_hsn: tot_row.append("")
    tot_row.append(f"{sum(float(l.get('qty',0) or 0) for l in (lines or [])):g}")
    if show_unit: tot_row.append("")
    tot_row.append("")  # Price/Unit total cell — left blank
    if show_disc: tot_row.append(f"₹ {total_discount:,.2f}" if total_discount else "")
    if show_inline_gst: tot_row.append(f"₹ {total_gst:,.2f}")
    tot_row.append(f"₹ {total_amount:,.2f}")
    data.append(tot_row)

    tbl = Table(data, colWidths=widths, repeatRows=1)
    style = [
        ("BACKGROUND", (0, 0), (-1, 0), LIGHTGREY),
        ("FONTNAME", (0, 0), (-1, 0), _PDF_FONT_BOLD),
        ("FONTSIZE", (0, 0), (-1, -1), 8.0),
        ("TEXTCOLOR", (0, 0), (-1, -1), INK),
        ("ALIGN", (0, 0), (0, -1), "CENTER"),
        ("ALIGN", (2 if show_hsn else 2, 0), (-1, -1), "RIGHT"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("GRID", (0, 0), (-1, -1), 0.4, BORDER),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        # Total row
        ("BACKGROUND", (0, -1), (-1, -1), LIGHTGREY),
        ("FONTNAME", (0, -1), (-1, -1), _PDF_FONT_BOLD),
        ("LINEABOVE", (0, -1), (-1, -1), 0.8, BLACK),
    ]
    tbl.setStyle(TableStyle(style))
    flow.append(tbl)

    # ---------- Tax Summary + Totals sidebar ----------
    bottom_left_blocks = []
    if show("show_tax_summary") and (lines or []) and _taxable_doc:
        rows = _hsn_tax_summary(lines or [], is_interstate)
        if rows:
            if is_interstate:
                hdr = ["HSN/SAC", "Taxable Amount", "IGST Rate", "IGST Amount", "Total Tax Amount"]
                t_data = [hdr]
                ct = 0; gt_taxable = 0; gt_total_tax = 0
                for r in rows:
                    gt_taxable += r["taxable"]; ct += r["igst_amt"]; gt_total_tax += r["total_tax"]
                    t_data.append([r["hsn"] or "—", f"₹ {r['taxable']:,.2f}", f"{r['igst_rate']:g}%", f"₹ {r['igst_amt']:,.2f}", f"₹ {r['total_tax']:,.2f}"])
                t_data.append(["Total", f"₹ {gt_taxable:,.2f}", "", f"₹ {ct:,.2f}", f"₹ {gt_total_tax:,.2f}"])
                # Widths must sum to <=125mm (the left column of the Tax Summary / Totals
                # sidebar split below) — Taxable/Amount columns widened vs. the old
                # [22,28,18,28,30]=126mm (itself already 1mm over) to stop values overflowing
                # their cell border, borrowed from the Rate column which only ever holds "18%".
                widths_ts = [20*mm, 32*mm, 14*mm, 28*mm, 28*mm]
            else:
                # Nested header: HSN/SAC | Taxable | CGST(Rate|Amt) | SGST(Rate|Amt) | Total Tax
                hdr1 = ["HSN/SAC", "Taxable Amount (₹)", "CGST", "", "SGST", "", "Total Tax (₹)"]
                hdr2 = ["", "", "Rate (%)", "Amt (₹)", "Rate (%)", "Amt (₹)", ""]
                t_data = [hdr1, hdr2]
                gt_taxable=0; gt_c=0; gt_s=0; gt_total_tax=0
                for r in rows:
                    gt_taxable += r["taxable"]; gt_c += r["cgst_amt"]; gt_s += r["sgst_amt"]; gt_total_tax += r["total_tax"]
                    t_data.append([r["hsn"] or "—", f"{r['taxable']:,.2f}", f"{r['cgst_rate']:g}", f"{r['cgst_amt']:,.2f}", f"{r['sgst_rate']:g}", f"{r['sgst_amt']:,.2f}", f"{r['total_tax']:,.2f}"])
                t_data.append(["Total", f"{gt_taxable:,.2f}", "", f"{gt_c:,.2f}", "", f"{gt_s:,.2f}", f"{gt_total_tax:,.2f}"])
                # Widths must sum to <=125mm (the left column of the Tax Summary / Totals
                # sidebar split below) — Taxable Amount widened vs. the old
                # [18,24,12,18,12,18,20]=122mm to stop it overflowing its cell border,
                # borrowed from the Rate(%) columns which only ever hold "9" or similar.
                widths_ts = [16*mm, 30*mm, 9*mm, 20*mm, 9*mm, 20*mm, 18*mm]
            ts = Table(t_data, colWidths=widths_ts)
            ts_style = [
                ("BACKGROUND", (0,0), (-1,1), LIGHTGREY) if not is_interstate else ("BACKGROUND", (0,0), (-1,0), LIGHTGREY),
                ("FONTNAME", (0,0), (-1, 1 if not is_interstate else 0), _PDF_FONT_BOLD),
                ("FONTNAME", (0,0), (-1,-1), _PDF_FONT_REGULAR),
                ("FONTSIZE", (0,0), (-1,-1), 7.5),
                ("ALIGN", (1,0), (-1,-1), "CENTER"),
                ("ALIGN", (0,0), (0,-1), "LEFT"),
                ("VALIGN", (0,0), (-1,-1), "MIDDLE"),
                ("GRID", (0,0), (-1,-1), 0.4, BORDER),
                ("BACKGROUND", (0,-1), (-1,-1), LIGHTGREY),
                ("FONTNAME", (0,-1), (-1,-1), _PDF_FONT_BOLD),
                ("TOPPADDING", (0,0), (-1,-1), 3),
                ("BOTTOMPADDING", (0,0), (-1,-1), 3),
                ("LEFTPADDING", (0,0), (-1,-1), 3),
                ("RIGHTPADDING", (0,0), (-1,-1), 3),
            ]
            # For intrastate, span the nested headers
            if not is_interstate:
                ts_style += [
                    ("SPAN", (0,0), (0,1)),    # HSN/SAC
                    ("SPAN", (1,0), (1,1)),    # Taxable Amount
                    ("SPAN", (2,0), (3,0)),    # CGST (Rate+Amt)
                    ("SPAN", (4,0), (5,0)),    # SGST (Rate+Amt)
                    ("SPAN", (6,0), (6,1)),    # Total Tax
                ]
            ts.setStyle(TableStyle(ts_style))
            bottom_left_blocks.append(Paragraph("<b>Tax Summary:</b>", smallb))
            bottom_left_blocks.append(ts)

    # Totals sidebar — single "Tax (X%)" line by default; can split via toggle
    sidebar = []
    if show("show_totals_sidebar"):
        sd = []
        # Sub Total = sum of nets — same as total_amount when inline GST off
        st_value = (subtotal - total_discount) if not tpl.get("show_inline_gst_column") else (subtotal - total_discount + total_gst)
        sd.append(["Sub Total", f"₹ {st_value:,.2f}"])
        if total_discount:
            sd.append(["Discount", f"₹ {total_discount:,.2f}"])
        _split_tax = bool(tpl.get("show_split_tax_in_sidebar"))  # default off (combined Tax line)
        if not _taxable_doc:
            pass  # non-GST / export invoice: no tax line in totals
        elif _split_tax:
            if is_interstate:
                sd.append(["IGST", f"₹ {(gst_breakup or {}).get('igst', total_gst):,.2f}"])
            else:
                cg = (gst_breakup or {}).get("cgst", total_gst/2)
                sg = (gst_breakup or {}).get("sgst", total_gst/2)
                sd.append(["CGST", f"₹ {cg:,.2f}"])
                sd.append(["SGST", f"₹ {sg:,.2f}"])
        else:
            # Combined "Tax (X%)" — derive avg rate from line items
            net_taxable = sum(float(l.get("qty",0) or 0) * float(l.get("rate",0) or 0) for l in (lines or []))
            if net_taxable > 0:
                avg_rate = (total_gst / net_taxable) * 100
                # Round to common GST rates if close enough
                for cand in (5, 12, 18, 28):
                    if abs(avg_rate - cand) < 0.5:
                        avg_rate = cand; break
                label = f"Tax ({avg_rate:g}%)"
            else:
                label = "Tax"
            sd.append([label, f"₹ {total_gst:,.2f}"])
        # Additional charges (lump sum) + TDS (deducted) + TCS (collected)
        _charges = totals.get("extra_charges") or []
        _ct = float(totals.get("charges_total") or 0)
        if _charges:
            for _c in _charges:
                if float(_c.get("amount", 0) or 0):
                    # Show how the figure was arrived at — "P & F (2%)" rather than a bare number
                    # the customer has to take on trust — and flag that it carries GST, since the
                    # tax line above already includes it and would otherwise look wrong.
                    _nm = str(_c.get("name") or "Charges")
                    _cp = float(_c.get("pct", 0) or 0)
                    _cg = float(_c.get("gst_rate", 0) or 0)
                    _bits = []
                    if _cp:
                        _bits.append(f"{_cp:g}%")
                    if _cg:
                        _bits.append(f"+{_cg:g}% GST")
                    if _bits:
                        _nm = f"{_nm} ({', '.join(_bits)})"
                    sd.append([_nm, f"₹ {float(_c.get('amount', 0) or 0):,.2f}"])
        elif _ct:
            sd.append(["Additional Charges", f"₹ {_ct:,.2f}"])
        _tds = float(totals.get("tds") or 0)
        if _tds:
            _tr = float(totals.get("tds_rate") or 0)
            sd.append([f"TDS{f' ({_tr:g}%)' if _tr else ''}", f"- ₹ {_tds:,.2f}"])
        _tcs = float(totals.get("tcs") or 0)
        if _tcs:
            _cr = float(totals.get("tcs_rate") or 0)
            sd.append([f"TCS{f' ({_cr:g}%)' if _cr else ''}", f"+ ₹ {_tcs:,.2f}"])
        # Round-off: round total to whole rupees.
        # The grand total = net + tax; total_amount may be net-only when inline GST is off.
        grand_total_raw = (total_amount + total_gst) if not tpl.get("show_inline_gst_column") else total_amount
        raw_total = float(totals.get('total') or grand_total_raw)
        rounded_total = round(raw_total)
        round_off = rounded_total - raw_total
        if abs(round_off) > 0.005:
            sd.append(["Round Off", f"{'+' if round_off > 0 else '-'} ₹ {abs(round_off):,.2f}"])
        sd.append(["Total", f"₹ {rounded_total:,.2f}"])
        # Stash for amount-in-words
        totals["__rounded_total"] = rounded_total
        side = Table(sd, colWidths=[28*mm, 30*mm])
        side.setStyle(TableStyle([
            ("FONTSIZE", (0,0), (-1,-1), 9),
            ("ALIGN", (1,0), (1,-1), "RIGHT"),
            ("GRID", (0,0), (-1,-1), 0.4, BORDER),
            ("FONTNAME", (0,-1), (-1,-1), _PDF_FONT_BOLD),
            ("BACKGROUND", (0,-1), (-1,-1), RED),
            ("TEXTCOLOR", (0,-1), (-1,-1), colors.white),
            ("TOPPADDING", (0,0), (-1,-1), 4),
            ("BOTTOMPADDING", (0,0), (-1,-1), 4),
            ("LEFTPADDING", (0,0), (-1,-1), 6),
            ("RIGHTPADDING", (0,0), (-1,-1), 6),
        ]))
        sidebar.append(side)
    # Amount in words (under totals)
    if show("show_amount_in_words"):
        # Prefer the rounded total if available (set above by sidebar logic)
        words_value = float(totals.get("__rounded_total") or totals.get("total", total_amount) or 0)
        words = _amount_in_words(round(words_value), tpl.get("amount_in_words_locale", "en_IN"))
        if words:
            sidebar.append(Spacer(1, 2*mm))
            sidebar.append(Paragraph("<b>Invoice Amount In Words:</b>", tiny))
            sidebar.append(Paragraph(words, smallb))

    # Lay out [tax summary | sidebar]
    if bottom_left_blocks or sidebar:
        left_cell = bottom_left_blocks or [Spacer(1, 1)]
        right_cell = sidebar or [Spacer(1, 1)]
        _totals_w = _clamp_mm(tpl.get("totals_split_mm"), 40, 65, 65) * mm
        ts_tbl = Table([[left_cell, right_cell]], colWidths=[190*mm - _totals_w, _totals_w])
        ts_tbl.setStyle(TableStyle([
            ("VALIGN", (0,0), (-1,-1), "TOP"),
            ("LEFTPADDING", (0,0), (-1,-1), 0),
            ("RIGHTPADDING", (0,0), (-1,-1), 0),
            ("TOPPADDING", (0,0), (-1,-1), 4),
        ]))
        flow.append(ts_tbl)

    # ---------- Payment Mode ----------
    if show("show_payment_mode") and doc_meta.get("payment_mode"):
        flow.append(Spacer(1, 2*mm))
        pm = Table([[Paragraph("<b>Payment Mode:</b>", smallb), Paragraph(doc_meta["payment_mode"], small)]],
                   colWidths=[35*mm, 155*mm])
        pm.setStyle(TableStyle([("BOX",(0,0),(-1,-1),0.5,BORDER),("INNERGRID",(0,0),(-1,-1),0.4,BORDER),
                                ("LEFTPADDING",(0,0),(-1,-1),5),("RIGHTPADDING",(0,0),(-1,-1),5),
                                ("TOPPADDING",(0,0),(-1,-1),4),("BOTTOMPADDING",(0,0),(-1,-1),4)]))
        flow.append(pm)

    # ---------- Description / Terms ----------
    if show("show_description") or show("show_terms"):
        desc_text = company.get("invoice_description", "") if show("show_description") else ""
        terms_text = company.get("invoice_terms", "") if show("show_terms") else ""
        if notes:
            desc_text = (desc_text + "\n" + notes).strip() if desc_text else notes
        # Build single-cell or two-cell layout depending on what content exists
        has_desc = bool(desc_text)
        has_terms = bool(terms_text)
        if has_desc and has_terms:
            cells_l = [Paragraph("<b>Description:</b>", smallb), Paragraph(desc_text.replace("\n", "<br/>"), small)]
            cells_r = [Paragraph("<b>Terms &amp; Conditions:</b>", smallb), Paragraph(terms_text.replace("\n", "<br/>"), small)]
        elif has_terms:
            cells_l = [Paragraph("<b>Terms &amp; Conditions:</b>", smallb), Paragraph(terms_text.replace("\n", "<br/>"), small)]
            cells_r = []
        elif has_desc:
            cells_l = [Paragraph("<b>Description:</b>", smallb), Paragraph(desc_text.replace("\n", "<br/>"), small)]
            cells_r = []
        else:
            cells_l = None
            cells_r = None
        if cells_l is not None:
            if cells_r:
                dt_tbl = Table([[cells_l, cells_r]], colWidths=[95*mm, 95*mm])
                dt_tbl.setStyle(TableStyle([
                    ("VALIGN", (0,0), (-1,-1), "TOP"),
                    ("BOX", (0,0), (-1,-1), 0.5, BORDER),
                    ("LINEAFTER", (0,0), (0,-1), 0.4, BORDER),
                    ("LEFTPADDING", (0,0), (-1,-1), 6),
                    ("RIGHTPADDING", (0,0), (-1,-1), 6),
                    ("TOPPADDING", (0,0), (-1,-1), 4),
                    ("BOTTOMPADDING", (0,0), (-1,-1), 4),
                ]))
            else:
                dt_tbl = Table([[cells_l]], colWidths=[190*mm])
                dt_tbl.setStyle(TableStyle([
                    ("VALIGN", (0,0), (-1,-1), "TOP"),
                    ("BOX", (0,0), (-1,-1), 0.5, BORDER),
                    ("LEFTPADDING", (0,0), (-1,-1), 6),
                    ("RIGHTPADDING", (0,0), (-1,-1), 6),
                    ("TOPPADDING", (0,0), (-1,-1), 4),
                    ("BOTTOMPADDING", (0,0), (-1,-1), 4),
                ]))
            flow.append(Spacer(1, 2*mm))
            flow.append(dt_tbl)

    # ---------- Bank details + QR + Signatory (optional page break) ----------
    has_bank = show("show_bank_details") and any(company.get(k) for k in ("bank_name","bank_account_no","bank_ifsc","upi_id"))
    has_sig = show("show_signatory_image")
    if has_bank or has_sig:
        # Bank/signatory flow inline right after Terms — single-page invoice like the
        # reference layout. (Previous page-break behaviour removed per user request.)
        # Bank cell with optional QR
        bank_block = [Paragraph("<b>Bank Details:</b>", smallb)]
        # QR
        qr_img = None
        if show("show_upi_qr") and company.get("upi_id"):
            qr_png = _upi_qr_png(company.get("upi_id", ""), company.get("company_name", "Denplex"),
                                 amount=float(totals.get("total", 0) or 0), note=code)
            if qr_png:
                qr_img = RLImage(io.BytesIO(qr_png), width=22*mm, height=22*mm)
        bank_lines = []
        if company.get("bank_name"): bank_lines.append(Paragraph(f"Bank Name: <b>{company['bank_name']}</b>", small))
        if company.get("bank_account_no"): bank_lines.append(Paragraph(f"Bank Account No.: <b>{company['bank_account_no']}</b>", small))
        if company.get("bank_ifsc"): bank_lines.append(Paragraph(f"Bank IFSC code: <b>{company['bank_ifsc']}</b>", small))
        if company.get("bank_branch"): bank_lines.append(Paragraph(f"Branch: <b>{company['bank_branch']}</b>", small))
        if company.get("upi_id"): bank_lines.append(Paragraph(f"UPI: <b>{company['upi_id']}</b>", small))
        if qr_img:
            left_bank = Table([[qr_img, bank_lines]], colWidths=[24*mm, 71*mm])
            left_bank.setStyle(TableStyle([("VALIGN",(0,0),(-1,-1),"TOP"),("LEFTPADDING",(0,0),(-1,-1),0),
                                           ("RIGHTPADDING",(0,0),(-1,-1),4),("TOPPADDING",(0,0),(-1,-1),0),
                                           ("BOTTOMPADDING",(0,0),(-1,-1),0)]))
            bank_block.append(left_bank)
        else:
            bank_block.extend(bank_lines)

        # Signatory cell
        sig_block = [Paragraph(f"<b>For: {company.get('company_name','Denplex Engineering Company')}</b>", smallb)]
        sig_b64 = company.get("signatory_image_b64") or ""
        if has_sig and sig_b64:
            try:
                b = sig_b64.split(",",1)[1] if sig_b64.startswith("data:") else sig_b64
                raw = base64.b64decode(b)
                sig_img = RLImage(io.BytesIO(raw), width=40*mm, height=18*mm, kind="proportional")
                sig_block.append(Spacer(1, 1*mm))
                sig_block.append(sig_img)
            except Exception:
                sig_block.append(Spacer(1, 12*mm))
        else:
            sig_block.append(Spacer(1, 12*mm))
        sig_block.append(Paragraph(company.get("signatory_label", "Authorised Signatory"), tiny))

        bs_tbl = Table([[bank_block, sig_block]], colWidths=[95*mm, 95*mm])
        bs_tbl.setStyle(TableStyle([
            ("VALIGN", (0,0), (-1,-1), "TOP"),
            ("BOX", (0,0), (-1,-1), 0.5, BORDER),
            ("LINEAFTER", (0,0), (0,-1), 0.4, BORDER),
            ("LEFTPADDING", (0,0), (-1,-1), 6),
            ("RIGHTPADDING", (0,0), (-1,-1), 6),
            ("TOPPADDING", (0,0), (-1,-1), 5),
            ("BOTTOMPADDING", (0,0), (-1,-1), 5),
            ("ALIGN", (1,0), (1,-1), "CENTER"),
        ]))
        flow.append(Spacer(1, 2*mm))
        flow.append(bs_tbl)

    doc.build(flow, onFirstPage=_draw_repeating_header, onLaterPages=_draw_repeating_header)
    return buf.getvalue()

async def _resolve_doc(coll, doc_id: str, party_id_key: str, party_name_key: str):
    doc = await coll.find_one({"id": doc_id}, {"_id": 0})
    if not doc:
        raise HTTPException(404, "Not found")
    return doc

async def _tpl_for(doc_type: str) -> Dict[str, Any]:
    s = await get_setting("invoice_template") or {}
    defaults = InvoiceTemplateIn().model_dump()
    base = {**defaults, **(s.get("default") or {})}
    return {**base, **((s.get(doc_type) or {}))}

@api.get("/invoices/{iid}/pdf")
async def invoice_pdf(iid: str, copy: Optional[str] = "ORIGINAL FOR RECIPIENT", user=Depends(get_current_user)):
    inv = await db.invoices.find_one({"id": iid}, {"_id": 0})
    if not inv: raise HTTPException(404, "Not found")
    company = await get_setting("integrations")
    tpl = await _tpl_for("invoice")
    party_extra = {}
    if inv.get("customer_id"):
        c = await db.customers.find_one({"id": inv["customer_id"]}, {"_id": 0}) or {}
        party_extra = {"address": c.get("address",""), "phone": c.get("phone",""), "gstin": c.get("gstin",""), "state": c.get("state","")}
    # Build optional Ship To: explicit on invoice wins; else fall back to customer address
    ship_to = None
    if inv.get("ship_to_address") or inv.get("ship_to_name"):
        ship_to = {"name": inv.get("ship_to_name") or inv.get("customer_name", ""),
                   "address": inv.get("ship_to_address", ""),
                   "gstin": inv.get("ship_to_gstin", "")}
    elif party_extra.get("address"):
        ship_to = {"name": inv.get("customer_name", ""), "address": party_extra.get("address", ""),
                   "gstin": party_extra.get("gstin", "")}
    bill_from = None
    if inv.get("bill_from_name") or inv.get("bill_from_address"):
        bill_from = {"name": inv.get("bill_from_name", ""), "address": inv.get("bill_from_address", "")}
    ship_from = None
    if inv.get("ship_from_name") or inv.get("ship_from_address"):
        ship_from = {"name": inv.get("ship_from_name", ""), "address": inv.get("ship_from_address", "")}
    # Auto-enable bill_from / ship_from blocks when invoice has those fields
    if bill_from: tpl = {**tpl, "show_bill_from": True}
    if ship_from: tpl = {**tpl, "show_ship_from": True}
    doc_meta = {
        "due_date": str(inv.get("due_date",""))[:10],
        "place_of_supply": inv.get("place_of_supply",""),
        "payment_mode": inv.get("payment_mode",""),
        "po_number": inv.get("po_number",""),
        "po_date": inv.get("po_date",""),
        "purchaser_name": inv.get("purchaser_name",""),
        "purchaser_phone": inv.get("purchaser_phone",""),
        "eway_bill_no": inv.get("eway_bill_no",""),
        "custom_fields": inv.get("custom_fields", {}),
        "is_interstate": bool(inv.get("is_interstate")),
        "invoice_type": inv.get("invoice_type", "gst"),
        "irn": inv.get("irn",""), "ack_no": inv.get("ack_no",""),
        "ack_date": inv.get("ack_date",""), "signed_qr": inv.get("signed_qr",""),
    }
    _itype = inv.get("invoice_type", "gst")
    _doc_title = "Export Invoice" if _itype == "export" else ("Bill of Supply" if _itype == "non_gst" else "Tax Invoice")
    pdf = _build_doc_pdf(_doc_title, inv.get("code", ""), "Bill To", inv.get("customer_name", ""), str(inv.get("date", ""))[:10],
                         inv.get("lines", []),
                         {"subtotal": inv.get("subtotal", 0), "total": inv.get("total", 0), "gst_total": inv.get("cgst",0)+inv.get("sgst",0)+inv.get("igst",0),
                          "charges_total": inv.get("charges_total", 0), "extra_charges": inv.get("extra_charges", []),
                          "tds": inv.get("tds", 0), "tds_rate": inv.get("tds_rate", 0), "tcs": inv.get("tcs", 0), "tcs_rate": inv.get("tcs_rate", 0)},
                         gst_breakup={"cgst": inv.get("cgst", 0), "sgst": inv.get("sgst", 0), "igst": inv.get("igst", 0)},
                         company=company, notes=(inv.get("terms_text") or inv.get("notes", "")), tpl=tpl,
                         party_extra=party_extra, ship_to=ship_to, doc_meta=doc_meta,
                         copy_label=copy or "ORIGINAL FOR RECIPIENT",
                         bill_from=bill_from, ship_from=ship_from)
    return Response(content=pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{inv.get("code","invoice")}.pdf"'})

@api.get("/quotations/{qid}/pdf")
async def quote_pdf(qid: str, user=Depends(get_current_user)):
    q = await db.quotations.find_one({"id": qid}, {"_id": 0})
    if not q: raise HTTPException(404, "Not found")
    company = await get_setting("integrations")
    tpl = await _tpl_for("quotation")
    party_extra = {}
    if q.get("customer_id"):
        c = await db.customers.find_one({"id": q["customer_id"]}, {"_id": 0}) or {}
        party_extra = {"address": c.get("address",""), "phone": c.get("phone",""), "gstin": c.get("gstin",""), "state": c.get("state","")}
    pdf = _build_doc_pdf("Quotation", q.get("code", ""), "To", q.get("customer_name", ""), str(q.get("date", ""))[:10],
                         q.get("lines", []), {"subtotal": q.get("subtotal", 0), "gst_total": q.get("gst_total", 0), "total": q.get("total", 0),
                          "charges_total": q.get("charges_total", 0), "extra_charges": q.get("extra_charges", []), },
                         company=company, notes=q.get("notes", ""), tpl=tpl, party_extra=party_extra,
                         copy_label="")
    return Response(content=pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{q.get("code","quote")}.pdf"'})

@api.get("/purchase-orders/{pid}/pdf")
async def po_pdf(pid: str, user=Depends(get_current_user)):
    p = await db.purchase_orders.find_one({"id": pid}, {"_id": 0})
    if not p: raise HTTPException(404, "Not found")
    company = await get_setting("integrations")
    tpl = await _tpl_for("purchase_order")
    party_extra = {}
    if p.get("supplier_id"):
        c = await db.suppliers.find_one({"id": p["supplier_id"]}, {"_id": 0}) or {}
        party_extra = {"address": c.get("address",""), "phone": c.get("phone",""), "gstin": c.get("gstin",""), "state": c.get("state","")}
    pdf = _build_doc_pdf("Purchase Order", p.get("code", ""), "Supplier", p.get("supplier_name", ""), str(p.get("date", ""))[:10],
                         p.get("lines", []), {"subtotal": p.get("subtotal", 0), "gst_total": p.get("gst_total", 0), "total": p.get("total", 0),
                          "charges_total": p.get("charges_total", 0), "extra_charges": p.get("extra_charges", []), },
                         company=company, notes=p.get("notes", ""), tpl=tpl, party_extra=party_extra,
                         copy_label="")
    return Response(content=pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{p.get("code","po")}.pdf"'})

# ---------- New document types (imported from Vyapar) ----------
def _party_extra_from(c: Dict[str, Any]) -> Dict[str, Any]:
    return {"address": (c or {}).get("address",""), "phone": (c or {}).get("phone",""),
            "gstin": (c or {}).get("gstin",""), "state": (c or {}).get("state","")}

async def _generic_doc_pdf(coll, did: str, title: str, party_label: str, party_field: str, party_coll, doc_type: str, copy_label: str = ""):
    d = await coll.find_one({"id": did}, {"_id": 0})
    if not d: raise HTTPException(404, "Not found")
    company = await get_setting("integrations")
    tpl = await _tpl_for(doc_type)
    party_id_key = f"{party_field}_id"
    party_name_key = f"{party_field}_name"
    party_extra = _party_extra_from(await party_coll.find_one({"id": d.get(party_id_key)}, {"_id": 0}) if d.get(party_id_key) else {})
    totals = {"subtotal": d.get("subtotal", 0), "gst_total": d.get("gst_total", 0), "total": d.get("total", 0),
              "charges_total": d.get("charges_total", 0), "extra_charges": d.get("extra_charges", []), }
    pdf = _build_doc_pdf(title, d.get("code",""), party_label, d.get(party_name_key,""), str(d.get("date",""))[:10],
                         d.get("lines", []), totals,
                         gst_breakup={"cgst": d.get("cgst",0), "sgst": d.get("sgst",0), "igst": d.get("igst",0)},
                         company=company, notes=d.get("notes",""), tpl=tpl,
                         party_extra=party_extra,
                         doc_meta={"due_date": str(d.get("due_date",""))[:10],
                                   "place_of_supply": d.get("place_of_supply",""),
                                   "payment_mode": d.get("payment_mode",""),
                                   "is_interstate": bool(d.get("is_interstate"))},
                         copy_label=copy_label)
    return Response(content=pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{d.get("code",doc_type)}.pdf"'})

def _doc_totals_with_gst(lines, interstate, round_off=0, tds=0, extra_charges=None, tcs=0):
    t = compute_invoice_totals(lines, interstate, round_off, tds, extra_charges, tcs)
    t["gst_total"] = round(t.get("cgst", 0) + t.get("sgst", 0) + t.get("igst", 0), 2)
    return t

@api.post("/sale-orders")
async def create_sale_order(so: SaleOrder, user=Depends(require_roles("admin", "manager", "sales", "trial"))):
    doc = so.model_dump()
    doc["code"] = (so.code or "").strip() or await gen_code("SO", "sale_order")
    doc.update(_doc_totals_with_gst(doc["lines"], doc.get("is_interstate", False), doc.get("round_off", 0),
                                    doc.get("tds", 0), doc.get("extra_charges"), doc.get("tcs", 0)))
    await db.sale_orders.insert_one(doc)
    return serialize(doc)

@api.post("/vendor-bills")
async def create_vendor_bill(vb: VendorBill, user=Depends(require_roles("admin", "manager", "accountant", "ca", "trial"))):
    doc = vb.model_dump()
    doc["code"] = (vb.code or "").strip() or await gen_code("PB", "vendor_bill")
    doc.update(_doc_totals_with_gst(doc["lines"], doc.get("is_interstate", False), doc.get("round_off", 0), doc.get("tds", 0), doc.get("extra_charges"), doc.get("tcs", 0)))
    await db.vendor_bills.insert_one(doc)
    return serialize(doc)

@api.get("/vendor-bills")
async def list_vendor_bills(user=Depends(get_current_user)):
    return await list_collection(db.vendor_bills, sort_key="date")

@api.get("/vendor-bills/settled-summary")
async def vendor_bills_settled_summary(user=Depends(get_current_user)):
    """Bulk vendor_bill id -> settled amount map (reuses _settled_per_bill with no filter) — powers
    the Purchase Bills report page's Paid/Unpaid/Overdue/Total summary cards + per-row Balance Due
    column without an N+1 call per bill."""
    return await _settled_per_bill()

@api.delete("/vendor-bills/{did}")
async def del_vendor_bill(did: str, user=Depends(require_roles("admin", "manager", "accountant", "ca"))):
    """Was missing — vendor_bills previously had no delete route at all (only list/pdf/create),
    unlike every other document type which already gets recycle-bin-backed delete. Mirrors
    del_invoice's pattern exactly."""
    doc = await db.vendor_bills.find_one({"id": did}, {"_id": 0})
    await _recycle("vendor_bills", "Purchase Bill", doc, user)
    await db.vendor_bills.delete_one({"id": did})
    return {"ok": True}

@api.get("/vendor-bills/{did}/pdf")
async def vendor_bill_pdf(did: str, user=Depends(get_current_user)):
    return await _generic_doc_pdf(db.vendor_bills, did, "Purchase Bill", "Supplier", "supplier", db.suppliers, "vendor_bill")

@api.get("/reports/purchase-spend")
async def purchase_spend_report(date_from: str = "", date_to: str = "", user=Depends(get_current_user)):
    """Powers Procurement > Inventory & Spend Analytics. Pure aggregation over existing vendor_bills
    — no new schema needed. Spend by supplier, spend by month (trend), and top purchased line items
    by amount. Reuses the same _fy_default_range/_date10/_in_range helpers as the GST reports below
    (defined later in this file — fine, Python resolves module-level names at call time, not at
    def time, so the forward reference is safe)."""
    frm, to = (date_from or "", date_to or "")
    if not frm or not to:
        d1, d2 = _fy_default_range(); frm = frm or d1; to = to or d2
    bills = [b for b in await db.vendor_bills.find({}, {"_id": 0}).to_list(50000) if _in_range(b.get("date"), frm, to)]

    total_spend = 0.0
    by_supplier: Dict[str, float] = {}
    by_month: Dict[str, float] = {}
    by_item: Dict[str, Dict[str, float]] = {}

    for b in bills:
        amt = float(b.get("total", 0) or 0)
        total_spend += amt
        sup = b.get("supplier_name") or "Unknown"
        by_supplier[sup] = by_supplier.get(sup, 0) + amt
        month = _date10(b.get("date"))[:7]
        if month:
            by_month[month] = by_month.get(month, 0) + amt
        for l in (b.get("lines") or []):
            desc = (l.get("description") or "Unspecified").strip() or "Unspecified"
            qty = float(l.get("qty", 0) or 0)
            rate = float(l.get("rate", 0) or 0)
            disc = float(l.get("discount_amount", 0) or 0)
            line_amt = max(qty * rate - disc, 0)
            e = by_item.setdefault(desc, {"qty": 0.0, "amount": 0.0})
            e["qty"] += qty
            e["amount"] += line_amt

    supplier_rows = sorted(
        ({"supplier": k, "amount": round(v, 2)} for k, v in by_supplier.items()),
        key=lambda r: -r["amount"],
    )[:15]
    month_rows = sorted(
        ({"month": k, "amount": round(v, 2)} for k, v in by_month.items()),
        key=lambda r: r["month"],
    )
    item_rows = sorted(
        ({"item": k, "qty": round(v["qty"], 2), "amount": round(v["amount"], 2)} for k, v in by_item.items()),
        key=lambda r: -r["amount"],
    )[:15]

    return {
        "range": {"from": frm, "to": to},
        "total_spend": round(total_spend, 2),
        "bill_count": len(bills),
        "supplier_count": len(by_supplier),
        "top_supplier": supplier_rows[0] if supplier_rows else None,
        "by_supplier": supplier_rows,
        "by_month": month_rows,
        "by_item": item_rows,
    }

@api.get("/sale-orders")
async def list_sale_orders(user=Depends(get_current_user)):
    return await list_collection(db.sale_orders, sort_key="date")

@api.get("/sale-orders/{did}/pdf")
async def sale_order_pdf(did: str, user=Depends(get_current_user)):
    return await _generic_doc_pdf(db.sale_orders, did, "Sale Order", "Customer", "customer", db.customers, "sale_order")

@api.get("/delivery-challans")
async def list_delivery_challans(user=Depends(get_current_user)):
    return await list_collection(db.delivery_challans, sort_key="date")

@api.get("/delivery-challans/{did}/pdf")
async def delivery_challan_pdf(did: str, user=Depends(get_current_user)):
    return await _generic_doc_pdf(db.delivery_challans, did, "Delivery Challan", "Ship To", "customer", db.customers, "delivery_challan")

def _job_work_totals(doc: Dict[str, Any]) -> Dict[str, Any]:
    """Roll up a job-work challan and derive its status from the quantities.

    Status is DERIVED, never trusted from the client: a challan that says "returned" while two
    pieces are still outstanding would quietly hide stock sitting at a job worker, which is the
    one thing this document exists to prevent. The only status the caller controls is the
    cancelled/draft distinction."""
    labour = 0.0; matval = 0.0; sent = 0.0; outstanding = 0.0
    for l in (doc.get("lines") or []):
        q = float(l.get("qty_sent", 0) or 0)
        ret = float(l.get("qty_returned", 0) or 0)
        rej = float(l.get("qty_rejected", 0) or 0)
        # Clamp: more returned than sent is a data-entry slip, not negative outstanding stock.
        out = q - ret - rej
        if out < 0:
            out = 0.0
        labour += q * float(l.get("rate", 0) or 0)
        matval += q * float(l.get("material_value", 0) or 0)
        sent += q
        outstanding += out

    status = doc.get("status") or "draft"
    if status not in ("cancelled", "draft"):
        if sent <= 0:
            status = "sent"
        elif outstanding <= 0:
            status = "returned"
        elif outstanding < sent:
            status = "partially_returned"
        else:
            status = "sent"

    return {"labour_total": round(labour, 2), "material_value_total": round(matval, 2),
            "qty_sent_total": round(sent, 3), "qty_outstanding_total": round(outstanding, 3),
            "status": status}


@api.post("/job-work-out")
async def create_job_work_out(j: JobWorkOut, user=Depends(require_roles("admin", "manager", "production", "accountant", "trial"))):
    doc = j.model_dump()
    doc["code"] = (j.code or "").strip() or await gen_code("JW", "job_work_out")
    # Resolve the job worker from SUPPLIERS so the name on the challan matches the party record
    # even when only an id was posted (the WhatsApp path sends an id it matched by name).
    if doc.get("supplier_id"):
        sup = await db.suppliers.find_one({"id": doc["supplier_id"]}, {"_id": 0, "name": 1})
        if sup:
            doc["supplier_name"] = sup.get("name") or doc.get("supplier_name") or ""
    doc.update(_job_work_totals(doc))
    await db.job_work_out.insert_one(doc)
    return serialize(doc)

@api.get("/job-work-out")
async def list_job_work_out(user=Depends(get_current_user)):
    return await list_collection(db.job_work_out, sort_key="date")

@api.get("/job-work-out/outstanding")
async def job_work_outstanding(user=Depends(get_current_user)):
    """What is sitting at each job worker right now — the reason this document exists.

    Declared BEFORE /job-work-out/{did} so the literal path wins over the id placeholder;
    reversed, "outstanding" would be read as a document id and 404."""
    rows: Dict[str, Dict[str, Any]] = {}
    async for d in db.job_work_out.find({"status": {"$nin": ["cancelled", "returned", "closed"]}}, {"_id": 0}):
        t = _job_work_totals(d)
        if t["qty_outstanding_total"] <= 0:
            continue
        key = d.get("supplier_id") or d.get("supplier_name") or "(unknown)"
        r = rows.setdefault(key, {"supplier_id": d.get("supplier_id", ""),
                                  "supplier_name": d.get("supplier_name", "") or "(unnamed)",
                                  "challans": 0, "qty_outstanding": 0.0,
                                  "material_value": 0.0, "oldest_date": None, "items": []})
        r["challans"] += 1
        r["qty_outstanding"] += t["qty_outstanding_total"]
        r["material_value"] += t["material_value_total"]
        dt = str(d.get("date") or "")[:10]
        if dt and (r["oldest_date"] is None or dt < r["oldest_date"]):
            r["oldest_date"] = dt
        for l in (d.get("lines") or []):
            out = float(l.get("qty_sent", 0) or 0) - float(l.get("qty_returned", 0) or 0) - float(l.get("qty_rejected", 0) or 0)
            if out > 0:
                r["items"].append({"code": d.get("code", ""), "date": dt,
                                   "description": l.get("description", ""),
                                   "process": l.get("process") or d.get("process", ""),
                                   "qty_outstanding": round(out, 3), "unit": l.get("unit", "Nos")})
    out = sorted(rows.values(), key=lambda r: -r["qty_outstanding"])
    for r in out:
        r["qty_outstanding"] = round(r["qty_outstanding"], 3)
        r["material_value"] = round(r["material_value"], 2)
    return {"by_supplier": out,
            "total_qty_outstanding": round(sum(r["qty_outstanding"] for r in out), 3),
            "total_material_value": round(sum(r["material_value"] for r in out), 2)}

@api.get("/job-work-out/{did}")
async def get_job_work_out(did: str, user=Depends(get_current_user)):
    doc = await db.job_work_out.find_one({"id": did}, {"_id": 0})
    if not doc:
        raise HTTPException(404, "Job Work Out challan not found")
    return serialize(doc)

@api.put("/job-work-out/{did}")
async def update_job_work_out(did: str, j: JobWorkOut, user=Depends(require_roles("admin", "manager", "production", "accountant"))):
    data = j.model_dump(); data.pop("id", None); data.pop("created_at", None)
    if data.get("supplier_id"):
        sup = await db.suppliers.find_one({"id": data["supplier_id"]}, {"_id": 0, "name": 1})
        if sup:
            data["supplier_name"] = sup.get("name") or data.get("supplier_name") or ""
    data.update(_job_work_totals(data))
    r = await db.job_work_out.update_one({"id": did}, {"$set": data})
    if not r.matched_count:
        raise HTTPException(404, "Job Work Out challan not found")
    return {"ok": True, **{k: data[k] for k in ("status", "qty_outstanding_total", "labour_total")}}

@api.delete("/job-work-out/{did}")
async def delete_job_work_out(did: str, user=Depends(require_roles("admin", "manager", "accountant"))):
    await db.job_work_out.delete_one({"id": did})
    return {"ok": True}

@api.get("/job-work-out/{did}/pdf")
async def job_work_out_pdf(did: str, user=Depends(get_current_user)):
    # Job worker is a SUPPLIER, not a customer — this route previously looked the party up in
    # db.customers, so the challan would have printed with a blank address for every job worker.
    return await _generic_doc_pdf(db.job_work_out, did, "Job Work Out Challan", "Job Worker", "supplier", db.suppliers, "job_work_out")

@api.get("/credit-notes")
async def list_credit_notes(user=Depends(get_current_user)):
    return await list_collection(db.credit_notes, sort_key="date")

@api.get("/credit-notes/{did}/pdf")
async def credit_note_pdf(did: str, user=Depends(get_current_user)):
    return await _generic_doc_pdf(db.credit_notes, did, "Credit Note", "Bill To", "customer", db.customers, "credit_note")

# ---------- IndiaMART and TradeIndia: buyer enquiries into Sales > Leads ----------
# Parsing and the marketplaces' own rules live in marketplace_leads.py. Here: settings, storage,
# the background check and the routes.
#
# Settings live in db.settings _id "marketplace_leads", one sub-document per marketplace:
#   indiamart:  key_encrypted, key_hint
#   tradeindia: userid, profile_id, key_encrypted, key_hint
#   indiamart_email: account_id, account_email (a mailbox from Settings > Email Accounts that gets
#                    IndiaMART's enquiry emails; for plans without the Lead Manager API)
# and for both: enabled, interval_min, connected_at, connected_by, last_call_at, last_ok_at,
# synced_until, last_added, last_fetched, total_added, last_error, blocked_until.
# Keys are encrypted with the same Fernet key as the mailbox passwords and never sent back to the
# browser. Both APIs carry the key in the URL, so no URL is logged and every stored error goes
# through _ml.redact().
import marketplace_leads as _ml
import indiamart_email as _ime

_ML_KEY = "marketplace_leads"
_ML_SOURCES = ("indiamart", "tradeindia", "indiamart_email")
_IME_FIRST_LOOKBACK = timedelta(days=14)
_IME_MAX_PER_CHECK = 150


def _ml_now() -> datetime:
    return datetime.now(timezone.utc)


def _ml_iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


def _ml_parse(iso: Any) -> Optional[datetime]:
    if not iso:
        return None
    try:
        dt = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _ml_has_creds(source: str, c: Dict[str, Any]) -> bool:
    if source == "indiamart":
        return bool(c.get("key_encrypted"))
    if source == "indiamart_email":
        return bool(c.get("account_id"))
    return bool(c.get("key_encrypted") and c.get("userid") and c.get("profile_id"))


def _ml_min_gap(source: str) -> timedelta:
    if source == "indiamart_email":
        return timedelta(minutes=2)
    return _ml.INDIAMART_MIN_GAP if source == "indiamart" else _ml.TRADEINDIA_MIN_GAP


def _ml_public(source: str, c: Dict[str, Any]) -> Dict[str, Any]:
    """What the browser may see. Never a key, only its first and last few characters."""
    connected = _ml_has_creds(source, c)
    interval = _ml.clamp_interval(c.get("interval_min", _ml.DEFAULT_INTERVAL_MIN))
    last_call = _ml_parse(c.get("last_call_at"))
    next_at = ""
    if connected and c.get("enabled", True):
        base = last_call + timedelta(minutes=interval) if last_call else _ml_now()
        blocked = _ml_parse(c.get("blocked_until"))
        if blocked and blocked > base:
            base = blocked
        next_at = _ml_iso(base)
    return {
        "source": source, "label": _ml.SOURCE_LABELS[source],
        "connected": connected, "enabled": bool(c.get("enabled", True)),
        "interval_min": interval,
        "key_hint": c.get("key_hint", ""),
        "userid": c.get("userid", "") if source == "tradeindia" else None,
        "profile_id": c.get("profile_id", "") if source == "tradeindia" else None,
        "account_id": c.get("account_id", "") if source == "indiamart_email" else None,
        "account_email": c.get("account_email", "") if source == "indiamart_email" else None,
        "connected_at": c.get("connected_at", ""), "connected_by": c.get("connected_by", ""),
        "last_call_at": c.get("last_call_at", ""), "last_ok_at": c.get("last_ok_at", ""),
        "last_added": c.get("last_added", 0), "last_fetched": c.get("last_fetched", 0),
        "total_added": c.get("total_added", 0),
        "last_error": c.get("last_error", ""), "last_error_kind": c.get("last_error_kind", ""),
        "blocked_until": c.get("blocked_until", ""),
        "next_check_at": next_at,
    }


async def _ml_cfg() -> Dict[str, Any]:
    return await get_setting(_ML_KEY) or {}


async def _ml_claim(source: str, gap: timedelta) -> bool:
    """Atomically take the right to call the marketplace now. Fails if a call was made less than
    `gap` ago or the marketplace asked us to back off. Works across several server processes."""
    now = _ml_now()
    now_s = _ml_iso(now)
    cutoff = _ml_iso(now - gap)
    p = source
    q = {"_id": _ML_KEY, "$and": [
        {"$or": [{f"{p}.last_call_at": {"$exists": False}}, {f"{p}.last_call_at": ""},
                 {f"{p}.last_call_at": {"$lt": cutoff}}]},
        {"$or": [{f"{p}.blocked_until": {"$exists": False}}, {f"{p}.blocked_until": ""},
                 {f"{p}.blocked_until": {"$lt": now_s}}]},
    ]}
    res = await db.settings.find_one_and_update(q, {"$set": {f"{p}.last_call_at": now_s}})
    return res is not None


async def _ml_store(norms: List[Dict[str, Any]]) -> int:
    """Add enquiries as new leads. The marketplace's own enquiry id is the duplicate check, so the
    same enquiry fetched twice (windows overlap on purpose) is only added once."""
    added = 0
    for n in norms:
        if not n:
            continue
        legacy = n.get("legacy_external_id")
        if legacy and await db.leads.find_one({"external_id": legacy, "source": n["source"]}, {"_id": 1}):
            continue  # pulled earlier by the old Indiamart button, which stored the bare id
        doc = _ml.lead_doc(n, new_id(), now_iso())
        r = await db.leads.update_one({"external_id": doc["external_id"]}, {"$setOnInsert": doc}, upsert=True)
        if r.upserted_id is not None:
            added += 1
    return added


async def _ml_fetch_indiamart(c: Dict[str, Any], now: datetime, cl: "httpx.AsyncClient"):
    key = _dec(c.get("key_encrypted", ""))
    start, end = _ml.indiamart_window(now, _ml_parse(c.get("synced_until")))
    r = await cl.get(_ml.INDIAMART_URL, params=_ml.indiamart_params(key, start, end))
    if r.status_code == 429:
        raise _ml.MarketplaceError("rate_limited", "IndiaMART asked the ERP to wait (it allows one check every 5 minutes). The next check will go through.")
    try:
        data = r.json()
    except Exception:
        raise _ml.MarketplaceError("server" if r.status_code >= 500 else "format",
                                   f"IndiaMART sent back something the ERP couldn't read (HTTP {r.status_code}).")
    rows = _ml.indiamart_rows(data)
    return [_ml.normalize_indiamart(x) for x in rows], len(rows), end


async def _ml_fetch_tradeindia(c: Dict[str, Any], now: datetime, cl: "httpx.AsyncClient"):
    key = _dec(c.get("key_encrypted", ""))
    today = now.astimezone(_ml.IST).date()
    frm, to = _ml.tradeindia_dates(today, _ml_parse(c.get("synced_until")))
    norms: List[Dict[str, Any]] = []
    fetched = 0
    complete = True
    for page in range(1, _ml.TRADEINDIA_MAX_PAGES + 1):
        r = await cl.get(_ml.TRADEINDIA_URL, params=_ml.tradeindia_params(c["userid"], c["profile_id"], key, frm, to, page))
        if r.status_code == 429:
            raise _ml.MarketplaceError("rate_limited", "TradeIndia asked the ERP to slow down. The next check will go through.")
        if r.status_code >= 500:
            raise _ml.MarketplaceError("server", "TradeIndia's server had a problem. The ERP will try again on the next check.")
        text = (r.text or "").strip()
        if not text:
            rows = []
        else:
            try:
                data = r.json()
            except Exception:
                raise _ml.MarketplaceError("format", f"TradeIndia sent back something the ERP couldn't read (HTTP {r.status_code}).")
            rows = _ml.tradeindia_rows(data)
        fetched += len(rows)
        norms += [_ml.normalize_tradeindia(x) for x in rows]
        if len(rows) < _ml.TRADEINDIA_PAGE_SIZE:
            break
        if page == _ml.TRADEINDIA_MAX_PAGES:
            complete = False  # more pages left; keep the same start date for the next check
    return norms, fetched, (now if complete else None)


def _ime_fetch_sync(host: str, port: int, login: str, password: str, since: datetime) -> List[bytes]:
    """IndiaMART emails in the mailbox's inbox since a date, newest last. Read-only: nothing is
    marked as read or moved."""
    out: List[bytes] = []
    m = imaplib.IMAP4_SSL(host, int(port), timeout=40)
    try:
        m.login(login, password)
        m.select("INBOX", readonly=True)
        typ, data = m.search(None, "FROM", f'"{_ime.SEARCH_FROM}"', "SINCE", _ime.imap_since(since))
        if typ != "OK" or not data or not data[0]:
            return out
        for mid in data[0].split()[-_IME_MAX_PER_CHECK:]:
            typ, msg_data = m.fetch(mid, "(BODY.PEEK[])")
            if typ != "OK" or not msg_data:
                continue
            for part in msg_data:
                if isinstance(part, tuple) and len(part) >= 2 and isinstance(part[1], (bytes, bytearray)):
                    out.append(bytes(part[1]))
                    break
    finally:
        try:
            m.logout()
        except Exception:
            pass
    return out


async def _ml_fetch_indiamart_email(c: Dict[str, Any], now: datetime):
    a = await db.email_accounts.find_one({"id": c.get("account_id")})
    if not a:
        raise _ml.MarketplaceError("auth", "The mailbox chosen for IndiaMART emails was removed. Pick another one in Settings.")
    last = _ml_parse(c.get("synced_until"))
    since = (last - timedelta(days=1)) if last else (now - _IME_FIRST_LOOKBACK)
    pw = _dec(a.get("encrypted_password", ""))
    try:
        raws = await asyncio.to_thread(_ime_fetch_sync, a["imap_host"], a["imap_port"], a["email"], pw, since)
    except imaplib.IMAP4.error:
        raise _ml.MarketplaceError("auth", f"Couldn't sign in to {a['email']}. Check the mailbox in Settings, Email Accounts.")
    norms = []
    for raw in raws:
        try:
            n = _ime.parse_indiamart_email(raw, a["email"])
        except Exception:
            n = None
        if n:
            norms.append(n)
    return norms, len(norms), now


async def _ml_run(source: str, by: str = "auto", gap: Optional[timedelta] = None) -> Dict[str, Any]:
    """One check of one marketplace. Returns a result dict; never raises for marketplace errors."""
    cfg = await _ml_cfg()
    c = cfg.get(source) or {}
    if not _ml_has_creds(source, c):
        return {"source": source, "ok": False, "skipped": "not_connected",
                "message": f"{_ml.SOURCE_LABELS[source]} isn't connected yet. Add it in Settings first."}
    if not await _ml_claim(source, gap or _ml_min_gap(source)):
        c = (await _ml_cfg()).get(source) or {}
        pub = _ml_public(source, c)
        wait_until = _ml_parse(c.get("blocked_until"))
        last = _ml_parse(c.get("last_call_at"))
        soonest = (last + _ml_min_gap(source)) if last else _ml_now()
        if wait_until and wait_until > soonest:
            soonest = wait_until
        return {"source": source, "ok": True, "skipped": "too_soon", "added": 0, "fetched": 0,
                "next_allowed_at": _ml_iso(soonest), "status": pub,
                "message": f"{_ml.SOURCE_LABELS[source]} was checked a moment ago. It allows one check every 5 minutes."}
    secrets_ = [_dec(c.get("key_encrypted", "")), c.get("userid", ""), c.get("profile_id", "")]
    if source == "indiamart_email":
        _acct = await db.email_accounts.find_one({"id": c.get("account_id")}, {"encrypted_password": 1})
        if _acct:
            secrets_.append(_dec(_acct.get("encrypted_password", "")))
    now = _ml_now()
    upd: Dict[str, Any] = {}
    result: Dict[str, Any] = {"source": source, "ok": False, "added": 0, "fetched": 0}
    try:
        if source == "indiamart_email":
            norms, fetched, synced = await _ml_fetch_indiamart_email(c, now)
        else:
            async with httpx.AsyncClient(timeout=30) as cl:
                if source == "indiamart":
                    norms, fetched, synced = await _ml_fetch_indiamart(c, now, cl)
                else:
                    norms, fetched, synced = await _ml_fetch_tradeindia(c, now, cl)
        added = await _ml_store(norms)
        upd.update({"last_ok_at": _ml_iso(now), "last_added": added, "last_fetched": fetched,
                    "last_error": "", "last_error_kind": "", "blocked_until": ""})
        if synced:
            upd["synced_until"] = _ml_iso(synced)
        result.update({"ok": True, "added": added, "fetched": fetched})
    except _ml.MarketplaceError as e:
        upd.update({"last_error": _ml.redact(e.message, secrets_), "last_error_kind": e.kind})
        if e.kind == "rate_limited":
            upd["blocked_until"] = _ml_iso(now + _ml.BLOCK_AFTER_LIMIT)
        result["message"] = upd["last_error"]
    except Exception as e:  # network trouble etc.; httpx errors can include the URL, so redact
        msg = _ml.redact(f"Couldn't reach {_ml.SOURCE_LABELS[source]}: {type(e).__name__}", secrets_)
        upd.update({"last_error": msg, "last_error_kind": "network"})
        result["message"] = msg
    sets = {f"{source}.{k}": v for k, v in upd.items()}
    inc = {f"{source}.total_added": result.get("added", 0)} if result.get("added") else {}
    await db.settings.update_one({"_id": _ML_KEY}, {"$set": sets, **({"$inc": inc} if inc else {})})
    if result.get("added") or by != "auto":
        logging.info("marketplace leads %s by %s: fetched %s, added %s%s", source, by,
                     result.get("fetched", 0), result.get("added", 0),
                     "" if result["ok"] else f" ({upd.get('last_error_kind')})")
    if by != "auto":
        await write_audit(by, f"{source}_sync", "leads", None,
                          {"added": result.get("added", 0), "fetched": result.get("fetched", 0), "ok": result["ok"]})
    result["status"] = _ml_public(source, ((await _ml_cfg()).get(source) or {}))
    return result


async def _ml_loop():
    """Checks each connected marketplace on its own interval (default every 15 minutes)."""
    await asyncio.sleep(75)
    while True:
        try:
            cfg = await _ml_cfg()
            for source in _ML_SOURCES:
                c = cfg.get(source) or {}
                if not _ml_has_creds(source, c) or not c.get("enabled", True):
                    continue
                gap = timedelta(minutes=_ml.clamp_interval(c.get("interval_min", _ml.DEFAULT_INTERVAL_MIN)))
                await _ml_run(source, "auto", max(gap, _ml_min_gap(source)) - timedelta(seconds=30))
        except Exception as e:
            try: logging.warning("marketplace leads loop error: %s", type(e).__name__)
            except Exception: pass
        await asyncio.sleep(60)


@app.on_event("startup")
async def _ml_startup():
    # Move a key saved by the old Settings > Indiamart tab (stored in plain text) into the new,
    # encrypted settings, and take the plain copy out.
    try:
        old = (await get_setting("integrations") or {}).get("indiamart_crm_key") or ""
        if old:
            cfg = await _ml_cfg()
            if not (cfg.get("indiamart") or {}).get("key_encrypted"):
                await db.settings.update_one({"_id": _ML_KEY}, {"$set": {
                    "indiamart.key_encrypted": _enc(old.strip()), "indiamart.key_hint": _ml.mask_secret(old),
                    "indiamart.enabled": True, "indiamart.interval_min": _ml.DEFAULT_INTERVAL_MIN,
                    "indiamart.connected_at": now_iso(), "indiamart.connected_by": "moved from old settings",
                }}, upsert=True)
            await db.settings.update_one({"_id": "integrations"}, {"$unset": {"indiamart_crm_key": ""}})
    except Exception as e:
        logging.warning("indiamart key move failed: %s", type(e).__name__)
    try:
        asyncio.create_task(_ml_loop())
    except Exception:
        pass


class MarketplaceSettingsIn(BaseModel):
    key: Optional[str] = ""          # write-only; blank keeps the saved key
    userid: Optional[str] = None     # TradeIndia only
    profile_id: Optional[str] = None # TradeIndia only
    account_id: Optional[str] = None # IndiaMART emails only: which mailbox to read
    enabled: Optional[bool] = None
    interval_min: Optional[int] = None


def _ml_check_source(source: str):
    if source not in _ML_SOURCES:
        raise HTTPException(404, "Unknown marketplace")


@api.get("/settings/marketplaces")
async def get_marketplace_settings(user=Depends(require_roles("admin"))):
    cfg = await _ml_cfg()
    return {s: _ml_public(s, cfg.get(s) or {}) for s in _ML_SOURCES}


@api.put("/settings/marketplaces/{source}")
async def put_marketplace_settings(source: str, body: MarketplaceSettingsIn, user=Depends(require_roles("admin"))):
    _ml_check_source(source)
    c = (await _ml_cfg()).get(source) or {}
    upd: Dict[str, Any] = {}
    key = (body.key or "").strip()
    new_creds = False
    if source == "tradeindia":
        for f in ("userid", "profile_id"):
            v = getattr(body, f)
            if v is not None and v.strip() != c.get(f, ""):
                if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", v.strip()):
                    raise HTTPException(400, f"The TradeIndia {'User ID' if f == 'userid' else 'Profile ID'} should be letters and numbers only")
                upd[f] = v.strip()
                new_creds = True
    if source == "indiamart_email" and body.account_id is not None and body.account_id != c.get("account_id"):
        acct = await db.email_accounts.find_one({"id": body.account_id, "user_id": user["id"]}, {"_id": 0, "email": 1})
        if not acct:
            raise HTTPException(400, "Pick one of your mailboxes from Settings, Email Accounts")
        upd.update({"account_id": body.account_id, "account_email": acct["email"]})
        new_creds = True
    if key and source != "indiamart_email":
        if len(key) < 8 or len(key) > 200 or re.search(r"\s", key):
            raise HTTPException(400, "That key doesn't look right. Copy it again without spaces.")
        upd.update({"key_encrypted": _enc(key), "key_hint": _ml.mask_secret(key)})
        new_creds = True
    if body.enabled is not None:
        upd["enabled"] = bool(body.enabled)
    if body.interval_min is not None:
        upd["interval_min"] = _ml.clamp_interval(body.interval_min)
    if new_creds:
        upd.update({"connected_at": now_iso(), "connected_by": user["name"], "synced_until": "",
                    "last_error": "", "last_error_kind": "", "blocked_until": "", "enabled": upd.get("enabled", True)})
        upd.setdefault("interval_min", _ml.clamp_interval(c.get("interval_min", _ml.DEFAULT_INTERVAL_MIN)))
    if upd:
        await db.settings.update_one({"_id": _ML_KEY}, {"$set": {f"{source}.{k}": v for k, v in upd.items()}}, upsert=True)
    if new_creds:
        await write_audit(user["name"], f"{source}_connect", "settings", source, {})
        merged = {**c, **upd}
        if _ml_has_creds(source, merged):
            # Check the new details straight away, so a wrong key shows up now, not in 15 minutes.
            res = await _ml_run(source, user["name"])
            return {"status": res["status"], "test": {k: res.get(k) for k in ("ok", "added", "fetched", "skipped", "message", "next_allowed_at")}}
    return {"status": _ml_public(source, ((await _ml_cfg()).get(source) or {})), "test": None}


@api.post("/settings/marketplaces/{source}/disconnect")
async def disconnect_marketplace(source: str, user=Depends(require_roles("admin"))):
    _ml_check_source(source)
    await db.settings.update_one({"_id": _ML_KEY}, {"$unset": {source: ""}}, upsert=True)
    await write_audit(user["name"], f"{source}_disconnect", "settings", source, {})
    return {"status": _ml_public(source, {})}


@api.get("/leads/marketplaces")
async def marketplace_leads_status(user=Depends(require_roles("admin", "manager", "sales", "marketing"))):
    """For the Leads page: which marketplaces are connected and when they were last checked."""
    cfg = await _ml_cfg()
    out = {}
    for s in _ML_SOURCES:
        p = _ml_public(s, cfg.get(s) or {})
        out[s] = {k: p[k] for k in ("label", "connected", "enabled", "last_ok_at", "last_added",
                                    "last_error", "next_check_at", "interval_min")}
    return out


@api.post("/leads/marketplaces/sync")
async def marketplace_leads_sync(source: str = Query("all"), user=Depends(require_roles("admin", "manager", "sales"))):
    """Check IndiaMART and/or TradeIndia now instead of waiting for the next automatic check."""
    sources = _ML_SOURCES if source == "all" else (source,)
    for s in sources:
        _ml_check_source(s)
    results = []
    for s in sources:
        res = await _ml_run(s, user["name"])
        res.pop("status", None)
        results.append(res)
    return {"results": results, "added": sum(r.get("added", 0) for r in results)}


@api.post("/integrations/indiamart/sync")
async def indiamart_sync(user=Depends(require_roles("admin", "manager", "sales"))):
    """Kept for older screens and scripts; same as checking IndiaMART from the Leads page."""
    res = await _ml_run("indiamart", user["name"])
    if res.get("skipped") == "not_connected":
        raise HTTPException(400, "IndiaMART isn't connected. Add the key in Settings, IndiaMART & TradeIndia.")
    if not res["ok"]:
        raise HTTPException(400, res.get("message") or "IndiaMART check failed")
    return {"added": res.get("added", 0), "fetched": res.get("fetched", 0), "skipped": res.get("skipped")}

# ---------- TradeIndia webhook ----------
class TradeIndiaLead(BaseModel):
    name: Optional[str] = ""
    company: Optional[str] = ""
    phone: Optional[str] = ""
    mobile: Optional[str] = ""
    email: Optional[str] = ""
    message: Optional[str] = ""
    product: Optional[str] = ""
    city: Optional[str] = ""
    state: Optional[str] = ""
    external_id: Optional[str] = ""

@api.post("/integrations/tradeindia/webhook")
async def tradeindia_webhook(payload: TradeIndiaLead, token: str = Query(...)):
    cfg = await get_setting("integrations")
    expected = cfg.get("tradeindia_webhook_secret") or ""
    if not expected or token != expected:
        raise HTTPException(401, "Invalid webhook token")
    name = payload.name or "Unknown"
    phone = payload.mobile or payload.phone or ""
    if payload.external_id and await db.leads.find_one({"external_id": payload.external_id}):
        return {"ok": True, "skipped": "duplicate"}
    lead = {
        "id": new_id(),
        "external_id": payload.external_id or "",
        "name": name, "company": payload.company or "",
        "phone": phone, "email": payload.email or "",
        "source": "tradeindia",
        "requirement": payload.product or payload.message or "",
        "status": "new",
        "notes": f"City: {payload.city or ''}, State: {payload.state or ''}",
        "created_at": now_iso(),
    }
    await db.leads.insert_one(lead)
    return {"ok": True}

# ---------- Customer POs and payments received, read from a mailbox ----------
# Parsing lives in mail_docs.py. Here: settings, the read-only IMAP read, storage, matching to
# customers and invoices, linking each PO to its customer, and turning a payment into a Payment-In.
#
# Settings: db.settings _id "mail_docs": account_id, account_email, enabled, interval_min,
#   read_pos, read_payments, auto_record_payments, skip_accounts (last 4 digits of
#   bank accounts whose credits are not business receipts), connected_at, synced_until,
#   last_call_at, last_ok_at, last_found, last_error, accounts_seen.
# Found mail: db.email_docs (one row per PO mail or payment), PDFs in db.email_doc_files, and
# message ids already looked at in db.email_docs_seen so a mail is read once.
#
# What happens without a person:
#   - a PO is linked to its customer (by GSTIN, then email domain, then name) and kept with its PDF.
#     No sale order is made: Neel asked for the POs to be linked to customers only. A PO whose
#     customer isn't known waits for a person to pick or add the customer.
#   - a payment is only listed. With auto_record_payments (off by default) one whose customer is
#     certain becomes a Payment-In. Off by default because the same money may also arrive through
#     the Vyapar import or the bank statement screen, and a payment counted twice is worse than
#     one that waits a day for a click.
# Payments found on the very first read (the last 30 days) are only listed, never recorded.
import mail_docs as _md

_MD_KEY = "mail_docs"
_MD_FIRST_LOOKBACK = timedelta(days=30)
_MD_OVERLAP = timedelta(days=2)
_MD_MAX_FETCH = 200
_MD_FREE_MAIL = {"gmail.com", "googlemail.com", "yahoo.com", "yahoo.co.in", "outlook.com", "hotmail.com",
                 "rediffmail.com", "live.com", "icloud.com"}


def _md_public(c: Dict[str, Any]) -> Dict[str, Any]:
    connected = bool(c.get("account_id"))
    interval = _ml.clamp_interval(c.get("interval_min", _ml.DEFAULT_INTERVAL_MIN))
    last_call = _ml_parse(c.get("last_call_at"))
    next_at = ""
    if connected and c.get("enabled", True):
        next_at = _ml_iso((last_call + timedelta(minutes=interval)) if last_call else _ml_now())
    return {
        "connected": connected, "account_id": c.get("account_id", ""), "account_email": c.get("account_email", ""),
        "enabled": bool(c.get("enabled", True)), "interval_min": interval,
        "read_pos": bool(c.get("read_pos", True)), "read_payments": bool(c.get("read_payments", True)),
        "auto_record_payments": bool(c.get("auto_record_payments", False)),
        "skip_accounts": c.get("skip_accounts", []), "accounts_seen": c.get("accounts_seen", []),
        "connected_at": c.get("connected_at", ""), "connected_by": c.get("connected_by", ""),
        "last_ok_at": c.get("last_ok_at", ""), "last_found": c.get("last_found", 0),
        "last_error": c.get("last_error", ""), "next_check_at": next_at,
    }


async def _md_cfg() -> Dict[str, Any]:
    return await get_setting(_MD_KEY) or {}


async def _md_own() -> Dict[str, Any]:
    s = await get_setting("integrations") or {}
    names = [n for n in (s.get("company_name"), "Denplex Engineering Company") if n]
    return {"gstin": (s.get("company_gstin") or "24AALFD1671P1Z2").upper().strip(), "names": names}


def _md_all_mail_folder(m: imaplib.IMAP4_SSL) -> str:
    """Gmail files most business mail under labels and out of the inbox (POs, bank alerts and
    payment advices all skip it), so read the All Mail folder where the server has one."""
    try:
        typ, data = m.list()
        for row in (data or []):
            s = row.decode("utf-8", "replace") if isinstance(row, bytes) else str(row)
            if "\\All" in s:
                mm = re.search(r'"([^"]+)"\s*$', s) or re.search(r"\s(\S+)$", s)
                if mm:
                    return mm.group(1)
    except Exception:
        pass
    return "INBOX"


_MD_HDR = re.compile(rb"^(From|Subject|Message-ID|Date):\s*(.*(?:\r?\n[ \t].*)*)", re.I | re.M)


def _md_wanted_header(frm: str, subject: str, read_pos: bool, read_payments: bool) -> bool:
    addr = parseaddr(frm)[1].lower()
    if read_payments and (_md.is_bank_sender(addr) or _md._SUBJ_ADVICE.search(subject or "")):
        return True
    if read_pos and _md._SUBJ_PO.search(subject or "") and not re.search(r"quot", subject or "", re.I):
        return True
    return False


def _md_fetch_sync(host: str, port: int, login: str, password: str, since: datetime, seen: set,
                   read_pos: bool, read_payments: bool) -> List[bytes]:
    """Read-only: the folder is opened read-only and every fetch uses BODY.PEEK, so nothing is
    marked as read, moved or labelled. Headers first, then full mails only for the few that can
    be a PO or a payment."""
    out: List[bytes] = []
    m = imaplib.IMAP4_SSL(host, int(port), timeout=60)
    try:
        m.login(login, password)
        folder = _md_all_mail_folder(m)
        typ, _ = m.select(f'"{folder}"' if " " in folder and not folder.startswith('"') else folder, readonly=True)
        if typ != "OK":
            m.select("INBOX", readonly=True)
        typ, data = m.search(None, "SINCE", _md.imap_since(since))
        if typ != "OK" or not data or not data[0]:
            return out
        ids = data[0].split()
        wanted: List[bytes] = []
        for i in range(0, len(ids), 300):
            chunk = b",".join(ids[i:i + 300])
            typ, rows = m.fetch(chunk, "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT MESSAGE-ID DATE)])")
            if typ != "OK":
                continue
            for part in rows or []:
                if not (isinstance(part, tuple) and len(part) >= 2):
                    continue
                num = part[0].split()[0]
                hdr = {k.decode().lower(): v for k, v in
                       ((mm.group(1), mm.group(2)) for mm in _MD_HDR.finditer(part[1] or b""))}
                mid = _md.decode_str(hdr.get("message-id", b"").decode("utf-8", "replace")).strip().strip("<>")
                if mid and mid in seen:
                    continue
                frm = _md.decode_str(hdr.get("from", b"").decode("utf-8", "replace"))
                subj = _md.decode_str(re.sub(rb"\r?\n[ \t]+", b" ", hdr.get("subject", b"")).decode("utf-8", "replace"))
                if parseaddr(frm)[1].lower() == login.lower():
                    continue
                if _md_wanted_header(frm, subj, read_pos, read_payments):
                    wanted.append(num)
        for num in wanted[-_MD_MAX_FETCH:]:
            typ, msg_data = m.fetch(num, "(BODY.PEEK[])")
            if typ != "OK" or not msg_data:
                continue
            for part in msg_data:
                if isinstance(part, tuple) and len(part) >= 2 and isinstance(part[1], (bytes, bytearray)):
                    out.append(bytes(part[1]))
                    break
    finally:
        try:
            m.logout()
        except Exception:
            pass
    return out


async def _md_customers() -> List[Dict[str, Any]]:
    return await db.customers.find({}, {"_id": 0, "id": 1, "name": 1, "gstin": 1, "email": 1, "created_at": 1}).to_list(20000)


def _md_pick_branch(cands: List[Dict[str, Any]], hint: str) -> Dict[str, Any]:
    """Several customer records can share one GSTIN or name ("ASTRAL LIMITED (Dholka)", ...).
    Prefer the one whose bracketed branch appears in the PO's ship-to text."""
    hint_u = (hint or "").upper()
    for c in cands:
        br = re.findall(r"\(([^)]+)\)", c.get("name") or "")
        if br and any(b.strip().upper() and b.strip().upper() in hint_u for b in br):
            return c
    return sorted(cands, key=lambda c: c.get("created_at") or "")[0]


async def _md_match_po_customer(po: Dict[str, Any], from_email: str, custs: List[Dict[str, Any]]):
    """(customer, how) for a PO, or (None, '')."""
    hint = f"{po.get('ship_to', '')} {po.get('buyer_name', '')}"
    for g in po.get("buyer_gstins") or []:
        cands = [c for c in custs if (c.get("gstin") or "").upper().strip() == g]
        if cands:
            return _md_pick_branch(cands, hint), f"GSTIN {g}"
    dom = _md.domain_of(from_email)
    if dom and dom not in _MD_FREE_MAIL:
        cands = [c for c in custs if _md.domain_of(c.get("email") or "") == dom]
        if cands:
            return _md_pick_branch(cands, hint), f"email domain {dom}"
    if po.get("buyer_name"):
        cands = [c for c in custs if _md.names_match(po["buyer_name"], c.get("name") or "")]
        if cands:
            return _md_pick_branch(cands, hint), "company name"
    return None, ""


async def _md_settled_open_invoices(customer_ids: List[str]) -> List[Dict[str, Any]]:
    invs = await db.invoices.find({"customer_id": {"$in": customer_ids}},
                                  {"_id": 0, "id": 1, "code": 1, "date": 1, "total": 1, "customer_id": 1,
                                   "customer_name": 1}).to_list(20000)
    settled = await _settled_per_invoice([i["id"] for i in invs]) if invs else {}
    out = []
    for i in invs:
        bal = round(float(i.get("total") or 0) - settled.get(i["id"], 0), 2)
        out.append({**i, "outstanding": bal})
    return out


async def _md_match_payment(p: Dict[str, Any], custs: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Who paid and which invoices it settles. Returns customer_id/name, how, candidates and a
    suggested allocation; nothing is written."""
    amount = float(p.get("amount") or 0)
    res: Dict[str, Any] = {"customer_id": "", "customer_name": "", "match_reason": "", "candidates": [],
                           "allocations": [], "certain": False}
    # 1. Invoice numbers in a payment advice name the invoices, and so the customer.
    refs = [_md.invoice_key(r) for r in p.get("invoice_refs") or [] if _md.invoice_key(r)]
    if refs:
        invs = await db.invoices.find({}, {"_id": 0, "id": 1, "code": 1, "customer_id": 1, "customer_name": 1,
                                           "total": 1, "date": 1}).to_list(50000)
        hits = []
        for i in invs:
            k = _md.invoice_key(i.get("code") or "")
            if k and any(k == r or (len(k) >= len(r) and k[-len(r):] == r) or (len(r) > len(k) and r[-len(k):] == k and len(k) >= 2) for r in refs):
                hits.append(i)
        if hits and len({h["customer_id"] for h in hits}) == 1:
            open_ = {i["id"]: i for i in await _md_settled_open_invoices([hits[0]["customer_id"]])}
            left = amount
            for h in hits:
                bal = open_.get(h["id"], {}).get("outstanding", 0)
                if bal > 0.01 and left > 0.01:
                    a = round(min(bal, left), 2)
                    res["allocations"].append({"document_id": h["id"], "document_code": h.get("code", ""),
                                               "document_type": "invoice", "amount": a, "tds_amount": 0})
                    left -= a
            res.update({"customer_id": hits[0]["customer_id"], "customer_name": hits[0].get("customer_name", ""),
                        "match_reason": "invoice " + ", ".join(h.get("code", "") for h in hits), "certain": True})
            return res
    # 2. A bank-reconciliation rule already ties this narration name to a customer.
    payer = p.get("payer") or ""
    cands: List[Dict[str, Any]] = []
    how = ""
    if payer and "*" not in payer:
        rule = await db.bank_rules.find_one({"key": _bank_name_key(payer), "party_type": "customer"}, {"_id": 0})
        if rule and rule.get("party_id"):
            c = next((c for c in custs if c["id"] == rule["party_id"]), None)
            if c:
                cands, how = [c], "saved bank rule"
    # 3. The payer's name (banks cut it short; HSBC masks it).
    if not cands and payer:
        if "*" in payer:
            cands = [c for c in custs if _md.masked_name_matches(payer, c.get("name") or "")]
        else:
            cands = [c for c in custs if _md.names_match(payer, c.get("name") or "")]
        how = "payer name"
    if not cands:
        return res
    open_invs = [i for i in await _md_settled_open_invoices([c["id"] for c in cands]) if i["outstanding"] > 0.01]
    exact = [i for i in open_invs if abs(i["outstanding"] - amount) <= 1.0]
    res["candidates"] = [{"id": c["id"], "name": c.get("name", "")} for c in cands[:8]]
    if len(exact) == 1:
        i = exact[0]
        res.update({"customer_id": i["customer_id"], "customer_name": i.get("customer_name", ""),
                    "match_reason": f"{how}, and invoice {i.get('code', '')} is open for this amount", "certain": True,
                    "allocations": [{"document_id": i["id"], "document_code": i.get("code", ""), "document_type": "invoice",
                                     "amount": round(min(i["outstanding"], amount), 2), "tds_amount": 0}]})
    elif len(cands) == 1:
        res.update({"customer_id": cands[0]["id"], "customer_name": cands[0].get("name", ""),
                    "match_reason": how, "certain": how == "saved bank rule" or len(_md.name_key(payer)) >= 8})
    return res


async def _md_store_file(name: str, data: bytes) -> str:
    if not data:
        return ""
    fid = new_id()
    await db.email_doc_files.insert_one({"id": fid, "name": name or "attachment.pdf", "data": data,
                                         "size": len(data), "created_at": now_iso()})
    return fid


async def _md_po_on_file(customer_id: str, po_number: str) -> Dict[str, str]:
    """Where this customer's PO number already shows in the ERP (a sale order or an invoice), for
    the list to show. Nothing is changed."""
    out: Dict[str, str] = {}
    if not po_number:
        return out
    so = await db.sale_orders.find_one({"customer_id": customer_id, "po_number": po_number}, {"_id": 0, "code": 1})
    if so:
        out["on_sale_order_code"] = so.get("code", "")
    inv = await db.invoices.find_one({"customer_id": customer_id, "po_number": po_number}, {"_id": 0, "code": 1})
    if inv:
        out["on_invoice_code"] = inv.get("code", "")
    return out


async def _md_record_payment(d: Dict[str, Any], party_id: str, party_name: str,
                             allocations: List[Dict[str, Any]], by: str) -> Dict[str, Any]:
    p = d.get("payment") or {}
    ref = (p.get("ref") or "")[:40]
    if ref:
        dup = await db.payments_in.find_one({"ref_no": ref}, {"_id": 0, "id": 1, "code": 1})
        if dup:
            return {"duplicate": True, **dup}
    bits = [f"{p.get('bank') or 'Bank'} {'credit alert' if p.get('source') == 'bank_alert' else 'payment advice'}"]
    if p.get("account_last4"):
        bits.append(f"into account ending {p['account_last4']}")
    if p.get("narration"):
        bits.append(f"({p['narration']})")
    if p.get("invoice_refs"):
        bits.append("for " + ", ".join(p["invoice_refs"]))
    pay = PaymentIn(party_id=party_id, party_name=party_name, date=p.get("date") or str(d.get("received_at", ""))[:10],
                    amount=float(p.get("amount") or 0), payment_type="UPI" if p.get("mode") == "UPI" else "Bank Transfer",
                    ref_no=ref, bank_name=p.get("bank") or "", notes="From email: " + " ".join(bits),
                    allocations=[PaymentAllocation(**a) for a in allocations or []])
    doc = pay.model_dump()
    doc["code"] = await gen_code("PMT-IN", "payment_in")
    _recalc_payment_status(doc)
    doc.update({"source": "email", "email_doc_id": d["id"]})
    await db.payments_in.insert_one(doc)
    await _refresh_invoice_paid_status([a.get("document_id") for a in doc.get("allocations") or [] if a.get("document_type") == "invoice"])
    await write_audit(by, "payment_in_from_email", "payment_in", doc["id"], {"amount": doc["amount"], "party": party_name})
    return doc


async def _md_merge_payment(new: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """A bank alert and the payer's advice describe one payment. Same amount, within 3 days, and a
    payer name that fits -> the same row, so the advice's invoice numbers sit with the bank's
    reference."""
    p = new["payment"]
    other = "advice" if p["source"] == "bank_alert" else "bank_alert"
    d0 = _ml_parse(p.get("date") or "") or _ml_now()
    lo, hi = (d0 - timedelta(days=3)).date().isoformat(), (d0 + timedelta(days=3)).date().isoformat()
    rows = await db.email_docs.find({"kind": "payment", "payment.amount": p["amount"], "sources": {"$ne": p["source"]},
                                     "payment.date": {"$gte": lo, "$lte": hi}}, {"_id": 0}).to_list(20)
    for r in rows:
        rp = r.get("payment") or {}
        if other not in (r.get("sources") or [rp.get("source")]):
            continue
        a, b = (p.get("payer") or ""), (rp.get("payer") or "")
        if a and b:
            ok = (_md.masked_name_matches(a, b) if "*" in a else _md.masked_name_matches(b, a) if "*" in b else _md.names_match(a, b))
            if not ok:
                continue
        return r
    return None


async def _md_handle(found: Dict[str, Any], cfg: Dict[str, Any], mailbox: str, act: bool) -> Optional[str]:
    """Store one parsed mail and, where allowed, act on it. Returns the new row's status or None."""
    kind = found["kind"]
    if await db.email_docs.find_one({"message_ids": found["message_id"]}, {"_id": 1}):
        return None
    now = now_iso()
    custs = await _md_customers()
    base = {k: found.get(k) for k in ("from_email", "from_name", "subject", "received_at")}
    if kind == "payment":
        p = found["payment"]
        last4 = p.get("account_last4") or ""
        if last4 and last4 in (cfg.get("skip_accounts") or []):
            return None
        if last4 and last4 not in (cfg.get("accounts_seen") or []):
            await db.settings.update_one({"_id": _MD_KEY}, {"$addToSet": {"accounts_seen": last4}})
        ref = (p.get("ref") or "").upper()
        if ref and await db.email_docs.find_one({"kind": "payment", "refs": ref}, {"_id": 1}):
            # IndusInd sends two alerts for one credit; same reference, same money.
            await db.email_docs.update_one({"refs": ref}, {"$addToSet": {"message_ids": found["message_id"]}})
            return None
        fid = await _md_store_file(found.get("pdf_name", ""), found.get("pdf_bytes") or b"")
        twin = await _md_merge_payment(found)
        if twin:
            tp = dict(twin.get("payment") or {})
            if p["source"] == "bank_alert":   # the bank's own reference and name win
                tp.update({k: p[k] for k in ("bank", "account_last4", "mode", "ref", "ifsc", "payer", "narration", "date") if p.get(k)})
            else:
                tp["invoice_refs"] = p.get("invoice_refs") or []
                tp["advice_ref"] = p.get("advice_ref", "")
                tp["advice_payer"] = p.get("payer", "")
            upd = {"payment": tp, "updated_at": now}
            if fid:
                upd["file_id"] = fid
            if twin.get("status") == "needs_review":
                upd.update(await _md_match_payment(tp, custs))
            await db.email_docs.update_one({"id": twin["id"]}, {"$set": upd, "$addToSet": {
                "message_ids": found["message_id"], "sources": p["source"], **({"refs": ref} if ref else {})}})
            return None
        m = await _md_match_payment(p, custs)
        doc = {"id": new_id(), "kind": "payment", "status": "needs_review", **base, "mailbox": mailbox,
               "message_ids": [found["message_id"]], "sources": [p["source"]], "refs": [ref] if ref else [],
               "payment": p, "file_id": fid, **m, "found_on_first_read": not act, "created_at": now, "updated_at": now}
        if ref:
            dup = await db.payments_in.find_one({"ref_no": ref[:40]}, {"_id": 0, "id": 1, "code": 1})
            if dup:
                doc.update({"status": "already_in_erp", "payment_in_id": dup["id"], "payment_in_code": dup.get("code", "")})
        if doc["status"] == "needs_review" and act and cfg.get("auto_record_payments") and m.get("certain") and m.get("customer_id"):
            pay = await _md_record_payment(doc, m["customer_id"], m["customer_name"], m.get("allocations") or [], "email (automatic)")
            doc.update({"status": "already_in_erp" if pay.get("duplicate") else "recorded",
                        "payment_in_id": pay["id"], "payment_in_code": pay.get("code", ""), "done_by": "automatic"})
        await db.email_docs.insert_one(doc)
        return doc["status"]

    po = found["po"]
    fid = await _md_store_file(found.get("pdf_name", ""), found.get("pdf_bytes") or b"")
    cust, how = await _md_match_po_customer(po, found.get("from_email", ""), custs)
    doc = {"id": new_id(), "kind": "customer_po", "status": "linked" if cust else "needs_review", **base,
           "mailbox": mailbox, "message_ids": [found["message_id"]], "po": po, "readable": bool(found.get("readable")),
           "file_id": fid, "pdf_name": found.get("pdf_name", ""),
           "customer_id": cust["id"] if cust else "", "customer_name": cust.get("name", "") if cust else "",
           "match_reason": how, "done_by": "automatic" if cust else "", "found_on_first_read": not act,
           "created_at": now, "updated_at": now}
    if cust and po.get("po_number"):
        doc.update(await _md_po_on_file(cust["id"], po["po_number"]))
    if po.get("po_number"):
        # A revised PO (rate or quantity changed after we asked) comes as a second mail: say so.
        prev = await db.email_docs.find_one({"kind": "customer_po", "po.po_number": po["po_number"],
                                             "customer_id": doc["customer_id"] or {"$exists": True}},
                                            {"_id": 0, "id": 1}, sort=[("received_at", -1)])
        if prev:
            doc["revision_of"] = prev["id"]
    await db.email_docs.insert_one(doc)
    return doc["status"]


async def _md_run(by: str = "auto", gap: Optional[timedelta] = None) -> Dict[str, Any]:
    cfg = await _md_cfg()
    if not cfg.get("account_id"):
        return {"ok": False, "skipped": "not_connected", "message": "Pick the mailbox in Settings first."}
    now = _ml_now()
    cutoff = _ml_iso(now - (gap or timedelta(minutes=1)))
    claimed = await db.settings.find_one_and_update(
        {"_id": _MD_KEY, "$or": [{"last_call_at": {"$exists": False}}, {"last_call_at": ""}, {"last_call_at": {"$lt": cutoff}}]},
        {"$set": {"last_call_at": _ml_iso(now)}})
    if not claimed:
        return {"ok": True, "skipped": "too_soon", "found": 0, "message": "The mailbox was read a moment ago."}
    a = await db.email_accounts.find_one({"id": cfg["account_id"]})
    if not a:
        await db.settings.update_one({"_id": _MD_KEY}, {"$set": {"last_error": "The mailbox chosen here was removed from Email Accounts. Pick another one."}})
        return {"ok": False, "message": "The mailbox chosen here was removed from Email Accounts."}
    pw = _dec(a.get("encrypted_password", ""))
    last = _ml_parse(cfg.get("synced_until"))
    first_read = last is None
    since = (last - _MD_OVERLAP) if last else (now - _MD_FIRST_LOOKBACK)
    seen_rows = await db.email_docs_seen.find({"mailbox": a["email"], "at": {"$gte": _ml_iso(since - timedelta(days=1))}},
                                              {"_id": 0, "mid": 1}).to_list(50000)
    seen = {r["mid"] for r in seen_rows}
    async for r in db.email_docs.find({"mailbox": a["email"]}, {"_id": 0, "message_ids": 1}):
        seen.update(r.get("message_ids") or [])
    result: Dict[str, Any] = {"ok": False, "found": 0, "linked": 0, "payments": 0}
    upd: Dict[str, Any] = {}
    try:
        raws = await asyncio.to_thread(_md_fetch_sync, a["imap_host"], a["imap_port"], a["email"], pw, since, seen,
                                       bool(cfg.get("read_pos", True)), bool(cfg.get("read_payments", True)))
        own = await _md_own()
        want = tuple(x for x, on in (("po", cfg.get("read_pos", True)), ("payment", cfg.get("read_payments", True))) if on)
        connected_at = _ml_parse(cfg.get("connected_at"))
        found = 0
        for raw in raws:
            try:
                f = _md.classify(raw, a["email"], own["gstin"], own["names"], want)
            except Exception as e:
                logging.warning("mail_docs parse error: %s", type(e).__name__)
                f = None
            mid = None
            if f:
                mid = f["message_id"]
                rec = _ml_parse(f.get("received_at"))
                act = not first_read and not (connected_at and rec and rec < connected_at)
                st = await _md_handle(f, cfg, a["email"], act)
                if st:
                    found += 1
                    result["linked"] += st == "linked"
                    result["payments"] += st == "recorded"
            else:
                try:
                    mid = _md.message_meta(emaillib.message_from_bytes(raw))["message_id"]
                except Exception:
                    mid = None
            if mid:
                await db.email_docs_seen.update_one({"mailbox": a["email"], "mid": mid},
                                                    {"$setOnInsert": {"at": _ml_iso(now)}}, upsert=True)
        result.update({"ok": True, "found": found, "read": len(raws)})
        upd.update({"last_ok_at": _ml_iso(now), "last_found": found, "last_error": "", "synced_until": _ml_iso(now)})
    except imaplib.IMAP4.error:
        upd["last_error"] = f"Couldn't sign in to {a['email']}. Check the app password in Settings, Email Accounts."
        result["message"] = upd["last_error"]
    except Exception as e:
        upd["last_error"] = _ml.redact(f"Couldn't read {a['email']}: {type(e).__name__}", [pw])
        result["message"] = upd["last_error"]
    await db.settings.update_one({"_id": _MD_KEY}, {"$set": upd})
    if by != "auto":
        await write_audit(by, "mail_docs_read", "email_docs", None, {k: result.get(k) for k in ("found", "linked", "payments", "ok")})
    result["status"] = _md_public(await _md_cfg())
    return result


async def _md_loop():
    await asyncio.sleep(95)
    while True:
        try:
            c = await _md_cfg()
            if c.get("account_id") and c.get("enabled", True):
                gap = timedelta(minutes=_ml.clamp_interval(c.get("interval_min", _ml.DEFAULT_INTERVAL_MIN)))
                await _md_run("auto", gap - timedelta(seconds=30))
        except Exception as e:
            try: logging.warning("mail docs loop error: %s", type(e).__name__)
            except Exception: pass
        await asyncio.sleep(60)


@app.on_event("startup")
async def _md_startup():
    try:
        await db.email_docs.create_index("id", unique=True)
        await db.email_docs.create_index("message_ids")
        await db.email_docs.create_index("refs")
        await db.email_docs_seen.create_index([("mailbox", 1), ("mid", 1)], unique=True)
        await db.email_doc_files.create_index("id", unique=True)
    except Exception as e:
        logging.warning("mail docs index: %s", type(e).__name__)
    try:
        asyncio.create_task(_md_loop())
    except Exception:
        pass


class MailDocsSettingsIn(BaseModel):
    account_id: Optional[str] = None
    enabled: Optional[bool] = None
    interval_min: Optional[int] = None
    read_pos: Optional[bool] = None
    read_payments: Optional[bool] = None
    auto_record_payments: Optional[bool] = None
    skip_accounts: Optional[List[str]] = None


@api.get("/settings/mail-docs")
async def get_mail_docs_settings(user=Depends(require_roles("admin"))):
    return _md_public(await _md_cfg())


@api.put("/settings/mail-docs")
async def put_mail_docs_settings(body: MailDocsSettingsIn, user=Depends(require_roles("admin"))):
    c = await _md_cfg()
    upd: Dict[str, Any] = {}
    new_box = False
    if body.account_id is not None and body.account_id != c.get("account_id"):
        acct = await db.email_accounts.find_one({"id": body.account_id, "user_id": user["id"]}, {"_id": 0, "email": 1})
        if not acct:
            raise HTTPException(400, "Pick one of your mailboxes from Settings, Email Accounts")
        upd.update({"account_id": body.account_id, "account_email": acct["email"], "connected_at": now_iso(),
                    "connected_by": user["name"], "synced_until": "", "last_call_at": "", "last_error": ""})
        new_box = True
    for f in ("enabled", "read_pos", "read_payments", "auto_record_payments"):
        v = getattr(body, f)
        if v is not None:
            upd[f] = bool(v)
    if body.interval_min is not None:
        upd["interval_min"] = _ml.clamp_interval(body.interval_min)
    if body.skip_accounts is not None:
        upd["skip_accounts"] = sorted({re.sub(r"\D", "", x)[-4:] for x in body.skip_accounts if re.sub(r"\D", "", x)})
    if upd:
        await db.settings.update_one({"_id": _MD_KEY}, {"$set": upd}, upsert=True)
        await write_audit(user["name"], "mail_docs_settings", "settings", _MD_KEY, {k: v for k, v in upd.items() if k != "account_id"})
    if new_box:
        res = await _md_run(user["name"])
        return {"status": res["status"], "test": {k: res.get(k) for k in ("ok", "found", "message", "skipped")}}
    return {"status": _md_public(await _md_cfg()), "test": None}


@api.post("/settings/mail-docs/disconnect")
async def disconnect_mail_docs(user=Depends(require_roles("admin"))):
    await db.settings.update_one({"_id": _MD_KEY}, {"$set": {"account_id": "", "account_email": "", "synced_until": ""}}, upsert=True)
    await write_audit(user["name"], "mail_docs_disconnect", "settings", _MD_KEY, {})
    return {"status": _md_public(await _md_cfg())}


_MD_READ_ROLES = ("admin", "manager", "sales", "accountant")


@api.get("/email-docs")
async def list_email_docs(kind: str = Query("all"), status: str = Query("all"), customer_id: str = Query(""),
                          user=Depends(require_roles(*_MD_READ_ROLES))):
    q: Dict[str, Any] = {}
    if customer_id:
        q["customer_id"] = customer_id
    if kind in ("customer_po", "payment"):
        q["kind"] = kind
    if status == "open":
        q["status"] = "needs_review"
    elif status != "all":
        q["status"] = status
    rows = await db.email_docs.find(q, {"_id": 0}).sort("received_at", -1).to_list(2000)
    counts: Dict[str, int] = {}
    async for r in db.email_docs.aggregate([{"$match": {"status": "needs_review"}}, {"$group": {"_id": "$kind", "n": {"$sum": 1}}}]):
        counts[r["_id"]] = r["n"]
    cfg = _md_public(await _md_cfg())
    return {"rows": rows, "open": counts,
            "status": {k: cfg[k] for k in ("connected", "account_email", "enabled", "last_ok_at", "last_error",
                                            "next_check_at", "auto_record_payments")}}


@api.post("/email-docs/check")
async def check_email_docs(user=Depends(require_roles(*_MD_READ_ROLES))):
    res = await _md_run(user["name"])
    res.pop("status", None)
    return res


@api.get("/email-docs/{did}/pdf")
async def email_doc_pdf(did: str, user=Depends(require_roles(*_MD_READ_ROLES))):
    d = await db.email_docs.find_one({"id": did}, {"_id": 0, "file_id": 1})
    if not d or not d.get("file_id"):
        raise HTTPException(404, "No PDF with this mail")
    f = await db.email_doc_files.find_one({"id": d["file_id"]}, {"_id": 0})
    if not f:
        raise HTTPException(404, "No PDF with this mail")
    name = re.sub(r'[^\w. -]', "_", f.get("name") or "document.pdf")
    return Response(content=bytes(f["data"]), media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{name}"'})


class EmailDocActionIn(BaseModel):
    customer_id: Optional[str] = ""
    create_customer: bool = False        # PO from a buyer not yet in Customers: add it from the PO
    allocations: Optional[List[PaymentAllocation]] = None


@api.post("/email-docs/{did}/link")
async def email_doc_link_customer(did: str, body: EmailDocActionIn, user=Depends(require_roles("admin", "manager", "sales", "accountant"))):
    """Link a PO to the customer it came from: one picked from Customers, or a new customer made
    from the PO's buyer name and GSTIN. Also how a wrong automatic link is corrected."""
    d = await db.email_docs.find_one({"id": did, "kind": "customer_po"}, {"_id": 0})
    if not d:
        raise HTTPException(404, "PO not found")
    po = d.get("po") or {}
    if body.create_customer:
        name = po.get("buyer_name") or d.get("from_name") or ""
        if not name:
            raise HTTPException(400, "The PO doesn't name the buyer. Pick the customer instead.")
        g = (po.get("buyer_gstin") or "").upper()
        if g and await db.customers.find_one({"gstin": g}, {"_id": 1}):
            raise HTTPException(409, f"A customer with GSTIN {g} is already in Customers. Pick it instead.")
        c = Customer(name=name, gstin=g, email=d.get("from_email", ""),
                     contact_person=d.get("from_name", ""), customer_type="repeat")
        cust = c.model_dump()
        cust["code"] = await gen_code("CUST", "customer")
        await db.customers.insert_one(cust)
        await write_audit(user["name"], "customer_from_email_po", "customer", cust["id"], {"name": name})
    else:
        cust = await db.customers.find_one({"id": body.customer_id}, {"_id": 0})
        if not cust:
            raise HTTPException(400, "Pick the customer this PO is from.")
    upd = {"status": "linked", "customer_id": cust["id"], "customer_name": cust.get("name", ""),
           "match_reason": "picked by " + user["name"], "done_by": user["name"], "updated_at": now_iso(),
           "on_sale_order_code": "", "on_invoice_code": ""}
    upd.update(await _md_po_on_file(cust["id"], po.get("po_number", "")))
    await db.email_docs.update_one({"id": did}, {"$set": upd})
    await write_audit(user["name"], "email_po_linked", "email_doc", did, {"po": po.get("po_number"), "customer": cust.get("name")})
    return {"ok": True, "customer_id": cust["id"], "customer_name": cust.get("name", "")}


@api.get("/email-docs/{did}/payment-options")
async def email_doc_payment_options(did: str, customer_id: str = Query(""), user=Depends(require_roles(*_MD_READ_ROLES))):
    """For the Record payment box: the matched customer and that customer's open invoices."""
    d = await db.email_docs.find_one({"id": did, "kind": "payment"}, {"_id": 0})
    if not d:
        raise HTTPException(404, "Payment not found")
    cid = customer_id or d.get("customer_id") or ""
    invs = [i for i in await _md_settled_open_invoices([cid]) if i["outstanding"] > 0.01] if cid else []
    invs.sort(key=lambda i: str(i.get("date") or ""))
    return {"customer_id": cid, "allocations": d.get("allocations") if cid == d.get("customer_id") else [],
            "open_invoices": [{"id": i["id"], "code": i.get("code", ""), "date": str(i.get("date", ""))[:10],
                               "total": i.get("total"), "outstanding": i["outstanding"]} for i in invs]}


@api.post("/email-docs/{did}/record-payment")
async def email_doc_record_payment(did: str, body: EmailDocActionIn, user=Depends(require_roles("admin", "accountant"))):
    d = await db.email_docs.find_one({"id": did, "kind": "payment"}, {"_id": 0})
    if not d:
        raise HTTPException(404, "Payment not found")
    if d.get("payment_in_id"):
        raise HTTPException(409, f"Already recorded as {d.get('payment_in_code', '')}.")
    cust = await db.customers.find_one({"id": body.customer_id or d.get("customer_id")}, {"_id": 0, "id": 1, "name": 1})
    if not cust:
        raise HTTPException(400, "Pick the customer who paid.")
    allocs = [a.model_dump() for a in body.allocations] if body.allocations is not None else (
        d.get("allocations") if cust["id"] == d.get("customer_id") else [])
    amount = float((d.get("payment") or {}).get("amount") or 0)
    if sum(float(a.get("amount") or 0) for a in allocs) > amount + 0.01:
        raise HTTPException(400, "The invoices add up to more than the payment.")
    pay = await _md_record_payment(d, cust["id"], cust.get("name", ""), allocs, user["name"])
    st = "already_in_erp" if pay.get("duplicate") else "recorded"
    await db.email_docs.update_one({"id": did}, {"$set": {"status": st, "payment_in_id": pay["id"],
                                                         "payment_in_code": pay.get("code", ""), "customer_id": cust["id"],
                                                         "customer_name": cust.get("name", ""), "done_by": user["name"],
                                                         "updated_at": now_iso()}})
    # Remember who this narration name belongs to, the same rule the bank statement screen keeps.
    payer = (d.get("payment") or {}).get("payer") or ""
    key = _bank_name_key(payer) if payer and "*" not in payer else ""
    if key and len(key) >= 5:
        await db.bank_rules.update_one({"key": key}, {
            "$set": {"party_id": cust["id"], "party_type": "customer", "party_name": cust.get("name", "")},
            "$setOnInsert": {"id": new_id(), "key": key, "created_at": now_iso(), "created_by": user["name"],
                             "sample_narration": ((d.get("payment") or {}).get("narration") or "")[:140]}}, upsert=True)
    return {"ok": True, "status": st, "payment_in_id": pay["id"], "payment_in_code": pay.get("code", "")}


@api.post("/email-docs/{did}/ignore")
async def email_doc_ignore(did: str, undo: bool = Query(False), user=Depends(require_roles(*_MD_READ_ROLES))):
    d = await db.email_docs.find_one({"id": did}, {"_id": 0, "status": 1, "kind": 1, "customer_id": 1})
    if not d:
        raise HTTPException(404, "Not found")
    if undo:
        if d["status"] != "ignored":
            raise HTTPException(400, "Only an ignored row can be brought back.")
        back = "linked" if d.get("kind") == "customer_po" and d.get("customer_id") else "needs_review"
        await db.email_docs.update_one({"id": did}, {"$set": {"status": back, "updated_at": now_iso()}})
    else:
        if d["status"] not in ("needs_review", "linked"):
            raise HTTPException(400, "This one is already done.")
        await db.email_docs.update_one({"id": did}, {"$set": {"status": "ignored", "done_by": user["name"], "updated_at": now_iso()}})
    return {"ok": True}

# ---------- GSTR-1 / GSTR-3B CSV exports ----------
def _csv_response(rows: List[List[Any]], filename: str) -> Response:
    buf = io.StringIO()
    w = csv.writer(buf)
    for r in rows:
        w.writerow(r)
    return Response(content=buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})

@api.get("/accounting/gstr1.csv")
async def gstr1_csv(period_from: Optional[str] = None, period_to: Optional[str] = None,
                    user=Depends(require_roles("admin", "accountant", "ca"))):
    q = {}
    if period_from or period_to:
        q["date"] = {}
        if period_from: q["date"]["$gte"] = period_from
        if period_to: q["date"]["$lte"] = period_to
    invs = await db.invoices.find(q, {"_id": 0}).to_list(5000)
    rows: List[List[Any]] = [["GSTIN/UIN of Recipient", "Receiver Name", "Invoice Number", "Invoice Date",
                              "Invoice Value", "Place of Supply", "Reverse Charge", "Applicable % of Tax Rate",
                              "Invoice Type", "E-Commerce GSTIN", "Rate", "Taxable Value", "Cess Amount"]]
    for i in invs:
        # group lines by rate
        by_rate: Dict[float, float] = {}
        for ln in i.get("lines", []):
            r = float(ln.get("gst_rate", 0))
            amt = float(ln.get("qty", 0)) * float(ln.get("rate", 0))
            by_rate[r] = by_rate.get(r, 0) + amt
        for rate, taxable in by_rate.items():
            rows.append([
                i.get("customer_gstin", ""), i.get("customer_name", ""), i.get("code", ""),
                str(i.get("date", ""))[:10], round(i.get("total", 0), 2), i.get("place_of_supply", ""),
                "N", "", "Regular", "", rate, round(taxable, 2), 0,
            ])
    return _csv_response(rows, f"GSTR1_{period_from or 'all'}_{period_to or 'all'}.csv")

@api.get("/accounting/gstr3b.csv")
async def gstr3b_csv(period_from: Optional[str] = None, period_to: Optional[str] = None,
                     user=Depends(require_roles("admin", "accountant", "ca"))):
    q = {}
    if period_from or period_to:
        q["date"] = {}
        if period_from: q["date"]["$gte"] = period_from
        if period_to: q["date"]["$lte"] = period_to
    invs = await db.invoices.find(q, {"_id": 0}).to_list(5000)
    exq = q.copy()
    expenses = await db.expenses.find(exq, {"_id": 0}).to_list(5000)
    out_tax = sum(i.get("subtotal", 0) for i in invs)
    out_cgst = sum(i.get("cgst", 0) for i in invs)
    out_sgst = sum(i.get("sgst", 0) for i in invs)
    out_igst = sum(i.get("igst", 0) for i in invs)
    in_tax = sum(e.get("amount", 0) for e in expenses)
    in_gst = sum(e.get("gst_amount", 0) for e in expenses)
    rows = [
        ["GSTR-3B Summary", f"{period_from or ''} to {period_to or ''}"],
        [],
        ["3.1 Outward Supplies (Taxable)"],
        ["Nature", "Taxable Value", "IGST", "CGST", "SGST", "Cess"],
        ["(a) Outward taxable supplies (other than zero rated, nil rated and exempted)",
         round(out_tax, 2), round(out_igst, 2), round(out_cgst, 2), round(out_sgst, 2), 0],
        [],
        ["4. Eligible ITC"],
        ["Source", "IGST", "CGST", "SGST", "Cess"],
        ["(A)(5) All other ITC", round(in_gst/2, 2) if not any(i.get("is_interstate") for i in invs) else 0,
         round(in_gst/2, 2), round(in_gst/2, 2), 0],
        [],
        ["Net GST Payable", round(out_cgst + out_sgst + out_igst - in_gst, 2)],
        ["Output taxable total", round(out_tax, 2)],
        ["Input taxable total", round(in_tax, 2)],
    ]
    return _csv_response(rows, f"GSTR3B_{period_from or 'all'}_{period_to or 'all'}.csv")

# ---------- 2FA TOTP ----------
class TotpVerifyIn(BaseModel):
    code: str

@api.post("/auth/2fa/setup")
async def totp_setup(user=Depends(get_current_user)):
    u = await db.users.find_one({"id": user["id"]}, {"_id": 0})
    if u.get("totp_enabled"):
        raise HTTPException(400, "2FA already enabled")
    secret = pyotp.random_base32()
    await db.users.update_one({"id": user["id"]}, {"$set": {"totp_secret": secret, "totp_enabled": False}})
    uri = pyotp.totp.TOTP(secret).provisioning_uri(name=u["email"], issuer_name="Precision ERP")
    return {"secret": secret, "otpauth_url": uri}

@api.post("/auth/2fa/enable")
async def totp_enable(payload: TotpVerifyIn, request: Request, user=Depends(get_current_user)):
    u = await db.users.find_one({"id": user["id"]}, {"_id": 0})
    secret = u.get("totp_secret")
    if not secret:
        raise HTTPException(400, "Run setup first")
    if not pyotp.TOTP(secret).verify(payload.code, valid_window=1):
        raise HTTPException(400, "Invalid code")
    await db.users.update_one({"id": user["id"]}, {"$set": {"totp_enabled": True}})
    await write_audit(user["name"], "2fa_enable", "user", user["id"], request=request)
    return {"ok": True}

@api.post("/auth/2fa/disable")
async def totp_disable(payload: TotpVerifyIn, request: Request, user=Depends(get_current_user)):
    u = await db.users.find_one({"id": user["id"]}, {"_id": 0})
    if not u.get("totp_enabled"): return {"ok": True}
    if not pyotp.TOTP(u["totp_secret"]).verify(payload.code, valid_window=1):
        raise HTTPException(400, "Invalid code")
    await db.users.update_one({"id": user["id"]}, {"$set": {"totp_enabled": False, "totp_secret": ""}})
    await write_audit(user["name"], "2fa_disable", "user", user["id"], request=request)
    return {"ok": True}

@api.get("/auth/2fa/status")
async def totp_status(user=Depends(get_current_user)):
    u = await db.users.find_one({"id": user["id"]}, {"_id": 0})
    return {"enabled": bool(u.get("totp_enabled"))}



# ================ Email Accounts (Gmail App Password — SMTP + IMAP) ================
# No OAuth: users connect each Gmail/Workspace mailbox by providing the email + a
# Google "App Password" (16 chars). Same flow works for Outlook/Yahoo via SMTP/IMAP.

# Per-user-encrypted secrets use a Fernet key derived from JWT_SECRET so they survive
# restarts without an extra env var. If you ever need to rotate, change JWT_SECRET and
# users will be asked to reconnect their mailboxes.
def _email_fernet() -> Fernet:
    digest = hashlib.sha256((JWT_SECRET or "denplex-erp").encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))

def _enc(plain: str) -> str:
    if plain is None:
        plain = ""
    return _email_fernet().encrypt(plain.encode("utf-8")).decode("utf-8")

def _dec(token: str) -> str:
    if not token:
        return ""
    try:
        return _email_fernet().decrypt(token.encode("utf-8")).decode("utf-8")
    except (InvalidToken, ValueError):
        return ""

# Common provider presets (autodetected from email domain)
EMAIL_PROVIDERS = {
    "gmail.com":      {"smtp_host": "smtp.gmail.com",      "smtp_port": 465, "imap_host": "imap.gmail.com",      "imap_port": 993, "label": "Gmail"},
    "googlemail.com": {"smtp_host": "smtp.gmail.com",      "smtp_port": 465, "imap_host": "imap.gmail.com",      "imap_port": 993, "label": "Gmail"},
    "outlook.com":    {"smtp_host": "smtp.office365.com",  "smtp_port": 587, "imap_host": "outlook.office365.com","imap_port": 993, "label": "Outlook"},
    "hotmail.com":    {"smtp_host": "smtp.office365.com",  "smtp_port": 587, "imap_host": "outlook.office365.com","imap_port": 993, "label": "Outlook"},
    "live.com":       {"smtp_host": "smtp.office365.com",  "smtp_port": 587, "imap_host": "outlook.office365.com","imap_port": 993, "label": "Outlook"},
    "yahoo.com":      {"smtp_host": "smtp.mail.yahoo.com", "smtp_port": 465, "imap_host": "imap.mail.yahoo.com",  "imap_port": 993, "label": "Yahoo"},
    "zoho.com":       {"smtp_host": "smtp.zoho.com",       "smtp_port": 465, "imap_host": "imap.zoho.com",       "imap_port": 993, "label": "Zoho"},
}
DEFAULT_PROVIDER = {"smtp_host": "smtp.gmail.com", "smtp_port": 465, "imap_host": "imap.gmail.com", "imap_port": 993, "label": "Gmail"}

def _autodetect(email_addr: str) -> Dict[str, Any]:
    dom = (email_addr or "").lower().split("@")[-1]
    return EMAIL_PROVIDERS.get(dom, DEFAULT_PROVIDER)

async def _send_system_email(to: str, subject: str, html: str) -> None:
    """Send a transactional/system email (password reset links, etc.) using the dedicated
    system sender configured in Settings > Integrations > System Email — separate from any
    personal mailbox connected under Settings > Email Accounts. Raises RuntimeError if not
    configured, or the underlying smtplib exception on send failure."""
    cfg = await get_setting("integrations")
    sender = (cfg.get("system_smtp_email") or "").strip()
    pw_enc = cfg.get("system_smtp_app_password_encrypted") or ""
    if not sender or not pw_enc:
        raise RuntimeError("System email sender not configured (Settings → Integrations → System Email).")
    pw = _dec(pw_enc)
    if not pw:
        raise RuntimeError("System email password could not be decrypted — please re-save it in Settings.")
    preset = _autodetect(sender)
    smtp_host = (cfg.get("system_smtp_host") or "").strip() or preset["smtp_host"]
    smtp_port = int(cfg.get("system_smtp_port") or 0) or preset["smtp_port"]
    from_name = cfg.get("system_smtp_label") or "Denplex ERP"
    msg = EmailMessage()
    msg["From"] = f"{from_name} <{sender}>"
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content("This email contains HTML content. Please use an HTML-capable client.")
    msg.add_alternative(html, subtype="html")
    def _do_send():
        ctx = ssl.create_default_context()
        if int(smtp_port) == 465:
            with smtplib.SMTP_SSL(smtp_host, int(smtp_port), context=ctx, timeout=30) as s:
                s.login(sender, pw)
                s.send_message(msg)
        else:
            with smtplib.SMTP(smtp_host, int(smtp_port), timeout=30) as s:
                s.ehlo(); s.starttls(context=ctx); s.ehlo()
                s.login(sender, pw)
                s.send_message(msg)
    await asyncio.to_thread(_do_send)

def _app_pw_hint(label: str) -> str:
    """Provider-specific hint shown in 4xx/5xx auth errors."""
    if label == "Outlook":
        return "Open https://account.microsoft.com/security → Advanced security → App passwords and paste the generated password here (2-Step Verification must be ON)."
    if label == "Yahoo":
        return "Open Yahoo → Account Info → Account security → Generate app password and paste it here."
    if label == "Zoho":
        return "Open Zoho Mail → Settings → Mail Accounts → App Specific Passwords and paste it here."
    return "Make sure 2-Step Verification is ON in your Google Account, then create an App Password at https://myaccount.google.com/apppasswords and paste it here (spaces ok, we strip them)."

class EmailAccountIn(BaseModel):
    email: EmailStr
    app_password: str
    label: Optional[str] = ""
    is_default: bool = False
    # Optional manual overrides (rarely needed; autodetected from domain)
    smtp_host: Optional[str] = ""
    smtp_port: Optional[int] = 0
    imap_host: Optional[str] = ""
    imap_port: Optional[int] = 0

class EmailSendIn(BaseModel):
    to: List[EmailStr]
    subject: str
    html: str
    cc: Optional[List[EmailStr]] = None
    bcc: Optional[List[EmailStr]] = None
    attachment_base64: Optional[str] = ""
    attachment_filename: Optional[str] = ""
    attachment_mime: Optional[str] = "application/pdf"
    account_id: Optional[str] = ""  # if blank uses default account

def _account_public(a: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": a.get("id"),
        "email": a.get("email"),
        "label": a.get("label") or _autodetect(a.get("email", "")).get("label"),
        "smtp_host": a.get("smtp_host"),
        "smtp_port": a.get("smtp_port"),
        "imap_host": a.get("imap_host"),
        "imap_port": a.get("imap_port"),
        "is_default": bool(a.get("is_default")),
        "last_test_at": a.get("last_test_at", ""),
        "last_test_ok": bool(a.get("last_test_ok", False)),
        "last_test_error": a.get("last_test_error", ""),
        "created_at": a.get("created_at", ""),
    }

def _smtp_test(smtp_host: str, smtp_port: int, email_addr: str, password: str) -> None:
    """Raise on any failure. Uses SSL on 465, STARTTLS otherwise."""
    ctx = ssl.create_default_context()
    if int(smtp_port) == 465:
        with smtplib.SMTP_SSL(smtp_host, int(smtp_port), context=ctx, timeout=20) as s:
            s.login(email_addr, password)
    else:
        with smtplib.SMTP(smtp_host, int(smtp_port), timeout=20) as s:
            s.ehlo()
            s.starttls(context=ctx)
            s.ehlo()
            s.login(email_addr, password)

def _imap_open(imap_host: str, imap_port: int, email_addr: str, password: str) -> imaplib.IMAP4_SSL:
    m = imaplib.IMAP4_SSL(imap_host, int(imap_port))
    m.login(email_addr, password)
    return m

async def _record_test(user_id: str, acct_id: str, ok: bool, err: str = ""):
    await db.email_accounts.update_one(
        {"id": acct_id, "user_id": user_id},
        {"$set": {"last_test_at": now_iso(), "last_test_ok": bool(ok), "last_test_error": (err or "")[:300]}},
    )

@api.post("/email/accounts")
async def add_email_account(payload: EmailAccountIn, user=Depends(require_roles("admin"))):
    preset = _autodetect(payload.email)
    smtp_host = (payload.smtp_host or preset["smtp_host"]).strip()
    smtp_port = int(payload.smtp_port or preset["smtp_port"]) 
    imap_host = (payload.imap_host or preset["imap_host"]).strip()
    imap_port = int(payload.imap_port or preset["imap_port"]) 
    pw = (payload.app_password or "").strip().replace(" ", "")  # Google shows spaces in groups of 4
    if not pw:
        raise HTTPException(400, "App password required")
    label = preset["label"]
    # Test both ways in. Reading the inbox (IMAP) is what lead capture needs; sending (SMTP) is what
    # outgoing mail needs. Railway's Hobby plan blocks outgoing SMTP ports ("Network is unreachable"),
    # so a mailbox that can be read is saved even when sending is blocked, with a warning.
    smtp_err, smtp_auth_failed = "", False
    try:
        await asyncio.to_thread(_smtp_test, smtp_host, smtp_port, str(payload.email), pw)
    except smtplib.SMTPAuthenticationError as e:
        smtp_auth_failed = True
        smtp_err = f"SMTP login failed ({e.smtp_code}). {_app_pw_hint(label)}"
    except Exception as e:
        smtp_err = f"SMTP test failed: {e}"
    imap_err = ""
    try:
        m = await asyncio.to_thread(_imap_open, imap_host, imap_port, str(payload.email), pw)
        await asyncio.to_thread(m.logout)
    except imaplib.IMAP4.error:
        imap_err = f"Inbox login failed. {_app_pw_hint(label)}"
    except Exception as e:
        imap_err = f"IMAP (inbox read) failed: {e}"
    if smtp_err and imap_err:
        raise HTTPException(400, smtp_err if smtp_auth_failed else imap_err)
    if smtp_err:
        warning = ("Connected for reading mail. Sending through this mailbox isn't possible from the server right now"
                   + (": the server's host blocks outgoing mail." if not smtp_auth_failed else f": {smtp_err}"))
    else:
        warning = imap_err
    # If this is the user's first account or marked default, clear others
    if payload.is_default:
        await db.email_accounts.update_many({"user_id": user["id"]}, {"$set": {"is_default": False}})
    has_any = await db.email_accounts.find_one({"user_id": user["id"]})
    doc = {
        "id": new_id(),
        "user_id": user["id"],
        "email": str(payload.email).lower(),
        "label": payload.label or _autodetect(str(payload.email))["label"],
        "encrypted_password": _enc(pw),
        "smtp_host": smtp_host, "smtp_port": smtp_port,
        "imap_host": imap_host, "imap_port": imap_port,
        "is_default": bool(payload.is_default) or (has_any is None),
        "created_at": now_iso(),
        "last_test_at": now_iso(),
        "last_test_ok": True,
        "last_test_error": warning[:300],
        "can_send": not smtp_err,
        "can_read": not imap_err,
    }
    await db.email_accounts.insert_one(doc)
    await write_audit(user["name"], "email_account_added", "email_account", doc["id"], {"email": doc["email"]})
    return {**_account_public(doc), "imap_warning": (warning or None)}

@api.get("/email/accounts")
async def list_email_accounts(user=Depends(get_current_user)):
    rows = await db.email_accounts.find({"user_id": user["id"]}, {"_id": 0}).sort("created_at", 1).to_list(50)
    return [_account_public(r) for r in rows]

@api.delete("/email/accounts/{acct_id}")
async def delete_email_account(acct_id: str, user=Depends(require_roles("admin"))):
    a = await db.email_accounts.find_one({"id": acct_id, "user_id": user["id"]})
    if not a:
        raise HTTPException(404, "Not found")
    await db.email_accounts.delete_one({"id": acct_id, "user_id": user["id"]})
    # If we removed the default, promote the next one
    if a.get("is_default"):
        nxt = await db.email_accounts.find_one({"user_id": user["id"]})
        if nxt:
            await db.email_accounts.update_one({"id": nxt["id"]}, {"$set": {"is_default": True}})
    await write_audit(user["name"], "email_account_removed", "email_account", acct_id, {"email": a.get("email")})
    return {"ok": True}

@api.post("/email/accounts/{acct_id}/default")
async def set_default_email(acct_id: str, user=Depends(require_roles("admin"))):
    a = await db.email_accounts.find_one({"id": acct_id, "user_id": user["id"]})
    if not a:
        raise HTTPException(404, "Not found")
    await db.email_accounts.update_many({"user_id": user["id"]}, {"$set": {"is_default": False}})
    await db.email_accounts.update_one({"id": acct_id, "user_id": user["id"]}, {"$set": {"is_default": True}})
    return {"ok": True}

@api.post("/email/accounts/{acct_id}/test")
async def test_email_account(acct_id: str, user=Depends(require_roles("admin"))):
    a = await db.email_accounts.find_one({"id": acct_id, "user_id": user["id"]})
    if not a:
        raise HTTPException(404, "Not found")
    pw = _dec(a.get("encrypted_password", ""))
    # Test both ways in, each on its own, like adding the account does. Railway's Hobby plan blocks
    # outgoing SMTP ("Network is unreachable"), which used to fail the whole test before reading
    # the inbox was even tried, though reading (IndiaMART, POs, payments) works fine.
    smtp_err = imap_err = ""
    try:
        await asyncio.to_thread(_smtp_test, a["smtp_host"], a["smtp_port"], a["email"], pw)
    except smtplib.SMTPAuthenticationError as e:
        smtp_err = f"Sending: login refused ({e.smtp_code}). {_app_pw_hint(_autodetect(a['email'])['label'])}"
    except Exception as e:
        smtp_err = ("Sending isn't possible from the server: its host blocks outgoing mail."
                    if "unreachable" in str(e).lower() or isinstance(e, OSError) else f"Sending: {e}")
    try:
        m = await asyncio.to_thread(_imap_open, a["imap_host"], a["imap_port"], a["email"], pw)
        await asyncio.to_thread(m.logout)
    except imaplib.IMAP4.error:
        imap_err = "Reading: login refused. Check the app password."
    except Exception as e:
        imap_err = f"Reading: {e}"
    ok = not (smtp_err and imap_err)
    err = " ".join(x for x in (imap_err, smtp_err) if x)
    await _record_test(user["id"], acct_id, ok, err)
    await db.email_accounts.update_one({"id": acct_id, "user_id": user["id"]},
                                       {"$set": {"can_send": not smtp_err, "can_read": not imap_err}})
    return {"ok": ok, "error": err, "can_send": not smtp_err, "can_read": not imap_err}

async def _pick_account(user_id: str, account_id: str = "") -> Dict[str, Any]:
    if account_id:
        a = await db.email_accounts.find_one({"id": account_id, "user_id": user_id})
        if not a:
            raise HTTPException(404, "Email account not found")
        return a
    a = await db.email_accounts.find_one({"user_id": user_id, "is_default": True})
    if a:
        return a
    a = await db.email_accounts.find_one({"user_id": user_id})
    if not a:
        raise HTTPException(400, "No email account connected. Open Settings → Email Accounts and add one.")
    return a

@api.post("/email/send")
async def email_send(payload: EmailSendIn, user=Depends(require_roles("admin"))):
    a = await _pick_account(user["id"], payload.account_id or "")
    pw = _dec(a.get("encrypted_password", ""))
    msg = EmailMessage()
    u = await db.users.find_one({"id": user["id"]}, {"_id": 0}) or {}
    from_name = u.get("name") or "Denplex ERP"
    msg["From"] = f'{from_name} <{a["email"]}>'
    msg["To"] = ", ".join([str(e) for e in payload.to])
    if payload.cc: msg["Cc"] = ", ".join([str(e) for e in payload.cc])
    if payload.bcc: msg["Bcc"] = ", ".join([str(e) for e in payload.bcc])
    msg["Subject"] = payload.subject
    msg.set_content("This email contains HTML content. Please use an HTML-capable client.")
    msg.add_alternative(payload.html, subtype="html")
    if payload.attachment_base64 and payload.attachment_filename:
        b64 = payload.attachment_base64
        if b64.startswith("data:") and "," in b64:
            b64 = b64.split(",", 1)[1]
        raw = base64.b64decode(b64)
        maintype, _, subtype = (payload.attachment_mime or "application/octet-stream").partition("/")
        msg.add_attachment(raw, maintype=maintype, subtype=subtype, filename=payload.attachment_filename)
    rcpts: List[str] = [str(e) for e in payload.to] + [str(e) for e in (payload.cc or [])] + [str(e) for e in (payload.bcc or [])]
    def _do_send():
        ctx = ssl.create_default_context()
        if int(a["smtp_port"]) == 465:
            with smtplib.SMTP_SSL(a["smtp_host"], int(a["smtp_port"]), context=ctx, timeout=30) as s:
                s.login(a["email"], pw)
                s.send_message(msg, from_addr=a["email"], to_addrs=rcpts)
        else:
            with smtplib.SMTP(a["smtp_host"], int(a["smtp_port"]), timeout=30) as s:
                s.ehlo(); s.starttls(context=ctx); s.ehlo()
                s.login(a["email"], pw)
                s.send_message(msg, from_addr=a["email"], to_addrs=rcpts)
    try:
        await asyncio.to_thread(_do_send)
    except smtplib.SMTPAuthenticationError as e:
        hint = _app_pw_hint(_autodetect(a["email"])["label"])
        raise HTTPException(502, f"Login rejected by mail server ({e.smtp_code}). Your App Password may have expired. {hint}")
    except Exception as e:
        raise HTTPException(502, f"Email send failed: {e}")
    await write_audit(user["name"], "email_send", "email", None, {"from": a["email"], "to": payload.to, "subject": payload.subject})
    return {"ok": True, "from": a["email"]}

def _decode_header_str(value: str) -> str:
    if not value:
        return ""
    parts = decode_header(value)
    out = []
    for txt, enc in parts:
        if isinstance(txt, bytes):
            try:
                out.append(txt.decode(enc or "utf-8", errors="replace"))
            except Exception:
                out.append(txt.decode("utf-8", errors="replace"))
        else:
            out.append(txt)
    return "".join(out)

def _fetch_inbox(host: str, port: int, email_addr: str, password: str, max_n: int) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    m = imaplib.IMAP4_SSL(host, int(port))
    try:
        m.login(email_addr, password)
        m.select("INBOX", readonly=True)
        typ, data = m.search(None, "ALL")
        if typ != "OK" or not data or not data[0]:
            return out
        ids = data[0].split()
        recent = ids[-int(max_n):][::-1]
        for mid in recent:
            typ, msg_data = m.fetch(mid, "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)] BODY.PEEK[TEXT]<0.500>)")
            if typ != "OK" or not msg_data:
                continue
            headers = ""
            snippet = ""
            for part in msg_data:
                if isinstance(part, tuple) and len(part) >= 2:
                    chunk = part[1].decode("utf-8", errors="replace") if isinstance(part[1], (bytes, bytearray)) else str(part[1])
                    if "FROM" in (part[0].decode(errors="replace") if isinstance(part[0], (bytes, bytearray)) else str(part[0])).upper():
                        headers = chunk
                    else:
                        snippet = chunk
            msg = emaillib.message_from_string(headers or "")
            frm_raw = _decode_header_str(msg.get("From", ""))
            subj = _decode_header_str(msg.get("Subject", ""))
            date_s = msg.get("Date", "")
            try:
                date_iso = parsedate_to_datetime(date_s).isoformat() if date_s else ""
            except Exception:
                date_iso = ""
            name, em_addr = parseaddr(frm_raw)
            # Clean snippet: strip HTML tags, collapse whitespace
            snippet_text = re.sub(r"<[^>]+>", " ", snippet)
            snippet_text = re.sub(r"&nbsp;|&zwnj;|&amp;|&lt;|&gt;|&quot;", " ", snippet_text)
            snippet_clean = re.sub(r"\s+", " ", snippet_text).strip()[:240]
            out.append({
                "uid": mid.decode("utf-8", errors="replace") if isinstance(mid, (bytes, bytearray)) else str(mid),
                "from_name": name or (em_addr.split("@")[0] if em_addr else ""),
                "from_email": em_addr or "",
                "subject": subj,
                "date": date_iso,
                "snippet": snippet_clean,
            })
    finally:
        try:
            m.close()
        except Exception:
            pass
        try:
            m.logout()
        except Exception:
            pass
    return out

@api.get("/email/accounts/{acct_id}/inbox")
async def email_inbox(acct_id: str, max: int = 25, user=Depends(get_current_user)):
    a = await db.email_accounts.find_one({"id": acct_id, "user_id": user["id"]})
    if not a:
        raise HTTPException(404, "Not found")
    pw = _dec(a.get("encrypted_password", ""))
    try:
        msgs = await asyncio.to_thread(_fetch_inbox, a["imap_host"], a["imap_port"], a["email"], pw, max)
    except Exception as e:
        raise HTTPException(502, f"Inbox fetch failed: {e}")
    return {"account": a["email"], "messages": msgs}

async def _sync_one_account(user_id: str, a: Dict[str, Any], max_n: int = 25) -> Dict[str, int]:
    pw = _dec(a.get("encrypted_password", ""))
    try:
        msgs = await asyncio.to_thread(_fetch_inbox, a["imap_host"], a["imap_port"], a["email"], pw, max_n)
    except Exception:
        return {"added": 0, "scanned": 0}
    added = 0
    for m in msgs:
        em_addr = (m.get("from_email") or "").lower()
        if not em_addr:
            continue
        if "noreply" in em_addr or "no-reply" in em_addr or "mailer-daemon" in em_addr:
            continue
        if em_addr.endswith(("indiamart.com", "tradeindia.com")):
            continue  # marketplace mail: enquiries come in through Settings, IndiaMART & TradeIndia
        ext = f"{a['email']}::{m.get('uid')}"
        if await db.leads.find_one({"external_id": ext}):
            continue
        await db.leads.insert_one({
            "id": new_id(),
            "external_id": ext,
            "name": m.get("from_name") or em_addr.split("@")[0],
            "company": "",
            "phone": "",
            "email": em_addr,
            "source": "email",
            "requirement": m.get("subject", "") or m.get("snippet", "")[:160],
            "status": "new",
            "notes": (m.get("snippet", "") or "")[:500],
            "created_at": now_iso(),
        })
        added += 1
    return {"added": added, "scanned": len(msgs)}

@api.post("/email/accounts/{acct_id}/sync-leads")
async def email_sync_one(acct_id: str, max: int = 25, user=Depends(require_roles("admin"))):
    a = await db.email_accounts.find_one({"id": acct_id, "user_id": user["id"]})
    if not a:
        raise HTTPException(404, "Not found")
    res = await _sync_one_account(user["id"], a, max)
    await write_audit(user["name"], "email_sync_leads", "leads", None, {"account": a["email"], **res})
    return {"account": a["email"], **res}

@api.post("/email/sync-leads")
async def email_sync_all(max: int = 25, user=Depends(require_roles("admin"))):
    accts = await db.email_accounts.find({"user_id": user["id"]}, {"_id": 0}).to_list(50)
    if not accts:
        raise HTTPException(400, "No email accounts connected.")
    total_added = 0; total_scanned = 0; per = []
    for a in accts:
        res = await _sync_one_account(user["id"], a, max)
        per.append({"account": a["email"], **res})
        total_added += res["added"]; total_scanned += res["scanned"]
    await write_audit(user["name"], "email_sync_leads_all", "leads", None, {"added": total_added, "scanned": total_scanned})
    return {"added": total_added, "scanned": total_scanned, "per_account": per}




# ================ Vyapar Import (.vyb / .xlsx / .csv) ================
# Vyapar has no public API; we accept (a) Excel/CSV exports from Vyapar's
# Reports menu (most reliable), or (b) a raw `.vyb` backup which we attempt
# to identify (SQLite / ZIP / encrypted). Encrypted backups fall back to
# instructions on how to do the Excel export.

VYAPAR_UPLOAD_DIR = Path("/tmp/vyapar_uploads")
VYAPAR_UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

def _vyb_inspect(path: Path) -> Dict[str, Any]:
    """Identify what's inside an uploaded file."""
    import sqlite3, zipfile
    out: Dict[str, Any] = {"kind": "unknown", "tables": [], "counts": {}, "notes": ""}
    with open(path, "rb") as f:
        head = f.read(64)
    if head.startswith(b"SQLite format 3"):
        out["kind"] = "sqlite"
        try:
            con = sqlite3.connect(str(path)); cur = con.cursor()
            cur.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
            tables = [r[0] for r in cur.fetchall()]
            out["tables"] = tables
            counts = {}
            for t in tables:
                try:
                    cur.execute(f'SELECT COUNT(*) FROM "{t}"')
                    counts[t] = cur.fetchone()[0]
                except Exception:
                    pass
            out["counts"] = counts
            con.close()
            out["notes"] = "Plain SQLite database — Vyapar tables can be extracted directly."
        except Exception as e:
            out["notes"] = f"SQLite open failed: {e}"
        return out
    if head[:2] == b"PK":
        # could be xlsx or zip — sniff by extension first
        if path.suffix.lower() in (".xlsx", ".xls"):
            out["kind"] = "xlsx"
            try:
                from openpyxl import load_workbook
                wb = load_workbook(filename=str(path), read_only=True, data_only=True)
                out["tables"] = wb.sheetnames
                counts = {}
                for s in wb.sheetnames:
                    ws = wb[s]
                    counts[s] = max(0, (ws.max_row or 1) - 1)
                out["counts"] = counts
                wb.close()
                out["notes"] = "Excel workbook — sheets will be mapped to Parties / Items / Sales / Purchases by column heuristics."
            except Exception as e:
                out["notes"] = f"Excel read failed: {e}"
            return out
        out["kind"] = "zip"
        try:
            with zipfile.ZipFile(path) as z:
                names = z.namelist()
                out["tables"] = names[:50]
                inner_sqlite = [n for n in names if n.endswith(".db") or n.endswith(".sqlite") or n.endswith(".vyp")]
                if inner_sqlite:
                    out["notes"] = f"Vyapar backup container — extracting {inner_sqlite[0]} for inspection."
                    # Extract the inner DB and recurse so we can preview the real tables
                    import tempfile
                    tmpd = Path(tempfile.mkdtemp())
                    z.extract(inner_sqlite[0], tmpd)
                    inner_path = tmpd / inner_sqlite[0]
                    inner_info = _vyb_inspect(inner_path)
                    if inner_info.get("kind") == "sqlite":
                        # Replace the inspect result with the inner SQLite analysis but keep the
                        # outer kind=zip so import logic knows it must unzip first.
                        out["kind"] = "zip_sqlite"
                        out["inner_sqlite"] = inner_sqlite[0]
                        out["tables"] = inner_info.get("tables", [])
                        out["counts"] = inner_info.get("counts", {})
                        out["notes"] = ("Vyapar SQLite backup — " + (
                            f"{out['counts'].get('kb_names', 0)} parties, "
                            f"{out['counts'].get('kb_items', 0)} items, "
                            f"{out['counts'].get('kb_transactions', 0)} transactions."))
                else:
                    out["notes"] = "Archive contains: " + ", ".join(names[:10])
        except Exception as e:
            out["notes"] = f"ZIP read failed: {e}"
        return out
    if path.suffix.lower() == ".csv":
        out["kind"] = "csv"
        try:
            import csv as _csv
            with open(path, "r", encoding="utf-8-sig", errors="replace", newline="") as f:
                rdr = _csv.reader(f); rows = list(rdr)
            if rows:
                out["tables"] = [",".join(rows[0][:10])]
                out["counts"] = {"rows": len(rows) - 1}
            out["notes"] = "CSV file."
        except Exception as e:
            out["notes"] = f"CSV read failed: {e}"
        return out
    out["kind"] = "unsupported"
    out["notes"] = ("This file is encrypted or in a proprietary Vyapar format we cannot decrypt without their internal keys. "
                    "The reliable workaround is to export Excel files from Vyapar's Reports menu (Sale, Party, Item, Purchase). "
                    "Re-upload the .xlsx file here.")
    return out

def _norm(s: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s or "").strip().lower())

PARTY_COLS = {"name": ["name", "partyname", "customername", "suppliername"],
              "phone": ["phone", "mobile", "phoneno", "mobileno", "contact", "contactno"],
              "email": ["email", "emailid"],
              "gstin": ["gstin", "gstno", "gst"],
              "address": ["address", "billingaddress"],
              "state": ["state", "billingstate"]}
ITEM_COLS  = {"name": ["itemname", "name", "productname"],
              "hsn": ["hsnsac", "hsn", "hsncode", "sac"],
              "sale_price": ["saleprice", "price", "rate", "mrp"],
              "purchase_price": ["purchaseprice", "cost"],
              "stock": ["openingstock", "stock", "currentstock", "quantity"],
              "unit": ["unit", "uom"]}
SALE_COLS  = {"code": ["invoiceno", "saleinvoiceno", "billno", "refno"],
              "date": ["date", "invoicedate"],
              "customer_name": ["partyname", "customername"],
              "total": ["totalamount", "amount", "total", "grandtotal"],
              "balance": ["balance", "balancedue"],
              "payment_type": ["paymentmode", "paymenttype"]}
PURCHASE_COLS = {"code": ["billno", "purchaseno", "refno", "invoiceno"],
                 "date": ["date", "billdate"],
                 "supplier_name": ["partyname", "suppliername"],
                 "total": ["totalamount", "amount", "total", "grandtotal"]}

def _classify_sheet(headers: List[str]) -> str:
    h = [_norm(x) for x in headers]
    score = {"sales": 0, "purchases": 0, "items": 0, "parties": 0}
    for col in h:
        if col in {"invoiceno", "saleinvoiceno", "billno"}: score["sales"] += 2
        if col in {"purchaseno"}: score["purchases"] += 2
        if col in {"itemname", "hsnsac", "saleprice", "purchaseprice", "openingstock"}: score["items"] += 1
        if col in {"partyname", "customername", "suppliername", "gstin", "mobileno"}: score["parties"] += 1
        if col in {"totalamount", "grandtotal"} and "partyname" in h: score["sales"] += 1
    best = max(score, key=score.get)
    return best if score[best] > 0 else "unknown"

def _map_row(row: Dict[str, Any], schema: Dict[str, List[str]]) -> Dict[str, Any]:
    norm = {_norm(k): v for k, v in row.items()}
    out: Dict[str, Any] = {}
    for canonical, synonyms in schema.items():
        for s in synonyms:
            if s in norm and norm[s] not in (None, "", "—"):
                out[canonical] = norm[s]
                break
    return out

class VyaparImportIn(BaseModel):
    token: str
    parties: bool = True
    items: bool = True
    sales: bool = True
    purchases: bool = True
    expenses: bool = True
    dry_run: bool = False
    # When False (the default) an already-imported transaction is left completely untouched, so an
    # edit made in Vyapar after the first import never reaches the ERP. That silent drift lands
    # directly in the money numbers: dashboard_receivable_payable prefers each document's stored
    # `outstanding`, which the importer copies from Vyapar's live `current_balance`. Between the
    # 09-Jul and 24-Aug backups, 62 of the 70 changed documents changed ONLY that field — so
    # importing the new payments without this flag leaves receivable overstated.
    # With it on, only the VYAPAR_OWNED_* fields below are overwritten; everything the ERP owns
    # (id, e-way bill, IRN, PO/GRN links, attachments) is preserved.
    update_existing: bool = False


# --- Field ownership for update_existing -------------------------------------------------------
# Vyapar is the live book (Neel, 29-Aug-2026), so it wins on every field it actually knows about.
# Everything NOT listed here is ERP-owned and is only ever written on first insert:
#   id                         - payment allocations point at it; changing it recreates the
#                                405-dangling-allocation orphan bug fixed on 29-Aug
#   eway_* / irn / ack_* / signed_qr / einvoice_*  - filed with the government, must be retained
#   po_id and GRN references   - procurement linkage that exists only in the ERP
#   created_at, source, vyapar_id, and any ERP workflow status
# `code` IS owned by Vyapar: a draft that gets raised legitimately changes DRAFT-4516 -> 2627/067.
# customer_id / supplier_id / party_id ARE owned as of 2026-09-22, now that the importer resolves
# real ids from the party name instead of writing "". Listing them here means a re-import
# backfills every record imported before that change - no separate backfill endpoint needed.
# They are also in VYAPAR_NEVER_BLANK below, so an unresolved (blank) id is never written over a
# good one.
VYAPAR_OWNED_DOC_FIELDS = {
    "code", "date", "due_date", "lines", "subtotal", "total", "round_off", "notes",
    "place_of_supply", "is_interstate", "po_date", "po_number", "purchaser_name",
    "payment_mode", "ship_to_address", "cgst", "sgst", "igst", "gst_total",
    "tds", "tds_rate", "tds_section", "status", "outstanding", "is_raised",
    "customer_name", "supplier_name", "customer_id", "supplier_id", "vyapar_txn_type",
}
VYAPAR_OWNED_PAYMENT_FIELDS = {
    "code", "date", "amount", "allocated_amount", "payment_type", "ref_no",
    "allocations", "notes", "party_name", "party_id", "status",
}
# Fields that must never be overwritten with an empty value. A party the importer couldn't resolve
# yields "", and blanking an id that is already correct would resurrect exactly the bug this is
# meant to kill. Blank values for these go to $setOnInsert instead, so new records still get the
# field and existing ones keep whatever they have.
VYAPAR_NEVER_BLANK = {"customer_id", "supplier_id", "party_id"}
VYAPAR_OWNED_EXPENSE_FIELDS = {
    "code", "date", "amount", "paid_amount", "payment_type", "ref_no", "notes",
    "status", "category_id", "category_name",
}


def _vy_same(old, new) -> bool:
    """Tolerant equality for import diffing. Booleans first (isinstance(True, int) is True in
    Python), then numbers at 2dp, then structures by normalised JSON, then strings with
    None treated as ''."""
    if isinstance(old, bool) or isinstance(new, bool):
        return bool(old) == bool(new)
    if isinstance(old, (int, float)) or isinstance(new, (int, float)):
        try:
            return abs(float(old or 0) - float(new or 0)) < 0.01
        except (TypeError, ValueError):
            pass
    if isinstance(old, (list, dict)) or isinstance(new, (list, dict)):
        import json as _j
        return _j.dumps(old, sort_keys=True, default=str) == _j.dumps(new, sort_keys=True, default=str)
    return (old or "") == (new or "")


def _vy_diff(existing: dict, incoming: dict, owned: set) -> dict:
    """Which Vyapar-owned fields would change if this record were updated. {} means no change.
    Structures report only their size — a full line-item dump would bury the report."""
    out: Dict[str, Any] = {}
    for k in owned:
        if k not in incoming:
            continue
        old, new = existing.get(k), incoming[k]
        if _vy_same(old, new):
            continue
        if isinstance(old, (list, dict)) or isinstance(new, (list, dict)):
            out[k] = {"from": f"{len(old or [])} item(s)", "to": f"{len(new or [])} item(s)"}
        else:
            out[k] = {"from": old, "to": new}
    return out


def _vy_upsert_body(doc: dict, owned: set, update_existing: bool) -> dict:
    """$setOnInsert-only (current behaviour) or a split $set/$setOnInsert update. A field may
    never appear in both operators — Mongo rejects that as a conflict — so the split is exact."""
    if not update_existing:
        return {"$setOnInsert": doc}
    own, init = {}, {}
    for k, v in doc.items():
        # A blank id never goes into $set - see VYAPAR_NEVER_BLANK. It falls through to
        # $setOnInsert instead, so a new record still gets the field while an existing one
        # keeps the id it already has.
        if k in owned and not (k in VYAPAR_NEVER_BLANK and not v):
            own[k] = v
        else:
            init[k] = v
    body: Dict[str, Any] = {}
    if own:
        body["$set"] = own
    if init:
        body["$setOnInsert"] = init
    return body or {"$setOnInsert": doc}

@api.post("/integrations/vyapar/inspect")
async def vyapar_inspect(file: UploadFile = File(...), user=Depends(require_roles("admin"))):
    if not file.filename:
        raise HTTPException(400, "No file")
    token = new_id()
    safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", file.filename)[-80:]
    path = VYAPAR_UPLOAD_DIR / f"{token}_{safe_name}"
    raw = await file.read()
    if len(raw) > 50 * 1024 * 1024:
        raise HTTPException(400, "File too large (>50 MB)")
    path.write_bytes(raw)
    info = await asyncio.to_thread(_vyb_inspect, path)
    info["token"] = token
    info["filename"] = safe_name
    info["size_bytes"] = len(raw)
    await db.vyapar_uploads.insert_one({
        "id": token, "user_id": user["id"], "filename": safe_name,
        "path": str(path), "kind": info.get("kind"), "created_at": now_iso(),
    })
    return info

async def _vy_breathe(n: int, every: int = 200) -> None:
    """Hand control back to the event loop every `every` rows.

    _do_import_sqlite is `async def` but its row loops contain no awaits at all now that existing
    documents are preloaded, so a 4,400-row pass used to run start-to-finish without ever
    yielding. FastAPI has one event loop, so for the duration NOTHING else was served - during the
    9-Sep import even a static /docs page took 6.3 seconds. asyncio.sleep(0) yields once so other
    requests can interleave; the import gets marginally slower, the rest of the ERP stays usable.
    """
    if n and n % every == 0:
        await asyncio.sleep(0)


async def _flush_bulk(collection, ops: List["UpdateOne"]) -> None:
    """Flush a batch of upsert ops in one round-trip instead of one await per row — this is the
    actual bottleneck on repeat Vyapar imports (thousands of individual update_one() calls, each
    a separate network round-trip to Atlas). ordered=False lets independent upserts land even if
    one in the batch errors; BulkWriteError is swallowed per-batch rather than aborting the whole
    import, matching the previous per-row behavior where one bad row didn't stop the rest."""
    if not ops:
        return
    try:
        await collection.bulk_write(ops, ordered=False)
    except BulkWriteError:
        pass


async def _do_import_sqlite(path: Path, opts: VyaparImportIn, auto_seed_company: bool = True) -> Dict[str, Any]:
    """Import a Vyapar SQLite DB. Recognises kb_* tables (Vyapar's real schema)."""
    import sqlite3
    res = {"parties": 0, "items": 0, "sales": 0, "purchases": 0,
           "quotations": 0, "sale_orders": 0, "purchase_orders": 0,
           "delivery_challans": 0, "job_work_out": 0, "sale_returns": 0,
           "company_seeded": False}
    con = sqlite3.connect(str(path)); con.row_factory = sqlite3.Row
    cur = con.cursor()

    # --- Detect schema: native Vyapar (kb_*) vs generic ---
    cur.execute("SELECT name FROM sqlite_master WHERE type='table'")
    tables = {r[0].lower(): r[0] for r in cur.fetchall()}
    is_vyapar = "kb_names" in tables and "kb_transactions" in tables and "kb_items" in tables

    if not is_vyapar:
        # Fall back to generic best-effort (unchanged behavior for non-Vyapar SQLite)
        return await _do_import_generic_sqlite(path, opts)

    # --- Auto-seed company from kb_firms (only if user hasn't already saved) ---
    if auto_seed_company and "kb_firms" in tables:
        try:
            cur.execute('SELECT * FROM "kb_firms" LIMIT 1')
            f = cur.fetchone()
            if f:
                f = {k: f[k] for k in f.keys()}
                existing = await get_setting("integrations") or {}
                # Only fill blanks; never overwrite something the user already set
                payload: Dict[str, Any] = {**existing}
                for src_key, dst_key in [
                    ("firm_name", "company_name"),
                    ("firm_phone", "company_phone"),
                    ("firm_email", "company_email"),
                    ("firm_address", "company_address"),
                    ("firm_gstin_number", "company_gstin"),
                    ("firm_state", "company_state"),
                    ("firm_bank_name", "bank_name"),
                    ("firm_bank_account_number", "bank_account_no"),
                    ("firm_bank_ifsc_code", "bank_ifsc"),
                ]:
                    if not payload.get(dst_key) and f.get(src_key):
                        payload[dst_key] = str(f[src_key])
                # UDYAM is embedded in firm_address; extract if present and not set
                if not payload.get("company_udyam") and f.get("firm_address"):
                    m = re.search(r"UDYAM-[A-Z]+-\d+-\d+", str(f["firm_address"]))
                    if m:
                        payload["company_udyam"] = m.group(0)
                if not opts.dry_run:
                    await set_setting("integrations", payload)
                    res["company_seeded"] = True
        except Exception:
            pass

    # --- HSN tax-id → rate lookup (kb_tax_code) ---
    tax_rate: Dict[int, float] = {}
    if "kb_tax_code" in tables:
        try:
            cur.execute('SELECT tax_code_id, tax_rate FROM "kb_tax_code"')
            for r in cur.fetchall():
                tax_rate[int(r["tax_code_id"])] = float(r["tax_rate"] or 0)
        except Exception:
            pass

    # --- Determine each party's role from how it's used in transactions ---
    cust_ids = set(); supp_ids = set()
    try:
        cur.execute("SELECT txn_name_id, txn_type FROM kb_transactions WHERE txn_name_id IS NOT NULL")
        for r in cur.fetchall():
            nid = int(r["txn_name_id"]); tt = int(r["txn_type"] or 0)
            # Verified vs real Denplex .vyb: customer-side types 1,3,21,24,27,30,65; supplier-side 2,4,23,28
            if tt in (1, 3, 21, 24, 27, 30, 65):
                cust_ids.add(nid)
            elif tt in (2, 4, 23, 28):
                supp_ids.add(nid)
    except Exception:
        pass

    # --- Invoice-number prefix lookup (kb_prefix) ---
    # Vyapar splits a document number in two: txn_ref_number_char holds the bare number ("66")
    # and txn_prefix_id points at kb_prefix.prefix_value which holds the financial-year prefix
    # INCLUDING its zero padding ("2627/0"), giving "2627/066". The importer used to read
    # txn_invoice_prefix instead, which Vyapar never populates - it is NULL on all 882 sale
    # invoices in the 24-Aug-2026 backup - so every imported document lost its prefix and showed
    # as a bare "66". That also made codes non-unique: Vyapar restarts numbering each financial
    # year, so 211 bare reference numbers were reused across 839 invoices. With the prefix,
    # 838 of 839 codes are distinct.
    prefix_lookup: Dict[int, str] = {}
    try:
        cur.execute('SELECT prefix_id, prefix_value FROM "kb_prefix"')
        for r in cur.fetchall():
            prefix_lookup[int(r["prefix_id"])] = (r["prefix_value"] or "").strip()
    except Exception:
        pass

    # --- Unit lookup (kb_item_units) for item UOM ---
    unit_lookup: Dict[int, str] = {}
    try:
        cur.execute('SELECT unit_id, unit_short_name FROM "kb_item_units"')
        for r in cur.fetchall():
            unit_lookup[int(r["unit_id"])] = (r["unit_short_name"] or "").strip()
    except Exception:
        pass

    # --- Parties (kb_names) ---
    if opts.parties:
        cust_ops: List[UpdateOne] = []
        supp_ops: List[UpdateOne] = []
        # name_type: 1 = party (customer/supplier); 2 = EXPENSE CATEGORY (imported separately below)
        cur.execute('SELECT * FROM "kb_names" WHERE name_type = 1')
        for r in cur.fetchall():
            full_name = (r["full_name"] or "").strip()
            if not full_name:
                continue
            doc = {
                "id": new_id(),
                "name": full_name[:160],
                "phone": str(r["phone_number"] or "").strip(),
                "email": str(r["email"] or "").strip(),
                "gstin": str(r["name_gstin_number"] or "").strip(),
                "address": str(r["address"] or "").strip(),
                "state": str(r["name_state"] or "").strip(),
                "vyapar_id": str(r["name_id"]),
                "source": "vyapar",
                "created_at": str(r["date_created"] or now_iso()),
            }
            nid = int(r["name_id"])
            is_supp = nid in supp_ids
            is_cust = (nid in cust_ids) or (not is_supp)   # default unknown parties to customer
            if not opts.dry_run:
                if is_cust:
                    cust_ops.append(UpdateOne({"name": doc["name"]}, {"$setOnInsert": doc}, upsert=True))
                if is_supp:
                    supp_ops.append(UpdateOne({"name": doc["name"]}, {"$setOnInsert": doc}, upsert=True))
            res["parties"] += 1
        if not opts.dry_run:
            await _flush_bulk(db.customers, cust_ops)
            await _flush_bulk(db.suppliers, supp_ops)

    # --- Party name -> ERP id, so documents can carry a REAL customer_id / supplier_id ----------
    # The importer only ever knew the party NAME (from kb_names), so it wrote customer_id and
    # supplier_id as "" on every document and payment. Everything downstream that matches on id
    # then silently found nothing. That one assumption has broken four separate features:
    # the party statement, the WhatsApp button, the Email button, and the dashboard's
    # "receivable from N parties" count (always 0). Patching each call site was not working -
    # every new feature hit it again - so resolve the id here, once, at the source.
    # Read AFTER the flush above so newly-created parties are included, and keyed on the same
    # lowercased/trimmed name the upsert used.
    cust_id_by_name: Dict[str, str] = {}
    supp_id_by_name: Dict[str, str] = {}
    for _coll, _target in ((db.customers, cust_id_by_name), (db.suppliers, supp_id_by_name)):
        async for _p in _coll.find({}, {"_id": 0, "id": 1, "name": 1}):
            _n = str(_p.get("name") or "").strip().lower()
            if _n and _p.get("id"):
                _target.setdefault(_n, _p["id"])

    def _party_id_for(kind: str, name: str) -> str:
        """'' when the party isn't on file - never guess. _vy_upsert_body keeps a blank out of
        $set, so an unresolved id can never blank one that is already correct."""
        return (cust_id_by_name if kind == "customer" else supp_id_by_name).get(
            str(name or "").strip().lower(), "")

    # Build name_id -> party_name map for txn rows
    name_lookup: Dict[int, str] = {}
    try:
        cur.execute('SELECT name_id, full_name FROM "kb_names"')
        for r in cur.fetchall():
            if r["full_name"]:
                name_lookup[int(r["name_id"])] = r["full_name"].strip()
    except Exception:
        pass

    # --- Items (kb_items) ---
    if opts.items:
        item_ops: List[UpdateOne] = []
        cur.execute('SELECT * FROM "kb_items" WHERE item_is_active IS NULL OR item_is_active != 0')
        for r in cur.fetchall():
            name = (r["item_name"] or "").strip()
            if not name or name == "item 1":  # skip the default placeholder
                continue
            sku_raw = (r["item_code"] or f"VY-{r['item_id']}").strip()[:32] or f"VY-{r['item_id']}"
            doc = {
                "id": new_id(),
                "sku": sku_raw,
                "name": name[:200],
                "category": "raw",
                "uom": unit_lookup.get(int(r["base_unit_id"]), "Nos") if r["base_unit_id"] is not None else "Nos",
                "secondary_unit": unit_lookup.get(int(r["secondary_unit_id"]), "") if r["secondary_unit_id"] is not None else "",
                "conversion_factor": 0,
                "qty_on_hand": float(r["item_stock_quantity"] or 0),
                "qty_in_process": 0.0,
                "reorder_level": float(r["item_min_stock_quantity"] or 0),
                "unit_cost": float(r["item_purchase_unit_price"] or 0) or float(r["item_sale_unit_price"] or 0),
                "hsn": str(r["item_hsn_sac_code"] or "").strip(),
                "gst_rate": (tax_rate.get(int(r["item_tax_id"]), 18.0) if r["item_tax_id"] is not None else 18.0),
                "location": "",
                "sale_price": float(r["item_sale_unit_price"] or 0),
                "description": str(r["item_description"] or "").strip(),
                "vyapar_id": str(r["item_id"]),
                "source": "vyapar",
                "created_at": str(r["item_date_created"] or now_iso()),
            }
            if not opts.dry_run:
                item_ops.append(UpdateOne({"name": doc["name"]}, {"$setOnInsert": doc}, upsert=True))
            res["items"] += 1
        if not opts.dry_run:
            await _flush_bulk(db.items, item_ops)

    # Build item_id -> (name, hsn, rate) for line items
    item_lookup: Dict[int, Dict[str, Any]] = {}
    try:
        cur.execute('SELECT item_id, item_name, item_hsn_sac_code, item_sale_unit_price FROM "kb_items"')
        for r in cur.fetchall():
            item_lookup[int(r["item_id"])] = {
                "name": (r["item_name"] or "").strip(),
                "hsn": (r["item_hsn_sac_code"] or "").strip(),
                "rate": float(r["item_sale_unit_price"] or 0),
            }
    except Exception:
        pass

    # Purchaser Name (Vyapar custom/UDF field) -> txn_id lookup, so it can print on the invoice
    # exactly like Vyapar does (kb_udf_fields defines the field, kb_udf_values holds per-txn values).
    purchaser_name_lookup: Dict[int, str] = {}
    try:
        cur.execute('SELECT udf_field_id FROM "kb_udf_fields" WHERE udf_field_name = ?', ("Purchaser Name",))
        _pf_ids = [int(r["udf_field_id"]) for r in cur.fetchall()]
        if _pf_ids:
            qmarks = ",".join("?" * len(_pf_ids))
            cur.execute(f'SELECT udf_ref_id, udf_value FROM "kb_udf_values" WHERE udf_value_field_id IN ({qmarks})', _pf_ids)
            for r in cur.fetchall():
                if r["udf_value"]:
                    purchaser_name_lookup[int(r["udf_ref_id"])] = str(r["udf_value"]).strip()
    except Exception:
        pass

    # Payment type names (moved up from the Payment-In/Out pass below so invoices/bills can also
    # print a Payment Mode — Vyapar shows "Credit" when no payment type is set on the doc itself).
    ptype_name: Dict[int, str] = {}
    try:
        cur.execute('SELECT paymentType_id, paymentType_name FROM "kb_paymentTypes"')
        for r in cur.fetchall():
            ptype_name[int(r["paymentType_id"])] = (r["paymentType_name"] or "")
    except Exception:
        pass

    def _map_ptype(pid):
        if pid is None:
            return "Credit"
        nm = (ptype_name.get(int(pid)) if pid is not None else "") or ""
        nmu = nm.upper()
        if "CASH" in nmu: return "Cash"
        if "CHEQUE" in nmu: return "Cheque"
        if "UPI" in nmu: return "UPI"
        if "CARD" in nmu: return "Card"
        return "Bank Transfer" if nm else "Credit"

    # --- Line items pre-grouped by txn_id ---
    lines_by_txn: Dict[int, List[Dict[str, Any]]] = {}
    try:
        cur.execute('SELECT * FROM "kb_lineitems"')
        for r in cur.fetchall():
            tx = int(r["lineitem_txn_id"])
            it = item_lookup.get(int(r["item_id"]) if r["item_id"] is not None else -1, {})
            qty = float(r["quantity"] or 0)
            rate = float(r["priceperunit"] or 0)
            disc_amt = float(r["lineitem_discount_amount"] or 0)
            tax_amt = float(r["lineitem_tax_amount"] or 0)
            taxable = max(qty * rate - disc_amt, 0.000001)
            implied_gst_rate = round(tax_amt / taxable * 100, 2) if tax_amt else 0
            lines_by_txn.setdefault(tx, []).append({
                "description": (r["lineitem_description"] or it.get("name", "")).strip() or it.get("name", ""),
                "hsn": it.get("hsn", ""),
                "qty": qty,
                "rate": rate,
                "discount_amount": disc_amt,
                "discount_pct": float(r["lineitem_discount_percent"] or 0),
                "gst_rate": implied_gst_rate,
                "gst_amount": tax_amt,
            })
    except Exception:
        pass

    # --- Transactions: route by txn_type ---
    # Map VERIFIED against the real Denplex .vyb (July 2026 backup):
    # 1=Sale, 2=Purchase, 3=Payment-In, 4=Payment-Out, 7=EXPENSE (not sale return!),
    # 21=Sale Return (Credit Note), 23=Purchase Return, 24=Sale Order,
    # 27=Quotation/Estimate, 28=Purchase Order, 30=Delivery Challan, 65=Proforma Invoice
    TYPE_ROUTES = {
        1:  ("invoices", "sales", "customer", "Tax Invoice"),
        2:  ("vendor_bills", "purchases", "supplier", "Purchase Bill"),
        21: ("credit_notes", "sale_returns", "customer", "Credit Note"),
        23: ("purchase_returns", "purchase_returns", "supplier", "Purchase Return"),
        24: ("sale_orders", "sale_orders", "customer", "Sale Order"),
        27: ("quotations", "quotations", "customer", "Quotation"),
        28: ("purchase_orders", "purchase_orders", "supplier", "Purchase Order"),
        30: ("delivery_challans", "delivery_challans", "customer", "Delivery Challan"),
        65: ("proforma_invoices", "proformas", "customer", "Proforma Invoice"),
        # Vyapar writes some proforma invoices as type 83 rather than 65 — both appear under its
        # Quotations screen. Identified 2026-11-04 from two transactions the importer was
        # skipping (ref "101", Rs 64,900 and Rs 64,074); Neel confirmed both are proformas.
        # Routed the same as 65. A proforma touches no ledger balance, so a wrong call here
        # costs a stray document, not a wrong number.
        83: ("proforma_invoices", "proformas", "customer", "Proforma Invoice"),
    }
    # TDS section/rate lookup (tds_tax_rates)
    tds_lookup: Dict[int, Dict[str, Any]] = {}
    try:
        cur.execute('SELECT id, name, percentage FROM "tds_tax_rates"')
        for r in cur.fetchall():
            tds_lookup[int(r["id"])] = {"name": (r["name"] or ""), "rate": float(r["percentage"] or 0)}
    except Exception:
        pass

    res.update({"expenses": 0, "purchase_returns": 0, "proformas": 0,
                "cash_on_doc_payments": 0, "opening_balances": 0, "skipped_unknown": []})
    txn_to_doc: Dict[int, Dict[str, Any]] = {}
    cash_on_doc: List[Dict[str, Any]] = []            # cash received/paid on the doc itself -> synthetic payment below
    inv_open: Dict[int, List[Any]] = {}               # txn_id -> [party_kind, party_name, ERP-derived outstanding]
    doc_ops: Dict[str, List[UpdateOne]] = {}          # collection_name -> batched upserts, flushed once after this loop

    # Pre-load every already-imported record keyed by vyapar_id — ONE query per collection.
    # Two jobs: it serves the id read-back below (which used to be a find_one per row, i.e. ~2,700
    # separate round-trips to Atlas), and it is the basis of the update_existing diff report.
    # Snapshot semantics are correct either way: doc_ops are flushed only after this loop, so
    # nothing here can be stale mid-loop.
    _vy_colls = sorted({_rt[0] for _rt in TYPE_ROUTES.values()} | {"payments_in", "payments_out", "expenses"})
    existing_by_coll: Dict[str, Dict[str, Dict[str, Any]]] = {}
    for _cn in _vy_colls:
        _m: Dict[str, Dict[str, Any]] = {}
        async for _d in getattr(db, _cn).find({"vyapar_id": {"$nin": [None, ""]}}, {"_id": 0}):
            if _d.get("vyapar_id"):
                _m[str(_d["vyapar_id"])] = _d
        existing_by_coll[_cn] = _m

    seen_vyapar_ids: Dict[str, set] = {}      # collection -> vyapar_ids present in THIS backup
    processed_colls: set = set()              # only these are eligible for vanished-doc reporting
    upd: Dict[str, Any] = {
        "enabled": opts.update_existing, "existing_seen": 0, "new": 0, "changed": 0,
        "unchanged": 0, "by_field": {}, "by_collection": {},
        "outstanding_before": 0.0, "outstanding_after": 0.0, "samples": [],
    }

    def _track(collection_name: str, doc: Dict[str, Any], existing: Optional[Dict[str, Any]], owned: set):
        """Record what an update WOULD change (dry run) or IS changing (real run)."""
        seen_vyapar_ids.setdefault(collection_name, set()).add(doc["vyapar_id"])
        processed_colls.add(collection_name)
        if not existing:
            upd["new"] += 1
            return
        upd["existing_seen"] += 1
        d = _vy_diff(existing, doc, owned)
        if not d:
            upd["unchanged"] += 1
            return
        upd["changed"] += 1
        for _k in d:
            upd["by_field"][_k] = upd["by_field"].get(_k, 0) + 1
        _bc = upd["by_collection"].setdefault(
            collection_name, {"changed": 0, "outstanding_before": 0.0, "outstanding_after": 0.0})
        _bc["changed"] += 1
        if "outstanding" in d:
            _ob = float(existing.get("outstanding") or 0)
            _oa = float(doc.get("outstanding") or 0)
            upd["outstanding_before"] += _ob
            upd["outstanding_after"] += _oa
            _bc["outstanding_before"] += _ob
            _bc["outstanding_after"] += _oa
        if len(upd["samples"]) < 60:
            upd["samples"].append({
                "collection": collection_name, "code": doc.get("code"),
                "party": doc.get("customer_name") or doc.get("supplier_name") or doc.get("party_name") or "",
                "date": doc.get("date"), "fields": d,
            })

    cur.execute("SELECT * FROM kb_transactions")
    _row_n = 0
    for r in cur.fetchall():
        _row_n += 1
        await _vy_breathe(_row_n)
        t = int(r["txn_type"]) if r["txn_type"] is not None else 0
        if t in (3, 4, 7):
            continue                                   # payments + expenses are handled in their own passes
        route = TYPE_ROUTES.get(t)
        if not route:
            res["skipped_unknown"].append({"txn_id": r["txn_id"], "txn_type": t,
                                           "ref": (r["txn_ref_number_char"] or "").strip(),
                                           "amount": round(float(r["txn_cash_amount"] or 0) + float(r["txn_balance_amount"] or 0), 2)})
            continue
        collection_name, counter_key, party_kind, _title = route
        # Honour user toggles
        if party_kind == "customer" and not opts.sales: continue
        if party_kind == "supplier" and not opts.purchases: continue

        party_name = name_lookup.get(int(r["txn_name_id"]) if r["txn_name_id"] is not None else -1, "Unknown")
        ref = (r["txn_ref_number_char"] or "").strip()
        # txn_invoice_prefix is always NULL in real Vyapar data; the prefix lives behind
        # txn_prefix_id -> kb_prefix. Fall back to the old column just in case another
        # Vyapar version does populate it.
        prefix = prefix_lookup.get(int(r["txn_prefix_id"]), "") if r["txn_prefix_id"] is not None else ""
        if not prefix:
            prefix = (r["txn_invoice_prefix"] or "").strip()
        # A sale invoice with no reference number is deliberate: Neel prepares invoices in
        # advance and only allocates a number when the invoice is actually raised (waiting on a
        # client PO). Never invent a number for one - burning a GST number on an unissued
        # document leaves gaps in the series. Mark it as a draft instead.
        is_draft = (t == 1 and not ref)
        code = (f"{prefix}{ref}" if ref else f"DRAFT-{r['txn_id']}").strip()
        cash = float(r["txn_cash_amount"] or 0)
        bal = float(r["txn_balance_amount"] or 0)      # balance AT CREATION
        cur_bal = float(r["txn_current_balance"] or 0) # LIVE balance (net of later linked payments)
        total = cash + bal
        sub = max(total - float(r["txn_tax_amount"] or 0), 0)
        ln = lines_by_txn.get(int(r["txn_id"]), [])
        # Split GST based on place_of_supply vs firm_state (heuristic: if intra-state, half/half; if interstate, all IGST)
        is_interstate = bool(r["txn_place_of_supply"]) and "gujarat" not in str(r["txn_place_of_supply"]).lower()
        tax_total = float(r["txn_tax_amount"] or 0)
        cgst = 0.0; sgst = 0.0; igst = 0.0
        if is_interstate: igst = tax_total
        else: cgst = sgst = tax_total / 2
        tds_amt = float(r["txn_tds_tax_amount"] or 0)
        tds_info = tds_lookup.get(int(r["txn_tds_tax_id"])) if r["txn_tds_tax_id"] is not None else None

        # Vyapar's kb_lineitems.lineitem_tax_amount is often 0/unset even when the transaction as a
        # whole clearly carries tax (txn_tax_amount > 0) — this used to silently print "0%" GST on
        # every line of the PDF Tax Summary even though the invoice total was correct. When that
        # mismatch is detected, redistribute the doc-level tax proportionally across its lines and
        # snap to the nearest real GST slab, so the printed Tax Summary matches the invoice total.
        if ln and tax_total > 0.01 and not any(float(l.get("gst_rate", 0) or 0) > 0 for l in ln):
            _line_taxable_sum = sum(
                max(float(l.get("qty", 0) or 0) * float(l.get("rate", 0) or 0) - float(l.get("discount_amount", 0) or 0), 0)
                for l in ln
            )
            if _line_taxable_sum > 0:
                _raw_rate = tax_total / _line_taxable_sum * 100
                _rate = min([0, 5, 12, 18, 28], key=lambda s: abs(s - _raw_rate))
                for l in ln:
                    _lt = max(float(l.get("qty", 0) or 0) * float(l.get("rate", 0) or 0) - float(l.get("discount_amount", 0) or 0), 0)
                    l["gst_rate"] = _rate
                    l["gst_amount"] = round(_lt * _rate / 100, 2)

        doc: Dict[str, Any] = {
            "id": new_id(),
            "code": code,
            "date": str(r["txn_date"] or "")[:19] or now_iso(),
            "due_date": str(r["txn_due_date"] or "")[:10],
            "lines": ln,
            "subtotal": sub,
            "total": total,
            "round_off": float(r["txn_round_off_amount"] or 0),
            "notes": (r["txn_description"] or "").strip(),
            "place_of_supply": (r["txn_place_of_supply"] or "").strip(),
            "is_interstate": is_interstate,
            "vyapar_id": str(r["txn_id"]),
            "vyapar_txn_type": t,
            "source": "vyapar",
            "created_at": str(r["txn_date_created"] or now_iso()),
            "po_date": str(r["txn_po_date"] or "")[:10],
            "po_number": (r["txn_po_ref_number"] or "").strip(),
            "purchaser_name": purchaser_name_lookup.get(int(r["txn_id"]), ""),
            "payment_mode": _map_ptype(r["txn_payment_type_id"]),
            "ship_to_address": (r["txn_shipping_address"] or "").strip(),
        }
        if tds_amt:
            doc["tds"] = round(tds_amt, 2)
            if tds_info:
                doc["tds_rate"] = tds_info["rate"]
                doc["tds_section"] = tds_info["name"]
        if party_kind == "customer":
            doc["customer_id"] = _party_id_for("customer", party_name)
            doc["customer_name"] = party_name
            doc["cgst"] = cgst; doc["sgst"] = sgst; doc["igst"] = igst
            doc["gst_total"] = tax_total
            doc["outstanding"] = round(max(cur_bal, 0.0), 2)  # Vyapar's own live balance = ground truth
        else:
            doc["supplier_id"] = _party_id_for("supplier", party_name)
            doc["supplier_name"] = party_name
            # BUG FIX (2026-07-23): this branch used to omit cgst/sgst/igst entirely — only the
            # customer/invoice branch above wrote them, even though `cgst`/`sgst`/`igst` were computed
            # for both types up front. Every imported vendor_bill ended up with a correct gst_total but
            # no CGST/SGST/IGST split, which zeroed out Input Tax Credit on the GST Reports page for
            # ALL purchase bills. See /integrations/vyapar/backfill-bill-gst-split for the one-off fix
            # applied to already-imported bills.
            doc["cgst"] = cgst; doc["sgst"] = sgst; doc["igst"] = igst
            doc["gst_total"] = tax_total
            doc["outstanding"] = round(max(cur_bal, 0.0), 2)  # Vyapar's own live balance = ground truth

        # --- Status: chosen per COLLECTION, never per party side ----------------------------
        # BUG (found 2026-12-11): status used to be set inside the two party branches above, so one
        # rule was applied to eight document types that do not share a status vocabulary.
        # party_kind == "supplier" routes vendor_bills, purchase_returns AND purchase_orders here;
        # party_kind == "customer" routes invoices, credit_notes, sale_orders AND quotations.
        #
        # The supplier branch wrote "received"/"open" — the PurchaseOrder words — onto every vendor
        # bill (VendorBill.status is Literal["unpaid","paid","partial","overdue"], and "open" is not
        # in any model's vocabulary at all). A dry run of the 11-12-2026 backup had 1,871 bills about
        # to take a status their own model cannot represent, which would have emptied every
        # unpaid/paid/partial/overdue filter and the payables ageing report. The importer writes
        # straight to Mongo rather than through the Pydantic model, so nothing validated any of it.
        #
        # Vyapar hands us exactly ONE signal here: the live balance. A balance describes a PAYMENT
        # state. It says nothing about where an order sits in its own lifecycle. So status is set
        # only for the document types whose status IS a payment state; the order types are left
        # alone rather than given a lifecycle we were never told about.
        _settled = cur_bal <= 0.01
        if collection_name == "invoices":
            # Literal["draft","sent","paid","overdue"]. "overdue" is deliberately not set: it is
            # today's date measured against due_date, so baking it in here is stale by morning.
            doc["status"] = "paid" if _settled else "sent"
        elif collection_name == "vendor_bills":
            # Literal["unpaid","paid","partial","overdue"]. Same reasoning on "overdue".
            doc["status"] = ("paid" if _settled
                             else "partial" if cur_bal < float(total) - 0.01
                             else "unpaid")
        elif collection_name in ("credit_notes", "purchase_returns"):
            # Literal["draft","issued","settled"]. The document exists in the backup, so it was
            # issued; it is settled once nothing is outstanding against it.
            doc["status"] = "settled" if _settled else "issued"
        # purchase_orders, sale_orders and quotations are deliberately NOT given a status. Their
        # vocabularies describe the order (received / confirmed / accepted / rejected), we are not
        # reading Vyapar's native order status, and a money balance cannot stand in for it. A new
        # document takes its model default; an existing one keeps whatever it already has. Reading
        # the real order status out of the backup is its own job, not a guess made here.
        # Prepared-but-not-raised sale invoices. Surfaced so the accountant can chase whatever the
        # client still owes us before it can be raised (usually a PO).
        doc["is_raised"] = not is_draft

        # An already-imported document keeps its ORIGINAL id, while doc["id"] holds a freshly
        # minted UUID that was never stored. txn_to_doc - and the payment allocations built from
        # it - used that phantom id, so every re-import orphaned the allocations it wrote (405
        # dangling links / Rs 1.19 cr found live on 2026-08-29). Always adopt the stored id.
        # Now served from the preloaded snapshot instead of a find_one per row, so it also works
        # during a dry run - which makes the dry-run allocation preview accurate too.
        _existing = existing_by_coll.get(collection_name, {}).get(doc["vyapar_id"])
        if _existing and _existing.get("id"):
            doc["id"] = _existing["id"]
        _track(collection_name, doc, _existing, VYAPAR_OWNED_DOC_FIELDS)

        if not opts.dry_run:
            doc_ops.setdefault(collection_name, []).append(
                UpdateOne({"vyapar_id": doc["vyapar_id"]},
                          _vy_upsert_body(doc, VYAPAR_OWNED_DOC_FIELDS, opts.update_existing),
                          upsert=True))
        if t in (1, 2):
            txn_to_doc[int(r["txn_id"])] = {"id": doc["id"], "code": doc["code"], "dtype": "invoice" if t == 1 else "vendor_bill"}
            if cur_bal > 0.01:
                # ERP will show: total - (cash-on-doc payment) - later allocations = starts at bal
                inv_open[int(r["txn_id"])] = [party_kind, party_name, bal]
            if cash > 0.01 and bal > 0.01:
                # Cash taken on the doc itself must become a payment record, else ERP overstates outstanding
                cash_on_doc.append({"is_in": t == 1, "party": party_name,
                                    "date": str(r["txn_date"] or "")[:10] or now_iso()[:10],
                                    "amount": round(cash, 2), "ptype_id": r["txn_payment_type_id"],
                                    "doc_id": doc["id"], "doc_code": doc["code"], "txn_id": int(r["txn_id"])})
        # The counter key comes straight from TYPE_ROUTES rather than a parallel if/elif chain.
        # That chain was a second place to remember every type, and it silently under-reported
        # anything added to the routing table but not to itself: txn_type 83 imported perfectly
        # on 2026-11-04 while the summary still read "proformas: 1". One list, one source.
        res[route[1]] = res.get(route[1], 0) + 1

    if not opts.dry_run:
        for _coll_name, _ops in doc_ops.items():
            await _flush_bulk(getattr(db, _coll_name), _ops)

    # --- Payments In/Out (kb_transactions type 3/4) + bill-to-bill allocations (kb_txn_links) ---
    # (ptype_name / _map_ptype now built earlier, above the invoice/bill loop, so both passes share it —
    # for payments-in/out specifically, "Credit" doesn't make sense, so treat a missing type as Cash.)
    def _map_ptype_payment(pid):
        return "Cash" if pid is None else _map_ptype(pid)

    # Vyapar writes a settlement link in EITHER direction: usually the payment is txn_1 and the
    # document txn_2, but sometimes the reverse. This used to read only
    # `WHERE txn_links_txn_1_type IN (3,4)`, so every reversed row was invisible.
    #
    # Measured on the 11-12-2026 backup: 2,941 link rows, of which 53 were reversed
    # (42 bill<-payment-out, 11 invoice<-payment-in) worth Rs 35,92,285. Those 53 covered 49
    # documents that Vyapar shows as fully settled, and the ERP still showed as owing. It also
    # made the import contradict itself: the document was written "paid" from Vyapar's balance,
    # then _refresh_*_paid_status recomputed from the (missing) allocations and put it back to
    # unpaid - which is why the same 50 documents reappeared in every dry run (see #214).
    #
    # The money it hid was real: invoices 2627/045 (Rs 1,50,568) and 2627/063 (Rs 43,306) are
    # paid in Vyapar but counted as receivable here - exactly the Rs 1,93,874 FY2026-27 gap.
    # 2627/063 had even been written down as a customer to chase.
    pay_allocs: Dict[int, List] = {}
    res["payment_links_unmatched"] = 0
    try:
        cur.execute('SELECT txn_links_txn_1_id, txn_links_txn_1_type, '
                    'txn_links_txn_2_id, txn_links_txn_2_type, txn_links_amount FROM "kb_txn_links"')
        for r in cur.fetchall():
            pair = _pair_payment_link(r["txn_links_txn_1_type"], r["txn_links_txn_1_id"],
                                      r["txn_links_txn_2_type"], r["txn_links_txn_2_id"])
            if pair is None:
                # Neither side is a payment - e.g. a credit note (21) applied against an invoice.
                # Counted rather than dropped in silence: invisible failure is what let the
                # reversed rows sit unnoticed for as long as they did.
                res["payment_links_unmatched"] += 1
                continue
            pay_id, doc_id = pair
            pay_allocs.setdefault(pay_id, []).append((doc_id, float(r["txn_links_amount"] or 0)))
    except Exception:
        pass

    res["payments_in"] = 0; res["payments_out"] = 0
    payin_ops: List[UpdateOne] = []
    payout_ops: List[UpdateOne] = []
    cur.execute("SELECT * FROM kb_transactions WHERE txn_type IN (3,4)")
    _pay_n = 0
    for r in cur.fetchall():
        _pay_n += 1
        await _vy_breathe(_pay_n)
        t = int(r["txn_type"]); is_in = (t == 3)
        if is_in and not opts.sales: continue
        if (not is_in) and not opts.purchases: continue
        party = name_lookup.get(int(r["txn_name_id"]) if r["txn_name_id"] is not None else -1, "Unknown")
        amt = float(r["txn_cash_amount"] or 0) + float(r["txn_balance_amount"] or 0)
        allocs = []
        for (doc_txn, a) in pay_allocs.get(int(r["txn_id"]), []):
            m = txn_to_doc.get(doc_txn)
            if m and a > 0:
                # document_type comes from the document that was actually linked, not from the
                # payment's direction. Guessing it from `is_in` happens to be right for the normal
                # case and silently wrong for anything else - the allocation would claim to settle
                # an invoice while pointing at a bill's id, and settle neither.
                allocs.append({"document_id": m["id"], "document_code": m["code"],
                               "document_type": m["dtype"], "amount": round(a, 2), "tds_amount": 0})
                if doc_txn in inv_open:
                    inv_open[doc_txn][2] -= a
        allocated = round(sum(x["amount"] for x in allocs), 2)
        code = (f"PMT-IN-VY-{r['txn_id']}" if is_in else f"PMT-OUT-VY-{r['txn_id']}")
        pdoc = {"id": new_id(), "code": code,
                "party_id": _party_id_for("customer" if is_in else "supplier", party),
                "party_name": party,
                "date": str(r["txn_date"] or "")[:10] or now_iso()[:10], "amount": round(amt, 2),
                "allocated_amount": allocated, "payment_type": _map_ptype_payment(r["txn_payment_type_id"]),
                "ref_no": (r["txn_ref_number_char"] or "").strip(), "bank_name": "", "allocations": allocs,
                "notes": (r["txn_description"] or "").strip(), "vyapar_id": str(r["txn_id"]), "source": "vyapar",
                "created_at": str(r["txn_date_created"] or now_iso())}
        pdoc["status"] = "Used" if (allocated >= amt - 0.01 and allocated > 0) else ("Partially Used" if allocated > 0 else "Unused")
        _pcoll = "payments_in" if is_in else "payments_out"
        _pex = existing_by_coll.get(_pcoll, {}).get(pdoc["vyapar_id"])
        if _pex and _pex.get("id"):
            pdoc["id"] = _pex["id"]
        _track(_pcoll, pdoc, _pex, VYAPAR_OWNED_PAYMENT_FIELDS)
        if not opts.dry_run:
            _op = UpdateOne({"vyapar_id": pdoc["vyapar_id"]},
                            _vy_upsert_body(pdoc, VYAPAR_OWNED_PAYMENT_FIELDS, opts.update_existing),
                            upsert=True)
            (payin_ops if is_in else payout_ops).append(_op)
        if is_in: res["payments_in"] += 1
        else: res["payments_out"] += 1

    # --- Cash taken on the doc itself -> synthetic payment with allocation (keeps outstanding exact) ---
    for cp in cash_on_doc:
        pdoc = {"id": new_id(),
                "code": ("PMT-IN-VYCASH-" if cp["is_in"] else "PMT-OUT-VYCASH-") + str(cp["txn_id"]),
                "party_id": _party_id_for("customer" if cp["is_in"] else "supplier", cp["party"]),
                "party_name": cp["party"], "date": cp["date"], "amount": cp["amount"],
                "allocated_amount": cp["amount"], "payment_type": _map_ptype_payment(cp["ptype_id"]),
                "ref_no": "", "bank_name": "",
                "allocations": [{"document_id": cp["doc_id"], "document_code": cp["doc_code"],
                                 "document_type": "invoice" if cp["is_in"] else "vendor_bill",
                                 "amount": cp["amount"], "tds_amount": 0}],
                "notes": "Cash on document (Vyapar import)", "status": "Used",
                "vyapar_id": f"cash-{cp['txn_id']}", "source": "vyapar", "created_at": now_iso()}
        _pcoll = "payments_in" if cp["is_in"] else "payments_out"
        _pex = existing_by_coll.get(_pcoll, {}).get(pdoc["vyapar_id"])
        if _pex and _pex.get("id"):
            pdoc["id"] = _pex["id"]
        _track(_pcoll, pdoc, _pex, VYAPAR_OWNED_PAYMENT_FIELDS)
        if not opts.dry_run:
            _op = UpdateOne({"vyapar_id": pdoc["vyapar_id"]},
                            _vy_upsert_body(pdoc, VYAPAR_OWNED_PAYMENT_FIELDS, opts.update_existing),
                            upsert=True)
            (payin_ops if cp["is_in"] else payout_ops).append(_op)
        res["cash_on_doc_payments"] += 1

    if not opts.dry_run:
        await _flush_bulk(db.payments_in, payin_ops)
        await _flush_bulk(db.payments_out, payout_ops)

    # --- Expenses (txn_type 7; category via txn_category_id -> kb_names name_type=2) ---
    if getattr(opts, "expenses", True):
        cat_map: Dict[int, Dict[str, str]] = {}
        try:
            cur.execute('SELECT name_id, full_name FROM "kb_names" WHERE name_type = 2')
            for r in cur.fetchall():
                nm = (r["full_name"] or "").strip()
                if not nm:
                    continue
                existing = await db.expense_categories.find_one({"name": nm}, {"_id": 0, "id": 1})
                if existing:
                    cid = existing["id"]
                else:
                    cid = new_id()
                    if not opts.dry_run:
                        await db.expense_categories.insert_one(
                            {"id": cid, "name": nm, "classification": "indirect", "created_at": now_iso()})
                cat_map[int(r["name_id"])] = {"id": cid, "name": nm}
        except Exception:
            pass
        exp_ops: List[UpdateOne] = []
        cur.execute("SELECT * FROM kb_transactions WHERE txn_type = 7")
        _exp_n = 0
        for r in cur.fetchall():
            _exp_n += 1
            await _vy_breathe(_exp_n)
            e_cash = float(r["txn_cash_amount"] or 0); e_bal = float(r["txn_balance_amount"] or 0)
            cat_id = int(r["txn_category_id"]) if r["txn_category_id"] is not None else -1
            cat = cat_map.get(cat_id, {"id": "", "name": "Other"})
            edoc = {"id": new_id(), "code": f"EXP-VY-{r['txn_id']}",
                    "category_id": cat["id"], "category_name": cat["name"],
                    "party_id": "", "party_name": "",
                    "date": str(r["txn_date"] or "")[:19] or now_iso(),
                    "amount": round(e_cash + e_bal, 2), "paid_amount": round(e_cash, 2),
                    "payment_type": _map_ptype_payment(r["txn_payment_type_id"]),
                    "ref_no": (r["txn_ref_number_char"] or "").strip(),
                    "notes": (r["txn_description"] or "").strip(),
                    "status": "Paid" if e_bal <= 0.01 else ("Partial" if e_cash > 0.01 else "Unpaid"),
                    "vyapar_id": str(r["txn_id"]), "source": "vyapar",
                    "created_at": str(r["txn_date_created"] or now_iso())}
            _eex = existing_by_coll.get("expenses", {}).get(edoc["vyapar_id"])
            if _eex and _eex.get("id"):
                edoc["id"] = _eex["id"]
            _track("expenses", edoc, _eex, VYAPAR_OWNED_EXPENSE_FIELDS)
            if not opts.dry_run:
                exp_ops.append(UpdateOne({"vyapar_id": edoc["vyapar_id"]},
                                         _vy_upsert_body(edoc, VYAPAR_OWNED_EXPENSE_FIELDS, opts.update_existing),
                                         upsert=True))
            res["expenses"] += 1
        if not opts.dry_run:
            await _flush_bulk(db.expenses, exp_ops)

    # --- Party opening balances: gap between Vyapar's live party balance and ERP-derived outstanding ---
    # (covers pre-history opening balances, advances, unlinked payments, credit-note effects)
    derived_open: Dict[str, Dict[str, float]] = {"customer": {}, "supplier": {}}
    for v in inv_open.values():
        if v[2] > 0.01:
            derived_open[v[0]][v[1]] = derived_open[v[0]].get(v[1], 0.0) + v[2]
    if opts.parties:
        try:
            # Batched. This used to issue one await db.<coll>.update_one() per party per side -
            # with 423 parties that is up to ~850 sequential round-trips to Atlas, and it was a
            # large part of why a full import took over ten minutes.
            open_cust_ops: List[UpdateOne] = []
            open_supp_ops: List[UpdateOne] = []
            cur.execute('SELECT full_name, amount FROM "kb_names" WHERE name_type = 1')
            for r in cur.fetchall():
                nm = (r["full_name"] or "").strip()
                if not nm:
                    continue
                vy = float(r["amount"] or 0)
                # Handle BOTH sides for every party (dual-role parties + zero-balance parties with open
                # docs + advances held with the "other" side, e.g. a supplier we overpaid = receivable).
                # Upsert so the record is created on whichever side must carry the balance.
                cust_diff = round(max(vy, 0.0) - derived_open["customer"].get(nm, 0.0), 2)
                if abs(cust_diff) > 0.01:
                    if not opts.dry_run:
                        open_cust_ops.append(UpdateOne(
                            {"name": nm},
                            {"$set": {"opening_balance": cust_diff, "vyapar_balance": vy},
                             "$setOnInsert": {"id": new_id(), "source": "vyapar", "created_at": now_iso()}},
                            upsert=True))
                    res["opening_balances"] += 1
                supp_diff = round(max(-vy, 0.0) - derived_open["supplier"].get(nm, 0.0), 2)
                if abs(supp_diff) > 0.01:
                    if not opts.dry_run:
                        open_supp_ops.append(UpdateOne(
                            {"name": nm},
                            {"$set": {"opening_balance": supp_diff, "vyapar_balance": vy},
                             "$setOnInsert": {"id": new_id(), "source": "vyapar", "created_at": now_iso()}},
                            upsert=True))
                    res["opening_balances"] += 1
            if not opts.dry_run:
                await _flush_bulk(db.customers, open_cust_ops)
                await _flush_bulk(db.suppliers, open_supp_ops)
        except Exception:
            pass

    # Refresh paid/unpaid status now that allocations exist
    if not opts.dry_run:
        try:
            await _refresh_invoice_paid_status([m["id"] for m in txn_to_doc.values() if m["dtype"] == "invoice"])
            await _refresh_bill_paid_status([m["id"] for m in txn_to_doc.values() if m["dtype"] == "vendor_bill"])
        except Exception:
            pass

    # --- update_existing report -----------------------------------------------------------------
    # Records the ERP imported from Vyapar that are ABSENT from this backup. Reported only, never
    # deleted: they may have been cancelled in Vyapar, but they may equally carry a filed e-way
    # bill or IRN that legally has to be retained. Only collections actually processed in this run
    # are eligible, so unticking Sales/Purchases can't make everything look vanished.
    vanished: List[Dict[str, Any]] = []
    for _cn in sorted(processed_colls):
        _seen = seen_vyapar_ids.get(_cn, set())
        for _vid, _d in existing_by_coll.get(_cn, {}).items():
            if _vid in _seen:
                continue
            vanished.append({"collection": _cn, "vyapar_id": _vid, "code": _d.get("code"),
                             "party": _d.get("customer_name") or _d.get("supplier_name") or _d.get("party_name") or "",
                             "date": _d.get("date"), "total": _d.get("total"),
                             "outstanding": _d.get("outstanding")})
    upd["outstanding_before"] = round(upd["outstanding_before"], 2)
    upd["outstanding_after"] = round(upd["outstanding_after"], 2)
    upd["outstanding_delta"] = round(upd["outstanding_after"] - upd["outstanding_before"], 2)
    for _bc in upd["by_collection"].values():
        _bc["outstanding_before"] = round(_bc["outstanding_before"], 2)
        _bc["outstanding_after"] = round(_bc["outstanding_after"], 2)
        _bc["outstanding_delta"] = round(_bc["outstanding_after"] - _bc["outstanding_before"], 2)
    upd["vanished_count"] = len(vanished)
    upd["vanished_samples"] = vanished[:40]
    upd["note"] = (
        "Preview only - update_existing was OFF, so these changes were NOT written. "
        "Re-run with update_existing=true to apply them."
        if not opts.update_existing else
        ("Preview only - dry_run was ON, nothing was written."
         if opts.dry_run else "Applied.")
    )
    res["updates"] = upd

    con.close()
    return res

async def _do_import_generic_sqlite(path: Path, opts: VyaparImportIn) -> Dict[str, Any]:
    """Fallback for non-Vyapar SQLite DBs (e.g. an exported generic db). Best-effort."""
    import sqlite3
    res = {"parties": 0, "items": 0, "sales": 0, "purchases": 0}
    con = sqlite3.connect(str(path)); con.row_factory = sqlite3.Row
    cur = con.cursor()
    cur.execute("SELECT name FROM sqlite_master WHERE type='table'")
    tables = {r[0].lower(): r[0] for r in cur.fetchall()}
    def _try_select(candidates: List[str]):
        for c in candidates:
            if c.lower() in tables:
                try:
                    cur.execute(f'SELECT * FROM "{tables[c.lower()]}"'); return cur.fetchall()
                except Exception: pass
        return None
    if opts.parties:
        for r in _try_select(["parties", "party"]) or []:
            d = {k: r[k] for k in r.keys()}; p = _map_row(d, PARTY_COLS)
            if not p.get("name"): continue
            doc = {"id": new_id(), "name": str(p["name"])[:120], "phone": str(p.get("phone","") or ""),
                   "email": str(p.get("email","") or ""), "gstin": str(p.get("gstin","") or ""),
                   "address": str(p.get("address","") or ""), "state": str(p.get("state","") or ""),
                   "source": "vyapar", "created_at": now_iso()}
            if not opts.dry_run:
                await db.customers.update_one({"name": doc["name"]}, {"$setOnInsert": doc}, upsert=True)
            res["parties"] += 1
    con.close()
    return res

async def _do_import_xlsx(path: Path, opts: VyaparImportIn) -> Dict[str, Any]:
    from openpyxl import load_workbook
    res = {"parties": 0, "items": 0, "sales": 0, "purchases": 0}
    wb = load_workbook(filename=str(path), read_only=True, data_only=True)
    for sheet_name in wb.sheetnames:
        ws = wb[sheet_name]
        it = ws.iter_rows(values_only=True)
        try:
            headers_row = next(it)
        except StopIteration:
            continue
        headers = [str(h or "").strip() for h in headers_row]
        if not any(headers): continue
        kind = _classify_sheet(headers)
        rows = []
        for r in it:
            d = {headers[i]: (r[i] if i < len(r) else None) for i in range(len(headers))}
            rows.append(d)
        if kind == "parties" and opts.parties:
            for d in rows:
                p = _map_row(d, PARTY_COLS)
                if not p.get("name"): continue
                doc = {"id": new_id(), "name": str(p["name"])[:120],
                       "phone": str(p.get("phone","") or ""), "email": str(p.get("email","") or ""),
                       "gstin": str(p.get("gstin","") or ""), "address": str(p.get("address","") or ""),
                       "state": str(p.get("state","") or ""), "source": "vyapar", "created_at": now_iso()}
                if not opts.dry_run:
                    await db.customers.update_one({"name": doc["name"]}, {"$setOnInsert": doc}, upsert=True)
                res["parties"] += 1
        elif kind == "items" and opts.items:
            for d in rows:
                it_ = _map_row(d, ITEM_COLS)
                if not it_.get("name"): continue
                doc = {"id": new_id(), "item_code": "VY-" + new_id()[:8].upper(),
                       "name": str(it_["name"])[:160], "hsn": str(it_.get("hsn","") or ""),
                       "unit": str(it_.get("unit","NOS") or "NOS"),
                       "rate": float(it_.get("sale_price") or 0), "stock": float(it_.get("stock") or 0),
                       "reorder_level": 0, "source": "vyapar", "created_at": now_iso()}
                if not opts.dry_run:
                    await db.items.update_one({"name": doc["name"]}, {"$setOnInsert": doc}, upsert=True)
                res["items"] += 1
        elif kind == "sales" and opts.sales:
            for d in rows:
                s = _map_row(d, SALE_COLS)
                if not s.get("code"): continue
                doc = {"id": new_id(), "code": "VY-" + str(s["code"]),
                       "customer_id": "", "customer_name": str(s.get("customer_name","") or "Unknown"),
                       "date": str(s.get("date") or now_iso())[:19],
                       "lines": [], "subtotal": float(s.get("total") or 0),
                       "cgst": 0, "sgst": 0, "igst": 0,
                       "total": float(s.get("total") or 0),
                       "status": "paid" if (float(s.get("balance") or 0) == 0) else "sent",
                       "source": "vyapar", "created_at": now_iso()}
                if not opts.dry_run:
                    await db.invoices.update_one({"code": doc["code"]}, {"$setOnInsert": doc}, upsert=True)
                res["sales"] += 1
        elif kind == "purchases" and opts.purchases:
            for d in rows:
                p = _map_row(d, PURCHASE_COLS)
                if not p.get("code"): continue
                doc = {"id": new_id(), "code": "VY-" + str(p["code"]),
                       "supplier_id": "", "supplier_name": str(p.get("supplier_name","") or "Unknown"),
                       "date": str(p.get("date") or now_iso())[:19],
                       "lines": [], "subtotal": float(p.get("total") or 0),
                       "gst_total": 0, "total": float(p.get("total") or 0),
                       "status": "received", "source": "vyapar", "created_at": now_iso()}
                if not opts.dry_run:
                    await db.purchase_orders.update_one({"code": doc["code"]}, {"$setOnInsert": doc}, upsert=True)
                res["purchases"] += 1
    wb.close()
    return res

_VYAPAR_BG_TASKS: set = set()

async def _run_vyapar_import_job(job_id: str, path: Path, kind: str, payload: "VyaparImportIn", user: dict):
    """Runs the (potentially multi-minute) import off the request/response cycle so Railway's
    edge proxy never kills it with a 503 mid-import. Progress/result is polled via job_id."""
    try:
        p = path
        k = kind
        if k in ("zip", "zip_sqlite"):
            import zipfile, tempfile
            with zipfile.ZipFile(p) as z:
                inner = [n for n in z.namelist() if n.endswith(".db") or n.endswith(".sqlite") or n.endswith(".vyp")]
                if not inner:
                    raise ValueError("Archive doesn't contain a SQLite database.")
                tmpd = Path(tempfile.mkdtemp())
                z.extract(inner[0], tmpd)
                p = tmpd / inner[0]
                k = "sqlite"
        if k == "sqlite":
            details = await _do_import_sqlite(p, payload)
        elif k == "xlsx":
            details = await _do_import_xlsx(p, payload)
        else:
            raise ValueError(f"Cannot import file kind '{k}'. Please export an Excel file from Vyapar (Reports → Sale/Party/Item/Purchase Report → Excel icon).")
        await write_audit(user["name"], "vyapar_import", "import", payload.token,
                          {**details, "dry_run": payload.dry_run})
        bits = [f"{details.get(k2,0)} {k2.replace('_',' ')}" for k2 in
                ("parties","items","sales","purchases","payments_in","payments_out","quotations","sale_orders","purchase_orders","delivery_challans","job_work_out","sale_returns")
                if details.get(k2)]
        summary = " · ".join(bits) or "nothing matched"
        _u = details.get("updates") or {}
        if _u.get("changed"):
            summary += f" · {_u['changed']} existing record(s) {'updated' if _u.get('enabled') and not payload.dry_run else 'would change'}"
            if abs(float(_u.get("outstanding_delta") or 0)) > 0.01:
                summary += f" · outstanding {_u['outstanding_delta']:+,.2f}"
        if _u.get("vanished_count"):
            summary += f" · {_u['vanished_count']} not in this backup (review)"
        if payload.dry_run: summary += " (dry run)"
        if details.get("company_seeded"): summary += " · company details auto-filled"
        await db.vyapar_import_jobs.update_one({"id": job_id}, {"$set": {
            "status": "done", "finished_at": now_iso(),
            "result": {"ok": True, "summary": summary, "details": details, "dry_run": payload.dry_run},
        }})
    except Exception as e:
        await db.vyapar_import_jobs.update_one({"id": job_id}, {"$set": {
            "status": "error", "finished_at": now_iso(), "error": str(e),
        }})

@api.post("/integrations/vyapar/import")
async def vyapar_import(payload: VyaparImportIn, user=Depends(require_roles("admin"))):
    meta = await db.vyapar_uploads.find_one({"id": payload.token, "user_id": user["id"]}, {"_id": 0})
    if not meta:
        raise HTTPException(404, "Upload not found. Re-upload the file.")
    path = Path(meta["path"])
    if not path.exists():
        raise HTTPException(404, "Uploaded file is no longer on disk. Please re-upload.")
    job_id = new_id()
    await db.vyapar_import_jobs.insert_one({
        "id": job_id, "token": payload.token, "user_id": user["id"], "user_name": user["name"],
        "status": "running", "opts": payload.dict(), "started_at": now_iso(),
    })
    task = asyncio.create_task(_run_vyapar_import_job(job_id, path, meta.get("kind"), payload, user))
    _VYAPAR_BG_TASKS.add(task)
    task.add_done_callback(_VYAPAR_BG_TASKS.discard)
    return {"ok": True, "job_id": job_id, "status": "running"}

@api.get("/integrations/vyapar/import/jobs/{job_id}")
async def vyapar_import_job_status(job_id: str, user=Depends(require_roles("admin"))):
    job = await db.vyapar_import_jobs.find_one({"id": job_id, "user_id": user["id"]}, {"_id": 0})
    if not job:
        raise HTTPException(404, "Job not found")
    return job


class _VyaparBackfillIn(BaseModel):
    token: str

@api.post("/integrations/vyapar/backfill-outstanding")
async def vyapar_backfill_outstanding(payload: _VyaparBackfillIn, user=Depends(require_roles("admin"))):
    """One-off migration for invoices/bills imported before certain fields existed. Sets, via $set
    matched by vyapar_id (safe to re-run, no re-insert/duplication):
    - outstanding = Vyapar's own live txn_current_balance (ground truth)
    - po_date / po_number / ship_to_address / purchaser_name / payment_mode — these existed in the
      original .vyb all along (txn_po_date, txn_po_ref_number, txn_shipping_address, kb_udf_values
      "Purchaser Name", txn_payment_type_id) but weren't mapped by the importer at the time these
      docs were first created, so they were silently missing from the invoice/bill PDF."""
    import sqlite3, zipfile, tempfile
    meta = await db.vyapar_uploads.find_one({"id": payload.token, "user_id": user["id"]}, {"_id": 0})
    if not meta:
        raise HTTPException(404, "Upload not found. Re-upload the file.")
    path = Path(meta["path"])
    if not path.exists():
        raise HTTPException(404, "Uploaded file is no longer on disk. Please re-upload.")
    kind = meta.get("kind")
    if kind in ("zip", "zip_sqlite"):
        with zipfile.ZipFile(path) as z:
            inner = [n for n in z.namelist() if n.endswith(".db") or n.endswith(".sqlite") or n.endswith(".vyp")]
            if not inner:
                raise HTTPException(400, "Archive doesn't contain a SQLite database.")
            tmpd = Path(tempfile.mkdtemp())
            z.extract(inner[0], tmpd)
            path = tmpd / inner[0]

    def _run():
        con = sqlite3.connect(str(path)); con.row_factory = sqlite3.Row
        cur = con.cursor()

        purchaser_lookup: Dict[int, str] = {}
        try:
            cur.execute('SELECT udf_field_id FROM "kb_udf_fields" WHERE udf_field_name = ?', ("Purchaser Name",))
            _pf_ids = [int(r["udf_field_id"]) for r in cur.fetchall()]
            if _pf_ids:
                qmarks = ",".join("?" * len(_pf_ids))
                cur.execute(f'SELECT udf_ref_id, udf_value FROM "kb_udf_values" WHERE udf_value_field_id IN ({qmarks})', _pf_ids)
                for r in cur.fetchall():
                    if r["udf_value"]:
                        purchaser_lookup[int(r["udf_ref_id"])] = str(r["udf_value"]).strip()
        except Exception:
            pass

        ptype_lookup: Dict[int, str] = {}
        try:
            cur.execute('SELECT paymentType_id, paymentType_name FROM "kb_paymentTypes"')
            for r in cur.fetchall():
                ptype_lookup[int(r["paymentType_id"])] = (r["paymentType_name"] or "")
        except Exception:
            pass

        def map_ptype(pid):
            if pid is None:
                return "Credit"
            nm = (ptype_lookup.get(int(pid)) if pid is not None else "") or ""
            nmu = nm.upper()
            if "CASH" in nmu: return "Cash"
            if "CHEQUE" in nmu: return "Cheque"
            if "UPI" in nmu: return "UPI"
            if "CARD" in nmu: return "Card"
            return "Bank Transfer" if nm else "Credit"

        cur.execute("""SELECT txn_id, txn_type, txn_current_balance, txn_po_date, txn_po_ref_number,
                              txn_shipping_address, txn_payment_type_id
                       FROM kb_transactions WHERE txn_type IN (1,2)""")
        out_rows = []
        for r in cur.fetchall():
            txn_id = int(r["txn_id"])
            out_rows.append({
                "txn_id": txn_id, "txn_type": int(r["txn_type"]),
                "cur_bal": float(r["txn_current_balance"] or 0),
                "po_date": str(r["txn_po_date"] or "")[:10],
                "po_number": (r["txn_po_ref_number"] or "").strip(),
                "ship_to_address": (r["txn_shipping_address"] or "").strip(),
                "purchaser_name": purchaser_lookup.get(txn_id, ""),
                "payment_mode": map_ptype(r["txn_payment_type_id"]),
            })
        con.close()
        return out_rows

    rows = await asyncio.to_thread(_run)
    updated_inv = 0; updated_bill = 0
    for row in rows:
        txn_id = row["txn_id"]; t = row["txn_type"]; cur_bal = row["cur_bal"]
        out = round(max(cur_bal, 0.0), 2)
        # Same BUG FIX as the main importer (2026-12-11): the bill branch wrote "received"/"open",
        # which are PurchaseOrder statuses, into VendorBill.status — a field whose Literal only allows
        # unpaid/paid/partial/overdue. Writes here go straight to Mongo, so nothing rejected them.
        #
        # Only paid/unpaid are set here, never "partial": deciding partial needs the document's total
        # to compare against the balance, and this endpoint's query fetches txn_current_balance only.
        # Rather than guess at which Vyapar column holds the original amount, the main importer — which
        # already has `total` in hand — is the one place that sets "partial".
        status = ("paid" if cur_bal <= 0.01 else "sent") if t == 1 else ("paid" if cur_bal <= 0.01 else "unpaid")
        coll = db.invoices if t == 1 else db.vendor_bills
        updates = {"outstanding": out, "status": status}
        if row["po_date"]: updates["po_date"] = row["po_date"]
        if row["po_number"]: updates["po_number"] = row["po_number"]
        if row["ship_to_address"]: updates["ship_to_address"] = row["ship_to_address"]
        if row["purchaser_name"]: updates["purchaser_name"] = row["purchaser_name"]
        if row["payment_mode"]: updates["payment_mode"] = row["payment_mode"]
        res = await coll.update_one({"vyapar_id": str(txn_id)}, {"$set": updates})
        if res.matched_count:
            if t == 1: updated_inv += 1
            else: updated_bill += 1
    return {"ok": True, "invoices_updated": updated_inv, "bills_updated": updated_bill, "total_rows": len(rows)}


class _GstLineBackfillIn(BaseModel):
    dry_run: bool = True

_GST_SLABS = [0, 5, 12, 18, 28]

async def _backfill_line_gst_for_collection(coll, dry_run: bool):
    affected = 0
    examples = []
    cursor = coll.find({"source": "vyapar"}, {"_id": 0, "id": 1, "code": 1, "lines": 1, "cgst": 1, "sgst": 1, "igst": 1, "subtotal": 1})
    async for doc in cursor:
        lines = doc.get("lines") or []
        if not lines:
            continue
        doc_tax_total = float(doc.get("cgst", 0) or 0) + float(doc.get("sgst", 0) or 0) + float(doc.get("igst", 0) or 0)
        if doc_tax_total <= 0.01:
            continue  # genuinely a 0-tax / non-GST document — leave alone
        if any(float(l.get("gst_rate", 0) or 0) > 0 for l in lines):
            continue  # lines already carry a real rate — not the bug we're fixing
        subtotal = float(doc.get("subtotal", 0) or 0)
        if subtotal <= 0:
            continue
        raw_rate = doc_tax_total / subtotal * 100
        rate = min(_GST_SLABS, key=lambda s: abs(s - raw_rate))
        if rate <= 0:
            continue
        new_lines = []
        for l in lines:
            qty = float(l.get("qty", 0) or 0); r = float(l.get("rate", 0) or 0)
            disc = float(l.get("discount_amount", 0) or 0)
            taxable = max(qty * r - disc, 0)
            new_lines.append({**l, "gst_rate": rate, "gst_amount": round(taxable * rate / 100, 2)})
        affected += 1
        if len(examples) < 8:
            examples.append({"id": doc.get("id"), "code": doc.get("code"), "rate": rate})
        if not dry_run:
            await coll.update_one({"id": doc["id"]}, {"$set": {"lines": new_lines}})
    return affected, examples

@api.post("/integrations/vyapar/backfill-line-gst")
async def vyapar_backfill_line_gst(payload: _GstLineBackfillIn, user=Depends(require_roles("admin"))):
    """One-off fix for invoices/bills whose line items show 0% GST on the PDF Tax Summary even
    though the document's own cgst/sgst/igst totals (and hence the grand total) are correct.
    Root cause: Vyapar's kb_lineitems.lineitem_tax_amount was often unset, so the importer's
    per-line implied_gst_rate came out 0 even for fully-taxed invoices. This derives the real
    rate from the document-level tax total instead (snapped to the nearest GST slab) and writes
    it onto every line. Pure Mongo — does not need the original .vyb re-uploaded. Call with
    dry_run=true first to see the affected count with no writes; dry_run=false to apply."""
    inv_count, inv_examples = await _backfill_line_gst_for_collection(db.invoices, payload.dry_run)
    bill_count, bill_examples = await _backfill_line_gst_for_collection(db.vendor_bills, payload.dry_run)
    return {"dry_run": payload.dry_run,
            "invoices_affected": inv_count, "invoice_examples": inv_examples,
            "vendor_bills_affected": bill_count, "vendor_bill_examples": bill_examples}


@api.post("/integrations/vyapar/backfill-bill-gst-split")
async def vyapar_backfill_bill_gst_split(payload: _GstLineBackfillIn, user=Depends(require_roles("admin"))):
    """One-off fix for the importer bug where every imported vendor_bill got a correct `gst_total`
    but NO cgst/sgst/igst fields at all (the customer/invoice import branch wrote them, the
    supplier/vendor_bill branch forgot to — fixed going forward at the import site above). Because
    GST Reports' Input Tax Credit and GSTR-2 both sum `cgst`/`sgst`/`igst` directly off the stored
    document (not from lines), every purchase bill was silently contributing ₹0 ITC even when it
    clearly carried real tax. This derives the split from the existing `gst_total` + `is_interstate`
    (same formula the importer already used) and writes it onto any vendor_bill still missing it.
    Safe to re-run; only touches docs where cgst/sgst/igst are all absent. dry_run=true previews the
    count with no writes."""
    cur = db.vendor_bills.find({
        "gst_total": {"$gt": 0.01},
        "cgst": {"$exists": False}, "sgst": {"$exists": False}, "igst": {"$exists": False},
    }, {"_id": 0, "id": 1, "code": 1, "gst_total": 1, "is_interstate": 1})
    affected = 0
    examples = []
    async for doc in cur:
        gt = float(doc.get("gst_total") or 0)
        inter = bool(doc.get("is_interstate"))
        cgst, sgst, igst = (0.0, 0.0, gt) if inter else (gt / 2, gt / 2, 0.0)
        affected += 1
        if len(examples) < 8:
            examples.append({"id": doc.get("id"), "code": doc.get("code"), "gst_total": gt,
                              "cgst": round(cgst, 2), "sgst": round(sgst, 2), "igst": round(igst, 2)})
        if not payload.dry_run:
            await db.vendor_bills.update_one(
                {"id": doc["id"]},
                {"$set": {"cgst": round(cgst, 2), "sgst": round(sgst, 2), "igst": round(igst, 2)}},
            )
    return {"dry_run": payload.dry_run, "vendor_bills_affected": affected, "examples": examples}


class VyaparReconcileIn(BaseModel):
    token: str

@api.post("/integrations/vyapar/backfill-codes")
async def vyapar_backfill_codes(payload: VyaparReconcileIn, dry_run: bool = True,
                                user=Depends(require_roles("admin"))):
    """One-off repair: rewrite document codes on ALREADY-imported records so they carry Vyapar's
    financial-year prefix (2627/066 instead of a bare 66), and mark prepared-but-unraised sale
    invoices as drafts.

    Needed because the importer used to read txn_invoice_prefix, which Vyapar leaves NULL, instead
    of txn_prefix_id -> kb_prefix.prefix_value. New imports are correct as of this release; this
    fixes the ~880 documents already in the database. Matching is by vyapar_id, which is the true
    identity of an imported document and never changes, so a code rewrite is safe.

    Defaults to a dry run: nothing is written unless dry_run=false is passed."""
    import sqlite3
    meta = await db.vyapar_uploads.find_one({"id": payload.token, "user_id": user["id"]}, {"_id": 0})
    if not meta:
        raise HTTPException(404, "Upload not found. Re-upload the file.")
    path = Path(meta["path"])
    if not path.exists():
        raise HTTPException(404, "Uploaded file is no longer on disk. Please re-upload.")
    kind = meta.get("kind")
    if kind in ("zip", "zip_sqlite"):
        import zipfile, tempfile
        with zipfile.ZipFile(path) as z:
            inner = [n for n in z.namelist() if n.endswith(".db") or n.endswith(".sqlite") or n.endswith(".vyp")]
            if not inner:
                raise HTTPException(400, "Archive doesn't contain a SQLite database.")
            tmpd = Path(tempfile.mkdtemp())
            z.extract(inner[0], tmpd)
            path = tmpd / inner[0]
            kind = "sqlite"
    if kind != "sqlite":
        raise HTTPException(400, "Code backfill needs a .vyb backup (SQLite), not an Excel export.")

    con = sqlite3.connect(str(path)); con.row_factory = sqlite3.Row
    cur = con.cursor()
    prefixes = {}
    try:
        cur.execute('SELECT prefix_id, prefix_value FROM "kb_prefix"')
        for r in cur.fetchall():
            prefixes[int(r["prefix_id"])] = (r["prefix_value"] or "").strip()
    except Exception:
        pass

    # Only the document types the ERP stores with a Vyapar-generated number. Purchase bills are
    # deliberately excluded: their code is the SUPPLIER's own bill number and carries no prefix.
    TYPE_COLL = {1: db.invoices, 24: db.sale_orders, 27: db.quotations,
                 28: db.purchase_orders, 65: db.proforma_invoices}
    cur.execute("""SELECT txn_id, txn_type, txn_ref_number_char, txn_prefix_id
                   FROM kb_transactions WHERE txn_type IN (1,24,27,28,65)""")
    rows = cur.fetchall()
    con.close()

    report = {"dry_run": dry_run, "scanned": len(rows), "changed": 0, "unchanged": 0,
              "not_in_erp": 0, "drafts": 0, "samples": [], "collisions": []}
    seen_codes = {}
    for r in rows:
        coll = TYPE_COLL.get(int(r["txn_type"]))
        if coll is None:
            continue
        vid = str(r["txn_id"])
        ref = (r["txn_ref_number_char"] or "").strip()
        pfx = prefixes.get(int(r["txn_prefix_id"]), "") if r["txn_prefix_id"] is not None else ""
        is_draft = (int(r["txn_type"]) == 1 and not ref)
        new_code = (f"{pfx}{ref}" if ref else f"DRAFT-{vid}").strip()
        if is_draft:
            report["drafts"] += 1
        seen_codes.setdefault(new_code, []).append(vid)
        doc = await coll.find_one({"vyapar_id": vid}, {"_id": 0, "id": 1, "code": 1})
        if not doc:
            report["not_in_erp"] += 1
            continue
        if doc.get("code") == new_code:
            report["unchanged"] += 1
            continue
        report["changed"] += 1
        if len(report["samples"]) < 40:
            report["samples"].append({"vyapar_id": vid, "old_code": doc.get("code"),
                                      "new_code": new_code, "is_raised": not is_draft})
        if not dry_run:
            await coll.update_one({"vyapar_id": vid},
                                  {"$set": {"code": new_code, "is_raised": not is_draft}})

    report["collisions"] = [{"code": c, "vyapar_ids": v} for c, v in seen_codes.items() if len(v) > 1]
    report["note"] = ("Dry run - nothing was written. Re-run with dry_run=false to apply."
                      if dry_run else "Applied.")
    return report


@api.post("/integrations/vyapar/reconcile")
async def vyapar_reconcile(payload: VyaparReconcileIn, user=Depends(require_roles("admin"))):
    """Compare live ERP data against an uploaded Vyapar backup — the cutover safety check.
    Every row shows Vyapar value vs ERP value; all-green means nothing was lost in import."""
    import sqlite3
    meta = await db.vyapar_uploads.find_one({"id": payload.token, "user_id": user["id"]}, {"_id": 0})
    if not meta:
        raise HTTPException(404, "Upload not found. Re-upload the file.")
    path = Path(meta["path"])
    if not path.exists():
        raise HTTPException(404, "Uploaded file is no longer on disk. Please re-upload.")
    kind = meta.get("kind")
    if kind in ("zip", "zip_sqlite"):
        import zipfile, tempfile
        with zipfile.ZipFile(path) as z:
            inner = [n for n in z.namelist() if n.endswith(".db") or n.endswith(".sqlite") or n.endswith(".vyp")]
            if not inner:
                raise HTTPException(400, "Archive doesn't contain a SQLite database.")
            tmpd = Path(tempfile.mkdtemp())
            z.extract(inner[0], tmpd)
            path = tmpd / inner[0]
            kind = "sqlite"
    if kind != "sqlite":
        raise HTTPException(400, "Reconciliation needs a .vyb backup (SQLite), not an Excel export.")

    con = sqlite3.connect(str(path)); con.row_factory = sqlite3.Row
    cur = con.cursor()

    def vy_count_total(ttypes):
        q = ",".join(str(t) for t in ttypes)
        cur.execute(f"SELECT COUNT(*) n, ROUND(SUM(COALESCE(txn_cash_amount,0)+COALESCE(txn_balance_amount,0)),2) s FROM kb_transactions WHERE txn_type IN ({q})")
        r = cur.fetchone()
        return int(r["n"] or 0), float(r["s"] or 0)

    async def erp_count_total(coll):
        docs = await coll.find({"source": "vyapar"}, {"_id": 0, "total": 1, "amount": 1}).to_list(50000)
        return len(docs), round(sum(float(d.get("total", d.get("amount", 0)) or 0) for d in docs), 2)

    rows: List[Dict[str, Any]] = []
    async def add_row(metric, vy_n, vy_s, coll):
        n, s = await erp_count_total(coll)
        rows.append({"metric": metric, "vyapar_count": vy_n, "erp_count": n,
                     "vyapar_total": round(vy_s, 2), "erp_total": s,
                     "ok": (vy_n == n) and abs(vy_s - s) < 1.0})

    await add_row("Sale Invoices", *vy_count_total([1]), db.invoices)
    await add_row("Purchase Bills", *vy_count_total([2]), db.vendor_bills)
    await add_row("Credit Notes (Sale Returns)", *vy_count_total([21]), db.credit_notes)
    await add_row("Purchase Returns", *vy_count_total([23]), db.purchase_returns)
    await add_row("Quotations", *vy_count_total([27]), db.quotations)
    await add_row("Sale Orders", *vy_count_total([24]), db.sale_orders)
    await add_row("Purchase Orders", *vy_count_total([28]), db.purchase_orders)
    await add_row("Delivery Challans", *vy_count_total([30]), db.delivery_challans)
    await add_row("Proforma Invoices", *vy_count_total([65]), db.proforma_invoices)
    await add_row("Expenses", *vy_count_total([7]), db.expenses)

    # Payments: ERP side excludes synthetic cash-on-doc records (vyapar_id starts with "cash-")
    for label, tt, coll in (("Payments In", 3, db.payments_in), ("Payments Out", 4, db.payments_out)):
        vy_n, vy_s = vy_count_total([tt])
        docs = await coll.find({"source": "vyapar", "vyapar_id": {"$not": {"$regex": "^cash-"}}},
                               {"_id": 0, "amount": 1}).to_list(50000)
        s = round(sum(float(d.get("amount") or 0) for d in docs), 2)
        rows.append({"metric": label, "vyapar_count": vy_n, "erp_count": len(docs),
                     "vyapar_total": round(vy_s, 2), "erp_total": s,
                     "ok": (vy_n == len(docs)) and abs(vy_s - s) < 1.0})

    # Parties + items + stock
    cur.execute("SELECT COUNT(*) FROM kb_names WHERE name_type = 1")
    vy_parties = int(cur.fetchone()[0] or 0)
    erp_cust = await db.customers.count_documents({"source": "vyapar"})
    erp_supp = await db.suppliers.count_documents({"source": "vyapar"})
    rows.append({"metric": "Parties (ERP: customers + suppliers, dual-role counted twice)",
                 "vyapar_count": vy_parties, "erp_count": erp_cust + erp_supp,
                 "vyapar_total": None, "erp_total": None, "ok": (erp_cust + erp_supp) >= vy_parties})
    cur.execute("SELECT COUNT(*) n, ROUND(SUM(COALESCE(item_stock_quantity,0)),2) q FROM kb_items WHERE item_is_active IS NULL OR item_is_active != 0")
    r = cur.fetchone(); vy_items, vy_qty = int(r["n"] or 0), float(r["q"] or 0)
    idocs = await db.items.find({"source": "vyapar"}, {"_id": 0, "qty_on_hand": 1}).to_list(50000)
    erp_qty = round(sum(float(d.get("qty_on_hand") or 0) for d in idocs), 2)
    rows.append({"metric": "Items / total stock qty", "vyapar_count": vy_items, "erp_count": len(idocs),
                 "vyapar_total": round(vy_qty, 2), "erp_total": erp_qty,
                 "ok": abs(vy_items - len(idocs)) <= 1 and abs(vy_qty - erp_qty) < 1.0})

    # THE money check: receivable/payable (ERP calc incl. opening balances) vs Vyapar live party balances
    cur.execute("SELECT SUM(CASE WHEN amount>0 THEN amount ELSE 0 END) r, SUM(CASE WHEN amount<0 THEN -amount ELSE 0 END) p FROM kb_names WHERE name_type = 1")
    r = cur.fetchone(); vy_recv, vy_pay = float(r["r"] or 0), float(r["p"] or 0)
    rp = await dashboard_receivable_payable(user)  # reuse the live calc
    rows.append({"metric": "RECEIVABLE (outstanding)", "vyapar_count": None, "erp_count": None,
                 "vyapar_total": round(vy_recv, 2), "erp_total": rp["receivable_total"],
                 "ok": abs(vy_recv - rp["receivable_total"]) < 1.0})
    rows.append({"metric": "PAYABLE (outstanding)", "vyapar_count": None, "erp_count": None,
                 "vyapar_total": round(vy_pay, 2), "erp_total": rp["payable_total"],
                 "ok": abs(vy_pay - rp["payable_total"]) < 1.0})

    con.close()
    all_ok = all(x["ok"] for x in rows)
    await write_audit(user["name"], "vyapar_reconcile", "import", payload.token, {"all_ok": all_ok})
    return {"all_ok": all_ok, "rows": rows,
            "note": "Counts compare ERP records imported from Vyapar (source=vyapar). Money rows compare full ERP outstanding (incl. opening balances) to Vyapar's live party balances."}




# ---------------------------------------------------------------------------
# AI Fixture Concept Generator — part drawing / 3D (STL) → jig & fixture brief
# ---------------------------------------------------------------------------
# The engineering rules (locating, clamping force, fits, materials, review checklist) live in
# their own module so they can be edited as Denplex learns from real jobs without touching
# server.py. Guarded: a problem in the rules file must degrade the fixture generator to its
# previous house-style-only behaviour, not stop the whole ERP from booting.
try:
    from fixture_rules import FIXTURE_DESIGN_RULES
except Exception as _e:      # pragma: no cover
    # `logger` is bound further down this file, so log through the module directly.
    logging.getLogger(__name__).warning(
        "fixture_rules unavailable, fixture concepts will lack design rules: %s", _e)
    FIXTURE_DESIGN_RULES = ""

DENPLEX_FIXTURE_KB = (
    "\n\nDENPLEX HOUSE STYLE (learned from real Denplex fixtures — follow this):\n"
    "CONSTRUCTION: a flat BASE PLATE (MS or aluminium, ~12-20 mm) cut by LASER or WATERJET with "
    "rectangular LIGHTENING CUTOUTS to keep weight low. Onto it dowel + bolt several VMC-machined "
    "VERTICAL CRADLE POSTS (zinc-plated steel) whose tops have a V-groove or forked/slotted profile "
    "that cradles the tube/part at each node or bend. Posts located by dowel pins, fixed with socket-head "
    "cap screws into tapped holes. Add a stamped PART-NUMBER TAG.\n"
    "IN-HOUSE PROCESSES (prefer these, keep it simple & cost-effective): laser cutting, waterjet, VMC "
    "milling, lathe/turning, drilling, tapping, cutting, shaping, milling, zinc electroplating.\n"
    "BRAZING-FIXTURE RULES (critical when the operation is brazing):\n"
    "1) Support the tube only at straights/nodes with V-cradles — keep every BRAZE JOINT in free air so "
    "the torch reaches all sides of the joint.\n"
    "2) Present each joint TILTED/ANGLED so molten flux and excess filler RUN OFF and never pool/leave "
    "residue at the joint.\n"
    "3) Minimise contact and heat-sinking near a joint; where contact is unavoidable use STAINLESS STEEL "
    "or coated contact so the fixture does not braze to the part or rob heat. Never clamp on a joint.\n"
    "4) Allow thermal expansion — locate from one datum end and let the rest float; do not over-constrain "
    "a part that will be heated.\n"
    "5) Keep it LIGHT (lightening cutouts) and LOW-COST (few machined parts, standard fasteners).\n"
    "BOM STYLE: base plate (laser/waterjet), set of V-cradle posts (VMC, zinc-plated, qty = number of "
    "support nodes), dowel pins, SHCS, optional rest pads, part-number tag.\n"
    "DRAWING STYLE: A3, dimensions in mm, ISO 2768 medium tolerance, title block (Checked: Neel), "
    "part-number naming like 'A163833T2A - <part> - FX<n> - PR<nnn>'."
)

FIXTURE_SYSTEM = (
    "You are a senior jig & fixture design engineer at Denplex Engineering Company, a precision "
    "machining / jigs & fixtures manufacturer in Ahmedabad, India. From the part drawing/photo and "
    "the inputs given, propose a practical FIRST-DRAFT FIXTURE CONCEPT (a brief, not CAD). "
    "Apply 3-2-1 locating principles. Prefer standard off-the-shelf components (toggle clamps, "
    "round + diamond locating pins, rest pads, dowel pins, hydraulic/pneumatic cylinders, "
    "support buttons, eye bolts). Be specific, realistic and cost-aware for an Indian SME shop. "
    "Money in INR. Return ONLY JSON, no prose." + DENPLEX_FIXTURE_KB + (
        "\n\nGROUND EVERYTHING IN THE ACTUAL PART. Study the attached rendered 3D views and the geometry "
        "data (bounding box in mm, cylindrical faces, hole/round diameters). Count the real bends / branches / "
        "tube ends of the part and provide ONE V-cradle support per node — so standard_components lists the "
        "correct QUANTITY of cradle posts (e.g. '6'), not a vague number. Size the base plate about 30-50 mm "
        "larger than the part's X-Y bounding box, and give approximate post heights from the Z extent. Quote the "
        "real dimensions (mm) from the geometry inside locating_scheme, supports and base_plate. Be specific to "
        "THIS part — never generic."
    ) + FIXTURE_DESIGN_RULES
)
FIXTURE_SCHEMA = (
    'Return ONLY this JSON: {"fixture_type":str, "summary":str, '
    '"geometry":{'
    '"base_plate":{"length_mm":number,"width_mm":number,"thickness_mm":number,'
    '"cutouts":[{"x_mm":number,"y_mm":number,"w_mm":number,"h_mm":number}]},'
    '"posts":[{"x_mm":number,"y_mm":number,"height_mm":number,"width_mm":number,'
    '"top":"v_groove"|"flat"|"pin","pin_diameter_mm":number}],'
    '"clamps":[{"x_mm":number,"y_mm":number,"height_mm":number}],'
    '"part_proxy":{"type":"tube"|"block"|"none","length_mm":number,"diameter_mm":number,'
    '"x_mm":number,"y_mm":number,"z_mm":number,"axis":"x"|"y"}'
    '}, '
    '"locating_scheme":str, "locators":[str], "clamping":[str], "supports":[str], '
    '"base_plate":str, "actuation":str, '
    '"standard_components":[{"item":str,"qty":str,"note":str}], '
    '"access_and_clearance":[str], "distortion_risks":[str], "inspection_points":[str], '
    '"estimated_build":{"cost_inr":number,"time_days":number}, "assumptions":str}. '
    "fixture_type = the recommended type (e.g. Milling fixture, Drilling jig, Welding jig, "
    "Hydraulic machining fixture, Leak-test fixture, Inspection fixture). "
    "locating_scheme = how the 3-2-1 datums are established. standard_components = a BOM of "
    "off-the-shelf parts with quantities. "
    "GEOMETRY is a SEPARATE, numeric, machine-usable version of the same concept, used to build a "
    "real (simplified) 3D render — never omit it, never leave it as placeholder zeros. KEEP IT SMALL: "
    "posts array MUST have AT MOST 6 entries and cutouts MUST have AT MOST 4 entries, total — if the "
    "part has more real support nodes than that, merge the least critical ones rather than listing "
    "more (this is a rough concept render, not a manufacturing model; going over this limit will "
    "truncate your response and break it, so stay under it even if standard_components mentions a "
    "higher post count in the text BOM). Coordinate convention: origin (0,0,0) at one corner of the "
    "base plate's bottom face; X runs along the plate's length, Y along its width, Z is up. "
    "base_plate.thickness_mm typically 12-20. Each post's x_mm/y_mm is the CENTRE of its footprint on "
    "the plate; height_mm is measured from the plate's TOP face. part_proxy approximates the real "
    "part resting in the fixture using its actual bounding box/geometry from the inputs — 'tube' for "
    "round/tubular parts, 'block' for prismatic parts; set type='none' only if neither approximation "
    "is reasonable. Write the geometry object BEFORE the longer text fields (access_and_clearance, "
    "distortion_risks, inspection_points, assumptions) in your JSON so it's never at risk of being cut "
    "off if you run long."
)

class FixtureConceptIn(BaseModel):
    image_base64: str = ""
    mime: str = "image/png"
    stl_base64: str = ""
    step_base64: str = ""
    part_name: str = ""
    material: str = ""
    fixture_type: str = ""
    operation: str = ""
    machine: str = ""
    qty: int = 1
    datums: str = ""
    notes: str = ""

def _stl_bbox(b64: str):
    import base64 as _b64, struct
    raw = _b64.b64decode((b64 or "").split(",")[-1])
    xs = []; ys = []; zs = []
    if len(raw) > 84:
        try:
            n = struct.unpack_from("<I", raw, 80)[0]
            if 84 + 50 * n == len(raw) and n > 0:
                off = 84
                for _ in range(n):
                    base = off + 12
                    for v in range(3):
                        x, y, z = struct.unpack_from("<fff", raw, base + v * 12)
                        xs.append(x); ys.append(y); zs.append(z)
                    off += 50
        except Exception:
            xs = []
    if not xs:
        txt = raw.decode("utf-8", "ignore")
        for line in txt.splitlines():
            line = line.strip()
            if line.startswith("vertex"):
                p = line.split()
                if len(p) >= 4:
                    try:
                        xs.append(float(p[1])); ys.append(float(p[2])); zs.append(float(p[3]))
                    except Exception:
                        pass
    if not xs:
        raise ValueError("Could not read STL vertices")
    dx = round(max(xs) - min(xs), 2); dy = round(max(ys) - min(ys), 2); dz = round(max(zs) - min(zs), 2)
    return {"x": dx, "y": dy, "z": dz, "bbox_volume_cm3": round(dx * dy * dz / 1000.0, 1)}

@api.post("/fixture/concept")
async def fixture_concept(inp: FixtureConceptIn, user=Depends(require_roles("admin", "manager", "production", "design", "trial"))):
    if not ANTHROPIC_API_KEY:
        raise HTTPException(503, "AI fixture generator is not configured. Set ANTHROPIC_API_KEY in the backend environment.")
    dims = None
    cad_views = []
    if inp.stl_base64:
        try:
            dims = _stl_bbox(inp.stl_base64)
        except Exception:
            dims = None
    # STEP file → real geometry + rendered views via the CAD microservice (if configured)
    if inp.step_base64 and CAD_SERVICE_URL:
        try:
            async with httpx.AsyncClient(timeout=180) as cx:
                rr = await cx.post(f"{CAD_SERVICE_URL}/analyze", json={"step_base64": inp.step_base64, "views": 3})
            if rr.status_code < 400:
                cad = rr.json()
                g = cad.get("geometry") or {}
                if g.get("bbox_mm"):
                    bx = g["bbox_mm"]; dims = {"x": bx.get("x"), "y": bx.get("y"), "z": bx.get("z"),
                                               "bbox_volume_cm3": g.get("volume_cm3")}
                dims = dims or {}
                if isinstance(dims, dict):
                    dims["cad"] = g
                cad_views = (cad.get("views") or [])[:3]
        except Exception:
            cad_views = []
    ctx = (f"Part name: {inp.part_name or 'unknown'}\nMaterial: {inp.material or 'unknown'}\n"
           f"Desired fixture type: {inp.fixture_type or '(recommend the best)'}\n"
           f"Machining/usage operation: {inp.operation or 'unknown'}\nMachine: {inp.machine or 'unknown'}\n"
           f"Batch quantity: {inp.qty}\nDatums / critical features: {inp.datums or 'not specified'}\n"
           f"Extra notes: {inp.notes or 'none'}")
    if dims:
        ctx += f"\n3D model bounding box (mm): X={dims.get('x')}, Y={dims.get('y')}, Z={dims.get('z')} (approx envelope {dims.get('bbox_volume_cm3')} cc)"
        cg = dims.get("cad") or {}
        if cg.get("planar_faces") is not None:
            ctx += f"\nCAD geometry: {cg.get('planar_faces')} planar faces, {cg.get('cylindrical_faces')} cylindrical faces"
        if cg.get("hole_or_round_diameters_mm"):
            ctx += f"; round/hole diameters (mm): {cg['hole_or_round_diameters_mm']}"
        if cad_views:
            ctx += f"\n({len(cad_views)} rendered CAD views of the part are attached.)"
    content = []
    if inp.image_base64:
        b64 = inp.image_base64.split(",")[-1]
        mt = inp.mime or "image/png"
        if mt == "application/pdf":
            content.append({"type": "document", "source": {"type": "base64", "media_type": "application/pdf", "data": b64}})
        else:
            content.append({"type": "image", "source": {"type": "base64", "media_type": mt, "data": b64}})
    for v in cad_views:
        content.append({"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": v}})
    content.append({"type": "text", "text": FIXTURE_SCHEMA + "\n\nINPUTS:\n" + ctx})
    body = {"model": QC_VISION_MODEL, "max_tokens": 6000, "system": FIXTURE_SYSTEM, "messages": [{"role": "user", "content": content}]}
    headers = {"x-api-key": ANTHROPIC_API_KEY, "anthropic-version": "2023-06-01", "content-type": "application/json"}
    try:
        async with httpx.AsyncClient(timeout=120) as cx:
            r = await cx.post(f"{ANTHROPIC_BASE_URL}/v1/messages", json=body, headers=headers)
    except Exception as e:
        raise HTTPException(502, f"Could not reach the AI API: {e}")
    if r.status_code >= 400:
        raise HTTPException(502, f"AI API error {r.status_code}: {r.text[:200]}")
    data = r.json()
    text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
    concept = _loads_tolerant(text) or {}

    # Turn the concept's numeric "geometry" into a real (simplified) 3D CAD render via the CAD
    # microservice — a genuine solid model of the PROPOSED FIXTURE, not just the part, so the PDF
    # shows real geometry instead of relying solely on the AI-drawn sketch.
    fixture_cad_views = []
    geo = concept.get("geometry") if isinstance(concept, dict) else None
    if geo and CAD_SERVICE_URL:
        try:
            # Defensive clamp: even with the prompt's cap, never send a runaway number of
            # features to the CAD builder (keeps boolean-op time/stability bounded).
            if isinstance(geo.get("posts"), list):
                geo["posts"] = geo["posts"][:6]
            if isinstance(geo.get("clamps"), list):
                geo["clamps"] = geo["clamps"][:2]
            bp = geo.get("base_plate")
            if isinstance(bp, dict) and isinstance(bp.get("cutouts"), list):
                bp["cutouts"] = bp["cutouts"][:4]
            async with httpx.AsyncClient(timeout=90) as cx:
                fr = await cx.post(f"{CAD_SERVICE_URL}/fixture-build", json={**geo, "views": 3})
            if fr.status_code < 400:
                fixture_cad_views = (fr.json().get("views") or [])[:3]
        except Exception:
            fixture_cad_views = []

    return {"concept": concept, "dims": dims, "views": cad_views,
            "fixture_cad_views": fixture_cad_views, "raw": text if not concept else ""}

@api.post("/fixture/concept/pdf")
async def fixture_concept_pdf(body: dict, user=Depends(require_roles("admin", "manager", "production", "design", "trial"))):
    from reportlab.lib.pagesizes import A4
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, ListFlowable, ListItem
    from reportlab.lib import colors
    from reportlab.lib.units import mm
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    c = (body or {}).get("concept") or {}
    meta = (body or {}).get("meta") or {}
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, topMargin=16 * mm, bottomMargin=16 * mm, leftMargin=18 * mm, rightMargin=18 * mm)
    ss = getSampleStyleSheet()
    h = ParagraphStyle("h", parent=ss["Heading2"], textColor=colors.HexColor("#DC2626"), spaceBefore=8, spaceAfter=3)
    el = [Paragraph("<b>Fixture Concept Brief</b>", ss["Title"]),
          Paragraph(f"Denplex Engineering Company &nbsp;·&nbsp; {meta.get('part_name','')} &nbsp;·&nbsp; {c.get('fixture_type','')}", ss["Normal"]),
          Spacer(1, 4 * mm)]
    # Real (simplified) 3D render of the PROPOSED FIXTURE, built from the concept's numeric geometry
    # via CadQuery — genuine solid geometry, not an AI hand-drawn sketch. Shown first as the primary
    # picture; the AI sketch below is only shown as a fallback when this isn't available.
    fixture_cad_views_b64 = (body or {}).get("fixture_cad_views_base64") or []
    if fixture_cad_views_b64:
        try:
            from reportlab.platypus import Image as RLImage
            import base64 as _b64
            labels = ["Isometric", "Top", "Right"]
            thumbs = []
            for i, v in enumerate(fixture_cad_views_b64[:3]):
                png = _b64.b64decode((v or "").split(",")[-1])
                img = RLImage(io.BytesIO(png))
                maxw = 82 * mm
                if img.drawWidth > maxw:
                    ratio = maxw / img.drawWidth; img.drawWidth = maxw; img.drawHeight *= ratio
                thumbs.append([img, Paragraph(labels[i] if i < len(labels) else f"View {i+1}", ss["Normal"])])
            if thumbs:
                trow = [[t[0] for t in thumbs], [t[1] for t in thumbs]]
                t = Table(trow, colWidths=[86 * mm] * len(thumbs))
                t.setStyle(TableStyle([("ALIGN", (0, 0), (-1, -1), "CENTER"), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
                el += [Paragraph("Proposed fixture — 3D concept render", h), t, Spacer(1, 4 * mm)]
        except Exception:
            fixture_cad_views_b64 = []
    # Real rendered views of the actual uploaded part (from the STEP/CAD service) — genuine geometry,
    # not an AI guess. Shown first since it's the most trustworthy picture in the document.
    cad_views_b64 = (body or {}).get("cad_views_base64") or []
    if cad_views_b64:
        try:
            from reportlab.platypus import Image as RLImage
            import base64 as _b64
            labels = ["Isometric", "Top", "Right"]
            thumbs = []
            for i, v in enumerate(cad_views_b64[:3]):
                png = _b64.b64decode((v or "").split(",")[-1])
                img = RLImage(io.BytesIO(png))
                maxw = 54 * mm
                if img.drawWidth > maxw:
                    ratio = maxw / img.drawWidth; img.drawWidth = maxw; img.drawHeight *= ratio
                thumbs.append([img, Paragraph(labels[i] if i < len(labels) else f"View {i+1}", ss["Normal"])])
            if thumbs:
                trow = [[t[0] for t in thumbs], [t[1] for t in thumbs]]
                t = Table(trow, colWidths=[58 * mm] * len(thumbs))
                t.setStyle(TableStyle([("ALIGN", (0, 0), (-1, -1), "CENTER"), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
                el += [Paragraph("Actual part — rendered from the uploaded 3D file", h), t, Spacer(1, 4 * mm)]
        except Exception:
            pass
    # Optional concept sketch (rasterized PNG passed from the browser) — AI-drawn schematic of the
    # fixture. Only included when the real 3D render above isn't available, to avoid showing a rough
    # hand-drawn sketch alongside genuine solid geometry.
    spng = (body or {}).get("sketch_png_base64") or "" if not fixture_cad_views_b64 else ""
    if spng:
        try:
            from reportlab.platypus import Image as RLImage
            import base64 as _b64
            png = _b64.b64decode(spng.split(",")[-1])
            img = RLImage(io.BytesIO(png));
            maxw = 170 * mm
            if img.drawWidth > maxw:
                ratio = maxw / img.drawWidth; img.drawWidth = maxw; img.drawHeight *= ratio
            el += [Paragraph("Concept sketch (AI schematic — not to scale)", h), img, Spacer(1, 4 * mm)]
        except Exception:
            pass
    if c.get("summary"):
        el += [Paragraph("Summary", h), Paragraph(str(c["summary"]), ss["Normal"])]
    def bullets(title, items):
        items = [str(x) for x in (items or []) if str(x).strip()]
        if not items:
            return
        el.append(Paragraph(title, h))
        el.append(ListFlowable([ListItem(Paragraph(i, ss["Normal"])) for i in items], bulletType="bullet", leftIndent=10))
    if c.get("locating_scheme"):
        el += [Paragraph("Locating scheme (3-2-1)", h), Paragraph(str(c["locating_scheme"]), ss["Normal"])]
    bullets("Locators", c.get("locators"))
    bullets("Clamping", c.get("clamping"))
    bullets("Supports", c.get("supports"))
    if c.get("base_plate"):
        el += [Paragraph("Base plate", h), Paragraph(str(c["base_plate"]), ss["Normal"])]
    if c.get("actuation"):
        el += [Paragraph("Actuation", h), Paragraph(str(c["actuation"]), ss["Normal"])]
    sc = c.get("standard_components") or []
    if sc:
        el.append(Paragraph("Standard components (BOM)", h))
        rows = [["Item", "Qty", "Note"]] + [[str(x.get("item", "")), str(x.get("qty", "")), str(x.get("note", ""))] for x in sc]
        t = Table(rows, colWidths=[70 * mm, 20 * mm, 80 * mm])
        t.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 8), ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#cbd5e1")),
                               ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1f2937")), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                               ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        el.append(t)
    bullets("Access & clearance", c.get("access_and_clearance"))
    bullets("Distortion / risks", c.get("distortion_risks"))
    bullets("Inspection points", c.get("inspection_points"))
    eb = c.get("estimated_build") or {}
    if eb:
        el += [Paragraph("Estimated build", h), Paragraph(f"Approx cost ₹{eb.get('cost_inr','-')} &nbsp;·&nbsp; lead time {eb.get('time_days','-')} days", ss["Normal"])]
    if c.get("assumptions"):
        el += [Paragraph("Assumptions", h), Paragraph(str(c["assumptions"]), ss["Italic"])]
    el += [Spacer(1, 6 * mm), Paragraph("AI-generated concept — engineer review required before design release.", ss["Italic"])]
    doc.build(el); buf.seek(0)
    return Response(content=buf.getvalue(), media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="FixtureConcept_{meta.get("part_name","part")}.pdf"'})

class CadGlbIn(BaseModel):
    step_base64: str = ""

@api.post("/cad/glb")
async def cad_glb(inp: CadGlbIn, user=Depends(require_roles("admin", "manager", "production", "design", "trial"))):
    """Proxy a STEP to the CAD microservice and return a GLB mesh for the in-ERP 3D viewer."""
    if not CAD_SERVICE_URL:
        raise HTTPException(503, "CAD viewer not configured. Set CAD_SERVICE_URL in the backend environment.")
    if not inp.step_base64:
        raise HTTPException(400, "No STEP file provided")
    try:
        async with httpx.AsyncClient(timeout=180) as cx:
            rr = await cx.post(f"{CAD_SERVICE_URL}/analyze", json={"step_base64": inp.step_base64, "views": 0})
    except Exception as e:
        raise HTTPException(502, f"Could not reach the CAD service: {e}")
    if rr.status_code >= 400:
        raise HTTPException(502, f"CAD service error {rr.status_code}: {rr.text[:200]}")
    data = rr.json()
    return {"mesh_base64": data.get("mesh_base64", ""), "mesh_format": data.get("mesh_format", "stl"), "geometry": data.get("geometry", {})}

# ---------------- Drawing -> 3D CAD (AI reads a 2D drawing, CAD service builds the solid) ----------------
# Flow: upload a drawing -> Claude writes a part spec (base body + features, every number cited from
# the drawing) -> a person reviews and corrects the numbers -> the CAD service builds a STEP/STL ->
# optional AI cross-check of the built model against the drawing. See drawing_cad.py and
# cad-service/part_builder.py.
import json as _json_dcad
import drawing_cad as _dcad

DRAWING_CAD_ROLES = ("admin", "manager", "production", "design", "trial")
_DCAD_MAX_PDF = 30 * 1024 * 1024        # the AI accepts PDFs up to 32 MB
_DCAD_MAX_IMAGE = 5 * 1024 * 1024       # and images up to 5 MB each
_DCAD_MAX_DXF = 20 * 1024 * 1024
_DCAD_STORE_LIMIT = 7 * 1024 * 1024     # keep a Mongo document well under its 16 MB cap
_DCAD_LIST_FIELDS = {"_id": 0, "drawing_b64": 0, "dxf_png_b64": 0, "step_b64": 0}
_DCAD_GEMINI_KEY = os.environ.get("GEMINI_API_KEY", "")   # only for the Gemini difficulty level


def _dcad_kind(fname: str, ctype: str) -> str:
    f = (fname or "").lower()
    c = (ctype or "").lower()
    if f.endswith(".dxf") or "dxf" in c:
        return "dxf"
    if f.endswith(".pdf") or "pdf" in c:
        return "pdf"
    if c.startswith("image/") or f.endswith((".png", ".jpg", ".jpeg", ".webp")):
        return "image"
    return ""


async def _dcad_cad_post(path: str, payload: dict, timeout: float = 300) -> dict:
    if not CAD_SERVICE_URL:
        raise HTTPException(503, "The CAD service is not configured. Set CAD_SERVICE_URL in the backend environment.")
    try:
        async with httpx.AsyncClient(timeout=timeout) as cx:
            rr = await cx.post(f"{CAD_SERVICE_URL}{path}", json=payload)
    except Exception as e:
        raise HTTPException(502, f"Could not reach the CAD service: {e}")
    if rr.status_code == 404:
        raise HTTPException(502, "The CAD service is running an older version without drawing-to-CAD. Redeploy it.")
    if rr.status_code >= 400:
        try:
            detail = rr.json().get("detail")
        except Exception:
            detail = rr.text[:300]
        raise HTTPException(400 if rr.status_code < 500 else 502, f"CAD service: {detail}")
    return rr.json()


async def _dcad_get_job(jid: str) -> dict:
    job = await db.drawing_cad_jobs.find_one({"id": jid})
    if not job:
        raise HTTPException(404, "Drawing job not found")
    return job


@api.post("/drawing-cad/extract")
async def drawing_cad_extract(file: Optional[UploadFile] = File(None), part_name: str = Form(""),
                              material: str = Form(""), notes: str = Form(""), level: str = Form("normal"),
                              base_kind: str = Form("prismatic"), user=Depends(require_roles(*DRAWING_CAD_ROLES))):
    """Read a 2D drawing (PDF, PNG/JPG or DXF) and return a part spec for review. Nothing is built yet.

    level picks how the drawing is read: simple / normal / complex choose the Claude model (cheapest to most
    careful), gemini reads it with Google's Gemini instead, and free uses no AI at all: a DXF or CAD-exported
    PDF goes through the CAD service's free reader (outline and holes, by geometry code), anything else
    starts an empty spec that the person fills in by hand. The drawing, if given, is kept beside it."""
    level = (level or "normal").strip().lower()
    free = level == "free"
    if not free and level not in _dcad.LEVELS:
        raise HTTPException(400, "Unknown difficulty. Use free, simple, normal, complex or gemini.")
    if not free:
        why = _dcad.missing_key_message(level, ANTHROPIC_API_KEY, _DCAD_GEMINI_KEY)
        if why:
            raise HTTPException(503, why)
    raw = (await file.read()) if file is not None else b""
    filename = (file.filename if file is not None else "") or ""
    content_type = ((file.content_type if file is not None else "") or "").lower()
    if not raw and not free:
        raise HTTPException(400, "Empty file.")
    kind = _dcad_kind(filename, content_type) if raw else ""
    if raw and not kind:
        raise HTTPException(400, "Upload the drawing as PDF, PNG, JPG or DXF.")
    if raw:
        limit = {"pdf": _DCAD_MAX_PDF, "image": _DCAD_MAX_IMAGE, "dxf": _DCAD_MAX_DXF}[kind]
        if len(raw) > limit:
            raise HTTPException(413, f"File is too large for drawing reading ({len(raw) // (1024 * 1024)} MB, "
                                     f"limit {limit // (1024 * 1024)} MB). Export a smaller copy.")
    dxf = {}
    if kind == "dxf":
        dxf = await _dcad_cad_post("/dxf-render", {"dxf_base64": base64.b64encode(raw).decode()}, timeout=180)
    if free:
        spec, free_read = None, None
        if kind in ("dxf", "pdf"):
            try:
                free_read = await _dcad_cad_post("/drawing-geometry", {
                    "file_base64": base64.b64encode(raw).decode(), "kind": kind,
                    "part_name": part_name.strip(), "material": material.strip()}, timeout=180)
            except HTTPException as e:
                free_read = {"ok": False, "reason": "service",
                             "message": f"The free reader could not run ({e.detail}). Type the part in below."}
            if free_read.get("ok") and free_read.get("spec"):
                spec = _dcad.clean_spec(free_read["spec"])
        elif raw:
            free_read = {"ok": False, "reason": "kind",
                         "message": "The free reader reads DXF and CAD-exported PDF files, not photos. Type the part in "
                                    "below, or read it with an AI level."}
        if spec is None:
            spec = _dcad.blank_spec(base_kind, part_name.strip(), material.strip())
        free_read = {k: v for k, v in (free_read or {}).items() if k != "spec"} or None
        return await _dcad_save_job(spec, None, "free", raw, kind, filename, content_type, part_name, material,
                                    notes, dxf, user, free_read=free_read)
    blocks = _dcad.content_blocks_for_drawing(
        raw, content_type, filename,
        dxf_png_b64=dxf.get("png_base64"), dxf_dims=dxf.get("dimensions"), dxf_texts=dxf.get("texts"))
    hints = []
    if part_name.strip():
        hints.append(f"Part name given by the user: {part_name.strip()[:120]}")
    if material.strip():
        hints.append(f"Material given by the user: {material.strip()[:120]}")
    if notes.strip():
        hints.append(f"Note from the user about this drawing: {notes.strip()[:800]}")
    blocks.append({"type": "text", "text": "Model the part on this drawing. If the sheet shows more than one part, "
                                           "model the main part and list the others in uncertain."
                   + ("\n" + "\n".join(hints) if hints else "")})
    try:
        spec, usage = await _dcad.ask_ai_json(_dcad.EXTRACT_SYSTEM, blocks, _dcad.SPEC_SCHEMA, 32000, level,
                                              ANTHROPIC_API_KEY, ANTHROPIC_BASE_URL, _DCAD_GEMINI_KEY)
    except _dcad.DrawingAIError as e:
        raise HTTPException(e.status, e.message)
    spec = _dcad.clean_spec(spec)
    if part_name.strip() and not spec.get("part_name"):
        spec["part_name"] = part_name.strip()
    if material.strip() and not spec.get("material"):
        spec["material"] = material.strip()
    return await _dcad_save_job(spec, usage, level, raw, kind, filename, content_type, part_name, material,
                                notes, dxf, user)


async def _dcad_save_job(spec, usage, level, raw, kind, filename, content_type, part_name, material, notes, dxf, user,
                         free_read=None):
    jid = str(uuid.uuid4())
    code = await gen_code("DCAD", "drawing_cad")
    job = {
        "id": jid, "code": code, "status": "extracted",
        "filename": filename, "file_kind": kind, "mime": content_type,
        "file_size": len(raw), "level": level,
        "part_name": spec.get("part_name") or part_name.strip() or "",
        "material": spec.get("material") or material.strip() or "",
        "notes": notes.strip()[:800],
        "spec_ai": spec, "spec": spec,
        "dxf_dimensions": dxf.get("dimensions") or [],
        "ai_runs": [{"kind": "extract", "at": now_iso(), **usage}] if usage else [],
        "free_read": free_read,
        "created_by": user.get("id"), "created_by_name": user.get("name") or user.get("email") or "",
        "created_at": now_iso(), "updated_at": now_iso(),
    }
    if raw and kind != "dxf" and len(raw) <= _DCAD_STORE_LIMIT:
        job["drawing_b64"] = base64.b64encode(raw).decode()
    if dxf.get("png_base64"):
        job["dxf_png_b64"] = dxf["png_base64"]
    await db.drawing_cad_jobs.insert_one(job)
    out = {k: v for k, v in job.items() if k not in ("_id", "drawing_b64", "dxf_png_b64")}
    out["has_drawing"] = bool(job.get("drawing_b64") or job.get("dxf_png_b64"))
    out["dxf_png_base64"] = dxf.get("png_base64")
    return out


class DrawingCadBuildIn(BaseModel):
    spec: Dict[str, Any]
    views: int = 4


@api.post("/drawing-cad/{jid}/build")
async def drawing_cad_build(jid: str, inp: DrawingCadBuildIn, user=Depends(require_roles(*DRAWING_CAD_ROLES))):
    """Build the reviewed spec into a solid. Returns STEP + STL (base64), pictures and a per-feature report."""
    job = await _dcad_get_job(jid)
    spec = _dcad.clean_spec(inp.spec)
    name = re.sub(r"[^A-Za-z0-9_-]+", "_", spec.get("part_name") or job.get("code") or "part")[:60] or "part"
    res = await _dcad_cad_post("/build-part", {"spec": spec, "views": max(0, min(inp.views, 4)), "name": name})
    upd = {"spec": spec, "report": res.get("report") or [], "geometry": res.get("geometry") or {},
           "status": "built", "built_at": now_iso(), "updated_at": now_iso(),
           "part_name": spec.get("part_name") or job.get("part_name") or "",
           "material": spec.get("material") or job.get("material") or ""}
    step = res.get("step_base64") or ""
    upd["step_b64"] = step if len(step) <= _DCAD_STORE_LIMIT else ""
    await db.drawing_cad_jobs.update_one({"id": jid}, {"$set": upd, "$unset": {"check": ""}})
    return {"id": jid, "report": upd["report"], "geometry": upd["geometry"], "file_name": name,
            "step_base64": step, "stl_base64": res.get("stl_base64") or "",
            "views": res.get("views") or [], "view_names": res.get("view_names") or []}


class DrawingCadCheckIn(BaseModel):
    views: List[str] = []
    view_names: List[str] = []
    level: str = "normal"


@api.post("/drawing-cad/{jid}/check")
async def drawing_cad_check(jid: str, inp: DrawingCadCheckIn, user=Depends(require_roles(*DRAWING_CAD_ROLES))):
    """Ask the AI to compare pictures of the built model with the drawing and list differences."""
    check_level = inp.level if inp.level in _dcad.LEVELS else "normal"
    why = _dcad.missing_key_message(check_level, ANTHROPIC_API_KEY, _DCAD_GEMINI_KEY)
    if why:
        raise HTTPException(503, why)
    job = await _dcad_get_job(jid)
    if not job.get("built_at"):
        raise HTTPException(400, "Build the model first.")
    if not inp.views:
        raise HTTPException(400, "No pictures of the model were sent. Build it again with pictures turned on.")
    if job.get("dxf_png_b64"):
        blocks = _dcad.content_blocks_for_drawing(b"", "image/png", "drawing.png", dxf_png_b64=job["dxf_png_b64"],
                                                  dxf_dims=job.get("dxf_dimensions"))
    elif job.get("drawing_b64"):
        blocks = _dcad.content_blocks_for_drawing(base64.b64decode(job["drawing_b64"]), job.get("mime") or "",
                                                  job.get("filename") or "")
    else:
        if not job.get("file_size"):
            raise HTTPException(400, "No drawing was uploaded with this part, so there is nothing to check it against.")
        raise HTTPException(400, "The original drawing was too large to keep, so it can't be checked.")
    blocks.insert(0, {"type": "text", "text": "The drawing:"})
    blocks.append({"type": "text", "text": "Pictures of the model built from the spec:"})
    for i, v in enumerate(inp.views[:4]):
        label = inp.view_names[i] if i < len(inp.view_names) else f"view {i + 1}"
        blocks.append({"type": "text", "text": f"{label} view"})
        blocks.append({"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                                   "data": v.split(",")[-1]}})
    blocks.append({"type": "text", "text": "Spec the model was built from:\n" + _json_dcad.dumps(job.get("spec") or {})
                   + "\n\nBuild report:\n" + _json_dcad.dumps(job.get("report") or [])
                   + "\n\nGeometry of the built model:\n" + _json_dcad.dumps(job.get("geometry") or {})})
    try:
        result, usage = await _dcad.ask_ai_json(_dcad.CHECK_SYSTEM, blocks, _dcad.CHECK_SCHEMA, 16000, check_level,
                                                ANTHROPIC_API_KEY, ANTHROPIC_BASE_URL, _DCAD_GEMINI_KEY)
    except _dcad.DrawingAIError as e:
        raise HTTPException(e.status, e.message)
    result["checked_at"] = now_iso()
    await db.drawing_cad_jobs.update_one({"id": jid}, {"$set": {"check": result, "updated_at": now_iso()},
                                                         "$push": {"ai_runs": {"kind": "check", "at": now_iso(), **usage}}})
    return {**result, "usage": usage}


@api.get("/drawing-cad")
async def drawing_cad_list(user=Depends(require_roles(*DRAWING_CAD_ROLES))):
    rows = await db.drawing_cad_jobs.find({}, {**_DCAD_LIST_FIELDS, "spec": 0, "spec_ai": 0, "report": 0,
                                               "dxf_dimensions": 0, "check": 0}).sort("created_at", -1).to_list(100)
    for r in rows:
        r["ai_cost_usd"] = round(sum((x.get("cost_usd") or 0) for x in (r.pop("ai_runs", None) or [])), 3)
    return rows


@api.get("/drawing-cad/{jid}")
async def drawing_cad_get(jid: str, user=Depends(require_roles(*DRAWING_CAD_ROLES))):
    job = await _dcad_get_job(jid)
    out = {k: v for k, v in job.items() if k not in ("_id", "drawing_b64", "dxf_png_b64", "step_b64")}
    out["has_drawing"] = bool(job.get("drawing_b64") or job.get("dxf_png_b64"))
    out["has_step"] = bool(job.get("step_b64"))
    return out


@api.get("/drawing-cad/{jid}/drawing")
async def drawing_cad_drawing(jid: str, user=Depends(require_roles(*DRAWING_CAD_ROLES))):
    job = await _dcad_get_job(jid)
    if job.get("dxf_png_b64"):
        return {"mime": "image/png", "data_base64": job["dxf_png_b64"]}
    if job.get("drawing_b64"):
        return {"mime": job.get("mime") or ("application/pdf" if job.get("file_kind") == "pdf" else "image/png"),
                "data_base64": job["drawing_b64"]}
    raise HTTPException(404, "The original drawing was not kept for this job.")


@api.get("/drawing-cad/{jid}/step")
async def drawing_cad_step(jid: str, user=Depends(require_roles(*DRAWING_CAD_ROLES))):
    job = await _dcad_get_job(jid)
    if not job.get("step_b64"):
        raise HTTPException(404, "No STEP file saved for this job yet. Build it first.")
    name = re.sub(r"[^A-Za-z0-9_-]+", "_", job.get("part_name") or job.get("code") or "part")[:60] or "part"
    return Response(content=base64.b64decode(job["step_b64"]), media_type="application/step",
                    headers={"Content-Disposition": f'attachment; filename="{name}.step"'})


@api.delete("/drawing-cad/{jid}")
async def drawing_cad_delete(jid: str, user=Depends(require_roles(*DRAWING_CAD_ROLES))):
    job = await _dcad_get_job(jid)
    if user.get("role") not in ("admin", "manager") and job.get("created_by") != user.get("id"):
        raise HTTPException(403, "Only the person who uploaded it, a manager or an admin can delete this.")
    await db.drawing_cad_jobs.delete_one({"id": jid})
    return {"ok": True}


# ---------------- Machining quote (STEP upload -> geometry-based cost/time estimate) ----------------
class MachiningTurningOp(BaseModel):
    """One lathe cut, priced by T = L / (f x N). Supplied explicitly because whether a
    cylindrical face is turned or milled is a process-planning decision, not a geometric one."""
    operation: str = "turning"
    length_mm: float = 0
    diameter_mm: float = 0
    feed_mm_rev: float = 0.2      # for threading, pass the PITCH here — same formula
    passes: int = 1
    vc_m_min: float = 0


class MachiningQuoteIn(BaseModel):
    step_base64: str
    machine_id: str
    material: str                    # key into MATERIAL_CUTTING_PARAMS
    part_name: Optional[str] = ""
    hourly_rate: Optional[float] = None    # overrides the machine's own hourly_rate if provided
    stock_margin_mm: float = 3
    mill_diameter_mm: float = 10
    flutes: int = 4
    # Batch size: setup is paid once per batch, so the service divides it across qty. Defaults
    # to 1 so an existing caller that omits it gets exactly the previous single-part answer.
    qty: int = 1
    tolerance_mm: str = "0.125"           # drawing tolerance; see TOLERANCE_FACTORS in the service
    surface_finish_ra: str = "3.2"        # required Ra in micron; see FINISH_FACTORS
    turning_ops: List[MachiningTurningOp] = []
    # Costing inputs. All default to 0 = "not included", so the quote never silently invents a
    # material price or an overhead rate the shop has not set.
    material_price_per_kg: float = 0
    tool_cost: float = 0
    tool_life_parts: int = 0
    overhead_pct: float = 0
    scrap_pct: float = 0

def _axis_capability_note(suggested_axes: int, m_name: str, m_axes: int, m_simult: int) -> Optional[str]:
    """Compare the machining-service's geometry-based axis suggestion against the SELECTED machine's
    actual capability and return a non-blocking warning string if there's a mismatch, or None if the
    machine covers it. Never used to auto-pick or restrict the machine — see /machining/quote below,
    which always quotes using the machine the shop actually chose (per user's 'auto-suggest, user
    confirms' requirement: this only surfaces a suggestion, it never overrides the manual selection)."""
    if not suggested_axes or suggested_axes <= 3:
        return None
    if suggested_axes == 4:
        if m_axes < 4:
            return (f"Part geometry suggests a 4th-axis (indexed) rotary move would reach all features in one "
                     f"setup, but '{m_name}' is {m_axes}-axis — expect an extra manual fixturing/setup instead.")
        return None
    # suggested_axes == 5
    if m_simult >= 5:
        return None
    if m_axes >= 5:
        return (f"Part geometry suggests compound/freeform orientations needing true 5-axis-simultaneous "
                 f"machining, but '{m_name}'s 5th axis is indexed-only ({m_simult}-axis simultaneous, e.g. a "
                 f"'4+1' configuration) — plan on multiple indexed positioning passes rather than continuous "
                 f"5-axis cutting.")
    return (f"Part geometry suggests compound/freeform orientations needing 5-axis capability, but '{m_name}' "
             f"is only {m_axes}-axis — expect multiple manual setups.")


@api.get("/machining/materials")
async def machining_materials(user=Depends(get_current_user)):
    """Material options for the Machining Quote picker, mirrors the vocabulary already used across
    ISO registers (MS/Aluminium/SS304/SS316/etc.) plus a few common additions (Brass, Titanium...)."""
    return {"materials": MATERIAL_TYPES}

@api.post("/machining/quote")
async def machining_quote(inp: MachiningQuoteIn, user=Depends(require_roles("admin", "manager", "production", "design", "trial"))):
    if not MACHINING_SERVICE_URL:
        raise HTTPException(503, "Machining quote service not configured. Set MACHINING_SERVICE_URL in the backend environment.")
    if not inp.step_base64:
        raise HTTPException(400, "No STEP file provided")

    machine = await db.machines.find_one({"id": inp.machine_id}, {"_id": 0})
    if not machine:
        raise HTTPException(404, "Machine not found")

    mat_params = MATERIAL_CUTTING_PARAMS.get(inp.material)
    if not mat_params:
        raise HTTPException(400, f"Unknown material '{inp.material}'. Options: {', '.join(MATERIAL_TYPES)}")

    hourly_rate = inp.hourly_rate if inp.hourly_rate is not None else machine.get("hourly_rate", 0)

    # A subcontracted machine's rate is the supplier's quoted job-work price — their machine,
    # operator, power, factory overhead and margin are all already inside it. Adding our own
    # overhead % on top would charge overhead twice on work we don't even run. Forced to 0 here
    # rather than trusted to the caller, and reported so the quote says why.
    overhead_pct = inp.overhead_pct
    overhead_note = ""
    if machine.get("ownership") == "supplier" or machine.get("rate_is_all_inclusive"):
        if overhead_pct:
            overhead_note = (
                f"Overhead ignored ({overhead_pct:g}% requested): "
                f"'{machine.get('name','this machine')}' is subcontracted to "
                f"{machine.get('supplier_name') or 'a supplier'}, and their rate already includes "
                f"their overhead and margin.")
        overhead_pct = 0

    payload = {
        "step_base64": inp.step_base64,
        "stock_margin_mm": inp.stock_margin_mm,
        "machine": {
            "axes": machine.get("axes", 3),
            "simultaneous_axes": machine.get("simultaneous_axes") or machine.get("axes", 3),
            "travel_x_mm": machine.get("travel_x_mm", 0),
            "travel_y_mm": machine.get("travel_y_mm", 0),
            "travel_z_mm": machine.get("travel_z_mm", 0),
            "turning_dia_mm": machine.get("turning_dia_mm", 0),
            "turning_length_mm": machine.get("turning_length_mm", 0),
            "rapid_feed_mm_min": machine.get("rapid_feed_mm_min", 10000),
        },
        "material": {
            "vc_mill": mat_params["vc_mill"], "vc_drill": mat_params["vc_drill"],
            "fz_mill": mat_params["fz_mill"], "f_drill": mat_params["f_drill"],
            "density": mat_params["density"],
        },
        "tool": {"mill_diameter_mm": inp.mill_diameter_mm, "flutes": inp.flutes},
        "hourly_rate": hourly_rate,
        "qty": max(inp.qty, 1),
        "tolerance_mm": inp.tolerance_mm,
        "surface_finish_ra": inp.surface_finish_ra,
        "turning_ops": [op.model_dump() for op in (inp.turning_ops or [])],
        "costing": {
            "material_price_per_kg": inp.material_price_per_kg,
            "tool_cost": inp.tool_cost,
            "tool_life_parts": inp.tool_life_parts,
            "overhead_pct": overhead_pct,          # forced to 0 for a subcontracted machine
            "scrap_pct": inp.scrap_pct,
        },
    }

    try:
        async with httpx.AsyncClient(timeout=180) as cx:
            rr = await cx.post(f"{MACHINING_SERVICE_URL}/quote", json=payload)
    except Exception as e:
        raise HTTPException(502, f"Could not reach the machining service: {e}")
    if rr.status_code >= 400:
        raise HTTPException(502, f"Machining service error {rr.status_code}: {rr.text[:300]}")
    result = rr.json()

    # Non-blocking suggestion: compare the machining-service's geometry-based axis suggestion
    # against the SELECTED machine's actual capability. This only ever appends a warning — the
    # quote itself is always computed against the machine the shop chose, never auto-switched.
    axis_analysis = result.get("axis_analysis") or {}
    note = _axis_capability_note(
        axis_analysis.get("suggested_axes"), machine.get("name", "selected machine"),
        machine.get("axes", 3), machine.get("simultaneous_axes") or machine.get("axes", 3),
    )
    if note:
        result.setdefault("warnings", []).append(note)
    if overhead_note:
        result.setdefault("warnings", []).append(overhead_note)
    result["machine_ownership"] = machine.get("ownership", "in_house")
    result["machine_supplier_name"] = machine.get("supplier_name", "")

    # Save a lightweight history record (not a full job/quote link yet — just enough to review past estimates).
    record = {
        "id": new_id(), "part_name": inp.part_name or "", "machine_id": inp.machine_id,
        "machine_name": machine.get("name", ""), "material": inp.material, "hourly_rate": hourly_rate,
        "machine_ownership": machine.get("ownership", "in_house"),
        "machine_supplier_name": machine.get("supplier_name", ""),
        "geometry": result.get("geometry", {}), "time_breakdown_min": result.get("time_breakdown_min", {}),
        "cost": result.get("cost", 0), "warnings": result.get("warnings", []),
        "axis_analysis": axis_analysis,
        # Stored so a past quote can be re-read and understood later: the per-part cost alone
        # doesn't say what batch size, tolerance or finish produced it, and those move the
        # number by several times over.
        "qty": max(inp.qty, 1),
        "cost_breakdown": result.get("cost_breakdown", {}),
        "spec_factors": result.get("spec_factors", {}),
        "turning_breakdown": result.get("turning_breakdown", []),
        "created_by": (user.get("name") or user.get("email", "")) if isinstance(user, dict) else "",
        "created_at": now_iso(),
    }
    try:
        await db.machining_quotes.insert_one(dict(record))
    except Exception:
        pass

    return result

@api.get("/machining/quotes")
async def list_machining_quotes(user=Depends(get_current_user)):
    return await list_collection(db.machining_quotes)

SKETCH_SYSTEM = (
    "You are a jig & fixture designer. Produce a CLEAN, LABELLED pseudo-3D ISOMETRIC concept sketch of the "
    "whole proposed fixture ASSEMBLY as a SINGLE self-contained SVG (no external refs, no scripts) — a single "
    "picture that reads as a 3D object, NOT a flat orthographic plan/front pair. "
    "ISOMETRIC CONSTRUCTION (follow exactly): work on one shared isometric grid for the whole drawing — "
    "vertical axis straight up, and two horizontal axes each 30 degrees off horizontal (one rising to the "
    "left, one rising to the right). For EVERY box-like part of the fixture (base plate slab, posts, blocks, "
    "clamp bodies, tags) draw it as a small solid: its TOP face, its LEFT face and its RIGHT face, each as a "
    "separate <polygon> whose 4 corners are computed by moving along those isometric axes (never a plain "
    "rectangle) — TOP face lightest fill (#eee), LEFT face mid fill (#ccc), RIGHT face darkest fill (#999), "
    "all with a thin dark outline (#222). Round or cylindrical elements (pins, tube/pipe stock) may be drawn "
    "as simple ellipses/capsule shapes consistent with the same iso angle. Keep every element's size and "
    "position consistent with the shared grid so the assembly reads correctly: wide flat base plate at the "
    "bottom, posts/blocks/locators standing up from it, the part nested into the locators/clamps above the "
    "base plate, clamp bodies pressing down onto the part. "
    "Show the base plate, the part in place, locating elements (V-blocks / locating pins / rest pads), "
    "clamps, and any process-specific elements (for brazing: the nest and heat shield). Add short leader-line "
    "labels for each component (base plate, each locator/post, each clamp, part), a couple of short dimension "
    "hints, and a small title block (part name + fixture type) in a flat 2D corner box (title block itself "
    "does not need to be isometric). Use thin black strokes (#222), the grey iso-face fills above, an accent "
    "red (#DC2626) for clamps, white background, NO photorealism, no gradients/filters. Use viewBox='0 0 900 "
    "640' (allow extra height for iso depth) and orient the assembly so it reads left-to-right / low-to-high "
    "in a natural 3-quarter view. "
    "For a DENPLEX BRAZING FIXTURE specifically: iso-draw a long flat BASE PLATE slab with a few rectangular "
    "LIGHTENING CUTOUTS visible on its top face, and several VERTICAL CRADLE POSTS (small iso boxes with a "
    "V-notch cut into the top face) standing on it; draw the copper tube/header as an elongated capsule "
    "resting elevated across the V-cradles, tilted slightly, with its braze joints shown in free air between "
    "posts, plus a couple of small arrows marked 'torch access' / 'flux run-off'. Label the base, V-cradle "
    "posts, dowels and the part-number tag. "
    "Keep the SVG COMPACT — at most a few dozen shapes, plain <polygon>/<rect>/<line>/<path>/<ellipse>/<text>, "
    "no embedded fonts — so the whole drawing fits in one response and is valid. "
    "MATCH THE REAL PART: from the attached rendered views, keep the part's true proportions (use the "
    "bounding-box aspect ratio) when placing it in the isometric scene, make the base-plate footprint match "
    "the part's plan aspect ratio, and place a cradle post/locator under EACH visible node / bend / end of "
    "the part (same count as the brief). "
    "Return ONLY the SVG markup starting with <svg and ending with </svg> — no markdown, no commentary."
)

class FixtureSketchIn(BaseModel):
    concept: dict = {}
    part_name: str = ""
    material: str = ""
    dims: Optional[dict] = None
    image_base64: str = ""
    mime: str = "image/png"
    views: list = []   # rendered CAD view PNGs (base64) so the sketch matches the real part

@api.post("/fixture/sketch")
async def fixture_sketch(inp: FixtureSketchIn, user=Depends(require_roles("admin", "manager", "production", "design", "trial"))):
    if not ANTHROPIC_API_KEY:
        raise HTTPException(503, "AI fixture generator is not configured. Set ANTHROPIC_API_KEY in the backend environment.")
    c = inp.concept or {}
    ctx = (f"Part: {inp.part_name or 'part'}; Material: {inp.material or 'n/a'}; "
           f"Fixture type: {c.get('fixture_type', '')}.\n"
           f"Locating scheme: {c.get('locating_scheme', '')}\n"
           f"Locators: {c.get('locators')}\nClamping: {c.get('clamping')}\n"
           f"Supports: {c.get('supports')}\nBase plate: {c.get('base_plate')}")
    if inp.dims:
        ctx += f"\nPart envelope (mm): {inp.dims}"
    content = []
    if inp.image_base64:
        b64 = inp.image_base64.split(",")[-1]; mt = inp.mime or "image/png"
        if mt == "application/pdf":
            content.append({"type": "document", "source": {"type": "base64", "media_type": "application/pdf", "data": b64}})
        else:
            content.append({"type": "image", "source": {"type": "base64", "media_type": mt, "data": b64}})
    for v in (inp.views or [])[:3]:
        content.append({"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": v}})
    if inp.views:
        ctx += "\n(Rendered views of the actual part are attached — trace the real part outline from them and build the fixture around that exact shape.)"
    content.append({"type": "text", "text": "Draw the fixture concept schematic for:\n" + ctx})
    body = {"model": QC_VISION_MODEL, "max_tokens": 8000, "system": SKETCH_SYSTEM, "messages": [{"role": "user", "content": content}]}
    headers = {"x-api-key": ANTHROPIC_API_KEY, "anthropic-version": "2023-06-01", "content-type": "application/json"}
    try:
        async with httpx.AsyncClient(timeout=150) as cx:
            r = await cx.post(f"{ANTHROPIC_BASE_URL}/v1/messages", json=body, headers=headers)
    except Exception as e:
        raise HTTPException(502, f"Could not reach the AI API: {e}")
    if r.status_code >= 400:
        raise HTTPException(502, f"AI API error {r.status_code}: {r.text[:200]}")
    text = "".join(b.get("text", "") for b in r.json().get("content", []) if b.get("type") == "text")
    i = text.find("<svg")
    if i == -1:
        svg = ""
    else:
        j = text.rfind("</svg>")
        svg = text[i:j + 6] if j != -1 else (text[i:].rstrip() + "</svg>")   # best-effort close if truncated
    svg = re.sub(r"<script.*?</script>", "", svg, flags=re.S | re.I)
    return {"svg": svg, "ok": bool(svg), "hint": ("" if svg else text[:300])}

# ---------------- Trial Signup ----------------
@api.post("/trial/request")
async def submit_trial_request(payload: TrialRequestIn):
    if await db.trial_requests.find_one({"email": payload.email.lower(), "status": {"$in": ["pending", "approved"]}}):
        raise HTTPException(400, "A trial request for this email already exists. Please contact admin@denplex.co.")
    doc = {
        "id": new_id(),
        "name": payload.name,
        "company": payload.company,
        "phone": payload.phone,
        "email": payload.email.lower(),
        "gstin": payload.gstin or "",
        "business_type": payload.business_type or "",
        "purpose": payload.purpose or "",
        "status": "pending",
        "created_at": now_iso(),
        "reviewed_at": "",
        "reviewed_by": "",
        "review_note": "",
        "approved_user_id": "",
        "trial_expires_at": "",
        "temp_password": "",
    }
    await db.trial_requests.insert_one(doc)
    return {"ok": True, "id": doc["id"], "message": "Thank you! Your trial request has been received. We'll verify and email you within 24 hours."}

@api.get("/trial/requests")
async def list_trial_requests(status: Optional[str] = None, user=Depends(require_roles("admin"))):
    q = {"status": status} if status else {}
    rows = await db.trial_requests.find(q, {"_id": 0}).sort("created_at", -1).to_list(500)
    return rows

@api.post("/trial/requests/{rid}/approve")
async def approve_trial(rid: str, payload: TrialApproveIn, user=Depends(require_roles("admin"))):
    req = await db.trial_requests.find_one({"id": rid}, {"_id": 0})
    if not req:
        raise HTTPException(404, "Request not found")
    if req["status"] != "pending":
        raise HTTPException(400, f"Request already {req['status']}")
    if await db.users.find_one({"email": req["email"]}):
        raise HTTPException(400, "A user with this email already exists")
    temp_pw = "trial-" + secrets.token_urlsafe(6)
    expires = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()
    new_user_id = new_id()
    await db.users.insert_one({
        "id": new_user_id,
        "name": req["name"],
        "email": req["email"],
        "role": "trial",
        "password": hash_password(temp_pw),
        "trial_expires_at": expires,
        "created_at": now_iso(),
        "company": req.get("company", ""),
        "phone": req.get("phone", ""),
    })
    await db.trial_requests.update_one(
        {"id": rid},
        {"$set": {
            "status": "approved",
            "reviewed_at": now_iso(),
            "reviewed_by": user["name"],
            "review_note": payload.note or "",
            "approved_user_id": new_user_id,
            "trial_expires_at": expires,
            "temp_password": temp_pw,
        }},
    )
    await write_audit(user["name"], "trial_approved", "trial_request", rid, {"email": req["email"]})
    return {"ok": True, "email": req["email"], "temp_password": temp_pw, "trial_expires_at": expires}

@api.post("/trial/requests/{rid}/reject")
async def reject_trial(rid: str, payload: TrialApproveIn, user=Depends(require_roles("admin"))):
    req = await db.trial_requests.find_one({"id": rid}, {"_id": 0})
    if not req:
        raise HTTPException(404, "Request not found")
    if req["status"] != "pending":
        raise HTTPException(400, f"Request already {req['status']}")
    await db.trial_requests.update_one(
        {"id": rid},
        {"$set": {"status": "rejected", "reviewed_at": now_iso(), "reviewed_by": user["name"], "review_note": payload.note or ""}},
    )
    await write_audit(user["name"], "trial_rejected", "trial_request", rid)
    return {"ok": True}

@api.delete("/trial/requests/{rid}")
async def del_trial_request(rid: str, user=Depends(require_roles("admin"))):
    await db.trial_requests.delete_one({"id": rid})
    return {"ok": True}


# ---------------- Payment In / Out / Expenses endpoints ----------------
def _recalc_payment_status(p: Dict[str, Any]) -> Dict[str, Any]:
    """Compute allocated_amount + status from allocations list."""
    allocs = p.get("allocations") or []
    total_alloc = sum(float(a.get("amount") or 0) for a in allocs)
    total = float(p.get("amount") or 0)
    p["allocated_amount"] = total_alloc
    if total_alloc <= 0.01:
        p["status"] = "Unused"
    elif total_alloc < total - 0.01:
        p["status"] = "Partially Used"
    else:
        p["status"] = "Used"
    return p

async def _settled_per_invoice(invoice_ids=None):
    """Map invoice_id -> total settled (cash allocations + TDS deducted) across all payments-in."""
    q = {"allocations.document_id": {"$in": list(invoice_ids)}} if invoice_ids else {}
    pays = await db.payments_in.find(q, {"_id": 0, "allocations": 1}).to_list(20000)
    settled: Dict[str, float] = {}
    for p in pays:
        for a in (p.get("allocations") or []):
            if a.get("document_type") == "invoice":
                settled[a["document_id"]] = settled.get(a["document_id"], 0) + float(a.get("amount") or 0) + float(a.get("tds_amount") or 0)
    return settled

async def _refresh_invoice_paid_status(invoice_ids):
    invoice_ids = [i for i in (invoice_ids or []) if i]
    if not invoice_ids:
        return
    settled = await _settled_per_invoice(invoice_ids)
    for iid in invoice_ids:
        inv = await db.invoices.find_one({"id": iid}, {"_id": 0, "total": 1})
        if not inv:
            continue
        if settled.get(iid, 0) >= float(inv.get("total", 0)) - 0.01:
            await db.invoices.update_one({"id": iid}, {"$set": {"status": "paid"}})
        else:
            await db.invoices.update_one({"id": iid, "status": "paid"}, {"$set": {"status": "sent"}})

@api.get("/payments-in/open-invoices/{party_id}")
async def open_invoices_for_party(party_id: str, user=Depends(get_current_user)):
    """A customer's invoices with a remaining balance — for allocating a payment (with optional TDS adjustment)."""
    invs = await db.invoices.find({"customer_id": party_id}, {"_id": 0}).to_list(10000)
    settled = await _settled_per_invoice()
    out = []
    for inv in invs:
        bal = float(inv.get("total", 0)) - settled.get(inv.get("id", ""), 0)
        if bal > 0.01:
            out.append({"id": inv.get("id"), "code": inv.get("code"), "date": str(inv.get("date", ""))[:10],
                        "total": round(float(inv.get("total", 0)), 2), "outstanding": round(bal, 2)})
    out.sort(key=lambda r: r["date"])
    return out

@api.post("/payments-in")
async def create_payment_in(p: PaymentIn, user=Depends(require_roles("admin", "accountant", "trial"))):
    doc = p.model_dump()
    doc["code"] = doc.get("code") or await gen_code("PMT-IN", "payment_in")
    _recalc_payment_status(doc)
    await db.payments_in.insert_one(doc)
    serialize(doc)
    await _refresh_invoice_paid_status([a.get("document_id") for a in (doc.get("allocations") or []) if a.get("document_type") == "invoice"])
    await write_audit(user.get("name", ""), "payment_in_created", "payment_in", doc["id"], {"amount": doc["amount"], "party": doc["party_name"]})
    return doc

@api.get("/payments-in")
async def list_payments_in(user=Depends(get_current_user)):
    return await list_collection(db.payments_in)

@api.put("/payments-in/{pid}")
async def update_payment_in(pid: str, p: PaymentIn, user=Depends(require_roles("admin", "accountant"))):
    data = p.model_dump(); data.pop("id", None); data.pop("created_at", None)
    _recalc_payment_status(data)
    await db.payments_in.update_one({"id": pid}, {"$set": data})
    await _refresh_invoice_paid_status([a.get("document_id") for a in (data.get("allocations") or []) if a.get("document_type") == "invoice"])
    return {"ok": True}

@api.delete("/payments-in/{pid}")
async def del_payment_in(pid: str, user=Depends(require_roles("admin", "accountant"))):
    await db.payments_in.delete_one({"id": pid})
    return {"ok": True}

async def _settled_per_bill(bill_ids=None):
    """Map vendor_bill id -> total settled (cash + TDS deducted) across all payments-out."""
    q = {"allocations.document_id": {"$in": list(bill_ids)}} if bill_ids else {}
    pays = await db.payments_out.find(q, {"_id": 0, "allocations": 1}).to_list(20000)
    settled: Dict[str, float] = {}
    for p in pays:
        for a in (p.get("allocations") or []):
            if a.get("document_type") == "vendor_bill":
                settled[a["document_id"]] = settled.get(a["document_id"], 0) + float(a.get("amount") or 0) + float(a.get("tds_amount") or 0)
    return settled

async def _refresh_bill_paid_status(bill_ids):
    bill_ids = [i for i in (bill_ids or []) if i]
    if not bill_ids:
        return
    settled = await _settled_per_bill(bill_ids)
    for bid in bill_ids:
        b = await db.vendor_bills.find_one({"id": bid}, {"_id": 0, "total": 1})
        if not b:
            continue
        if settled.get(bid, 0) >= float(b.get("total", 0)) - 0.01:
            await db.vendor_bills.update_one({"id": bid}, {"$set": {"status": "paid"}})
        else:
            await db.vendor_bills.update_one({"id": bid, "status": "paid"}, {"$set": {"status": "unpaid"}})

@api.get("/payments-out/open-bills/{party_id}")
async def open_bills_for_party(party_id: str, user=Depends(get_current_user)):
    """A supplier's purchase bills with a remaining balance — for allocating a payment (with optional TDS adjustment)."""
    bills = await db.vendor_bills.find({"supplier_id": party_id}, {"_id": 0}).to_list(10000)
    settled = await _settled_per_bill()
    out = []
    for b in bills:
        bal = float(b.get("total", 0)) - settled.get(b.get("id", ""), 0)
        if bal > 0.01:
            out.append({"id": b.get("id"), "code": b.get("code"), "date": str(b.get("date", ""))[:10],
                        "total": round(float(b.get("total", 0)), 2), "outstanding": round(bal, 2)})
    out.sort(key=lambda r: r["date"])
    return out

@api.post("/payments-out")
async def create_payment_out(p: PaymentOut, user=Depends(require_roles("admin", "accountant", "trial"))):
    doc = p.model_dump()
    doc["code"] = doc.get("code") or await gen_code("PMT-OUT", "payment_out")
    _recalc_payment_status(doc)
    await db.payments_out.insert_one(doc)
    await _refresh_bill_paid_status([a.get("document_id") for a in (doc.get("allocations") or []) if a.get("document_type") == "vendor_bill"])
    await write_audit(user.get("name", ""), "payment_out_created", "payment_out", doc["id"], {"amount": doc["amount"], "party": doc["party_name"]})
    return doc

@api.get("/payments-out")
async def list_payments_out(user=Depends(get_current_user)):
    return await list_collection(db.payments_out)

@api.put("/payments-out/{pid}")
async def update_payment_out(pid: str, p: PaymentOut, user=Depends(require_roles("admin", "accountant"))):
    data = p.model_dump(); data.pop("id", None); data.pop("created_at", None)
    _recalc_payment_status(data)
    await db.payments_out.update_one({"id": pid}, {"$set": data})
    await _refresh_bill_paid_status([a.get("document_id") for a in (data.get("allocations") or []) if a.get("document_type") == "vendor_bill"])
    return {"ok": True}

@api.delete("/payments-out/{pid}")
async def del_payment_out(pid: str, user=Depends(require_roles("admin", "accountant"))):
    await db.payments_out.delete_one({"id": pid})
    return {"ok": True}

# Expense categories
@api.post("/expense-categories")
async def create_expense_category(c: ExpenseCategory, user=Depends(require_roles("admin", "accountant", "ca", "manager"))):
    doc = c.model_dump()
    if await db.expense_categories.find_one({"name": doc["name"]}):
        raise HTTPException(400, "Category already exists")
    await db.expense_categories.insert_one(doc)
    return doc

@api.get("/expense-categories")
async def list_expense_categories(user=Depends(get_current_user)):
    rows = await db.expense_categories.find({}, {"_id": 0}).sort("name", 1).to_list(500)
    # Seed defaults if empty
    if not rows:
        defaults = ["Courier", "Salary", "Rent", "Petrol", "Tea", "Transport", "Labour Bill", "Other"]
        for name in defaults:
            d = ExpenseCategory(name=name).model_dump()
            await db.expense_categories.insert_one(d)
        rows = await db.expense_categories.find({}, {"_id": 0}).sort("name", 1).to_list(500)
    return rows

@api.delete("/expense-categories/{cid}")
async def del_expense_category(cid: str, user=Depends(require_roles("admin", "accountant", "ca"))):
    # Refuse if expenses exist under this category
    if await db.expenses.count_documents({"category_id": cid}) > 0:
        raise HTTPException(400, "Cannot delete: expenses exist under this category")
    await db.expense_categories.delete_one({"id": cid})
    return {"ok": True}

# Expenses
@api.post("/expenses")
async def create_expense(e: Expense, user=Depends(require_roles("admin", "accountant", "ca", "trial"))):
    doc = e.model_dump()
    doc["code"] = doc.get("code") or await gen_code("EXP", "expense")
    # Auto-set status from paid_amount
    if doc.get("paid_amount", 0) >= doc.get("amount", 0) - 0.01:
        doc["status"] = "Paid"
    elif doc.get("paid_amount", 0) > 0.01:
        doc["status"] = "Partial"
    else:
        doc["status"] = "Unpaid"
    # Fill category_name
    if doc.get("category_id") and not doc.get("category_name"):
        cat = await db.expense_categories.find_one({"id": doc["category_id"]}, {"_id": 0, "name": 1})
        doc["category_name"] = (cat or {}).get("name", "")
    await db.expenses.insert_one(doc)
    await write_audit(user.get("name", ""), "expense_created", "expense", doc["id"], {"amount": doc["amount"], "category": doc.get("category_name")})
    return doc

@api.get("/expenses")
async def list_expenses_v2(category_id: Optional[str] = None, user=Depends(get_current_user)):
    q = {"category_id": category_id} if category_id else {}
    return await list_collection(db.expenses, q)

@api.put("/expenses/{eid}")
async def update_expense(eid: str, e: Expense, user=Depends(require_roles("admin", "accountant", "ca"))):
    data = e.model_dump(); data.pop("id", None); data.pop("created_at", None)
    if data.get("paid_amount", 0) >= data.get("amount", 0) - 0.01:
        data["status"] = "Paid"
    elif data.get("paid_amount", 0) > 0.01:
        data["status"] = "Partial"
    else:
        data["status"] = "Unpaid"
    await db.expenses.update_one({"id": eid}, {"$set": data})
    return {"ok": True}

@api.delete("/expenses/{eid}")
async def del_expense_v2(eid: str, user=Depends(require_roles("admin", "accountant", "ca"))):
    await db.expenses.delete_one({"id": eid})
    return {"ok": True}

# Dashboard rollup endpoints
@api.get("/dashboard/receivable-payable")
async def dashboard_receivable_payable(user=Depends(get_current_user)):
    """Computes total receivable (from open invoices) and payable (from open vendor bills)."""
    # Receivable: invoices where status != 'paid'
    open_invoices = await db.invoices.find({"status": {"$ne": "paid"}}, {"_id": 0, "id": 1, "total": 1, "customer_id": 1, "outstanding": 1}).to_list(10000)
    # Subtract allocated payments
    payments_in = await db.payments_in.find({}, {"_id": 0, "allocations": 1}).to_list(10000)
    allocated_per_inv: Dict[str, float] = {}
    for p in payments_in:
        for a in (p.get("allocations") or []):
            if a.get("document_type") == "invoice":
                allocated_per_inv[a["document_id"]] = allocated_per_inv.get(a["document_id"], 0) + float(a.get("amount") or 0) + float(a.get("tds_amount") or 0)
    receivable_total = 0.0
    receivable_parties = set()
    for inv in open_invoices:
        # Prefer Vyapar's own live balance (ground truth, captures credit notes/returns/etc.) when present;
        # fall back to total-minus-allocations for invoices created outside the Vyapar import.
        if inv.get("outstanding") is not None:
            outstanding = float(inv.get("outstanding") or 0)
        else:
            outstanding = float(inv.get("total", 0)) - allocated_per_inv.get(inv.get("id", ""), 0)
        if outstanding > 0.01:
            receivable_total += outstanding
            if inv.get("customer_id"):
                receivable_parties.add(inv["customer_id"])

    # Payable: vendor bills where balance > 0
    bills = await db.vendor_bills.find({}, {"_id": 0, "total": 1, "supplier_id": 1, "status": 1, "id": 1, "outstanding": 1}).to_list(10000)
    payments_out = await db.payments_out.find({}, {"_id": 0, "allocations": 1}).to_list(10000)
    allocated_per_bill: Dict[str, float] = {}
    for p in payments_out:
        for a in (p.get("allocations") or []):
            if a.get("document_type") == "vendor_bill":
                allocated_per_bill[a["document_id"]] = allocated_per_bill.get(a["document_id"], 0) + float(a.get("amount") or 0) + float(a.get("tds_amount") or 0)
    payable_total = 0.0
    payable_parties = set()
    for b in bills:
        if b.get("status") == "paid":
            continue
        if b.get("outstanding") is not None:
            outstanding = float(b.get("outstanding") or 0)
        else:
            outstanding = float(b.get("total", 0)) - allocated_per_bill.get(b.get("id", ""), 0)
        if outstanding > 0.01:
            payable_total += outstanding
            if b.get("supplier_id"):
                payable_parties.add(b["supplier_id"])

    # Party opening balances carried from Vyapar import (not represented by open documents)
    opening_recv = 0.0
    for d in await db.customers.find({"opening_balance": {"$exists": True, "$ne": 0}},
                                     {"_id": 0, "opening_balance": 1}).to_list(5000):
        opening_recv += float(d.get("opening_balance") or 0)
    opening_pay = 0.0
    for d in await db.suppliers.find({"opening_balance": {"$exists": True, "$ne": 0}},
                                     {"_id": 0, "opening_balance": 1}).to_list(5000):
        opening_pay += float(d.get("opening_balance") or 0)
    receivable_total += opening_recv
    payable_total += opening_pay

    return {
        "receivable_total": round(receivable_total, 2),
        "receivable_parties_count": len(receivable_parties),
        "payable_total": round(payable_total, 2),
        "payable_parties_count": len(payable_parties),
        "opening_receivable": round(opening_recv, 2),
        "opening_payable": round(opening_pay, 2),
    }

@api.get("/reports/overdue")
async def overdue_invoices(user=Depends(get_current_user)):
    """Open invoices past their due date, with days overdue and outstanding amount — for payment follow-ups."""
    today = datetime.utcnow().date()
    invs = await db.invoices.find({"status": {"$ne": "paid"}}, {"_id": 0}).to_list(10000)
    payments_in = await db.payments_in.find({}, {"_id": 0, "allocations": 1}).to_list(10000)
    alloc: Dict[str, float] = {}
    for p in payments_in:
        for a in (p.get("allocations") or []):
            if a.get("document_type") == "invoice":
                alloc[a["document_id"]] = alloc.get(a["document_id"], 0) + float(a.get("amount") or 0) + float(a.get("tds_amount") or 0)
    rows = []
    total = 0.0
    for inv in invs:
        outstanding = float(inv.get("total", 0)) - alloc.get(inv.get("id", ""), 0)
        if outstanding <= 0.01:
            continue
        due = str(inv.get("due_date", "") or "")[:10]
        days = None
        try:
            if due:
                days = (today - datetime.strptime(due, "%Y-%m-%d").date()).days
        except Exception:
            days = None
        if days is None or days <= 0:
            continue   # not overdue yet
        rows.append({
            "id": inv.get("id"), "code": inv.get("code"), "customer_name": inv.get("customer_name"),
            "customer_id": inv.get("customer_id"), "total": round(float(inv.get("total", 0)), 2),
            "outstanding": round(outstanding, 2), "due_date": due, "days_overdue": days,
            "phone": inv.get("customer_phone", "") or inv.get("phone", ""),
        })
        total += outstanding
    rows.sort(key=lambda r: r["days_overdue"], reverse=True)
    return {"overdue": rows, "total_overdue": round(total, 2), "count": len(rows)}

# ---------------------------------------------------------------------------
# AI Assistant (read-only) — answers questions from a live data snapshot.
# ---------------------------------------------------------------------------
ASSISTANT_SYSTEM = (
    "You are ARIA, the AI assistant inside Denplex ERP (a precision-machining / jigs & fixtures company). "
    "If greeted or asked who you are, introduce yourself briefly as ARIA. "
    "Answer the user's question ONLY from the JSON data snapshot provided in the user message. "
    "Be concise and direct. Show money in Indian rupees (₹) with thousands separators. "
    "If the snapshot does not contain the answer, say you don't have that data yet rather than guessing. "
    "Never invent numbers, customers, or invoices. You are READ-ONLY: if asked to create, edit, send, or delete "
    "anything, explain that you can only answer questions for now and they should use the relevant ERP screen."
)

class AssistantIn(BaseModel):
    question: str
    history: list = []

async def _assistant_snapshot():
    invs = await db.invoices.find({}, {"_id": 0}).to_list(20000)
    bills = await db.vendor_bills.find({}, {"_id": 0}).to_list(20000)
    items = await db.items.find({}, {"_id": 0}).to_list(20000)
    settled = await _settled_per_invoice()
    today = datetime.utcnow().date()
    recv = 0.0; overdue = []; cust_tot: Dict[str, float] = {}
    for inv in invs:
        out = float(inv.get("total", 0)) - settled.get(inv.get("id", ""), 0)
        if out > 0.01:
            recv += out
        cust_tot[inv.get("customer_name", "?")] = cust_tot.get(inv.get("customer_name", "?"), 0) + float(inv.get("total", 0))
        due = str(inv.get("due_date", "") or "")[:10]
        if out > 0.01 and due:
            try:
                d = (today - datetime.strptime(due, "%Y-%m-%d").date()).days
                if d > 0:
                    overdue.append({"code": inv.get("code"), "customer": inv.get("customer_name"), "outstanding": round(out, 2), "days_overdue": d})
            except Exception:
                pass
    overdue.sort(key=lambda r: r["days_overdue"], reverse=True)
    recent = [{"code": i.get("code"), "customer": i.get("customer_name"), "date": str(i.get("date", ""))[:10],
               "total": round(float(i.get("total", 0)), 2), "status": i.get("status")}
              for i in sorted(invs, key=lambda x: str(x.get("date", "")), reverse=True)[:10]]
    pouts = await db.payments_out.find({}, {"_id": 0, "allocations": 1}).to_list(20000)
    paid_bill: Dict[str, float] = {}
    for p in pouts:
        for a in (p.get("allocations") or []):
            if a.get("document_type") == "vendor_bill":
                paid_bill[a["document_id"]] = paid_bill.get(a["document_id"], 0) + float(a.get("amount") or 0) + float(a.get("tds_amount") or 0)
    pay = 0.0
    for b in bills:
        if b.get("status") == "paid":
            continue
        out = float(b.get("total", 0)) - paid_bill.get(b.get("id", ""), 0)
        if out > 0.01:
            pay += out
    low = [{"sku": it.get("sku"), "name": it.get("name"), "qty_on_hand": it.get("qty_on_hand"), "reorder_level": it.get("reorder_level")}
           for it in items if float(it.get("reorder_level", 0) or 0) > 0 and float(it.get("qty_on_hand", 0) or 0) <= float(it.get("reorder_level", 0) or 0)][:15]
    await _ensure_accounts_seeded()
    accts = await db.fin_accounts.find({}, {"_id": 0}).to_list(100)
    acc = [{"name": a.get("name"), "type": a.get("type"), "balance": await _account_balance(a)} for a in accts]
    top_cust = sorted(cust_tot.items(), key=lambda kv: -kv[1])[:5]
    return {
        "as_of": now_iso()[:10],
        "counts": {"invoices": len(invs), "vendor_bills": len(bills), "items": len(items),
                   "customers": await db.customers.count_documents({}), "suppliers": await db.suppliers.count_documents({})},
        "sales_total_all_time": round(sum(float(i.get("total", 0)) for i in invs), 2),
        "purchase_total_all_time": round(sum(float(b.get("total", 0)) for b in bills), 2),
        "receivable_total": round(recv, 2), "payable_total": round(pay, 2),
        "overdue_count": len(overdue), "overdue_total": round(sum(o["outstanding"] for o in overdue), 2), "overdue_top": overdue[:10],
        "recent_invoices": recent, "top_customers_by_sales": [{"customer": k, "total": round(v, 2)} for k, v in top_cust],
        "low_stock_items": low, "cash_bank_accounts": acc,
    }

@api.post("/assistant")
async def ai_assistant(inp: AssistantIn, user=Depends(get_current_user)):
    if not ANTHROPIC_API_KEY:
        raise HTTPException(503, "AI assistant is not configured. Set ANTHROPIC_API_KEY in the backend environment.")
    import json as _json
    snap = await _assistant_snapshot()
    user_content = f"DATA SNAPSHOT (JSON, as of {snap['as_of']}):\n{_json.dumps(snap, default=str)}\n\nQUESTION: {inp.question}"
    msgs = []
    for h in (inp.history or [])[-6:]:
        if h.get("role") in ("user", "assistant") and h.get("content"):
            msgs.append({"role": h["role"], "content": str(h["content"])[:2000]})
    msgs.append({"role": "user", "content": user_content})
    body = {"model": QC_VISION_MODEL, "max_tokens": 1024, "system": ASSISTANT_SYSTEM, "messages": msgs}
    headers = {"x-api-key": ANTHROPIC_API_KEY, "anthropic-version": "2023-06-01", "content-type": "application/json"}
    try:
        async with httpx.AsyncClient(timeout=60) as cx:
            r = await cx.post(f"{ANTHROPIC_BASE_URL}/v1/messages", json=body, headers=headers)
    except Exception as e:
        raise HTTPException(502, f"Could not reach the AI API: {e}")
    if r.status_code >= 400:
        raise HTTPException(502, f"AI API error {r.status_code}: {r.text[:200]}")
    data = r.json()
    text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
    return {"answer": text.strip() or "I couldn't generate an answer."}

# ---------------------------------------------------------------------------
# Accounting books — Profit & Loss + Balance Sheet (derived from transactions).
# Computed live (not a posted journal); the Balance Sheet balances by treating
# Owner's Capital & Reserves as the balancing figure.
# ---------------------------------------------------------------------------
def _in_period(d, frm, to):
    d = str(d or "")[:10]
    return bool(d) and frm <= d <= to

async def _compute_pnl(frm, to):
    invs = [i for i in await db.invoices.find({}, {"_id": 0}).to_list(50000) if _in_period(i.get("date"), frm, to)]
    bills = [b for b in await db.vendor_bills.find({}, {"_id": 0}).to_list(50000) if _in_period(b.get("date"), frm, to)]
    crns = [c for c in await db.credit_notes.find({}, {"_id": 0}).to_list(50000) if _in_period(c.get("date"), frm, to)]
    drns = [d for d in await db.debit_notes.find({}, {"_id": 0}).to_list(50000) if _in_period(d.get("date"), frm, to)]
    exps = [e for e in await db.expenses.find({}, {"_id": 0}).to_list(50000) if _in_period(e.get("date"), frm, to)]
    sales = sum(float(i.get("subtotal", 0) or 0) for i in invs)
    sales_ret = sum(float(c.get("subtotal", c.get("total", 0)) or 0) for c in crns)
    purchases = sum(float(b.get("subtotal", 0) or 0) for b in bills)
    purch_ret = sum(float(d.get("subtotal", d.get("total", 0)) or 0) for d in drns)
    cats = {c.get("name"): c.get("classification", "indirect") for c in await db.expense_categories.find({}, {"_id": 0}).to_list(2000)}
    direct = 0.0; indirect = 0.0; by_cat: Dict[str, float] = {}
    for e in exps:
        amt = float(e.get("amount", e.get("total", 0)) or 0)
        cn = e.get("category", "Other") or "Other"
        by_cat[cn] = by_cat.get(cn, 0) + amt
        if cats.get(cn) == "direct":
            direct += amt
        else:
            indirect += amt
    net_sales = sales - sales_ret
    net_purch = purchases - purch_ret
    # COGS = Opening Stock + Purchases - Closing Stock
    ob = await _get_setting("opening_balances", {}) or {}
    opening_stock = float(ob.get("opening_stock", 0) or 0)
    items = await db.items.find({}, {"_id": 0, "qty_on_hand": 1, "unit_cost": 1}).to_list(50000)
    closing_stock = sum(float(it.get("qty_on_hand", 0) or 0) * float(it.get("unit_cost", 0) or 0) for it in items)
    cogs = opening_stock + net_purch - closing_stock
    gross = net_sales - cogs - direct
    net = gross - indirect
    return {
        "range": {"from": frm, "to": to},
        "sales": round(net_sales, 2), "sales_gross": round(sales, 2), "sales_returns": round(sales_ret, 2),
        "purchases": round(net_purch, 2), "purchase_returns": round(purch_ret, 2),
        "opening_stock": round(opening_stock, 2), "closing_stock": round(closing_stock, 2), "cogs": round(cogs, 2),
        "direct_expenses": round(direct, 2), "indirect_expenses": round(indirect, 2),
        "expenses_by_category": [{"category": k, "amount": round(v, 2)} for k, v in sorted(by_cat.items(), key=lambda kv: -kv[1])],
        "gross_profit": round(gross, 2), "net_profit": round(net, 2),
    }

@api.get("/reports/pnl")
async def report_pnl(date_from: str = "", date_to: str = "", user=Depends(get_current_user)):
    if not date_from or not date_to:
        d1, d2 = _fy_default_range(); date_from = date_from or d1; date_to = date_to or d2
    return await _compute_pnl(date_from, date_to)

@api.get("/reports/balance-sheet")
async def report_balance_sheet(as_of: str = "", user=Depends(get_current_user)):
    as_of = as_of or now_iso()[:10]
    await _ensure_accounts_seeded()
    accts = await db.fin_accounts.find({}, {"_id": 0}).to_list(200)
    cash_bank = 0.0; acc_list = []
    for a in accts:
        bal = await _account_balance(a); cash_bank += bal
        acc_list.append({"name": a.get("name"), "balance": round(bal, 2)})
    invs = await db.invoices.find({}, {"_id": 0}).to_list(50000)
    sin = await _settled_per_invoice()
    receivable = sum(max(float(i.get("total", 0)) - sin.get(i.get("id", ""), 0), 0) for i in invs if str(i.get("date", ""))[:10] <= as_of)
    receivable += sum(float(d.get("opening_balance") or 0) for d in await db.customers.find(
        {"opening_balance": {"$exists": True, "$ne": 0}}, {"_id": 0, "opening_balance": 1}).to_list(5000))
    bills = await db.vendor_bills.find({}, {"_id": 0}).to_list(50000)
    sbl = await _settled_per_bill()
    payable = sum(max(float(b.get("total", 0)) - sbl.get(b.get("id", ""), 0), 0) for b in bills if str(b.get("date", ""))[:10] <= as_of)
    payable += sum(float(d.get("opening_balance") or 0) for d in await db.suppliers.find(
        {"opening_balance": {"$exists": True, "$ne": 0}}, {"_id": 0, "opening_balance": 1}).to_list(5000))
    items = await db.items.find({}, {"_id": 0}).to_list(50000)
    inventory = sum(float(it.get("qty_on_hand", 0) or 0) * float(it.get("unit_cost", 0) or 0) for it in items)
    out_gst = sum(float(i.get("cgst", 0)) + float(i.get("sgst", 0)) + float(i.get("igst", 0)) for i in invs if str(i.get("date", ""))[:10] <= as_of)
    in_gst = sum(float(b.get("cgst", 0)) + float(b.get("sgst", 0)) + float(b.get("igst", 0)) for b in bills if str(b.get("date", ""))[:10] <= as_of)
    gst_net = out_gst - in_gst
    gst_payable = max(gst_net, 0); gst_credit = max(-gst_net, 0)
    pin = await db.payments_in.find({}, {"_id": 0, "allocations": 1}).to_list(50000)
    pout = await db.payments_out.find({}, {"_id": 0, "allocations": 1}).to_list(50000)
    tds_recv = sum(float(a.get("tds_amount", 0) or 0) for p in pin for a in (p.get("allocations") or []))
    tds_pay = sum(float(a.get("tds_amount", 0) or 0) for p in pout for a in (p.get("allocations") or []))
    pnl_all = await _compute_pnl("0000-01-01", as_of)
    retained = pnl_all["net_profit"]
    ob = await _get_setting("opening_balances", {}) or {}
    opening_capital = float(ob.get("capital", 0) or 0)
    total_assets = round(cash_bank + receivable + inventory + tds_recv + gst_credit, 2)
    total_liab = round(payable + gst_payable + tds_pay, 2)
    # Adjustment is the residual once opening capital + retained earnings are accounted for.
    adjustment = round(total_assets - total_liab - opening_capital - retained, 2)
    return {
        "as_of": as_of,
        "assets": {"cash_bank": round(cash_bank, 2), "accounts": acc_list, "receivable": round(receivable, 2),
                   "inventory": round(inventory, 2), "tds_receivable": round(tds_recv, 2), "gst_credit": round(gst_credit, 2),
                   "total": total_assets},
        "liabilities": {"payable": round(payable, 2), "gst_payable": round(gst_payable, 2), "tds_payable": round(tds_pay, 2),
                        "total": total_liab},
        "equity": {"opening_capital": round(opening_capital, 2), "retained_earnings": round(retained, 2),
                   "adjustment": adjustment, "capital_balancing": adjustment,
                   "total": round(opening_capital + retained + adjustment, 2)},
        "net_profit_to_date": round(retained, 2),
    }

# ---- Statement exports (Excel + PDF) ----
def _stmt_xlsx(title, rows, sub=""):
    from openpyxl import Workbook
    from openpyxl.styles import Font
    wb = Workbook(); ws = wb.active; ws.title = title[:31]
    ws["A1"] = title; ws["A1"].font = Font(bold=True, size=14)
    if sub:
        ws["A2"] = sub; ws["A2"].font = Font(size=9, color="888888")
    r = 4
    for label, val, bold in rows:
        ws.cell(r, 1, label)
        if bold:
            ws.cell(r, 1).font = Font(bold=True)
        if val is not None and val != "":
            c = ws.cell(r, 2, float(val)); c.number_format = '#,##0.00'
            if bold:
                c.font = Font(bold=True)
        r += 1
    ws.column_dimensions["A"].width = 44; ws.column_dimensions["B"].width = 18
    buf = io.BytesIO(); wb.save(buf); buf.seek(0); return buf.getvalue()

def _stmt_pdf(title, rows, sub=""):
    from reportlab.lib.pagesizes import A4
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
    from reportlab.lib import colors
    from reportlab.lib.units import mm
    from reportlab.lib.styles import getSampleStyleSheet
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, topMargin=18 * mm, bottomMargin=18 * mm, leftMargin=18 * mm, rightMargin=18 * mm)
    ss = getSampleStyleSheet()
    el = [Paragraph(f"<b>{title}</b>", ss["Title"])]
    if sub:
        el.append(Paragraph(sub, ss["Normal"]))
    el.append(Spacer(1, 6 * mm))
    data = [[label, ("" if val is None or val == "" else f"{float(val):,.2f}")] for label, val, bold in rows]
    t = Table(data, colWidths=[115*mm, 50*mm])
    style = [("FONTSIZE", (0, 0), (-1, -1), 10), ("ALIGN", (1, 0), (1, -1), "RIGHT"),
             ("LINEBELOW", (0, 0), (-1, -1), 0.25, colors.HexColor("#e2e8f0")),
             ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]
    for i, (label, val, bold) in enumerate(rows):
        if bold:
            style.append(("FONTNAME", (0, i), (-1, i), "Helvetica-Bold"))
            style.append(("TEXTCOLOR", (0, i), (0, i), colors.HexColor("#DC2626")))
    t.setStyle(TableStyle(style))
    el.append(t)
    el.append(Spacer(1, 6 * mm))
    el.append(Paragraph("Computed live from posted documents — Denplex Engineering Company", ss["Italic"]))
    doc.build(el); buf.seek(0); return buf.getvalue()

def _pnl_rows(d):
    rows = [("Sales (net of returns)", d["sales"], False)]
    if d["sales_returns"]:
        rows.append(("Less: Sales returns", d["sales_returns"], False))
    rows.append(("Opening Stock", d.get("opening_stock", 0), False))
    rows.append(("Add: Purchases (net)", d["purchases"], False))
    rows.append(("Less: Closing Stock", d.get("closing_stock", 0), False))
    rows.append(("Cost of Goods Sold", d.get("cogs", d["purchases"]), False))
    if d["direct_expenses"]:
        rows.append(("Less: Direct expenses", d["direct_expenses"], False))
    rows.append(("Gross Profit", d["gross_profit"], True))
    for e in d["expenses_by_category"]:
        rows.append(("   " + e["category"], e["amount"], False))
    rows.append(("Total indirect expenses", d["indirect_expenses"], False))
    rows.append(("Net Profit", d["net_profit"], True))
    return rows

def _bs_rows(d):
    a, l, eq = d["assets"], d["liabilities"], d["equity"]
    rows = [("ASSETS", "", True), ("Cash & Bank", a["cash_bank"], False)]
    for x in a.get("accounts", []):
        rows.append(("   " + str(x.get("name", "")), x.get("balance", 0), False))
    rows.append(("Accounts Receivable", a["receivable"], False))
    rows.append(("Inventory (stock value)", a["inventory"], False))
    if a.get("tds_receivable"):
        rows.append(("TDS Receivable", a["tds_receivable"], False))
    if a.get("gst_credit"):
        rows.append(("GST Credit (ITC)", a["gst_credit"], False))
    rows.append(("Total Assets", a["total"], True))
    rows.append(("", "", False))
    rows.append(("LIABILITIES", "", True))
    rows.append(("Accounts Payable", l["payable"], False))
    if l.get("gst_payable"):
        rows.append(("GST Payable", l["gst_payable"], False))
    if l.get("tds_payable"):
        rows.append(("TDS Payable", l["tds_payable"], False))
    rows.append(("Total Liabilities", l["total"], True))
    rows.append(("EQUITY", "", True))
    rows.append(("Owner's Capital (opening)", eq.get("opening_capital", 0), False))
    rows.append(("Retained Earnings (net profit to date)", eq["retained_earnings"], False))
    if eq.get("adjustment"):
        rows.append(("Adjustment / Suspense", eq["adjustment"], False))
    rows.append(("Total Equity", eq["total"], True))
    rows.append(("Total Liabilities & Equity", round(l["total"] + eq["total"], 2), True))
    return rows

@api.get("/reports/pnl/export")
async def pnl_export(date_from: str = "", date_to: str = "", fmt: str = "xlsx", user=Depends(get_current_user)):
    if not date_from or not date_to:
        d1, d2 = _fy_default_range(); date_from = date_from or d1; date_to = date_to or d2
    d = await _compute_pnl(date_from, date_to)
    rows = _pnl_rows(d); sub = f"Period: {date_from} to {date_to}"
    fname = f"P&L_{date_from}_to_{date_to}"
    if fmt == "pdf":
        return Response(content=_stmt_pdf("Profit & Loss Statement", rows, sub), media_type="application/pdf",
                        headers={"Content-Disposition": f'attachment; filename="{fname}.pdf"'})
    return Response(content=_stmt_xlsx("Profit & Loss", rows, sub),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{fname}.xlsx"'})

@api.get("/reports/balance-sheet/export")
async def bs_export(as_of: str = "", fmt: str = "xlsx", user=Depends(get_current_user)):
    d = await report_balance_sheet(as_of=as_of, user=user)
    rows = _bs_rows(d); sub = f"As of {d['as_of']}"
    fname = f"BalanceSheet_{d['as_of']}"
    if fmt == "pdf":
        return Response(content=_stmt_pdf("Balance Sheet", rows, sub), media_type="application/pdf",
                        headers={"Content-Disposition": f'attachment; filename="{fname}.pdf"'})
    return Response(content=_stmt_xlsx("Balance Sheet", rows, sub),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{fname}.xlsx"'})

# ---------------------------------------------------------------------------
# GST Reports — GSTR-1 (outward), GSTR-3B (summary), GSTR-2/Purchase register.
# Computed directly from invoices + vendor_bills. Read-only.
# ---------------------------------------------------------------------------
def _fy_default_range():
    today = datetime.utcnow().date()
    y = today.year if today.month >= 4 else today.year - 1
    return f"{y}-04-01", f"{y+1}-03-31"

def _date10(v):
    return str(v or "")[:10]

def _in_range(d, frm, to):
    d = _date10(d)
    return bool(d) and frm <= d <= to

def _line_taxable(l):
    amt = float(l.get("qty", 0)) * float(l.get("rate", 0))
    amt -= amt * float(l.get("discount_pct", 0)) / 100.0
    amt -= float(l.get("discount_amount", 0))
    return amt if amt > 0 else 0.0

async def _gst_collect(frm, to):
    """Return (invoices, vendor_bills) within range."""
    invs = [i for i in await db.invoices.find({}, {"_id": 0}).to_list(50000) if _in_range(i.get("date"), frm, to)]
    bills = [b for b in await db.vendor_bills.find({}, {"_id": 0}).to_list(50000) if _in_range(b.get("date"), frm, to)]
    return invs, bills

def _build_gstr1(invs):
    b2b, b2c_map, hsn_map = [], {}, {}
    for inv in invs:
        itype = inv.get("invoice_type", "gst")
        inter = bool(inv.get("is_interstate"))
        taxable = float(inv.get("subtotal", 0))
        cgst, sgst, igst = float(inv.get("cgst", 0)), float(inv.get("sgst", 0)), float(inv.get("igst", 0))
        row = {
            "invoice_no": inv.get("code", ""), "date": _date10(inv.get("date")),
            "party": inv.get("customer_name", ""), "gstin": inv.get("customer_gstin", "") or "",
            "place_of_supply": inv.get("place_of_supply", ""), "type": itype,
            "taxable": round(taxable, 2), "cgst": round(cgst, 2), "sgst": round(sgst, 2),
            "igst": round(igst, 2), "total": round(float(inv.get("total", 0)), 2),
        }
        if (inv.get("customer_gstin") or "").strip():
            b2b.append(row)
        else:
            key = (round(_max_line_rate(inv), 2), inv.get("place_of_supply", ""))
            agg = b2c_map.setdefault(key, {"rate": key[0], "place_of_supply": key[1], "taxable": 0, "cgst": 0, "sgst": 0, "igst": 0, "total": 0, "count": 0})
            for k, v in (("taxable", taxable), ("cgst", cgst), ("sgst", sgst), ("igst", igst), ("total", float(inv.get("total", 0)))):
                agg[k] += v
            agg["count"] += 1
        # HSN summary (skip non-gst/export tax)
        for l in (inv.get("lines") or []):
            tx = _line_taxable(l)
            rate = float(l.get("gst_rate", 0)) if itype == "gst" else 0.0
            tax = tx * rate / 100.0
            hk = (l.get("hsn", "") or "", rate)
            h = hsn_map.setdefault(hk, {"hsn": hk[0], "rate": rate, "qty": 0, "taxable": 0, "cgst": 0, "sgst": 0, "igst": 0})
            h["qty"] += float(l.get("qty", 0)); h["taxable"] += tx
            if inter: h["igst"] += tax
            else: h["cgst"] += tax / 2; h["sgst"] += tax / 2
    for d in list(b2c_map.values()) + list(hsn_map.values()):
        for k in ("taxable", "cgst", "sgst", "igst", "total", "qty"):
            if k in d: d[k] = round(d[k], 2)
    return {"b2b": b2b, "b2c": list(b2c_map.values()), "hsn": list(hsn_map.values())}

def _max_line_rate(inv):
    rates = [float(l.get("gst_rate", 0)) for l in (inv.get("lines") or [])]
    return max(rates) if rates else 0.0

def _sum_docs(docs):
    t = {"taxable": 0, "cgst": 0, "sgst": 0, "igst": 0, "total": 0}
    for d in docs:
        t["taxable"] += float(d.get("subtotal", 0)); t["cgst"] += float(d.get("cgst", 0))
        t["sgst"] += float(d.get("sgst", 0)); t["igst"] += float(d.get("igst", 0))
        t["total"] += float(d.get("total", 0))
    return {k: round(v, 2) for k, v in t.items()}

@api.get("/reports/gst/summary")
async def gst_summary(date_from: str = "", date_to: str = "", user=Depends(get_current_user)):
    frm, to = (date_from or "", date_to or "")
    if not frm or not to:
        d1, d2 = _fy_default_range(); frm = frm or d1; to = to or d2
    invs, bills = await _gst_collect(frm, to)
    taxable_invs = [i for i in invs if i.get("invoice_type", "gst") == "gst"]
    export_invs = [i for i in invs if i.get("invoice_type") == "export"]
    nongst_invs = [i for i in invs if i.get("invoice_type") == "non_gst"]
    gstr1 = _build_gstr1(invs)
    outward = _sum_docs(taxable_invs)
    inward = _sum_docs(bills)
    out_tax = round(outward["cgst"] + outward["sgst"] + outward["igst"], 2)
    itc = round(inward["cgst"] + inward["sgst"] + inward["igst"], 2)
    gstr3b = {
        "outward": outward, "export_value": round(sum(float(i.get("total", 0)) for i in export_invs), 2),
        "nongst_value": round(sum(float(i.get("total", 0)) for i in nongst_invs), 2),
        "inward_itc": inward, "output_tax": out_tax, "input_tax_credit": itc,
        "net_payable": round(out_tax - itc, 2),
    }
    gstr2 = [{
        "bill_no": b.get("code", ""), "date": _date10(b.get("date")), "party": b.get("supplier_name", ""),
        "gstin": b.get("supplier_gstin", "") or "", "taxable": round(float(b.get("subtotal", 0)), 2),
        "cgst": round(float(b.get("cgst", 0)), 2), "sgst": round(float(b.get("sgst", 0)), 2),
        "igst": round(float(b.get("igst", 0)), 2), "total": round(float(b.get("total", 0)), 2),
    } for b in bills]
    return {
        "range": {"from": frm, "to": to},
        "counts": {"invoices": len(invs), "bills": len(bills)},
        "gstr1": gstr1, "gstr3b": gstr3b, "gstr2": gstr2,
    }

@api.get("/reports/gst/export.xlsx")
async def gst_export_xlsx(date_from: str = "", date_to: str = "", user=Depends(get_current_user)):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    data = await gst_summary(date_from, date_to, user)
    frm, to = data["range"]["from"], data["range"]["to"]
    wb = Workbook(); wb.remove(wb.active)
    hdr = Font(bold=True, color="FFFFFF"); fill = PatternFill("solid", fgColor="DC2626")
    def sheet(name, cols, rows):
        ws = wb.create_sheet(name[:31])
        for c, h in enumerate(cols, 1):
            cell = ws.cell(1, c, h); cell.font = hdr; cell.fill = fill
        for r, row in enumerate(rows, 2):
            for c, v in enumerate(row, 1):
                ws.cell(r, c, v)
        return ws
    g1 = data["gstr1"]
    sheet("GSTR-1 B2B", ["Invoice No", "Date", "Party", "GSTIN", "Place of Supply", "Type", "Taxable", "CGST", "SGST", "IGST", "Total"],
          [[r["invoice_no"], r["date"], r["party"], r["gstin"], r["place_of_supply"], r["type"], r["taxable"], r["cgst"], r["sgst"], r["igst"], r["total"]] for r in g1["b2b"]])
    sheet("GSTR-1 B2C", ["Rate%", "Place of Supply", "Invoices", "Taxable", "CGST", "SGST", "IGST", "Total"],
          [[r["rate"], r["place_of_supply"], r["count"], r["taxable"], r["cgst"], r["sgst"], r["igst"], r["total"]] for r in g1["b2c"]])
    sheet("HSN Summary", ["HSN/SAC", "Rate%", "Qty", "Taxable", "CGST", "SGST", "IGST"],
          [[r["hsn"], r["rate"], r["qty"], r["taxable"], r["cgst"], r["sgst"], r["igst"]] for r in g1["hsn"]])
    b = data["gstr3b"]
    sheet("GSTR-3B", ["Section", "Taxable", "CGST", "SGST", "IGST"],
          [["Outward taxable (3.1a)", b["outward"]["taxable"], b["outward"]["cgst"], b["outward"]["sgst"], b["outward"]["igst"]],
           ["Zero-rated/Export (3.1b)", b["export_value"], 0, 0, 0],
           ["Nil/Non-GST (3.1e)", b["nongst_value"], 0, 0, 0],
           ["Inward ITC (4a)", b["inward_itc"]["taxable"], b["inward_itc"]["cgst"], b["inward_itc"]["sgst"], b["inward_itc"]["igst"]],
           ["Output Tax", "", "", "", b["output_tax"]],
           ["Input Tax Credit", "", "", "", b["input_tax_credit"]],
           ["NET PAYABLE", "", "", "", b["net_payable"]]])
    sheet("GSTR-2 Purchases", ["Bill No", "Date", "Party", "GSTIN", "Taxable", "CGST", "SGST", "IGST", "Total"],
          [[r["bill_no"], r["date"], r["party"], r["gstin"], r["taxable"], r["cgst"], r["sgst"], r["igst"], r["total"]] for r in data["gstr2"]])
    buf = io.BytesIO(); wb.save(buf); buf.seek(0)
    return StreamingResponse(buf, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                             headers={"Content-Disposition": f'attachment; filename="GST_Report_{frm}_to_{to}.xlsx"'})

@api.get("/dashboard/sales-trend")
async def dashboard_sales_trend(days: int = 30, user=Depends(get_current_user)):
    """Daily sale totals for the last N days. For the Home chart."""
    from datetime import timedelta as _td
    cutoff = (datetime.now(timezone.utc) - _td(days=days)).isoformat()
    invoices = await db.invoices.find({"date": {"$gte": cutoff[:10]}}, {"_id": 0, "date": 1, "total": 1}).to_list(50000)
    by_day: Dict[str, float] = {}
    for inv in invoices:
        d = str(inv.get("date", ""))[:10]
        by_day[d] = by_day.get(d, 0) + float(inv.get("total", 0) or 0)
    return {"days": days, "series": [{"date": k, "total": round(v, 2)} for k, v in sorted(by_day.items())]}

@api.get("/dashboard/shopfloor")
async def dashboard_shopfloor(user=Depends(get_current_user)):
    """M.6 — factory-floor live picture. Workflow stage counts, delayed jobs,
    today dispatches, material shortages. Built from existing WO status data;
    will become more granular once M.5 operation routing lands."""
    from datetime import date as _date
    today_iso = _date.today().isoformat()

    active_wo = await db.work_orders.count_documents({"status": {"$in": ["planned", "in_progress", "qc"]}})
    qc_pending = await db.work_orders.count_documents({"status": "qc"})
    delayed_count = await db.work_orders.count_documents({
        "status": {"$nin": ["completed", "cancelled"]},
        "due_date": {"$lt": today_iso, "$ne": ""}
    })

    stages_pipeline = [
        {"$match": {"status": {"$in": ["planned", "in_progress", "qc", "completed", "on_hold"]}}},
        {"$group": {"_id": "$status", "count": {"$sum": 1}}},
    ]
    stage_rows = await db.work_orders.aggregate(stages_pipeline).to_list(20)
    stage_map = {r["_id"]: r["count"] for r in stage_rows}
    workflow_stages = [
        {"stage": "Planned",     "key": "planned",     "count": stage_map.get("planned", 0),     "color": "slate"},
        {"stage": "In Progress", "key": "in_progress", "count": stage_map.get("in_progress", 0), "color": "blue"},
        {"stage": "QC Hold",     "key": "qc",          "count": stage_map.get("qc", 0),          "color": "amber"},
        {"stage": "On Hold",     "key": "on_hold",     "count": stage_map.get("on_hold", 0),     "color": "red"},
        {"stage": "Completed",   "key": "completed",   "count": stage_map.get("completed", 0),   "color": "emerald"},
    ]

    try:
        challans_today = await db.delivery_challans.count_documents({"date": {"$regex": f"^{today_iso}"}})
    except Exception: challans_today = 0
    try:
        invoices_today = await db.invoices.count_documents({"date": {"$regex": f"^{today_iso}"}})
    except Exception: invoices_today = 0
    dispatches_today = challans_today + invoices_today

    items = await db.items.find(
        {}, {"_id": 0, "id": 1, "name": 1, "stock": 1, "reorder_level": 1, "uom": 1, "sku": 1, "code": 1}
    ).to_list(5000)
    low_stock = [i for i in items if float(i.get("stock", 0) or 0) <= float(i.get("reorder_level", 0) or 0)]

    delayed_list = await db.work_orders.find(
        {"status": {"$nin": ["completed", "cancelled"]}, "due_date": {"$lt": today_iso, "$ne": ""}},
        {"_id": 0, "code": 1, "customer_name": 1, "product": 1, "due_date": 1, "status": 1, "priority": 1, "id": 1}
    ).sort("due_date", 1).to_list(5)

    # M.5 — operation-level live counts (MES). Group active operations by name.
    operation_stages = []
    try:
        op_pipeline = [
            {"$match": {"status": {"$in": ["pending", "running", "hold", "done"]}}},
            {"$group": {
                "_id": "$operation",
                "running": {"$sum": {"$cond": [{"$eq": ["$status", "running"]}, 1, 0]}},
                "pending": {"$sum": {"$cond": [{"$eq": ["$status", "pending"]}, 1, 0]}},
                "hold":    {"$sum": {"$cond": [{"$eq": ["$status", "hold"]}, 1, 0]}},
                "done":    {"$sum": {"$cond": [{"$eq": ["$status", "done"]}, 1, 0]}},
            }},
        ]
        op_rows = await db.wo_operations.aggregate(op_pipeline).to_list(100)
        for r in op_rows:
            running = r.get("running", 0); pending = r.get("pending", 0); hold = r.get("hold", 0)
            operation_stages.append({
                "operation": r["_id"] or "—",
                "running": running, "pending": pending, "hold": hold,
                "done": r.get("done", 0),
                "active": running + pending + hold,
            })
        operation_stages.sort(key=lambda x: x["active"], reverse=True)
    except Exception:
        operation_stages = []

    # Machine utilization — machines actively running an operation vs total active machines
    try:
        running_machines = await db.wo_operations.distinct("machine", {"status": "running", "machine": {"$nin": ["", None]}})
        running_count = len([x for x in running_machines if x])
        machines_total = await db.machines.count_documents({"is_active": {"$ne": False}})
        if machines_total == 0:
            allm = await db.wo_operations.distinct("machine", {"machine": {"$nin": ["", None]}})
            machines_total = len([x for x in allm if x])
        machine_util = round(running_count / machines_total * 100) if machines_total else None
    except Exception:
        running_count = 0; machines_total = 0; machine_util = None

    return {
        "active_wo": active_wo,
        "delayed_jobs": delayed_count,
        "qc_pending": qc_pending,
        "today_dispatches": dispatches_today,
        "material_shortage": len(low_stock),
        "machine_utilization_pct": machine_util,
        "machines_running": running_count,
        "machines_total": machines_total,
        "operation_stages": operation_stages,
        "workflow_stages": workflow_stages,
        "delayed_list": delayed_list,
        "low_stock_top": low_stock[:5],
        "today": today_iso,
    }

@api.get("/parties/{pid}/transactions")
async def party_transactions(pid: str, kind: Optional[str] = None, user=Depends(get_current_user)):
    """Document-centric transaction list for one party (invoices/bills/returns/payments), the
    data behind the Party Details drill-down panel: Type/Number/Date/Total/Balance/Due Date/Status
    per row, newest first. Distinct from /parties/{pid}/statement (a chronological debit/credit
    running-balance ledger) — this mirrors each document's own status instead.

    `kind` ("customer" or "supplier") is an optional hint from the calling page. It matters because
    8 of 302 suppliers share the exact same `id` as a customer record of the same name (real
    dual-role parties Denplex both buys from and sells to, confirmed live) — without a hint we'd
    always resolve those ids to "customer" and silently show the wrong side's ledger when clicked
    from the Suppliers page. If kind is omitted (e.g. old cached frontend) we fall back to the old
    customer-first auto-detect so the endpoint never 404s."""
    customer = await db.customers.find_one({"id": pid}, {"_id": 0})
    supplier = await db.suppliers.find_one({"id": pid}, {"_id": 0})
    if kind == "supplier" and supplier:
        party, resolved_kind = supplier, "supplier"
    elif kind == "customer" and customer:
        party, resolved_kind = customer, "customer"
    elif customer:
        party, resolved_kind = customer, "customer"
    else:
        party, resolved_kind = supplier, "supplier"
    if not party:
        raise HTTPException(404, "Party not found")
    kind = resolved_kind
    # NOTE: Vyapar-imported documents (all 839 invoices / 1822 bills / 532+1032 payments / 8 credit
    # notes / 5 purchase returns, confirmed live) never got a real customer_id/supplier_id/party_id —
    # the importer only wrote a denormalized *_name string. So matching on id alone returns nothing
    # for every legacy record; match on name too (case-insensitive exact) as the primary path, with
    # id kept as an $or arm so any future non-imported document that DOES set the id still matches.
    name = (party.get("name") or "").strip()
    name_rx = {"$regex": f"^{re.escape(name)}$", "$options": "i"} if name else None
    rows = []
    if kind == "customer":
        cust_q = {"$or": [{"customer_id": pid}] + ([{"customer_name": name_rx}] if name_rx else [])}
        pay_q = {"$or": [{"party_id": pid}] + ([{"party_name": name_rx}] if name_rx else [])}
        for inv in await db.invoices.find(cust_q, {"_id": 0}).to_list(5000):
            rows.append({"type": "Sale", "number": inv.get("code"), "date": inv.get("date"),
                         "total": float(inv.get("total", 0) or 0),
                         "balance": float(inv.get("outstanding", inv.get("total", 0)) or 0),
                         "due_date": inv.get("due_date"), "status": inv.get("status"),
                         "doc_type": "invoice", "id": inv.get("id")})
        for cn in await db.credit_notes.find(cust_q, {"_id": 0}).to_list(5000):
            rows.append({"type": "Sale Return", "number": cn.get("code"), "date": cn.get("date"),
                         "total": float(cn.get("total", 0) or 0), "balance": 0,
                         "due_date": None, "status": cn.get("status"),
                         "doc_type": "credit_note", "id": cn.get("id")})
        for p in await db.payments_in.find(pay_q, {"_id": 0}).to_list(5000):
            amt = float(p.get("amount", 0) or 0); alloc = float(p.get("allocated_amount", 0) or 0)
            rows.append({"type": "Payment In", "number": p.get("code"), "date": p.get("date"),
                         "total": amt, "balance": round(amt - alloc, 2),
                         "due_date": None, "status": p.get("status"),
                         "doc_type": "payment_in", "id": p.get("id")})
    else:
        supp_q = {"$or": [{"supplier_id": pid}] + ([{"supplier_name": name_rx}] if name_rx else [])}
        pay_q = {"$or": [{"party_id": pid}] + ([{"party_name": name_rx}] if name_rx else [])}
        for b in await db.vendor_bills.find(supp_q, {"_id": 0}).to_list(5000):
            rows.append({"type": "Purchase", "number": b.get("code"), "date": b.get("date"),
                         "total": float(b.get("total", 0) or 0),
                         "balance": float(b.get("outstanding", b.get("total", 0)) or 0),
                         "due_date": b.get("due_date"), "status": b.get("status"),
                         "doc_type": "vendor_bill", "id": b.get("id")})
        for pr in await db.purchase_returns.find(supp_q, {"_id": 0}).to_list(5000):
            rows.append({"type": "Purchase Return", "number": pr.get("code"), "date": pr.get("date"),
                         "total": float(pr.get("total", 0) or 0), "balance": 0,
                         "due_date": None, "status": pr.get("status"),
                         "doc_type": "purchase_return", "id": pr.get("id")})
        for p in await db.payments_out.find(pay_q, {"_id": 0}).to_list(5000):
            amt = float(p.get("amount", 0) or 0); alloc = float(p.get("allocated_amount", 0) or 0)
            rows.append({"type": "Payment Out", "number": p.get("code"), "date": p.get("date"),
                         "total": amt, "balance": round(amt - alloc, 2),
                         "due_date": None, "status": p.get("status"),
                         "doc_type": "payment_out", "id": p.get("id")})
    rows.sort(key=lambda r: str(r.get("date") or ""), reverse=True)
    return {
        "party": {"id": party.get("id"), "name": party.get("name"), "phone": party.get("phone"),
                  "email": party.get("email"), "gstin": party.get("gstin"), "address": party.get("address"),
                  "contact_person": party.get("contact_person")},
        "kind": kind,
        "transactions": rows,
    }

@api.get("/parties/{pid}/statement")
async def party_statement(pid: str, period: str = "this_year", user=Depends(get_current_user)):
    """Per-party ledger: opening balance + transactions + closing balance."""
    party = await db.customers.find_one({"id": pid}, {"_id": 0}) or await db.suppliers.find_one({"id": pid}, {"_id": 0})
    if not party:
        raise HTTPException(404, "Party not found")
    invoices = await db.invoices.find({"customer_id": pid}, {"_id": 0}).sort("date", 1).to_list(5000)
    pmts = await db.payments_in.find({"party_id": pid}, {"_id": 0}).sort("date", 1).to_list(5000)
    credit_notes = await db.credit_notes.find({"customer_id": pid}, {"_id": 0}).sort("date", 1).to_list(5000) if hasattr(db, "credit_notes") else []
    # Build transaction list with running balance
    txns = []
    for inv in invoices:
        txns.append({"date": inv.get("date"), "type": "Sale", "ref": inv.get("code"), "debit": float(inv.get("total", 0)), "credit": 0})
    for p in pmts:
        txns.append({"date": p.get("date"), "type": "Payment In", "ref": p.get("code"), "debit": 0, "credit": float(p.get("amount", 0))})
    txns.sort(key=lambda t: str(t.get("date", "")))
    running = 0.0
    for t in txns:
        running += t["debit"] - t["credit"]
        t["running"] = round(running, 2)
    return {"party": party, "opening_balance": 0, "transactions": txns, "closing_balance": round(running, 2)}


# ---------------- Proforma Invoice (Phase B.1) ----------------
@api.post("/proforma-invoices")
async def create_proforma(p: ProformaInvoice, user=Depends(require_roles("admin", "accountant", "trial"))):
    doc = p.model_dump()
    doc["code"] = doc.get("code") or await gen_code("PFI", "proforma")
    doc.update(compute_invoice_totals(doc["lines"], doc.get("is_interstate", False), doc.get("round_off", 0),
                                      doc.get("tds", 0), doc.get("extra_charges"), doc.get("tcs", 0)))
    await db.proforma_invoices.insert_one(doc)
    return serialize(doc)

@api.get("/proforma-invoices")
async def list_proforma(user=Depends(get_current_user)):
    return await list_collection(db.proforma_invoices)

@api.put("/proforma-invoices/{pid}")
async def update_proforma(pid: str, p: ProformaInvoice, user=Depends(require_roles("admin", "accountant"))):
    data = p.model_dump(); data.pop("id", None); data.pop("created_at", None)
    data.update(compute_invoice_totals(data["lines"], data.get("is_interstate", False), data.get("round_off", 0),
                                       data.get("tds", 0), data.get("extra_charges"), data.get("tcs", 0)))
    await db.proforma_invoices.update_one({"id": pid}, {"$set": data})
    return {"ok": True}

@api.delete("/proforma-invoices/{pid}")
async def del_proforma(pid: str, user=Depends(require_roles("admin", "manager", "accountant", "ca", "sales"))):
    await db.proforma_invoices.delete_one({"id": pid})
    return {"ok": True}

@api.post("/proforma-invoices/{pid}/convert")
async def convert_proforma(pid: str, user=Depends(require_roles("admin", "accountant", "trial"))):
    pf = await db.proforma_invoices.find_one({"id": pid}, {"_id": 0})
    if not pf: raise HTTPException(404, "Proforma not found")
    if pf.get("status") == "converted": raise HTTPException(400, "Already converted")
    inv_data = {k: v for k, v in pf.items() if k not in ("id", "code", "created_at", "status", "converted_invoice_id", "valid_until")}
    inv_data["status"] = "draft"
    inv = Invoice(**inv_data).model_dump()
    inv["code"] = await gen_code("INV", "invoice")
    inv.update(compute_invoice_totals(inv["lines"], inv.get("is_interstate", False)))
    await db.invoices.insert_one(inv)
    await db.proforma_invoices.update_one({"id": pid}, {"$set": {"status": "converted", "converted_invoice_id": inv["id"]}})
    await write_audit(user.get("name", ""), "proforma_converted", "proforma_invoice", pid, {"invoice_id": inv["id"]})
    return {"ok": True, "invoice_id": inv["id"], "invoice_code": inv["code"]}

@api.get("/proforma-invoices/{pid}/pdf")
async def proforma_pdf(pid: str, user=Depends(get_current_user)):
    pf = await db.proforma_invoices.find_one({"id": pid}, {"_id": 0})
    if not pf: raise HTTPException(404, "Not found")
    company = await get_setting("integrations")
    tpl = await _tpl_for("proforma")
    party_extra = {}
    if pf.get("customer_id"):
        c = await db.customers.find_one({"id": pf["customer_id"]}, {"_id": 0}) or {}
        party_extra = {"address": c.get("address",""), "phone": c.get("phone",""), "gstin": c.get("gstin",""), "state": c.get("state","")}
    doc_meta = {
        "due_date": pf.get("valid_until", ""),
        "place_of_supply": pf.get("place_of_supply", ""),
        "po_number": pf.get("po_number", ""),
        "po_date": pf.get("po_date", ""),
        "purchaser_name": pf.get("purchaser_name", ""),
        "purchaser_phone": pf.get("purchaser_phone", ""),
        "payment_mode": pf.get("payment_mode", ""),
        "is_interstate": bool(pf.get("is_interstate")),
    }
    pdf = _build_doc_pdf("Proforma Invoice", pf.get("code", ""), "To", pf.get("customer_name", ""), str(pf.get("date", ""))[:10],
                         pf.get("lines", []),
                         {"subtotal": pf.get("subtotal", 0), "total": pf.get("total", 0),
                          "charges_total": pf.get("charges_total", 0), "extra_charges": pf.get("extra_charges", []), },
                         gst_breakup={"cgst": pf.get("cgst", 0), "sgst": pf.get("sgst", 0), "igst": pf.get("igst", 0)},
                         company=company, notes=pf.get("notes", ""), tpl=tpl,
                         party_extra=party_extra, doc_meta=doc_meta,
                         copy_label="PROFORMA INVOICE")
    return Response(content=pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{pf.get("code","proforma")}.pdf"'})

# ---------------- Sale Return / Purchase Return (Phase B.2) ----------------
@api.post("/sale-returns")
async def create_sale_return(r: SaleReturn, user=Depends(require_roles("admin", "manager", "accountant", "ca", "trial"))):
    doc = r.model_dump()
    doc["code"] = doc.get("code") or await gen_code("SR", "sale_return")
    subtotal = sum(float(l.get("qty", 0) or 0) * float(l.get("rate", 0) or 0) for l in doc["lines"])
    gst_total = sum(float(l.get("qty", 0) or 0) * float(l.get("rate", 0) or 0) * float(l.get("gst_rate", 0) or 0) / 100 for l in doc["lines"])
    doc["subtotal"] = subtotal; doc["total"] = subtotal + gst_total
    is_interstate = False
    if doc.get("original_invoice_id"):
        orig = await db.invoices.find_one({"id": doc["original_invoice_id"]}, {"_id": 0}) or {}
        is_interstate = bool(orig.get("is_interstate"))
    if is_interstate:
        doc["igst"] = gst_total; doc["cgst"] = 0; doc["sgst"] = 0
    else:
        doc["cgst"] = gst_total / 2; doc["sgst"] = gst_total / 2; doc["igst"] = 0
    if doc.get("restore_inventory"):
        for line in doc["lines"]:
            code = (line.get("item_code") or "").strip()
            if not code: continue
            await db.items.update_one({"code": code}, {"$inc": {"stock": float(line.get("qty", 0) or 0)}})
    cn_doc = {
        "id": new_id(),
        "code": await gen_code("CN", "credit_note"),
        "customer_id": doc.get("customer_id"),
        "customer_name": doc.get("customer_name"),
        "date": doc.get("date"),
        "lines": [{"description": l.get("description"), "qty": l.get("qty"), "rate": l.get("rate"), "gst_rate": l.get("gst_rate")} for l in doc["lines"]],
        "total": doc["total"],
        "cgst": doc.get("cgst"), "sgst": doc.get("sgst"), "igst": doc.get("igst"),
        "notes": f"Auto-generated from Sale Return {doc['code']}",
        "source_doc_id": doc["id"], "source_doc_type": "sale_return",
        "created_at": now_iso(),
    }
    await db.credit_notes.insert_one(cn_doc)
    doc["credit_note_id"] = cn_doc["id"]
    doc["status"] = "issued"
    await db.sale_returns.insert_one(doc)
    await write_audit(user.get("name", ""), "sale_return_created", "sale_return", doc["id"], {"customer": doc.get("customer_name"), "total": doc["total"]})
    return serialize(doc)

@api.get("/sale-returns")
async def list_sale_returns(user=Depends(get_current_user)):
    return await list_collection(db.sale_returns)

@api.delete("/sale-returns/{rid}")
async def del_sale_return(rid: str, user=Depends(require_roles("admin", "manager", "accountant", "ca"))):
    r = await db.sale_returns.find_one({"id": rid}, {"_id": 0})
    if r and r.get("credit_note_id"):
        await db.credit_notes.delete_one({"id": r["credit_note_id"]})
    await db.sale_returns.delete_one({"id": rid})
    return {"ok": True}

@api.post("/purchase-returns")
async def create_purchase_return(r: PurchaseReturn, user=Depends(require_roles("admin", "manager", "accountant", "ca", "trial"))):
    doc = r.model_dump()
    doc["code"] = doc.get("code") or await gen_code("PR", "purchase_return")
    subtotal = sum(float(l.get("qty", 0) or 0) * float(l.get("rate", 0) or 0) for l in doc["lines"])
    gst_total = sum(float(l.get("qty", 0) or 0) * float(l.get("rate", 0) or 0) * float(l.get("gst_rate", 0) or 0) / 100 for l in doc["lines"])
    doc["subtotal"] = subtotal; doc["total"] = subtotal + gst_total
    doc["cgst"] = gst_total / 2; doc["sgst"] = gst_total / 2; doc["igst"] = 0
    if doc.get("reduce_inventory"):
        for line in doc["lines"]:
            code = (line.get("item_code") or "").strip()
            if not code: continue
            await db.items.update_one({"code": code}, {"$inc": {"stock": -float(line.get("qty", 0) or 0)}})
    dn_doc = {
        "id": new_id(),
        "code": await gen_code("DN", "debit_note"),
        "supplier_id": doc.get("supplier_id"),
        "supplier_name": doc.get("supplier_name"),
        "date": doc.get("date"),
        "lines": [{"description": l.get("description"), "qty": l.get("qty"), "rate": l.get("rate"), "gst_rate": l.get("gst_rate")} for l in doc["lines"]],
        "total": doc["total"],
        "notes": f"Auto-generated from Purchase Return {doc['code']}",
        "source_doc_id": doc["id"], "source_doc_type": "purchase_return",
        "created_at": now_iso(),
    }
    await db.debit_notes.insert_one(dn_doc)
    doc["debit_note_id"] = dn_doc["id"]
    doc["status"] = "issued"
    await db.purchase_returns.insert_one(doc)
    await write_audit(user.get("name", ""), "purchase_return_created", "purchase_return", doc["id"], {"supplier": doc.get("supplier_name"), "total": doc["total"]})
    return serialize(doc)

@api.get("/purchase-returns")
async def list_purchase_returns(user=Depends(get_current_user)):
    return await list_collection(db.purchase_returns)

@api.delete("/purchase-returns/{rid}")
async def del_purchase_return(rid: str, user=Depends(require_roles("admin", "manager", "accountant", "ca"))):
    r = await db.purchase_returns.find_one({"id": rid}, {"_id": 0})
    if r and r.get("debit_note_id"):
        await db.debit_notes.delete_one({"id": r["debit_note_id"]})
    await db.purchase_returns.delete_one({"id": rid})
    return {"ok": True}

# ---------------- Universal export (CSV / XLSX) — Phase F ----------------
EXPORT_COLLECTIONS = {
    "invoices": ("invoices", ["code", "date", "customer_name", "total", "status", "po_number"]),
    "proforma-invoices": ("proforma_invoices", ["code", "date", "customer_name", "total", "status"]),
    "quotations": ("quotations", ["code", "date", "customer_name", "total", "status"]),
    "purchase-orders": ("purchase_orders", ["code", "date", "supplier_name", "total", "status"]),
    "vendor-bills": ("vendor_bills", ["code", "date", "supplier_name", "total", "status"]),
    "credit-notes": ("credit_notes", ["code", "date", "customer_name", "total"]),
    "debit-notes": ("debit_notes", ["code", "date", "supplier_name", "total"]),
    "sale-orders": ("sale_orders", ["code", "date", "customer_name", "total", "status"]),
    "delivery-challans": ("delivery_challans", ["code", "date", "customer_name", "total", "status"]),
    "customers": ("customers", ["code", "name", "gstin", "phone", "email", "address"]),
    "suppliers": ("suppliers", ["code", "name", "gstin", "phone", "email", "address"]),
    "items": ("items", ["code", "name", "hsn", "rate", "stock", "reorder_level"]),
    "parts": ("parts", ["part_number", "customer_part_number", "name", "customer_name", "material", "sourcing", "current_revision", "cycle_time_minutes", "weight_kg", "is_active"]),
    "bom": ("bom", ["code", "parent_part_number", "product_name", "bom_type", "revision", "is_active"]),
    "payments-in": ("payments_in", ["code", "date", "party_name", "amount", "payment_type", "status"]),
    "payments-out": ("payments_out", ["code", "date", "party_name", "amount", "payment_type", "status"]),
    "expenses": ("expenses", ["code", "date", "category_name", "party_name", "amount", "paid_amount", "status"]),
    "sale-returns": ("sale_returns", ["code", "date", "customer_name", "total", "original_invoice_code", "status"]),
    "purchase-returns": ("purchase_returns", ["code", "date", "supplier_name", "total", "original_bill_code", "status"]),
}

@api.get("/export/{collection}.{format}")
async def export_collection(collection: str, format: str, q: str = "", date_from: str = "", date_to: str = "", status: str = "", user=Depends(get_current_user)):
    """Export any registered collection as CSV or XLSX. Streams binary back.
    Honors the same filters the list UI shows (search q, date range, status) so a
    download reflects what the user is looking at, not the whole collection."""
    if collection not in EXPORT_COLLECTIONS:
        raise HTTPException(404, f"Unknown collection '{collection}'")
    if format not in ("csv", "xlsx"):
        raise HTTPException(400, "format must be csv or xlsx")
    coll_name, cols = EXPORT_COLLECTIONS[collection]
    rows = await db[coll_name].find({}, {"_id": 0}).sort("created_at", -1).to_list(50000)
    # ---- apply UI filters in-memory (collections vary in shape) ----
    df = (date_from or "").strip()[:10]; dt = (date_to or "").strip()[:10]
    st = (status or "").strip().lower(); ql = (q or "").strip().lower()
    def _keep(r):
        d = str(r.get("date", ""))[:10]
        if df and d and d < df: return False
        if dt and d and d > dt: return False
        if st and str(r.get("status", "")).strip().lower() != st: return False
        if ql:
            hay = " ".join(str(r.get(c, "")) for c in cols).lower()
            if ql not in hay: return False
        return True
    rows = [r for r in rows if _keep(r)]
    if format == "csv":
        import csv as _csv
        buf = io.StringIO()
        w = _csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({c: r.get(c, "") for c in cols})
        return Response(content=buf.getvalue(), media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="{collection}.csv"'})
    # xlsx
    try:
        import openpyxl
        from openpyxl.styles import Font, PatternFill, Alignment
    except ImportError:
        raise HTTPException(500, "openpyxl not available")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = collection[:31]
    # Header row
    ws.append([c.replace("_", " ").title() for c in cols])
    header_fill = PatternFill(start_color="DC2626", end_color="DC2626", fill_type="solid")
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="left", vertical="center")
    for r in rows:
        ws.append([r.get(c, "") for c in cols])
    # Auto-fit-ish: widen columns based on header
    for i, c in enumerate(cols, start=1):
        ws.column_dimensions[openpyxl.utils.get_column_letter(i)].width = max(15, len(c) + 4)
    buf = io.BytesIO()
    wb.save(buf); buf.seek(0)
    return Response(content=buf.getvalue(),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{collection}.xlsx"'})

# ---------------- Global search ----------------
SEARCH_TARGETS = [
    # (collection, type_label, frontend_route, [search_fields], label_field, sub_field)
    ("parts", "Part", "/app/parts", ["part_number", "customer_part_number", "name", "customer_name"], "part_number", "name"),
    ("items", "Item", "/app/inventory", ["sku", "name", "hsn"], "name", "sku"),
    ("customers", "Customer", "/app/customers", ["name", "gstin", "phone", "email"], "name", "gstin"),
    ("suppliers", "Supplier", "/app/suppliers", ["name", "gstin", "phone", "email"], "name", "gstin"),
    ("invoices", "Invoice", "/app/invoices", ["code", "customer_name", "po_number"], "code", "customer_name"),
    ("quotations", "Quotation", "/app/quotations", ["code", "customer_name"], "code", "customer_name"),
    ("work_orders", "Work Order", "/app/work-orders", ["code", "part_name", "part_number", "customer_name"], "code", "part_name"),
    ("purchase_orders", "Purchase Order", "/app/purchase-orders", ["code", "supplier_name"], "code", "supplier_name"),
    ("vendor_bills", "Purchase Bill", "/app/docs/vendor-bills", ["code", "supplier_name"], "code", "supplier_name"),
]

@api.get("/search")
async def global_search(q: str = "", limit: int = 6, user=Depends(get_current_user)):
    """Lightweight cross-collection search for the global header search box."""
    ql = (q or "").strip()
    if len(ql) < 2:
        return {"results": [], "query": ql}
    rx = {"$regex": re.escape(ql), "$options": "i"}
    lim = max(1, min(int(limit or 6), 15))
    results = []
    for coll, type_label, route, fields, label_f, sub_f in SEARCH_TARGETS:
        try:
            docs = await db[coll].find({"$or": [{f: rx} for f in fields]}, {"_id": 0}).limit(lim).to_list(lim)
            for d in docs:
                results.append({
                    "type": type_label, "route": route, "id": d.get("id", ""),
                    "label": str(d.get(label_f) or d.get("name") or d.get("code") or "—"),
                    "sub": str(d.get(sub_f) or ""),
                })
        except Exception:
            continue
    return {"results": results, "query": ql}

# ---------------- BOM Revisions + Drawings (Phase M.2) ----------------
@api.post("/bom/{bid}/revisions")
async def add_bom_revision(bid: str, rev: BOMRevision, user=Depends(require_roles("admin", "manager", "production", "design", "trial"))):
    """Promote a new BOM revision. Snapshots the current lines into the history,
    bumps the active revision label, optionally updates the assembly drawing."""
    bom = await db.boms.find_one({"id": bid}, {"_id": 0})
    if not bom: raise HTTPException(404, "BOM not found")
    rev_doc = rev.model_dump()
    if not rev_doc.get("created_by"):
        rev_doc["created_by"] = user.get("name", "")
    # If caller didn't provide a lines snapshot, capture current BOM lines
    if not rev_doc.get("lines_snapshot"):
        rev_doc["lines_snapshot"] = list(bom.get("lines", []))
    history = bom.get("revision_history", []) + [rev_doc]
    update = {
        "revision_history": history,
        "revision": rev_doc["revision"],
    }
    if rev_doc.get("drawing_pdf_b64"):
        update["drawing_pdf_b64"] = rev_doc["drawing_pdf_b64"]
        update["drawing_filename"] = rev_doc.get("drawing_filename", "")
    await db.boms.update_one({"id": bid}, {"$set": update})
    await write_audit(user.get("name", ""), "bom_revision_added", "bom", bid,
                      {"code": bom.get("code"), "revision": rev_doc["revision"], "reason": rev_doc.get("change_reason")})
    return {"ok": True, "revision": rev_doc["revision"]}

@api.get("/bom/{bid}/drawing")
async def download_bom_drawing(bid: str, revision: Optional[str] = None, user=Depends(get_current_user)):
    """Stream the BOM's assembly drawing PDF (current or a specific historical revision)."""
    bom = await db.boms.find_one({"id": bid}, {"_id": 0})
    if not bom: raise HTTPException(404, "BOM not found")
    if revision:
        rev = next((r for r in bom.get("revision_history", []) if r.get("revision") == revision), None)
        if not rev: raise HTTPException(404, f"Revision {revision} not found")
        b64 = rev.get("drawing_pdf_b64", "")
        filename = rev.get("drawing_filename") or f"{bom.get('code')}_{revision}.pdf"
    else:
        b64 = bom.get("drawing_pdf_b64", "")
        filename = bom.get("drawing_filename") or f"{bom.get('code')}.pdf"
    if not b64: raise HTTPException(404, "No drawing on file for this BOM/revision")
    try:
        data = base64.b64decode(b64.split(",", 1)[1] if b64.startswith("data:") else b64)
    except Exception:
        raise HTTPException(500, "Failed to decode drawing")
    return Response(content=data, media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{filename}"'})

# ---------------- BOM auto-extraction from uploaded files (Phase M.3b) ----------------
@api.post("/bom/extract")
async def bom_extract(file: UploadFile = File(...), user=Depends(require_roles("admin", "manager", "production", "design", "trial"))):
    """Extract candidate BOM lines from an uploaded file.
    Supports: PDF (assembly drawings with parts list), STEP/STP (CAD component tree),
    XLSX/XLS/CSV (BOM exports from SolidWorks/Solid Edge/any tool).
    Returns a list of candidates the user can tick to add to a BOM."""
    name = (file.filename or "").lower()
    raw = await file.read()
    candidates = []
    notes = []

    if name.endswith(".pdf"):
        try:
            import pdfplumber
            buf = io.BytesIO(raw)
            with pdfplumber.open(buf) as pdf:
                for page_num, page in enumerate(pdf.pages, 1):
                    tables = page.extract_tables() or []
                    for t_idx, table in enumerate(tables):
                        if not table or len(table) < 2: continue
                        header = [str(c or "").strip().lower() for c in table[0]]
                        def col(*aliases):
                            for a in aliases:
                                for i, h in enumerate(header):
                                    if a in h: return i
                            return -1
                        col_no = col("item no", "sno", "sl no", "#", "no.")
                        col_part = col("part no", "part #", "drawing", "part number")
                        col_desc = col("description", "item name", "part name", "name")
                        col_qty = col("qty", "quantity", "qty.")
                        col_mat = col("material", "matl")
                        if col_desc < 0 and col_part < 0:
                            continue
                        for row in table[1:]:
                            if not row or all((c or "").strip() == "" for c in row): continue
                            cells = [str(c or "").strip() for c in row]
                            def get(i): return cells[i] if 0 <= i < len(cells) else ""
                            qty_raw = get(col_qty).replace(",", "")
                            try: qty_val = float(qty_raw) if qty_raw else 1.0
                            except: qty_val = 1.0
                            cand = {
                                "source": f"PDF page {page_num} - table {t_idx + 1}",
                                "part_number": get(col_part),
                                "name": get(col_desc),
                                "qty": qty_val,
                                "uom": "Nos",
                                "material": get(col_mat),
                                "sourcing_guess": "manufactured",
                            }
                            if cand["name"] or cand["part_number"]:
                                candidates.append(cand)
            if not candidates:
                notes.append("No BOM table detected. The PDF may be image-based (scanned) - try uploading the original CAD/Excel BOM, or use AI vision (Phase I.2) once available.")
        except Exception as e:
            raise HTTPException(500, f"PDF parse failed: {e}")

    elif name.endswith(".step") or name.endswith(".stp"):
        try:
            text = raw.decode("utf-8", errors="ignore")
            import re as _re
            seen = set()
            for m in _re.finditer(r"PRODUCT\s*\(\s*'([^']+)'\s*,\s*'([^']*)'", text):
                pname = m.group(1).strip()
                pdesc = m.group(2).strip()
                key = (pname, pdesc)
                if key in seen: continue
                seen.add(key)
                candidates.append({
                    "source": "STEP file - PRODUCT entry",
                    "part_number": pname,
                    "name": pdesc or pname,
                    "qty": 1,
                    "uom": "Nos",
                    "material": "",
                    "sourcing_guess": "manufactured",
                })
            notes.append(f"STEP contained {len(candidates)} unique PRODUCT entries. Note: STEP files don't carry quantities - all defaulted to 1.")
        except Exception as e:
            raise HTTPException(500, f"STEP parse failed: {e}")

    elif name.endswith(".xlsx") or name.endswith(".xls") or name.endswith(".csv"):
        try:
            import pandas as pd
            buf = io.BytesIO(raw)
            if name.endswith(".csv"):
                df = pd.read_csv(buf)
            else:
                df = pd.read_excel(buf)
            cols = [str(c).strip().lower() for c in df.columns]
            def col(*aliases):
                for a in aliases:
                    for i, c in enumerate(cols):
                        if a in c: return df.columns[i]
                return None
            col_part = col("part no", "part #", "part number", "drawing")
            col_desc = col("description", "part name", "item name", "name")
            col_qty = col("qty", "quantity")
            col_mat = col("material", "matl")
            col_unit = col("uom", "unit")
            for _, row in df.iterrows():
                def get(c): return str(row.get(c, "")).strip() if c else ""
                qty_raw = get(col_qty).replace(",", "")
                try: qty_val = float(qty_raw) if qty_raw else 1.0
                except: qty_val = 1.0
                cand = {
                    "source": "Excel/CSV row",
                    "part_number": get(col_part),
                    "name": get(col_desc),
                    "qty": qty_val,
                    "uom": get(col_unit) or "Nos",
                    "material": get(col_mat),
                    "sourcing_guess": "manufactured",
                }
                if cand["name"] or cand["part_number"]:
                    candidates.append(cand)
            notes.append(f"Detected columns mapped: part={col_part}, desc={col_desc}, qty={col_qty}, material={col_mat}")
        except Exception as e:
            raise HTTPException(500, f"Excel/CSV parse failed: {e}")

    elif any(name.endswith(ext) for ext in (".sldprt", ".sldasm", ".par", ".asm", ".ipt", ".prt")):
        return {
            "candidates": [],
            "notes": [
                f"Proprietary CAD format ({name.split('.')[-1].upper()}) - requires the source software to read.",
                "Workaround: open the file in SolidWorks/Solid Edge - File menu - 'Save BOM as Excel' - upload that Excel here.",
                "Direct CAD-API integration is on the Phase E roadmap (SolidWorks PDM / Solid Edge connectors).",
            ],
        }

    else:
        raise HTTPException(400, f"Unsupported file type: {name}. Accepted: PDF, STEP/STP, XLSX/XLS/CSV.")

    return {"candidates": candidates, "notes": notes, "count": len(candidates)}

# ---------------- BOM Hierarchy explosion (Phase M.3) ----------------
@api.get("/bom/by-part/{part_id}")
async def bom_by_part(part_id: str, user=Depends(get_current_user)):
    """Find the active BOM for a given part."""
    bom = await db.boms.find_one({"parent_part_id": part_id, "is_active": True, "is_default": True}, {"_id": 0})
    if not bom:
        bom = await db.boms.find_one({"parent_part_id": part_id, "is_active": True}, {"_id": 0})
    if not bom:
        raise HTTPException(404, "No BOM found for this part")
    return bom

@api.get("/bom/{bid}/explode")
async def bom_explode(bid: str, levels: int = 3, user=Depends(get_current_user)):
    """Recursively flatten a BOM down to `levels` deep.
    Returns a tree of {part, qty, level, sourcing, children: [...]}.
    Useful for full material requirements planning."""
    root = await db.boms.find_one({"id": bid}, {"_id": 0})
    if not root:
        raise HTTPException(404, "BOM not found")

    async def expand(bom: Dict[str, Any], level: int, qty_multiplier: float) -> List[Dict[str, Any]]:
        out = []
        for line in bom.get("lines", []):
            effective_qty = float(line.get("qty", 0) or 0) * qty_multiplier * (1 + float(line.get("scrap_factor_pct", 0) or 0) / 100)
            entry = {
                "level": level,
                "line_seq": bom.get("lines", []).index(line),
                "part_id": line.get("component_part_id") or line.get("item_id"),
                "part_number": line.get("component_part_number") or line.get("item_name"),
                "part_name": line.get("component_part_name") or line.get("item_name"),
                "qty": effective_qty,
                "uom": line.get("uom", "pcs"),
                "scrap_factor_pct": line.get("scrap_factor_pct", 0),
                "sourcing": line.get("sourcing", ""),
                "children": [],
            }
            # If this component itself has a BOM and we haven't exhausted levels, recurse
            if level < levels and line.get("component_part_id"):
                sub_bom = await db.boms.find_one({"parent_part_id": line["component_part_id"], "is_active": True, "is_default": True}, {"_id": 0})
                if not sub_bom:
                    sub_bom = await db.boms.find_one({"parent_part_id": line["component_part_id"], "is_active": True}, {"_id": 0})
                if sub_bom:
                    entry["children"] = await expand(sub_bom, level + 1, effective_qty)
            out.append(entry)
        return out

    tree = await expand(root, 1, 1.0)
    return {
        "bom": {"id": root["id"], "code": root.get("code"), "parent_part_number": root.get("parent_part_number"), "product_name": root.get("product_name"), "revision": root.get("revision")},
        "levels": levels,
        "lines": tree,
    }

# ---------------- Part Master (Phase M.1) ----------------
@api.post("/parts")
async def create_part(p: PartMaster, user=Depends(require_roles("admin", "manager", "production", "design", "trial"))):
    doc = p.model_dump()
    doc["drawing_pdf_b64"] = await _drive_offload(doc.get("drawing_pdf_b64"), doc.get("drawing_filename") or f"{doc.get('part_number','part')}.pdf", "application/pdf", "Drawings")
    doc["step_file_b64"] = await _drive_offload(doc.get("step_file_b64"), doc.get("step_filename") or f"{doc.get('part_number','part')}.step", "application/octet-stream", "STEP Files")
    # Auto-snapshot current files into a revision entry if revision is set
    if doc.get("current_revision") and not doc.get("revisions"):
        rev = {
            "revision": doc["current_revision"],
            "effective_date": doc.get("created_at") or now_iso(),
            "change_reason": "Initial release",
            "drawing_pdf_b64": doc.get("drawing_pdf_b64", ""),
            "step_file_b64": doc.get("step_file_b64", ""),
            "drawing_filename": doc.get("drawing_filename", ""),
            "step_filename": doc.get("step_filename", ""),
            "created_by": user.get("name", ""),
            "notes": "",
        }
        doc["revisions"] = [rev]
    if await db.parts.find_one({"part_number": doc["part_number"]}):
        raise HTTPException(400, f"Part number {doc['part_number']} already exists")
    await db.parts.insert_one(doc)
    await write_audit(user.get("name", ""), "part_created", "part", doc["id"], {"part_number": doc["part_number"]})
    return serialize(doc)

class PartCandidate(BaseModel):
    """Lightweight candidate row from BOM extraction — used by bulk-from-candidates."""
    part_number: Optional[str] = ""
    name: Optional[str] = ""
    description: Optional[str] = ""
    material: Optional[str] = ""
    sourcing_guess: Optional[str] = "manufactured"

@api.post("/parts/bulk-from-candidates")
async def bulk_parts_from_candidates(items: List[PartCandidate], user=Depends(require_roles("admin", "manager", "production", "design", "trial"))):
    """Given a list of extracted candidates (from BOM file extract), match each to an existing Part
    or create a new one. Returns a list mirroring input order with the resolved part_id and status."""
    result = []
    created = 0
    matched = 0
    skipped = 0
    for item in items:
        pn = (item.part_number or "").strip()
        nm = (item.name or item.description or "").strip()
        # Derive a part_number if missing — use sanitized name; fall back to AUTO-<id>
        if not pn:
            if nm:
                pn = "EXT-" + "".join(c if c.isalnum() else "-" for c in nm.upper())[:40].strip("-")
            else:
                pn = "AUTO-" + new_id()[:8].upper()
        if not pn:
            skipped += 1
            result.append({"part_id": "", "part_number": "", "status": "skipped", "reason": "empty"})
            continue
        # Check for existing (case-insensitive match on part_number)
        existing = await db.parts.find_one(
            {"part_number": {"$regex": f"^{re.escape(pn)}$", "$options": "i"}},
            {"_id": 0, "id": 1, "part_number": 1}
        )
        if existing:
            result.append({
                "part_id": existing["id"],
                "part_number": existing["part_number"],
                "status": "matched",
            })
            matched += 1
            continue
        # Create
        doc = {
            "id": new_id(),
            "part_number": pn,
            "customer_part_number": "",
            "name": nm or pn,
            "description": "",
            "customer_id": "",
            "customer_name": "",
            "material": (item.material or ""),
            "material_grade": "",
            "process": [],
            "cycle_time_minutes": 0,
            "weight_kg": 0,
            "raw_material_size": "",
            "raw_material_qty_per_part": 0,
            "inspection_plan": "",
            "critical_dimensions": [],
            "tools_required": [],
            "current_revision": "Rev A",
            "revisions": [],
            "drawing_pdf_b64": "",
            "step_file_b64": "",
            "drawing_filename": "",
            "step_filename": "",
            "sourcing": item.sourcing_guess or "manufactured",
            "is_active": True,
            "notes": f"Auto-created from BOM extraction at {now_iso()}",
            "created_at": now_iso(),
        }
        await db.parts.insert_one(doc)
        result.append({
            "part_id": doc["id"],
            "part_number": pn,
            "status": "created",
        })
        created += 1
    await write_audit(user.get("name", ""), "parts_bulk_from_candidates", "parts", "",
                      {"created": created, "matched": matched, "skipped": skipped, "total": len(items)})
    return {"items": result, "created": created, "matched": matched, "skipped": skipped}

@api.get("/parts")
async def list_parts(customer_id: Optional[str] = None, search: Optional[str] = None, user=Depends(get_current_user)):
    q = {}
    if customer_id: q["customer_id"] = customer_id
    if search:
        q["$or"] = [
            {"part_number": {"$regex": search, "$options": "i"}},
            {"customer_part_number": {"$regex": search, "$options": "i"}},
            {"name": {"$regex": search, "$options": "i"}},
        ]
    return await list_collection(db.parts, q)

@api.get("/parts/{pid}")
async def get_part(pid: str, user=Depends(get_current_user)):
    p = await db.parts.find_one({"id": pid}, {"_id": 0})
    if not p: raise HTTPException(404, "Part not found")
    return p

@api.put("/parts/{pid}")
async def update_part(pid: str, p: PartMaster, user=Depends(require_roles("admin", "manager", "production", "design"))):
    data = p.model_dump(); data.pop("id", None); data.pop("created_at", None)
    data["drawing_pdf_b64"] = await _drive_offload(data.get("drawing_pdf_b64"), data.get("drawing_filename") or f"{data.get('part_number','part')}.pdf", "application/pdf", "Drawings")
    data["step_file_b64"] = await _drive_offload(data.get("step_file_b64"), data.get("step_filename") or f"{data.get('part_number','part')}.step", "application/octet-stream", "STEP Files")
    await db.parts.update_one({"id": pid}, {"$set": data})
    await write_audit(user.get("name", ""), "part_updated", "part", pid, {"part_number": data.get("part_number")})
    return {"ok": True}

@api.delete("/parts/{pid}")
async def delete_part(pid: str, force: bool = False, user=Depends(require_roles("admin", "manager", "design", "production"))):
    """Soft delete by default (is_active=False). Pass ?force=true for permanent removal."""
    if force:
        p = await db.parts.find_one({"id": pid}, {"_id": 0})
        await _recycle("parts", "Part", p, user)
        await db.parts.delete_one({"id": pid})
        await write_audit(user.get("name", ""), "part_deleted_hard", "part", pid,
                          {"part_number": p.get("part_number") if p else "", "name": p.get("name") if p else ""})
        return {"ok": True, "deleted": True}
    await db.parts.update_one({"id": pid}, {"$set": {"is_active": False}})
    await write_audit(user.get("name", ""), "part_deactivated", "part", pid, {})
    return {"ok": True, "soft_deleted": True}

@api.post("/parts/{pid}/revisions")
async def add_part_revision(pid: str, rev: PartRevision, user=Depends(require_roles("admin", "manager", "production", "design", "trial"))):
    """Promote a new revision. Mirrors the new revision's files into the part's current_revision fields."""
    p = await db.parts.find_one({"id": pid}, {"_id": 0})
    if not p: raise HTTPException(404, "Part not found")
    rev_doc = rev.model_dump()
    if not rev_doc.get("created_by"):
        rev_doc["created_by"] = user.get("name", "")
    revisions = p.get("revisions", []) + [rev_doc]
    update = {
        "revisions": revisions,
        "current_revision": rev_doc["revision"],
        "drawing_pdf_b64": rev_doc.get("drawing_pdf_b64") or p.get("drawing_pdf_b64", ""),
        "step_file_b64": rev_doc.get("step_file_b64") or p.get("step_file_b64", ""),
        "drawing_filename": rev_doc.get("drawing_filename") or p.get("drawing_filename", ""),
        "step_filename": rev_doc.get("step_filename") or p.get("step_filename", ""),
    }
    await db.parts.update_one({"id": pid}, {"$set": update})
    await write_audit(user.get("name", ""), "part_revision_added", "part", pid,
                      {"part_number": p.get("part_number"), "revision": rev_doc["revision"], "reason": rev_doc.get("change_reason")})
    return {"ok": True, "revision": rev_doc["revision"]}

@api.get("/parts/{pid}/drawing")
async def download_part_drawing(pid: str, revision: Optional[str] = None, user=Depends(get_current_user)):
    """Stream the drawing PDF (current revision by default, or a specific historical revision)."""
    p = await db.parts.find_one({"id": pid}, {"_id": 0})
    if not p: raise HTTPException(404, "Part not found")
    if revision:
        rev = next((r for r in p.get("revisions", []) if r.get("revision") == revision), None)
        if not rev: raise HTTPException(404, f"Revision {revision} not found")
        b64 = rev.get("drawing_pdf_b64", "")
        filename = rev.get("drawing_filename") or f"{p.get('part_number')}_{revision}.pdf"
    else:
        b64 = p.get("drawing_pdf_b64", "")
        filename = p.get("drawing_filename") or f"{p.get('part_number')}.pdf"
    if not b64: raise HTTPException(404, "No drawing on file for this revision")
    try:
        data = await _resolve_b64_or_drive(b64)
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(500, "Failed to read drawing")
    return Response(content=data, media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{filename}"'})

@api.get("/parts/{pid}/step")
async def download_part_step(pid: str, revision: Optional[str] = None, user=Depends(get_current_user)):
    """Stream the STEP / CAD file (current revision by default, or a specific historical revision)."""
    p = await db.parts.find_one({"id": pid}, {"_id": 0})
    if not p: raise HTTPException(404, "Part not found")
    if revision:
        rev = next((r for r in p.get("revisions", []) if r.get("revision") == revision), None)
        if not rev: raise HTTPException(404, f"Revision {revision} not found")
        b64 = rev.get("step_file_b64", "")
        filename = rev.get("step_filename") or f"{p.get('part_number')}_{revision}.step"
    else:
        b64 = p.get("step_file_b64", "")
        filename = p.get("step_filename") or f"{p.get('part_number')}.step"
    if not b64: raise HTTPException(404, "No STEP/CAD file on file for this revision")
    try:
        data = await _resolve_b64_or_drive(b64)
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(500, "Failed to read STEP file")
    return Response(content=data, media_type="application/step",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})
# ==================== Material States (M.4a) ====================
DEFAULT_MATERIAL_STATES = [
    {"key": "raw",             "name": "Raw Material",     "color": "slate",   "sort_order": 10, "is_system": True, "description": "Material received from supplier, not yet issued."},
    {"key": "wip",             "name": "WIP",              "color": "blue",    "sort_order": 20, "is_system": True, "description": "Issued to shop floor, being machined."},
    {"key": "inspection_hold", "name": "Inspection Hold",  "color": "amber",   "sort_order": 30, "is_system": True, "description": "Off the machine, awaiting QC."},
    {"key": "heat_treatment",  "name": "Heat Treatment",   "color": "amber",   "sort_order": 40, "is_system": True, "description": "Sent out for heat treatment."},
    {"key": "plating",         "name": "Plating",          "color": "amber",   "sort_order": 50, "is_system": True, "description": "Sent out for plating/coating."},
    {"key": "vendor_out",      "name": "Vendor Out",       "color": "amber",   "sort_order": 60, "is_system": True, "description": "Sent for any other vendor job-work."},
    {"key": "fg",              "name": "Finished Goods",   "color": "emerald", "sort_order": 70, "is_system": True, "description": "Passed QC, ready to dispatch."},
    {"key": "rejected",        "name": "Rejected",         "color": "red",     "sort_order": 80, "is_system": True, "description": "Failed QC, on hold for review."},
    {"key": "scrap",           "name": "Scrap",            "color": "red",     "sort_order": 90, "is_system": True, "description": "Written off (cannot recover)."},
]

class MaterialState(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=new_id)
    key: str = ""
    name: str
    description: Optional[str] = ""
    color: str = "slate"
    sort_order: int = 100
    is_active: bool = True
    is_system: bool = False
    created_at: str = Field(default_factory=now_iso)

class MaterialStateMovement(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=new_id)
    item_id: Optional[str] = ""
    item_sku: Optional[str] = ""
    item_name: Optional[str] = ""
    part_id: Optional[str] = ""
    part_number: Optional[str] = ""
    part_name: Optional[str] = ""
    qty: float
    from_state: Optional[str] = ""
    to_state: Optional[str] = ""
    ref_type: Optional[str] = ""
    ref_id: Optional[str] = ""
    ref_code: Optional[str] = ""
    location: Optional[str] = ""
    lot_no: Optional[str] = ""
    note: Optional[str] = ""
    created_by: Optional[str] = ""
    created_at: str = Field(default_factory=now_iso)

async def _seed_material_states_if_needed():
    existing = await db.material_states.count_documents({})
    if existing > 0:
        return
    for s in DEFAULT_MATERIAL_STATES:
        doc = MaterialState(**s).model_dump()
        await db.material_states.insert_one(doc)

def _slugify(text: str) -> str:
    out = (text or "").strip().lower()
    out = "".join(c if c.isalnum() else "_" for c in out)
    while "__" in out:
        out = out.replace("__", "_")
    return out.strip("_")

@api.get("/material-states")
async def list_material_states(user=Depends(get_current_user)):
    await _seed_material_states_if_needed()
    items = await db.material_states.find({}).sort("sort_order", 1).to_list(500)
    return [serialize(s) for s in items]

@api.post("/material-states")
async def create_material_state(s: MaterialState, user=Depends(require_roles("admin", "manager", "production", "trial", "employee"))):
    doc = s.model_dump()
    if not doc.get("key"):
        doc["key"] = _slugify(doc.get("name", ""))
    if not doc.get("key"):
        raise HTTPException(400, "State name required")
    existing = await db.material_states.find_one({"key": doc["key"]})
    if existing:
        raise HTTPException(400, f"State key '{doc['key']}' already exists")
    doc["is_system"] = False
    await db.material_states.insert_one(doc)
    return serialize(doc)

@api.put("/material-states/{sid}")
async def update_material_state(sid: str, s: MaterialState, user=Depends(require_roles("admin", "manager", "production"))):
    existing = await db.material_states.find_one({"id": sid})
    if not existing:
        raise HTTPException(404, "State not found")
    data = s.model_dump()
    data.pop("id", None); data.pop("created_at", None); data.pop("is_system", None); data.pop("key", None)
    await db.material_states.update_one({"id": sid}, {"$set": data})
    updated = await db.material_states.find_one({"id": sid}, {"_id": 0})
    return serialize(updated)

@api.delete("/material-states/{sid}")
async def delete_material_state(sid: str, user=Depends(require_roles("admin", "manager", "production"))):
    existing = await db.material_states.find_one({"id": sid})
    if not existing:
        raise HTTPException(404, "State not found")
    if existing.get("is_system"):
        raise HTTPException(400, "System state cannot be deleted — deactivate instead")
    in_use = await db.material_state_movements.count_documents({
        "$or": [{"from_state": existing["key"]}, {"to_state": existing["key"]}]
    })
    if in_use > 0:
        raise HTTPException(400, f"State '{existing['name']}' used in {in_use} movements — deactivate instead")
    await db.material_states.delete_one({"id": sid})
    return {"ok": True}

async def record_state_movement(*, item_id="", item_sku="", item_name="",
                                 part_id="", part_number="", part_name="",
                                 qty=0, from_state="", to_state="",
                                 ref_type="", ref_id="", ref_code="",
                                 location="", lot_no="", note="", user_email=""):
    if qty is None or float(qty) <= 0:
        raise ValueError("Quantity must be positive")
    if not from_state and not to_state:
        raise ValueError("Movement must have either from_state or to_state")
    if from_state and from_state == to_state:
        raise ValueError("From and To states must differ")
    mv = MaterialStateMovement(
        item_id=item_id, item_sku=item_sku, item_name=item_name,
        part_id=part_id, part_number=part_number, part_name=part_name,
        qty=float(qty), from_state=from_state, to_state=to_state,
        ref_type=ref_type, ref_id=ref_id, ref_code=ref_code,
        location=location, lot_no=lot_no, note=note,
        created_by=user_email,
    )
    doc = mv.model_dump()
    await db.material_state_movements.insert_one(doc)
    return serialize(doc)

@api.post("/material-states/move")
async def post_state_movement(body: MaterialStateMovement, user=Depends(require_roles("admin", "manager", "production", "trial", "employee"))):
    try:
        email = ""
        if isinstance(user, dict):
            email = user.get("email", "")
        else:
            email = getattr(user, "email", "") or ""
        result = await record_state_movement(
            item_id=body.item_id or "", item_sku=body.item_sku or "", item_name=body.item_name or "",
            part_id=body.part_id or "", part_number=body.part_number or "", part_name=body.part_name or "",
            qty=body.qty, from_state=body.from_state or "", to_state=body.to_state or "",
            ref_type=body.ref_type or "", ref_id=body.ref_id or "", ref_code=body.ref_code or "",
            location=body.location or "", lot_no=body.lot_no or "", note=body.note or "",
            user_email=email,
        )
        return result
    except ValueError as e:
        raise HTTPException(400, str(e))

@api.get("/material-states/movements")
async def list_state_movements(item_id: Optional[str] = None, state: Optional[str] = None,
                                ref_type: Optional[str] = None, limit: int = 300,
                                user=Depends(get_current_user)):
    q = {}
    if item_id: q["item_id"] = item_id
    if state:   q["$or"] = [{"from_state": state}, {"to_state": state}]
    if ref_type: q["ref_type"] = ref_type
    moves = await db.material_state_movements.find(q).sort("created_at", -1).to_list(limit)
    return [serialize(m) for m in moves]

@api.get("/material-states/balance")
async def get_state_balances(user=Depends(get_current_user)):
    pipeline = [
        {"$facet": {
            "inward": [
                {"$match": {"to_state": {"$ne": ""}}},
                {"$group": {
                    "_id": {"item_id": "$item_id", "item_sku": "$item_sku", "item_name": "$item_name", "state": "$to_state"},
                    "qty": {"$sum": "$qty"}
                }}
            ],
            "outward": [
                {"$match": {"from_state": {"$ne": ""}}},
                {"$group": {
                    "_id": {"item_id": "$item_id", "item_sku": "$item_sku", "item_name": "$item_name", "state": "$from_state"},
                    "qty": {"$sum": "$qty"}
                }}
            ]
        }}
    ]
    cursor = db.material_state_movements.aggregate(pipeline)
    result = await cursor.to_list(1)
    if not result:
        return []
    def keyof(r):
        m = r["_id"]
        return (m.get("item_id", ""), m.get("item_sku", ""), m.get("item_name", ""), m.get("state", ""))
    inward = {keyof(r): r for r in result[0].get("inward", [])}
    outward = {keyof(r): r for r in result[0].get("outward", [])}
    all_keys = set(inward.keys()) | set(outward.keys())
    balances = []
    for k in all_keys:
        in_qty = inward[k]["qty"] if k in inward else 0
        out_qty = outward[k]["qty"] if k in outward else 0
        net = in_qty - out_qty
        if abs(net) < 0.0001:
            continue
        balances.append({
            "item_id": k[0],
            "item_sku": k[1],
            "item_name": k[2],
            "state": k[3],
            "qty": net
        })
    return balances

@api.get("/material-states/summary")
async def get_state_summary(user=Depends(get_current_user)):
    balances = await get_state_balances(user)
    summary = {}
    for b in balances:
        summary[b["state"]] = summary.get(b["state"], 0) + b["qty"]
    return summary
# ==================== End Material States (M.4a) ====================

# ==================== Party Statement: correct two-sided ledger + date filter + branded exports ====================
# REWRITTEN 2026-08-26. The original party_statement() (still above, route GET /parties/{pid}/statement)
# has three bugs that made every statement wrong, so nothing here calls it any more:
#   1. It matched documents on customer_id/party_id ONLY. Every Vyapar-imported document (all 839
#      invoices, 1822 bills, 532+1032 payments) has NO id field — the importer only wrote the
#      denormalized *_name string. So the ledger came back empty for essentially every party.
#   2. It only ever queried db.invoices + db.payments_in, so suppliers had no ledger at all.
#   3. opening_balance was hardcoded to 0, and credit notes were fetched then never used.
# _party_statement_full() below replaces it, reusing the same name-matching + dual-role party
# resolution that /parties/{pid}/transactions already does correctly.
#
# Sign convention (unchanged from before, matches the frontend's Dr/Cr display):
#   running = debit - credit;  positive => party owes us (Dr);  negative => we owe party (Cr).
#   Customer: sale invoice = debit; payment-in, TDS withheld by them, credit note = credit.
#   Supplier: purchase bill = credit; payment-out, TDS we withheld, purchase return = debit.
# TDS is carried as its own ledger row because a payment document's 'amount' EXCLUDES the TDS
# portion, while _settled_per_invoice/_settled_per_bill count amount + tds_amount as settled.
# Without the TDS row the statement would leave every TDS-deducted document permanently open —
# the same "outstanding till eternity" bug that was fixed for the dashboards.


def _party_stmt_match(pid: str, name: str, id_field: str) -> dict:
    """Mongo query matching a party's documents by id OR by exact (case-insensitive) name.
    Name is the primary path because imported documents carry no ids — see note above."""
    arms = [{id_field: pid}]
    nm = (name or "").strip()
    if nm:
        rx = {"$regex": f"^{re.escape(nm)}$", "$options": "i"}
        arms.append({id_field.replace("_id", "_name"): rx})
    return {"$or": arms}


def _party_stmt_pay_match(pid: str, name: str) -> dict:
    arms = [{"party_id": pid}]
    nm = (name or "").strip()
    if nm:
        arms.append({"party_name": {"$regex": f"^{re.escape(nm)}$", "$options": "i"}})
    return {"$or": arms}


def _pay_tds_total(p: dict) -> float:
    return sum(float(a.get("tds_amount") or 0) for a in (p.get("allocations") or []))


async def _party_statement_full(pid: str, kind: Optional[str] = None) -> dict:
    """Full chronological ledger for one party, both customer and supplier sides.
    'kind' ("customer"/"supplier") disambiguates the 8 real dual-role parties that exist under the
    same id in both collections; without it we fall back to customer-first, same as
    /parties/{pid}/transactions."""
    customer = await db.customers.find_one({"id": pid}, {"_id": 0})
    supplier = await db.suppliers.find_one({"id": pid}, {"_id": 0})
    if kind == "supplier" and supplier:
        party, resolved = supplier, "supplier"
    elif kind == "customer" and customer:
        party, resolved = customer, "customer"
    elif customer:
        party, resolved = customer, "customer"
    else:
        party, resolved = supplier, "supplier"
    if not party:
        raise HTTPException(404, "Party not found")

    name = party.get("name") or ""
    txns = []

    if resolved == "customer":
        q = _party_stmt_match(pid, name, "customer_id")
        pq = _party_stmt_pay_match(pid, name)
        for inv in await db.invoices.find(q, {"_id": 0}).to_list(20000):
            txns.append({"date": inv.get("date"), "type": "Sale", "ref": inv.get("code"),
                         "debit": float(inv.get("total") or 0), "credit": 0.0})
        for cn in await db.credit_notes.find(q, {"_id": 0}).to_list(20000):
            txns.append({"date": cn.get("date"), "type": "Sale Return", "ref": cn.get("code"),
                         "debit": 0.0, "credit": float(cn.get("total") or 0)})
        for p in await db.payments_in.find(pq, {"_id": 0}).to_list(20000):
            txns.append({"date": p.get("date"), "type": "Payment In", "ref": p.get("code"),
                         "debit": 0.0, "credit": float(p.get("amount") or 0)})
            tds = _pay_tds_total(p)
            if tds:
                txns.append({"date": p.get("date"), "type": "TDS Deducted", "ref": p.get("code"),
                             "debit": 0.0, "credit": tds})
    else:
        q = _party_stmt_match(pid, name, "supplier_id")
        pq = _party_stmt_pay_match(pid, name)
        for b in await db.vendor_bills.find(q, {"_id": 0}).to_list(20000):
            txns.append({"date": b.get("date"), "type": "Purchase", "ref": b.get("code"),
                         "debit": 0.0, "credit": float(b.get("total") or 0)})
        for pr in await db.purchase_returns.find(q, {"_id": 0}).to_list(20000):
            txns.append({"date": pr.get("date"), "type": "Purchase Return", "ref": pr.get("code"),
                         "debit": float(pr.get("total") or 0), "credit": 0.0})
        for p in await db.payments_out.find(pq, {"_id": 0}).to_list(20000):
            txns.append({"date": p.get("date"), "type": "Payment Out", "ref": p.get("code"),
                         "debit": float(p.get("amount") or 0), "credit": 0.0})
            tds = _pay_tds_total(p)
            if tds:
                txns.append({"date": p.get("date"), "type": "TDS Deducted", "ref": p.get("code"),
                             "debit": tds, "credit": 0.0})

    # Opening balance carried on the party record by the Vyapar importer. It is stored as a
    # POSITIVE magnitude on both sides (the dashboard adds customers' into receivable and
    # suppliers' into payable), so the supplier side is negated into our signed convention.
    opening = float(party.get("opening_balance") or 0)
    if resolved == "supplier":
        opening = -opening

    txns.sort(key=lambda t: str(t.get("date") or "")[:10])
    running = opening
    for t in txns:
        running += t["debit"] - t["credit"]
        t["running"] = round(running, 2)
    return {"party": party, "kind": resolved, "opening_balance": round(opening, 2),
            "transactions": txns, "closing_balance": round(running, 2)}


def _filter_party_statement(full: dict, date_from: str = "", date_to: str = "") -> dict:
    """Slice a full statement to [date_from, date_to]: roll everything before date_from into a
    recomputed opening balance, then rebuild the running balance for the kept rows."""
    txns = full.get("transactions") or []
    if not date_from and not date_to:
        return full
    opening = float(full.get("opening_balance") or 0)
    kept = []
    for t in txns:
        d = str(t.get("date") or "")[:10]
        if date_from and d < date_from:
            opening += float(t.get("debit") or 0) - float(t.get("credit") or 0)
            continue
        if date_to and d > date_to:
            continue
        kept.append(t)
    running = opening
    out_txns = []
    for t in kept:
        running += float(t.get("debit") or 0) - float(t.get("credit") or 0)
        out_txns.append({**t, "running": round(running, 2)})
    return {"party": full.get("party"), "kind": full.get("kind"),
            "opening_balance": round(opening, 2), "transactions": out_txns,
            "closing_balance": round(running, 2)}


@api.get("/parties/{pid}/statement/filtered")
async def party_statement_filtered(pid: str, date_from: str = "", date_to: str = "",
                                   kind: str = "", user=Depends(get_current_user)):
    full = await _party_statement_full(pid, kind or None)
    return _filter_party_statement(full, date_from, date_to)


async def _stmt_company() -> dict:
    """Company letterhead details, read from Settings > Invoice Template (the same
    'integrations' settings document every other branded PDF uses) rather than hardcoded, so a
    second company deployment prints its own header without a code change."""
    return (await get_setting("integrations")) or {}


def _stmt_company_block(company: dict, style):
    from reportlab.platypus import Paragraph
    name = company.get("company_name") or "Denplex Engineering Company"
    bits = []
    if company.get("company_udyam"):
        bits.append(f"UDYAM Registration Number - {company['company_udyam']}")
    units = company.get("company_units") or []
    if units:
        bits.append(" &nbsp;|&nbsp; ".join(
            f"{u.get('name','')}: {u.get('address','')}".strip(": ") for u in units if u))
    elif company.get("company_address"):
        bits.append(company["company_address"])
    tail = []
    if company.get("company_phone"):
        tail.append(f"Phone: {company['company_phone']}")
    if company.get("company_gstin"):
        tail.append(f"GSTIN: {company['company_gstin']}")
    if company.get("company_state"):
        tail.append(f"State: {company['company_state']}")
    if tail:
        bits.append(" &nbsp;|&nbsp; ".join(tail))
    return Paragraph(f"<b>{name}</b><br/>" + "<br/>".join(bits), style)


def _party_stmt_pdf(stmt: dict, company: dict, date_from: str = "", date_to: str = "") -> bytes:
    from reportlab.lib.pagesizes import A4
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, Image
    from reportlab.lib import colors
    from reportlab.lib.units import mm
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, topMargin=14 * mm, bottomMargin=16 * mm,
                            leftMargin=16 * mm, rightMargin=16 * mm)
    ss = getSampleStyleSheet()
    el = []
    small = ParagraphStyle("PartyStmtCompany", parent=ss["Normal"], fontSize=8, leading=10,
                           textColor=colors.HexColor("#1A1A1A"))
    company_block = _stmt_company_block(company, small)
    logo_path = ROOT_DIR / "logo.png"
    if logo_path.exists():
        header_t = Table([[Image(str(logo_path), width=16 * mm, height=16 * mm), company_block]],
                         colWidths=[20 * mm, 158 * mm])
        header_t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                                      ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                      ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
        el.append(header_t)
    else:
        el.append(company_block)
    el.append(Spacer(1, 5 * mm))
    party = stmt.get("party") or {}
    el.append(Paragraph("<b>Account Statement</b>", ss["Title"]))
    period_line = f"{date_from or 'Beginning'} to {date_to or 'Today'}"
    label = "Supplier" if stmt.get("kind") == "supplier" else "Customer"
    el.append(Paragraph(
        f"<b>{party.get('name','')}</b> &nbsp; {party.get('gstin','') or ''} &nbsp;({label})"
        f"<br/>Period: {period_line}", ss["Normal"]))
    el.append(Spacer(1, 4 * mm))

    def _bal(v):
        v = float(v or 0)
        return f"{abs(v):,.2f} {'Dr' if v > 0 else ('Cr' if v < 0 else '')}".strip()

    sum_t = Table([["Opening Balance", _bal(stmt.get("opening_balance"))],
                   ["Closing Balance", _bal(stmt.get("closing_balance"))]],
                  colWidths=[40 * mm, 45 * mm])
    sum_t.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 9),
                               ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                               ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold")]))
    el.append(sum_t)
    el.append(Spacer(1, 5 * mm))
    rows = [["#", "Date", "Type", "Reference", "Debit", "Credit", "Balance"]]
    for i, t in enumerate(stmt.get("transactions") or [], 1):
        rows.append([str(i), str(t.get("date", ""))[:10], t.get("type", ""), t.get("ref", "") or "-",
                     f"{t['debit']:,.2f}" if t.get("debit") else "",
                     f"{t['credit']:,.2f}" if t.get("credit") else "",
                     _bal(t.get("running", 0))])
    tbl = Table(rows, colWidths=[8 * mm, 20 * mm, 26 * mm, 32 * mm, 26 * mm, 26 * mm, 32 * mm],
                repeatRows=1)
    tbl.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 8),
                             ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                             ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f1f5f9")),
                             ("ALIGN", (4, 0), (6, -1), "RIGHT"),
                             ("LINEBELOW", (0, 0), (-1, -1), 0.25, colors.HexColor("#e2e8f0")),
                             ("TOPPADDING", (0, 0), (-1, -1), 3),
                             ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
    el.append(tbl)
    el.append(Spacer(1, 5 * mm))
    el.append(Paragraph("Computed live from posted documents — "
                        f"{company.get('company_name') or 'Denplex Engineering Company'}", ss["Italic"]))
    doc.build(el)
    buf.seek(0)
    return buf.getvalue()


def _party_stmt_xlsx(stmt: dict, company: dict, date_from: str = "", date_to: str = "") -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font
    wb = Workbook()
    ws = wb.active
    ws.title = "Statement"
    party = stmt.get("party") or {}
    label = "Supplier" if stmt.get("kind") == "supplier" else "Customer"
    ws["A1"] = company.get("company_name") or "Denplex Engineering Company"
    ws["A1"].font = Font(bold=True, size=14)
    ws["A2"] = f"Account Statement — {party.get('name','')} ({label})"
    ws["A2"].font = Font(bold=True, size=11)
    ws["A3"] = f"Period: {date_from or 'Beginning'} to {date_to or 'Today'}"
    ws["A3"].font = Font(size=9, color="888888")
    ws["A5"] = "Opening Balance"
    ws["B5"] = stmt.get("opening_balance", 0)
    ws["A5"].font = Font(bold=True)
    ws["A6"] = "Closing Balance"
    ws["B6"] = stmt.get("closing_balance", 0)
    ws["A6"].font = Font(bold=True)
    r = 8
    for c, h in enumerate(["#", "Date", "Type", "Reference", "Debit", "Credit", "Balance"], 1):
        ws.cell(r, c, h).font = Font(bold=True)
    r += 1
    for i, t in enumerate(stmt.get("transactions") or [], 1):
        ws.cell(r, 1, i)
        ws.cell(r, 2, str(t.get("date", ""))[:10])
        ws.cell(r, 3, t.get("type", ""))
        ws.cell(r, 4, t.get("ref", "") or "")
        ws.cell(r, 5, t.get("debit") or None)
        ws.cell(r, 6, t.get("credit") or None)
        ws.cell(r, 7, t.get("running", 0))
        r += 1
    for col, w in zip("ABCDEFG", [5, 12, 16, 22, 14, 14, 14]):
        ws.column_dimensions[col].width = w
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf.getvalue()


def _stmt_filename(stmt: dict, ext: str) -> str:
    nm = ((stmt.get("party") or {}).get("name") or "statement")
    nm = re.sub(r"[^A-Za-z0-9._-]+", "-", nm).strip("-") or "statement"
    return f"Statement-{nm}.{ext}"


@api.get("/parties/{pid}/statement/pdf")
async def party_statement_pdf(pid: str, date_from: str = "", date_to: str = "", kind: str = "",
                              user=Depends(get_current_user)):
    sliced = _filter_party_statement(await _party_statement_full(pid, kind or None), date_from, date_to)
    pdf_bytes = _party_stmt_pdf(sliced, await _stmt_company(), date_from, date_to)
    return Response(content=pdf_bytes, media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{_stmt_filename(sliced, "pdf")}"'})


@api.get("/parties/{pid}/statement/xlsx")
async def party_statement_xlsx(pid: str, date_from: str = "", date_to: str = "", kind: str = "",
                               user=Depends(get_current_user)):
    sliced = _filter_party_statement(await _party_statement_full(pid, kind or None), date_from, date_to)
    xlsx_bytes = _party_stmt_xlsx(sliced, await _stmt_company(), date_from, date_to)
    return Response(content=xlsx_bytes,
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{_stmt_filename(sliced, "xlsx")}"'})


@api.get("/parties/{pid}/statement/csv")
async def party_statement_csv(pid: str, date_from: str = "", date_to: str = "", kind: str = "",
                              user=Depends(get_current_user)):
    sliced = _filter_party_statement(await _party_statement_full(pid, kind or None), date_from, date_to)
    company = await _stmt_company()
    party = sliced.get("party") or {}
    sbuf = io.StringIO()
    w = csv.writer(sbuf)
    w.writerow([company.get("company_name") or "Denplex Engineering Company"])
    w.writerow([f"Account Statement - {party.get('name','')}"
                f" ({'Supplier' if sliced.get('kind') == 'supplier' else 'Customer'})"])
    w.writerow([f"Period: {date_from or 'Beginning'} to {date_to or 'Today'}"])
    w.writerow([])
    w.writerow(["Opening Balance", sliced.get("opening_balance", 0)])
    w.writerow(["Closing Balance", sliced.get("closing_balance", 0)])
    w.writerow([])
    w.writerow(["#", "Date", "Type", "Reference", "Debit", "Credit", "Balance"])
    for i, t in enumerate(sliced.get("transactions") or [], 1):
        w.writerow([i, str(t.get("date", ""))[:10], t.get("type", ""), t.get("ref", "") or "",
                    t.get("debit") or "", t.get("credit") or "", t.get("running", 0)])
    return Response(content=sbuf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{_stmt_filename(sliced, "csv")}"'})
# ==================== End Party Statement exports ====================


# ==================== Database indexes ====================
# Until 2026-08-26 this codebase created ZERO indexes, so every query — including the
# find_one({"id": ...}) that runs on almost every request — was a full collection scan against
# 3,935 items / 1,822 vendor bills / 839 invoices. These cover the fields actually filtered on:
# document lookups by id/code, party lookups by id/name (the statement + ledger endpoints), and
# date sorting. Index creation is idempotent, so this is safe to re-run on every boot, and the
# whole thing is wrapped so a single bad index can never stop the app from starting.
_INDEX_PLAN = {
    "marketing_events":  [["id"], ["channel", "at"], ["at"]],
    "leads":             [["id"], ["external_id"], ["created_at"]],
    "customers":         [["id"], ["name"]],
    "suppliers":         [["id"], ["name"]],
    "invoices":          [["id"], ["code"], ["customer_id"], ["customer_name"], ["date"], ["status"]],
    "vendor_bills":      [["id"], ["code"], ["supplier_id"], ["supplier_name"], ["date"], ["status"]],
    "credit_notes":      [["id"], ["customer_id"], ["customer_name"], ["date"]],
    "purchase_returns":  [["id"], ["supplier_id"], ["supplier_name"], ["date"]],
    "payments_in":       [["id"], ["party_id"], ["party_name"], ["date"]],
    "payments_out":      [["id"], ["party_id"], ["party_name"], ["date"]],
    "expenses":          [["id"], ["date"]],
    "items":             [["id"], ["sku"], ["name"]],
    "movements":         [["id"], ["item_id"], ["date"]],
    "stock_adjustments": [["id"], ["item_id"], ["date"]],
    "quotations":        [["id"], ["code"], ["customer_id"], ["date"], ["drive_file_id"], ["source"]],
    "purchase_orders":   [["id"], ["code"], ["supplier_id"], ["date"]],
    "sale_orders":       [["id"], ["code"], ["date"]],
    "delivery_challans": [["id"], ["code"], ["date"]],
    "proforma_invoices": [["id"], ["code"], ["date"]],
    "work_orders":       [["id"], ["code"], ["status"]],
    "parts":             [["id"], ["part_no"]],
    "documents":         [["id"], ["linked_to"], ["category"]],
    "register_entries":  [["template_id"], ["date"]],
    "registers":         [["id"], ["department"]],
    "iso_documents":     [["id"], ["department"], ["status"]],
    "users":             [["id"], ["email"]],
    # GET /audit-logs sorts by created_at, but this was indexed on "at" - a field the collection
    # doesn't have - so every call was a full scan plus an in-memory sort. It is why that endpoint
    # timed out on 2026-09-22.
    "audit_logs":        [["created_at"], ["action"]],
    "recycle_bin":       [["id"], ["deleted_at"]],
    "fin_accounts":      [["id"]],
    "instruments":       [["id"], ["due_date"]],
}


@app.on_event("startup")
async def _ensure_indexes():
    created = failed = 0
    # Rate-limit counters expire themselves. Without this TTL the collection grows one document
    # per IP per bucket forever, and a stale counter would keep blocking a caller whose window
    # has long since passed.
    try:
        await db.rate_limits.create_index("expires_at", expireAfterSeconds=0)
    except Exception as e:
        logging.warning("rate_limits TTL index failed: %s", e)
    for coll, specs in _INDEX_PLAN.items():
        for spec in specs:
            try:
                await db[coll].create_index([(f, 1) for f in spec])
                created += 1
            except Exception as e:  # never let an index problem block startup
                failed += 1
                logging.warning("index %s.%s failed: %s", coll, "_".join(spec), e)
    logging.info("index check complete: %d ensured, %d failed", created, failed)
# ==================== End Database indexes ====================

# ==================== Repair: re-link orphaned payment allocations ====================
# Added 2026-08-29. Background: _do_import_sqlite writes documents with
# update_one({...}, {"$setOnInsert": doc}, upsert=True). On a re-import an already-present
# invoice/bill is left completely untouched, so it KEEPS its original id -- but the importer had
# already recorded the freshly minted doc["id"] in txn_to_doc, and payment allocations are built
# from txn_to_doc. Every re-run therefore pointed that run's allocations at UUIDs that were never
# stored. Measured live on 2026-08-29: 151 payment-in allocations (Rs 79,81,161.81, 12 parties)
# and 254 payment-out allocations (Rs 39,14,446.34, 81 parties) were dangling, which left the
# corresponding invoices/bills looking unpaid and overstated receivable by roughly Rs 80 lakh.
# The importer itself is fixed separately (it now reads the id back after upserting); this
# endpoint repairs the allocations already written.
#
# Matching is deliberately conservative -- an allocation is only re-pointed when it resolves to
# exactly ONE document:
#   1. same document_code + same party name (case-insensitive)
#   2. if several match, the one whose total equals the allocation amount exactly
#      (Vyapar reuses reference numbers across financial years -- e.g. three different Bectochem
#      invoices are all numbered "134" -- so code alone is not unique)
#   3. if still several, the one dated on/before the payment date, latest first
# Anything that stays ambiguous, or matches nothing, is reported and left untouched.
# Verified against live data before deployment: all 405 dangling allocations resolved uniquely,
# 0 ambiguous, 0 unmatched.


def _relink_norm(code):
    """Strip a financial-year prefix and zero padding off a document number so the same document
    matches whether or not the code backfill has run yet.

      2627/066 -> 66        FY26-27/101 -> 101        66 -> 66

    Everything up to and including the last non-digit character is removed, then leading zeros
    go. A wholly numeric code is left alone (a slash-less prefix like "222300" cannot be split
    safely, so those simply fall back to exact matching rather than risk a wrong link).

    Why this exists: payment allocations store the document_code as it was at import time. When
    the code backfill rewrote 134 to 2627/134, an exact-match lookup stopped finding anything and
    405 dangling allocations would have become unrepairable. Normalising both sides makes the
    re-link independent of when the backfill runs."""
    c = (code or "").strip()
    if not c:
        return ""
    cut = -1
    for i, ch in enumerate(c):
        if not ch.isdigit():
            cut = i
    tail = c[cut + 1:] if cut >= 0 else c
    stripped = tail.lstrip("0")
    return stripped or tail or c


def _relink_key(code, party):
    return f"{(code or '').strip()}|{(party or '').strip().lower()}"


def _relink_keys(code, party):
    """Both the exact and the prefix-stripped key, so an index or lookup covers either form."""
    keys = [_relink_key(code, party)]
    norm = _relink_norm(code)
    if norm and norm != (code or "").strip():
        keys.append(_relink_key(norm, party))
    return keys


def _relink_pick(cands, alloc_amount, pay_date):
    """Return the single best candidate document, or None if it stays ambiguous."""
    if len(cands) == 1:
        return cands[0]
    exact = [d for d in cands if abs(float(d.get("total") or 0) - float(alloc_amount or 0)) < 1.0]
    if len(exact) == 1:
        return exact[0]
    pool = exact or cands
    before = [d for d in pool if str(d.get("date") or "")[:10] <= str(pay_date or "9999-12-31")[:10]]
    if len(before) == 1:
        return before[0]
    if before:
        before.sort(key=lambda d: str(d.get("date") or "")[:10], reverse=True)
        newest = str(before[0].get("date") or "")[:10]
        if sum(1 for d in before if str(d.get("date") or "")[:10] == newest) == 1:
            return before[0]
    return None


@api.post("/integrations/repair/relink-allocations")
async def relink_allocations(dry_run: bool = True, limit_report: int = 40,
                             user=Depends(require_roles("admin"))):
    """Re-point payment allocations whose document_id no longer resolves. Defaults to a dry run:
    nothing is written unless dry_run=false is passed explicitly."""
    invoices = await db.invoices.find({}, {"_id": 0, "id": 1, "code": 1, "customer_name": 1,
                                           "total": 1, "date": 1}).to_list(50000)
    bills = await db.vendor_bills.find({}, {"_id": 0, "id": 1, "code": 1, "supplier_name": 1,
                                            "total": 1, "date": 1}).to_list(50000)
    inv_ids = {d["id"] for d in invoices if d.get("id")}
    bill_ids = {d["id"] for d in bills if d.get("id")}
    inv_idx, bill_idx = {}, {}
    # Index each document under BOTH its exact code and its prefix-stripped form, so a lookup
    # succeeds whether the allocation holds "134" or "2627/134".
    for d in invoices:
        for k in _relink_keys(d.get("code"), d.get("customer_name")):
            inv_idx.setdefault(k, []).append(d)
    for d in bills:
        for k in _relink_keys(d.get("code"), d.get("supplier_name")):
            bill_idx.setdefault(k, []).append(d)

    report = {"dry_run": dry_run, "payments_in": {}, "payments_out": {}, "changes": [],
              "unresolved": []}
    touched_invoices, touched_bills = set(), set()

    for is_in, coll, ids, idx, side in (
            (True, db.payments_in, inv_ids, inv_idx, "payments_in"),
            (False, db.payments_out, bill_ids, bill_idx, "payments_out")):
        stats = {"payments_scanned": 0, "allocations": 0, "dangling": 0, "relinked": 0,
                 "ambiguous": 0, "unmatched": 0, "amount_relinked": 0.0}
        pays = await coll.find({}, {"_id": 0}).to_list(50000)
        for p in pays:
            stats["payments_scanned"] += 1
            allocs = p.get("allocations") or []
            if not allocs:
                continue
            changed = False
            new_allocs = []
            for a in allocs:
                stats["allocations"] += 1
                did = a.get("document_id")
                if did in ids:
                    new_allocs.append(a)
                    continue
                stats["dangling"] += 1
                # Gather candidates under both the exact and the prefix-stripped key, then let a
                # TRUE exact code match win outright. Without this preference, normalisation can
                # drag an unrelated document into the pool and turn a clean single match into a
                # false ambiguity - it did exactly that on 2026-09-01 for two Muratech bills,
                # where allocation code "00079/2223" normalises to "2223" and pulled in a second
                # bill, leaving 2 of 405 allocations unrepairable.
                _alloc_code = (a.get("document_code") or "").strip()
                _pool, _seen_ids = [], set()
                for _k in _relink_keys(_alloc_code, p.get("party_name")):
                    for _d in idx.get(_k, []):
                        if _d["id"] not in _seen_ids:
                            _seen_ids.add(_d["id"]); _pool.append(_d)
                _exact = [_d for _d in _pool if (_d.get("code") or "").strip() == _alloc_code]
                cands = _exact if _exact else _pool
                pick = _relink_pick(cands, a.get("amount"), p.get("date")) if cands else None
                if not pick:
                    if cands:
                        stats["ambiguous"] += 1
                    else:
                        stats["unmatched"] += 1
                    if len(report["unresolved"]) < limit_report:
                        report["unresolved"].append({
                            "side": side, "payment_code": p.get("code"),
                            "party": p.get("party_name"), "document_code": a.get("document_code"),
                            "amount": a.get("amount"), "candidates": len(cands)})
                    new_allocs.append(a)
                    continue
                stats["relinked"] += 1
                stats["amount_relinked"] += float(a.get("amount") or 0)
                if len(report["changes"]) < limit_report:
                    report["changes"].append({
                        "side": side, "payment_code": p.get("code"), "party": p.get("party_name"),
                        "document_code": a.get("document_code"), "amount": a.get("amount"),
                        "old_document_id": did, "new_document_id": pick["id"],
                        "matched_total": pick.get("total"), "matched_date": pick.get("date")})
                new_allocs.append({**a, "document_id": pick["id"]})
                (touched_invoices if is_in else touched_bills).add(pick["id"])
                changed = True
            if changed and not dry_run:
                await coll.update_one({"id": p["id"]}, {"$set": {"allocations": new_allocs}})
        stats["amount_relinked"] = round(stats["amount_relinked"], 2)
        report[side] = stats

    if not dry_run:
        await _refresh_invoice_paid_status(list(touched_invoices))
        await _refresh_bill_paid_status(list(touched_bills))
        report["documents_restatused"] = {"invoices": len(touched_invoices),
                                          "bills": len(touched_bills)}
    else:
        report["would_restatus"] = {"invoices": len(touched_invoices), "bills": len(touched_bills)}
    report["note"] = ("Dry run - nothing was written. Re-run with dry_run=false to apply."
                      if dry_run else "Applied.")
    return report
# ==================== End repair: re-link orphaned payment allocations ====================


# ---------------- App config ----------------
app.include_router(api)
app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    # Default to the real front-end origins instead of '*' - with allow_credentials=True a
    # wildcard means any site on the internet can call this API with a signed-in user's token.
    # Override via the CORS_ORIGINS env var (comma-separated) when a new domain is added.
    allow_origins=[o.strip() for o in os.environ.get(
        'CORS_ORIGINS',
        'https://erp.denplex.co,https://www.denplex.co,https://denplex-erp.vercel.app'
    ).split(',') if o.strip()],
    allow_methods=["*"],
    allow_headers=["*"],
)
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)
# httpx logs every request URL at INFO, and Graph API URLs carry access tokens and the
# app secret as query parameters. Keep those keys out of the Railway logs.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

@app.on_event("shutdown")
async def shutdown_db_client():
    client.close()
