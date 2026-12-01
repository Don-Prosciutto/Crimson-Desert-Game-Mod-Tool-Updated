from copy import deepcopy
import json,os,sys,unittest
from pathlib import Path
SOURCE=Path(os.environ.get("CGM_SOURCE",Path(__file__).resolve().parents[2]))
sys.path.insert(0,str(SOURCE/"CrimsonGameMods"))
import dmm_parser as native
try:
    import itembuff_edits as edits
except ModuleNotFoundError:
    edits=None

class AuthoringTest(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(edits,"The ItemBuffs authoring layer is not implemented")
        self.item=json.loads((Path(__file__).parent/"fixtures/mod-item-donor.json").read_text())
        self.custom=deepcopy(self.item);self.custom.update(key=991101,string_key="Custom_Cloak")
        self.items=[self.item,self.custom]

    def test_v1_config_keeps_custom_item_and_tracks_explicit_equal_values(self):
        value=deepcopy(self.custom["enchant_data_list"][0]["enchant_stat_data"]["stat_list_static"])
        changes={"991101":{"string_key":"Custom_Cloak","enchant_levels":{"0":{"enchant_stat_data":{"stat_list_static":value}}}}}
        result=edits.apply_config(self.items,changes)
        self.assertEqual({x["key"] for x in result.items},{self.item["key"],991101})
        self.assertEqual(len(result.intents),1)
        self.assertEqual(result.intents[0]["key"],991101)
        self.assertEqual(result.intents[0]["new"],value)

    def test_v2_roundtrip_preserves_new_enchant_levels_and_explicit_clear(self):
        current=deepcopy(self.items)
        extra=deepcopy(current[1]["enchant_data_list"][-1]);extra["level"]=11
        current[1]["enchant_data_list"].append(extra)
        current[1]["equip_passive_skill_list"]=[]
        intents=[{"key":991101,"entry":"Custom_Cloak","op":"set","field":"enchant_data_list","new":current[1]["enchant_data_list"]},
                 {"key":991101,"entry":"Custom_Cloak","op":"set","field":"equip_passive_skill_list","new":[]}]
        config=edits.config_items(current,intents)
        restored=edits.apply_config(self.items,config)
        self.assertEqual(len(restored.items[1]["enchant_data_list"]),12)
        self.assertEqual(restored.items[1]["equip_passive_skill_list"],[])
        self.assertEqual(len(restored.intents),2)

    def test_same_filename_export_preserves_prior_stats_and_removes_self_source(self):
        name="My_ItemBuffs_Mod_armored.field.json"
        old={"format":3,"modinfo":{"version":"1.0","cgm_source_mods":[name,"External.json"]},
             "targets":[{"file":"iteminfo.pabgb","intents":[
                {"key":991101,"entry":"Custom_Cloak","op":"set","field":"max_endurance","new":123}]}]}
        self.custom["max_endurance"]=123;self.custom["max_stack_count"]=22
        new={"format":3,"modinfo":{"version":"1.0","cgm_source_mods":[name]},
             "targets":[{"file":"iteminfo.pabgb","intents":[
                {"key":991101,"entry":"Custom_Cloak","op":"set","field":"max_stack_count","new":22}]}]}
        merged=edits.compose_export(old,new,name,self.items)
        ops=merged["targets"][0]["intents"]
        self.assertEqual({x["field"] for x in ops},{"max_endurance","max_stack_count"})
        self.assertNotIn(name,merged["modinfo"]["cgm_source_mods"])
        self.assertEqual(merged["modinfo"]["version"],"1.0.1")

    def test_prior_set_values_are_preserved_until_explicitly_edited(self):
        old={"modinfo":{},"targets":[{"file":"iteminfo.pabgb","intents":[
            {"key":991101,"entry":"Custom_Cloak","op":"set","field":"max_stack_count","new":5}]}]}
        self.custom["max_stack_count"]=33
        doc=edits.compose_export(old,{"modinfo":{},"targets":[]},"Same.field.json",self.items)
        self.assertEqual(doc["targets"][0]["intents"][0]["new"],5)

    def test_composition_keeps_creation_and_places_new_child_edit_last(self):
        old={"modinfo":{},"targets":[{"file":"iteminfo.pabgb","intents":[
            {"op":"clone_record","source_key":self.item["key"],"new_key":991101},
            {"op":"set","key":991101,"field":"enchant_data_list","new":deepcopy(self.custom["enchant_data_list"])}]}]}
        self.custom["enchant_data_list"][0]["equip_buffs"][0]["level"]=9
        new={"modinfo":{},"targets":[{"file":"iteminfo.pabgb","intents":[
            {"op":"set","key":991101,"field":"enchant_data_list[0].equip_buffs[0].level","new":9}]}]}
        doc=edits.compose_export(old,new,"Same.field.json",self.items)
        out=native.apply_intents("iteminfo",bytes(native.serialize_iteminfo([self.item])),None,doc["targets"][0]["intents"])
        target=next(x for x in native.parse_iteminfo_from_bytes(bytes(out["body"])) if x["key"]==991101)
        self.assertEqual(target["enchant_data_list"][0]["equip_buffs"][0]["level"],9)

    def test_invalid_config_does_not_mutate_input_items(self):
        before=deepcopy(self.items)
        with self.assertRaises(ValueError):
            edits.apply_config(self.items,{"991101":{"field_overrides":{"max_endurance":1<<100}}})
        self.assertEqual(self.items,before)

    def test_ordered_parent_and_child_config_overrides_validate_final_state(self):
        value=deepcopy(self.custom["enchant_data_list"])
        config={"991101":{"field_overrides":{
            "enchant_data_list":value,
            "enchant_data_list[0].equip_buffs[0].level":9}}}
        result=edits.apply_config(self.items,config)
        self.assertEqual(result.items[1]["enchant_data_list"][0]["equip_buffs"][0]["level"],9)

    def test_saved_export_edits_are_reapplied_before_loading_next_config(self):
        self.assertTrue(hasattr(edits,"reapply_exports"))
        doc={"targets":[{"file":"iteminfo.pabgb","intents":[
            {"op":"set","key":991101,"field":"max_stack_count","new":22}]}]}
        saved=edits.reapply_exports(self.items,[doc])
        result=edits.apply_config(saved.items,{"991101":{"max_stack_count":33}})
        self.assertEqual(saved.items[1]["max_stack_count"],22)
        self.assertEqual(result.items[1]["max_stack_count"],33)

if __name__=="__main__":
    unittest.main(verbosity=2)
