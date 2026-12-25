"""Rich Ollama-friendly tool schemas and argument normalization for windows-mcp."""

from __future__ import annotations

import copy
import json
from typing import Any

# Detailed tool descriptions + per-parameter guidance & examples tailored for local LLMs.
# Applied on top of the live schemas returned by windows-mcp without modifying the submodule.
TOOL_SCHEMA_OVERRIDES: dict[str, dict[str, Any]] = {
    "App": {
        "description": (
            "Launch, focus/switch to, or resize a Windows application. "
            "Examples: "
            'launch by name -> {"mode": "launch", "name": "Notepad"}; '
            'switch window -> {"mode": "switch", "name": "Chrome"}; '
            'resize/move -> {"mode": "resize", "name": "Notepad", "window_loc": [100, 100], "window_size": [800, 600]}; '
            'launch exe -> {"mode": "launch_executable", "executable": "C:\\\\Windows\\\\notepad.exe"}. '
            "Only pass parameters relevant to the chosen mode."
        ),
        "required": ["mode"],
        "properties": {
            "mode": {
                "type": "string",
                "enum": ["launch", "launch_executable", "switch", "resize"],
                "description": "Action: 'launch' (Start Menu app name), 'switch' (focus open window), 'resize' (move/resize window), or 'launch_executable' (run exe path).",
            },
            "name": {
                "type": "string",
                "description": "Application or window title (e.g. 'Notepad', 'Calculator', 'Chrome'). Required for launch, switch, resize. Do NOT use with mode='launch_executable'.",
            },
            "window_loc": {
                "type": "array",
                "items": {"type": "integer"},
                "description": "Target [x, y] top-left screen coordinates in pixels (2 integers). Only for mode='resize'.",
            },
            "window_size": {
                "type": "array",
                "items": {"type": "integer"},
                "description": "Target [width, height] in pixels (2 integers). Only for mode='resize'.",
            },
            "executable": {
                "type": "string",
                "description": "Full path to .exe file. Required ONLY when mode='launch_executable'.",
            },
            "args": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Optional list of command-line string arguments. Only for mode='launch_executable'.",
            },
            "cwd": {
                "type": "string",
                "description": "Optional working directory path. Only for mode='launch_executable'.",
            },
        },
    },
    "Snapshot": {
        "description": (
            "Inspect the current Windows desktop: returns open windows plus interactive UI elements "
            "with integer label IDs and [x, y] coordinates. Call Snapshot before Click or Type when you "
            "need element labels or coordinates. "
            'Example: {} or {"use_dom": true} for browser web page text.'
        ),
        "properties": {
            "use_vision": {
                "type": "boolean",
                "description": "Include a screenshot image (default false). Keep false for text-only models.",
            },
            "use_dom": {
                "type": "boolean",
                "description": "Set true to extract web page content inside a browser instead of browser chrome.",
            },
            "use_annotation": {
                "type": "boolean",
                "description": "Draw numbered boxes on screenshot when use_vision=true (default true).",
            },
            "use_ui_tree": {
                "type": "boolean",
                "description": "Extract interactive UI elements with labels and coordinates (default true).",
            },
            "display": {
                "type": "array",
                "items": {"type": "integer"},
                "description": "Optional list of 0-based monitor indices to capture, e.g. [0].",
            },
            "region": {
                "type": "array",
                "items": {"type": "integer"},
                "description": "Optional capture rectangle [left, top, right, bottom] in pixels.",
            },
            "max_tree_elements": {
                "type": "integer",
                "description": "Optional cap on number of UI elements returned (positive integer).",
            },
        },
    },
    "Screenshot": {
        "description": (
            "Capture a fast screenshot and list visible desktop windows without walking the UI tree. "
            "Use ListWindows when you want every open window (including minimized/background windows), "
            "or Snapshot when you need clickable element label IDs. "
            'Example: {} or {"display": [0]}.'
        ),
        "properties": {
            "use_annotation": {
                "type": "boolean",
                "description": "Draw annotation overlays (default false).",
            },
            "display": {
                "type": "array",
                "items": {"type": "integer"},
                "description": "Optional list of 0-based monitor indices, e.g. [0]. Omit to capture all monitors.",
            },
            "region": {
                "type": "array",
                "items": {"type": "integer"},
                "description": "Optional capture rectangle [left, top, right, bottom] in pixels.",
            },
            "save_path": {
                "type": "string",
                "description": "Optional absolute file path or directory to save the PNG screenshot.",
            },
        },
    },
    "Click": {
        "description": (
            "Click the mouse at an integer UI element label from the last Snapshot (preferred) OR at screen coordinates loc=[x, y]. "
            "Provide EITHER 'label' OR 'loc'. "
            'Examples: {"label": 12} or {"loc": [500, 300], "button": "left", "clicks": 1}.'
        ),
        "required": ["label"],
        "properties": {
            "loc": {
                "type": "array",
                "items": {"type": "integer"},
                "description": "Screen coordinates [x, y] as 2 integers, e.g. [420, 180]. Provide either loc or label.",
            },
            "label": {
                "type": "integer",
                "description": "Integer element ID from the most recent Snapshot output, e.g. 12. Provide either label or loc.",
            },
            "button": {
                "type": "string",
                "enum": ["left", "right", "middle"],
                "description": "Mouse button: 'left' (default), 'right', or 'middle'.",
            },
            "clicks": {
                "type": "integer",
                "description": "Number of clicks: 0=hover, 1=single click (default), 2=double click.",
            },
        },
    },
    "Type": {
        "description": (
            "Click a UI element (by integer 'label' from Snapshot OR 'loc'=[x, y]) and type text into it. "
            "ALWAYS provide 'text' AND either 'label' or 'loc'. "
            'Examples: {"label": 5, "text": "Hello world", "press_enter": true} or '
            '{"loc": [400, 300], "text": "search query", "clear": true, "press_enter": true}.'
        ),
        "required": ["label", "text"],
        "properties": {
            "text": {
                "type": "string",
                "description": "The text string to type (required).",
            },
            "loc": {
                "type": "array",
                "items": {"type": "integer"},
                "description": "Screen coordinates [x, y] as 2 integers. Provide either loc or label.",
            },
            "label": {
                "type": "integer",
                "description": "Integer element ID from the last Snapshot. Provide either label or loc.",
            },
            "clear": {
                "type": "boolean",
                "description": "Set true to select-all and clear existing text before typing (default false).",
            },
            "caret_position": {
                "type": "string",
                "enum": ["start", "idle", "end"],
                "description": "Where to place caret before typing: 'idle' (default), 'start', or 'end'.",
            },
            "press_enter": {
                "type": "boolean",
                "description": "Set true to press Enter after typing (default false).",
            },
        },
    },
    "Scroll": {
        "description": (
            "Scroll vertically or horizontally at coordinates loc=[x, y], a Snapshot element label, or current mouse position. "
            'Example: {"direction": "down", "wheel_times": 3} or {"label": 8, "direction": "down", "wheel_times": 5}.'
        ),
        "properties": {
            "loc": {
                "type": "array",
                "items": {"type": "integer"},
                "description": "Optional [x, y] coordinates to scroll at.",
            },
            "label": {
                "type": "integer",
                "description": "Optional integer element ID from Snapshot to scroll.",
            },
            "type": {
                "type": "string",
                "enum": ["vertical", "horizontal"],
                "description": "Scroll axis: 'vertical' (default) or 'horizontal'.",
            },
            "direction": {
                "type": "string",
                "enum": ["up", "down", "left", "right"],
                "description": "Scroll direction: 'down' (default), 'up', 'left', or 'right'.",
            },
            "wheel_times": {
                "type": "integer",
                "description": "Scroll amount in wheel clicks (default 1; ~3-5 lines per wheel click).",
            },
        },
    },
    "Move": {
        "description": (
            "Move the mouse pointer to loc=[x, y] or a Snapshot element label, or drag when drag=true. "
            'Examples: {"loc": [500, 400]} or {"drag": true, "from_loc": [100, 100], "loc": [400, 400]}.'
        ),
        "properties": {
            "loc": {
                "type": "array",
                "items": {"type": "integer"},
                "description": "Destination [x, y] screen coordinates as 2 integers.",
            },
            "label": {
                "type": "integer",
                "description": "Destination integer element ID from Snapshot.",
            },
            "drag": {
                "type": "boolean",
                "description": "Set true to click-and-drag to destination (default false).",
            },
            "from_loc": {
                "type": "array",
                "items": {"type": "integer"},
                "description": "Starting [x, y] coordinates for drag. Only valid when drag=true.",
            },
            "duration": {
                "type": "number",
                "description": "Drag duration in seconds. Only valid when drag=true.",
            },
        },
    },
    "Shortcut": {
        "description": (
            "Press a keyboard shortcut or key combination as a single '+'-separated string. "
            'Examples: {"shortcut": "ctrl+c"}, {"shortcut": "ctrl+s"}, {"shortcut": "alt+f4"}, '
            '{"shortcut": "win+d"}, {"shortcut": "enter"}.'
        ),
        "required": ["shortcut"],
        "properties": {
            "shortcut": {
                "type": "string",
                "description": "Key combination joined with '+', e.g. 'ctrl+v', 'alt+tab', 'win+r', 'ctrl+shift+esc'.",
            },
        },
    },
    "Wait": {
        "description": 'Pause execution for a number of seconds. Example: {"duration": 2}.',
        "required": ["duration"],
        "properties": {
            "duration": {
                "type": "number",
                "description": "Seconds to wait (non-negative number, e.g. 1.5).",
            },
        },
    },
    "WaitFor": {
        "description": (
            "Wait until a UI/window condition becomes true instead of polling Snapshot repeatedly. "
            'Examples: {"condition": "window_exists", "window_name": "Notepad", "timeout": 10}, '
            '{"condition": "text_exists", "text": "Saved", "timeout": 10}.'
        ),
        "required": ["condition"],
        "properties": {
            "condition": {
                "type": "string",
                "enum": [
                    "text_exists",
                    "active_window",
                    "window_exists",
                    "window_closed",
                    "element_exists",
                    "element_enabled",
                    "focused_element",
                ],
                "description": "Condition to wait for.",
            },
            "text": {
                "type": "string",
                "description": "Text to match (required for text_exists; optional for other conditions).",
            },
            "window_name": {
                "type": "string",
                "description": "Window title substring to match (e.g. 'Notepad', 'Chrome').",
            },
            "timeout": {
                "type": "number",
                "description": "Max seconds to wait (default 10, max 120).",
            },
            "interval": {
                "type": "number",
                "description": "Polling interval in seconds (default 0.25, max 5).",
            },
            "use_dom": {
                "type": "boolean",
                "description": "Set true to search browser web page text (default false).",
            },
        },
    },
    "PowerShell": {
        "description": (
            "Execute a Windows PowerShell command and return its output and exit status code. "
            'Example: {"command": "Get-Date"} or {"command": "Start-Process notepad"}.'
        ),
        "required": ["command"],
        "properties": {
            "command": {
                "type": "string",
                "description": "PowerShell command string to execute (required).",
            },
            "timeout": {
                "type": "integer",
                "description": "Timeout in seconds (default 30).",
            },
            "max_output": {
                "type": "integer",
                "description": "Max output characters to return (default 20000; 0 disables cap).",
            },
        },
    },
    "FileSystem": {
        "description": (
            "Perform file and folder operations. Relative paths resolve from the user's Desktop; use absolute paths elsewhere. "
            'Examples: read -> {"mode": "read", "path": "C:\\\\Users\\\\me\\\\notes.txt"}; '
            'write -> {"mode": "write", "path": "notes.txt", "content": "hello"}; '
            'list -> {"mode": "list", "path": "C:\\\\Users\\\\me\\\\Desktop"}; '
            'search -> {"mode": "search", "path": "C:\\\\Users\\\\me\\\\Documents", "pattern": "*.pdf"}.'
        ),
        "required": ["mode", "path"],
        "properties": {
            "mode": {
                "type": "string",
                "enum": ["read", "write", "copy", "move", "delete", "recycle", "list", "search", "info"],
                "description": "File operation mode (required).",
            },
            "path": {
                "type": "string",
                "description": "File or directory path (required; relative paths resolve from Desktop).",
            },
            "destination": {
                "type": "string",
                "description": "Target path. Required for mode='copy' and mode='move'.",
            },
            "content": {
                "type": "string",
                "description": "Text content to write. Required for mode='write'.",
            },
            "pattern": {
                "type": "string",
                "description": "Glob pattern such as '*.txt'. Required for mode='search'; optional filter for 'list'.",
            },
            "recursive": {
                "type": "boolean",
                "description": "Operate recursively on subdirectories (default false).",
            },
            "append": {
                "type": "boolean",
                "description": "Append to existing file in mode='write' (default false).",
            },
            "overwrite": {
                "type": "boolean",
                "description": "Allow overwriting destination in mode='copy' or 'move' (default false).",
            },
            "offset": {
                "type": "integer",
                "description": "1-based starting line number for mode='read'.",
            },
            "limit": {
                "type": "integer",
                "description": "Max number of lines to read in mode='read'.",
            },
            "show_hidden": {
                "type": "boolean",
                "description": "Include hidden files in mode='list' (default false).",
            },
        },
    },
    "Clipboard": {
        "description": (
            "Read or write the Windows clipboard. "
            'Examples: read -> {"mode": "get"}; write -> {"mode": "set", "text": "hello world"}.'
        ),
        "required": ["mode"],
        "properties": {
            "mode": {
                "type": "string",
                "enum": ["get", "set"],
                "description": "'get' to read clipboard text, or 'set' to overwrite it (required).",
            },
            "text": {
                "type": "string",
                "description": "Text to copy to clipboard. Required when mode='set'.",
            },
        },
    },
}

