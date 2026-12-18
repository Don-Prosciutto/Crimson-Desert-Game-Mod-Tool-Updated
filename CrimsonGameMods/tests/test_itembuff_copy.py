from copy import deepcopy
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QComboBox, QDialog, QMessageBox, QPushButton, QTableView, QTableWidget, QTableWidgetItem

source = Path(os.environ.get("CGM_SOURCE", Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(source / "CrimsonGameMods"))
from gui.tabs.buffs_v319 import ItemBuffsTab
from mod_items import ItemSource

app = QApplication([])
stat = lambda key, value: {"stat": key, "change_mb": value}
buff = lambda key, level: {"buff": key, "level": level}
skill = lambda key, level: {"skill": key, "level": level}

def level(n, stats=None, buffs=None):
    return {
        "level": n, "enchant_stat_data": stats or {}, "equip_buffs": buffs or [],
        "buy_price_list": [{"key": 999, "price": {"price": 888}}],
        "equip_passive_buffs": [buff(88, 2)], "unk_u32_112": 0,
    }

class CopyDataTest(unittest.TestCase):
    def setUp(self):
        self.donor = {
            "key": 1, "string_key": "donor", "equip_passive_skill_list": [skill(10, 9), skill(11, 4), skill(11, 8), skill(12, 1)],
            "enchant_data_list": [
                level(0, {"max_stat_list": [stat(100, 9), stat(101, 4), stat(102, 6)],
                          "regen_stat_list": [stat(100, 2)]}, [buff(20, 9), buff(21, 4), buff(21, 8), buff(22, 5)]),
                level(1, {"max_stat_list": [stat(101, 8)], "stat_list_static_level": [stat(100, 4)]}, [buff(23, 6)]),
                level(2, {"max_stat_list": [stat(101, 16)]}),
            ],
        }
        self.target = {
            "key": 2, "string_key": "target", "equip_passive_skill_list": [skill(10, 2), skill(13, 3)],
            "enchant_data_list": [
                level(0, {"max_stat_list": [stat(100, 2), stat(103, 12)], "stat_list_static": [stat(150, 6)]},
                      [buff(20, 3), buff(24, 2)]),
                level(1, {"max_stat_list": [stat(103, 13)]}, [buff(21, 8), buff(25, 3)]),
            ],
        }
        self.empty = {"key": 3, "string_key": "empty", "equip_passive_skill_list": None, "enchant_data_list": None}
        self.donor_original = deepcopy(self.donor)
        self.target_original = deepcopy(self.target)
        self.tab = ItemBuffsTab(name_db=SimpleNamespace(get_name=lambda key: str(key)))
        self.tab._ensure_built()
        self.tab._buff_current_item = SimpleNamespace(item_key=1, name="donor")
        self.tab._buff_rust_items = [self.donor, self.target, self.empty]
        self.tab._buff_rust_lookup = {r["key"]: r for r in self.tab._buff_rust_items}
        self.tab._buff_items_table.setRowCount(3)
        for row, item in enumerate(self.tab._buff_rust_items):
            cell = QTableWidgetItem(item["string_key"])
            cell.setData(Qt.UserRole, SimpleNamespace(item_key=item["key"], name=item["string_key"]))
            self.tab._buff_items_table.setItem(row, 1, cell)

    def copy(self, buttons, selections=(), target_rows=(1, 2), mode="add"):
        stats_table = self.tab._buff_stats_table
        stats_table.setRowCount(len(selections))
        for row, descriptor in enumerate(selections):
            cell = QTableWidgetItem(str(descriptor))
            cell.setData(Qt.UserRole + 1, descriptor)
            stats_table.setItem(row, 0, cell)

        def drive(dlg):
            btns = {button.text(): button for button in dlg.findChildren(QPushButton)}
            self.dialog_buttons = btns
            for combo in dlg.findChildren(QComboBox):
                index = combo.findData(mode)
                if index >= 0:
                    combo.setCurrentIndex(index)
            for row in target_rows:
                dlg.findChild(QTableWidget, "copyTargets").selectRow(row)
            btns["Add Selected"].click()
            for row in range(len(selections)):
                dlg.findChild(QTableView, "copyStats").selectRow(row)
            for name in buttons:
                btns[name].click()
            return QDialog.Accepted

        with patch.object(QDialog, "exec", drive), patch.object(QMessageBox, "question", return_value=QMessageBox.Yes), \
             patch.object(QMessageBox, "information"), patch.object(QMessageBox, "warning") as warning, patch.object(self.tab, "_rebuild_index"), \
             patch.object(self.tab, "_buff_refresh_stats"):
            self.tab._open_item_copy_dialog(self.donor)
        self.last_warning = warning
        self.assertEqual(self.donor_original, self.donor)

    def test_passives_keep_highest_level(self):
        self.copy(["Copy Passive Data", "Copy Passive Data"])
        self.assertEqual(self.target["equip_passive_skill_list"], [skill(10, 9), skill(13, 3), skill(11, 8), skill(12, 1)])
        self.assertEqual(self.empty["equip_passive_skill_list"], [skill(10, 9), skill(11, 8), skill(12, 1)])
        self.assertEqual(self.target["enchant_data_list"], self.target_original["enchant_data_list"])

    def test_buffs_preserve_each_targets_level(self):
        self.copy(["Copy Buff Data", "Copy Buff Data"])
        levels = self.target["enchant_data_list"]
        self.assertEqual(levels[0]["equip_buffs"], [buff(20, 9), buff(24, 2), buff(21, 8), buff(22, 5)])
        self.assertEqual(levels[1]["equip_buffs"], [buff(21, 8), buff(25, 3), buff(20, 9), buff(22, 5)])
        self.assertEqual(self.empty["enchant_data_list"][0]["equip_buffs"], [buff(20, 9), buff(21, 8), buff(22, 5)])
        for new, old in zip(levels, self.target_original["enchant_data_list"], strict=True):
            self.assertEqual({k: v for k, v in new.items() if k != "equip_buffs"}, {k: v for k, v in old.items() if k != "equip_buffs"})

    def test_stats_merge_by_level_and_list_preserving_other_fields(self):
        self.copy(["Copy Stat Data", "Copy Stat Data"])
        levels = self.target["enchant_data_list"]
        self.assertEqual(levels[0]["enchant_stat_data"]["max_stat_list"], [stat(100, 20), stat(103, 12), stat(101, 8), stat(102, 12)])
        self.assertEqual(levels[0]["enchant_stat_data"]["regen_stat_list"], [stat(100, 4)])
        self.assertEqual(levels[0]["enchant_stat_data"]["stat_list_static"], [stat(150, 6)])
        self.assertEqual(levels[1]["enchant_stat_data"]["max_stat_list"], [stat(103, 13), stat(101, 16)])
        self.assertEqual(levels[2]["enchant_stat_data"]["max_stat_list"], [stat(101, 32)])
        self.assertEqual([row["level"] for row in self.empty["enchant_data_list"]], [0, 1, 2])
        for new, old in zip(levels[:2], self.target_original["enchant_data_list"], strict=True):
            self.assertEqual({k: v for k, v in new.items() if k != "enchant_stat_data"}, {k: v for k, v in old.items() if k != "enchant_stat_data"})
        self.assertFalse(levels[2].get("buy_price_list"))
        self.assertFalse(levels[2].get("equip_buffs"))

    def test_selected_only_merges_chosen_rows_including_new_level(self):
        self.copy(["Copy Selected Data", "Copy Selected Data"], (
            ("passive", 11), ("buff", 21), ("stat", 101, "max_stat_list", 4),
        ), target_rows=(0, 1, 2))
        for item in (self.target, self.empty):
            self.assertEqual(len(item["enchant_data_list"]), 3)
            self.assertEqual(item["enchant_data_list"][2]["equip_buffs"], [buff(21, 8)])
            self.assertEqual(item["enchant_data_list"][2]["enchant_stat_data"]["max_stat_list"], [stat(101, 32)])
        self.assertEqual(self.target["equip_passive_skill_list"], [skill(10, 2), skill(13, 3), skill(11, 8)])
        self.assertEqual(self.target["enchant_data_list"][1]["equip_buffs"], [buff(21, 8), buff(25, 3)])
        self.assertEqual(self.empty["equip_passive_skill_list"], [skill(11, 8)])
        self.assertEqual(self.empty["enchant_data_list"][0]["enchant_stat_data"]["max_stat_list"], [stat(101, 8)])

    def test_empty_donor_leaves_destination_and_dirty_flag_alone(self):
        self.donor["enchant_data_list"] = None
        self.donor["equip_passive_skill_list"] = None
        self.donor_original = deepcopy(self.donor)
        self.copy(["Copy Stat Data", "Copy Buff Data", "Copy Passive Data"])
        self.assertEqual(self.target_original, self.target)
        self.assertEqual(self.empty["enchant_data_list"], None)
        self.assertFalse(self.tab._buff_modified)


    def test_copied_entries_are_independent_between_destinations(self):
        self.copy(["Copy Passive Data", "Copy Buff Data", "Copy Stat Data"])
        passive = next(p for p in self.target["equip_passive_skill_list"] if p["skill"] == 11)
        passive["level"] = 99
        self.assertEqual(next(p["level"] for p in self.empty["equip_passive_skill_list"] if p["skill"] == 11), 8)
        self.target["enchant_data_list"][0]["equip_buffs"][-1]["level"] = 99
        self.assertEqual(self.target["enchant_data_list"][1]["equip_buffs"][-1]["level"], 5)
        self.assertEqual(self.empty["enchant_data_list"][0]["equip_buffs"][-1]["level"], 5)
        self.target["enchant_data_list"][0]["enchant_stat_data"]["max_stat_list"][-1]["change_mb"] = 99
        self.assertEqual(self.empty["enchant_data_list"][0]["enchant_stat_data"]["max_stat_list"][-1]["change_mb"], 6)
        self.assertEqual(self.donor, self.donor_original)

    def test_selected_buffs_come_from_displayed_enchant_level(self):
        with patch.object(self.tab, "_buff_refresh_stats"):
            self.tab._eb_level_target.setCurrentIndex(self.tab._eb_level_target.findData(1))
        self.copy(["Copy Selected Data"], [("buff", 23)], target_rows=(1,))
        for level in self.target["enchant_data_list"]:
            self.assertIn(buff(23, 6), level["equip_buffs"])
            self.assertNotIn(buff(22, 5), level["equip_buffs"])


    def test_existing_higher_buff_and_passive_levels_are_not_reduced(self):
        self.target["equip_passive_skill_list"][0]["level"] = 20
        self.target["enchant_data_list"][0]["equip_buffs"][0]["level"] = 30
        self.copy(["Copy Buff Data", "Copy Passive Data"], target_rows=(1,))
        self.assertEqual(self.target["equip_passive_skill_list"][0]["level"], 20)
        self.assertEqual(self.target["enchant_data_list"][0]["equip_buffs"][0]["level"], 30)

    def test_stat_sums_include_signed_values_and_duplicate_source_ids(self):
        self.donor["enchant_data_list"][0]["enchant_stat_data"]["max_stat_list"] = [
            stat(100, -9), stat(100, 3)]
        self.donor_original = deepcopy(self.donor)
        self.copy(["Copy Stat Data"], target_rows=(1, 2))
        self.assertEqual(self.target["enchant_data_list"][0]["enchant_stat_data"]["max_stat_list"][0], stat(100, -4))
        self.assertEqual(self.empty["enchant_data_list"][0]["enchant_stat_data"]["max_stat_list"], [stat(100, -6)])

    def test_stat_overflow_leaves_all_destinations_and_dirty_flag_unchanged(self):
        for field, maximum, increment in (
            ("stat_list_static_level", 127, 1),
            ("max_stat_list", (1 << 63) - 1, 1),
            ("max_stat_list", -(1 << 63), -1),
        ):
            with self.subTest(field=field, maximum=maximum):
                self.setUp()
                self.donor["enchant_data_list"][0]["enchant_stat_data"][field] = [stat(100, increment)]
                self.empty["enchant_data_list"] = [level(0, {field: [stat(100, maximum)]})]
                self.donor_original = deepcopy(self.donor)
                before = deepcopy(self.tab._buff_rust_items)
                self.copy(["Copy Stat Data"])
                self.assertEqual(self.tab._buff_rust_items, before)
                self.assertFalse(self.tab._buff_modified)
                self.last_warning.assert_called_once()

    def test_default_mode_replaces_matching_values(self):
        self.copy(["Copy Stat Data", "Copy Stat Data", "Copy Passive Data"], target_rows=(1,), mode="replace")
        levels = self.target["enchant_data_list"]
        # stat 100 takes the donor's 9 (not 2 + 9 + 9), stat 103 of the destination stays
        self.assertEqual(levels[0]["enchant_stat_data"]["max_stat_list"],
                         [stat(100, 9), stat(103, 12), stat(101, 4), stat(102, 6)])
        self.assertEqual(levels[0]["enchant_stat_data"]["stat_list_static"], [stat(150, 6)])
        # passive 10 takes the donor's level 9; the destination's own passive 13 stays
        self.assertEqual(self.target["equip_passive_skill_list"][:2], [skill(10, 9), skill(13, 3)])

    def test_default_mode_is_replace(self):
        tab = self.tab
        seen = {}

        def drive(dlg):
            for combo in dlg.findChildren(QComboBox):
                if combo.findData("add") >= 0:
                    seen["mode"] = combo.currentData()
            return QDialog.Accepted
        with patch.object(QDialog, "exec", drive):
            tab._open_item_copy_dialog(self.donor)
        self.assertEqual(seen.get("mode"), "replace")

    def test_undo_last_copy_restores_destinations(self):
        self.copy(["Copy Stat Data", "Copy Stat Data", "Undo last copy"], target_rows=(1,))
        levels = self.target["enchant_data_list"]
        # after two additive copies, undo restores the state before the second one
        self.assertEqual(levels[0]["enchant_stat_data"]["max_stat_list"],
                         [stat(100, 11), stat(103, 12), stat(101, 4), stat(102, 6)])


    def test_noop_does_not_erase_last_undo(self):
        self.copy(["Copy Stat Data", "Copy Stat Data", "Undo last copy"], target_rows=(1,), mode="replace")
        self.assertEqual(self.target, self.target_original)

    def test_undo_restores_dirty_and_dependencies(self):
        self.tab._buff_copy_dependencies = {"earlier.json"}
        self.tab._buff_mod_item_sources = {1: ItemSource(creator="donor.json", mods=["donor.json"])}
        self.copy(["Copy Stat Data", "Undo last copy"])
        self.assertEqual(self.tab._buff_copy_dependencies, {"earlier.json"})
        self.assertFalse(self.tab._buff_modified)


if __name__ == "__main__":
    unittest.main(verbosity=2)
