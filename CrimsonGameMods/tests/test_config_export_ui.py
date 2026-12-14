from copy import deepcopy
import json,os,runpy,sys,unittest
from pathlib import Path
from unittest.mock import patch
SOURCE=Path(os.environ.get("CGM_SOURCE",Path(__file__).resolve().parents[2]))
base=runpy.run_path(str(SOURCE/"CrimsonGameMods/tests/test_mod_items_ui.py"))
Base=base["ModItemUITest"]
native=base["native"]
QInputDialog,QFileDialog=base["QInputDialog"],base["QFileDialog"]

class ConfigExportUITest(unittest.TestCase):
    setUp=Base.setUp
    require_custom=Base.require_custom

    def load_config(self,changes):
        path=self.root/"edit.itembuffs-config.json"
        path.write_text(json.dumps({"format":"crimson_itembuffs_config","version":1,"items":changes}))
        with patch.object(QFileDialog,"getOpenFileName",return_value=(str(path),"")), \
             patch.object(self.tab,"_confirm_weapon_buff_risk",return_value=True):
            self.tab._buff_load_config()

    def export(self,path,choice="keep"):
        with patch.object(QInputDialog,"getText",return_value=("My ItemBuffs Mod armored",True)), \
             patch.object(QFileDialog,"getSaveFileName",return_value=(str(path),"")), \
             patch.object(self.tab,"_buff_ask_export_merge",return_value=choice), \
             patch.object(self.tab,"_confirm_weapon_buff_risk",return_value=True):
            self.tab._buff_export_field_json_v3_inner()
        self.assertTrue(path.exists(),"CGM did not export the explicit edits")
        return json.loads(path.read_text())

    def test_loading_config_keeps_discovered_custom_items(self):
        self.load_config({"991101":{"string_key":"991101_Custom_Cloak","max_stack_count":88}})
        self.assertIn(991101,self.tab._buff_rust_lookup)
        self.assertEqual(self.tab._buff_rust_lookup[991101]["max_stack_count"],88)

    def test_explicit_config_equal_to_loaded_values_still_exports(self):
        value=self.tab._buff_rust_lookup[self.donor["key"]]["max_endurance"]
        self.load_config({str(self.donor["key"]):{"string_key":self.donor["string_key"],"field_overrides":{"max_endurance":value}}})
        doc=self.export(self.root/"equal.field.json")
        self.assertTrue(any(i["field"]=="max_endurance" and i["new"]==value for t in doc["targets"] for i in t["intents"]))

    def test_config_save_keeps_custom_item_with_added_enchant_level(self):
        target=self.tab._buff_rust_lookup[991101]
        extra=deepcopy(target["enchant_data_list"][-1]);extra["level"]=11
        target["enchant_data_list"].append(extra)
        self.tab._buff_modified=True
        path=self.root/"saved.itembuffs-config.json"
        with patch.object(QInputDialog,"getText",return_value=("My custom edits",True)), \
             patch.object(QFileDialog,"getSaveFileName",return_value=(str(path),"")):
            self.tab._buff_save_config()
        self.assertTrue(path.exists())
        doc=json.loads(path.read_text())
        self.assertIn("991101",doc["items"])
        self.assertEqual(doc["version"],2)
        self.assertEqual(len(doc["items"]["991101"]["field_overrides"]["enchant_data_list"]),12)

    def test_replacing_own_export_keeps_old_edits_without_self_dependency(self):
        name="My_ItemBuffs_Mod_armored.field.json"
        old={"format":3,"format_minor":1,"modinfo":{"author":"CrimsonGameMods ItemBuffs","version":"1.0","cgm_source_mods":[name]},
             "targets":[{"file":"iteminfo.pabgb","intents":[
                 {"op":"set","key":self.donor["key"],"entry":self.donor["string_key"],"field":"max_endurance","new":123}]}]}
        (self.root/"mods"/name).write_text(json.dumps(old))
        cfg=json.loads((self.root/"config.json").read_text());cfg["activeMods"].append(name);cfg["definitiveLoadOrder"].append(name)
        (self.root/"config.json").write_text(json.dumps(cfg))
        self.tab._buff_extract_rust()
        self.tab._buff_rust_lookup[self.donor["key"]]["max_stack_count"]=22
        doc=self.export(self.root/name)
        intents=[i for t in doc["targets"] for i in t["intents"]]
        self.assertTrue(any(i["field"]=="max_endurance" and i["new"]==123 for i in intents))
        self.assertTrue(any(i["field"]=="max_stack_count" and i["new"]==22 for i in intents))
        self.assertNotIn(name,doc["modinfo"].get("cgm_source_mods",[]))

    def test_replace_choice_drops_old_edits_and_keeps_backup(self):
        name="My_ItemBuffs_Mod_armored.field.json"
        old={"format":3,"format_minor":1,"modinfo":{"author":"CrimsonGameMods ItemBuffs","version":"1.0"},
             "targets":[{"file":"iteminfo.pabgb","intents":[
                 {"op":"set","key":self.donor["key"],"entry":self.donor["string_key"],"field":"max_endurance","new":123}]}]}
        path=self.root/name
        path.write_text(json.dumps(old))
        self.tab._buff_extract_rust()
        self.tab._buff_rust_lookup[self.donor["key"]]["max_stack_count"]=22
        doc=self.export(path,choice="replace")
        self.assertEqual(doc["modinfo"]["version"], "1.0.1")
        intents=[i for t in doc["targets"] for i in t["intents"]]
        self.assertFalse(any(i["field"]=="max_endurance" for i in intents))
        self.assertTrue(any(i["field"]=="max_stack_count" and i["new"]==22 for i in intents))
        backup=path.with_name(name+".bak")
        self.assertEqual(json.loads(backup.read_text()),old)

    def test_repeated_export_after_loading_another_config_keeps_saved_edits(self):
        name="My_ItemBuffs_Mod_armored.field.json"
        path=self.root/name
        self.tab._buff_rust_lookup[self.donor["key"]]["max_stack_count"]=22
        self.export(path)
        self.load_config({str(self.donor["key"]):{"field_overrides":{"max_endurance":123}}})
        doc=self.export(path)
        ops=[i for t in doc["targets"] for i in t["intents"]]
        self.assertTrue(any(i["field"]=="max_stack_count" and i["new"]==22 for i in ops))
        self.assertTrue(any(i["field"]=="max_endurance" and i["new"]==123 for i in ops))

    def with_dlc(self):
        from gui.tabs.buffs_v319 import _DLC_TABLE_KEYS
        dlc = deepcopy(self.donor)
        dlc.update(key=991102,string_key="DLC_Cloak")
        def get_dlc(game, known):
            _DLC_TABLE_KEYS["iteminfo.dlc_01.pabgb"] = {991102}
            return bytes(native.serialize_iteminfo([dlc])), {991102}
        self.tab._config["itembuffs_read_dmm_items"] = False
        with patch("gui.tabs.buffs_v319._dlc_item_records",side_effect=get_dlc):
            self.tab._buff_extract_rust()

    def test_dlc_export_without_dmm(self):
        self.with_dlc()
        self.tab._buff_rust_lookup[991102]["max_stack_count"] = 52
        doc = self.export(self.root/"dlc.field.json")
        self.assertEqual([t["file"] for t in doc["targets"]], ["iteminfo.dlc_01.pabgb"])

    def test_import_main_dlc_and_unavailable_table(self):
        self.with_dlc()
        key = self.donor["key"]
        path = self.root/"import.field.json"
        targets = [{"file":file, "intents":[{"op":"set","key":k,"field":"max_stack_count","new":v}]}
                   for file,k,v in [("item_info.pabgb",key,51),("iteminfo.dlc_01.pabgb",991102,52),
                                    ("iteminfo.dlc_02.pabgb",key,55)]]
        path.write_text(json.dumps({"format":3,"targets":targets}))
        with patch.object(QFileDialog,"getOpenFileName",return_value=(str(path),"")), \
             patch.object(base["QMessageBox"],"information") as info:
            self.tab._buff_import_field_json()
        self.assertEqual(self.tab._buff_rust_lookup[991102]["max_stack_count"],52)
        self.assertEqual(self.tab._buff_rust_lookup[key]["max_stack_count"],51)
        message = info.call_args.args[-1]
        self.assertIn("2 field(s) applied",message)
        self.assertIn("1 intent(s) skipped",message)
        self.assertIn("dlc_02",message)

    def test_import_equal_values_survives_new_export(self):
        path = self.root/"single.field.json"
        value = self.tab._buff_rust_lookup[991101]["max_stack_count"]
        path.write_text(json.dumps({"format":3,"target":"iteminfo.pabgb","intents":[
            {"op":"set","key":991101,"field":"max_stack_count","new":value}]}))
        with patch.object(QFileDialog,"getOpenFileName",return_value=(str(path),"")):
            self.tab._buff_import_field_json()
        doc = self.export(self.root/"again.field.json")
        self.assertEqual(doc["targets"][0]["intents"][0]["key"],991101)

    def test_export_abort_on_concurrent_change(self):
        path = self.root/"prior.field.json"
        self.tab._buff_rust_lookup[991101]["max_stack_count"] = 77
        self.export(path)
        newer = b'{"externally_edited":true}'
        def concurrent(filename):
            path.write_bytes(newer)
            return "replace"
        with patch.object(QInputDialog,"getText",return_value=("Export",True)), \
             patch.object(QFileDialog,"getSaveFileName",return_value=(str(path),"")), \
             patch.object(self.tab,"_buff_ask_export_merge",side_effect=concurrent), \
             patch.object(self.tab,"_confirm_weapon_buff_risk",return_value=True):
            self.tab._buff_export_field_json_v3_inner()
        self.assertEqual(path.read_bytes(),newer)

    def test_failed_final_rename_preserves_prior_export(self):
        path = self.root/"prior.field.json"
        self.tab._buff_rust_lookup[991101]["max_stack_count"] = 77
        self.export(path)
        before = path.read_bytes()
        self.tab._buff_rust_lookup[991101]["max_stack_count"] = 88
        replace = os.replace
        def fail_final(src, dst):
            if Path(dst) == path:
                raise OSError("destination busy")
            replace(src,dst)
        with patch("os.replace",side_effect=fail_final):
            self.export(path)
        self.assertEqual(path.read_bytes(),before)
        self.assertEqual(path.with_name(path.name+".bak").read_bytes(),before)
        self.assertFalse(list(self.root.glob("*.tmp")))


    def test_reimport_warns_when_later_mod_changes_saved_value(self):
        path = self.root/"mods/owned.field.json"
        key = self.donor["key"]
        doc = {"format":3,"modinfo":{"author":"CrimsonGameMods ItemBuffs"},
               "targets":[{"file":"iteminfo.pabgb","intents":[
                   {"op":"set","field":"max_stack_count","key":key,"new":100}]}]}
        path.write_text(json.dumps(doc))
        doc["modinfo"] = {}
        doc["targets"][0]["intents"][0]["new"] = 99
        (self.root/"mods/later.json").write_text(json.dumps(doc))
        (self.root/"config.json").write_text(json.dumps({"activeMods":[path.name,"later.json"]}))
        self.tab._buff_extract_rust()
        self.assertEqual(self.tab._buff_rust_lookup[key]["max_stack_count"],99)
        with patch.object(QFileDialog,"getOpenFileName",return_value=(str(path),"")), \
             patch.object(base["QMessageBox"],"information") as info:
            self.tab._buff_import_field_json()
        self.assertIn("later.json",info.call_args.args[-1])
        self.assertEqual(self.tab._buff_rust_lookup[key]["max_stack_count"],100)


    def test_imported_object_export_does_not_duplicate_its_child_fields(self):
        path = self.root/"charge.field.json"
        value = {"a":100,"b":100,"c":100}
        path.write_text(json.dumps({"format":3,"target":"iteminfo.pabgb","intents":[
            {"op":"set","key":991101,"field":"max_charged_useable_count","new":value}]}))
        with patch.object(QFileDialog,"getOpenFileName",return_value=(str(path),"")):
            self.tab._buff_import_field_json()
        doc = self.export(self.root/"saved.field.json")
        fields = [i["field"] for t in doc["targets"] for i in t["intents"]]
        self.assertEqual(fields, ["max_charged_useable_count"])


del Base

if __name__=="__main__":
    unittest.main(verbosity=2)
