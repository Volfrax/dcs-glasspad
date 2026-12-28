"""Build a normalized JSON layout schema for all DCS C-130J CNI-MU pages.

This script runs the C-130J module's own Lua page definition files inside a
sandboxed Lua runtime (via ``lupa``). Every visible ``ceStringPoly`` element is
captured in exact DCS creation order together with its logical coordinates,
alignment, font size, invert flag, printf format strings, controller names, and
toggle-group metadata.

Because DCS's ``list_indication()`` omits coordinates, font size, and invert
flags at runtime (and assigns random GUIDs to most elements), this generated
schema lets the backend map live runtime text back onto the exact CNI-MU layout
without modifying any DCS install files.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

from lupa import LuaRuntime

# Default path to the C-130J cockpit scripts in DCS World Beta.
DEFAULT_DCS_SCRIPTS = Path(r"D:\DCS World\Beta\Mods\aircraft\C130J\Cockpit\Scripts")
DEFAULT_OUTPUT_PATH = Path(__file__).resolve().parent.parent / "data" / "cni_pages.json"

# Coordinate bounds derived from CNI_MU/definitions.lua (in meters).
SCREEN_WIDTH_M = 0.104
SCREEN_HEIGHT_M = 0.07
# Top of title area down to bottom of scratchpad line, mapped into [0.055, 0.945].
Y_TOP_M = 0.0320
Y_BOTTOM_M = -0.0410
Y_NORM_MIN = 0.055
Y_NORM_MAX = 0.945

# Lua shim that replaces DCS-only helper modules (elements_defs, materials)
# while preserving the exact numeric constants used by CNI_MU/definitions.lua.
DCS_STUB_PREAMBLE = r"""
METERS = 1
FOV = 0
MILLIMETERS = 0.001
DISPLAY_DEFAULT_LEVEL = 4

h_clip_relations = {
    COMPARE = 1,
    REWRITE_LEVEL = 2,
    INCREASE_LEVEL = 3,
    DECREASE_LEVEL = 4,
    INCREASE_IF_LEVEL = 5,
    DECREASE_IF_LEVEL = 6,
    NULL = 0,
}

blend_mode = {
    IBM_NO_WRITECOLOR = 0,
    IBM_REGULAR = 1,
    IBM_REGULAR_ADDITIVE_ALPHA = 2,
    IBM_REGULAR_RGB_ONLY = 3,
    IBM_REGULAR_RGB_ONLY_ADDITIVE_ALPHA = 4,
    IBM_ONLY_ALPHA = 5,
}

indicator_types = { COMMON = 1, COLLIMATOR = 2, HELMET = 3 }
render_purpose = { GENERAL = 1, HUD_ONLY_VIEW = 2, SCREENSPACE_INSIDE_COCKPIT = 3 }
default_box_indices = { 0, 1, 2, 0, 2, 3 }

function SetScale(scale) end
function GetScale() return 1 end
function GetAspect() return 1.0 end
function MakeMaterial(name, color) return name or "mat" end
function MakeFont(desc, color, name) return name or "font" end
function create_guid_string()
    __guid_counter = (__guid_counter or 0) + 1
    return "el_" .. tostring(__guid_counter)
end

-- Keep track of every element registered with Add/AddGeneral in exact order.
__elements = {}
__seq = 0
__current_toggle_meta = nil

function CreateElement(kind)
    return { _kind = kind }
end

