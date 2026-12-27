"""Win32 Display Export pixel-probe highlight detector for DCS C-130J CNI-MU.

When the user enables Display Export mode (100% Integrity Check safe), DCS
renders small C-130J-only viewports (``C130J_PILOT_CNI`` and
``C130J_COPILOT_CNI``) at the lower-right of ``Viewports.Center``. This module:

1. Safely parses the active DCS MonitorSetup Lua file to resolve viewport
   pixel rectangles relative to the DCS client area.
2. Uses zero-dependency ``ctypes`` Win32 GDI (``BitBlt`` + 32-bit top-down
   ``DIBSection``) to capture only the exported CNI strips, skipping occluded,
   minimized, dim, or non-black frames so it never produces false proofs.
3. Maps ``cni_pages.json`` element coordinates onto the exported pixels using
   the exact ``CNI_MU/definitions.lua`` glyph metrics, classifying:
   - Inverted green highlight boxes (including multi-line and multi-active
     groups such as ``LEG_DETAIL_2`` ``WP TRANS``).
   - Comparative multi-option size-only toggles (e.g. ``POWER_UP`` NAV DB,
     ``PERF_INIT_CRZ`` ``CAS/TAS/GS``).
   - Single-element (``pair``) size-only toggles via high-res cap-height
     (when ``height >= 140``), temporal self-comparison across GUID swaps
     (works at ``120×80``), and an initial same-page pixel best guess.
4. Requires 2 consecutive agreeing captures (after a short settle delay) before
   committing a concrete ``"display_pixel"`` proof to ``HighlightTracker``.
"""

from __future__ import annotations

import ast
import asyncio
import logging
import operator
import re
import statistics
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from backend.config import (
    DEFAULT_DISPLAY_EXPORT_POLL_MS,
    DEFAULT_DISPLAY_EXPORT_SETTLE_MS,
    RuntimeSettings,
)
from backend.dcs_manager import (
    MONITOR_SETUP_DIR_REL,
    get_active_monitor_setup_name,
    is_display_export_installed,
)
from backend.protocol import format_display_text
from backend.schema import AlignedItem, CompiledElement, CompiledPage

logger = logging.getLogger(__name__)

# Schema normalization constants matching tools/build_schema.py.
SCHEMA_WIDTH_M = 0.104
SCHEMA_Y_TOP_M = 0.0320
SCHEMA_Y_BOTTOM_M = -0.0410
SCHEMA_Y_NORM_MIN = 0.055
SCHEMA_Y_NORM_MAX = 0.945

# Empirically calibrated effective display span inside the exported viewport.
# Derived from live DCS C-130J CNI_PILOT / CNI_COPILOT viewport captures.
EFF_W_M = 0.1095
EFF_H_M = 0.0780

# Exact glyph dimensions in meters from CNI_MU/definitions.lua.
_FNT_BASE = 0.0058
_FNT_RATIO = 0.68
_FNT_SMALL = 0.0063 * 0.9 * 0.85  # 0.0048195 m
FONT_METRICS_M: dict[str, tuple[float, float]] = {
    "large": (_FNT_BASE, _FNT_BASE * _FNT_RATIO),
    "small": (_FNT_SMALL, _FNT_SMALL * (_FNT_RATIO + 0.15)),
    "small0": (_FNT_SMALL, _FNT_SMALL * _FNT_RATIO),
}

# Minimum viewport height (px) where direct pixel cap-height measurement is reliable.
HIGH_RES_HEIGHT_THRESHOLD = 140

# Require 2 agreeing captures spaced at least this far apart to lock a proof.
CONSENSUS_REQUIRED_VOTES = 2
MIN_VOTE_SPACING_SEC = 0.05

# Safe AST binary/unary operator tables for MonitorSetup arithmetic evaluation.
_BIN_OPS: dict[type[ast.operator], Callable[[float, float], float]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
}
_UNARY_OPS: dict[type[ast.unaryop], Callable[[float], float]] = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}

_LUA_BLOCK_COMMENT_RE = re.compile(r"--\[\[.*?\]\]", re.DOTALL)
_LUA_LINE_COMMENT_RE = re.compile(r"--[^\r\n]*")
_LUA_ASSIGN_RE = re.compile(
    r"(?:^|[\s;])(?:local\s+)?([A-Za-z_][A-Za-z0-9_.]*)\s*=\s*",
)
_VIEWPORT_KEYS = {
    "C130J_PILOT_CNI": "pilot",
    "C130J_COPILOT_CNI": "copilot",
}


@dataclass(frozen=True)
class ViewportRect:
    """Axis-aligned pixel rectangle."""

    x: int
    y: int
    width: int
    height: int

    @property
    def right(self) -> int:
        """Exclusive right edge coordinate."""
        return self.x + self.width

    @property
    def bottom(self) -> int:
        """Exclusive bottom edge coordinate."""
        return self.y + self.height


@dataclass
class CapturedStrip:
    """Precomputed green-excess and background-brightness maps for a capture."""

    width: int
    height: int
    green_excess: bytes
    max_rb: bytes

    @classmethod
    def from_bgra(cls, width: int, height: int, bgra: bytes | bytearray) -> CapturedStrip:
        """Build a ``CapturedStrip`` from a top-down 32-bit BGRA pixel buffer.

        Args:
            width: Image width in pixels.
            height: Image height in pixels.
            bgra: Raw BGRA buffer of length ``width * height * 4``.

        Returns:
            Populated ``CapturedStrip`` instance.
        """
        n_px = width * height
        g_ex = bytearray(n_px)
        m_rb = bytearray(n_px)
        for i in range(n_px):
            off = i * 4
            b = bgra[off]
            g = bgra[off + 1]
            r = bgra[off + 2]
            rb = r if r >= b else b
            m_rb[i] = rb
            diff = g - rb
            g_ex[i] = diff if diff > 0 else 0
        return cls(width=width, height=height, green_excess=bytes(g_ex), max_rb=bytes(m_rb))

    @classmethod
    def from_rgb(cls, width: int, height: int, rgb: bytes | bytearray) -> CapturedStrip:
        """Build a ``CapturedStrip`` from a top-down 24-bit RGB pixel buffer.

        Args:
            width: Image width in pixels.
            height: Image height in pixels.
            rgb: Raw RGB buffer of length ``width * height * 3``.

        Returns:
            Populated ``CapturedStrip`` instance.
        """
        n_px = width * height
        g_ex = bytearray(n_px)
        m_rb = bytearray(n_px)
        for i in range(n_px):
            off = i * 3
            r = rgb[off]
            g = rgb[off + 1]
            b = rgb[off + 2]
            rb = r if r >= b else b
            m_rb[i] = rb
            diff = g - rb
            g_ex[i] = diff if diff > 0 else 0
        return cls(width=width, height=height, green_excess=bytes(g_ex), max_rb=bytes(m_rb))

    def crop(self, rect: ViewportRect) -> CapturedStrip:
        """Extract a sub-rectangle as a standalone ``CapturedStrip``.

        Args:
            rect: Sub-rectangle relative to this strip's origin.

        Returns:
            Cropped ``CapturedStrip``.
        """
        x0 = max(0, min(self.width, rect.x))
        y0 = max(0, min(self.height, rect.y))
        x1 = max(x0, min(self.width, rect.right))
        y1 = max(y0, min(self.height, rect.bottom))
        cw = x1 - x0
        ch = y1 - y0
        g_out = bytearray(cw * ch)
        rb_out = bytearray(cw * ch)
        src_w = self.width
        for row in range(ch):
            s_start = (y0 + row) * src_w + x0
            d_start = row * cw
            g_out[d_start : d_start + cw] = self.green_excess[s_start : s_start + cw]
            rb_out[d_start : d_start + cw] = self.max_rb[s_start : s_start + cw]
        return CapturedStrip(width=cw, height=ch, green_excess=bytes(g_out), max_rb=bytes(rb_out))


@dataclass(frozen=True)
class ElementBox:
    """Clamped pixel bounding box of one rendered CNI-MU text string."""

    x0: int
    y0: int
    x1: int
    y1: int
    vis_chars: int


@dataclass(frozen=True)
class BoxMetrics:
    """Green-signal measurements extracted from a single ``ElementBox``."""

    mean_g: float
    sum_g: float
    energy_per_char: float
    fill_ratio: float
    top_band_ratio: float
    cap_height_px: float | None
    peak_g: float


@dataclass(frozen=True)
class ProbeGroupOutcome:
    """Classification output for one toggle group on a single captured frame."""

    group_id: str
    kind: str
    proven: bool
    active_idxs: set[int] | None
    guess_idx: int | None
    signature: tuple[str, ...]
    # Populated when temporal self-comparison proves both GUIDs of a size-only pair.
    pair_both_guids: tuple[str, str] | None = None  # (on_guid, off_guid)


