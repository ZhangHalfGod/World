"""V1.5 rectangle placement, validation and snapshot handoff."""
import itertools
import json
import math
import sys
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "V1.5"
sys.path[:0] = [str(ROOT / "03_Tools"), str(ROOT / "04_UE5")]
from layout import build, build_file, load
from bake_blueprint import read_snapshot
from build import generate


class ScatterTests(unittest.TestCase):
    def setUp(self):
        self.scene = load(CONFIG / "scatter.json")
        self.row = self.scene["arrays"][0]
        self.spec = self.row["scatter"]

    def test_density_and_reproducible_variants(self):
        before = deepcopy(self.scene)
        plan = build(self.scene)
        self.assertEqual(before, self.scene)
        self.assertEqual(plan, build_file(CONFIG / "scatter.json"))
        r = plan["areas"]["grove"]
        self.assertEqual((r["area_m2"],r["target"],r["placed"],r["fixed"]),(5000,100,100,2))
        self.assertEqual(plan["summary"]["parts"],165)
        self.assertEqual(r["attempts"],r["placed"]-r["fixed"]+r["rejected_distance"]+r["rejected_bounds"])
        self.assertEqual(r["unplaced"],[])
        points = [p["area_cm"][:2] for p in plan["placements"].values()]
        self.assertTrue(all(0<=x<=10000 and 0<=y<=5000 for x,y in points))
        self.assertGreaterEqual(min(math.dist(a,b) for a,b in itertools.combinations(points,2)),300)

    def test_seed_change_preserves_manual_pins(self):
        old = build(self.scene)
        p = old["placements"]["grove/45:0"]
        self.row["overrides"]["45:0"] = {k:p[k] for k in
            ("module","scale","position_cm","offset_cm","yaw_deg")}
        self.spec["seed"] += 1
        new = build(self.scene)
        self.assertEqual(dict(p,mode="fixed"), new["placements"]["grove/45:0"])
        self.assertNotEqual(old["placements"]["grove/1:0"], new["placements"]["grove/1:0"])
        self.assertEqual(old["placements"]["grove/99:0"],new["placements"]["grove/99:0"])

    def test_attempt_cap_and_late_fixed_priority(self):
        p = build_file(CONFIG/"scatter_limit.json")
        tight = p["areas"]["tight"]
        self.assertEqual((tight["placed"],tight["missing"],tight["attempts"]),(1,9,9*32))
        self.assertEqual(tight["rejected_distance"],9*32)
        self.assertTrue(tight["reason"])
        self.assertEqual(tight["unplaced"],[f"{i}:0" for i in range(9)])
        self.assertEqual(p["placements"]["tight/9:0"]["local_cm"],[205,50,0])
        self.assertEqual(p["areas"]["roomy"]["placed"],10)
        self.assertEqual(p["summary"]["missing"],9)

    def test_no_fixed_point_tiny_area(self):
        scene = load(CONFIG/"scatter_limit.json")
        row = scene["arrays"][1]
        del row["overrides"]
        p = build(dict(scene,arrays=[row]))
        self.assertEqual(p["summary"]["placed"],1)
        self.assertEqual(p["areas"]["tight"]["attempts"],1+9*32)

    def test_rotated_area_and_final_offsets(self):
        self.row.update(start_cm=[700,-400,90],yaw_deg=90)
        self.row["variation"]["offset_cm"] = [1100,900,100]
        self.row["overrides"]["99:0"].update(offset_cm=[-20,30,7])
        p = build(self.scene)
        self.assertGreater(p["areas"]["grove"]["rejected_bounds"],0)
        self.assertEqual(p["placements"]["grove/99:0"]["local_cm"],[-1830,6380,97])
        points = [q["local_cm"][:2] for q in p["placements"].values()]
        self.assertTrue(all(-4300<=x<=700 and -400<=y<=9600 for x,y in points))
        self.assertTrue(all(math.dist(a,b)>=300-2e-6 for a,b in itertools.combinations(points,2)))

    def test_fixed_constraints_in_xy_after_offset(self):
        self.row["overrides"]["99:0"].update(position_cm=[3500,2500,900])
        build(self.scene)  # Exactly 300 cm is valid.
        self.row["overrides"]["99:0"].update(offset_cm=[-1,0,0])
        with self.assertRaisesRegex(ValueError,"间距"):
            build(self.scene)
        self.row["overrides"]["99:0"].update(offset_cm=[0,-2600,0])
        with self.assertRaisesRegex(ValueError,"超出区域"):
            build(self.scene)

    def test_density_round_half_up_and_empty_preview(self):
        self.row.pop("overrides")
        self.spec.update(size_cm=[1000,500],density_per_m2=.29,min_distance_cm=5)
        self.assertEqual(build(self.scene)["summary"]["target"],15)
        self.spec["density_per_m2"] = .001
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/"empty.json"
            path.write_text(json.dumps(self.scene),encoding="utf8")
            folder, summary = generate(path,Path(tmp))
            self.assertEqual(summary["target"],0)
            self.assertEqual(summary["placed"],0)
            self.assertTrue((folder/"preview.html").exists())
            with self.assertRaisesRegex(ValueError,"没有可生成"):
                read_snapshot(path)

    def test_skip_mixed_patterns_and_catalog(self):
        scene = load(ROOT/"V1.1/pivots.json")
        scene["version"] = "1.5"
        scene["arrays"].append(dict(id="plot",module="row",start_cm=[0,0,0],skip=["1:0"],
                                    scatter=dict(seed=0,count=4,size_cm=[8000,8000],min_distance_cm=500)))
        scene["arrays"].append(dict(id="ring",module="row",start_cm=[0,0,0],
                                    path=dict(type="circle",radius_cm=9000,count=3)))
        p = build(scene,load(ROOT/"V1.1"/scene["catalog"]))
        self.assertEqual(p["summary"]["slots"],7)
        self.assertEqual(p["summary"]["skipped"],1)
        self.assertEqual(p["summary"]["target"],3)
        self.assertEqual(p["summary"]["missing"],0)
        self.assertNotIn("plot/1:0",p["placements"])
        self.assertEqual(p["instances"][7]["center_local_cm"][2],700)

    def test_invalid_settings(self):
        for change in [
            {"count":1}, {"density_per_m2":0}, {"seed":True}, {"seed":-1},
            {"min_distance_cm":0}, {"size_cm":[100,-1]}, {"size_cm":[1,2,3]},
            {"attempts_per_slot":129}, {"attempts_per_slot":0}, {"density_per_m2":100},
            {"bad":True}
        ]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                build(dict(self.scene,arrays=[dict(self.row,scatter=dict(self.spec,**change))]))
        for key in ("density_per_m2","min_distance_cm","size_cm","seed"):
            spec = dict(self.spec)
            del spec[key]
            with self.subTest(key=key), self.assertRaises(ValueError):
                build(dict(self.scene,arrays=[dict(self.row,scatter=spec)]))
        with self.assertRaises(ValueError):
            build(dict(self.scene,version="1.4"))
        self.row["overrides"]["0:0"] = {}
        with self.assertRaisesRegex(ValueError,"position_cm"):
            build(self.scene)

    def test_editor_snapshot_groups_and_shortfall(self):
        reports = {}
        _,groups,_ = read_snapshot(CONFIG/"scatter.json",area_reports=reports)
        self.assertEqual(sorted(map(len,groups.values())),[6,159])
        self.assertEqual(reports["grove"]["missing"],0)
        read_snapshot(CONFIG/"scatter_limit.json",area_reports=reports)
        self.assertEqual(reports["tight"]["missing"],9)

    def test_previous_path_layout(self):
        for name in ("V1.4/spline.json","V1.4/path.json","V1.3/variation.json"):
            scene = load(ROOT/name)
            old = build(scene)
            upgraded = build(dict(scene,version="1.5"))
            self.assertEqual(upgraded,dict(old,version="1.5"))