# Common hallucinated parameter names emitted by smaller local LLMs -> real windows-mcp names.
_ARGUMENT_ALIASES: dict[str, dict[str, str]] = {
    "App": {
        "app": "name",
        "app_name": "name",
        "application": "name",
        "program": "name",
        "window": "name",
        "window_name": "name",
        "title": "name",
        "action": "mode",
        "exe": "executable",
        "exe_path": "executable",
        "path": "executable",
    },
    "Click": {
        "coords": "loc",
        "coordinates": "loc",
        "position": "loc",
        "point": "loc",
        "location": "loc",
        "element": "label",
        "element_id": "label",
        "element_label": "label",
        "label_id": "label",
        "node": "label",
        "node_id": "label",
        "button_id": "label",
        "target": "label",
        "id": "label",
        "index": "label",
        "click_count": "clicks",
    },
    "Type": {
        "coords": "loc",
        "coordinates": "loc",
        "position": "loc",
        "point": "loc",
        "location": "loc",
        "element": "label",
        "element_id": "label",
        "id": "label",
        "index": "label",
        "value": "text",
        "content": "text",
        "input": "text",
        "message": "text",
        "enter": "press_enter",
        "submit": "press_enter",
    },
    "Scroll": {
        "coords": "loc",
        "coordinates": "loc",
        "position": "loc",
        "element": "label",
        "element_id": "label",
        "id": "label",
        "amount": "wheel_times",
        "clicks": "wheel_times",
        "axis": "type",
    },
    "Move": {
        "coords": "loc",
        "coordinates": "loc",
        "position": "loc",
        "to_loc": "loc",
        "target": "loc",
        "element": "label",
        "element_id": "label",
        "id": "label",
        "start": "from_loc",
        "start_loc": "from_loc",
    },
    "Shortcut": {
        "keys": "shortcut",
        "key": "shortcut",
        "hotkey": "shortcut",
        "combination": "shortcut",
        "combo": "shortcut",
    },
    "Wait": {
        "seconds": "duration",
        "time": "duration",
        "delay": "duration",
    },
    "WaitFor": {
        "window": "window_name",
        "title": "window_name",
        "target": "text",
    },
    "PowerShell": {
        "cmd": "command",
        "script": "command",
        "code": "command",
        "ps": "command",
    },
    "FileSystem": {
        "action": "mode",
        "operation": "mode",
        "file": "path",
        "file_path": "path",
        "filepath": "path",
        "dir": "path",
        "directory": "path",
        "folder": "path",
        "dest": "destination",
        "target": "destination",
        "text": "content",
        "data": "content",
    },
    "Clipboard": {
        "action": "mode",
        "content": "text",
        "value": "text",
        "data": "text",
    },
    "OpenEdge": {
        "website": "url",
        "site": "url",
        "link": "url",
        "address": "url",
        "webpage": "url",
        "page": "url",
        "search": "query",
        "search_query": "query",
        "q": "query",
        "private": "inprivate",
        "incognito": "inprivate",
    },
    "browser_navigate": {
        "website": "url",
        "site": "url",
        "link": "url",
        "address": "url",
    },
    "browser_click": {
        "element_ref": "ref",
        "id": "ref",
        "label": "ref",
        "target": "element",
    },
    "browser_type": {
        "element_ref": "ref",
        "id": "ref",
        "label": "ref",
        "value": "text",
        "input": "text",
        "press_enter": "submit",
        "enter": "submit",
    },
}