@dataclass
class FrameProbeReport:
    """Result of capturing and analyzing one seat's exported CNI-MU viewport."""

    status: str  # "ok" | "occluded" | "unreadable" | "disabled"
    outcomes: list[ProbeGroupOutcome] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Safe MonitorSetup Lua viewport parser
# ---------------------------------------------------------------------------


def _strip_lua_comments(text: str) -> str:
    """Remove Lua block and line comments from MonitorSetup source text."""
    no_block = _LUA_BLOCK_COMMENT_RE.sub("", text)
    return _LUA_LINE_COMMENT_RE.sub("", no_block)


def _extract_balanced_braces(text: str, open_idx: int) -> tuple[str, int] | None:
    """Extract the inner content of a balanced ``{ ... }`` Lua table literal.

    Args:
        text: Source text containing a ``'{'`` at ``open_idx``.
        open_idx: Index of the opening brace.

    Returns:
        Tuple ``(inner_text, close_idx)`` or ``None`` if unbalanced.
    """
    if open_idx >= len(text) or text[open_idx] != "{":
        return None
    depth = 0
    for i in range(open_idx, len(text)):
        ch = text[i]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[open_idx + 1 : i], i
    return None


def _eval_arithmetic_expr(expr: str, env: dict[str, float]) -> float | None:
    """Safely evaluate a Lua arithmetic expression using Python's AST.

    Supports numbers, parentheses, ``+ - * / //``, and dotted variable names
    present in ``env`` (e.g. ``screen.width``, ``Viewports.Center.height``).

    Args:
        expr: Arithmetic expression string.
        env: Dictionary of resolved scalar variable names.

    Returns:
        Evaluated numeric value, or ``None`` if the expression is unsupported.
    """
    # Normalize dotted names into unique identifier keys so ast.parse handles them cleanly.
    cleaned = expr.strip().rstrip(";,").strip()
    if not cleaned:
        return None

    name_map: dict[str, float] = {}
    counter = 0

    def _replace_ident(match: re.Match[str]) -> str:
        nonlocal counter
        ident = match.group(0)
        if ident not in env:
            return ident
        alias = f"__v{counter}"
        counter += 1
        name_map[alias] = env[ident]
        return alias

    safe_expr = re.sub(r"[A-Za-z_][A-Za-z0-9_.]*", _replace_ident, cleaned)
    try:
        tree = ast.parse(safe_expr, mode="eval")
    except SyntaxError:
        return None

    def _eval(node: ast.AST) -> float:
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return float(node.value)
        if isinstance(node, ast.Name) and node.id in name_map:
            return name_map[node.id]
        if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPS:
            return _UNARY_OPS[type(node.op)](_eval(node.operand))
        if isinstance(node, ast.BinOp) and type(node.op) in _BIN_OPS:
            right = _eval(node.right)
            if isinstance(node.op, (ast.Div, ast.FloorDiv)) and right == 0:
                raise ZeroDivisionError
            return _BIN_OPS[type(node.op)](_eval(node.left), right)
        raise ValueError("Unsupported AST node")

    try:
        return _eval(tree.body)
    except (ValueError, ZeroDivisionError):
        return None


def _parse_rect_fields(table_body: str, env: dict[str, float]) -> ViewportRect | None:
    """Parse ``x``, ``y``, ``width``, ``height`` fields from a Lua table body.

    Args:
        table_body: Text inside ``{ ... }``.
        env: Currently resolved scalar variables.

    Returns:
        ``ViewportRect`` if all 4 fields evaluate cleanly, else ``None``.
    """
    vals: dict[str, float] = {}
    for field_match in re.finditer(r"\b(x|y|width|height)\s*=\s*([^;,\r\n}]+)", table_body):
        key = field_match.group(1)
        val = _eval_arithmetic_expr(field_match.group(2), env)
        if val is not None:
            vals[key] = val
    if not all(k in vals for k in ("x", "y", "width", "height")):
        return None
    w = int(round(vals["width"]))
    h = int(round(vals["height"]))
    if w <= 0 or h <= 0:
        return None
    return ViewportRect(
        x=int(round(vals["x"])),
        y=int(round(vals["y"])),
        width=w,
        height=h,
    )


_SCREEN_GUARD_IF_RE = re.compile(
    r"\bif\b[^\n]*?\bscreen\.width\s*>=\s*(\d+)\s+and\s+screen\.height\s*>=\s*(\d+)\s+then\b"
)
_LUA_BLOCK_TOKEN_RE = re.compile(r"\b(?:if|do|function|end)\b")


def _prune_inactive_screen_guards(lua_text: str, screen_w: int, screen_h: int) -> str:
    """Remove ``if screen.width >= W and screen.height >= H then ... end`` blocks when too small.

    Mirrors DCS's runtime evaluation so MonitorSetup files containing guarded
    Virtual Display overrides parse as inactive (empty) when VDD is switched off.

    Args:
        lua_text: Comment-stripped MonitorSetup Lua source.
        screen_w: Active DCS client width in physical pixels.
        screen_h: Active DCS client height in physical pixels.

    Returns:
        Lua source with any unsatisfied screen-size guard blocks removed.
    """
    pieces: list[str] = []
    pos = 0
    while pos < len(lua_text):
        match = _SCREEN_GUARD_IF_RE.search(lua_text, pos)
        if match is None:
            pieces.append(lua_text[pos:])
            break
        req_w = int(match.group(1))
        req_h = int(match.group(2))
        if screen_w >= req_w and screen_h >= req_h:
            pieces.append(lua_text[pos : match.end()])
            pos = match.end()
            continue

        # Walk nested Lua block openers/closers to find the matching `end`.
        depth = 1
        end_pos = len(lua_text)
        for tok in _LUA_BLOCK_TOKEN_RE.finditer(lua_text, match.end()):
            word = tok.group(0)
            if word == "end":
                depth -= 1
                if depth == 0:
                    end_pos = tok.end()
                    break
            else:
                depth += 1

        pieces.append(lua_text[pos : match.start()])
        pos = end_pos

    return "".join(pieces)


def parse_monitor_setup_viewports(
    lua_text: str,
    screen_w: int,
    screen_h: int,
) -> dict[str, ViewportRect]:
    """Safely parse ``C130J_PILOT_CNI`` and ``C130J_COPILOT_CNI`` viewport rects.

    Handles both our injected ``do ... end`` block (referencing ``__main``,
    ``__w``, ``__h``, ``__y``) and custom user-written MonitorSetup tables with
    literal coordinates or ``screen.width`` / ``Viewports.Center`` arithmetic.

    Args:
        lua_text: Raw text of the active MonitorSetup ``.lua`` file.
        screen_w: Active DCS client width in physical pixels.
        screen_h: Active DCS client height in physical pixels.

    Returns:
        Mapping of seat name (``"pilot"`` / ``"copilot"``) to client-relative
        ``ViewportRect`` instances.
    """
    if screen_w <= 0 or screen_h <= 0:
        return {}

    cleaned = _strip_lua_comments(lua_text)
    cleaned = _prune_inactive_screen_guards(cleaned, screen_w, screen_h)
    env: dict[str, float] = {
        "screen.width": float(screen_w),
        "screen.height": float(screen_h),
        "screen.aspect": float(screen_w) / float(screen_h),
        # Default Center to full client rect in case a custom file omits it.
        "Viewports.Center.x": 0.0,
        "Viewports.Center.y": 0.0,
        "Viewports.Center.width": float(screen_w),
        "Viewports.Center.height": float(screen_h),
    }

    # First pass: extract Viewports.Center if explicitly declared.
    vp_match = re.search(r"\bViewports\s*=\s*\{", cleaned)
    if vp_match:
        vp_tbl = _extract_balanced_braces(cleaned, vp_match.end() - 1)
        if vp_tbl is not None:
            center_match = re.search(r"\bCenter\s*=\s*\{", vp_tbl[0])
            if center_match:
                c_tbl = _extract_balanced_braces(vp_tbl[0], center_match.end() - 1)
                if c_tbl is not None:
                    c_rect = _parse_rect_fields(c_tbl[0], env)
                    if c_rect is not None:
                        env["Viewports.Center.x"] = float(c_rect.x)
                        env["Viewports.Center.y"] = float(c_rect.y)
                        env["Viewports.Center.width"] = float(c_rect.width)
                        env["Viewports.Center.height"] = float(c_rect.height)

    # Also support direct assignment `Viewports.Center = { ... }`.
    direct_center = re.search(r"\bViewports\.Center\s*=\s*\{", cleaned)
    if direct_center:
        c_tbl = _extract_balanced_braces(cleaned, direct_center.end() - 1)
        if c_tbl is not None:
            c_rect = _parse_rect_fields(c_tbl[0], env)
            if c_rect is not None:
                env["Viewports.Center.x"] = float(c_rect.x)
                env["Viewports.Center.y"] = float(c_rect.y)
                env["Viewports.Center.width"] = float(c_rect.width)
                env["Viewports.Center.height"] = float(c_rect.height)

    result: dict[str, ViewportRect] = {}
    pos = 0
    while pos < len(cleaned):
        m = _LUA_ASSIGN_RE.search(cleaned, pos)
        if m is None:
            break
        var_name = m.group(1)
        rhs_start = m.end()
        pos = rhs_start

        # Alias `local __main = (Viewports and Viewports.Center) or { ... }`.
        if var_name == "__main" and "Viewports.Center" in cleaned[rhs_start : rhs_start + 80]:
            env["__main.x"] = env["Viewports.Center.x"]
            env["__main.y"] = env["Viewports.Center.y"]
            env["__main.width"] = env["Viewports.Center.width"]
            env["__main.height"] = env["Viewports.Center.height"]
            continue

        # Table literal assignment.
        if rhs_start < len(cleaned) and cleaned[rhs_start] == "{":
            tbl = _extract_balanced_braces(cleaned, rhs_start)
            if tbl is not None:
                body, close_idx = tbl
                pos = close_idx + 1
                if var_name in _VIEWPORT_KEYS:
                    rect = _parse_rect_fields(body, env)
                    if rect is not None:
                        result[_VIEWPORT_KEYS[var_name]] = rect
                elif var_name not in ("Viewports",):
                    rect = _parse_rect_fields(body, env)
                    if rect is not None:
                        env[f"{var_name}.x"] = float(rect.x)
                        env[f"{var_name}.y"] = float(rect.y)
                        env[f"{var_name}.width"] = float(rect.width)
                        env[f"{var_name}.height"] = float(rect.height)
            continue

        # Scalar local assignment (e.g. __w = 120, __h = 80, __y = ...).
        if var_name.startswith("__"):
            line_end = cleaned.find("\n", rhs_start)
            semi_end = cleaned.find(";", rhs_start)
            ends = [idx for idx in (line_end, semi_end) if idx >= 0]
            rhs_end = min(ends) if ends else len(cleaned)
            val = _eval_arithmetic_expr(cleaned[rhs_start:rhs_end], env)
            if val is not None:
                env[var_name] = val
            pos = rhs_end

    return result


