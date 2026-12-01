from copy import deepcopy
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

SOURCE=Path(os.environ.get("CGM_SOURCE",Path(__file__).resolve().parents[2]))
sys.path.insert(0,str(SOURCE/"CrimsonGameMods"))
import dmm_parser as native
try:
    import mod_items
except ModuleNotFoundError:
    mod_items=None

class DiscoveryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.donor=json.loads((Path(__file__).parent/"fixtures/mod-item-donor.json").read_text(encoding="utf-8"))
        cls.body=bytes(native.serialize_iteminfo([cls.donor]))

    def setUp(self):
        self.assertIsNotNone(mod_items,"Automatic mod-item discovery module has not been implemented")
        self.temp=tempfile.TemporaryDirectory(prefix="cgm-mod-test-")
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        (self.root/"mods").mkdir()

    def package(self,name,ops,extra_targets=()):
        doc={"format":3,"targets":[*extra_targets,{"file":"iteminfo.pabgb","intents":ops}]}
        p=self.root/"mods"/name
        p.parent.mkdir(parents=True,exist_ok=True)
        p.write_text(json.dumps(doc),encoding="utf-8")

    def config(self,mods,order=None,folders=()):
        cfg={"modsPath":str(self.root/"mods"),"activeMods":mods,"activeBrowserMods":list(folders),
             "definitiveLoadOrder":order or []}
        (self.root/"config.json").write_text(json.dumps(cfg),encoding="utf-8")

    def clone(self,key=991101):
        return {"op":"clone_record","source_key":self.donor["key"],"new_key":key,
                "patches":[{"path":"string_key","new":"Custom_Cloned_Cloak"}]}

    def test_native_creation_and_later_mod_follow_definitive_order(self):
        self.package("first.json",[self.clone()])
        self.package("last.json",[{"op":"set","key":991101,"field":"max_stack_count","new":77}])
        self.config(["last.json","first.json"],["first.json","last.json"])
        result=mod_items.load_items(self.body,str(self.root))
        bykey={x["key"]:x for x in result.items}
        self.assertEqual(bykey[991101]["max_stack_count"],77)
        self.assertEqual(result.added_keys,{991101})
        self.assertEqual(result.sources[991101].creator,"first.json")
        self.assertEqual(result.sources[991101].mods,["first.json","last.json"])
        self.assertEqual(len(native.parse_iteminfo_from_bytes(result.body)),2)

    def test_disabled_creation_is_not_discovered(self):
        self.package("disabled.json",[self.clone()],extra_targets=[{"file":"effectinfo.pabgb","intents":[{"op":"set"}]}])
        self.config([{"fileName":"disabled.json","disabledIndices":[1]}])
        result=mod_items.load_items(self.body,str(self.root))
        self.assertFalse(result.added_keys)
        self.assertEqual(result.body,self.body)

    def test_disabled_package_does_not_leak_into_discovery(self):
        self.package("not-active.json",[self.clone()])
        self.config([])
        result=mod_items.load_items(self.body,str(self.root))
        self.assertFalse(result.added_keys)

    def test_bundle_order_and_provenance_inherit_custom_donor(self):
        self.package("parent/items.json",[self.clone()])
        second=self.clone(991102);second["source_key"]=991101
        self.package("child/items.json",[second])
        self.config(["child/items.json","parent/items.json"],["bundle:parent","bundle:child"])
        result=mod_items.load_items(self.body,str(self.root))
        self.assertEqual(result.sources[991102].mods,["parent/items.json","child/items.json"])

    def test_bad_package_does_not_partly_commit_or_remove_prior_items(self):
        self.package("good.json",[self.clone()])
        self.package("bad.json",[self.clone(991102),{"op":"definitely_unsupported"}])
        self.config(["good.json","bad.json"])
        result=mod_items.load_items(self.body,str(self.root))
        self.assertEqual(result.added_keys,{991101})
        self.assertTrue(any("bad.json" in x for x in result.notes))

    def test_record_creation_localization_names_resolve(self):
        op=self.clone()
        op["patches"] += [{"path":"item_name.index","new":9999991},{"path":"item_name.default","new":"9999991"}]
        self.package("names.json",[op],extra_targets=[
            {"file":"localizationstring_eng.paloc","intents":[{"op":"new_record","entry":"9999991","key":15,"field":"value","new":"Custom Named Cloak"}]}])
        self.config(["names.json"])
        result=mod_items.load_items(self.body,str(self.root),language="eng")
        self.assertEqual(result.names[991101],"Custom Named Cloak")

    def test_loose_folder_replacement_discovers_new_ids(self):
        out=native.apply_intents("iteminfo",self.body,None,[self.clone()])
        p=self.root/"mods/loose/files/gamedata/binarystaticinfo__/bin/iteminfo.pabgb"
        p.parent.mkdir(parents=True);p.write_bytes(bytes(out["body"]))
        self.config([],["browser:loose"],folders=["loose"])
        result=mod_items.load_items(self.body,str(self.root))
        self.assertEqual(result.added_keys,{991101})
        self.assertEqual(result.sources[991101].creator,"loose")

    def test_no_dmm_config_preserves_baseline(self):
        result=mod_items.load_items(self.body,str(self.root/"missing"))
        self.assertEqual(result.body,self.body)
        self.assertEqual(result.items,[self.donor])
        self.assertFalse(result.added_keys)

    def test_added_keys_are_compared_to_all_vanilla_including_dlc(self):
        dlc=deepcopy(self.donor);dlc.update(key=991100,string_key="DLC_Record")
        baseline=self.body+bytes(native.serialize_iteminfo([dlc]))
        self.package("change-dlc.json",[{"op":"set","key":991100,"field":"max_stack_count","new":80},self.clone()])
        self.config(["change-dlc.json"])
        result=mod_items.load_items(baseline,str(self.root))
        self.assertEqual(result.added_keys,{991101})
        self.assertEqual(result.sources[991100].creator,"")

    def test_owned_overlay_edits_are_preserved_without_losing_dmm_additions(self):
        self.assertTrue(hasattr(mod_items,"rebase_overlay"))
        self.package("first.json",[self.clone()])
        self.config(["first.json"])
        result=mod_items.load_items(self.body,str(self.root))
        edited=deepcopy(self.donor);edited["max_stack_count"]=42
        overlay=bytes(native.serialize_iteminfo([edited]))
        mod_items.rebase_overlay(result,self.body,overlay)
        actual={x["key"]:x for x in result.items}
        self.assertEqual(actual[self.donor["key"]]["max_stack_count"],42)
        self.assertEqual(result.added_keys,{991101})
        self.assertEqual(result.sources[991101].creator,"first.json")

    def test_unrelated_compiled_archive_is_not_read(self):
        from unittest.mock import patch
        archive=self.root/"mods/compiled/0001"
        archive.mkdir(parents=True)
        (archive/"0.paz").write_bytes(b"not read")
        (archive/"0.pamt").write_bytes(b"metadata")
        self.config([],["browser:compiled"],folders=["compiled"])
        with (patch.object(native,"parse_pamt_file",return_value={"directories":[{"path":"textures","files":[{"name":"some.dds"}]}]}), 
             patch.object(native,"_native_extract_file",side_effect=ValueError("must not read unrelated body")) as extract):
            result=mod_items.load_items(self.body,str(self.root))
        self.assertEqual(result.body,self.body)
        extract.assert_not_called()

    def test_overlay_buff_edit_preserves_unrelated_dmm_stat_edit(self):
        self.config([])
        changed=deepcopy(self.donor)
        changed["enchant_data_list"][1]["enchant_stat_data"]["stat_list_static"][0]["change_mb"]=98765
        result=mod_items.load_items(self.body,str(self.root))
        result.body=bytes(native.serialize_iteminfo([changed]));result.items=[changed]
        overlay=deepcopy(self.donor)
        overlay["enchant_data_list"][0]["equip_buffs"][0]["level"]=9
        mod_items.rebase_overlay(result,self.body,bytes(native.serialize_iteminfo([overlay])))
        level=result.items[0]["enchant_data_list"]
        self.assertEqual(level[0]["equip_buffs"][0]["level"],9)
        self.assertEqual(level[1]["enchant_stat_data"]["stat_list_static"][0]["change_mb"],98765)

    def test_main_replacement_retains_current_dlc_edits(self):
        dlc=deepcopy(self.donor);dlc.update(key=991100,string_key="DLC_Record")
        baseline=self.body+bytes(native.serialize_iteminfo([dlc]))
        # Existing main-target routing supported DLC keys in the combined table.
        self.package("earlier.json",[{"op":"set","key":991100,"field":"max_stack_count","new":77}])
        p=self.root/"mods/replace/files/iteminfo.pabgb"
        p.parent.mkdir(parents=True);p.write_bytes(self.body)
        self.config(["earlier.json"],["earlier.json","browser:replace"],folders=["replace"])
        result=mod_items.load_items(baseline,str(self.root),dlc_keys={991100})
        self.assertEqual(next(x for x in result.items if x["key"]==991100)["max_stack_count"],77)

    def test_explicit_dlc_target_replays_and_tracks_destination_table(self):
        import inspect
        self.assertIn("dlc_tables",inspect.signature(mod_items.load_items).parameters)
        dlc=deepcopy(self.donor);dlc.update(key=991100,string_key="DLC_Record")
        baseline=self.body+bytes(native.serialize_iteminfo([dlc]))
        creation=self.clone(991103);creation["source_key"]=991100
        self.package("dlc.json",[],extra_targets=[{"file":"iteminfo.dlc_01.pabgb","intents":[
            {"op":"set","key":991100,"field":"max_stack_count","new":77},creation]}])
        self.config(["dlc.json"])
        result=mod_items.load_items(baseline,str(self.root),dlc_keys={991100},
                                   dlc_tables={"iteminfo.dlc_01.pabgb":{991100}})
        bykey={x["key"]:x for x in result.items}
        self.assertEqual(bykey[991100]["max_stack_count"],77)
        self.assertEqual(result.added_keys,{991103})
        self.assertEqual(result.sources[991103].table,"iteminfo.dlc_01.pabgb")
        self.assertEqual(bykey[self.donor["key"]],self.donor)

    def test_overlay_merge_preserves_added_dmm_level_and_matches_buff_ids(self):
        self.config([])
        result=mod_items.load_items(self.body,str(self.root))
        changed=deepcopy(self.donor)
        extra=deepcopy(changed["enchant_data_list"][-1]);extra["level"]=11
        changed["enchant_data_list"].append(extra)
        original_buff=changed["enchant_data_list"][0]["equip_buffs"][0]["buff"]
        changed["enchant_data_list"][0]["equip_buffs"].insert(0,{"buff":999999,"level":2})
        result.items=[changed];result.body=bytes(native.serialize_iteminfo([changed]))
        overlay=deepcopy(self.donor)
        overlay["enchant_data_list"][0]["equip_buffs"][0]["level"]=9
        mod_items.rebase_overlay(result,self.body,bytes(native.serialize_iteminfo([overlay])))
        self.assertEqual(len(result.items[0]["enchant_data_list"]),12)
        buffs={x["buff"]:x["level"] for x in result.items[0]["enchant_data_list"][0]["equip_buffs"]}
        self.assertEqual(buffs[original_buff],9)
        self.assertEqual(buffs[999999],2)

if __name__=="__main__":
    unittest.main(verbosity=2)