def simplify_property_schema(prop: dict[str, Any]) -> dict[str, Any]:
    """Flatten FastMCP/Pydantic `anyOf` unions into strict Ollama-safe JSON Schema."""
    source = copy.deepcopy(prop)
    any_of = source.pop("anyOf", None)

    if isinstance(any_of, list):
        non_null = [
            branch for branch in any_of if isinstance(branch, dict) and branch.get("type") != "null"
        ]
        if non_null:
            priority = {"boolean": 0, "array": 1, "integer": 2, "number": 3, "object": 4, "string": 5}
            chosen = min(
                non_null,
                key=lambda b: (0 if "enum" in b else 1, priority.get(str(b.get("type", "string")), 9)),
            )
            for key, val in chosen.items():
                if key != "title":
                    source[key] = copy.deepcopy(val)
        else:
            source.setdefault("type", "string")

    # Keep only the strict JSON Schema keywords preserved by ollama-python and Ollama's Go backend.
    cleaned: dict[str, Any] = {}
    for key in ("type", "description", "enum", "items"):
        if key in source and source[key] is not None:
            cleaned[key] = copy.deepcopy(source[key])
    if "type" not in cleaned:
        cleaned["type"] = "string"
    return cleaned


def enrich_tool_schema(
    name: str,
    description: str,
    input_schema: dict[str, Any] | None,
) -> tuple[str, dict[str, Any]]:
    """Return an Ollama-optimized (description, input_schema) for a windows-mcp tool."""
    raw = copy.deepcopy(input_schema) if isinstance(input_schema, dict) else {}
    raw_props = raw.get("properties")
    props: dict[str, Any] = {}
    if isinstance(raw_props, dict):
        for prop_name, prop_def in raw_props.items():
            if isinstance(prop_def, dict):
                props[prop_name] = simplify_property_schema(prop_def)

    override = TOOL_SCHEMA_OVERRIDES.get(name)
    final_desc = description or ""
    required = list(raw.get("required") or [])
    if override:
        final_desc = override.get("description", final_desc)
        if "required" in override and not required:
            required = [r for r in override["required"] if r in props]
        override_props = override.get("properties", {})
        for prop_name, prop_patch in override_props.items():
            if prop_name in props:
                merged = dict(props[prop_name])
                merged.update(copy.deepcopy(prop_patch))
                props[prop_name] = simplify_property_schema(merged)

    schema: dict[str, Any] = {
        "type": "object",
        "properties": props,
    }
    if required:
        schema["required"] = required
    return final_desc, schema


