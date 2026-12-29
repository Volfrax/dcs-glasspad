"""Dynamic discovery and lookup registry for DCS GlassPad aircraft modules.

Every package placed under ``aircraft/<id>/`` that exposes a ``get_module()``
factory returning an ``AircraftModule`` is discovered automatically in both
source checkouts and PyInstaller frozen executables.
"""

from __future__ import annotations

import importlib
import logging
import pkgutil
from typing import Iterable

from backend.aircraft_base import AircraftModule
from backend.config import AIRCRAFT_DIR

logger = logging.getLogger(__name__)

_REGISTRY_CACHE: dict[str, AircraftModule] | None = None


def _candidate_aircraft_ids() -> list[str]:
    """Collect valid subpackage names under ``aircraft/`` from imports and disk."""
    names: set[str] = set()

    try:
        import aircraft as aircraft_pkg

        pkg_paths: Iterable[str] = getattr(aircraft_pkg, "__path__", ())
        for info in pkgutil.iter_modules(pkg_paths):
            if info.ispkg and info.name.isidentifier() and not info.name.startswith("_"):
                names.add(info.name)
    except Exception:
        logger.debug("Could not enumerate aircraft package via pkgutil", exc_info=True)

    if AIRCRAFT_DIR.is_dir():
        try:
            for child in AIRCRAFT_DIR.iterdir():
                if (
                    child.is_dir()
                    and child.name.isidentifier()
                    and not child.name.startswith("_")
                    and (child / "__init__.py").is_file()
                ):
                    names.add(child.name)
        except OSError:
            pass

    return sorted(names)


def discover_aircraft(*, refresh: bool = False) -> dict[str, AircraftModule]:
    """Discover, validate, and cache all aircraft modules under ``aircraft/``.

    Args:
        refresh: When True, bypasses the cache and re-scans ``aircraft/``.

    Returns:
        Mapping of ``aircraft_id`` to ``AircraftModule`` in deterministic sorted order.
    """
    global _REGISTRY_CACHE
    if _REGISTRY_CACHE is not None and not refresh:
        return _REGISTRY_CACHE

    discovered: dict[str, AircraftModule] = {}
    for pkg_name in _candidate_aircraft_ids():
        try:
            py_mod = importlib.import_module(f"aircraft.{pkg_name}")
            factory = getattr(py_mod, "get_module", None)
            if not callable(factory):
                logger.warning("Skipping aircraft.%s: missing get_module() factory", pkg_name)
                continue
            instance = factory()
            if not isinstance(instance, AircraftModule):
                logger.warning(
                    "Skipping aircraft.%s: get_module() returned %s instead of AircraftModule",
                    pkg_name,
                    type(instance).__name__,
                )
                continue
            aid = instance.metadata.aircraft_id.strip().lower()
            if aid != pkg_name.lower():
                logger.warning(
                    "Skipping aircraft.%s: metadata.aircraft_id %r does not match folder name",
                    pkg_name,
                    aid,
                )
                continue
            discovered[aid] = instance
        except Exception:
            logger.exception("Failed to load aircraft module aircraft.%s", pkg_name)

    _REGISTRY_CACHE = discovered
    return _REGISTRY_CACHE


def list_aircraft() -> list[AircraftModule]:
    """Return all discovered aircraft modules sorted by ``aircraft_id``.

    Returns:
        List of registered ``AircraftModule`` instances.
    """
    return list(discover_aircraft().values())


def get_aircraft(aircraft_id: str) -> AircraftModule:
    """Look up a registered aircraft module by its canonical ID.

    Args:
        aircraft_id: Case-insensitive aircraft identifier (e.g. ``"c130j"``).

    Returns:
        Matching ``AircraftModule`` instance.

    Raises:
        ValueError: If ``aircraft_id`` is not registered.
    """
    key = aircraft_id.strip().lower()
    modules = discover_aircraft()
    if key not in modules:
        available = ", ".join(sorted(modules)) or "(none)"
        raise ValueError(f"Unknown aircraft {aircraft_id!r}. Available aircraft: {available}")
    return modules[key]


def get_default_aircraft_id() -> str:
    """Return the default aircraft ID when none is configured or passed on CLI.

    Returns:
        First discovered ``aircraft_id`` in sorted order.

    Raises:
        RuntimeError: If no aircraft modules are registered.
    """
    modules = discover_aircraft()
    if not modules:
        raise RuntimeError("No aircraft modules found under aircraft/.")
    return next(iter(modules))


def resolve_aircraft_id(requested: str | None) -> str:
    """Normalize and validate an optional requested aircraft ID.

    Args:
        requested: Explicit aircraft ID from CLI, query param, or ``config.ini``,
            or ``None``/empty to choose the default registered aircraft.

    Returns:
        Validated lowercase ``aircraft_id``.

    Raises:
        ValueError: If ``requested`` is non-empty and not registered.
        RuntimeError: If no aircraft modules exist at all.
    """
    if requested is None or not requested.strip():
        return get_default_aircraft_id()
    return get_aircraft(requested).metadata.aircraft_id


def find_aircraft_for_dcs_name(dcs_name: str) -> AircraftModule | None:
    """Find the first registered aircraft module matching a DCS aircraft name.

    Args:
        dcs_name: Aircraft name reported by ``LoGetSelfData().Name``.

    Returns:
        Matching ``AircraftModule``, or ``None`` if unsupported.
    """
    if not dcs_name:
        return None
    for module in discover_aircraft().values():
        try:
            if module.matches_dcs_aircraft(dcs_name):
                return module
        except Exception:
            logger.exception(
                "Error matching DCS aircraft %r in module %s",
                dcs_name,
                module.metadata.aircraft_id,
            )
    return None
