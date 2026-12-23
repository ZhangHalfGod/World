"""V1.4 distance sampling, slot integration and editor snapshot tests."""
import math
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "V1.4"
sys.path[:0] = [str(ROOT / "03_Tools"), str(ROOT / "04_UE5")]
from layout import build, build_file, load, path_stations, point_path
from bake_blueprint import read_snapshot


def spline_errors(spec):
    # Project each generated center onto a much finer reference curve, then
    # compare traveled distances, not straight chords between adjacent stations.
    stations, _, _, _, report = path_stations(spec, "test", [0,0,0], 0, 10000)
    length, reference, _ = point_path(spec["points_cm"], False, True, "ref", 4096)
    distances = []
    for point, _, distance in stations:
        lo, hi = max(0, distance-5), min(length, distance+5)
        for _ in range(48):
            a, b = (2*lo+hi)/3, (lo+2*hi)/3
            if math.dist(reference(a)[0], point) < math.dist(reference(b)[0], point):
                hi = b
            else:
                lo = a
        distances.append((lo+hi)/2)
    errors = [abs(b-a-report["step_cm"]) for a,b in zip(distances, distances[1:])]
    return abs(length-report["length_cm"]), max(errors)


class PathTests(unittest.TestCase):
    def setUp(self):
        self.scene = load(CONFIG / "path.json")
        self.row = self.scene["arrays"][0]
        self.spec = self.row["path"]

    def test_corner_and_endpoints(self):
        plan = build(self.scene)
        p = [p for key,p in plan["placements"].items() if key.startswith("corner/")]
        self.assertEqual([x["local_cm"] for x in p],
                         [[0,0,0],[500,0,0],[1000,0,0],[1000,500,0],[1000,1000,0]])
        self.assertEqual([x["local_yaw"] for x in p], [0,0,45,90,90])
        self.assertEqual(plan["summary"]["parts"], 21)

    def test_ring_no_seam_duplicate_and_negative_arc(self):
        plan = build(self.scene)
        ring = [p for key,p in plan["placements"].items() if key.startswith("ring/")]
        self.assertEqual(len(set(tuple(p["local_cm"]) for p in ring)),12)
        for i, p in enumerate(ring):
            self.assertAlmostEqual(math.dist([3050,1050,0], p["local_cm"]),1000,places=5)
            self.assertAlmostEqual(p["local_yaw"],(90+i*30)%360,places=6)
        self.assertEqual(plan["placements"]["bend/0:0"]["local_yaw"],270)
        self.assertEqual(plan["placements"]["bend/3:0"]["local_cm"],[0,1100,0])
        self.assertEqual(plan["placements"]["bend/3:0"]["local_yaw"],180)

    def test_trim_spacing_and_single(self):
        self.spec.update(trim_cm=[100,200],spacing_cm=400)
        p = build(self.scene)["placements"]
        self.assertEqual(p["corner/4:0"]["local_cm"], [1000,700,0])
        self.assertNotIn("corner/5:0", p)
        del self.spec["spacing_cm"]
        self.spec["count"] = 1
        self.assertEqual(build(self.scene)["placements"]["corner/0:0"]["distance_cm"],100)
        self.spec["count"] = 3
        p = build(self.scene)["placements"]
        self.assertEqual(p["corner/2:0"]["local_cm"], [1000,800,0])

    def test_closed_paths_and_remainder(self):
        self.spec.update(closed=True, points_cm=[[0,0,0],[1000,0,0],[1000,1000,0],
                                                 [0,1000,0],[0,0,0]], spacing_cm=600)
        plan = build(self.scene)
        self.assertEqual(plan["paths"]["corner"]["count"],6)
        self.assertAlmostEqual(plan["paths"]["corner"]["step_cm"],4000/6)
        self.assertAlmostEqual(plan["placements"]["corner/0:0"]["local_yaw"],315)
        self.spec.update(type="spline")
        p = build(self.scene)["paths"]["corner"]
        self.assertEqual(p["guide_cm"][0],p["guide_cm"][-1])
        self.assertGreater(p["length_cm"],4000)

    def test_elevation_and_lanes(self):
        self.spec.update(points_cm=[[0,0,0],[0,300,400]], spacing_cm=250,
                         lanes_cm=[-100,100], orient="fixed", yaw_offset_deg=10)
        self.row.update(yaw_deg=90,start_cm=[10,20,30],skip=["0:1"],
                        overrides={"1:0":{"offset_cm":[20,5,3],"yaw_deg":15}})
        self.scene["frame"].update(yaw_deg=90,origin_cm=[0,0,100])
        plan = build(self.scene)
        self.assertNotIn("corner/0:1",plan["placements"])
        p = plan["placements"]["corner/1:0"]
        self.assertEqual(p["local_cm"],[-160,115,233])
        self.assertEqual(p["local_yaw"],115)
        self.assertEqual(p["tangent_deg"],180)
        self.assertEqual(plan["instances"][1]["world_cm"],[-115,-160,378])
        self.assertEqual(plan["instances"][1]["world_yaw"],205)

    def test_nonuniform_spline_error(self):
        spec = load(CONFIG/"spline.json")["arrays"][0]["path"]
        length_error, spacing_error = spline_errors(spec)
        self.assertLess(length_error, .1)
        self.assertLess(spacing_error, .1)

    def test_spline_seed_and_override(self):
        scene = load(CONFIG/"spline.json")
        row = scene["arrays"][0]
        first = build(scene)
        self.assertEqual(first["summary"],dict(slots=31,skipped=1,parts=83,meshes=2))
        row["variation"]["seed"] += 1
        second = build(scene)
        for slot in ("trail/0:0","trail/0:1"):
            self.assertEqual(first["placements"][slot],second["placements"][slot])
        a, b = [first["placements"]["trail/0:"+j]["local_cm"] for j in "01"]
        self.assertAlmostEqual(math.dist(a,b),760,places=5)
        self.assertGreater(first["placements"]["trail/15:0"]["local_cm"][2],a[2])
        self.assertEqual(first["paths"],second["paths"])

    def test_snapshot_and_grid_mixed(self):
        _, groups, _ = read_snapshot(CONFIG/"spline.json")
        self.assertEqual(sorted(map(len,groups.values())),[26,57])
        self.scene["arrays"].append(dict(id="grid",module="marker",counts=[1,2],
                                         start_cm=[0,0,0],spacing_cm=[0,300]))
        mixed = build(self.scene)
        self.assertEqual(mixed["placements"]["grid/0:1"]["local_cm"],[0,300,0])
        self.assertNotIn("grid",mixed["paths"])

    def test_previous_layout_unchanged(self):
        scene = load(ROOT/"V1.3/variation.json")
        scene["version"] = "1.4"
        new = build(scene)
        new["version"] = "1.3"
        self.assertEqual(new,build_file(ROOT/"V1.3/variation.json"))
        self.scene["version"] = "1.3"
        with self.assertRaises(ValueError):
            build(self.scene)

    def test_invalid_paths(self):
        for change in [
            {"type":"other"}, {"spacing_cm":0}, {"count":5}, {"closed":1},
            {"trim_cm":[1000,1000]}, {"orient":"horizontal"}, {"lanes_cm":[1,1]},
            {"lanes_cm":[]}, {"points_cm":[[0,0,0],[0,0,5]]},
            {"points_cm":[[0,0,0],[0,0,0]]}, {"points_cm":[[0,0,0],[5,0,0],[0,0,0]]},
            {"spacing_cm":.01}, {"closed":True,"trim_cm":[1,2]}
        ]:
            with self.subTest(change=change),self.assertRaises(ValueError):
                build(dict(self.scene,arrays=[dict(self.row,path=dict(self.spec,**change))]))
        for path in [
            dict(type="circle",radius_cm=0,count=10),dict(type="arc",radius_cm=100,count=2),
            dict(type="arc",sweep_deg=361,radius_cm=100,count=2),
            dict(type="circle",radius_cm=100,count=2,lanes_cm=[100]),
            dict(type="circle",radius_cm=100,count=0),
            dict(type="circle",radius_cm=100,count=5001,lanes_cm=[1,2])
        ]:
            with self.subTest(path=path), self.assertRaises(ValueError):
                build(dict(self.scene,arrays=[dict(self.row,path=path)]))