def validate_tool_arguments(
    tool_name: str,
    args: dict[str, Any],
    tool_schema: dict[str, Any] | None = None,
) -> str | None:
    """Return a clear guidance error before calling windows-mcp if critical arguments are missing."""
    if tool_name == "App":
        mode = args.get("mode", "launch")
        if mode == "launch_executable":
            if not args.get("executable"):
                return (
                    'Invalid arguments for App: mode="launch_executable" requires "executable", '
                    'e.g. {"mode": "launch_executable", "executable": "C:\\\\Windows\\\\notepad.exe"}.'
                )
        elif not args.get("name"):
            return (
                'Invalid arguments for App: "name" is required, '
                'e.g. {"mode": "launch", "name": "Notepad"}.'
            )
    if tool_name in {"Click", "Type", "Move"}:
        if "loc" not in args and "label" not in args:
            return (
                f'Invalid arguments for {tool_name}: provide either "label" (integer from Snapshot) '
                'or "loc" ([x, y]), e.g. {"label": 5}.'
            )
    required = list((tool_schema or {}).get("required") or [])
    if tool_name in {"Click", "Type", "Move"} and "loc" in args and "label" in required:
        # Either `label` or `loc` satisfies target selection.
        required.remove("label")
    missing = [key for key in required if key not in args or args[key] == ""]
    if missing:
        example_desc = (TOOL_SCHEMA_OVERRIDES.get(tool_name) or {}).get("description", "")
        hint = f" {example_desc}" if example_desc else ""
        return f"Missing required argument(s) for {tool_name}: {', '.join(missing)}.{hint}"
    return None


