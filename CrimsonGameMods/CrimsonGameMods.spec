# -*- mode: python ; coding: utf-8 -*-

import os
from pathlib import Path
Path("quest_packs").mkdir(exist_ok=True)

# Embedded Save Editor (all-in-one): regenerate save_editor/ from
# ../CrimsonSaveEditor before the analysis, so the EXE always carries the
# current Save Editor. See tools/vendor_save_editor.py.
import runpy as _runpy_se
_runpy_se.run_path(os.path.join(SPECPATH, 'tools', 'vendor_save_editor.py'), run_name='__main__')
_SE_MODULES = ['save_editor'] + sorted(
    'save_editor.' + f[:-3] for f in os.listdir(os.path.join(SPECPATH, 'save_editor'))
    if f.endswith('.py') and f != '__init__.py') + [
    'save_editor.crimson_rs', 'save_editor.crimson_rs.pack_mod',
    'save_editor.crimson_rs.create_pack', 'save_editor.crimson_rs.enums',
    'save_editor.crimson_rs.validate_game_dir']

a = Analysis(
    ['main.py'],
    pathex=['.'],
    binaries=[('dmm_parser/dmm_parser.pyd', 'dmm_parser'), ('dmm_parser/dmm_parser.abi3.so', 'dmm_parser')],
    datas=[('crimson_data.db.gz', '.'), ('cdmw/LICENSE', 'cdmw'), ('data', 'data'), ('vfx_equip_attachments.json', '.'), ('parc_parser.dll', '.'), ('locale', 'locale'), ('knowledge_packs', 'knowledge_packs'), (os.path.join(SPECPATH, '..', 'knowledge_packs'), 'knowledge_packs'), ('quest_packs', 'quest_packs'), ('dropset_packs', 'dropset_packs'), ('localizationstring_eng_items.tsv', '.'), ('pabgb_parser_local.py', '.'), ('crimson_rs', 'crimson_rs'), ('dmm_parser', 'dmm_parser'), ('game_baselines', 'game_baselines'), ('save_editor', 'save_editor')],
    hiddenimports=['weapon_colors', 'dmm_pack', 'gui.pick_list_dialog', 'cdmw', 'cdmw.core', 'cdmw.core.effect_binary', 'cdmw.core.prefab_binary', 'cdmw.core.prefab_blob_tail', 'cdmw.core.prefab_collection_spans', 'game_write_guard', 'table_layout', 'game_version', 'mod_check', 'schema_item_index', 'save_parser', 'client_names', 'lz4', 'lz4.block', 'iteminfo_parser', 'cryptography', 'cryptography.hazmat.primitives.ciphers', 'cryptography.hazmat.primitives.ciphers.algorithms', 'parc_inserter3', 'storeinfo_parser', 'factionnode_operator_parser', 'fieldinfo_parser', 'vehicleinfo_parser', 'regioninfo_parser', 'armor_catalog', 'character_mesh_swap', 'gimmickinfo_parser', 'pipeline_report', 'characterinfo_full_parser', 'data_db', 'gui.tabs.buffs_v319', 'gui.tabs.field_edit', 'gui.tabs.skill_tree', 'gui.tabs.iteminfo_inspector', 'gui.item_creator_dialog', 'gui.add_to_save_dialog', 'gui.iteminfo_index', 'gui.dialogs', 'gui.theme', 'gui.icons', 'gui.area_nav', 'gui.fit_controls', 'gui.stat_rows', 'gui.page_polish', 'perf_util', 'PySide6.QtSvg', 'gui.utils', 'gui.icon_preview', 'gui.flow_layout', 'selftest', 'pabgh_index', 'gui.selftest_ui', 'buff_names_readable', 'mod_conflicts', 'gui.mod_conflicts_ui', 'gui_i18n', 'i18n', 'lang_pack_downloader', 'gui.language_picker', 'item_creator', 'skilltreeinfo_parser', 'skillinfo_parser', 'mercenaryinfo_parser', 'dropset_editor', 'dropset_dmm', 'equipslotinfo_parser', 'gui.tabs.stacker', 'gui.tabs.mercpets', 'gui.tabs.world', 'gui.tabs.bagspace', 'gui.tabs.map_colors', 'map_colors', 'gui.tabs.items', 'gui.tabs.load_manager', 'gui.tabs.presets', 'presets_engine', 'icon_cache', 'item_db', 'item_packs', 'item_scanner', 'models', 'paz_patcher', 'localization', 'overlay_coordinator', 'shared_state', 'store_editor', 'wantedinfo_parser', 'terrain_spawn_parser'] + _SE_MODULES,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['PyQt5'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

# Draw splash.png from updater.APP_VERSION on every build. The PNG in the
# repository still said v2.0.7 long after the version had moved on, because
# regenerating it (tools/regen_splash.py) was a manual step nobody ran.
try:
    import runpy as _runpy
    _runpy.run_path(os.path.join(SPECPATH, 'tools', 'regen_splash.py'), run_name='__main__')
except Exception as _e:  # the build must not fail over a picture
    print(f"WARNING: splash.png not regenerated ({_e}); the old image is used")

# Read version from updater.py so splash always matches
import re as _re
with open('updater.py', 'r') as _f:
    _m = _re.search(r'APP_VERSION\s*=\s*["\']([^"\']+)', _f.read())
_app_ver = _m.group(1) if _m else '?'

splash = Splash(
    'splash.png',
    binaries=a.binaries,
    datas=a.datas,
    text_pos=(24, 195),
    text_size=10,
    text_color='#F0F0F5',
    text_default=f'v{_app_ver} — Initializing...',
    always_on_top=True,
)

version_info = None
if os.name == "nt":
    from PyInstaller.utils.win32.versioninfo import (
        FixedFileInfo, StringFileInfo, StringStruct, StringTable,
        VarFileInfo, VarStruct, VSVersionInfo,
    )
    parts = tuple(int(part) for part in _app_ver.split("."))
    numeric_version = (parts + (0, 0, 0, 0))[:4]
    version_info = VSVersionInfo(
        ffi=FixedFileInfo(
            filevers=numeric_version, prodvers=numeric_version,
            mask=0x3F, flags=0, OS=0x40004, fileType=1,
            subtype=0, date=(0, 0),
        ),
        kids=[
            StringFileInfo([StringTable("040904B0", [
                StringStruct("CompanyName", "RicePaddySoftware"),
                StringStruct("FileDescription", "Crimson Desert Game Mod Tool"),
                StringStruct("FileVersion", _app_ver),
                StringStruct("InternalName", "CrimsonGameMods"),
                StringStruct("LegalCopyright", "Copyright (c) 2026 RicePaddySoftware and contributors"),
                StringStruct("OriginalFilename", "CrimsonGameMods.exe"),
                StringStruct("ProductName", "Crimson Desert Game Mod Tool"),
                StringStruct("ProductVersion", _app_ver),
                StringStruct("Comments", "Community maintenance by Don_Prosciutto. Complete ItemBuffs config and replacement exports."),
            ])]),
            VarFileInfo([VarStruct("Translation", [1033, 1200])]),
        ],
    )

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    splash,
    splash.binaries,
    [],
    name='CrimsonGameMods',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    icon='app_icon.ico',
    version=version_info,
    codesign_identity=None,
    entitlements_file=None,
)
