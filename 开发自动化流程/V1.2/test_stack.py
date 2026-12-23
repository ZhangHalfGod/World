"""Offline V1.2 geometry, migration, validation and editor handoff."""
import sys
import unittest
from copy import deepcopy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "V1.2"
sys.path[:0] = [str(ROOT / "03_Tools"), str(ROOT / "04_UE5")]
from layout import build, build_file, load, MAX_DEPTH
from bake_blueprint import read_snapshot


class StackTests(unittest.TestCase):
    def setUp(self):
        self.scene = load(CONFIG / "stack.json")
        self.modules = self.scene["modules"]
        self.array = self.scene["arrays"][0]

    def test_nested_reuse_and_resize(self):
        before = deepcopy(self.scene)
        plan = build(self.scene)
        self.assertEqual(self.scene, before)
        self.assertEqual(plan, build(self.scene))
        self.assertEqual(plan["summary"], dict(slots=2, skipped=0, parts=16, meshes=2))
        boxes = plan["module_bounds"]
        self.assertEqual(boxes["post"]["size_cm"], [180, 180, 645])
        self.assertEqual(boxes["pair"]["size_cm"], [900, 180, 645])
        self.assertEqual(boxes["frame"]["min"], [-500, -130, 0])
        self.assertEqual(boxes["frame"]["max"], [500, 130, 730])
        items = {p["id"]: p for p in plan["instances"]}
        self.assertEqual(len(items), 16)
        p = items["demo/1:0/columns/right/body"]
        self.assertEqual(p["center_local_cm"], [1660, 0, 322.5])
        self.assertEqual(p["module_chain"], ["frame", "pair", "post"])
        self.scene["assets"]["shaft"]["size_cm"][2] += 200
        after = build(self.scene)
        self.assertEqual(after["module_bounds"]["frame"]["max"][2], 930)
        for p in after["instances"]:
            old = items[p["id"]]["center_local_cm"]
            x, y, z = p["center_local_cm"]
            self.assertEqual([x, y], old[:2])
            self.assertEqual(z-old[2], {"base": 0, "shaft": 100}.get(p["asset"], 200))

    def test_alignment_gap_and_off_axis_pivot(self):
        plan = build_file(CONFIG / "alignment.json")
        for i, x in enumerate([-700, 0, 700]):
            wide, mid, tip = plan["instances"][i*3:i*3+3]
            self.assertEqual(wide["center_local_cm"], [x, 0, 65])
            self.assertEqual(mid["center_local_cm"], [x+(i-1)*90, 0, 220])
            self.assertEqual(tip["center_local_cm"], [x+(i-1)*170, 0, 400])
            self.assertNotEqual(mid["local_cm"], mid["center_local_cm"])
            self.assertEqual(wide["local_cm"][2], 130)

    def test_y_stack_rotates_child_before_aligning_top_and_edge(self):
        self.scene["modules"] = {
            "frame": {"layout": "stack", "axis": "Y", "gap_cm": 15,
                      "align": {"X": "max", "Z": "max"},
                      "parts": [{"module": "bar", "yaw_deg": 90}, {"asset": "base"}]},
            "bar": [{"asset": "beam", "offset_cm": [300, -200, 85]}],
        }
        plan = build(self.scene)
        self.assertEqual(plan["module_bounds"]["frame"]["size_cm"], [200, 1095, 55])
        bar, base = plan["instances"][:2]
        self.assertEqual(bar["center_local_cm"], [0, -97.5, 27.5])
        self.assertEqual(base["center_local_cm"], [10, 457.5, 32.5])

    def test_rotated_bounds_and_inverse_rotation(self):
        self.scene["modules"] = {
            "frame": {"layout": "stack", "parts": [{"module": "tilted", "yaw_deg": -45}]},
            "tilted": {"layout": "stack", "parts": [{"asset": "beam", "yaw_deg": 45}]},
        }
        boxes = build(self.scene)["module_bounds"]
        self.assertAlmostEqual(boxes["tilted"]["size_cm"][0], 1100/2**.5, places=5)
        self.assertEqual(boxes["frame"]["size_cm"], [900, 200, 55])

    def test_manual_origin_and_parent_transforms(self):
        self.modules["post"]["origin"] = "top_center"
        self.modules["frame"] = [{"module": "post", "offset_cm": [10, 20, 645], "yaw_deg": 45}]
        self.array.update(yaw_deg=90, skip=["1:0"], overrides={"0:0": {"offset_cm": [2, 3, 4]}})
        self.scene["frame"] = {"origin_cm": [50, 60, 70], "yaw_deg": 90}
        plan = build(self.scene)
        foot = plan["instances"][0]
        self.assertEqual(foot["local_cm"], [-23, 12, 26.5])
        self.assertEqual(foot["world_cm"], [38, 37, 96.5])
        self.assertEqual(foot["world_yaw"], 225)
        self.assertEqual(plan["summary"]["skipped"], 1)

    def test_origin_choices_and_horizontal_floor_default(self):
        self.modules["pair"].update(parts=[{"asset": "base"}, {"asset": "shaft"}], gap_cm=0)
        del self.modules["pair"]["align"]
        self.array["module"] = "pair"
        for origin, lo in {"source": [0, -90, 0], "bottom_center": [-150, -90, 0],
                           "min": [0, 0, 0], "max": [-300, -180, -555],
                           "center": [-150, -90, -277.5], "top_center": [-150, -90, -555]}.items():
            with self.subTest(origin=origin):
                self.modules["pair"]["origin"] = origin
                plan = build(self.scene)
                self.assertEqual(plan["module_bounds"]["pair"]["min"], lo)
                a, b = plan["instances"][:2]
                self.assertEqual(a["local_cm"][2]-22.5, b["local_cm"][2]-277.5)

    def test_manual_migration_preserves_transforms(self):
        for filename in ("V1.0/array.json", "V1.0/grid.json", "V1.1/pivots.json"):
            scene = load(ROOT / filename)
            old = build_file(ROOT / filename)
            scene["version"] = "1.2"
            new = build(scene, load((ROOT / filename).parent / scene["catalog"]) if "catalog" in scene else None)
            self.assertEqual(old["summary"], new["summary"])
            for a, b in zip(old["instances"], new["instances"]):
                for key in a:
                    self.assertEqual(a[key], b[key], (filename, key))

    def test_snapshot_grouping_and_mock_guard(self):
        bounds = {}
        _, groups, _ = read_snapshot(CONFIG / "stack.json", bounds)
        self.assertEqual(sorted(map(len, groups.values())), [4, 12])
        self.assertEqual(len(bounds), 2)
        with self.assertRaisesRegex(ValueError, "模拟目录"):
            read_snapshot(CONFIG / "alignment.json")

    def test_invalid_references_and_stack_options(self):
        for change, message in [
            ({"axis": "z"}, "axis"), ({"align": {"Z": "min"}}, "align"),
            ({"align": "left"}, "align"), ({"gap_cm": -1}, "gap_cm"),
            ({"origin": "outside"}, "原点"), ({"parts": []}, "至少"),
            ({"parts": [{"module": "missing"}]}, "未知模块"),
            ({"parts": [{"module": "frame"}]}, "循环引用"),
            ({"parts": [{"asset": "cap", "module": "post"}]}, "单个"),
            ({"parts": [{"asset": "base", "offset_cm": [0, 0, 0]}]}, "offset_cm"),
            ({"parts": [{"id": "a", "asset": "base"}]*2}, "重复"),
        ]:
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, message):
                copy = deepcopy(self.scene)
                copy["modules"]["post"].update(change)
                build(copy)
        self.scene["assets"]["base"]["native_cm"] = [50]*3
        with self.assertRaisesRegex(ValueError, "native_cm"):
            build(self.scene)

    def test_depth_and_expansion_budget(self):
        self.scene["modules"] = {"m0": [{"asset": "base"}]}
        for i in range(1, MAX_DEPTH+1):
            self.scene["modules"][f"m{i}"] = [{"module": f"m{i-1}"}]
        with self.assertRaisesRegex(ValueError, "嵌套"):
            build(self.scene)
        self.scene["modules"] = {"m0": [{"asset": "base"}]}
        for i in range(1, 5):
            self.scene["modules"][f"m{i}"] = [{"module": f"m{i-1}"}]*11
        with self.assertRaisesRegex(ValueError, "10000"):
            build(self.scene)