def _coerce_value(value: Any, prop_schema: dict[str, Any]) -> Any:
    """Coerce common local-LLM type mismatches (e.g. 'true' -> True, '12' -> 12, '[1,2]' -> [1,2])."""
    target_type = prop_schema.get("type")
    if value is None:
        return None

    if target_type == "boolean":
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            low = value.strip().lower()
            if low in {"true", "1", "yes"}:
                return True
            if low in {"false", "0", "no"}:
                return False
        return value

    if target_type == "integer":
        if isinstance(value, bool):
            return value
        if isinstance(value, int):
            return value
        if isinstance(value, float) and value.is_integer():
            return int(value)
        if isinstance(value, str):
            stripped = value.strip("[]# \t\r\n")
            try:
                return int(stripped)
            except ValueError:
                return value
        return value

    if target_type == "number":
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return value
        if isinstance(value, str):
            try:
                return float(value.strip())
            except ValueError:
                return value
        return value

    if target_type == "array":
        if isinstance(value, str):
            stripped = value.strip()
            if stripped.startswith("["):
                try:
                    parsed = json.loads(stripped)
                    if isinstance(parsed, list):
                        value = parsed
                except json.JSONDecodeError:
                    return value
        if isinstance(value, list):
            item_type = (prop_schema.get("items") or {}).get("type")
            if item_type == "integer":
                out: list[Any] = []
                for item in value:
                    out.append(_coerce_value(item, {"type": "integer"}))
                return out
            if item_type == "string":
                return [str(item) for item in value]
        return value

    if target_type == "string":
        if isinstance(value, list):
            return "+".join(str(v) for v in value)
        if not isinstance(value, str):
            return str(value)
        return value

    return value


