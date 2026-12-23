"""Run explicitly from the UE5 editor Python console. Does not modify any map."""
from collections import defaultdict
from pathlib import Path
import hashlib
import importlib.util
import json
import math


def read_snapshot(path, expected_bounds=None, area_reports=None):
    """Rebuild from editable config. No cached layout or arbitrary Python input."""
    tool_dir = Path(__file__).resolve().parents[1] / "03_Tools"

    def module(filename):
        spec = importlib.util.spec_from_file_location("array_demo_" + filename,
                                                      tool_dir / (filename + ".py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    plan = module("layout").build_file(path)
    if plan.get("catalog_source")=="mock":
        raise ValueError("模拟目录仅供离线预览。请先使用 scan_assets.py 导出真实资产。")
    if not plan["instances"]:
        raise ValueError("没有可生成的实例，请查看离线散布报告。")
    if area_reports is not None:
        area_reports.update(plan.get("areas",{}))
    if expected_bounds is not None:
        for asset in plan["assets"].values():
            if "bounds" in asset:
                expected_bounds[asset["mesh"]]=asset["bounds"]
    groups = defaultdict(list)
    for part in plan["instances"]:
        mesh = plan["assets"][part["asset"]]["mesh"]
        groups[mesh].append(part)
    fingerprint = hashlib.sha256(json.dumps(plan,sort_keys=True).encode()).hexdigest()[:12]
    target = "/Game/ArrayDemo/Blueprints/BP_" + plan["name"] + "_" + fingerprint
    return target, groups, plan["frame"]


def check_bounds(mesh, expected):
    box=mesh.get_bounding_box()
    for side, v in (("min",box.min),("max",box.max)):
        if any(not math.isclose(a,b,rel_tol=1e-6,abs_tol=.001)
               for a,b in zip(expected[side],(v.x,v.y,v.z))):
            raise ValueError("资产包围盒已变化，请重新扫描后再生成蓝图: "+mesh.get_path_name())


def config_path(config):
    """Accept version-relative paths and older calls using a bare example name."""
    root = Path(__file__).resolve().parents[1]
    path = Path(config)
    if path.parent == Path("."):
        candidates = [folder / path for folder in root.glob("V[0-9]*.[0-9]*")
                      if folder.is_dir() and (folder / path).is_file()]
        if len(candidates) > 1:
            raise ValueError("配置重名，请指定版本目录，例如 V1.0/array.json")
        if candidates:
            return candidates[0]
    return root / path


def bake(config="V1.0/array.json", *, create=False):
    """Default is a read-only preflight. Pass create=True to create a new asset."""
    import unreal as ue
    expected_bounds={}
    reports = {}
    target, groups, frame = read_snapshot(config_path(config),expected_bounds,reports)
    for key, report in reports.items():
        if report["missing"]:
            ue.log_warning(f"{key} 已放 {report['placed']}/{report['target']}，缺 {report['missing']}。{report['reason']}")
    lib = ue.EditorAssetLibrary
    bp_lib = ue.BlueprintEditorLibrary
    sub = ue.get_engine_subsystem(ue.SubobjectDataSubsystem)
    funcs = ue.SubobjectDataBlueprintFunctionLibrary
    for obj, methods in [
        (bp_lib, ["create_blueprint_asset_with_parent","compile_blueprint"]),
        (sub, ["k2_gather_subobject_data_for_blueprint","add_new_subobject"]),
        (funcs, ["get_data","get_object_for_blueprint"]),
        (ue.InstancedStaticMeshComponent, ["set_static_mesh","add_instances","get_instance_count"])
    ]:
        if not all(hasattr(obj, fn) for fn in methods):
            raise RuntimeError("Unsupported editor API: " + str(obj))
    ready=[]
    for path, parts in sorted(groups.items()):
        mesh=ue.load_asset(path)
        if not isinstance(mesh,ue.StaticMesh):
            raise ValueError("Missing StaticMesh: "+path)
        if path in expected_bounds:
            check_bounds(mesh,expected_bounds[path])
        transforms=[
            ue.Transform(location=ue.Vector(*p["local_cm"]),
                         rotation=ue.Rotator(yaw=p["local_yaw"]),
                         scale=ue.Vector(*p["scale"])) for p in parts
        ]
        ready.append((mesh,transforms))
    ue.log(f"Preflight: {target}, {len(ready)} ISM, {sum(map(len,groups.values()))} instances, placement {frame}")
    if lib.does_asset_exist(target):
        ue.log("Already exists. No changes: " + target)
        return target
    if not create:
        return target
    # No existing asset, level actor, or hand-authored component is updated.
    bp = bp_lib.create_blueprint_asset_with_parent(target, ue.Actor)
    if not bp:
        raise RuntimeError("Cannot create " + target)
    handles = sub.k2_gather_subobject_data_for_blueprint(bp)
    if not handles:
        raise RuntimeError("No Blueprint root. Inspect new asset: " + target)
    for mesh, transforms in ready:
        params = ue.AddNewSubobjectParams(parent_handle=handles[0],
                                          new_class=ue.InstancedStaticMeshComponent,
                                          blueprint_context=bp)
        handle, reason = sub.add_new_subobject(params=params)
        component = funcs.get_object_for_blueprint(funcs.get_data(handle),bp)
        if not isinstance(component,ue.InstancedStaticMeshComponent):
            raise RuntimeError(f"Could not add ISM: {reason}. Inspect {target}")
        component.modify()
        component.set_static_mesh(mesh)
        component.add_instances(transforms,False,False,False)
        if component.get_instance_count()!=len(transforms):
            raise RuntimeError("Instance count mismatch: "+target)
    bp_lib.compile_blueprint(bp)
    # Re-gather after compilation. Do not rely on stale template references.
    found=[]
    for handle in sub.k2_gather_subobject_data_for_blueprint(bp):
        obj=funcs.get_object_for_blueprint(funcs.get_data(handle),bp)
        if isinstance(obj,ue.InstancedStaticMeshComponent):
            mesh=obj.get_editor_property("static_mesh")
            found.append((mesh.get_path_name() if mesh else "",obj.get_instance_count()))
    expected=[(m.get_path_name(),len(rows)) for m,rows in ready]
    if sorted(found)!=sorted(expected):
        raise RuntimeError(f"Post-compile mismatch: {found} vs {expected}. Inspect {target}")
    if not lib.save_loaded_asset(bp,only_if_is_dirty=False):
        raise RuntimeError("Save failed: "+target)
    ue.log("Saved new Blueprint. Place manually in an empty test level: "+target)
    return target
