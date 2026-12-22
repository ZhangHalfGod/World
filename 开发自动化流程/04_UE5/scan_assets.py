"""UE editor helper. Read one project directory. Write a portable catalog, never a level."""
import json
import math
import os
from pathlib import Path
import tempfile

DEFAULT = Path(__file__).resolve().parents[1]/"02_Config"/"catalogs"/"ue_scan.json"


def xyz(v):
    return [float(v.x),float(v.y),float(v.z)]


def optional_count(fn, *args):
    try:
        count = fn(*args)
        return count if type(count) is int and count >= 0 else None
    except (AttributeError, RuntimeError, TypeError):
        return None


def inspect_mesh(mesh, subsystem):
    box = mesh.get_bounding_box()
    lo,hi = xyz(box.min),xyz(box.max)
    if (not all(math.isfinite(x) and abs(x)<=1e9 for x in lo+hi)
            or any(a>b for a,b in zip(lo,hi)) or lo==hi):
        raise ValueError(f"Invalid bounds: {mesh.get_path_name()}")
    return {
        "mesh":mesh.get_path_name(),
        "bounds":{"min":lo,"max":hi},
        "meta":{
            "name":mesh.get_name(),
            "lod_count":optional_count(lambda:mesh.get_num_lods()),
            "triangles_lod0":optional_count(lambda:mesh.get_num_triangles(0)),
            "material_slots":optional_count(lambda:len(mesh.get_editor_property("static_materials"))),
            "simple_collisions":optional_count(lambda:subsystem.get_simple_collision_count(mesh)),
            "convex_collisions":optional_count(lambda:subsystem.get_convex_collision_count(mesh))
        }
    }


def collect(ue, directory, limit):
    if not isinstance(directory,str) or not directory.startswith("/Game/") or any(
            not part or part in (".","..") for part in directory[6:].split("/")):
        raise ValueError("Provide a specific /Game/Subfolder, without trailing slash")
    if type(limit) is not int or limit < 1:
        raise ValueError("limit must be a positive integer")
    registry = ue.AssetRegistryHelpers.get_asset_registry()
    if registry.is_loading_assets():
        raise RuntimeError("Wait for the Asset Registry scan to complete")
    rows = registry.get_assets_by_path(directory,recursive=True) or []
    rows = [r for r in rows if str(r.asset_class_path.asset_name)=="StaticMesh"]
    if not rows or len(rows)>limit:
        raise ValueError(f"Found {len(rows)} static meshes. Expected 1..{limit}. Select a smaller folder or set limit.")
    try:
        subsystem=ue.get_editor_subsystem(ue.StaticMeshEditorSubsystem)
    except (AttributeError,RuntimeError):
        subsystem=None
    assets={}
    for row in rows:
        mesh=row.get_asset()
        if not isinstance(mesh,ue.StaticMesh):
            raise RuntimeError(f"Cannot load {row.package_name}")
        key=mesh.get_path_name()
        if key in assets:
            raise ValueError("Duplicate object path: "+key)
        assets[key]=inspect_mesh(mesh,subsystem)
    return dict(version="1.1",unit="cm",source="ue5",directory=directory,
                engine_version=ue.SystemLibrary.get_engine_version(),assets=assets)


def export(catalog, path, replace=False):
    path=Path(path)
    if path.suffix.lower()!=".json":
        raise ValueError("Output must end in .json")
    if path.exists():
        if not replace:
            raise FileExistsError(f"{path} already exists. Choose a new filename or replace=True")
        old=json.loads(path.read_text(encoding="utf-8-sig"))
        if (not isinstance(old,dict) or old.get("source")!="ue5"
                or old.get("directory")!=catalog["directory"]):
            raise ValueError("Only a UE scan of the same directory can be replaced")
    text=json.dumps(catalog,ensure_ascii=False,indent=2,allow_nan=False,sort_keys=True)
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False,encoding="utf8",
                                     suffix=".tmp",mode="w") as f:
        tmp=Path(f.name)
        f.write(text+"\n")
    try:
        os.replace(tmp,path)
    finally:
        tmp.unlink(missing_ok=True)
    return path


def scan(directory, output=DEFAULT, *, limit=250, replace=False):
    import unreal as ue
    catalog=collect(ue,directory,limit)
    result=export(catalog,output,replace)
    ue.log(f"Exported {len(catalog['assets'])} static meshes to {result}")
    return str(result)
