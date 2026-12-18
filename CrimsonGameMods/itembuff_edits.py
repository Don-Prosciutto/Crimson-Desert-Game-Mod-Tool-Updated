"""Explicit ItemBuffs edits, config round trips, and replacement exports.

Configs are authoring data. Their requested fields remain explicit even when a
previous CGM output already made those values part of the loaded game preview.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
import hashlib
import json
import os
from tempfile import NamedTemporaryFile
from pathlib import Path
import re

ROOT_FIELDS = (
    "equip_passive_skill_list", "gimmick_info", "cooltime", "item_charge_type",
    "max_charged_useable_count", "docking_child_data", "respawn_time_seconds",
    "drop_default_data", "max_stack_count", "enchant_data_list",
)
_PART = re.compile(r"^([^\[\]]+)(?:\[(\d+)\])?$")
MISSING = object()


@dataclass
class ConfigResult:
    items: list[dict]
    intents: list[dict]
    skipped: list[str]


def get_field(item: dict, path: str):
    value = item
    for part in path.split("."):
        match = _PART.fullmatch(part)
        if not match or not isinstance(value, dict) or match[1] not in value:
            return MISSING
        value = value[match[1]]
        if match[2] is not None:
            index = int(match[2])
            if not isinstance(value, list) or index >= len(value):
                return MISSING
            value = value[index]
    return value


def _intent(item, field, value):
    return {"entry": item.get("string_key", ""), "key": int(item["key"]),
            "field": field, "op": "set", "new": deepcopy(value)}


def _config_requests(changes: dict):
    for name in ROOT_FIELDS:
        if name in changes:
            yield name, changes[name]
    for number, level in (changes.get("enchant_levels") or {}).items():
        prefix = f"enchant_data_list[{int(number)}]"
        if "equip_buffs" in level:
            yield f"{prefix}.equip_buffs", level["equip_buffs"]
        for name, value in (level.get("enchant_stat_data") or {}).items():
            yield f"{prefix}.enchant_stat_data.{name}", value
    yield from (changes.get("field_overrides") or {}).items()


def _put_field(item: dict, path: str, value) -> None:
    parts = path.split(".")
    parent = item if len(parts) == 1 else get_field(item, ".".join(parts[:-1]))
    leaf = _PART.fullmatch(parts[-1])
    if parent is MISSING or not isinstance(parent, dict) or leaf is None:
        raise ValueError(f"Missing config field: {path}")
    if leaf[2] is None:
        parent[leaf[1]] = deepcopy(value)
    else:
        parent[leaf[1]][int(leaf[2])] = deepcopy(value)


def _matches(actual, expected) -> bool:
    if actual is MISSING or expected is MISSING:
        return actual is expected
    if actual == expected:
        return True
    if actual is None and expected in ([], {}) or expected is None and actual in ([], {}):
        return True
    if isinstance(actual, dict) and isinstance(expected, dict):
        return all(key in actual and _matches(actual[key], value) for key, value in expected.items())
    if isinstance(actual, list) and isinstance(expected, list):
        return len(actual) == len(expected) and all(_matches(a, b) for a, b in zip(actual, expected))
    if isinstance(actual, float) and isinstance(expected, (int, float)):
        import math
        return math.isclose(actual, expected, rel_tol=1e-6, abs_tol=1e-7)
    return False


def _apply_sets(items: list[dict], requests: list[dict], skipped: list[str]) -> ConfigResult:
    import dmm_parser as native
    lookup = {int(x["key"]): x for x in items}
    expected, intents = {}, []
    for request in requests:
        key = int(request["key"])
        if key not in lookup:
            skipped.append(str(request.get("entry") or key))
            continue
        if key not in expected:
            expected[key] = deepcopy(lookup[key])
        item = expected[key]
        path, value = request["field"], request["new"]
        existing = get_field(item, path)
        if existing is MISSING:
            skipped.append(f"{request.get('entry') or key}: {path}")
            continue
        if isinstance(existing, dict) and existing and set(existing) <= {"a", "b", "c"} and isinstance(value, (int, float)):
            value = {k: type(v)(value) for k, v in existing.items()}
        intent = _intent(item, path, value)
        intents.append(intent)
        _put_field(item, path, value)
    if not intents:
        return ConfigResult(deepcopy(items), [], skipped)
    try:
        touched = {intent["key"] for intent in intents}
        raw = bytes(native.serialize_iteminfo([item for item in items if int(item["key"]) in touched]))
        applied = native.apply_intents("iteminfo", raw, None, intents)
        changed = {int(item["key"]): item for item in native.parse_iteminfo_from_bytes(bytes(applied["body"]))}
        parsed = [changed.get(int(item["key"]), item) for item in items]
    except (ValueError, TypeError, OverflowError, RuntimeError) as exc:
        raise ValueError(f"Config could not be applied: {exc}") from exc
    readback = {int(x["key"]): x for x in parsed}
    for intent in intents:
        key, path = intent["key"], intent["field"]
        actual = get_field(readback.get(key, {}), path)
        desired = get_field(expected[key], path)
        if not _matches(actual, desired):
            raise ValueError(f"Config field did not read back: {intent['entry']} / {path}")
    return ConfigResult(parsed, intents, skipped)


def apply_config(items: list[dict], changes: dict) -> ConfigResult:
    """Apply v1/v2 requests in order and validate their final composed state."""
    lookup = {int(x["key"]): x for x in items}
    requests, skipped = [], []
    for key, fields in changes.items():
        item = lookup.get(int(key))
        if item is None:
            skipped.append(str(fields.get("string_key") or key))
            continue
        requests.extend(_intent(item, path, value) for path, value in _config_requests(fields))
    return _apply_sets(items, requests, skipped)


def reapply_exports(items: list[dict], documents) -> ConfigResult:
    """Retain already-saved CGM edits when loading another partial config."""
    import dmm_parser as native
    requests, fresh_creations = [], []
    known = {int(x["key"]) for x in items}
    for doc in documents:
        for target in doc.get("targets", []):
            if not _filename(target.get("file", "")).startswith(("iteminfo", "item_info")):
                continue
            for intent in target.get("intents", []):
                op = intent.get("op", "set")
                if op == "set" and intent.get("key") is not None:
                    requests.append(intent)
                elif op in ("clone_record", "new_record", "add_entry"):
                    key = intent.get("new_key", intent.get("key"))
                    if key is not None and int(key) not in known:
                        fresh_creations.append(intent)
                        known.add(int(key))
    if fresh_creations:
        out = native.apply_intents("iteminfo", bytes(native.serialize_iteminfo(items)), None, fresh_creations)
        items = list(native.parse_iteminfo_from_bytes(bytes(out["body"])))
    return _apply_sets(items, requests, [])


def refresh_sets(intents: list[dict], items: list[dict]) -> list[dict]:
    lookup = {int(x["key"]): x for x in items}
    result = []
    for intent in intents:
        if intent.get("op", "set") != "set":
            continue
        key = intent.get("key")
        item = lookup.get(int(key)) if key is not None else None
        if item is None:
            continue
        value = get_field(item, intent.get("field", ""))
        if value is not MISSING:
            result.append(_intent(item, intent["field"], value))
    return result


def config_items(items: list[dict], intents: list[dict]) -> dict:
    """Version 2 preserves arbitrary field paths, empty lists and level resizing."""
    result = {}
    for intent in refresh_sets(intents, items):
        entry = result.setdefault(str(intent["key"]), {
            "string_key": intent["entry"], "field_overrides": {}})
        entry["field_overrides"][intent["field"]] = deepcopy(intent["new"])
    return result


def _identity(intent: dict):
    if intent.get("op", "set") != "set":
        return None
    selector = ("key", intent["key"]) if intent.get("key") is not None else ("entry", intent.get("entry"))
    return selector, intent.get("field")


def _filename(value: str) -> str:
    return str(value).replace("\\", "/").rsplit("/", 1)[-1].lower()


def merge_intents(earlier: list[dict], later: list[dict]) -> list[dict]:
    # Keep creation and structural operations in order. New sets follow old
    # parent/child sets, so the editor's final value wins.
    replaced = {_identity(x) for x in later if _identity(x) is not None}
    return [deepcopy(x) for x in earlier if _identity(x) not in replaced] + deepcopy(later)


def merge_refreshed_edits(explicit: list[dict], diffs: list[dict]) -> list[dict]:
    """Explicit values were just refreshed from the same items as the diff.

    A refreshed object or list already includes its edited descendants. Keep
    ordered parent/child operations from older files intact in merge_intents.
    """
    fields = {(i["key"], i["field"]) for i in explicit}
    def covered(intent):
        path = intent.get("field", "")
        return any((intent.get("key"), path[:m.start()]) in fields
                   for m in re.finditer(r"[.\[]", path))
    return merge_intents(explicit, [i for i in diffs if not covered(i)])


def compose_export(previous: dict | None, current: dict, output_name: str, items: list[dict],
                   *, keep_previous: bool = True) -> dict:
    """Keep the output's version history even when replacing all prior edits."""
    old = (previous or {}) if keep_previous else {}
    result = deepcopy(current)
    targets = []
    for target in old.get("targets", []):
        target = deepcopy(target)
        targets.append(target)
    for target in current.get("targets", []):
        match = next((x for x in targets if _filename(x.get("file", "")) == _filename(target.get("file", ""))), None)
        if match is None:
            targets.append(deepcopy(target))
        else:
            match["intents"] = merge_intents(match.get("intents", []), target.get("intents", []))
    result["targets"] = [x for x in targets if x.get("intents")]
    info = {**deepcopy(old.get("modinfo", {})), **deepcopy(current.get("modinfo", {}))}
    sources = list(dict.fromkeys([*(old.get("modinfo", {}).get("cgm_source_mods") or []),
                                  *(current.get("modinfo", {}).get("cgm_source_mods") or [])]))
    sources = [name for name in sources if _filename(name) != _filename(output_name)]
    if sources:
        info["cgm_source_mods"] = sources
    else:
        info.pop("cgm_source_mods", None)
    if previous:
        version = str(previous.get("modinfo", {}).get("version", ""))
        parts = version.split(".")
        if all(x.isdigit() for x in parts) and 1 <= len(parts) <= 3:
            numbers = [int(x) for x in parts] + [0] * (3 - len(parts))
            numbers[-1] += 1
            info["version"] = ".".join(map(str, numbers))
        else:
            info["version"] = "1.0.1"
    if old.get("modinfo", {}).get("requires_dlc"):
        info["requires_dlc"] = True
    total = sum(len(x["intents"]) for x in result["targets"])
    info["description"] = f"{total} field-level intent(s)"
    if sources:
        info["description"] += ". Keep the source mods enabled and load this edit after: " + ", ".join(sources)
    info["cgm_export_revision"] = hashlib.sha256(
        json.dumps(result["targets"], sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    result["modinfo"] = info
    return result


def is_cgm_export(doc: dict) -> bool:
    info = doc.get("modinfo") or {}
    author = str(info.get("author", "")).lower()
    return doc.get("format") in (3, "3") and (
        bool(info.get("cgm_generator_version")) or ("crimsongamemods" in author and "itembuffs" in author))


def write_export(destination: Path, document: dict, previous_bytes: bytes | None) -> Path | None:
    """Back up exact prior contents before atomically committing a new export."""
    def current_bytes():
        try:
            return destination.read_bytes()
        except FileNotFoundError:
            return None

    def stage(path, data):
        with NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp", delete=False) as f:
            temp = Path(f.name)
            staged.append(temp)
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        return temp

    staged = []
    try:
        encoded = json.dumps(document, indent=2, ensure_ascii=False, default=str).encode("utf-8")
        candidate = stage(destination, encoded)
        if current_bytes() != previous_bytes:
            raise OSError("The export changed while the dialog was open. Choose the file again.")
        backup = None
        if previous_bytes is not None:
            backup = destination.with_name(destination.name + ".bak")
            os.replace(stage(backup, previous_bytes), backup)
            if current_bytes() != previous_bytes:
                raise OSError("The export changed during backup. Choose the file again.")
        os.replace(candidate, destination)
        return backup
    finally:
        for path in staged:
            path.unlink(missing_ok=True)
