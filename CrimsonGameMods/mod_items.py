"""Read-only preview of enabled DMM item tables for ItemBuffs.

The native parser owns intent semantics. This module only selects packages and
operations, follows DMM order, and records the provenance of changed records.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import sys
from typing import Callable

from mod_conflicts import find_dmm_dir, read_setup


@dataclass
class ItemSource:
    creator: str = ""
    table: str = "iteminfo.pabgb"
    mods: list[str] = field(default_factory=list)


@dataclass
class Discovery:
    body: bytes
    items: list[dict]
    vanilla_keys: set[int]
    sources: dict[int, ItemSource] = field(default_factory=dict)
    names: dict[int, str] = field(default_factory=dict)
    packages: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    dmm_dir: str = ""
    dlc_tables: dict[str, set[int]] = field(default_factory=dict)
    export_documents: dict[str, dict] = field(default_factory=dict)

    @property
    def added_keys(self) -> set[int]:
        return {int(x["key"]) for x in self.items} - self.vanilla_keys


def locate_dmm(config: dict, game_path: str, app_dir: str = "") -> str:
    candidates = [config.get("dmm_dir", ""), config.get("dmm_folder", "")]
    exe = config.get("dmm_exe_path", "")
    if exe:
        candidates.append(str(Path(exe).parent))
    root = Path(app_dir or (sys.executable if getattr(sys, "frozen", False) else sys.argv[0])).absolute()
    if root.is_file() or root.suffix:
        root = root.parent
    candidates += [str(root / "DMM"), str(root.parent / "DMM")]
    try:
        from support_package import guess_dmm_dir
        candidates.append(guess_dmm_dir(game_path))
    except (OSError, ValueError):
        pass
    for candidate in dict.fromkeys(candidates):
        found = find_dmm_dir([candidate])
        if not found:
            continue
        cfg = json.loads((Path(found) / "config.json").read_text(encoding="utf-8-sig"))
        target = cfg.get("gamePath")
        if target and game_path and os.path.normcase(os.path.abspath(target)) != os.path.normcase(os.path.abspath(game_path)):
            continue
        return found
    return ""


def _stem(filename: str) -> str:
    name = str(filename).replace("\\", "/").rsplit("/", 1)[-1].lower()
    for suffix in (".pabgb", ".staticinfobody", ".pabgh", ".staticinfoheader"):
        if name.endswith(suffix):
            name = name[:-len(suffix)]
            break
    return name.replace("_", "")


def _operations(doc: dict, disabled: set[int]):
    """DMM change indices span all target intents, including non-item tables."""
    targets = doc.get("targets") or []
    if not targets and doc.get("target"):
        targets = [{"file": doc["target"], "intents": doc.get("intents") or []}]
    index = 0
    for target in targets:
        active = []
        for intent in target.get("intents") or []:
            if index not in disabled:
                active.append(intent)
            index += 1
        yield target, active


def _legacy_pair(native, body: bytes, head: bytes | None) -> bytes:
    if head:
        from table_compat import to_legacy
        pair = to_legacy(head, body)
        if pair:
            return bytes(pair[1])
    # A missing header is acceptable only if this is already a readable table.
    native.parse_iteminfo_from_bytes(body)
    return body


def _folder_table(native, folder: Path) -> bytes | None:
    matches = [p for p in folder.rglob("*") if p.is_file()
               and p.name.lower() in ("iteminfo.pabgb", "iteminfo.staticinfobody")]
    tables = []
    for path in matches:
        suffix = ".pabgh" if path.suffix.lower() == ".pabgb" else ".staticinfoheader"
        head = path.with_suffix(suffix)
        tables.append(_legacy_pair(native, path.read_bytes(), head.read_bytes() if head.exists() else None))
    if not matches:
        # Compiled browser mods can also contain a table. The native extractor
        # reads the PAZ and its neighbouring PAMT; nothing is unpacked to disk.
        for paz in sorted(folder.rglob("*.paz")):
            metadata = paz.with_suffix(".pamt")
            if not metadata.is_file():
                continue
            # Examine only the small archive index before opening any body.
            meta = native.parse_pamt_file(str(metadata))
            has_items = any(
                _stem(entry.get("name", "")) == "iteminfo"
                for directory in meta.get("directories", [])
                for entry in directory.get("files", []))
            if not has_items:
                continue
            try:
                internal = "gamedata/binarystaticinfo__/bin/iteminfo.pabgb"
                extract = getattr(native, "extract_file_from_paz", None)
                if extract:
                    body = bytes(extract(str(paz), internal))
                else:
                    from table_layout import map_entry
                    directory, filename = map_entry(*internal.rsplit("/", 1))
                    body = bytes(native._native_extract_file(str(paz.parent.parent), paz.parent.name, directory, filename))
            except (ValueError, OSError, RuntimeError):
                continue
            try:
                if extract:
                    head = bytes(extract(str(paz), internal[:-1] + "h"))
                else:
                    directory, filename = map_entry(*((internal[:-1] + "h").rsplit("/", 1)))
                    head = bytes(native._native_extract_file(str(paz.parent.parent), paz.parent.name, directory, filename))
            except (ValueError, OSError, RuntimeError):
                head = None
            tables.append(_legacy_pair(native, body, head))
    if len(tables) > 1:
        raise ValueError("multiple item tables in one folder; preview order is ambiguous")
    return tables[0] if tables else None


def _unique_items(native, body: bytes) -> tuple[list[dict], dict[int, dict]]:
    items = list(native.parse_iteminfo_from_bytes(body))
    lookup = {int(x["key"]): x for x in items}
    if len(items) != len(lookup):
        raise ValueError("item table contains duplicate item IDs")
    return items, lookup


def load_items(baseline: bytes, dmm_dir: str, *, language: str = "eng",
               dlc_keys=(), dlc_tables: dict[str, set[int]] | None = None, progress: Callable[[str], None] | None = None) -> Discovery:
    import dmm_parser as native
    items, original = _unique_items(native, baseline)
    result = Discovery(bytes(baseline), items, set(original), dmm_dir=dmm_dir)
    result.dlc_tables = {name: set(keys) for name, keys in (dlc_tables or {}).items()}
    for name, keys in result.dlc_tables.items():
        for key in keys:
            if key in original:
                result.sources[key] = ItemSource(table=name)
    if not dmm_dir or not (Path(dmm_dir) / "config.json").is_file():
        return result
    cfg = json.loads((Path(dmm_dir) / "config.json").read_text(encoding="utf-8-sig"))
    refs, notes = read_setup(dmm_dir)
    result.notes.extend(x for x in notes if "ASI mod (program code)" not in x)
    disabled = {str(x.get("fileName")): set(x.get("disabledIndices") or [])
                for x in cfg.get("activeMods") or [] if isinstance(x, dict)}
    refs.sort(key=lambda x: (x.order is None, x.order if x.order is not None else 0))
    current = original
    loc_maps: dict[str, dict[str, str]] = {"eng": {}, language: {}}

    for ref in refs:
        if progress:
            progress(ref.name)
        try:
            body = result.body
            clone_sources = {}
            table_for_key = {}
            scopes = {name: set(keys) for name, keys in result.dlc_tables.items()}
            if ref.kind == "folder":
                replacement = _folder_table(native, Path(ref.path))
                if replacement is None:
                    continue
                body = replacement
                _, replaced = _unique_items(native, body)
                # A main-table replacement does not remove separate DLC tables.
                all_dlc = set(dlc_keys).union(*(scopes.values()))
                missing_dlc = [x for key, x in current.items() if key in all_dlc and key not in replaced]
                if missing_dlc:
                    body += bytes(native.serialize_iteminfo(missing_dlc))
            else:
                doc = json.loads(Path(ref.path).read_text(encoding="utf-8-sig"))
                from itembuff_edits import is_cgm_export
                if is_cgm_export(doc):
                    from copy import deepcopy
                    result.export_documents[ref.name] = deepcopy(doc)
                operations = list(_operations(doc, disabled.get(ref.name, set())))
                # Localization is independent of whether this package also
                # changes iteminfo; matching item_name.index is resolved below.
                for target, intents in operations:
                    filename = str(target.get("file", "")).replace("\\", "/").rsplit("/", 1)[-1].lower()
                    for lang in loc_maps:
                        if filename in (f"localizationstring_{lang}.paloc", f"item_{lang}.paloc"):
                            for intent in intents:
                                if (intent.get("op", "set") in ("set", "new_record", "add_entry")
                                        and intent.get("field") in ("value", "string_value")
                                        and isinstance(intent.get("new"), str)):
                                    loc_maps[lang][str(intent.get("entry", ""))] = intent["new"]
                jobs = [(target, intents) for target, intents in operations
                        if intents and (_stem(target.get("file", "")) == "iteminfo"
                                        or _stem(target.get("file", "")).startswith("iteminfo."))]
                if jobs:
                    for target, todo in jobs:
                        stem = _stem(target.get("file", ""))
                        scope_name = next((name for name in scopes if _stem(name) == stem), None)
                        if stem != "iteminfo" and scope_name is None:
                            result.notes.append(f"{ref.name}: item target {target.get('file')} not previewed (DLC table not installed)")
                            continue
                        for intent in todo:
                            if intent.get("op") == "clone_record":
                                clone_sources[int(intent["new_key"])] = int(intent["source_key"])
                        target_body = body
                        before_items = None
                        if scope_name is not None:
                            before_items, _ = _unique_items(native, body)
                            scoped_items = [x for x in before_items if int(x["key"]) in scopes[scope_name]]
                            target_body = bytes(native.serialize_iteminfo(scoped_items))
                        out = native.apply_intents("iteminfo", target_body, None, todo)
                        if scope_name is None:
                            body = bytes(out["body"])
                        else:
                            scoped_items, scoped = _unique_items(native, bytes(out["body"]))
                            previous_keys = scopes[scope_name]
                            combined = [scoped[int(x["key"])] if int(x["key"]) in scoped else x
                                        for x in before_items
                                        if int(x["key"]) not in previous_keys or int(x["key"]) in scoped]
                            known = {int(x["key"]) for x in before_items}
                            combined += [x for x in scoped_items if int(x["key"]) not in known]
                            body = bytes(native.serialize_iteminfo(combined))
                            scopes[scope_name] = set(scoped)
                            table_for_key.update({key: scope_name for key in scoped})
                        skipped = [x for x in out.get("outcomes", []) if x.get("status") != "applied"]
                        if skipped:
                            result.notes.append(f"{ref.name}: {len(skipped)} item operation(s) skipped by the parser")
                elif doc.get("patches"):
                    candidate = bytearray(body)
                    touched = False
                    for patch in doc["patches"]:
                        if _stem(patch.get("game_file", "")) != "iteminfo":
                            continue
                        for index, change in enumerate(patch.get("changes") or []):
                            if index in disabled.get(ref.name, set()):
                                continue
                            offset = int(change["offset"])
                            old = bytes.fromhex(change["original"])
                            new = bytes.fromhex(change["patched"])
                            if offset < 0 or len(old) != len(new) or candidate[offset:offset+len(old)] != old:
                                raise ValueError("byte patch does not match the loaded item table")
                            candidate[offset:offset+len(old)] = new
                            touched = True
                    if not touched:
                        continue
                    body = bytes(candidate)
                else:
                    continue

            new_items, updated = _unique_items(native, body)
            changed = {key for key, item in updated.items() if current.get(key) != item}
            removed = set(current) - set(updated)
            for key in removed:
                result.sources.pop(key, None)
            for key in changed:
                source = result.sources.setdefault(key, ItemSource())
                source.table = table_for_key.get(key, source.table)
                if key not in original and not source.creator:
                    source.creator = ref.name
                parent = result.sources.get(clone_sources.get(key))
                if parent:
                    source.mods = list(dict.fromkeys([*source.mods, *parent.mods]))
                if ref.name not in source.mods:
                    source.mods.append(ref.name)
            if changed or removed:
                result.packages.append(ref.name)
            result.body, result.items, current = body, new_items, updated
            result.dlc_tables = scopes
        except (ValueError, OSError, RuntimeError, KeyError, TypeError) as exc:
            result.notes.append(f"{ref.name}: item preview skipped ({exc})")
    for item in result.items:
        label = str((item.get("item_name") or {}).get("index", ""))
        text = loc_maps.get(language, {}).get(label) or loc_maps["eng"].get(label)
        if text:
            result.names[int(item["key"])] = text
    return result

def rebase_overlay(result: Discovery, baseline: bytes, overlay: bytes) -> None:
    """Retain the owned CGM overlay's explicit differences over the DMM preview."""
    from copy import deepcopy
    import dmm_parser as native
    _, vanilla = _unique_items(native, baseline)
    _, saved = _unique_items(native, overlay)
    current = {int(x["key"]): deepcopy(x) for x in result.items}

    def merge(original, edited, target):
        if isinstance(original, dict) and isinstance(edited, dict) and isinstance(target, dict):
            for key in set(original) | set(edited):
                if key not in edited:
                    target.pop(key, None)
                elif key not in original:
                    target[key] = deepcopy(edited[key])
                elif edited[key] != original[key]:
                    target[key] = merge(original[key], edited[key], target.get(key))
            return target
        if isinstance(original, list) and isinstance(edited, list) and isinstance(target, list):
            if len(original) == len(edited):
                entries = [*original, *edited, *target]
                if entries and all(isinstance(x, dict) for x in entries):
                    for identity in ("stat", "buff", "skill", "level", "key"):
                        if not all(identity in x for x in entries):
                            continue
                        a = {x[identity]: x for x in original}
                        b = {x[identity]: x for x in edited}
                        c = {x[identity]: x for x in target}
                        if len(a) != len(original) or len(c) != len(target) or set(a) != set(b):
                            continue
                        rebased = [merge(a[x[identity]], b[x[identity]], x)
                                   if x[identity] in a and a[x[identity]] != b[x[identity]] else x
                                   for x in target]
                        rebased += [deepcopy(b[key]) for key in b if key not in c and a[key] != b[key]]
                        return rebased
                if len(original) == len(target):
                    return [merge(a, b, c) if a != b else c
                            for a, b, c in zip(original, edited, target, strict=True)]
        return deepcopy(edited)

    for key, item in saved.items():
        original = vanilla.get(key)
        if original is not None and item == original:
            continue
        if original is None or key not in current:
            current[key] = deepcopy(item)
        else:
            current[key] = merge(original, item, current[key])
        if key not in result.vanilla_keys:
            result.sources.setdefault(key, ItemSource(creator="CGM overlay"))
    body = bytes(native.serialize_iteminfo(list(current.values())))
    items, _ = _unique_items(native, body)
    result.body, result.items = body, items
