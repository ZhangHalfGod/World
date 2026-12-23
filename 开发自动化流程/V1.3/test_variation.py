"""Offline regression tests for repeatable per-slot module variations."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "V1.3"
sys.path[:0] = [str(ROOT / "03_Tools"), str(ROOT / "04_UE5")]
from layout import load, build, build_file
from bake_blueprint import read_snapshot


class VariationTests(unittest.TestCase):
    def setUp(self):
        self.scene = load(CONFIG / "variation.json")
        self.row = self.scene["arrays"][0]
        self.rule = self.row["variation"]

    def test_repeatable_snapshot(self):
        original = deepcopy(self.scene)
        plan = build(self.scene)
        self.assertEqual(plan, build_file(CONFIG / "variation.json"))
        self.assertEqual(original, self.scene)
        self.assertEqual(plan["summary"], dict(slots=11, skipped=1, parts=28, meshes=2))
        self.assertEqual(plan["seeds"], {"demo": 12345})
        self.assertEqual([p["module"] for p in plan["placements"].values()],
                         "whole broken broken whole foot broken whole whole whole whole whole".split())
        target, groups, _ = read_snapshot(CONFIG / "variation.json")
        self.assertEqual(target, read_snapshot(CONFIG / "variation.json")[0])
        self.assertEqual(sorted(map(len, groups.values())), [10, 18])
        self.assertEqual({p["id"]: p for group in groups.values() for p in group},
                         {p["id"]: p for p in plan["instances"]})

    def test_local_edits_and_added_rows_do_not_shuffle(self):
        old = build(self.scene)
        self.row["skip"].append("2:0")
        self.row["overrides"]["4:0"] = {"module": "broken", "scale": 2}
        self.row["counts"] = [30, 2]
        self.row["spacing_cm"][1] = 1200
        other = deepcopy(self.row)
        other["id"] = "second"
        self.scene["arrays"].insert(0, other)
        new = build(self.scene)
        self.assertNotIn("demo/2:0", new["placements"])
        self.assertEqual(new["placements"]["demo/4:0"]["mode"], "fixed")
        self.assertNotEqual(new["placements"]["demo/1:0"], new["placements"]["second/1:0"])
        lookup = {p["id"]: p for p in new["instances"]}
        for p in old["instances"]:
            if p["slot_id"] not in ("demo/2:0", "demo/4:0"):
                self.assertEqual(p, lookup[p["id"]])

    def test_seed_and_channels_are_independent(self):
        old = build(self.scene)["placements"]
        self.rule["yaw_deg"] = [90, 90]
        turn = build(self.scene)["placements"]
        self.rule["seed"] += 1
        reroll = build(self.scene)["placements"]
        for key, p in old.items():
            if p["mode"] == "fixed":
                self.assertEqual(p, reroll[key])
                self.assertEqual(p, turn[key])
            else:
                self.assertEqual(dict(p, local_yaw=90, yaw_deg=90), turn[key])
                self.assertNotEqual(turn[key]["local_cm"], reroll[key]["local_cm"])

    def test_position_intervals_and_ground_contact(self):
        plan = build(self.scene)
        for key, p in plan["placements"].items():
            if p["mode"] == "sampled":
                i = int(key.split("/")[1].split(":")[0])
                x, y, z = p["local_cm"]
                self.assertLessEqual(abs(x-390*i), 18)
                self.assertLessEqual(abs(y), 24)
                self.assertEqual(z, 0)
                self.assertTrue(.85 <= p["scale"] <= 1.15)
                self.assertTrue(p["local_yaw"] <= 12 or p["local_yaw"] >= 348)
            end = 0
            for item in plan["instances"]:
                if item["slot_id"] != key:
                    continue
                half = plan["assets"][item["asset"]]["native_cm"][2]*item["scale"][2]/2
                self.assertAlmostEqual(item["center_local_cm"][2]-half, end, delta=.000002)
                end = item["center_local_cm"][2]+half
            height = plan["module_bounds"][p["module"]]["size_cm"][2]*p["scale"]
            self.assertAlmostEqual(end, height, delta=.000002)

    def test_catalog_pivot_and_group_scale_follow_rotation(self):
        scene = load(ROOT / "V1.1/pivots.json")
        scene["version"] = "1.3"
        scene["arrays"][0].update(variation={"seed": 0, "scale": [2, 2]}, yaw_deg=90)
        plan = build(scene, load(ROOT / "V1.1" / scene["catalog"]))
        last = plan["instances"][-1]
        self.assertEqual(last["center_local_cm"], [0, 6600, 1400])
        self.assertEqual(last["local_cm"], [240, 6480, 400])
        self.assertEqual(last["scale"], [4, 4, 4])
        self.assertEqual(last["local_yaw"], 180)

    def test_fixed_slot_and_explicit_empty_override(self):
        self.row["yaw_deg"] = 90
        self.row["overrides"]["1:0"] = {"module": "foot", "offset_cm": [0, 100, 10],
                                         "scale": 1.5, "yaw_deg": -30}
        self.row["overrides"]["2:0"] = {}
        slots = build(self.scene)["placements"]
        self.assertEqual(slots["demo/1:0"], dict(module="foot", mode="fixed", scale=1.5,
                                                 offset_cm=[0, 100, 10], yaw_deg=-30,
                                                 local_cm=[-100, 390, 10], local_yaw=60))
        self.assertEqual(slots["demo/2:0"], dict(module="whole", mode="fixed", scale=1,
                                                 offset_cm=[0, 0, 0], yaw_deg=0,
                                                 local_cm=[0, 780, 0], local_yaw=90))

    def test_freeze_generated_slot_under_rotated_array(self):
        self.row.update(yaw_deg=37, start_cm=[120, -340, 20])
        plan = build(self.scene)
        chosen = plan["placements"]["demo/3:0"]
        self.row["overrides"]["3:0"] = {
            k: chosen[k] for k in ("module", "scale", "yaw_deg", "offset_cm")
        }
        self.rule["seed"] += 1
        new = build(self.scene)
        self.assertEqual(new["placements"]["demo/3:0"], dict(chosen, mode="fixed"))
        for p in plan["instances"]:
            if p["slot_id"] == "demo/3:0":
                self.assertIn(p, new["instances"])

    def test_v12_migration_without_variation(self):
        for file in ("stack.json", "alignment.json"):
            old = build_file(ROOT / "V1.2" / file)
            scene = load(ROOT / "V1.2" / file)
            scene["version"] = "1.3"
            new = build(scene, load(ROOT / "V1.2" / scene["catalog"]) if "catalog" in scene else None)
            self.assertEqual(old["summary"], new["summary"])
            self.assertEqual(old["module_bounds"], new["module_bounds"])
            for part in new["instances"]:
                self.assertEqual(new["placements"][part.pop("slot_id")]["mode"], "default")
            self.assertEqual(old["instances"], new["instances"])

    def test_budget_counts_selected_modules_before_skip(self):
        self.row.update(counts=[3, 1], overrides={}, skip=["1:0"])
        self.rule["choices"] = [{"module": "foot", "weight": .5}]
        with patch("layout.MAX_PARTS", 3):
            self.assertEqual(build(self.scene)["summary"]["parts"], 2)
            self.row["overrides"]["2:0"] = {"module": "broken"}
            with self.assertRaisesRegex(ValueError, "预算"):
                build(self.scene)

    def test_reject_invalid_rules_and_overrides(self):
        for bad in [
            {}, {"seed": True}, {"seed": -1}, {"seed": 2**32},
            {"seed": 1, "choices": []}, {"seed": 1, "scale": [0, 2]},
            {"seed": 1, "yaw_deg": [5, -5]}, {"seed": 1, "offset_cm": [-1, 0, 0]},
            {"seed": 1, "choices": [{"module": "whole", "weight": 0}]},
            {"seed": 1, "choices": [{"module": "unknown", "weight": 1}]},
            {"seed": 1, "choices": [{"module": "whole", "weight": 1}]*2},
        ]:
            self.row["variation"] = bad
            with self.subTest(rule=bad), self.assertRaises(ValueError):
                build(self.scene)
        self.row["variation"] = self.rule
        for bad in [{"module": "missing"}, {"scale": -1}, {"scale": False}]:
            self.row["overrides"]["1:0"] = bad
            with self.subTest(edit=bad), self.assertRaises(ValueError):
                build(self.scene)
        self.scene["version"] = "1.2"
        with self.assertRaisesRegex(ValueError, "variation"):
            build(self.scene)
