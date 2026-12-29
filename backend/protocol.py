"""Generic parser for raw DCS ``list_indication()`` output.

DCS emits each visible element separated by 41 dashes, followed by its name
(usually a random UUIDv4 string or fixed element name) and its text value.
Leading and trailing spaces inside element text are preserved because cockpit
displays rely on them for alignment.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

SEPARATOR = "-----------------------------------------"


@dataclass(frozen=True)
class RawElement:
    """One visible indicator element parsed from ``list_indication()``.

    Attributes:
        index: Zero-based element order within the parsed frame.
        guid: Element name or UUID string emitted by DCS.
        text: Verbatim element text (preserving alignment spaces).
        patched: Optional aircraft-specific metadata decoded from ``guid`` via
            a ``meta_decoder`` callback supplied to ``parse_list_indication()``.
    """

    index: int
    guid: str
    text: str
    patched: Any = None


def parse_list_indication(
    raw: str,
    meta_decoder: Callable[[str], Any] | None = None,
) -> list[RawElement]:
    """Parse raw DCS ``list_indication()`` text into an ordered element list.

    Args:
        raw: Verbatim string returned by ``list_indication(indicator_idx)``.
        meta_decoder: Optional callback mapping an element's ``guid`` string to
            aircraft-specific metadata stored on ``RawElement.patched``.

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

        meta = meta_decoder(name) if meta_decoder is not None else None
        elements.append(
            RawElement(
                index=len(elements),
                guid=name,
                text=text,
                patched=meta,
            )
        )

    return elements


def format_display_text(text: str) -> str:
    """Convert common DCS internal display glyphs for browser rendering.

    Args:
        text: Raw indicator text from DCS.

    Returns:
        Display-ready string (currently converts ``^`` to the degree sign ``°``).
    """
    return text.replace("^", "°")