def normalize_tool_arguments(
    tool_name: str,
    raw_args: dict[str, Any],
    tool_schema: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Repair common local-LLM argument mistakes before calling windows-mcp."""
    args = dict(raw_args)
    props = (tool_schema or {}).get("properties") or {}

    # 0. Unwrap double-wrapped argument dicts like {"arguments": {"label": 5}} or {"parameters": {...}}
    for wrapper_key in ("arguments", "parameters", "params", "args"):
        if (
            len(args) == 1
            and wrapper_key in args
            and wrapper_key not in props
            and isinstance(args[wrapper_key], dict)
        ):
            args = dict(args[wrapper_key])
            break

    # 1. Combine separate x/y arguments into loc=[x, y] for pointer tools
    if "loc" in props and "loc" not in args and "x" in args and "y" in args:
        try:
            args["loc"] = [int(float(args.pop("x"))), int(float(args.pop("y")))]
        except (TypeError, ValueError):
            pass

    # 2. Map common hallucinated parameter aliases when canonical key is absent
    aliases = _ARGUMENT_ALIASES.get(tool_name, {})
    for alias, canonical in aliases.items():
        if alias in args:
            val = args.pop(alias)
            if canonical not in args and (not props or canonical in props):
                args[canonical] = val

    # 3. Special case: App mode defaults and mutually exclusive parameters.
    if tool_name == "App":
        if "mode" not in args:
            if args.get("executable"):
                args["mode"] = "launch_executable"
            elif args.get("name"):
                args["mode"] = "launch"
        mode = args.get("mode", "launch")
        if mode == "launch_executable":
            for k in ("name", "window_loc", "window_size"):
                args.pop(k, None)
        else:
            for k in ("executable", "args", "cwd"):
                args.pop(k, None)

    # 4. Special case: Shortcut given as a list like ["ctrl", "c"] -> "ctrl+c"
    if tool_name == "Shortcut" and isinstance(args.get("shortcut"), list):
        args["shortcut"] = "+".join(str(k).strip() for k in args["shortcut"] if str(k).strip())

    # 4b. Special case: browser_navigate with bare domain like "youtube.com" -> "https://youtube.com"
    if tool_name == "browser_navigate" and isinstance(args.get("url"), str):
        raw_url = args["url"].strip()
        if raw_url and "://" not in raw_url and not raw_url.lower().startswith("about:"):
            args["url"] = f"https://{raw_url}"

    # 5. Drop None values and unknown keys (if schema is known), and coerce types
    normalized: dict[str, Any] = {}
    for key, value in args.items():
        if value is None:
            continue
        if props and key not in props:
            continue
        prop_schema = props.get(key, {})
        # Drop empty strings passed for non-string optional parameters (e.g. label="", loc="")
        if isinstance(value, str) and not value.strip() and prop_schema.get("type") not in {None, "string"}:
            continue
        normalized[key] = _coerce_value(value, prop_schema)

    return normalized
