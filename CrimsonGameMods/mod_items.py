"""Read-only preview of enabled DMM item tables for ItemBuffs.

The native parser owns intent semantics. This module only selects packages and
operations, follows DMM order, and records the provenance of changed records.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import sys
from typing import Callable

from mod_conflicts import ModRef, find_dmm_dir, read_setup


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
    config_bytes: bytes = field(default=b"", repr=False)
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


def table_stem(filename: str) -> str:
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
        manifest = folder / "manifest.json"
        if manifest.is_file():
            meta = json.loads(manifest.read_text(encoding="utf-8-sig"))
            overrides = meta.get("overrides") or []
            if (meta.get("kind") == "archive_override_mod" and overrides
                    and len(overrides) == meta.get("file_count")
                    and all(isinstance(x, str) and table_stem(x) != "iteminfo" for x in overrides)):
                return None
        # Compiled browser mods can also contain a table. The native extractor
        # reads the PAZ and its neighbouring PAMT; nothing is unpacked to disk.
        for paz in sorted(folder.rglob("*.paz")):
            metadata = paz.with_suffix(".pamt")
            if not metadata.is_file():
                continue
            # Examine only the small archive index before opening any body.
            meta = native.parse_pamt_file(str(metadata))
            has_items = any(
                table_stem(entry.get("name", "")) == "iteminfo"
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


def _variant_files(refs, cfg, notes):
    """DMM also mounts JSON beside the selected browser variant's files.

    Never recurse into sibling choices. A JSON with a separate load-order
    entry has its own switch. An active entry already has its own ModRef
    and disabled indices, so it must never be applied a second time.
    """
    listed = {str(name).replace("\\", "/").casefold() for name in cfg.get("definitiveLoadOrder") or []}
    seen = {os.path.normcase(ref.path) for ref in refs if ref.kind == "json"}
    for folder in refs:
        yield folder
        if folder.kind != "folder":
            continue
        for path in sorted(Path(folder.path).glob("*.json")):
            if path.name.lower() in {"manifest.json", "modinfo.json", "mod.json"} or not path.is_file():
                continue
            location = os.path.normcase(str(path))
            if location in seen:
                continue
            name = folder.name.replace("\\", "/").rstrip("/") + "/" + path.name
            try:
                doc = json.loads(path.read_text(encoding="utf-8-sig"))
                if not isinstance(doc, dict) or doc.get("format") not in (3, "3"):
                    continue
                always = doc.get("dmm_always_on") is True or (doc.get("modinfo") or {}).get("dmm_always_on") is True
                if name.casefold() in listed and not always:
                    continue
            except (ValueError, OSError, AttributeError) as exc:
                if path.name.lower().endswith(".field.json"):
                    notes.append(f"{name}: variant JSON skipped ({exc})")
                continue
            seen.add(location)
            yield ModRef(name, "json", str(path), folder.order)


def _match_value(actual, condition):
    """DMM v3.1 scalar selectors. Unknown operators never select a record."""
    import operator
    if isinstance(condition, list):
        return actual in condition
    if not isinstance(condition, dict):
        return actual == condition
    compare = {"$eq": operator.eq, "$ne": operator.ne, "$gt": operator.gt,
               "$gte": operator.ge, "$lt": operator.lt, "$lte": operator.le}
    for op, value in condition.items():
        if op in compare:
            try:
                valid = compare[op](actual, value)
            except TypeError:
                return False
        elif op in ("$in", "$nin") and isinstance(value, list):
            valid = (actual in value) == (op == "$in")
        elif op in ("$contains", "$ncontains") and isinstance(actual, str) and isinstance(value, str):
            valid = (value.casefold() in actual.casefold()) == (op == "$contains")
        elif op == "$count" and isinstance(actual, list):
            valid = _match_value(len(actual), value)
        else:
            return False
        if not valid:
            return False
    return bool(condition)


def _matches_item(item, selector):
    from itembuff_edits import get_field, MISSING
    if not isinstance(selector, dict) or not selector:
        return False
    for field, condition in selector.items():
        if field == "$and":
            if not isinstance(condition, list) or not condition or not all(
                    _matches_item(item, clause) for clause in condition):
                return False
        elif "[*]" in field:
            path, _, rest = field.partition("[*]")
            values = get_field(item, path)
            if not isinstance(values, list) or not any(
                    _matches_item(row, {rest.lstrip("."): condition}) if rest else _match_value(row, condition)
                    for row in values):
                return False
        else:
            value = get_field(item, field)
            if value is MISSING or not _match_value(value, condition):
                return False
    return True


def _expand_matches(todo, original, scope):
    # The Python parser consumes concrete edits. DMM expands record selectors
    # against the unmodified table before replay, excluding mod-created items.
    for intent in todo:
        if "match" not in intent or intent.get("op", "set") != "set":
            yield intent
            continue
        change = {k: v for k, v in intent.items() if k not in ("match", "entry")}
        found = False
        for key, row in original.items():
            if (scope is None or key in scope) and _matches_item(row, intent["match"]):
                yield dict(change, key=key)
                found = True
        if not found and not intent.get("optional"):
            yield intent  # preserve the parser's diagnostic for an unmatched selector


def _apply_target(native, rows, todo, scope):
    """Run the native parser on the requested records, in table order.

    Exact sets and clones only need their source and destination rows.
    Other selectors and structural operations retain the full target table.
    This avoids repeatedly round-tripping thousands of unrelated items.
    """
    keys = set()
    for intent in todo:
        op = intent.get("op", "set")
        if op == "clone_record":
            keys.update((int(intent["source_key"]), int(intent["new_key"])))
        elif (op == "set" and "match" not in intent and intent.get("key") is not None
              and intent.get("field") not in ("key", "string_key")):
            keys.add(int(intent["key"]))
            if intent.get("entry"):
                # The parser gives entry names precedence over numeric keys.
                keys.add(intent["entry"])
        else:
            keys = None
            break
    selected = {key: item for key, item in rows.items()
                if (scope is None or key in scope)
                and (keys is None or key in keys or item.get("string_key") in keys)}
    if not selected:
        selected = {k: v for k, v in rows.items() if scope is None or k in scope}
    data = bytes(native.serialize_iteminfo(list(selected.values())))
    out = native.apply_intents("iteminfo", data, None, todo)
    _, parsed = _unique_items(native, bytes(out["body"]))
    if (parsed.keys() - selected.keys()) & rows.keys():
        raise ValueError("operation would overwrite an item from a different table")
    for key in selected.keys() - parsed.keys():
        del rows[key]
    rows.update(parsed)
    if scope is not None:
        scope.difference_update(selected)
        scope.update(parsed)
    return sum(x.get("status") != "applied" for x in out.get("outcomes", []))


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
    result.config_bytes = (Path(dmm_dir) / "config.json").read_bytes()
    cfg = json.loads(result.config_bytes.decode("utf-8-sig"))
    refs, notes = read_setup(dmm_dir)
    result.notes.extend(x for x in notes if "ASI mod (program code)" not in x)
    disabled = {str(x.get("fileName")): set(x.get("disabledIndices") or [])
                for x in cfg.get("activeMods") or [] if isinstance(x, dict)}
    refs.sort(key=lambda x: (x.order is None, x.order if x.order is not None else 0))
    current = original
    loc_maps: dict[str, dict[str, str]] = {"eng": {}, language: {}}

    for ref in _variant_files(refs, cfg, result.notes):
        if progress:
            progress(ref.name)
        try:
            clone_sources = {}
            table_for_key = {}
            scopes = {name: set(keys) for name, keys in result.dlc_tables.items()}
            if ref.kind == "folder":
                replacement = _folder_table(native, Path(ref.path))
                if replacement is None:
                    continue
                # DMM's RUNTIME_TABLE_COPY contributes the differences from
                # vanilla at this position. A full table normally omits earlier
                # mods' creations and untouched fields must retain their edits.
                _, provided = _unique_items(native, replacement)
                updated = merge_records(current, original, provided)
                del provided
            else:
                doc = json.loads(Path(ref.path).read_text(encoding="utf-8-sig"))
                from itembuff_edits import is_cgm_export
                if is_cgm_export(doc):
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
                        if intents and (table_stem(target.get("file", "")) == "iteminfo"
                                        or table_stem(target.get("file", "")).startswith("iteminfo."))]
                if jobs:
                    updated = current.copy()
                    # A DLC table can repeat an identical edit to a shared
                    # main record. CGM stores only the DLC-exclusive rows.
                    main_sets = {(i.get("key"), i.get("field")): i.get("new")
                                 for target, ops in jobs if table_stem(target.get("file")) == "iteminfo"
                                 for i in ops if i.get("op", "set") == "set" and i.get("key") is not None}
                    for target, todo in jobs:
                        stem = table_stem(target.get("file", ""))
                        scope_name = next((name for name in scopes if table_stem(name) == stem), None)
                        if stem != "iteminfo" and scope_name is None:
                            result.notes.append(f"{ref.name}: item target {target.get('file')} not previewed (DLC table not installed)")
                            continue
                        if scope_name is not None and main_sets:
                            todo = [i for i in todo if not (
                                i.get("op", "set") == "set" and i.get("key") in original
                                and i["key"] not in scopes[scope_name]
                                and main_sets.get((i["key"], i.get("field")), object()) == i.get("new"))]
                        if not todo:
                            continue
                        todo = list(_expand_matches(todo, original, scopes.get(scope_name)))
                        if not todo:
                            continue
                        for intent in todo:
                            if intent.get("op") == "clone_record":
                                clone_sources[int(intent["new_key"])] = int(intent["source_key"])
                        skipped = _apply_target(native, updated, todo, scopes.get(scope_name))
                        if scope_name is not None:
                            table_for_key.update({key: scope_name for key in scopes[scope_name]})
                        if skipped:
                            result.notes.append(f"{ref.name}: {skipped} item operation(s) skipped by the parser")
                elif doc.get("patches"):
                    if not any(table_stem(p.get("game_file", "")) == "iteminfo" for p in doc["patches"]):
                        continue
                    candidate = bytearray(native.serialize_iteminfo(list(current.values())))
                    touched = False
                    for patch in doc["patches"]:
                        if table_stem(patch.get("game_file", "")) != "iteminfo":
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
                    _, updated = _unique_items(native, bytes(candidate))
                else:
                    continue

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
            current = updated
            result.dlc_tables = scopes
        except (ValueError, OSError, RuntimeError, KeyError, TypeError, AttributeError, OverflowError) as exc:
            result.notes.append(f"{ref.name}: item preview skipped ({exc})")
    if (Path(dmm_dir) / "config.json").read_bytes() != result.config_bytes:
        raise ValueError("DMM settings changed during discovery. Please retry.")
    if result.packages:
        result.items = list(current.values())
        result.body = bytes(native.serialize_iteminfo(result.items))
    for item in result.items:
        label = str((item.get("item_name") or {}).get("index", ""))
        text = loc_maps.get(language, {}).get(label) or loc_maps["eng"].get(label)
        if text:
            result.names[int(item["key"])] = text
    return result


def merge_records(current: dict, vanilla: dict, saved: dict) -> dict:
    """Overlay explicit record changes, preserving unrelated edits and IDs.

    Only changed rows need a private copy. Never mutate the previous preview
    before the whole package has serialized and parsed successfully.
    """
    current = current.copy()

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
            current[key] = merge(original, item, deepcopy(current[key]))
    return current


def rebase_overlay(result: Discovery, baseline: bytes, overlay: bytes) -> None:
    """Retain the owned CGM overlay's explicit differences over the DMM preview."""
    import dmm_parser as native
    _, vanilla = _unique_items(native, baseline)
    _, saved = _unique_items(native, overlay)
    current = {int(x["key"]): x for x in result.items}

    current = merge_records(current, vanilla, saved)
    for key in saved:
        if key not in result.vanilla_keys:
            result.sources.setdefault(key, ItemSource(creator="CGM overlay"))
    body = bytes(native.serialize_iteminfo(list(current.values())))
    items, _ = _unique_items(native, body)
    result.body, result.items = body, items
