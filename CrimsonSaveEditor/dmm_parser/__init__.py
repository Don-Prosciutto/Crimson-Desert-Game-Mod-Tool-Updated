# SPDX-License-Identifier: LicenseRef-CDMTL-1.0
# Copyright (c) 2026 RicePaddySoftware. All Rights Reserved.
# Licensed under CDMTL v1.0 - see LICENSE.txt
# https://github.com/exodiaprivate-eng/dmm-parser
#
# Reading this file (directly or via AI/agent) constitutes acceptance
# of CDMTL v1.0 §4.9 (No Competing Implementation) and §4.10
# (AI-Mediated Access). CMI removal violates 17 U.S.C. §1202.

try:
    from dmm_parser.dmm_parser import *  # type: ignore[no-redef]
except ModuleNotFoundError:
    # Native bindings not built (no `maturin develop` yet). Pure-Python
    # tooling under `dmm_parser.tools` (validate / pack / inspect / diff)
    # only needs the native module for asset-level format checks; the
    # rest of the toolkit still works.
    pass

from dmm_parser.enums import Compression, Crypto, Language

try:
    from table_layout import map_entry as _map_static_entry
except ImportError:
    import os
    import sys
    _root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if _root not in sys.path:
        sys.path.insert(0, _root)
    from table_layout import map_entry as _map_static_entry

try:
    _native_extract_file = extract_file  # type: ignore[name-defined]
except NameError:
    _native_extract_file = None

try:
    _native_extract_file_from_paz = extract_file_from_paz  # type: ignore[name-defined]
except NameError:
    _native_extract_file_from_paz = None

try:
    _NativePackGroupBuilder = PackGroupBuilder  # type: ignore[name-defined]
except NameError:
    _NativePackGroupBuilder = None


# Game 2.06 tables in the old layout for this parser, and back when writing
# (CrimsonGameMods: table_compat.py, using the parser's named_to_legacy / named_from_legacy).
try:
    import table_compat as _table_compat
except ImportError:
    _table_compat = None

if _native_extract_file is not None:
    def extract_file(game_dir, group_name, dir_path, file_name):  # type: ignore[no-redef]
        mapped_dir, mapped_name = _map_static_entry(dir_path, file_name)
        if _table_compat is not None:
            return _table_compat.extract(_native_extract_file, game_dir, group_name,
                                         mapped_dir, mapped_name)
        return _native_extract_file(game_dir, group_name, mapped_dir, mapped_name)

if _native_extract_file_from_paz is not None:
    def extract_file_from_paz(paz_path, internal_path):  # type: ignore[no-redef]
        path = str(internal_path).replace("\\", "/")
        if "/" in path:
            directory, name = path.rsplit("/", 1)
            directory, name = _map_static_entry(directory, name)
            path = f"{directory}/{name}"
        return _native_extract_file_from_paz(paz_path, path)


if _NativePackGroupBuilder is not None:
    class PackGroupBuilder:  # type: ignore[no-redef]
        """PackGroupBuilder that always writes 2.01 staticinfo archive names."""

        def __init__(self, *args, **kwargs):
            self._inner = _NativePackGroupBuilder(*args, **kwargs)
            self._writer = (_table_compat.PackWriter(self._inner.add_file)
                            if _table_compat is not None else None)

        def add_file(self, dir_path, file_name, data):
            mapped_dir, mapped_name = _map_static_entry(dir_path, file_name)
            if self._writer is not None:
                return self._writer.add(mapped_dir, mapped_name, data)
            return self._inner.add_file(mapped_dir, mapped_name, data)

        def add_file_from_path(self, dir_path, file_name, file_path):
            mapped_dir, mapped_name = _map_static_entry(dir_path, file_name)
            if self._writer is not None and _table_compat._split(mapped_name)[0] is not None:
                with open(file_path, "rb") as f:
                    return self._writer.add(mapped_dir, mapped_name, f.read())
            return self._inner.add_file_from_path(mapped_dir, mapped_name, file_path)

        def finish(self):
            if self._writer is not None:
                self._writer.finish()
            return self._inner.finish()

        def __getattr__(self, name):
            return getattr(self._inner, name)


# Game 2.07: items with inline conditions (page sub-opacity conditions) are
# only supported on the parser's JSON path; the typed iteminfo functions raise
# NotImplementedError("InlineCondition: use JSON path"). The JSON path gives the
# same dicts for every other item (checked on 2.07.00: 6,055 of 6,055 equal)
# and writes the whole table back byte-identical, so the typed functions fall
# back to it here. Each fallback is logged.
import logging as _logging

_log = _logging.getLogger("dmm_parser.iteminfo")


def _needs_json_path(err: Exception) -> bool:
    return "JSON path" in str(err)


try:
    _native_parse_iteminfo_from_bytes = parse_iteminfo_from_bytes  # type: ignore[name-defined]
    _native_serialize_iteminfo = serialize_iteminfo  # type: ignore[name-defined]
    _native_parse_iteminfo_tracked = parse_iteminfo_tracked  # type: ignore[name-defined]
except NameError:
    _native_parse_iteminfo_from_bytes = None

if _native_parse_iteminfo_from_bytes is not None:
    def parse_iteminfo_from_bytes(data):  # type: ignore[no-redef]
        try:
            return _native_parse_iteminfo_from_bytes(data)
        except NotImplementedError as e:
            if not _needs_json_path(e):
                raise
            _log.info("iteminfo: typed reader refused (%s), using the JSON path", e)
            return parse_table("iteminfo", bytes(data), None)  # type: ignore[name-defined]

    def parse_iteminfo_from_file(path):  # type: ignore[no-redef]
        with open(path, "rb") as f:
            return parse_iteminfo_from_bytes(f.read())

    def serialize_iteminfo(items):  # type: ignore[no-redef]
        items = list(items)
        try:
            return _native_serialize_iteminfo(items)
        except NotImplementedError as e:
            if not _needs_json_path(e):
                raise
            _log.info("iteminfo: typed writer refused (%s), using the JSON path", e)
            return bytes(serialize_table("iteminfo", items))  # type: ignore[name-defined]

    def write_iteminfo_to_file(items, path):  # type: ignore[no-redef]
        data = serialize_iteminfo(items)
        with open(path, "wb") as f:
            f.write(bytes(data))

    def parse_iteminfo_tracked(data):  # type: ignore[no-redef]
        try:
            return _native_parse_iteminfo_tracked(data)
        except NotImplementedError as e:
            if not _needs_json_path(e):
                raise
        # Per item: field ranges where the typed reader can, else only the span.
        data = bytes(data)
        items = parse_table("iteminfo", data, None)  # type: ignore[name-defined]
        spans, off, plain = [], 0, 0
        for it in items:
            size = len(bytes(serialize_table("iteminfo", [it])))  # type: ignore[name-defined]
            span = {"start": off, "end": off + size, "size": size, "ranges": []}
            try:
                one = _native_parse_iteminfo_tracked(data[off:off + size])
                span["ranges"] = [dict(r, start=r["start"] + off, end=r["end"] + off)
                                  for r in one["spans"][0]["ranges"]]
            except NotImplementedError:
                plain += 1
            spans.append(span)
            off += size
        _log.info("iteminfo: tracked read via the JSON path, %d of %d items "
                  "without field ranges", plain, len(items))
        return {"items": items, "spans": spans}
