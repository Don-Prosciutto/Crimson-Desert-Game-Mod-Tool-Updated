from copy import deepcopy
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

SOURCE=Path(os.environ.get("CGM_SOURCE",Path(__file__).resolve().parents[2]))
sys.path.insert(0,str(SOURCE/"CrimsonGameMods"))
import dmm_parser as native
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication,QDialog,QMessageBox,QInputDialog,QFileDialog,QPushButton
from gui.tabs.buffs_v319 import ItemBuffsTab
from paz_patcher import ItemBuffPatcher
from table_index import TableIndex,IndexEntry,OLD
app=QApplication.instance() or QApplication([])

class ModItemUITest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix="cgm-ui-mod-")
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);(self.root/"mods").mkdir()
        self.donor=json.loads((Path(__file__).parent/"fixtures/mod-item-donor.json").read_text())
        self.raw=bytes(native.serialize_iteminfo([self.donor]))
        self.clone={"op":"clone_record","source_key":self.donor["key"],"new_key":991101,
                    "patches":[{"path":"string_key","new":"991101_Custom_Cloak"}]}
        (self.root/"mods/items.json").write_text(json.dumps({"format":3,"targets":[{"file":"iteminfo.pabgb","intents":[self.clone]}]}))
        (self.root/"config.json").write_text(json.dumps({"modsPath":str(self.root/"mods"),"activeMods":["items.json"],"definitiveLoadOrder":["items.json"]}))
        self.tab=ItemBuffsTab(name_db=SimpleNamespace(get_name=lambda k:"Unknown "+str(k)))
        self.tab._ensure_built()
        self.tab._config={"dmm_dir":str(self.root),"game_install_path":str(self.root/"game"),"itembuffs_read_dmm_items":True}
        self.tab._game_path=str(self.root/"game")
        self.tab._buff_patcher=ItemBuffPatcher(self.tab._game_path)
        self.tab._buff_patcher._original_data=self.raw
        self.tab._buff_patcher.extract_iteminfo=lambda:self.raw
        self.tab._buff_icons_enabled=False
        self.index=TableIndex(OLD,4,4,[IndexEntry(self.donor["key"],0,None,None,self.donor["key"].to_bytes(4,"little"))]).to_bytes()
        self.patchers=[
            patch("gui.tabs.buffs_v319._is_game_running",return_value=False),
            patch("gui.tabs.buffs_v319._dlc_item_records",return_value=(b"",set())),
            patch.object(self.tab,"_buff_load_gimmick_names"),
            patch.object(self.tab,"_build_effect_catalog"),
            patch.object(self.tab,"_rebuild_index"),
            patch.object(QMessageBox,"warning"),
            patch.object(QMessageBox,"critical"),
            patch.object(QMessageBox,"information"),
            patch.object(QMessageBox,"question",return_value=QMessageBox.Yes),
        ]
        for p in self.patchers:p.start();self.addCleanup(p.stop)
        self.tab._buff_extract_rust()

    def require_custom(self):
        self.assertIn(991101,self.tab._buff_rust_lookup,"DMM custom item was not loaded automatically")

    def test_auto_extract_populates_lookup_search_and_mod_filter(self):
        self.require_custom()
        self.tab._buff_search.setText("991101")
        self.tab._buff_search_items()
        self.assertEqual(self.tab._buff_items_table.rowCount(),1)
        cell=self.tab._buff_items_table.item(0,1)
        self.assertEqual(cell.data(Qt.UserRole).item_key,991101)
        self.assertIn("items.json",cell.toolTip())
        self.tab._buff_search.clear()
        self.tab._buff_mod_only.setChecked(True)
        self.assertEqual(self.tab._buff_items_table.rowCount(),1)

    def test_inventory_includes_owned_custom_item(self):
        self.require_custom()
        self.tab._items=[SimpleNamespace(item_key=991101),SimpleNamespace(item_key=987654)]
        self.tab._buff_show_my_inventory(silent=True)
        self.assertEqual(self.tab._buff_items_table.rowCount(),1)
        self.assertEqual(self.tab._buff_items_table.item(0,1).data(Qt.UserRole).item_key,991101)

    def test_export_only_user_edits_against_custom_id_with_source_notes(self):
        self.require_custom()
        baseline=bytes(self.tab._buff_data)
        self.tab._buff_rust_lookup[991101]["max_stack_count"]=11
        path=self.root/"edited.field.json"
        with patch.object(self.tab,"_confirm_weapon_buff_risk",return_value=True), \
             patch.object(QInputDialog,"getText",return_value=("Custom edit",True)), \
             patch.object(QFileDialog,"getSaveFileName",return_value=(str(path),"")):
            self.tab._buff_export_field_json_v3_inner()
        doc=json.loads(path.read_text())
        intents=next(t["intents"] for t in doc["targets"] if t["file"]=="iteminfo.pabgb")
        self.assertTrue(intents)
        self.assertEqual({i["op"] for i in intents},{"set"})
        self.assertEqual({i["key"] for i in intents},{991101})
        self.assertIn("items.json",doc["modinfo"]["cgm_source_mods"])
        applied=native.apply_intents("iteminfo",baseline,None,intents)
        self.assertEqual({x["key"]:x for x in native.parse_iteminfo_from_bytes(bytes(applied["body"]))},self.tab._buff_rust_lookup)

    def test_reset_restores_effective_baseline_and_keeps_custom_visible(self):
        self.require_custom()
        baseline=deepcopy(self.tab._buff_rust_lookup[991101])
        self.tab._buff_rust_lookup[991101]["max_stack_count"]=22
        self.tab._buff_remove_all()
        self.assertEqual(self.tab._buff_rust_lookup[991101],baseline)
        self.assertIn(991101,{i.item_key for i in self.tab._buff_items})
        self.assertFalse(self.tab._buff_modified)

    def test_full_rebuild_keeps_added_records_and_indexes_them(self):
        self.require_custom()
        def extract(game,group,directory,name):
            return self.raw if name.endswith("pabgb") else self.index
        with patch("crimson_rs.extract_file",side_effect=extract):
            body=self.tab._rebuild_full_iteminfo()
        items=native.parse_iteminfo_from_bytes(bytes(body))
        self.assertEqual({x["key"] for x in items},{self.donor["key"],991101})
        from table_index import read_index
        idx=read_index(self.tab._buff_rebuilt_pabgh)
        self.assertEqual(set(idx.keys()),{self.donor["key"],991101})

    def test_copy_stats_to_custom_destination_adds_values(self):
        self.require_custom()
        self.tab._buff_search.setText("991101")
        self.tab._buff_search_items()
        current=next(x for x in self.tab._buff_items if x.item_key==self.donor["key"])
        self.tab._buff_current_item=current
        before=deepcopy(self.tab._buff_rust_lookup[991101])
        def drive(dlg):
            buttons={b.text():b for b in dlg.findChildren(QPushButton)}
            from PySide6.QtWidgets import QTableWidget
            dlg.findChild(QTableWidget, "copyTargets").selectRow(0)
            buttons["Add Selected"].click()
            from PySide6.QtWidgets import QComboBox
            for combo in dlg.findChildren(QComboBox):
                if combo.findData("add") >= 0:
                    combo.setCurrentIndex(combo.findData("add"))
            buttons["Copy Stat Data"].click()
            return QDialog.Accepted
        with patch.object(QDialog,"exec",drive),patch.object(self.tab,"_buff_refresh_stats"):
            self.tab._open_item_copy_dialog(self.tab._buff_rust_lookup[self.donor["key"]])
        after=self.tab._buff_rust_lookup[991101]
        found=False
        for old,new in zip(before["enchant_data_list"],after["enchant_data_list"],strict=True):
            for field,values in old["enchant_stat_data"].items():
                if values:
                    found=True
                    self.assertEqual({x["stat"]:x["change_mb"] for x in new["enchant_stat_data"][field]},
                                     {x["stat"]:2*x["change_mb"] for x in values})
        self.assertTrue(found)

    def test_overlay_containing_dlc_keeps_dlc_out_of_mod_added_filter(self):
        dlc=deepcopy(self.donor);dlc.update(key=991102,string_key="DLC_Only_Cloak")
        dlc_body=bytes(native.serialize_iteminfo([dlc]))
        overlay=self.raw+dlc_body
        self.tab._buff_vanilla_main=self.raw
        with (patch.object(self.tab,"_buff_extract_iteminfo_preferring_overlay",return_value=(overlay,"0058/")), 
             patch("gui.tabs.buffs_v319._dlc_item_records",return_value=(dlc_body,{991102}))):
            self.tab._buff_extract_rust()
        self.assertEqual(self.tab._buff_mod_added,{991101})
        self.assertEqual(self.tab._buff_dlc_keys,{991102})

    def test_search_before_extract_also_discovers_custom_items(self):
        self.tab._buff_data=None
        self.tab._buff_rust_items=None
        self.tab._buff_search.setText("991101")
        self.tab._buff_search_items()
        self.assertIn(991101,self.tab._buff_rust_lookup)
        self.assertEqual(self.tab._buff_items_table.rowCount(),1)

    def test_created_dlc_item_exports_to_dlc_and_stays_out_of_main_rebuild(self):
        from gui.tabs.buffs_v319 import _DLC_TABLE_KEYS
        dlc=deepcopy(self.donor);dlc.update(key=991102,string_key="DLC_Only_Cloak")
        dlc_body=bytes(native.serialize_iteminfo([dlc]))
        creation={"op":"clone_record","source_key":991102,"new_key":991103,
                  "patches":[{"path":"string_key","new":"Mod_DLC_Cloak"}]}
        doc={"format":3,"targets":[{"file":"iteminfo.pabgb","intents":[self.clone]},
                                 {"file":"iteminfo.dlc_01.pabgb","intents":[creation]}]}
        (self.root/"mods/items.json").write_text(json.dumps(doc))
        def get_dlc(game,known):
            _DLC_TABLE_KEYS["iteminfo.dlc_01.pabgb"]={991102}
            return dlc_body,{991102}
        with patch("gui.tabs.buffs_v319._dlc_item_records",side_effect=get_dlc):
            self.tab._buff_extract_rust()
        self.assertEqual(self.tab._buff_mod_added,{991101,991103})
        self.tab._buff_rust_lookup[991103]["max_stack_count"]=12
        path=self.root/"dlc-edit.field.json"
        with (patch.object(self.tab,"_confirm_weapon_buff_risk",return_value=True),
             patch.object(QInputDialog,"getText",return_value=("DLC edit",True)), 
             patch.object(QFileDialog,"getSaveFileName",return_value=(str(path),""))):
            self.tab._buff_export_field_json_v3_inner()
        exported=json.loads(path.read_text())
        self.assertEqual([t["file"] for t in exported["targets"]],["iteminfo.dlc_01.pabgb"])
        self.assertTrue(exported["modinfo"]["requires_dlc"])
        def extract(game,group,directory,name):
            return self.raw if name.endswith("pabgb") else self.index
        with patch("crimson_rs.extract_file",side_effect=extract):
            body=self.tab._rebuild_full_iteminfo()
        self.assertEqual({x["key"] for x in native.parse_iteminfo_from_bytes(bytes(body))},
                         {self.donor["key"],991101})

    def test_checkbox_does_first_extract_and_search(self):
        self.tab._config.pop("itembuffs_read_dmm_items")
        self.tab._buff_data = None
        self.tab._buff_mod_discovery = None
        self.tab._buff_rust_items = None
        self.tab._buff_rust_lookup = {}
        self.tab._buff_search.setText("custom_cloak")
        self.tab._buff_mod_only.setChecked(True)
        self.require_custom()
        self.assertEqual(self.tab._buff_items_table.rowCount(), 1)
        self.assertTrue(all(a.isChecked() for a in self.tab._dmm_items_actions))

    def test_checkbox_preserves_draft_and_resets_to_new_baseline(self):
        self.tab._config.pop("itembuffs_read_dmm_items")
        self.tab._buff_extract_rust()
        key = self.donor["key"]
        self.tab._buff_rust_lookup[key]["max_stack_count"] = 92
        self.tab._buff_copy_dependencies = {"donor.json"}
        self.tab._buff_modified = True
        self.tab._buff_search.setText("custom")
        self.tab._buff_mod_only.setChecked(True)
        self.require_custom()
        self.assertEqual(self.tab._buff_items_table.rowCount(), 1)
        self.assertEqual(self.tab._buff_rust_lookup[key]["max_stack_count"], 92)
        self.assertTrue(self.tab._buff_modified)
        self.assertEqual(self.tab._buff_copy_dependencies, {"donor.json"})
        self.tab._buff_mod_only.setChecked(False)
        self.require_custom()
        self.tab._buff_remove_all()
        self.assertEqual(self.tab._buff_rust_lookup[key]["max_stack_count"], self.donor["max_stack_count"])
        self.require_custom()

    def test_missing_dmm_is_visible_and_checkbox_retries(self):
        self.tab._buff_extract_vanilla()
        with patch("mod_items.locate_dmm", return_value=""):
            self.tab._buff_mod_only.setChecked(True)
        self.assertIn("DMM", self.tab._buff_status_label.text())
        self.assertFalse(self.tab._buff_mod_only.isChecked())
        self.tab._buff_mod_only.setChecked(True)
        self.require_custom()

    def test_bad_dmm_config_does_not_abort_base_extraction(self):
        self.tab._buff_rust_lookup = {}
        with patch("mod_items.locate_dmm", side_effect=ValueError("bad config")):
            self.tab._buff_extract_rust()
        self.assertIn(self.donor["key"],self.tab._buff_rust_lookup)
        self.assertIn("bad config",self.tab._buff_status_label.text())


    def test_checkbox_detects_changed_dmm_selection_after_previous_scan(self):
        self.tab._buff_mod_only.setChecked(True)
        self.tab._buff_mod_only.setChecked(False)
        (self.root/"config.json").write_text(json.dumps({"modsPath":str(self.root/"mods"),"activeMods":[]}))
        self.tab._buff_mod_only.setChecked(True)
        self.assertEqual(self.tab._buff_items_table.rowCount(),0)
        self.assertNotIn(991101, self.tab._buff_mod_added)


    def _copy_from_result(self, key, drive):
        from PySide6.QtWidgets import QMenu
        from gui.iteminfo_index import IteminfoIndex
        self.tab._index = IteminfoIndex(self.tab._buff_rust_items)
        table = self.tab._buff_items_table
        cell = next(table.item(r, 1) for r in range(table.rowCount())
                    if table.item(r, 1).data(Qt.UserRole).item_key == key)
        class CopyMenu(QMenu):
            def exec(self, pos):
                return next(a for a in self.actions() if a.text() == "Copy data to items")
        with patch("PySide6.QtWidgets.QMenu", CopyMenu), patch.object(QDialog, "exec", drive):
            self.tab._buff_items_context_menu(table.visualItemRect(cell).center())

    def _editor_state(self):
        controls = (self.tab._buff_search, self.tab._buff_items_table, self.tab._buff_stats_table)
        return [(widget.parentWidget(), widget.parentWidget().isHidden(), widget.isHidden())
                for widget in controls] + [table.selectionMode() for table in controls[1:]]

    def test_copy_menu_without_selection_keeps_editor_controls(self):
        from PySide6.QtWidgets import QLabel
        self.tab._buff_search.setText("cloak")
        self.tab._buff_search_items()
        self.assertEqual(self.tab._buff_items_table.rowCount(), 2)
        self.assertIsNone(self.tab._buff_current_item)
        before = self._editor_state()
        seen = []
        def cancel(dlg):
            seen.append([label.text() for label in dlg.findChildren(QLabel)])
            self.assertEqual(self._editor_state(), before)
            self.assertGreater(self.tab._buff_stats_table.rowCount(), 0)
            return QDialog.Rejected
        for key in (991101, self.donor["key"], 991101):
            self.tab._buff_items_table.clearSelection()
            self.tab._buff_current_item = None
            self._copy_from_result(key, cancel)
            self.assertEqual(self._editor_state(), before)
            self.assertTrue(any(str(key) in title for title in seen[-1]))
            self.assertEqual(self.tab._buff_current_item.item_key, key)
        self.assertEqual(self.tab._buff_items_table.rowCount(), 2)
        self.assertFalse(self.tab._buff_modified)

    def test_copy_dialog_exception_leaves_editor_usable(self):
        self.tab._buff_search.setText("991101")
        self.tab._buff_search_items()
        before = self._editor_state()
        with patch.object(QDialog, "exec", side_effect=RuntimeError("interrupted")):
            with self.assertRaisesRegex(RuntimeError, "interrupted"):
                self.tab._open_item_copy_dialog(self.tab._buff_rust_lookup[991101])
        self.assertEqual(self._editor_state(), before)
        self.tab._buff_search.setText(str(self.donor["key"]))
        self.tab._buff_search.returnPressed.emit()
        self.assertEqual(self.tab._buff_current_item.item_key, self.donor["key"])

    def test_copy_search_does_not_replace_clicked_donor_or_editor_results(self):
        from PySide6.QtWidgets import QLineEdit, QTableWidget, QLabel, QListWidget
        donor_key = self.donor["key"]
        self.tab._buff_search.setText("cloak")
        self.tab._buff_search_items()
        self.tab._buff_current_item = next(x for x in self.tab._buff_items if x.item_key == donor_key)
        self.tab._buff_rust_lookup[991101]["equip_passive_skill_list"] = [{"skill":376,"level":4}]
        before = deepcopy(self.tab._buff_rust_lookup[991101])
        def drive(dlg):
            self.assertTrue(any("991101" in label.text() for label in dlg.findChildren(QLabel)))
            search = dlg.findChild(QLineEdit, "copySearch")
            targets = dlg.findChild(QTableWidget, "copyTargets")
            buttons = {b.text():b for b in dlg.findChildren(QPushButton)}
            for query, count in (("no-such-key",0), ("cloak",2), (str(donor_key),1)):
                search.setText(query)
                search.returnPressed.emit()
                self.assertEqual(targets.rowCount(), count)
                self.assertEqual(self.tab._buff_current_item.item_key, 991101)
            targets.selectRow(0)
            buttons["Add Selected"].click()
            self.assertEqual(dlg.findChild(QListWidget).count(), 1)
            buttons["Copy Passive Data"].click()
            return QDialog.Accepted
        self._copy_from_result(991101, drive)
        self.assertIn({"skill":376,"level":4}, self.tab._buff_rust_lookup[donor_key]["equip_passive_skill_list"])
        self.assertEqual(self.tab._buff_rust_lookup[991101], before)
        self.assertEqual(self.tab._buff_search.text(), "cloak")
        self.assertEqual(self.tab._buff_items_table.rowCount(), 2)


    def test_copy_repeated_modal_close_preserves_editor(self):
        from PySide6.QtCore import QTimer, QEvent
        from PySide6.QtWidgets import QTableView
        self.tab._buff_search.setText("991101")
        self.tab._buff_search_items()
        before = self._editor_state()
        rows = []
        def close_modal():
            dialog = QApplication.activeModalWidget()
            try:
                stats = dialog.findChild(QTableView, "copyStats")
                rows.append(stats.model().rowCount())
            finally:
                dialog.reject()
        for _ in range(3):
            QTimer.singleShot(0, close_modal)
            self.tab._open_item_copy_dialog(self.tab._buff_rust_lookup[991101])
            QApplication.sendPostedEvents(None, QEvent.DeferredDelete)
            self.assertEqual(self._editor_state(), before)
            self.assertEqual(self.tab._buff_search.text(), "991101")
            self.assertEqual(self.tab._buff_items_table.rowCount(), 1)
        self.assertGreater(self.tab._buff_stats_table.rowCount(), 0)
        self.assertEqual(rows, [self.tab._buff_stats_table.rowCount()] * 3)
        self.assertFalse(self.tab._buff_modified)


if __name__=="__main__":
    unittest.main(verbosity=2)
