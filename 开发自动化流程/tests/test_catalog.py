"""Offline coverage for V1.1, including a fake editor boundary."""
import json
import math
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/"03_Tools"),str(ROOT/"04_UE5")]
from layout import build, build_file, load, validate_catalog
from build import generate
from catalog import example
from bake_blueprint import read_snapshot,check_bounds
from scan_assets import collect,export


class FitTests(unittest.TestCase):
    def setUp(self):
        self.config=ROOT/"02_Config"/"pivots.json"
        self.scene=load(self.config)
        self.cat=load(self.config.parent/self.scene["catalog"])

    def test_four_pivots(self):
        plan=build_file(self.config)
        self.assertEqual(plan["catalog_source"],"mock")
        for i,part in enumerate(plan["instances"]):
            self.assertEqual(part["scale"],[[2]*3,[1]*3,[.5]*3,[2]*3][i])
            self.assertEqual(part["center_local_cm"],[1100*i,0,700])
            self.assertEqual(part["local_cm"][2],[700,0,1400,200][i])
            self.assertEqual(plan["assets"][part["asset"]]["size_cm"],[400,400,1400])
        self.assertEqual(plan["instances"][-1]["local_cm"],[3240,-120,200])

    def test_world_anchor_after_rotations(self):
        self.scene["frame"]={"origin_cm":[310,20,200000],"yaw_deg":90}
        self.scene["arrays"][0].update(start_cm=[100,200,80],yaw_deg=90,
                                       overrides={"0:0":{"yaw_deg":-90,"offset_cm":[10,40,5]}})
        part=build(self.scene,self.cat)["instances"][-1]
        self.assertEqual(part["target_local_cm"],[3360,210,85])
        self.assertEqual(part["world_yaw"],180)
        self.assertEqual(part["world_cm"],[220,3320,200285])

    def test_arbitrary_angles(self):
        for deg in [13,45,68,91,175,204,278,359]:
            self.scene["modules"]["row"][-1]["yaw_deg"]=deg
            part=build(self.scene,self.cat)["instances"][-1]
            x,y,z=part["local_cm"]
            c,s=math.cos(math.radians(deg)),math.sin(math.radians(deg))
            self.assertAlmostEqual(x+120*c+60*s,3300,places=5)
            self.assertAlmostEqual(y+120*s-60*c,0,places=5)
            self.assertEqual(z-200,0)

    def test_native_source_and_stretch(self):
        asset=self.scene["assets"]["Center"]
        asset.pop("target_height_cm")
        asset["pivot"]="source"
        self.assertEqual(build(self.scene,self.cat)["instances"][0]["local_cm"],[0,0,0])
        asset.update(scale_mode="stretch",size_cm=[100,400,1050],pivot="top_center")
        part=build(self.scene,self.cat)["instances"][0]
        self.assertEqual(part["scale"],[.5,2,1.5])
        self.assertEqual(part["local_cm"],[0,0,-525])
        asset.update(pivot="center")
        self.assertEqual(build(self.scene,self.cat)["instances"][0]["center_local_cm"],[0,0,0])

    def test_invalid_inputs(self):
        for patch in (dict(asset_id="nope"),dict(pivot="bad"),dict(scale_mode="bad"),
                      dict(target_height_cm=0),dict(target_height_cm=True),
                      dict(target_height_cm=float("nan")),dict(size_cm=[1]*3),
                      dict(scale_mode="stretch")):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                scene=load(self.config)
                scene["assets"]["Center"].update(patch)
                build(scene,self.cat)
        self.cat["unit"]="m"
        with self.assertRaises(ValueError):build(self.scene,self.cat)
        self.cat["unit"]="cm"
        for extreme in ([-101,0,10],[0,0,-350],[0,0,float("inf")]):
            self.cat["assets"]["center_7m"]["bounds"]["max"]=extreme
            with self.assertRaises(ValueError):build(self.scene,self.cat)

    def test_mock_never_baked(self):
        with self.assertRaisesRegex(ValueError,"模拟"):read_snapshot(self.config)

    def test_missing_catalog_protects_output(self):
        with TemporaryDirectory() as d:
            folder,_=generate(self.config,Path(d))
            old=(folder/"layout.json").read_bytes()
            cfg=Path(d)/"missing.json"
            cfg.write_text(json.dumps(self.scene))
            with self.assertRaises(FileNotFoundError):generate(cfg,Path(d))
            self.assertEqual(old,(folder/"layout.json").read_bytes())


class Mesh:
    def get_path_name(self):
        return "/Game/道具/件.件"

    def get_name(self):
        return "件"

    def get_bounding_box(self):
        return NS(min=NS(x=-50,y=-25,z=0),max=NS(x=50,y=25,z=100))

    def get_num_lods(self):
        return 2


class ScanTests(unittest.TestCase):
    def setUp(self):
        row=NS(asset_class_path=NS(asset_name="StaticMesh"),get_asset=Mesh)
        ignored=NS(asset_class_path=NS(asset_name="Material"))
        self.registry=NS(is_loading_assets=lambda:False,
                         get_assets_by_path=lambda *a,**kw:[ignored,row])
        self.ue=NS(StaticMesh=Mesh,AssetRegistryHelpers=NS(get_asset_registry=lambda:self.registry),
                   SystemLibrary=NS(get_engine_version=lambda:"test"))

    def test_end_to_end_adapter(self):
        cat=collect(self.ue,"/Game/道具",1)
        key=Mesh().get_path_name()
        row=validate_catalog(cat)[key]
        self.assertEqual(row["meta"]["lod_count"],2)
        self.assertIsNone(row["meta"]["material_slots"])
        with TemporaryDirectory() as d:
            output=export(cat,Path(d)/"catalogs"/"test.json")
            cfg=Path(d)/"trial.json"
            example(output,key,cfg,500)
            folder,_=generate(cfg,Path(d))
            self.assertEqual(load(folder/"layout.json")["instances"][0]["local_cm"],[0,0,0])
            bounds={}
            _,groups,_=read_snapshot(cfg,bounds)
            self.assertEqual(groups[key][0]["scale"],[5]*3)
            check_bounds(Mesh(),bounds[key])
            bounds[key]["max"][2]+=10
            with self.assertRaisesRegex(ValueError,"重新扫描"):check_bounds(Mesh(),bounds[key])
            with self.assertRaises(FileExistsError):example(output,key,cfg,500)

    def test_scan_guards(self):
        for directory in ["/Game","/Game/","/Engine/Props","/Game/../Props"]:
            with self.assertRaises(ValueError):collect(self.ue,directory,3)
        self.registry.is_loading_assets=lambda:True
        with self.assertRaises(RuntimeError):collect(self.ue,"/Game/Props",5)
        self.registry.is_loading_assets=lambda:False
        self.registry.get_assets_by_path=lambda *a,**k:[NS(asset_class_path=NS(asset_name="StaticMesh"))]*5
        with self.assertRaises(ValueError):collect(self.ue,"/Game/Props",3)

    def test_safe_replace(self):
        cat=collect(self.ue,"/Game/道具",1)
        with TemporaryDirectory() as d:
            path=export(cat,Path(d)/"scan.json")
            with self.assertRaises(FileExistsError):export(cat,path)
            export(cat,path,True)
            with self.assertRaises(ValueError):export(dict(cat,directory="/Game/Other"),path,True)
            self.assertEqual(load(path),cat)


if __name__=="__main__":
    unittest.main()
