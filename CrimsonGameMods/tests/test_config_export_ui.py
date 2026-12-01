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

del Base

if __name__=="__main__":
    unittest.main(verbosity=2)