local function __record_element(el)
    if type(el) ~= "table" then return end
    __seq = __seq + 1
    el._seq = __seq
    if __current_toggle_meta ~= nil then
        -- Shallow copy so each element can receive its own role override.
        local meta = {}
        for k, v in pairs(__current_toggle_meta) do meta[k] = v end
        el._toggle_meta = meta
    end
    __elements[#__elements + 1] = el
end

function Add(el)
    __record_element(el)
end

function AddGeneral(el)
    el.level = DISPLAY_DEFAULT_LEVEL
    __record_element(el)
end

-- Minimal lfs stub referenced at the bottom of CNI_MU/definitions.lua.
local __lfs_stub = {
    attributes = function() return nil end,
    mkdir = function() return true end,
}

local __real_require = require
function require(modname)
    if modname == "lfs" then
        return __lfs_stub
    end
    return __real_require(modname)
end
"""

# Lua wrapper installed immediately after CNI_MU/definitions.lua executes.
# Captures un-shifted logical Y positions (undoing the +/-0.01 SMALL_FONT_CNI
# hack in definitions.lua) and attaches rich toggle-group metadata.
DEFINITIONS_WRAPPER_LUA = r"""
local __group_counter = 0
local function __next_group_id(prefix)
    __group_counter = __group_counter + 1
    return (prefix or "grp") .. "_" .. tostring(__group_counter)
end

local __orig_add_cni_el = add_cni_el
-- Guard against pages (e.g. comm_tune_1.lua line 36 for i=5) that index cni_lines_[13].
if cni_lines_ and cni_lines_[13] == nil and cni_lines_[12] ~= nil then
    cni_lines_[13] = cni_lines_[12] - line_gap
end
function add_cni_el(alignment, hpos, vpos, controller, strdefs, fmt, value, invert)
    local before_n = #__elements
    __orig_add_cni_el(alignment, hpos, vpos, controller, strdefs, fmt, value, invert)
    -- Record the true logical vpos before definitions.lua's +/-0.01 small-font shift.
    local logical_vpos = vpos
    if vpos == cni_lines_[2] then
        logical_vpos = logical_vpos + line_gap * 0.15
    end
    for i = before_n + 1, #__elements do
        __elements[i]._logical_x = hpos
        __elements[i]._logical_y = logical_vpos
        __elements[i]._is_large = (strdefs == LARGE_FONT_CNI)
        __elements[i]._is_small0 = (strdefs == SMALL_FONT_CNI0)
        __elements[i]._is_invert = (invert == true)
    end
end

local __orig_add_cni_toggle = add_cni_toggle
function add_cni_toggle(words, hpos, vpos, controller_on, controller_off, background, h_adj)
    local before_n = #__elements
    local ctrl_on_name = (type(controller_on) == "table" and controller_on[1]) or tostring(controller_on)
    local ctrl_off_name = (type(controller_off) == "table" and controller_off[1]) or tostring(controller_off)
    local gid = __next_group_id("tog_" .. tostring(ctrl_on_name))
    __orig_add_cni_toggle(words, hpos, vpos, controller_on, controller_off, background, h_adj)
    -- add_cni_toggle emits 7 elements in fixed order:
    -- 1: base_on (ceSimple), 2: base_off (ceSimple), 3: "/" center,
    -- 4: left_on (child of base_on), 5: right_off (child of base_on),
    -- 6: left_off (child of base_off), 7: right_on (child of base_off).
    local base_on = __elements[before_n + 1]
    local base_off = __elements[before_n + 2]
    local slash_el = __elements[before_n + 3]
    local left_on = __elements[before_n + 4]
    local right_off = __elements[before_n + 5]
    local left_off = __elements[before_n + 6]
    local right_on = __elements[before_n + 7]

    local side = (hpos == lpos) and "left" or "right"
    local base_x = (h_adj ~= nil) and (hpos + h_adj) or hpos

    if slash_el then
        slash_el._logical_x = (slash_el.init_pos and slash_el.init_pos[1]) or base_x
        slash_el._logical_y = vpos
        slash_el._is_large = true
        slash_el._is_invert = false
        slash_el._toggle_meta = {
            group_id = gid, kind = "cni_toggle", role = "sep",
            side = side, option_count = 2, option_idx = -1,
            option_label = "/", ctrl_on = ctrl_on_name, ctrl_off = ctrl_off_name,
        }
    end
    local function tag(el, opt_idx, label, role, container_role)
        if not el then return end
        el._logical_x = (el.init_pos and el.init_pos[1]) or base_x
        el._logical_y = vpos
        el._is_large = (role == "on")
        el._is_invert = (role == "on" and background == true)
        el._toggle_meta = {
            group_id = gid, kind = "cni_toggle", role = role,
            side = side, option_count = 2, option_idx = opt_idx,
            option_label = label, container_role = container_role,
            ctrl_on = ctrl_on_name, ctrl_off = ctrl_off_name,
            ctrl = (container_role == "on") and ctrl_on_name or ctrl_off_name,
        }
    end
    tag(left_on, 0, words[1], "on", "on")
    tag(right_off, 1, words[2], "off", "on")
    tag(left_off, 0, words[1], "off", "off")
    tag(right_on, 1, words[2], "on", "off")
    if base_on then base_on._logical_y = vpos end
    if base_off then base_off._logical_y = vpos end
end

local __orig_add_multi_left = add_multi_toggle_left
function add_multi_toggle_left(idx, base_controller_, labels, ctrl_stubs, box, all_lower, vadj, offset_)
    local before_n = #__elements
    local gid = __next_group_id("multi_" .. tostring(base_controller_))
    __orig_add_multi_left(idx, base_controller_, labels, ctrl_stubs, box, all_lower, vadj, offset_)
    local count = #labels
    local cursor = before_n + 1
    for i = 1, count do
        local stub = ctrl_stubs[i]
        local ctrl_base = tostring(base_controller_) .. tostring(stub)
        local lbl = labels[i]
        local label_str = (type(lbl) == "table") and tostring(lbl[1] or "") or tostring(lbl)
        local on_el = __elements[cursor]
        local off_el = __elements[cursor + 1]
        cursor = cursor + 2
        if on_el then
            on_el._toggle_meta = {
                group_id = gid, kind = "multi", side = "left",
                role = "on", option_idx = i - 1, option_count = count,
                option_label = label_str, ctrl = ctrl_base .. "_on",
                ctrl_base = ctrl_base, box = (box == true),
            }
        end
        if off_el then
            off_el._toggle_meta = {
                group_id = gid, kind = "multi", side = "left",
                role = "off", option_idx = i - 1, option_count = count,
                option_label = label_str, ctrl = ctrl_base .. "_off",
                ctrl_base = ctrl_base, box = (box == true),
            }
        end
        if i < count then
            local sep_on = __elements[cursor]
            local sep_off = __elements[cursor + 1]
            cursor = cursor + 2
            for _, sel in ipairs({sep_on, sep_off}) do
                if sel then
                    -- DCS advances all_lower multi-toggle separators by SMALL_FONT_CNI0 width,
                    -- so mark them small0 to avoid clipping the neighboring option text.
                    if all_lower == true then
                        sel._is_large = false
                        sel._is_small0 = true
                    end
                    sel._toggle_meta = {
                        group_id = gid, kind = "multi", side = "left",
                        role = "sep", option_idx = i - 1, option_count = count,
                        option_label = "/", ctrl_base = ctrl_base,
                    }
                end
            end
        end
    end
end

local __orig_add_multi_right = add_multi_toggle_right
function add_multi_toggle_right(idx, base_controller_, labels, ctrl_stubs, box, all_lower, vadj, has_slash, all_upper, offset_)
    local before_n = #__elements
    local gid = __next_group_id("multi_" .. tostring(base_controller_))
    __orig_add_multi_right(idx, base_controller_, labels, ctrl_stubs, box, all_lower, vadj, has_slash, all_upper, offset_)
    local count = #labels
    local cursor = before_n + 1
    for i = 1, count do
        local stub = ctrl_stubs[i]
        local ctrl_base = tostring(base_controller_) .. tostring(stub)
        local lbl = labels[i]
        local label_str = (type(lbl) == "table") and tostring(lbl[1] or "") or tostring(lbl)
        local on_el = __elements[cursor]
        local off_el = __elements[cursor + 1]
        cursor = cursor + 2
        if on_el then
            on_el._toggle_meta = {
                group_id = gid, kind = "multi", side = "right",
                role = "on", option_idx = i - 1, option_count = count,
                option_label = label_str, ctrl = ctrl_base .. "_on",
                ctrl_base = ctrl_base, box = (box == true),
            }
        end
        if off_el then
            off_el._toggle_meta = {
                group_id = gid, kind = "multi", side = "right",
                role = "off", option_idx = i - 1, option_count = count,
                option_label = label_str, ctrl = ctrl_base .. "_off",
                ctrl_base = ctrl_base, box = (box == true),
            }
        end
        if i < count then
            local sep_on = __elements[cursor]
            local sep_off = __elements[cursor + 1]
            cursor = cursor + 2
            for _, sel in ipairs({sep_on, sep_off}) do
                if sel then
                    if all_lower == true then
                        sel._is_large = false
                        sel._is_small0 = true
                    end
                    sel._toggle_meta = {
                        group_id = gid, kind = "multi", side = "right",
                        role = "sep", option_idx = i - 1, option_count = count,
                        option_label = "/", ctrl_base = ctrl_base,
                    }
                end
            end
        end
    end
end
"""

# Known links from C-130J controller names to external DCS radio devices or
# cockpit params so the backend can settle toggles automatically.
RADIO_POWER_CONTROLLERS = {
    "uhf1_power_": "uhf1",
    "uhf2_power_": "uhf2",
    "vhf1_power_": "vhf1",
    "vhf2_power_": "vhf2",
    "hf1_power_": "hf1",
    "hf2_power_": "hf2",
    "tac1_power_": "tac1",
    "tac2_power_": "tac2",
    "vor1_power_": "vor1",
    "vor2_power_": "vor2",
    "adf1_power_": "adf1",
    "adf2_power_": "adf2",
}

PARAM_TOGGLE_RULES: dict[str, dict[str, Any]] = {
    "power_up_av_init_on": {"param": "MASTER_AV_STATE", "when": 1.0},
    "power_up_av_init_off": {"param": "MASTER_AV_STATE", "when": 0.0},
    "power_up_autonav_on": {"param": "AUTONAV_STATE", "when": 1.0},
    "power_up_autonav_off": {"param": "AUTONAV_STATE", "when": 0.0},
    "uhf1_guard_on": {"param": "UHF1_GUARD_RCV", "when": "1"},
    "uhf1_guard_off": {"param": "UHF1_GUARD_RCV", "when": "0"},
    "uhf2_guard_on": {"param": "UHF2_GUARD_RCV", "when": "1"},
    "uhf2_guard_off": {"param": "UHF2_GUARD_RCV", "when": "0"},
    "iff_mode_1_on": {"param": "IFF_MODE_1_STATUS", "when": "1"},
    "iff_mode_1_out": {"param": "IFF_MODE_1_STATUS", "when": "-1"},
    "iff_mode_2_on": {"param": "IFF_MODE_2_STATUS", "when": "1"},
    "iff_mode_2_out": {"param": "IFF_MODE_2_STATUS", "when": "-1"},
    "iff_mode_3_on": {"param": "IFF_MODE_3_STATUS", "when": "1"},
    "iff_mode_3_out": {"param": "IFF_MODE_3_STATUS", "when": "-1"},
    "iff_mode_4_on": {"param": "IFF_MODE_4_STATUS", "when": "1"},
    "iff_mode_4_out": {"param": "IFF_MODE_4_STATUS", "when": "-1"},
    "iff_mode_c_on": {"param": "IFF_MODE_C_STATUS", "when": "1"},
    "iff_mode_c_out": {"param": "IFF_MODE_C_STATUS", "when": "-1"},
    "iff_mode_s_on": {"param": "IFF_MODE_S_STATUS", "when": "1"},
    "iff_mode_s_out": {"param": "IFF_MODE_S_STATUS", "when": "-1"},
    "iff_mic_ident_on": {"param": "IFF_MIC_IDENT", "when": "1"},
    "iff_mic_ident_off": {"param": "IFF_MIC_IDENT", "when": "-1"},
    "iff_code_ident_on": {"param": "IFF_IDENT", "when": "1"},
    "iff_code_code_on": {"param": "IFF_IDENT", "when": "0"},
}


def lua_table_to_python(value: Any) -> Any:
    """Recursively convert lupa tables into plain Python lists or dicts.

    Args:
        value: Arbitrary value returned from a Lua runtime.

    Returns:
        A JSON-serializable Python object (list, dict, primitive, or None).
    """
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if not hasattr(value, "keys"):
        return str(value)

    keys = list(value.keys())
    if not keys:
        return []

    # Treat contiguous 1-based integer keys as a Lua array.
    if all(isinstance(k, int) for k in keys) and sorted(keys) == list(range(1, len(keys) + 1)):
        return [lua_table_to_python(value[k]) for k in range(1, len(keys) + 1)]

    return {str(k): lua_table_to_python(value[k]) for k in keys}


def normalize_x(x_m: float) -> float:
    """Normalize a DCS CNI-MU X coordinate (meters) into [0, 1].

    Args:
        x_m: Horizontal coordinate in meters relative to display center.

    Returns:
        Normalized horizontal position where 0 is left edge and 1 is right edge.
    """
    return round((x_m / SCREEN_WIDTH_M) + 0.5, 5)


def normalize_y(y_m: float) -> float:
    """Normalize a DCS CNI-MU Y coordinate (meters) into [0, 1] top-down.

    Args:
        y_m: Vertical coordinate in meters relative to display center.

    Returns:
        Normalized vertical position where 0 is top edge and 1 is bottom edge.
    """
    ratio = (Y_TOP_M - y_m) / (Y_TOP_M - Y_BOTTOM_M)
    return round(Y_NORM_MIN + ratio * (Y_NORM_MAX - Y_NORM_MIN), 5)


def parse_init_gen(scripts_root: Path) -> list[tuple[str, int, str]]:
    """Parse CNI_MU/init_gen.lua to extract page names, numeric IDs, and Lua paths.

    Args:
        scripts_root: Path to DCS C130J ``Cockpit/Scripts`` directory.

    Returns:
        List of ``(page_name, page_id, relative_script_path)`` tuples sorted by ID.
    """
    init_path = scripts_root / "CNI_MU" / "init_gen.lua"
    source = init_path.read_text(encoding="utf-8", errors="replace")

    lua = LuaRuntime(unpack_returned_tuples=True)
    lua.execute(DCS_STUB_PREAMBLE)
    lua.execute(
        f"""
        LockOn_Options = {{
            script_path = "",
            common_script_path = "__common__/",
        }}
        function dofile(path) end
        """
    )
    lua.execute(source)

    globals_tbl = lua.globals()
    subsets = globals_tbl["page_subsets"]

    # Map numeric page IDs back to their uppercase constant names in init_gen.lua.
    id_to_name: dict[int, str] = {}
    for match in re.finditer(r"^\s*([A-Z][A-Z0-9_]+)\s*=\s*(\d+)\s*$", source, re.MULTILINE):
        id_to_name[int(match.group(2))] = match.group(1)

    pages: list[tuple[str, int, str]] = []
    for page_id in sorted(subsets.keys()):
        if not isinstance(page_id, int):
            continue
        rel_path = str(subsets[page_id])
        name = id_to_name.get(page_id, f"PAGE_{page_id}")
        pages.append((name, page_id, rel_path))
    return pages


def _make_dofile_handler(lua: LuaRuntime, scripts_root: Path):
    """Build a sandboxed ``dofile`` loader for C-130J Lua page scripts.

    Skips DCS engine common files (``elements_defs.lua``, ``materials.lua``)
    that are already stubbed, executes real C-130J Lua helpers/pages, and
    installs our toggle-metadata wrapper right after ``CNI_MU/definitions.lua``.

    Args:
        lua: Active LuaRuntime sandbox.
        scripts_root: Path to DCS C130J ``Cockpit/Scripts`` directory.

    Returns:
        Callable to bind to Lua's global ``dofile``.
    """
    loaded_once: set[str] = set()
    script_prefix = scripts_root.as_posix().rstrip("/") + "/"

    def _dofile(path: str) -> Any:
        norm = path.replace("\\", "/")
        lower = norm.lower()
        # Engine-provided definition files are replaced by DCS_STUB_PREAMBLE.
        if lower.startswith("__common__/") or lower.endswith("materials.lua"):
            return None

        if norm.startswith(script_prefix):
            file_path = Path(norm)
        elif Path(norm).is_absolute():
            file_path = Path(norm)
        else:
            file_path = scripts_root / norm

        if not file_path.exists():
            return None

        code = file_path.read_text(encoding="utf-8", errors="replace")
        result = lua.execute(code)

        # Install wrappers immediately after CNI_MU/definitions.lua defines helpers.
        key = str(file_path.resolve()).lower()
        if lower.endswith("cni_mu/definitions.lua") and key not in loaded_once:
            loaded_once.add(key)
            lua.execute(DEFINITIONS_WRAPPER_LUA)
        return result

    return _dofile


def _extract_controller_names(controllers_py: Any) -> list[str]:
    """Extract string controller identifiers from a Lua element's controllers list.

    Args:
        controllers_py: Converted Python representation of ``el.controllers``.

    Returns:
        Flat list of non-empty controller name strings.
    """
    names: list[str] = []
    if not isinstance(controllers_py, list):
        return names
    for item in controllers_py:
        if isinstance(item, list) and item:
            if isinstance(item[0], str) and item[0]:
                names.append(item[0])
        elif isinstance(item, str) and item:
            names.append(item)
    return names


def _detect_external_link(ctrl_names: list[str]) -> dict[str, Any] | None:
    """Identify whether a controller can be cross-checked against DCS radios/params.

    Args:
        ctrl_names: Controller names attached to an element or toggle group.

    Returns:
        External binding descriptor dict, or None if no external readout exists.
    """
    for name in ctrl_names:
        for prefix, radio_id in RADIO_POWER_CONTROLLERS.items():
            if name.startswith(prefix):
                return {"type": "radio_power", "radio": radio_id, "ctrl": name}
        if name in PARAM_TOGGLE_RULES:
            rule = PARAM_TOGGLE_RULES[name]
            return {"type": "cockpit_param", "param": rule["param"], "when": rule["when"], "ctrl": name}
    return None


_PAIR_CTRL_RE = re.compile(r"^(.+?)_(on|off)(?:_(p|cp))?$")
_SKIP_INVERT_PAIR_CTRLS = {"cni_sp", "scratch", "scratch_error"}


def _detect_standalone_pairs(elements: list[dict[str, Any]]) -> None:
    """Tag standalone ``_on``/``_off`` pairs and numeric-arg invert pairs.

    Pass 1 handles direct ``foo_on`` / ``foo_off`` (plus seat-suffixed
    ``foo_on_p`` / ``foo_off_p`` / ``foo_on_cp`` / ``foo_off_cp``) calls such as
    ``power_up.lua``, ``told_landing_1.lua``, ``nav_ctrl_1.lua``,
    ``nav_ctrl_2.lua``, and ``told_index.lua``. Elements sharing a controller
    base across distinct ``ctrl_arg`` indices (e.g. ``told_init_to_field`` 1..6)
    are kept in separate groups.

    Pass 2 catches two-element slots that share one controller name and differ
    in ``invert`` (e.g. ``ecb_reset``, ``ecb_pull``, ``cursor_tgt_name``).

    Args:
        elements: Ordered list of extracted element dicts for one page.
    """
    pair_buckets: dict[tuple[str, int | None], list[tuple[dict[str, Any], str, str]]] = {}
    for el in elements:
        if el.get("toggle_group") is not None:
            continue
        ctrl_arg = el.get("ctrl_arg")
        for ctrl in el.get("controllers", []):
            match = _PAIR_CTRL_RE.match(ctrl)
            if not match:
                continue
            base, role = match.group(1), match.group(2)
            pair_buckets.setdefault((base, ctrl_arg), []).append((el, ctrl, role))

    valid_buckets: list[tuple[str, int | None, list[tuple[dict[str, Any], str, str]]]] = []
    args_by_base: dict[str, set[int]] = {}
    for (base, ctrl_arg), entries in pair_buckets.items():
        roles_present = {role for _, _, role in entries}
        if "on" in roles_present and "off" in roles_present and len(entries) >= 2:
            valid_buckets.append((base, ctrl_arg, entries))
            if ctrl_arg is not None:
                args_by_base.setdefault(base, set()).add(ctrl_arg)

    for base, ctrl_arg, entries in valid_buckets:
        if ctrl_arg is not None and len(args_by_base.get(base, ())) > 1:
            group_id = f"pair_{base}_{ctrl_arg}"
        else:
            group_id = f"pair_{base}"
        fallback_label = next(
            ((m.get("value") or "").strip() for m, _, _ in entries if (m.get("value") or "").strip()),
            "",
        )
        for m, ctrl, role in entries:
            if m.get("toggle_group") is not None:
                continue
            raw_val = m.get("value")
            m["toggle_group"] = {
                "group_id": group_id,
                "kind": "pair",
                "role": role,
                "option_idx": 0,
                "option_count": 1,
                "option_label": raw_val if raw_val else fallback_label,
                "ctrl_base": base,
                "ctrl": ctrl,
            }

    # Pass 2: numeric-arg (ctrl, 0/1) invert pairs at identical coordinates.
    slot_buckets: dict[tuple[float, float, str], list[dict[str, Any]]] = {}
    for el in elements:
        if el.get("toggle_group") is not None:
            continue
        ctrls = el.get("controllers", [])
        if any(c in _SKIP_INVERT_PAIR_CTRLS for c in ctrls):
            continue
        key = (round(el["x"], 3), round(el["y"], 3), el["align"])
        slot_buckets.setdefault(key, []).append(el)

    invert_slots_by_ctrl: dict[str, list[tuple[dict[str, Any], dict[str, Any]]]] = {}
    for els in slot_buckets.values():
        if len(els) != 2:
            continue
        a, b = els
        if len(a.get("controllers", [])) != 1 or len(b.get("controllers", [])) != 1:
            continue
        ctrl_name = a["controllers"][0]
        if ctrl_name != b["controllers"][0]:
            continue
        if bool(a.get("invert")) == bool(b.get("invert")):
            continue
        el_on, el_off = (a, b) if a.get("invert") else (b, a)
        invert_slots_by_ctrl.setdefault(ctrl_name, []).append((el_on, el_off))

    for ctrl_name, slots in invert_slots_by_ctrl.items():
        multi_slot = len(slots) > 1
        if multi_slot:
            slots.sort(key=lambda pair: (pair[0].get("ctrl_arg") if pair[0].get("ctrl_arg") is not None else 9999, pair[0]["y"]))
        for slot_idx, (el_on, el_off) in enumerate(slots):
            group_id = f"pair_{ctrl_name}_{slot_idx}" if multi_slot else f"pair_{ctrl_name}"
            label = el_on.get("value") or el_off.get("value") or ""
            for el, role in ((el_on, "on"), (el_off, "off")):
                el["toggle_group"] = {
                    "group_id": group_id,
                    "kind": "pair",
                    "role": role,
                    "option_idx": 0,
                    "option_count": 1,
                    "option_label": label,
                    "ctrl_base": ctrl_name,
                    "ctrl": ctrl_name,
                }


def _merge_linked_toggle_groups(elements: list[dict[str, Any]]) -> None:
    """Merge multi-line / multi-pair mutually exclusive toggles into single groups.

    Handles three C-130J Lua patterns that build one logical rotary or
    selection group across multiple calls:
    1. Adjacent numbered static pairs on the same column (e.g. ``nav_db1`` /
       ``nav_db2`` on ``POWER_UP``).
    2. Radio ``ADF`` + ``BTH/MN`` 3-way rotaries on ``UHF1`` and ``UHF2``.
    3. Flaps header rows (``0 / 50 / 100 / MAX``) on ``TOLD_LANDING_1`` / ``2``.

    Args:
        elements: Ordered list of extracted element dicts for one page.
    """
    # Collect elements grouped by their current toggle group_id.
    by_gid: dict[str, list[dict[str, Any]]] = {}
    for el in elements:
        tg = el.get("toggle_group")
        if tg and tg.get("group_id"):
            by_gid.setdefault(tg["group_id"], []).append(el)

    # 1. Adjacent numbered static pair series (e.g. pair_nav_db1 + pair_nav_db2).
    series: dict[str, list[tuple[int, str, list[dict[str, Any]]]]] = {}
    for gid, members in by_gid.items():
        if not members or members[0]["toggle_group"].get("kind") != "pair":
            continue
        base = members[0]["toggle_group"].get("ctrl_base", "")
        match = re.match(r"^(.+?)(\d+)$", base)
        if not match:
            continue
        prefix, num_str = match.group(1), match.group(2)
        if all((m.get("value") or "").strip() for m in members):
            series.setdefault(prefix, []).append((int(num_str), gid, members))

    for prefix, items in series.items():
        if len(items) < 2:
            continue
        items.sort(key=lambda t: t[0])
        xs = [m["x"] for _, _, ms in items for m in ms]
        ys = sorted(ms[0]["y"] for _, _, ms in items)
        same_column = (max(xs) - min(xs)) < 0.05
        adjacent_lines = all((ys[i + 1] - ys[i]) < 0.12 for i in range(len(ys) - 1))
        if not (same_column and adjacent_lines):
            continue

        merged_gid = f"multi_{prefix}"
        count = len(items)
        for opt_idx, (_, _, members) in enumerate(items):
            for m in members:
                tg = m["toggle_group"]
                tg["group_id"] = merged_gid
                tg["kind"] = "multi"
                tg["option_idx"] = opt_idx
                tg["option_count"] = count
                tg["side"] = "left" if m["x"] < 0.5 else "right"
                tg["ctrl_base"] = prefix

    # 2. Merge pair_<radio>_adf_adf into multi_<radio>_adf__* as option 0 ("ADF").
    # Re-index by current group_id after step 1.
    by_gid = {}
    for el in elements:
        tg = el.get("toggle_group")
        if tg and tg.get("group_id"):
            by_gid.setdefault(tg["group_id"], []).append(el)

    for gid, members in list(by_gid.items()):
        m = re.match(r"^pair_(.+)_adf_adf$", gid)
        if not m:
            continue
        radio_prefix = m.group(1)
        target_gid = next(
            (g for g in by_gid if g.startswith(f"multi_{radio_prefix}_adf_")),
            None,
        )
        if not target_gid:
            continue
        target_members = by_gid[target_gid]
        old_count = target_members[0]["toggle_group"].get("option_count", 2)
        new_count = old_count + 1
        for el in target_members:
            tg = el["toggle_group"]
            if tg.get("option_idx", -1) >= 0:
                tg["option_idx"] += 1
            tg["option_count"] = new_count
        for el in members:
            tg = el["toggle_group"]
            tg["group_id"] = target_gid
            tg["kind"] = "multi"
            tg["option_idx"] = 0
            tg["option_count"] = new_count
            tg["option_label"] = "ADF"
            tg["side"] = target_members[0]["toggle_group"].get("side", "right")

    # 3. Merge TOLD_LANDING_1 / TOLD_LANDING_2 flaps header pairs into one 4-way group.
    flaps_order = [
        ("pair_told_landing_flaps_0", "0"),
        ("pair_told_landing_flaps_50", "50"),
        ("pair_told_landing_flaps_100", "100"),
        ("pair_told_landing_flaps_max", "MAX"),
    ]
    present_flaps = [(gid, lbl) for gid, lbl in flaps_order if gid in by_gid]
    if len(present_flaps) >= 2:
        merged_gid = "multi_told_landing_flaps"
        count = len(present_flaps)
        for opt_idx, (gid, lbl) in enumerate(present_flaps):
            for el in by_gid[gid]:
                tg = el["toggle_group"]
                tg["group_id"] = merged_gid
                tg["kind"] = "multi"
                tg["option_idx"] = opt_idx
                tg["option_count"] = count
                tg["option_label"] = lbl

    # 4. Merge NAV_CTRL_1 4-line INAV1 / INAV2 solution selectors.
    by_gid = {}
    for el in elements:
        tg = el.get("toggle_group")
        if tg and tg.get("group_id"):
            by_gid.setdefault(tg["group_id"], []).append(el)

    nav_sol_merges = [
        (
            "multi_nav_ctrl_1_sol_1",
            "left",
            [
                ("pair_nav_ctrl_1_egi1_sol", "EGI1"),
                ("pair_nav_ctrl_1_gps1_sol", "GPS1"),
                ("pair_nav_ctrl_1_ins1_sol", "INS1"),
                ("pair_nav_ctrl_1_ins1_rad_sol", "INS1/RAD"),
            ],
        ),
        (
            "multi_nav_ctrl_1_sol_2",
            "right",
            [
                ("pair_nav_ctrl_1_egi2_sol", "EGI2"),
                ("pair_nav_ctrl_1_gps2_sol", "GPS2"),
                ("pair_nav_ctrl_1_ins2_sol", "INS2"),
                ("pair_nav_ctrl_1_ins2_rad_sol", "INS2/RAD"),
            ],
        ),
    ]
    for merged_gid, side, items in nav_sol_merges:
        present = [(gid, lbl) for gid, lbl in items if gid in by_gid]
        if len(present) < 2:
            continue
        count = len(present)
        for opt_idx, (gid, lbl) in enumerate(present):
            for el in by_gid[gid]:
                tg = el["toggle_group"]
                tg["group_id"] = merged_gid
                tg["kind"] = "multi"
                tg["side"] = side
                tg["option_idx"] = opt_idx
                tg["option_count"] = count
                tg["option_label"] = lbl

    # 5. Merge HF1 / HF2 2-line 4-way radio mode selector (LV/UL + CW/AM).
    by_gid = {}
    for el in elements:
        tg = el.get("toggle_group")
        if tg and tg.get("group_id"):
            by_gid.setdefault(tg["group_id"], []).append(el)

    hf_lv_ul: dict[str, list[dict[str, Any]]] = {}
    hf_cw_am: dict[str, list[dict[str, Any]]] = {}
    for gid, members in by_gid.items():
        if not members or members[0]["toggle_group"].get("kind") != "multi":
            continue
        labels = {
            str(m["toggle_group"].get("option_label", "")).strip().upper()
            for m in members
            if m["toggle_group"].get("role") in ("on", "off")
        }
        base_ctrl = members[0]["toggle_group"].get("ctrl_base", "")
        pfx_match = re.match(r"^(hf\d+_)", base_ctrl)
        if not pfx_match:
            continue
        prefix = pfx_match.group(1)
        if labels == {"LV", "UL"}:
            hf_lv_ul[prefix] = members
        elif labels == {"CW", "AM"}:
            hf_cw_am[prefix] = members

    hf_order = {"LV": 0, "UL": 1, "CW": 2, "AM": 3}
    for prefix, lv_members in hf_lv_ul.items():
        cw_members = hf_cw_am.get(prefix)
        if not cw_members:
            continue
        merged_gid = f"multi_{prefix}mode"
        for members, sep_idx in ((lv_members, 0), (cw_members, 2)):
            for el in members:
                tg = el["toggle_group"]
                tg["group_id"] = merged_gid
                tg["option_count"] = 4
                if tg.get("role") == "sep":
                    tg["option_idx"] = sep_idx
                else:
                    lbl = str(tg.get("option_label", "")).strip().upper()
                    if lbl in hf_order:
                        tg["option_idx"] = hf_order[lbl]

    # 6. Merge TOLD_IDX 6-line runway selector (pair_told_init_to_field_1..6).
    by_gid = {}
    for el in elements:
        tg = el.get("toggle_group")
        if tg and tg.get("group_id"):
            by_gid.setdefault(tg["group_id"], []).append(el)

    told_rwys: list[tuple[int, str]] = []
    for gid in by_gid:
        m = re.match(r"^pair_told_init_to_field_(\d+)$", gid)
        if m:
            told_rwys.append((int(m.group(1)), gid))
    if len(told_rwys) >= 2:
        told_rwys.sort(key=lambda t: t[0])
        merged_gid = "multi_told_init_to_field"
        count = len(told_rwys)
        for opt_idx, (_, gid) in enumerate(told_rwys):
            for el in by_gid[gid]:
                tg = el["toggle_group"]
                tg["group_id"] = merged_gid
                tg["kind"] = "multi"
                tg["side"] = "right"
                tg["option_idx"] = opt_idx
                tg["option_count"] = count

    # 7. Fix & merge PERF_INIT_CRZ CRZ SPEED (CAS / TAS / GS).
    # In perf_init_crz.lua, "AAA/", "BBBB/", and "BBBB" are width placeholders;
    # at runtime the C++ controllers emit live numeric speeds (e.g. "250/", "320/", "310").
    crz_speed_spec = (
        ("crz_speed_cas_", 0, "CAS", ["%s/"]),
        ("crz_speed_tas_", 1, "TAS", ["%s/"]),
        ("crz_speed_gs_", 2, "GS", ["%s"]),
    )
    crz_hits: list[tuple[dict[str, Any], int, str, list[str]]] = []
    for el in elements:
        tg = el.get("toggle_group")
        if not tg:
            continue
        ctrls = el.get("controllers", [])
        for prefix, opt_idx, label, fmts in crz_speed_spec:
            if any(c.startswith(prefix) for c in ctrls):
                crz_hits.append((el, opt_idx, label, fmts))
                break
    if crz_hits:
        for el, opt_idx, label, fmts in crz_hits:
            el["value"] = None
            el["formats"] = list(fmts)
            tg = el["toggle_group"]
            tg["group_id"] = "multi_crz_speed"
            tg["kind"] = "multi"
            tg["side"] = "left"
            tg["option_idx"] = opt_idx
            tg["option_count"] = 3
            tg["option_label"] = label


_PRINTF_SPEC_RE = re.compile(r"%[-+ #0]*(?:\d+)?(?:\.\d*)?[sdif]")
_DASH_PLACEHOLDER_RE = re.compile(r"[-—]+")


def _promote_dynamic_value_placeholders(elements: list[dict[str, Any]]) -> None:
    """Convert controller-backed static placeholder ``value`` strings into ``formats``.

    Several C-130J Lua pages put layout placeholders, printf specs, or dashed
    input fields inside ``value`` (with ``fmt = nil``) and overwrite the text
    from C++ controllers at runtime. Leaving them as strict static literals
    causes live values to be dropped during alignment.

    Args:
        elements: Extracted ``ceStringPoly`` elements for a single page, mutated in place.
    """
    for el in elements:
        if el.get("name") == "cni_title" or el.get("formats"):
            continue
        val = el.get("value")
        ctrls = el.get("controllers") or []
        if val is None or not ctrls:
            continue

        # 1. ECB HDD toggle: "HDD  " is overwritten with "HDD 1".."HDD 4".
        # Keep toggle_group["group_id"] and option_label untouched for vanilla_defaults.json.
        if val.strip() == "HDD" and any(c.startswith("ecb_hdd_on_") for c in ctrls):
            el["value"] = None
            el["formats"] = ["HDD %s"]
        # 2. Printf format accidentally placed in value (e.g. "<%s" on CARP_* L6).
        elif _PRINTF_SPEC_RE.search(val):
            el["formats"] = [val]
            el["value"] = None
        # 3. Controller-backed all-dash placeholders (e.g. "-----", "—————").
        elif _DASH_PLACEHOLDER_RE.fullmatch(val.strip()):
            el["formats"] = ["%s"]
            el["value"] = None


def _build_toggle_groups(elements: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Aggregate per-element toggle metadata into page-level toggle group entries.

    Args:
        elements: Extracted ``ceStringPoly`` elements for a single page.

    Returns:
        List of toggle group summary dicts ordered by first appearance.
    """
    groups: dict[str, dict[str, Any]] = {}
    for el in elements:
        tg = el.get("toggle_group")
        if not tg:
            continue
        gid = tg["group_id"]
        if gid not in groups:
            groups[gid] = {
                "group_id": gid,
                "kind": tg["kind"],
                "side": tg.get("side", "center"),
                "option_count": tg.get("option_count", 2),
                "options": {},
                "element_seqs": [],
                "external_links": [],
                "y": el["y"],
            }
        grp = groups[gid]
        grp["element_seqs"].append(el["seq"])
        opt_idx = tg.get("option_idx", -1)
        if opt_idx >= 0 and tg.get("role") in ("on", "off"):
            opt_key = str(opt_idx)
            if opt_key not in grp["options"]:
                grp["options"][opt_key] = {
                    "option_idx": opt_idx,
                    "label": tg.get("option_label", ""),
                    "seqs": {"on": [], "off": []},
                    "ctrls": {"on": [], "off": []},
                }
            opt_entry = grp["options"][opt_key]
            opt_entry["seqs"][tg["role"]].append(el["seq"])
            if not opt_entry["label"] and tg.get("option_label"):
                opt_entry["label"] = tg["option_label"]
            if tg.get("ctrl"):
                opt_entry["ctrls"][tg["role"]].append(tg["ctrl"])

        ctrls_for_ext = list(el.get("controllers", []))
        if tg.get("ctrl") and tg["ctrl"] not in ctrls_for_ext:
            ctrls_for_ext.append(tg["ctrl"])
        ext = _detect_external_link(ctrls_for_ext)
        if ext and ext not in grp["external_links"]:
            grp["external_links"].append(ext)

    result: list[dict[str, Any]] = []
    for grp in groups.values():
        grp["options"] = [grp["options"][k] for k in sorted(grp["options"], key=int)]
        # Classify whether this group can be inherently distinguished from text alone.
        result.append(grp)
    return result


def parse_single_page(
    scripts_root: Path, page_name: str, page_id: int, rel_path: str
) -> dict[str, Any]:
    """Execute one CNI-MU page Lua file in a clean sandbox and extract its schema.

    Args:
        scripts_root: Path to DCS C130J ``Cockpit/Scripts`` directory.
        page_name: Constant name from ``init_gen.lua`` (e.g. ``POWER_UP``).
        page_id: Numeric page ID from ``init_gen.lua``.
        rel_path: Relative script path under ``scripts_root``.

    Returns:
        Schema dict containing ``page_name``, ``page_id``, ``elements``,
        ``title_patterns``, ``static_anchors``, and ``toggle_groups``.
    """
    lua = LuaRuntime(unpack_returned_tuples=True)
    lua.execute(DCS_STUB_PREAMBLE)
    lua.globals()["LockOn_Options"] = lua.table_from(
        {
            "script_path": scripts_root.as_posix().rstrip("/") + "/",
            "common_script_path": "__common__/",
        }
    )
    lua.globals()["dofile"] = _make_dofile_handler(lua, scripts_root)

    page_path = scripts_root / rel_path
    source = page_path.read_text(encoding="utf-8", errors="replace")
    lua.execute(source)

    raw_elements = lua.globals()["__elements"]
    elements: list[dict[str, Any]] = []

    for idx in range(1, len(raw_elements) + 1):
        el_lua = raw_elements[idx]
        kind = str(el_lua["_kind"] or "")
        # Only ceStringPoly produces entries in DCS list_indication() text output.
        if kind != "ceStringPoly":
            continue

        seq = len(elements)
        name = str(el_lua["name"] or f"el_{idx}")

        init_pos = lua_table_to_python(el_lua["init_pos"]) or [0.0, 0.0]
        raw_x = el_lua["_logical_x"]
        raw_y = el_lua["_logical_y"]
        x_m = float(raw_x) if raw_x is not None else float(init_pos[0])
        y_m = float(raw_y) if raw_y is not None else float(init_pos[1])

        align_full = str(el_lua["alignment"] or "LeftBottom")
        if align_full.startswith("Center"):
            align = "Center"
        elif align_full.startswith("Right"):
            align = "Right"
        else:
            align = "Left"

        is_large = el_lua["_is_large"]
        if is_large is None:
            is_large = True
        is_small0 = bool(el_lua["_is_small0"])
        is_invert = bool(el_lua["_is_invert"]) or (str(el_lua["material"] or "") == "cni_font_green_invert")

        value_raw = el_lua["value"]
        value = str(value_raw) if value_raw is not None else None

        formats_py = lua_table_to_python(el_lua["formats"])
        if isinstance(formats_py, str):
            formats = [formats_py]
        elif isinstance(formats_py, list):
            formats = [str(f) for f in formats_py if f is not None]
        else:
            formats = None

        controllers_py = lua_table_to_python(el_lua["controllers"])
        ctrl_names = _extract_controller_names(controllers_py)

        # Preserve numeric controller index args (e.g. {"cni_sp", 0} -> 0) for diagnostics.
        ctrl_arg = None
        if isinstance(controllers_py, list):
            for entry in controllers_py:
                if isinstance(entry, list) and len(entry) >= 2 and isinstance(entry[1], (int, float)):
                    ctrl_arg = int(entry[1])
                    break

        toggle_meta = lua_table_to_python(el_lua["_toggle_meta"])
        if not isinstance(toggle_meta, dict):
            toggle_meta = None

        elements.append(
            {
                "seq": seq,
                "name": name,
                "x": normalize_x(x_m),
                "y": normalize_y(y_m),
                "x_m": round(x_m, 6),
                "y_m": round(y_m, 6),
                "align": align,
                "font": "large" if is_large else ("small0" if is_small0 else "small"),
                "invert": is_invert,
                "value": value,
                "formats": formats,
                "controllers": ctrl_names,
                "ctrl_arg": ctrl_arg,
                "parent": str(el_lua["parent_element"]) if el_lua["parent_element"] else None,
                "toggle_group": toggle_meta,
            }
        )

    _detect_standalone_pairs(elements)
    _merge_linked_toggle_groups(elements)
    _promote_dynamic_value_placeholders(elements)
    toggle_groups = _build_toggle_groups(elements)

    # Identify title elements and static anchor strings used for page matching.
    title_entries: list[dict[str, Any]] = []
    static_anchors: list[str] = []
    for el in elements:
        if el["name"] == "cni_title":
            title_entries.append(
                {
                    "value": el["value"],
                    "formats": el["formats"],
                    "controllers": el["controllers"],
                }
            )
        if el["value"] is not None and el["value"].strip() and el["name"] != "cni_scratchpad":
            static_anchors.append(el["value"])

    return {
        "page_name": page_name,
        "page_id": page_id,
        "script": rel_path,
        "title_entries": title_entries,
        "static_anchors": static_anchors,
        "elements": elements,
        "toggle_groups": toggle_groups,
    }


def build_schema(scripts_root: Path, output_path: Path) -> dict[str, Any]:
    """Generate the complete CNI-MU JSON page schema across all registered pages.

    Args:
        scripts_root: Path to DCS C130J ``Cockpit/Scripts`` directory.
        output_path: Destination JSON file path.

    Returns:
        The full schema dictionary written to ``output_path``.
    """
    page_list = parse_init_gen(scripts_root)
    pages_out: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []

    for page_name, page_id, rel_path in page_list:
        # BASIC (indicator.lua) is a fallback template, not a real CNI-MU page.
        if page_name == "BASIC":
            continue
        full_path = scripts_root / rel_path
        if not full_path.exists():
            skipped.append({"page_name": page_name, "reason": f"missing file: {rel_path}"})
            continue
        try:
            page_schema = parse_single_page(scripts_root, page_name, page_id, rel_path)
            pages_out.append(page_schema)
        except Exception as exc:
            skipped.append({"page_name": page_name, "reason": str(exc)})

    schema = {
        "version": 1,
        "source": str(scripts_root),
        "page_count": len(pages_out),
        "skipped": skipped,
        "pages": pages_out,
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(schema, indent=2, ensure_ascii=False), encoding="utf-8")
    return schema


def main() -> None:
    """Parse CLI arguments and run schema generation."""
    parser = argparse.ArgumentParser(description="Build JSON layout schema for DCS C-130J CNI-MU pages.")
    parser.add_argument(
        "--dcs-c130j-scripts",
        type=Path,
        default=DEFAULT_DCS_SCRIPTS,
        help="Path to D:\\DCS World\\...\\Mods\\aircraft\\C130J\\Cockpit\\Scripts",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT_PATH,
        help="Output JSON file path",
    )
    args = parser.parse_args()

    schema = build_schema(args.dcs_c130j_scripts, args.output)
    print(f"Generated {schema['page_count']} pages -> {args.output}")
    if schema["skipped"]:
        print(f"Skipped {len(schema['skipped'])} pages:")
        for item in schema["skipped"]:
            print(f"  - {item['page_name']}: {item['reason']}")


if __name__ == "__main__":
    main()
