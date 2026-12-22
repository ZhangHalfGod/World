"""V1–V1.3 layout. Local mesh bounds are relative to the imported mesh pivot."""
from bisect import bisect_right
import hashlib
import json
import math
import re
from copy import deepcopy
from pathlib import Path

MAX_PARTS = 10000
MAX_DEPTH = 32
AXES = "XYZ"
MODULE_VERSIONS = ("1.2", "1.3")
ID = r"[A-Za-z][A-Za-z0-9_]{0,47}"
MESH = r"/(?:Game|Engine)/[A-Za-z0-9_/]+(?:\.[A-Za-z0-9_]+)?"
CATALOG_MESH = r"/[\w-]+(?:/[\w-]+)+(?:\.[\w-]+)?"


def unique(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("JSON 字段重复 "+key)
        obj[key] = value
    return obj


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"),object_pairs_hook=unique)


def build_file(path):
    path = Path(path)
    source = load(path)
    catalog = None
    if isinstance(source, dict) and (source.get("version") == "1.1" or
                                     (source.get("version") in MODULE_VERSIONS and "catalog" in source)):
        relative = source.get("catalog")
        require(isinstance(relative, str) and relative.strip()
                and not Path(relative).anchor and Path(relative).suffix.lower() == ".json",
                "catalog 应为相对场景文件的 JSON 路径")
        catalog = load(path.parent / relative)
    return build(source, catalog)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def fields(obj, path, required, optional=""):
    require(isinstance(obj, dict), path + " 需要对象")
    missing = set(required.split()) - obj.keys()
    extra = obj.keys() - set((required + " " + optional).split())
    require(not missing, f"{path} 缺字段 {sorted(missing)}")
    require(not extra, f"{path} 未识别字段 {sorted(extra)}")


def name(value):
    require(isinstance(value, str) and re.fullmatch(ID, value), f"无效标识 {value!r}")
    return value


def num(n, path):
    require(type(n) in (float, int) and abs(n) <= 1e9 and math.isfinite(n), path+" 需要有限数字")
    return n


def vector(v, path, length=3):
    require(isinstance(v, list) and len(v)==length, f"{path} 需要 {length} 个数字")
    return [num(x,path) for x in v]


def transform(origin, yaw, p):
    a = math.radians(yaw % 360)
    c, s = math.cos(a), math.sin(a)
    x,y,z = p
    return [round(origin[0]+x*c-y*s, 6), round(origin[1]+x*s+y*c, 6), round(origin[2]+z, 6)]


def measure(bounds, path):
    """Return the unscaled local size, geometric center and bottom-center anchor."""
    fields(bounds, path, "min max")
    lo = vector(bounds["min"],path+".min")
    hi = vector(bounds["max"],path+".max")
    size = [b-a for a,b in zip(lo,hi)]
    require(min(size) >= 0 and max(size) > 0, path+" 包围盒反向或无尺寸")
    center = [(a+b)/2 for a,b in zip(lo,hi)]
    return size, center, [center[0],center[1],lo[2]]


def validate_catalog(catalog):
    fields(catalog,"catalog","version unit source assets","directory engine_version")
    require(catalog["version"]=="1.1" and catalog["unit"]=="cm",
            "目录需要 version 1.1 和 cm 单位")
    require(catalog["source"] in ("mock","ue5","manual"),"未知目录来源")
    entries = catalog["assets"]
    require(isinstance(entries,dict) and entries, "资产目录为空")
    by_mesh = {}
    for key,row in entries.items():
        require(isinstance(key,str) and key.strip(), "目录键不能为空")
        fields(row, key, "mesh bounds", "meta")
        require(isinstance(row["mesh"],str) and re.fullmatch(CATALOG_MESH,row["mesh"]),
                key+" mesh 路径无效")
        measure(row["bounds"],key+".bounds")
        prior = by_mesh.setdefault(row["mesh"],row["bounds"])
        require(prior==row["bounds"], key+" 同一网格有冲突的包围盒")
    return entries


def fit_asset(key, spec, entries):
    fields(spec, name(key), "asset_id", "target_height_cm pivot scale_mode size_cm")
    ref = spec["asset_id"]
    require(isinstance(ref,str) and ref in entries, f"{key} 未找到资产 {ref!r}")
    row = entries[ref]
    native, center, bottom = measure(row["bounds"],ref+".bounds")
    anchors = {"source":[0,0,0], "center":center, "auto_bottom_center":bottom,
               "top_center":[*center[:2],row["bounds"]["max"][2]]}
    pivot = spec.get("pivot","auto_bottom_center")
    require(isinstance(pivot,str) and pivot in anchors,key+" 未知 pivot")
    mode = spec.get("scale_mode","uniform")
    if mode == "uniform":
        require("size_cm" not in spec,key+" uniform 只接受 target_height_cm")
        factor = 1.0
        if "target_height_cm" in spec:
            height = num(spec["target_height_cm"], key+".target_height_cm")
            require(native[2] >= .01 and height >= .01,key+" 原高与目标高度必须至少为 0.01 cm")
            factor = height/native[2]
        scale = [factor]*3
    elif mode == "stretch":
        require("size_cm" in spec and "target_height_cm" not in spec,key+" stretch 只接受 size_cm")
        size = vector(spec["size_cm"], key+".size_cm")
        require(min(native+size)>=.01,key+" 逐轴缩放时各轴须至少为 0.01 cm")
        scale = [a/b for a,b in zip(size,native)]
    else:
        raise ValueError(key+" 未知 scale_mode")
    size = [a*b for a,b in zip(native,scale)]
    require(max(size)<=1e9,key+" 缩放后尺寸过大")
    return dict(asset_id=ref,mesh=row["mesh"],bounds=deepcopy(row["bounds"]),
                native_cm=native,size_cm=size,pivot=pivot,anchor_cm=anchors[pivot],
                center_cm=center,scale_mode=mode,scale=scale)


def place_asset(asset, target, rotation, scale=None):
    """target is the desired anchor, not the UE mesh pivot. Scale before rotating."""
    if scale is None:
        scale = asset["scale"]
    shift = [-p*s for p,s in zip(asset["anchor_cm"],scale)]
    local = transform(target,rotation,shift)
    center = transform(local,rotation,[p*s for p,s in zip(asset["center_cm"],scale)])
    return local, center


def inline_assets(specs):
    """Convert V1 center-pivot meshes to the internal bounds representation."""
    validate_legacy_assets(specs)
    by_mesh = {}
    for key, asset in specs.items():
        native = by_mesh.setdefault(asset["mesh"], asset["native_cm"])
        require(native == asset["native_cm"], key+" 同一网格有冲突的 native_cm")
        half = [x / 2 for x in asset["native_cm"]]
        entry = {"mesh": asset["mesh"], "bounds": {"min": [-x for x in half], "max": half}}
        specs[key] = fit_asset(key, {"asset_id": key, "pivot": "center",
                                      "scale_mode": "stretch", "size_cm": asset["size_cm"]},
                               {key: entry})
    return specs


def part_bounds(parts, assets):
    """Union of rotated leaf boxes. Recompute from leaves to avoid padding nested boxes."""
    lo, hi = [math.inf]*3, [-math.inf]*3
    for part in parts:
        asset = assets[part["asset"]]
        angle = part["yaw_deg"]
        _, center = place_asset(asset, part["offset_cm"], angle)
        r = math.radians(angle)
        c, s = abs(math.cos(r)), abs(math.sin(r))
        x, y, z = asset["size_cm"]
        for i, extent in enumerate((c*x + s*y, s*x + c*y, z)):
            lo[i] = min(lo[i], round(center[i] - extent/2, 6))
            hi[i] = max(hi[i], round(center[i] + extent/2, 6))
    return lo, hi


def recenter(parts, assets, origin, key):
    lo, hi = part_bounds(parts, assets)
    mid = [(x+y)/2 for x,y in zip(lo,hi)]
    anchors = {"source":[0,0,0], "bottom_center":[*mid[:2],lo[2]], "center":mid,
               "top_center":[*mid[:2],hi[2]], "min":lo, "max":hi}
    require(isinstance(origin,str) and origin in anchors, key+" 未知模块原点")
    shift = anchors[origin]
    def relative(p):
        return [round(v-d,6) for v,d in zip(p,shift)]
    for part in parts:
        part["offset_cm"] = relative(part["offset_cm"])
    return dict(min=relative(lo),max=relative(hi),
                size_cm=[round(b-a,6) for a,b in zip(lo,hi)],parts=len(parts))


def stack_children(key, spec, children, assets):
    axis = spec.get("axis","Z")
    require(axis in ("X","Y","Z"), key+" axis 必须是 X、Y 或 Z")
    along = AXES.index(axis)
    gap = num(spec.get("gap_cm",0),key+".gap_cm")
    require(gap>=0, key+" gap_cm 不能为负")
    cross = [a for a in AXES if a != axis]
    align = spec.get("align",{})
    if isinstance(align,str):
        align = {a:align for a in cross}
    require(isinstance(align,dict) and set(align)<=set(cross),
            key+" align 只能指定横向轴 "+" / ".join(cross))
    factors = {"min":0,"center":.5,"max":1}
    require(all(isinstance(v,str) and v in factors for v in align.values()),
            key+" align 需要 min、center 或 max")
    cursor = 0
    for leaves in children:
        lo,hi = part_bounds(leaves,assets)
        shift = [0,0,0]
        shift[along] = cursor - lo[along]
        cursor += hi[along]-lo[along]+gap
        for a in cross:
            i = AXES.index(a)
            factor = factors[align.get(a, "min" if a=="Z" else "center")]
            shift[i] = -lo[i] - factor*(hi[i]-lo[i])
        for leaf in leaves:
            leaf["offset_cm"] = [round(v+d,6) for v,d in zip(leaf["offset_cm"],shift)]


def compile_modules(modules, assets):
    """Evaluate each definition once. Never reposition a cached child's own leaves."""
    cache, reports, active = {}, {}, []
    cached_count = 0

    def resolve(key):
        nonlocal cached_count
        require(key in modules, "未知模块 "+key)
        require(key not in active, "模块循环引用 "+" → ".join(active+[key]))
        require(len(active)<MAX_DEPTH, f"模块嵌套超过 {MAX_DEPTH} 层")
        if key in cache:
            return cache[key]
        active.append(key)
        spec = modules[key]
        if isinstance(spec,list):
            spec = {"layout":"manual","parts":spec}
        fields(spec,key,"layout parts","origin axis gap_cm align")
        layout = spec["layout"]
        require(layout in ("stack","manual"), key+" layout 需要 stack 或 manual")
        stack = layout=="stack"
        if not stack:
            fields(spec,key,"layout parts","origin")
        entries = spec["parts"]
        require(isinstance(entries,list) and entries, key+" 需要至少一个零件")
        children, seen = [], set()
        count = 0
        for index, ref in enumerate(entries):
            label = f"{key}.parts[{index}]"
            fields(ref,label,"","id asset module yaw_deg" + ("" if stack else " offset_cm"))
            require(("asset" in ref) != ("module" in ref),label+" 须引用单个 asset 或 module")
            tag = name(ref["id"]) if "id" in ref else str(index)
            require(tag not in seen, key+" 子项 id 重复 "+tag)
            seen.add(tag)
            yaw = num(ref.get("yaw_deg",0),label+".yaw_deg") % 360
            offset = vector(ref.get("offset_cm",[0,0,0]),label+".offset_cm")
            if "module" in ref:
                base = resolve(name(ref["module"]))
            else:
                asset_id = name(ref["asset"])
                require(asset_id in assets, label+" 未知资产 "+asset_id)
                base = [dict(asset=asset_id,offset_cm=[0,0,0],yaw_deg=0,path=[],chain=[])]
            count += len(base)
            require(count<=MAX_PARTS, key+f" 展开后超过 {MAX_PARTS} 个零件")
            require(cached_count+count<=MAX_PARTS*MAX_DEPTH,"模块缓存预算超限")
            leaves = []
            for leaf in base:
                require(len(leaf["chain"])<MAX_DEPTH,f"模块嵌套超过 {MAX_DEPTH} 层")
                leaves.append(dict(asset=leaf["asset"],path=[tag,*leaf["path"]],
                                   chain=[key,*leaf["chain"]],
                                   offset_cm=transform(offset,yaw,leaf["offset_cm"]),
                                   yaw_deg=(yaw+leaf["yaw_deg"])%360))
            children.append(leaves)
        if stack:
            stack_children(key,spec,children,assets)
        flat = [leaf for child in children for leaf in child]
        origin = spec.get("origin","bottom_center" if stack else "source")
        reports[key] = recenter(flat,assets,origin,key)
        reports[key].update(layout=layout,origin=origin)
        cache[key] = flat
        cached_count += count
        active.pop()
        return flat

    for key in modules:
        resolve(name(key))
    return cache, reports


def build(source, catalog=None):
    s = deepcopy(source)
    require(isinstance(s,dict),"场景需要 JSON 对象")
    nested = s.get("version") in MODULE_VERSIONS
    modern = s.get("version") == "1.1" or (nested and "catalog" in s)
    fields(s, "scene", "version name frame assets modules arrays"+(" catalog" if modern else ""))
    require(modern or nested or (type(s["version"]) is int and s["version"] == 1),
            '仅支持 1、"1.1"、"1.2" 或 "1.3"')
    name(s["name"])
    f = s["frame"]
    fields(f, "frame", "origin_cm yaw_deg")
    origin = vector(f["origin_cm"], "origin_cm")
    yaw = num(f["yaw_deg"], "frame.yaw_deg")
    assets, modules = s["assets"], s["modules"]
    require(isinstance(assets,dict) and isinstance(modules,dict), "assets / modules 需要对象")
    if modern:
        entries = validate_catalog(catalog)
        assets = {key:fit_asset(key, a, entries) for key,a in assets.items()}
    elif nested:
        assets = inline_assets(assets)
    else:
        validate_legacy_assets(assets)
    if nested:
        compiled, reports = compile_modules(modules,assets)
        plan = expand_arrays(s,assets,compiled,origin,yaw,catalog if modern else None)
        plan["module_bounds"] = reports
        return plan
    for key, parts in modules.items():
        require(isinstance(parts,list) and len(parts)>0, "模块需要至少一个零件")
        for part in parts:
            fields(part,name(key),"asset offset_cm","yaw_deg")
            require(name(part["asset"]) in assets, key+" 引用了未知资产")
            vector(part["offset_cm"],key+".offset_cm")
            num(part.get("yaw_deg",0),key+".yaw_deg")
    return expand_arrays(s,assets,modules,origin,yaw,catalog)


def validate_legacy_assets(assets):
    for key, a in assets.items():
        fields(a, name(key), "mesh size_cm", "native_cm")
        require(isinstance(a["mesh"],str) and re.fullmatch(MESH,a["mesh"]), key+" mesh 路径无效")
        a.setdefault("native_cm",[100,100,100])
        for k in ("size_cm","native_cm"):
            require(min(vector(a[k],key+"."+k)) >= .01, key+" 尺寸必须至少 0.01 cm")


def variation_rule(array, modules):
    """Validate once per array. Each channel samples its own stable slot key."""
    key = array["id"]
    spec = array["variation"]
    path = key + ".variation"
    fields(spec, path, "seed", "choices yaw_deg scale offset_cm")
    seed = spec["seed"]
    require(type(seed) is int and 0 <= seed < 2**32, path+".seed 须为 0 至 4294967295 的整数")
    choices = spec.get("choices", [{"module": array["module"], "weight": 1}])
    require(isinstance(choices, list) and choices, path+".choices 不能为空")
    names, cumulative, seen = [], [], set()
    total = 0
    for i, item in enumerate(choices):
        label = f"{path}.choices[{i}]"
        fields(item, label, "module weight")
        module = name(item["module"])
        require(module in modules and module not in seen, label+" 模块未知或重复 "+module)
        seen.add(module)
        weight = num(item["weight"], label+".weight")
        require(weight > 0 and total+weight > total, label+".weight 需要有效正权重")
        total += weight
        names.append(module)
        cumulative.append(total)
    turns = vector(spec.get("yaw_deg", [0, 0]), path+".yaw_deg", 2)
    sizes = vector(spec.get("scale", [1, 1]), path+".scale", 2)
    limits = vector(spec.get("offset_cm", [0, 0, 0]), path+".offset_cm")
    require(turns[0] <= turns[1], path+".yaw_deg 下限超过上限")
    require(0 < sizes[0] <= sizes[1], path+".scale 需要递增的正数范围")
    require(min(limits) >= 0, path+".offset_cm 偏移上限不能为负")

    def sample(slot):
        def unit(channel):
            token = f"{seed}/{key}/{slot}/{channel}".encode("ascii")
            bits = int.from_bytes(hashlib.sha256(token).digest()[:8], "big") >> 11
            return bits / 2**53

        def between(channel, bounds):
            low, high = bounds
            return low if low == high else low + (high-low)*unit(channel)

        index = bisect_right(cumulative, unit("module")*total, hi=len(names)-1)
        offset = [between(axis, (-limit, limit)) for axis, limit in zip(AXES, limits)]
        return names[index], offset, between("yaw", turns), between("scale", sizes)

    return sample


def expand_arrays(s,assets,modules,origin,yaw,catalog):
    varied = s["version"] == "1.3"
    modern = s["version"] == "1.1" or s["version"] in MODULE_VERSIONS
    placements, seeds = {}, {}
    f=s["frame"]
    require(isinstance(s["arrays"],list) and s["arrays"],"arrays 至少包含一个阵列")
    ids, out, slots, skipped, budget = set(), [], 0, 0, 0
    for a in s["arrays"]:
        fields(a,"array","id module counts spacing_cm start_cm",
               "yaw_deg skip overrides" + (" variation" if varied else ""))
        key = name(a["id"])
        require(key not in ids, "阵列 id 重复 "+key)
        ids.add(key)
        require(name(a["module"]) in modules, key+" 引用了未知模块")
        sample = variation_rule(a, modules) if "variation" in a else None
        if sample:
            seeds[key] = a["variation"]["seed"]
        nx,ny = vector(a["counts"],key+".counts",2)
        require(all(type(n) is int and n>0 for n in (nx,ny)),key+" 数量须为正整数")
        require(budget + nx*ny <= MAX_PARTS, f"总零件预算超过 {MAX_PARTS}")
        dx,dy = vector(a["spacing_cm"],key+".spacing_cm",2)
        require(dx>=0 and dy>=0 and (nx==1 or dx>0) and (ny==1 or dy>0),key+" 重复轴间距必须大于零")
        start=vector(a["start_cm"],key+".start_cm")
        heading=num(a.get("yaw_deg",0),key+".yaw_deg")
        skip=a.get("skip",[])
        edits=a.get("overrides",{})
        require(isinstance(skip,list) and all(isinstance(k,str) for k in skip)
                and isinstance(edits,dict),key+" skip 或 overrides 类型错误")
        omit=set(skip)
        require(len(omit)==len(skip) and not omit.intersection(edits),key+" 保留位重复或与微调冲突")
        valid={f"{i}:{j}" for i in range(nx) for j in range(ny)}
        require((omit | edits.keys()) <= valid, key+" 槽位越界，使用从 0 开始的 i:j")
        skipped+=len(omit)
        for i in range(nx):
            for j in range(ny):
                slot=f"{i}:{j}"
                slot_id = key+"/"+slot
                if sample and slot not in edits:
                    module, offset, turn, factor = sample(slot)
                    mode = "sampled"
                else:
                    edit = edits.get(slot, {})
                    fields(edit,slot_id,"","offset_cm yaw_deg"+(" module scale" if varied else ""))
                    module = name(edit.get("module",a["module"]))
                    require(module in modules,slot_id+" 引用了未知模块 "+module)
                    offset = vector(edit.get("offset_cm",[0,0,0]),slot_id+".offset_cm")
                    turn = num(edit.get("yaw_deg",0),slot_id+".yaw_deg")
                    factor = num(edit.get("scale",1),slot_id+".scale")
                    require(factor > 0,slot_id+".scale 必须大于零")
                    mode = "fixed" if slot in edits else "default"
                parts = modules[module]
                budget += len(parts)
                require(budget <= MAX_PARTS, f"总零件预算超过 {MAX_PARTS}")
                if slot in omit:
                    continue
                slots+=1
                ex,ey,ez = offset
                pivot=transform(start,heading,[i*dx+ex,j*dy+ey,ez])
                angle=heading+turn
                if varied:
                    placements[slot_id] = dict(module=module, mode=mode, scale=factor,
                                               offset_cm=offset, yaw_deg=turn,
                                               local_cm=pivot, local_yaw=angle%360)
                for index,part in enumerate(parts):
                    asset=assets[part["asset"]]
                    relative = part["offset_cm"]
                    if factor != 1:
                        relative = [v*factor for v in relative]
                    local=transform(pivot,angle,relative)
                    rot=(angle+part.get("yaw_deg",0))%360
                    details = {}
                    if modern:
                        target = local
                        scale = asset["scale"]
                        if factor != 1:
                            scale = [v*factor for v in scale]
                        local, center = place_asset(asset,target,rot,scale)
                        details = dict(target_local_cm=target,center_local_cm=center)
                        if varied:
                            details["slot_id"] = slot_id
                    else:
                        scale = [v/n for v,n in zip(asset["size_cm"],asset["native_cm"])]
                    part_id = str(index)
                    if "path" in part:
                        part_id = "/".join(part["path"])
                        details["module_chain"] = part["chain"]
                    out.append(dict(id=f"{key}/{slot}/{part_id}",asset=part["asset"],
                                    local_cm=local,world_cm=transform(origin,yaw,local),
                                    local_yaw=rot,world_yaw=(yaw+rot)%360,
                                    scale=scale,**details))
    require(out,"所有位置均被跳过，未生成任何零件")
    return dict(version=s["version"],name=s["name"],frame=f,assets=assets,instances=out,
                **(dict(placements=placements,seeds=seeds) if varied else {}),
                **({"catalog_source":catalog["source"] if catalog else "inline"} if modern else {}),
                summary=dict(slots=slots,skipped=skipped,parts=len(out),
                             meshes=len({assets[o["asset"]]["mesh"] for o in out})))