# ---------------------------------------------------------------------------
# Win32 screen capture & occlusion guard (zero extra dependencies)
# ---------------------------------------------------------------------------


class Win32DcsCapturer:
    """Captures small regions of the DCS client window using Win32 GDI."""

    def __init__(self) -> None:
        """Bind Win32 API signatures on Windows; no-op on other platforms."""
        self._available = sys.platform == "win32"
        if not self._available:
            return
        import ctypes
        from ctypes import wintypes

        self._ctypes = ctypes
        self._wintypes = wintypes
        self._user32 = ctypes.windll.user32
        self._gdi32 = ctypes.windll.gdi32

        # Explicit 64-bit-safe argtypes/restypes avoid pointer truncation on x64 Windows.
        self._user32.GetDC.argtypes = [wintypes.HWND]
        self._user32.GetDC.restype = wintypes.HDC
        self._user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
        self._user32.ReleaseDC.restype = ctypes.c_int
        self._user32.IsWindowVisible.argtypes = [wintypes.HWND]
        self._user32.IsWindowVisible.restype = wintypes.BOOL
        self._user32.IsIconic.argtypes = [wintypes.HWND]
        self._user32.IsIconic.restype = wintypes.BOOL
        self._user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        self._user32.GetClientRect.restype = wintypes.BOOL
        self._user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
        self._user32.ClientToScreen.restype = wintypes.BOOL
        self._user32.WindowFromPoint.argtypes = [wintypes.POINT]
        self._user32.WindowFromPoint.restype = wintypes.HWND
        self._user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        self._user32.GetAncestor.restype = wintypes.HWND
        self._user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        self._user32.GetWindowThreadProcessId.restype = wintypes.DWORD
        self._user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        self._user32.GetClassNameW.restype = ctypes.c_int

        self._gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
        self._gdi32.CreateCompatibleDC.restype = wintypes.HDC
        self._gdi32.DeleteDC.argtypes = [wintypes.HDC]
        self._gdi32.DeleteDC.restype = wintypes.BOOL
        self._gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
        self._gdi32.SelectObject.restype = wintypes.HGDIOBJ
        self._gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
        self._gdi32.DeleteObject.restype = wintypes.BOOL
        self._gdi32.BitBlt.argtypes = [
            wintypes.HDC,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.HDC,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.DWORD,
        ]
        self._gdi32.BitBlt.restype = wintypes.BOOL
        self._gdi32.CreateDIBSection.argtypes = [
            wintypes.HDC,
            ctypes.c_void_p,
            wintypes.UINT,
            ctypes.POINTER(ctypes.c_void_p),
            wintypes.HANDLE,
            wintypes.DWORD,
        ]
        self._gdi32.CreateDIBSection.restype = wintypes.HBITMAP
        self._gdi32.GdiFlush.argtypes = []
        self._gdi32.GdiFlush.restype = wintypes.BOOL

    def find_dcs_client_rect(self) -> tuple[int, int, ViewportRect] | None:
        """Locate the visible, non-minimized DCS window and its physical client rect.

        Returns:
            Tuple ``(hwnd, pid, ViewportRect(screen_x, screen_y, client_w, client_h))``
            or ``None`` if DCS is closed or minimized.
        """
        if not self._available:
            return None
        ctypes = self._ctypes
        wintypes = self._wintypes
        found: list[tuple[int, int, ViewportRect]] = []

        enum_proc_t = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def _cb(hwnd: int, _lparam: int) -> bool:
            if not self._user32.IsWindowVisible(hwnd) or self._user32.IsIconic(hwnd):
                return True
            cls_buf = ctypes.create_unicode_buffer(64)
            self._user32.GetClassNameW(hwnd, cls_buf, 64)
            if cls_buf.value != "DCS":
                return True
            rc = wintypes.RECT()
            if not self._user32.GetClientRect(hwnd, ctypes.byref(rc)):
                return True
            cw = rc.right - rc.left
            ch = rc.bottom - rc.top
            if cw < 100 or ch < 100:
                return True
            pt = wintypes.POINT(0, 0)
            if not self._user32.ClientToScreen(hwnd, ctypes.byref(pt)):
                return True
            pid = wintypes.DWORD(0)
            self._user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            found.append((int(hwnd), int(pid.value), ViewportRect(pt.x, pt.y, cw, ch)))
            return False

        self._user32.EnumWindows(enum_proc_t(_cb), 0)
        return found[0] if found else None

    def is_rect_occluded(self, screen_rect: ViewportRect, dcs_pid: int) -> bool:
        """Return True if another window covers any of 5 sample points inside ``screen_rect``.

        Args:
            screen_rect: Target strip rectangle in virtual-desktop physical pixels.
            dcs_pid: Owning process ID of the DCS window.

        Returns:
            ``True`` when occluded or outside visible window ownership, ``False`` if clear.
        """
        if not self._available:
            return True
        ctypes = self._ctypes
        wintypes = self._wintypes
        ga_root = 2

        inset = max(1, min(4, screen_rect.width // 6, screen_rect.height // 6))
        pts = (
            (screen_rect.x + inset, screen_rect.y + inset),
            (screen_rect.right - 1 - inset, screen_rect.y + inset),
            (screen_rect.x + inset, screen_rect.bottom - 1 - inset),
            (screen_rect.right - 1 - inset, screen_rect.bottom - 1 - inset),
            (screen_rect.x + screen_rect.width // 2, screen_rect.y + screen_rect.height // 2),
        )
        for px, py in pts:
            hit_hwnd = self._user32.WindowFromPoint(wintypes.POINT(px, py))
            if not hit_hwnd:
                return True
            root_hwnd = self._user32.GetAncestor(hit_hwnd, ga_root) or hit_hwnd
            hit_pid = wintypes.DWORD(0)
            self._user32.GetWindowThreadProcessId(root_hwnd, ctypes.byref(hit_pid))
            if int(hit_pid.value) != dcs_pid:
                return True
        return False

    def capture_rect_bgra(self, screen_rect: ViewportRect) -> bytes | None:
        """Grab ``screen_rect`` pixels from the screen DC as raw top-down 32-bit BGRA.

        Args:
            screen_rect: Rectangle in physical virtual-desktop pixel coordinates.

        Returns:
            Raw BGRA byte buffer of length ``width * height * 4``, or ``None`` if capture fails.
        """
        if not self._available or screen_rect.width <= 0 or screen_rect.height <= 0:
            return None
        ctypes = self._ctypes
        wintypes = self._wintypes
        srccopy = 0x00CC0020
        dib_rgb_colors = 0

        class _BitmapInfoHeader(ctypes.Structure):
            _fields_ = [
                ("biSize", wintypes.DWORD),
                ("biWidth", ctypes.c_long),
                ("biHeight", ctypes.c_long),
                ("biPlanes", wintypes.WORD),
                ("biBitCount", wintypes.WORD),
                ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD),
                ("biXPelsPerMeter", ctypes.c_long),
                ("biYPelsPerMeter", ctypes.c_long),
                ("biClrUsed", wintypes.DWORD),
                ("biClrImportant", wintypes.DWORD),
            ]

        class _BitmapInfo(ctypes.Structure):
            _fields_ = [
                ("bmiHeader", _BitmapInfoHeader),
                ("bmiColors", wintypes.DWORD * 3),
            ]

        w, h = screen_rect.width, screen_rect.height
        screen_dc = self._user32.GetDC(None)
        if not screen_dc:
            return None
        mem_dc = None
        h_bmp = None
        old_obj = None
        try:
            mem_dc = self._gdi32.CreateCompatibleDC(screen_dc)
            if not mem_dc:
                return None

            bmi = _BitmapInfo()
            bmi.bmiHeader.biSize = ctypes.sizeof(_BitmapInfoHeader)
            bmi.bmiHeader.biWidth = w
            bmi.bmiHeader.biHeight = -h  # Negative height requests top-down rows.
            bmi.bmiHeader.biPlanes = 1
            bmi.bmiHeader.biBitCount = 32
            bmi.bmiHeader.biCompression = 0  # BI_RGB

            bits_ptr = ctypes.c_void_p()
            h_bmp = self._gdi32.CreateDIBSection(
                mem_dc, ctypes.byref(bmi), dib_rgb_colors, ctypes.byref(bits_ptr), None, 0
            )
            if not h_bmp or not bits_ptr.value:
                return None

            old_obj = self._gdi32.SelectObject(mem_dc, h_bmp)
            ok = self._gdi32.BitBlt(
                mem_dc, 0, 0, w, h, screen_dc, screen_rect.x, screen_rect.y, srccopy
            )
            if not ok:
                return None
            self._gdi32.GdiFlush()
            return ctypes.string_at(bits_ptr.value, w * h * 4)
        finally:
            if mem_dc and old_obj:
                self._gdi32.SelectObject(mem_dc, old_obj)
            if h_bmp:
                self._gdi32.DeleteObject(h_bmp)
            if mem_dc:
                self._gdi32.DeleteDC(mem_dc)
            self._user32.ReleaseDC(None, screen_dc)

    def capture_rect(self, screen_rect: ViewportRect) -> CapturedStrip | None:
        """Grab ``screen_rect`` pixels from the screen DC into a ``CapturedStrip``.

        Args:
            screen_rect: Rectangle in physical virtual-desktop pixel coordinates.

        Returns:
            Captured strip or ``None`` if Win32 capture fails.
        """
        raw = self.capture_rect_bgra(screen_rect)
        if raw is None:
            return None
        return CapturedStrip.from_bgra(screen_rect.width, screen_rect.height, raw)


# ---------------------------------------------------------------------------
# Coordinate projection & adaptive pixel classifiers
# ---------------------------------------------------------------------------


def schema_to_meters(schema_x: float, schema_y: float) -> tuple[float, float]:
    """Invert ``tools/build_schema.py`` normalization back to DCS meters.

    Args:
        schema_x: Normalized X coordinate in ``[0..1]``.
        schema_y: Normalized Y coordinate in ``[0..1]``.

    Returns:
        Tuple ``(x_m, y_m)`` in ``CNI_MU/definitions.lua`` meter coordinates.
    """
    x_m = (schema_x - 0.5) * SCHEMA_WIDTH_M
    ratio = (schema_y - SCHEMA_Y_NORM_MIN) / (SCHEMA_Y_NORM_MAX - SCHEMA_Y_NORM_MIN)
    y_m = SCHEMA_Y_TOP_M - ratio * (SCHEMA_Y_TOP_M - SCHEMA_Y_BOTTOM_M)
    return x_m, y_m


def element_to_box(
    el_x: float,
    el_y: float,
    align: str,
    font: str,
    text: str,
    vp_w: int,
    vp_h: int,
) -> ElementBox:
    """Compute the clamped pixel bounding box of a rendered CNI-MU text element.

    Args:
        el_x: Schema normalized X anchor.
        el_y: Schema normalized Y anchor.
        align: Alignment prefix (``"Left"``, ``"Center"``, or ``"Right"``).
        font: Font class (``"large"``, ``"small"``, or ``"small0"``).
        text: Actual runtime text (leading/trailing spaces affect box position).
        vp_w: Exported viewport width in pixels.
        vp_h: Exported viewport height in pixels.

    Returns:
        Pixel bounding box ``ElementBox``.
    """
    x_m, y_m = schema_to_meters(el_x, el_y)
    h_m, adv_m = FONT_METRICS_M.get(font, FONT_METRICS_M["large"])

    # Trim only the non-rendering side so leading/trailing alignment spaces preserve offset.
    n_total = len(text)
    if n_total == 0:
        return ElementBox(0, 0, 0, 0, 0)

    lead_spaces = n_total - len(text.lstrip(" "))
    trail_spaces = n_total - len(text.rstrip(" "))
    vis_chars = max(1, n_total - lead_spaces - trail_spaces)

    total_w_m = n_total * adv_m
    align_l = align.lower()
    if align_l.startswith("center"):
        x0_m = x_m - total_w_m * 0.5 + lead_spaces * adv_m
        x1_m = x_m + total_w_m * 0.5 - trail_spaces * adv_m
    elif align_l.startswith("right"):
        x1_m = x_m - trail_spaces * adv_m
        x0_m = x_m - total_w_m + lead_spaces * adv_m
    else:
        x0_m = x_m + lead_spaces * adv_m
        x1_m = x_m + total_w_m - trail_spaces * adv_m

    u0 = 0.5 + x0_m / EFF_W_M
    u1 = 0.5 + x1_m / EFF_W_M
    v_bot = 0.5 - y_m / EFF_H_M
    v_top = 0.5 - (y_m + h_m) / EFF_H_M

    # Use floor/ceil for tight coverage at low resolutions without dropping edge strokes.
    x0 = max(0, min(vp_w, int(u0 * vp_w)))
    x1 = max(x0, min(vp_w, int(u1 * vp_w + 0.999)))
    y0 = max(0, min(vp_h, int(v_top * vp_h)))
    y1 = max(y0, min(vp_h, int(v_bot * vp_h + 0.999)))
    return ElementBox(x0=x0, y0=y0, x1=x1, y1=y1, vis_chars=vis_chars)


def _pick_variant_el(page: CompiledPage, seqs: list[int], prefer_suffix: str | None = None) -> CompiledElement | None:
    """Select the best schema variant element for one option role."""
    cands = [page.elements[s] for s in seqs if s < len(page.elements)]
    if not cands:
        return None
    if prefer_suffix:
        for el in cands:
            if any(c.endswith(prefer_suffix) for c in el.controllers):
                return el
    return cands[0]


def _measure_box(
    strip: CapturedStrip,
    box: ElementBox,
    active_thresh: float,
    measure_cap_height: bool,
) -> BoxMetrics:
    """Measure adaptive green statistics inside ``box``.

    Args:
        strip: Captured viewport strip.
        box: Target element pixel box.
        active_thresh: Green-excess threshold for fill and cap-height checks.
        measure_cap_height: Whether to compute vertical pixel span (high-res only).

    Returns:
        ``BoxMetrics`` describing the box's signal intensity and geometry.
    """
    bw = box.x1 - box.x0
    bh = box.y1 - box.y0
    if bw <= 0 or bh <= 0 or box.vis_chars <= 0:
        return BoxMetrics(0.0, 0.0, 0.0, 0.0, 0.0, None, 0.0)

    w = strip.width
    g_buf = strip.green_excess
    sum_g = 0
    lit_px = 0
    peak_g = 0
    top_rows = max(1, (bh + 3) // 4)
    top_sum = 0
    row_has_ink: list[bool] = []

    for row_idx in range(bh):
        y = box.y0 + row_idx
        row_off = y * w
        row_peak = 0
        row_lit = 0
        for x in range(box.x0, box.x1):
            v = g_buf[row_off + x]
            sum_g += v
            if v > peak_g:
                peak_g = v
            if v > row_peak:
                row_peak = v
            if v >= active_thresh:
                lit_px += 1
                row_lit += 1
            if row_idx < top_rows:
                top_sum += v
        if measure_cap_height:
            row_has_ink.append(row_lit > 0 or row_peak >= active_thresh)

    area = bw * bh
    mean_g = sum_g / area
    fill_ratio = lit_px / area
    top_band_ratio = (top_sum / sum_g) if sum_g > 0 else 0.0

    cap_h: float | None = None
    if measure_cap_height and row_has_ink:
        ink_rows = [idx for idx, present in enumerate(row_has_ink) if present]
        if ink_rows:
            cap_h = float(ink_rows[-1] - ink_rows[0] + 1)

    return BoxMetrics(
        mean_g=mean_g,
        sum_g=float(sum_g),
        energy_per_char=sum_g / box.vis_chars,
        fill_ratio=fill_ratio,
        top_band_ratio=top_band_ratio,
        cap_height_px=cap_h,
        peak_g=float(peak_g),
    )


def check_viewport_readable(strip: CapturedStrip) -> tuple[bool, float, float]:
    """Verify the viewport shows a live black-background CNI display.

    Rejects black/off screens, loading screens, menus, and non-black occlusion
    so downstream classifiers never emit false proofs.

    Args:
        strip: Captured single-seat viewport strip.

    Returns:
        Tuple ``(readable, peak_g, bg_g_median)``.
    """
    n_px = strip.width * strip.height
    if n_px < 100:
        return False, 0.0, 0.0

    # Sample background coarsely for speed (every ~4 pixels).
    step = max(1, n_px // 2400)
    bg_g_samples = strip.green_excess[::step]
    bg_rb_samples = strip.max_rb[::step]
    bg_g_med = float(statistics.median(bg_g_samples))
    bg_rb_med = float(statistics.median(bg_rb_samples))

    if bg_g_med > 5.0 or bg_rb_med > 15.0:
        return False, 0.0, bg_g_med

    # Average top ~0.5% brightest green-excess pixels (at least 8 pixels).
    top_k = max(8, n_px // 200)
    sorted_g = sorted(strip.green_excess, reverse=True)
    peak_g = sum(sorted_g[:top_k]) / top_k
    if peak_g < 8.0:
        return False, peak_g, bg_g_med

    return True, peak_g, bg_g_med


@dataclass
class _PairSizeObservation:
    """Running brightness-normalized energy history for one GUID of a size-only pair."""

    norm_energy: float
    top_band_ratio: float
    samples: int = 1


class ViewportPixelAnalyzer:
    """Stateless-per-frame classifier plus lightweight temporal size-pair memory."""

    def __init__(self) -> None:
        """Initialize per-seat observation memory for single-element size-only pairs."""
        # Map (seat, page_name, group_id) -> { guid: _PairSizeObservation }
        self._pair_obs: dict[tuple[str, str, str], dict[str, _PairSizeObservation]] = {}

    def clear_page(self, seat: str, page_name: str) -> None:
        """Forget temporal size observations for ``(seat, page_name)`` on page rebuild."""
        self._pair_obs = {
            k: v for k, v in self._pair_obs.items() if not (k[0] == seat and k[1] == page_name)
        }

    def clear_all(self) -> None:
        """Clear all stored temporal size observations."""
        self._pair_obs.clear()

    def analyze_frame(
        self,
        seat: str,
        strip: CapturedStrip,
        page: CompiledPage,
        aligned: list[AlignedItem],
        *,
        target_group_ids: set[str] | None = None,
        prefer_ctrl_suffix: str | None = None,
        min_obs_samples: int = 2,
    ) -> FrameProbeReport:
        """Analyze one seat's captured viewport against its aligned page schema.

        Args:
            seat: Seat name (``"pilot"`` or ``"copilot"``).
            strip: Captured single-seat viewport image.
            page: Matched schema page.
            aligned: Aligned live elements for this frame.
            target_group_ids: Optional filter restricting analysis to unresolved groups.
            prefer_ctrl_suffix: Optional ``"_p"`` / ``"_cp"`` preference for INAV pages.
            min_obs_samples: Minimum stable readings per GUID before temporal
                size-pair self-comparison locks a proof.

        Returns:
            ``FrameProbeReport`` containing status and per-group outcomes.
        """
        readable, peak_g, _bg_med = check_viewport_readable(strip)
        if not readable:
            return FrameProbeReport(status="unreadable", outcomes=[])

        high_res = strip.height >= HIGH_RES_HEIGHT_THRESHOLD
        active_thresh = max(4.0, 0.35 * peak_g)

        # Gather same-page reference metrics from non-toggle, non-inverted static elements.
        plain_means: list[float] = []
        plain_large_epcs: list[float] = []
        plain_small_epcs: list[float] = []
        plain_all_epcs: list[float] = []
        large_caps: list[float] = []
        small_caps: list[float] = []

        for item in aligned:
            sch = item.schema_el
            if sch is None or sch.toggle_group is not None or sch.invert:
                continue
            txt = format_display_text(item.raw.text)
            if not txt.strip():
                continue
            # Skip wide dash divider lines because dashes have minimal vertical ink.
            if set(txt.strip()) <= {"-", "—", " "}:
                continue
            box = element_to_box(sch.x, sch.y, sch.align, sch.font, txt, strip.width, strip.height)
            metrics = _measure_box(strip, box, active_thresh, measure_cap_height=high_res)
            if metrics.peak_g < 4.0:
                continue
            plain_means.append(metrics.mean_g)
            plain_all_epcs.append(metrics.energy_per_char)
            if sch.font == "large":
                plain_large_epcs.append(metrics.energy_per_char)
                if metrics.cap_height_px is not None:
                    large_caps.append(metrics.cap_height_px)
            else:
                plain_small_epcs.append(metrics.energy_per_char)
                if metrics.cap_height_px is not None:
                    small_caps.append(metrics.cap_height_px)

        plain_ref_mean = statistics.median(plain_means) if plain_means else 0.0
        plain_large_epc = statistics.median(plain_large_epcs) if plain_large_epcs else 0.0
        plain_small_epc = statistics.median(plain_small_epcs) if plain_small_epcs else 0.0
        plain_ref_epc = statistics.median(plain_all_epcs) if plain_all_epcs else 0.0
        large_cap_h = statistics.median(large_caps) if large_caps else 0.0
        small_cap_h = statistics.median(small_caps) if small_caps else 0.0

        # Brightness normalization anchor used by temporal size-pair comparison.
        brt_scale = plain_ref_epc if plain_ref_epc > 5.0 else peak_g

        # Group aligned live toggle options by group_id.
        group_items: dict[str, dict[int, AlignedItem]] = {}
        for item in aligned:
            sch = item.schema_el
            if sch is None or not sch.toggle_group:
                continue
            tg = sch.toggle_group
            opt_idx = int(tg.get("option_idx", -1))
            if tg.get("role") in ("on", "off") and opt_idx >= 0:
                group_items.setdefault(tg["group_id"], {})[opt_idx] = item

        outcomes: list[ProbeGroupOutcome] = []
        for gid, group in page.toggle_groups.items():
            if target_group_ids is not None and gid not in target_group_ids:
                continue
            opts_live = group_items.get(gid, {})
            if not opts_live:
                continue

            kind = str(group.get("kind", ""))
            ordered_opts = sorted((idx, it.raw.guid) for idx, it in opts_live.items())
            sig = tuple(g for _, g in ordered_opts)
            opt_defs = {int(o["option_idx"]): o for o in group.get("options", [])}

            has_inv_diff = False
            has_size_diff = False
            opt_variants: dict[int, tuple[CompiledElement | None, CompiledElement | None]] = {}
            for opt_idx in opts_live:
                od = opt_defs.get(opt_idx)
                on_el = _pick_variant_el(page, od["seqs"]["on"], prefer_ctrl_suffix) if od else None
                off_el = _pick_variant_el(page, od["seqs"]["off"], prefer_ctrl_suffix) if od else None
                opt_variants[opt_idx] = (on_el, off_el)
                if on_el is not None and off_el is not None:
                    if on_el.invert != off_el.invert:
                        has_inv_diff = True
                    if (on_el.font == "large") != (off_el.font == "large"):
                        has_size_diff = True

            if has_inv_diff:
                out = self._classify_inverted_group(
                    strip,
                    gid,
                    kind,
                    sig,
                    opts_live,
                    opt_variants,
                    active_thresh,
                    peak_g,
                    plain_ref_mean,
                )
                if out is not None:
                    outcomes.append(out)
            elif has_size_diff and len(opts_live) >= 2:
                out = self._classify_comparative_size_group(
                    strip,
                    gid,
                    kind,
                    sig,
                    opts_live,
                    opt_variants,
                    active_thresh,
                    high_res,
                )
                if out is not None:
                    outcomes.append(out)
            elif has_size_diff and len(opts_live) == 1:
                out = self._classify_single_size_pair(
                    seat,
                    page.page_name,
                    strip,
                    gid,
                    kind,
                    sig,
                    opts_live,
                    opt_variants,
                    active_thresh,
                    high_res,
                    brt_scale,
                    plain_large_epc,
                    plain_small_epc,
                    plain_ref_epc,
                    large_cap_h,
                    small_cap_h,
                    min_obs_samples=min_obs_samples,
                )
                if out is not None:
                    outcomes.append(out)

        return FrameProbeReport(status="ok", outcomes=outcomes)

    def _classify_inverted_group(
        self,
        strip: CapturedStrip,
        gid: str,
        kind: str,
        sig: tuple[str, ...],
        opts_live: dict[int, AlignedItem],
        opt_variants: dict[int, tuple[CompiledElement | None, CompiledElement | None]],
        active_thresh: float,
        peak_g: float,
        plain_ref_mean: float,
    ) -> ProbeGroupOutcome | None:
        """Classify an inverted-box toggle group (supports multi-line and multi-active)."""
        metrics_by_opt: dict[int, BoxMetrics] = {}
        opt_states: dict[int, bool | None] = {}

        for opt_idx, item in opts_live.items():
            on_el, off_el = opt_variants[opt_idx]
            ref_el = on_el if on_el is not None else item.schema_el
            if ref_el is None:
                return None
            # For toggles that are both inverted and sized, measure using the inverted
            # (usually large) box so the green background fill stays inside the bounds.
            box_el = on_el if (on_el is not None and on_el.invert) else ref_el
            txt = format_display_text(item.raw.text)
            if not txt.strip():
                return None
            box = element_to_box(box_el.x, box_el.y, box_el.align, box_el.font, txt, strip.width, strip.height)
            # Use a slightly softer fill threshold so dimmed boxes still measure solidly.
            m = _measure_box(strip, box, active_thresh=max(4.0, 0.30 * peak_g), measure_cap_height=False)
            metrics_by_opt[opt_idx] = m

            is_inv_hi = m.fill_ratio >= 0.45 and (
                plain_ref_mean <= 0.0 or m.mean_g >= max(7.0, 1.85 * plain_ref_mean)
            )
            # Allow slight extra fill (<= 0.34) for narrow 2-char options adjacent to "/" separators.
            is_plain_lo = m.fill_ratio <= 0.34 and (
                plain_ref_mean <= 0.0 or m.mean_g <= max(plain_ref_mean * 1.45, 0.45 * peak_g)
            )
            if is_inv_hi and not is_plain_lo:
                opt_states[opt_idx] = True
            elif is_plain_lo and not is_inv_hi:
                opt_states[opt_idx] = False
            else:
                opt_states[opt_idx] = None

        # Primary path: every option classified cleanly on its own (works for 0, 1, or N active).
        if all(val is not None for val in opt_states.values()):
            active_idxs: set[int] = set()
            for opt_idx, is_inv in opt_states.items():
                on_el, _ = opt_variants[opt_idx]
                expects_inv = on_el.invert if on_el is not None else True
                if is_inv == expects_inv:
                    active_idxs.add(opt_idx)
            return ProbeGroupOutcome(
                group_id=gid,
                kind=kind,
                proven=True,
                active_idxs=active_idxs,
                guess_idx=None,
                signature=sig,
            )

        # Fallback contrast path for multi-option groups when one or more options stand far apart.
        if len(opts_live) >= 2:
            ranked = sorted(metrics_by_opt.items(), key=lambda kv: kv[1].fill_ratio, reverse=True)
            best_m = ranked[0][1]
            if best_m.fill_ratio >= 0.42:
                # Find the largest multiplicative gap between adjacent sorted fill ratios.
                best_split = -1
                best_ratio = 0.0
                for i in range(len(ranked) - 1):
                    hi_m = ranked[i][1]
                    lo_m = ranked[i + 1][1]
                    fill_r = hi_m.fill_ratio / max(0.01, lo_m.fill_ratio)
                    mean_r = hi_m.mean_g / max(0.1, lo_m.mean_g)
                    if fill_r >= 1.8 and mean_r >= 1.8 and min(fill_r, mean_r) > best_ratio:
                        best_ratio = min(fill_r, mean_r)
                        best_split = i
                # Relaxed single-winner fallback for 2+, 3+, or 4+ option mutually exclusive
                # groups when dense plain letters (e.g. MOM at 120x80) blur slightly upward.
                if best_split < 0:
                    sec_m = ranked[1][1]
                    fill_r = best_m.fill_ratio / max(0.01, sec_m.fill_ratio)
                    mean_r = best_m.mean_g / max(0.1, sec_m.mean_g)
                    if (
                        best_m.fill_ratio >= 0.45
                        and sec_m.fill_ratio < 0.45
                        and (best_m.fill_ratio - sec_m.fill_ratio) >= 0.15
                        and fill_r >= 1.45
                        and mean_r >= 1.45
                    ):
                        best_split = 0
                if best_split >= 0:
                    inv_set = {ranked[i][0] for i in range(best_split + 1)}
                    active_idxs = set()
                    for opt_idx in opts_live:
                        on_el, _ = opt_variants[opt_idx]
                        expects_inv = on_el.invert if on_el is not None else True
                        if (opt_idx in inv_set) == expects_inv:
                            active_idxs.add(opt_idx)
                    return ProbeGroupOutcome(
                        group_id=gid,
                        kind=kind,
                        proven=True,
                        active_idxs=active_idxs,
                        guess_idx=None,
                        signature=sig,
                    )

        return None

    def _classify_comparative_size_group(
        self,
        strip: CapturedStrip,
        gid: str,
        kind: str,
        sig: tuple[str, ...],
        opts_live: dict[int, AlignedItem],
        opt_variants: dict[int, tuple[CompiledElement | None, CompiledElement | None]],
        active_thresh: float,
        high_res: bool,
    ) -> ProbeGroupOutcome | None:
        """Classify a multi-option size-only group by comparing siblings on the same frame."""
        metrics_by_opt: dict[int, BoxMetrics] = {}
        for opt_idx, item in opts_live.items():
            on_el, off_el = opt_variants[opt_idx]
            large_el = on_el if (on_el is not None and on_el.font == "large") else off_el
            if large_el is None:
                return None
            txt = format_display_text(item.raw.text)
            if not txt.strip():
                return None
            box = element_to_box(large_el.x, large_el.y, large_el.align, "large", txt, strip.width, strip.height)
            metrics_by_opt[opt_idx] = _measure_box(strip, box, active_thresh, measure_cap_height=high_res)

        if len(metrics_by_opt) < 2:
            return None

        # At high resolution, direct cap-height gap is the cleanest signal.
        if high_res:
            cap_ranked = sorted(
                ((idx, m.cap_height_px or 0.0) for idx, m in metrics_by_opt.items()),
                key=lambda kv: kv[1],
                reverse=True,
            )
            if cap_ranked[0][1] - cap_ranked[1][1] >= 1.5:
                large_idx = cap_ranked[0][0]
                return self._build_size_group_outcome(gid, kind, sig, opts_live, opt_variants, large_idx)

        epc_ranked = sorted(metrics_by_opt.items(), key=lambda kv: kv[1].energy_per_char, reverse=True)
        best_idx, best_m = epc_ranked[0]
        _sec_idx, sec_m = epc_ranked[1]
        if sec_m.energy_per_char <= 0.1 or best_m.energy_per_char <= 0.1:
            return None

        epc_ratio = best_m.energy_per_char / sec_m.energy_per_char
        if epc_ratio >= 1.30 or (epc_ratio >= 1.22 and best_m.top_band_ratio >= sec_m.top_band_ratio):
            return self._build_size_group_outcome(gid, kind, sig, opts_live, opt_variants, best_idx)

        return None

    def _build_size_group_outcome(
        self,
        gid: str,
        kind: str,
        sig: tuple[str, ...],
        opts_live: dict[int, AlignedItem],
        opt_variants: dict[int, tuple[CompiledElement | None, CompiledElement | None]],
        large_idx: int,
    ) -> ProbeGroupOutcome:
        """Convert the detected largest option index into an active-option set."""
        active_idxs: set[int] = set()
        for opt_idx in opts_live:
            on_el, _ = opt_variants[opt_idx]
            on_is_large = on_el.font == "large" if on_el is not None else True
            is_large = opt_idx == large_idx
            if is_large == on_is_large:
                active_idxs.add(opt_idx)
        return ProbeGroupOutcome(
            group_id=gid,
            kind=kind,
            proven=True,
            active_idxs=active_idxs,
            guess_idx=None,
            signature=sig,
        )

    def _classify_single_size_pair(
        self,
        seat: str,
        page_name: str,
        strip: CapturedStrip,
        gid: str,
        kind: str,
        sig: tuple[str, ...],
        opts_live: dict[int, AlignedItem],
        opt_variants: dict[int, tuple[CompiledElement | None, CompiledElement | None]],
        active_thresh: float,
        high_res: bool,
        brt_scale: float,
        plain_large_epc: float,
        plain_small_epc: float,
        plain_ref_epc: float,
        large_cap_h: float,
        small_cap_h: float,
        *,
        min_obs_samples: int,
    ) -> ProbeGroupOutcome | None:
        """Classify a single-element size-only ``pair`` toggle.

        Uses three progressively stronger strategies:
        1. Direct cap-height comparison against page anchors when ``height >= 140``.
        2. Temporal self-comparison across two distinct GUIDs (works at ``120×80``).
        3. Same-page pixel best guess (keeps ``?`` and remains tappable).
        """
        opt_idx, item = next(iter(opts_live.items()))
        on_el, off_el = opt_variants[opt_idx]
        if on_el is None or off_el is None:
            return None
        large_el = on_el if on_el.font == "large" else off_el
        on_is_large = on_el.font == "large"
        txt = format_display_text(item.raw.text)
        if not txt.strip():
            return None

        box = element_to_box(large_el.x, large_el.y, large_el.align, "large", txt, strip.width, strip.height)
        m = _measure_box(strip, box, active_thresh, measure_cap_height=high_res)
        if m.peak_g < 4.0:
            return None

        # Strategy 1: Direct high-res cap-height proof.
        if (
            high_res
            and m.cap_height_px is not None
            and large_cap_h > 0.0
            and small_cap_h > 0.0
            and (large_cap_h - small_cap_h) >= 1.2
        ):
            d_large = abs(m.cap_height_px - large_cap_h)
            d_small = abs(m.cap_height_px - small_cap_h)
            if abs(d_large - d_small) >= 0.4:
                is_large = d_large < d_small
                is_on = is_large == on_is_large
                return ProbeGroupOutcome(
                    group_id=gid,
                    kind=kind,
                    proven=True,
                    active_idxs={0} if is_on else set(),
                    guess_idx=None,
                    signature=sig,
                )

        # Strategy 2: Temporal self-comparison across the pair's two distinct GUIDs.
        obs_key = (seat, page_name, gid)
        guid = item.raw.guid
        norm_e = m.energy_per_char / max(1.0, brt_scale)
        bucket = self._pair_obs.setdefault(obs_key, {})
        prev = bucket.get(guid)
        if prev is None:
            bucket[guid] = _PairSizeObservation(norm_e, m.top_band_ratio, samples=1)
        else:
            # Smooth small frame-to-frame noise with an exponential moving average.
            alpha = 0.5
            prev.norm_energy = (1.0 - alpha) * prev.norm_energy + alpha * norm_e
            prev.top_band_ratio = (1.0 - alpha) * prev.top_band_ratio + alpha * m.top_band_ratio
            prev.samples += 1

        if len(bucket) >= 2:
            ready = [(g, o) for g, o in bucket.items() if o.samples >= min_obs_samples]
            if len(ready) >= 2:
                ready.sort(key=lambda kv: kv[1].norm_energy, reverse=True)
                hi_g, hi_o = ready[0]
                lo_g, lo_o = ready[-1]
                ratio = hi_o.norm_energy / max(1e-4, lo_o.norm_energy)
                if ratio >= 1.25 or (ratio >= 1.18 and hi_o.top_band_ratio >= lo_o.top_band_ratio):
                    on_guid, off_guid = (hi_g, lo_g) if on_is_large else (lo_g, hi_g)
                    cur_is_on = guid == on_guid
                    self._pair_obs.pop(obs_key, None)
                    return ProbeGroupOutcome(
                        group_id=gid,
                        kind=kind,
                        proven=True,
                        active_idxs={0} if cur_is_on else set(),
                        guess_idx=None,
                        signature=sig,
                        pair_both_guids=(on_guid, off_guid),
                    )

        # Strategy 3: Initial best guess using same-page large/small anchors (keeps "?").
        guessed_large: bool | None = None
        if plain_large_epc > 0.0 and plain_small_epc > 0.0 and plain_large_epc > plain_small_epc:
            mid = 0.5 * (plain_large_epc + plain_small_epc)
            guessed_large = m.energy_per_char >= mid
        elif plain_ref_epc > 0.0:
            # Without both anchors, compare gently against the page's plain-text median.
            if m.energy_per_char >= 1.25 * plain_ref_epc:
                guessed_large = True
            elif m.energy_per_char <= 0.80 * plain_ref_epc:
                guessed_large = False

        if guessed_large is not None:
            guessed_on = guessed_large == on_is_large
            return ProbeGroupOutcome(
                group_id=gid,
                kind=kind,
                proven=False,
                active_idxs=None,
                guess_idx=0 if guessed_on else -1,
                signature=sig,
            )
        return None


# ---------------------------------------------------------------------------
# Async Display Probe Coordinator
# ---------------------------------------------------------------------------


@dataclass
class _SeatPendingFrame:
    """Latest vanilla frame snapshot queued for pixel probing."""

    page: CompiledPage
    aligned: list[AlignedItem]
    unresolved_ids: set[str]
    prefer_ctrl_suffix: str | None
    updated_at: float
    signature_key: tuple[tuple[str, tuple[str, ...]], ...]


@dataclass
class _ConsensusVote:
    """Tracks consecutive agreeing captures for one toggle group signature."""

    active_idxs: frozenset[int]
    votes: int
    last_vote_time: float


class DisplayProbeManager:
    """Coordinates background Win32 viewport capture and consensus voting."""

    def __init__(
        self,
        settings: RuntimeSettings,
        on_results: Callable[[str, list[ProbeGroupOutcome]], None],
        *,
        capturer: Win32DcsCapturer | None = None,
        analyzer: ViewportPixelAnalyzer | None = None,
    ) -> None:
        """Initialize the probe coordinator without starting background work yet.

        Args:
            settings: Active runtime settings (Saved Games path, overrides, timings).
            on_results: Callback invoked on the asyncio loop with ``(seat, outcomes)``
                whenever new consensus proofs or pixel guesses are ready.
            capturer: Optional injected capturer (for offline tests).
            analyzer: Optional injected analyzer (for offline tests).
        """
        self._settings = settings
        self._on_results = on_results
        self._capturer = capturer if capturer is not None else Win32DcsCapturer()
        self._analyzer = analyzer if analyzer is not None else ViewportPixelAnalyzer()

        self._poll_sec = max(0.1, (settings.display_export_poll_ms or DEFAULT_DISPLAY_EXPORT_POLL_MS) / 1000.0)
        self._settle_sec = max(0.0, (settings.display_export_settle_ms or DEFAULT_DISPLAY_EXPORT_SETTLE_MS) / 1000.0)

        self._saved_games_dir: Path | None = (
            Path(settings.dcs_saved_games_dir) if settings.dcs_saved_games_dir else None
        )
        self._enabled = self._compute_enabled()
        self._status: str = "idle" if self._enabled else "disabled"

        # MonitorSetup rect cache keyed by (file_path, mtime, client_w, client_h).
        self._cached_mon_key: tuple[str, float, int, int] | None = None
        self._cached_viewports: dict[str, ViewportRect] = {}

        # Per-seat pending frame and consensus voting state.
        self._pending: dict[str, _SeatPendingFrame] = {}
        self._votes: dict[tuple[str, str, str, tuple[str, ...]], _ConsensusVote] = {}
        self._task: asyncio.Task[None] | None = None
        self._wake_event: asyncio.Event | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stopped = False

    def _signal_wake(self) -> None:
        """Wake the async probe loop safely from either the event loop or GUI thread."""
        ev = self._wake_event
        loop = self._loop
        if ev is None or loop is None or loop.is_closed():
            return
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is loop:
            ev.set()
        else:
            try:
                loop.call_soon_threadsafe(ev.set)
            except RuntimeError:
                pass

    def _compute_enabled(self) -> bool:
        """Determine whether Display Export probing should be active."""
        if self._settings.display_export_enabled is False:
            return False
        if self._settings.display_export_enabled is True:
            return True
        return is_display_export_installed(self._saved_games_dir)

    @property
    def enabled(self) -> bool:
        """True when Display Export probing is enabled (auto-detected or forced on)."""
        return self._enabled

    @property
    def status(self) -> str:
        """Current probe health (``disabled``, ``idle``, ``active``, ``occluded``, ``unreadable``)."""
        if not self._enabled:
            return "disabled"
        return self._status

    def refresh_config(self, saved_games_dir: Path | None = None) -> None:
        """Re-evaluate auto-enable status and clear cached MonitorSetup rects.

        Args:
            saved_games_dir: Optional updated DCS ``Saved Games`` directory from GUI.
        """
        if saved_games_dir is not None:
            self._saved_games_dir = saved_games_dir
        self._cached_mon_key = None
        self._cached_viewports = {}
        self._enabled = self._compute_enabled()
        if not self._enabled:
            self._status = "disabled"
            self._pending.clear()
            self._votes.clear()
        elif self._status == "disabled":
            self._status = "idle"
        self._signal_wake()

    def clear_page(self, seat: str, page_name: str) -> None:
        """Invalidate consensus votes and size observations for a rebuilt page."""
        self._votes = {
            k: v for k, v in self._votes.items() if not (k[0] == seat and k[1] == page_name)
        }
        self._analyzer.clear_page(seat, page_name)

    def start(self) -> None:
        """Start the background probe loop on the running asyncio event loop."""
        if self._task is not None and not self._task.done():
            return
        self._stopped = False
        self._loop = asyncio.get_running_loop()
        self._wake_event = asyncio.Event()
        self._task = asyncio.create_task(self._run_loop(), name="display-probe")

    async def stop(self) -> None:
        """Cancel and await the background probe loop cleanly."""
        self._stopped = True
        self._signal_wake()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        self._loop = None

    def submit_frame(
        self,
        seat: str,
        page: CompiledPage,
        aligned: list[AlignedItem],
        unresolved_ids: set[str],
        prefer_ctrl_suffix: str | None = None,
    ) -> None:
        """Queue the latest vanilla frame's unresolved toggle groups for probing.

        Args:
            seat: CNI-MU seat name (``"pilot"`` or ``"copilot"``).
            page: Matched schema page.
            aligned: Ordered aligned elements.
            unresolved_ids: Toggle group IDs not yet concretely proven.
            prefer_ctrl_suffix: Optional ``"_p"`` / ``"_cp"`` preference for INAV pages.
        """
        if not self._enabled:
            return
        if not unresolved_ids:
            self._pending.pop(seat, None)
            if not self._pending:
                self._status = "idle"
            return

        # Build a lightweight signature key so we only reset settle time on real changes.
        sigs: dict[str, list[tuple[int, str]]] = {}
        for item in aligned:
            sch = item.schema_el
            if sch is None or not sch.toggle_group:
                continue
            tg = sch.toggle_group
            gid = tg.get("group_id")
            opt_idx = int(tg.get("option_idx", -1))
            if gid in unresolved_ids and tg.get("role") in ("on", "off") and opt_idx >= 0:
                sigs.setdefault(gid, []).append((opt_idx, item.raw.guid))

        sig_key = tuple(
            sorted((gid, tuple(g for _, g in sorted(entries))) for gid, entries in sigs.items())
        )
        now = time.monotonic()
        prev = self._pending.get(seat)
        updated_at = prev.updated_at if (prev is not None and prev.signature_key == sig_key) else now

        self._pending[seat] = _SeatPendingFrame(
            page=page,
            aligned=aligned,
            unresolved_ids=set(unresolved_ids),
            prefer_ctrl_suffix=prefer_ctrl_suffix,
            updated_at=updated_at,
            signature_key=sig_key,
        )
        self._signal_wake()

    def _resolve_viewports(self, client_w: int, client_h: int) -> dict[str, ViewportRect]:
        """Load and cache exported CNI viewport rectangles for the active MonitorSetup."""
        if self._saved_games_dir is None or not self._saved_games_dir.is_dir():
            return {}
        profile = get_active_monitor_setup_name(self._saved_games_dir)
        mon_dir = self._saved_games_dir / MONITOR_SETUP_DIR_REL
        if not mon_dir.is_dir():
            return {}

        target: Path | None = None
        profile_lower = profile.lower()
        try:
            for child in mon_dir.iterdir():
                if child.is_file() and child.suffix.lower() == ".lua" and child.stem.lower() == profile_lower:
                    target = child
                    break
        except OSError:
            return {}
        if target is None:
            return {}

        try:
            mtime = target.stat().st_mtime
        except OSError:
            return {}

        cache_key = (str(target), mtime, client_w, client_h)
        if self._cached_mon_key == cache_key:
            return self._cached_viewports

        try:
            lua_text = target.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return {}

        rects = parse_monitor_setup_viewports(lua_text, client_w, client_h)
        self._cached_mon_key = cache_key
        self._cached_viewports = rects
        return rects

    def _capture_and_analyze_once(
        self,
        pending_snapshot: dict[str, _SeatPendingFrame],
    ) -> tuple[str, dict[str, list[ProbeGroupOutcome]]]:
        """Run one synchronous Win32 capture + analysis pass (executed off the event loop)."""
        dcs_info = self._capturer.find_dcs_client_rect()
        if dcs_info is None:
            return "occluded", {}

        _hwnd, dcs_pid, client_rect = dcs_info
        vp_map = self._resolve_viewports(client_rect.width, client_rect.height)
        if not vp_map:
            return "unreadable", {}

        # Filter to seats that exist in both pending_snapshot and MonitorSetup.
        active_seats = [s for s in pending_snapshot if s in vp_map]
        if not active_seats:
            return "unreadable", {}

        # Check occlusion per strip and compute tight bounding box covering non-occluded strips.
        clear_rects: dict[str, ViewportRect] = {}
        saw_occluded = False
        for seat in active_seats:
            rel = vp_map[seat]
            screen_rect = ViewportRect(
                x=client_rect.x + rel.x,
                y=client_rect.y + rel.y,
                width=rel.width,
                height=rel.height,
            )
            if (
                rel.x < 0
                or rel.y < 0
                or rel.right > client_rect.width
                or rel.bottom > client_rect.height
            ):
                saw_occluded = True
                continue
            if self._capturer.is_rect_occluded(screen_rect, dcs_pid):
                saw_occluded = True
                continue
            clear_rects[seat] = screen_rect

        if not clear_rects:
            return "occluded", {}

        union_x0 = min(r.x for r in clear_rects.values())
        union_y0 = min(r.y for r in clear_rects.values())
        union_x1 = max(r.right for r in clear_rects.values())
        union_y1 = max(r.bottom for r in clear_rects.values())
        union_rect = ViewportRect(union_x0, union_y0, union_x1 - union_x0, union_y1 - union_y0)

        union_strip = self._capturer.capture_rect(union_rect)
        if union_strip is None:
            return "unreadable", {}

        per_seat: dict[str, list[ProbeGroupOutcome]] = {}
        saw_ok = False
        saw_unreadable = False
        for seat, s_rect in clear_rects.items():
            sub_rect = ViewportRect(
                x=s_rect.x - union_rect.x,
                y=s_rect.y - union_rect.y,
                width=s_rect.width,
                height=s_rect.height,
            )
            seat_strip = union_strip.crop(sub_rect)
            snap = pending_snapshot[seat]
            report = self._analyzer.analyze_frame(
                seat,
                seat_strip,
                snap.page,
                snap.aligned,
                target_group_ids=snap.unresolved_ids,
                prefer_ctrl_suffix=snap.prefer_ctrl_suffix,
            )
            if report.status == "ok":
                saw_ok = True
                per_seat[seat] = report.outcomes
            else:
                saw_unreadable = True

        if saw_ok:
            return "active", per_seat
        if saw_unreadable:
            return "unreadable", {}
        return ("occluded" if saw_occluded else "idle"), {}

    def _apply_consensus(
        self,
        seat: str,
        page_name: str,
        outcomes: list[ProbeGroupOutcome],
        now: float,
    ) -> list[ProbeGroupOutcome]:
        """Require 2 agreeing captures before emitting a concrete ``display_pixel`` proof.

        Soft pixel guesses (``proven=False``) are forwarded immediately so the UI
        shows a smart initial default with ``?``.
        """
        ready: list[ProbeGroupOutcome] = []
        for out in outcomes:
            if not out.proven:
                ready.append(out)
                continue

            # Temporal self-comparison already required multiple stable samples per GUID.
            if out.pair_both_guids is not None:
                ready.append(out)
                continue

            if out.active_idxs is None:
                continue
            vote_key = (seat, page_name, out.group_id, out.signature)
            active_frozen = frozenset(out.active_idxs)
            prev = self._votes.get(vote_key)
            if prev is None or prev.active_idxs != active_frozen:
                self._votes[vote_key] = _ConsensusVote(
                    active_idxs=active_frozen,
                    votes=1,
                    last_vote_time=now,
                )
                continue

            if (now - prev.last_vote_time) < MIN_VOTE_SPACING_SEC:
                continue
            prev.votes += 1
            prev.last_vote_time = now
            if prev.votes >= CONSENSUS_REQUIRED_VOTES:
                ready.append(out)
                self._votes.pop(vote_key, None)

        return ready

    async def _run_loop(self) -> None:
        """Sleep efficiently when idle and probe unresolved vanilla frames off-thread."""
        assert self._wake_event is not None
        while not self._stopped:
            if not self._enabled or not self._pending:
                self._status = "idle" if self._enabled else "disabled"
                self._wake_event.clear()
                await self._wake_event.wait()
                continue

            now = time.monotonic()
            # Respect settle delay for freshly changed signatures before capturing.
            wait_needed = 0.0
            ready_snapshot: dict[str, _SeatPendingFrame] = {}
            for seat, snap in list(self._pending.items()):
                age = now - snap.updated_at
                if age < self._settle_sec:
                    wait_needed = max(wait_needed, self._settle_sec - age)
                else:
                    ready_snapshot[seat] = snap

            if not ready_snapshot:
                await asyncio.sleep(max(0.01, wait_needed))
                continue

            status, per_seat = await asyncio.to_thread(self._capture_and_analyze_once, ready_snapshot)
            self._status = status

            check_time = time.monotonic()
            for seat, outcomes in per_seat.items():
                snap = ready_snapshot.get(seat)
                if snap is None or not outcomes:
                    continue
                emitted = self._apply_consensus(seat, snap.page.page_name, outcomes, check_time)
                if emitted:
                    self._on_results(seat, emitted)

            # Fast second-vote pacing when waiting for consensus, otherwise normal poll_ms.
            sleep_sec = 0.07 if (status == "active" and self._votes) else self._poll_sec
            self._wake_event.clear()
            try:
                await asyncio.wait_for(self._wake_event.wait(), timeout=sleep_sec)
            except asyncio.TimeoutError:
                pass
