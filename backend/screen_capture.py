"""Generic Win32 screen-capture and MonitorSetup viewport parser utilities.

Shared by ``backend.viewport_stream`` and any aircraft module that analyzes
exported DCS display viewports. Contains zero aircraft-specific viewport names
or glyph metrics.
"""

from __future__ import annotations

import ast
import operator
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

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
_SCREEN_GUARD_IF_RE = re.compile(
    r"\bif\b[^\n]*?\bscreen\.width\s*>=\s*(\d+)\s+and\s+screen\.height\s*>=\s*(\d+)\s+then\b"
)
_LUA_BLOCK_TOKEN_RE = re.compile(r"\b(?:if|do|function|end)\b")
_MULTI_MONITOR_RE = re.compile(r'\["multiMonitorSetup"\]\s*=\s*"([^"]+)"')
_MONITOR_SETUP_DIR_REL = Path("Config") / "MonitorSetup"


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


def find_monitor_setup_file(saved_games_dir: Path | None) -> Path | None:
    """Locate the active MonitorSetup ``.lua`` file inside ``Saved Games``.

    Args:
        saved_games_dir: Path to ``Saved Games/DCS`` (or variant), or ``None``.

    Returns:
        Path to the matching ``.lua`` file in ``Config/MonitorSetup/``, or ``None``.
    """
    if saved_games_dir is None or not saved_games_dir.is_dir():
        return None
    profile = "1camera"
    options_path = saved_games_dir / "Config" / "options.lua"
    if options_path.is_file():
        try:
            text = options_path.read_text(encoding="utf-8", errors="replace")
            match = _MULTI_MONITOR_RE.search(text)
            if match and match.group(1).strip():
                profile = match.group(1).strip()
        except OSError:
            pass

    mon_dir = saved_games_dir / _MONITOR_SETUP_DIR_REL
    if not mon_dir.is_dir():
        return None
    profile_lower = profile.lower()
    try:
        for child in mon_dir.iterdir():
            if child.is_file() and child.suffix.lower() == ".lua" and child.stem.lower() == profile_lower:
                return child
    except OSError:
        return None
    return None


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
    viewport_keys: dict[str, str],
) -> dict[str, ViewportRect]:
    """Safely parse named viewport rectangles from a DCS MonitorSetup Lua file.

    Handles both GlassPad-generated ``do ... end`` blocks (referencing
    ``__main``, ``__w``, ``__h``, ``__y``, etc.) and custom user-written tables
    with literal coordinates or ``screen.width`` / ``Viewports.Center`` math.

    Args:
        lua_text: Raw text of the active MonitorSetup ``.lua`` file.
        screen_w: Active DCS client width in physical pixels.
        screen_h: Active DCS client height in physical pixels.
        viewport_keys: Mapping of Lua viewport variable names to logical
            channel names (e.g. ``{"MY_VP": "pilot"}``).

    Returns:
        Mapping of channel name to client-relative ``ViewportRect`` instances.
    """
    if screen_w <= 0 or screen_h <= 0 or not viewport_keys:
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
                if var_name in viewport_keys:
                    rect = _parse_rect_fields(body, env)
                    if rect is not None:
                        result[viewport_keys[var_name]] = rect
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
