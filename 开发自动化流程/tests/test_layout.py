from pathlib import Path
from tempfile import TemporaryDirectory
from copy import deepcopy
import unittest
import json
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"03_Tools"),str(ROOT/"04_UE5")]
from layout import build
from build import generate, load, unique
from bake_blueprint import read_snapshot


class Tests(unittest.TestCase):
    def setUp(self):
        self.path=ROOT/"02_Config"/"array.json"
        self.s=load(self.path)
        self.a=self.s["arrays"][0]

    def test_repeat(self):
        for n in (1,3,30,30,3):
            self.a["counts"][0]=n
            snapshot=deepcopy(self.s)
            result=build(self.s)
            self.assertEqual(snapshot,self.s)
            self.assertEqual(len(result["instances"]),6*n)
            self.assertEqual(result["summary"]["slots"],2*n)
            self.assertEqual(result["instances"][-1]["local_cm"],[(n-1)*800,600,622.5])
            self.assertEqual(result,build(self.s))

    def test_frames(self):
        self.s["frame"]={"origin_cm":[100,200,5000],"yaw_deg":90}
        self.a["yaw_deg"]=90
        self.a["overrides"]={"1:0":{"offset_cm":[50,10,5],"yaw_deg":20}}
        part=build(self.s)["instances"][6]
        self.assertEqual(part["id"],"main/1:0/0")
        self.assertEqual(part["local_cm"],[-10,250,27.5])
        self.assertEqual(part["world_cm"],[-150,190,5027.5])
        self.assertEqual(part["world_yaw"],200)

    def test_grid(self):
        grid=build(load(ROOT/"02_Config"/"grid.json"))
        self.assertEqual(grid["summary"],dict(slots=51,skipped=3,parts=51,meshes=2))
        by_id={p["id"]:p for p in grid["instances"]}
        self.assertNotIn("floor/3:2/0",by_id)
        self.assertEqual(by_id["edge/4:0/0"]["local_cm"],[2100,1140,120])
        self.assertEqual(by_id["edge/4:0/0"]["local_yaw"],105)

    def test_reject(self):
        for key,v in [("counts",[0,2]),("counts",[9999,2]),("counts",[True,2]),
                      ("counts",[1.1,2]),("spacing_cm",[0,2]),("spacing_cm",[float("nan"),0]),
                      ("skip",["30:0"]),("skip",["0:0","0:0"]),("module","missing"),
                      ("mispelt",5),("start_cm",[0,0])]:
            with self.subTest(key=key,v=v), self.assertRaises(ValueError):
                a=deepcopy(self.s)
                a["arrays"][0][key]=v
                build(a)
        self.a["skip"]=["1:1"]
        self.a["overrides"]={"1:1":{}}
        with self.assertRaises(ValueError):build(self.s)
        with self.assertRaises(ValueError):json.loads('{"a":1,"a":2}',object_pairs_hook=unique)

    def test_export(self):
        with TemporaryDirectory() as d:
            folder,_=generate(self.path,Path(d))
            before=(folder/"layout.json").read_bytes()
            self.assertIn(before.decode().strip(),(folder/"preview.html").read_text(encoding="utf8"))
            generate(self.path,Path(d))
            self.assertEqual(before,(folder/"layout.json").read_bytes())
            invalid=Path(d)/"bad.json"
            self.a["counts"]=[0,0]
            invalid.write_text(json.dumps(self.s))
            with self.assertRaises(ValueError):generate(invalid,Path(d))
            self.assertEqual(before,(folder/"layout.json").read_bytes())

    def test_adapter_data(self):
        target,groups,_=read_snapshot(self.path)
        self.assertTrue(target.startswith("/Game/ArrayDemo/Blueprints/BP_TwinArray_"))
        self.assertEqual(sorted(map(len,groups.values())),[60,120])
        self.assertEqual(read_snapshot(self.path)[0],target)


if __name__=="__main__":
    unittest.main()
