"""Parser for raw DCS ``list_indication()`` output.

DCS emits each visible element separated by 41 dashes, followed by its name
(usually a random UUIDv4 string, or fixed names like ``cni_title`` and
``cni_scratchpad``) and its text value. Leading and trailing spaces inside
element text are preserved because CNI-MU labels rely on them for alignment.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass

SEPARATOR = "-----------------------------------------"

# Steganographic GUID header used by the optional C-130J definitions.lua patch.
# Format: {C130CA5E-<F><IDX3>-<4hex>-<4hex>-<12hex>}
#   - Group 1: magic signature "C130CA5E" (valid hex, 1-in-2^32 false positive rate).
#   - Group 2 digit 0 (<F>): 4-bit style flags (invert, large, toggle_on).
#   - Group 2 digits 1..3 (<IDX3>): 0-based per-page ceStringPoly creation index (seq).
#   - Groups 3..5: untouched 80-bit random tail from DCS create_guid_string().
PATCHED_GUID_MAGIC = "C130CA5E"
PATCHED_FLAG_INVERT = 0x1
PATCHED_FLAG_LARGE = 0x2
PATCHED_FLAG_TOGGLE_ON = 0x4

_PATCHED_GUID_RE = re.compile(
    rf"^\{{{PATCHED_GUID_MAGIC}-([0-9A-Fa-f])([0-9A-Fa-f]{{3}})"
    r"-([0-9A-Fa-f]{4})-([0-9A-Fa-f]{4})-([0-9A-Fa-f]{12})\}$",
    re.IGNORECASE,
)

_TAIL_UUID_RE = re.compile(
    r"^\{?[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-([0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12})\}?$"
)


@dataclass(frozen=True)
class PatchedElementMeta:
    """Ground-truth style and sequence metadata decoded from a patched element GUID."""

    invert: bool
    font: str  # "large" | "small"
    toggle_on: bool
    seq: int


@dataclass(frozen=True)
class RawElement:
    """One visible indicator element parsed from ``list_indication()``."""

    index: int
    guid: str
    text: str
    patched: PatchedElementMeta | None = None


def parse_patched_guid(guid: str) -> PatchedElementMeta | None:
    """Decode metadata from a patched C-130J GUID if present.

    Args:
        guid: Element name string from DCS ``list_indication()``.

    Returns:
        ``PatchedElementMeta`` when ``guid`` carries the ``C130CA5E`` header,
        or ``None`` for vanilla DCS random UUIDs and fixed names.
    """
    match = _PATCHED_GUID_RE.match(guid)
    if match is None:
        return None
    flags = int(match.group(1), 16)
    seq = int(match.group(2), 16)
    return PatchedElementMeta(
        invert=bool(flags & PATCHED_FLAG_INVERT),
        font="large" if (flags & PATCHED_FLAG_LARGE) else "small",
        toggle_on=bool(flags & PATCHED_FLAG_TOGGLE_ON),
        seq=seq,
    )


def encode_patched_guid(
    base_guid: str,
    *,
    invert: bool,
    large: bool,
    toggle_on: bool = False,
    seq: int = 0,
) -> str:
    """Encode style and sequence metadata into a valid ``{8-4-4-4-12}`` GUID.

    Preserves the last 80 random bits (groups 3–5) of ``base_guid`` so external
    GUID-based consumers continue to see unique, strictly formatted UUIDs.

    Args:
        base_guid: Original UUIDv4 string from DCS (or placeholder).
        invert: True when the element uses inverse-video highlighting.
        large: True for ``LARGE_FONT_CNI``, False for ``SMALL_FONT_CNI``.
        toggle_on: True when the element represents an active toggle variant.
        seq: 0-based per-page ``ceStringPoly`` creation index (clamped to ``0..0xFFF``).

    Returns:
        Valid uppercase/preserved-tail ``{C130CA5E-...}`` GUID string.
    """
    flags = 0
    if invert:
        flags |= PATCHED_FLAG_INVERT
    if large:
        flags |= PATCHED_FLAG_LARGE
    if toggle_on:
        flags |= PATCHED_FLAG_TOGGLE_ON

    tail_match = _TAIL_UUID_RE.match(base_guid.strip())
    if tail_match is not None:
        tail = tail_match.group(1)
    else:
        fallback = str(uuid.uuid4()).upper().split("-")
        tail = "-".join(fallback[2:])

    return f"{{{PATCHED_GUID_MAGIC}-{flags:X}{seq & 0xFFF:03X}-{tail}}}"


def is_patched_frame(raw_elements: list[RawElement]) -> bool:
    """Return True if any element in a parsed frame carries patched GUID metadata.

    Args:
        raw_elements: Ordered live elements parsed from ``list_indication()``.

    Returns:
        True for patched export frames, False for vanilla DCS frames.
    """
    return any(el.patched is not None for el in raw_elements)


def parse_list_indication(raw: str) -> list[RawElement]:
    """Parse raw DCS ``list_indication()`` text into an ordered element list.

    Args:
        raw: Verbatim string returned by ``list_indication(indicator_idx)``.

    Returns:
        Ordered list of ``RawElement`` entries preserving empty-text entries
        (which correspond to hidden/blank placeholders or container nodes).
    """
    if not raw:
        return []

    # Normalize CRLF line endings before splitting on the 41-dash marker.
    normalized = raw.replace("\r\n", "\n").replace("\r", "\n")
    elements: list[RawElement] = []

    blocks = normalized.split(SEPARATOR + "\n")
    for block in blocks:
        if not block:
            continue
        lines = block.split("\n")
        if not lines:
            continue

        name = lines[0].strip()
        if not name or name.startswith("children are") or name in ("{", "}"):
            continue

        # Join remaining lines (excluding a single trailing empty split slot and
        # closing markers from DCS "children are { ... }" parent_element trees).
        body_lines = lines[1:]
        if body_lines and body_lines[-1] == "":
            body_lines = body_lines[:-1]
        while body_lines:
            tail = body_lines[-1].strip()
            if tail == "}" or tail == "children are {":
                body_lines.pop()
                # Empty ceSimple containers emit blank lines before/after "children are {".
                while body_lines and body_lines[-1] == "":
                    body_lines.pop()
            elif tail == "" and any(
                ln.strip() in ("}", "children are {") for ln in body_lines
            ):
                body_lines.pop()
            else:
                break
        text = "\n".join(body_lines)

        elements.append(
            RawElement(
                index=len(elements),
                guid=name,
                text=text,
                patched=parse_patched_guid(name),
            )
        )

    return elements


def format_display_text(text: str) -> str:
    """Convert DCS internal display glyphs for browser rendering.

    Args:
        text: Raw indicator text from DCS.

    Returns:
        Display-ready string (currently converts ``^`` to the degree sign ``°``).
    """
    return text.replace("^", "°")
