"""V1–V1.5 layout. Local mesh bounds are relative to the imported mesh pivot."""
from bisect import bisect_right
import hashlib
import json
import math
import re
from copy import deepcopy
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

MAX_PARTS = 10000
MAX_DEPTH = 32
AXES = "XYZ"
MODULE_VERSIONS = ("1.2", "1.3", "1.4", "1.5")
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
            '仅支持 1、"1.1"、"1.2"、"1.3"、"1.4" 或 "1.5"')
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


def xy_unit(v, label):
    length = math.hypot(v[0], v[1])
    require(length > 1e-9, label+" 不能重复、垂直或原路折返")
    return v[0]/length, v[1]/length


def point_path(points, closed, smooth, label, subdivisions=128):
    """Build a 3D arc-length table and a distance -> (position, yaw) sampler."""
    def delta(a, b):
        return [y-x for x,y in zip(a,b)]

    def mix(a, b, t):
        return [x+(y-x)*t for x,y in zip(a,b)]

    nodes = list(points)
    if closed and nodes[0] == nodes[-1]:
        nodes.pop()
    require(len(nodes) >= (3 if closed else 2), label+" 控制点不足")
    if closed:
        nodes.append(nodes[0])
    edges = [delta(a,b) for a,b in zip(nodes,nodes[1:])]
    dirs = [xy_unit(v, label) for v in edges]
    knots = [math.sqrt(math.hypot(*v)) for v in edges]
    corners, slopes = [], []
    for i in range(len(nodes)):
        prev = i-1 if (i or closed) else 0
        nxt = i if i < len(edges) else (0 if closed else i-1)
        corners.append(xy_unit([a+b for a,b in zip(dirs[prev],dirs[nxt])], label))
        # Centripetal Catmull-Rom derivatives with one-sided endpoint tangents.
        a, b = knots[prev], knots[nxt]
        slopes.append([(x*b/a+y*a/b)/(a+b) for x,y in zip(edges[prev],edges[nxt])])

    steps = subdivisions if smooth else 1
    samples = [nodes[0]]
    cumulative = [0.0]
    for i, edge in enumerate(edges):
        for j in range(1,steps+1):
            t = j/steps
            p = nodes[i+1] if j == steps else [
                x + t*t*(3-2*t)*d + knots[i]*t*(1-t)*((1-t)*a-t*b)
                for x,d,a,b in zip(nodes[i],edge,slopes[i],slopes[i+1])]
            cumulative.append(cumulative[-1]+math.dist(samples[-1],p))
            require(cumulative[-1] > cumulative[-2], label+" 路径采样精度不足")
            samples.append(p)

    def at(distance):
        k = max(0,min(len(samples)-2,bisect_right(cumulative,distance)-1))
        u = (distance-cumulative[k])/(cumulative[k+1]-cumulative[k])
        point = mix(samples[k],samples[k+1],u)
        if smooth:
            i = k//steps
            t = (k%steps+u)/steps
            tangent = [6*t*(1-t)*d + knots[i]*((1-t)*(1-3*t)*a+t*(3*t-2)*b)
                       for d,a,b in zip(edges[i],slopes[i],slopes[i+1])]
            dx,dy = xy_unit(tangent,label)
        elif abs(distance-cumulative[k]) < 1e-7:
            dx,dy = corners[k]
        elif abs(distance-cumulative[k+1]) < 1e-7:
            dx,dy = corners[k+1]
        else:
            dx,dy = dirs[k]
        return point, math.degrees(math.atan2(dy,dx))

    # The preview needs fewer vertices than the length lookup table.
    stride = max(1, steps//24)
    guide = [p for k,p in enumerate(samples) if k%steps%stride == 0]
    return cumulative[-1], at, guide


def circular_path(spec, label):
    center = vector(spec.get("center_cm",[0,0,0]),label+".center_cm")
    radius = num(spec["radius_cm"],label+".radius_cm")
    start = num(spec.get("start_deg",0),label+".start_deg") % 360
    sweep = num(spec.get("sweep_deg",360),label+".sweep_deg")
    require(radius >= .01 and 0 < abs(sweep) <= 360, label+" 半径或圆弧角度无效")
    require(spec["type"] != "circle" or abs(sweep)==360, label+" 整圆须为 ±360°")
    length = radius*math.radians(abs(sweep))

    def at(distance):
        angle = start+sweep*(distance/length)
        r = math.radians(angle)
        return [center[0]+radius*math.cos(r),center[1]+radius*math.sin(r),center[2]], (
            angle + (90 if sweep>0 else -90))

    steps = math.ceil(abs(sweep)/3)
    return length, at, [at(length*i/steps)[0] for i in range(steps+1)], abs(sweep)==360


def path_stations(spec, key, start, heading, remaining):
    """Sample the centerline once for all lanes. Spacing is measured along that line."""
    label = key+".path"
    common = "count spacing_cm trim_cm lanes_cm orient yaw_offset_deg"
    require(isinstance(spec,dict), label+" 需要对象")
    kind = spec.get("type")
    if kind in ("arc","circle"):
        fields(spec,label,"type radius_cm"+(" sweep_deg" if kind=="arc" else ""),
               common+" center_cm start_deg"+(" sweep_deg" if kind=="circle" else ""))
        length, at, guide, closed = circular_path(spec,label)
    else:
        require(kind in ("polyline","spline"),label+" type 需要 polyline、spline、arc 或 circle")
        fields(spec,label,"type points_cm",common+" closed")
        closed = spec.get("closed",False)
        require(type(closed) is bool,label+" closed 需要布尔值")
        points = spec["points_cm"]
        require(isinstance(points,list) and 2<=len(points)<=512,label+" 需要 2 至 512 个控制点")
        for p in points:
            vector(p,label+".points_cm")
        length, at, guide = point_path(points,closed,kind=="spline",label)

    lanes = spec.get("lanes_cm",[0])
    require(isinstance(lanes,list) and 0<len(lanes)<=remaining,label+" lanes_cm 数量无效或超出预算")
    for lane in lanes:
        num(lane,label+".lanes_cm")
    require(len(set(lanes))==len(lanes),label+" lanes_cm 重复")
    if kind in ("arc","circle"):
        sign = 1 if spec.get("sweep_deg",360)>0 else -1
        require(all(spec["radius_cm"]-sign*lane >= .01 for lane in lanes),
                label+" 内侧列偏移不能达到或越过圆心")
    orient = spec.get("orient","tangent")
    require(orient in ("tangent","fixed"),label+" orient 须为 tangent 或 fixed")
    extra = num(spec.get("yaw_offset_deg",0),label+".yaw_offset_deg")
    left,right = vector(spec.get("trim_cm",[0,0]),label+".trim_cm",2)
    span = length-left-right
    require(min(left,right)>=0 and span>=.01 and not (closed and (left or right)),
            label+" trim_cm 须保留有效长度，闭环不留白")
    require(("count" in spec) != ("spacing_cm" in spec), label+" 需二选一 count 或 spacing_cm")
    if "count" in spec:
        count = spec["count"]
        require(type(count) is int and 1<=count<=remaining,label+" count 须为正整数且不超出预算")
        step = span/count if closed else (span/(count-1) if count>1 else 0)
    else:
        step = num(spec["spacing_cm"],label+".spacing_cm")
        require(step>=.01,label+" spacing_cm 须至少 0.01 cm")
        intervals = math.floor(span/step+1e-10)
        count = max(1,intervals) if closed else intervals+1
        if closed:
            step = span/count
    require(count*len(lanes)<=remaining,label+" 路径槽位超过预算")
    stations = []
    for i in range(count):
        distance = min(length-right,left+i*step)
        point,tangent = at(distance)
        stations.append((transform(start,heading,point),heading+tangent,distance))
    report = dict(type=kind,closed=closed,length_cm=length,step_cm=step,count=count,
                  lanes_cm=lanes,guide_cm=[transform(start,heading,p) for p in guide])
    return stations, lanes, orient, extra, report


class ScatterArea:
    """Bounded rejection sampling in rectangle-local XY, one spatial hash per array."""

    def __init__(self, array, start, heading, remaining):
        self.key = array["id"]
        label = self.key+".scatter"
        spec = array["scatter"]
        fields(spec,label,"size_cm seed min_distance_cm","count density_per_m2 attempts_per_slot")
        self.w,self.h = vector(spec["size_cm"],label+".size_cm",2)
        require(min(self.w,self.h)>=.01,label+" size_cm 宽度和深度须至少为 0.01 cm")
        self.seed = spec["seed"]
        require(type(self.seed) is int and 0<=self.seed<2**32,label+" seed 须为 32 位非负整数")
        self.gap = num(spec["min_distance_cm"],label+".min_distance_cm")
        require(self.gap>=.01,label+" min_distance_cm 须至少为 0.01 cm")
        self.limit = spec.get("attempts_per_slot",64)
        require(type(self.limit) is int and 1<=self.limit<=128,label+" attempts_per_slot 须为 1 至 128 的整数")
        area = Decimal(str(self.w))*Decimal(str(self.h))/10000
        require(("count" in spec) != ("density_per_m2" in spec), label+" 需二选一 count 或 density_per_m2")
        if "count" in spec:
            count = spec["count"]
            require(type(count) is int and count>0,label+" count 须为正整数")
        else:
            density = num(spec["density_per_m2"],label+".density_per_m2")
            require(density>0,label+" density_per_m2 须为正数")
            count = int((area*Decimal(str(density))).to_integral_value(rounding=ROUND_HALF_UP))
        require(count<=remaining,label+" 目标数量超过剩余预算")
        self.count = count
        self.cells = {}
        self.fixed = {}
        corners = [transform(start,heading,[x,y,0]) for x,y in (
            (0,0),(self.w,0),(self.w,self.h),(0,self.h))]
        self.report = dict(area_m2=float(area), size_cm=[self.w,self.h], corners_cm=corners,
                           seed=self.seed, min_distance_cm=self.gap, requested=count,
                           target=count, skipped=0, placed=0, fixed=0, missing=0,
                           attempts=0, rejected_bounds=0, rejected_distance=0,
                           attempts_per_slot=self.limit, unplaced=[], reason="")

    def reserve(self, point, slot):
        """Check final in-area coordinates before rigid transformation and rounding."""
        x,y,_ = point
        if not (0<=x<=self.w and 0<=y<=self.h):
            return "bounds"
        i,j = math.floor(x/self.gap), math.floor(y/self.gap)
        for u in range(i-1,i+2):
            for v in range(j-1,j+2):
                for qx,qy,other in self.cells.get((u,v),()):
                    if math.hypot(x-qx,y-qy) < self.gap:
                        return other
        self.cells.setdefault((i,j),[]).append((x,y,slot))
        return None

    def prepare(self, edits, omitted):
        self.report.update(skipped=len(omitted),target=self.count-len(omitted),fixed=len(edits))
        for slot,edit in edits.items():
            label = self.key+"/"+slot
            fields(edit,label,"position_cm","offset_cm yaw_deg module scale")
            position = vector(edit["position_cm"],label+".position_cm")
            offset = vector(edit.get("offset_cm",[0,0,0]),label+".offset_cm")
            point = [x+y for x,y in zip(position,offset)]
            conflict = self.reserve(point,slot)
            require(conflict!="bounds",label+" 固定位置超出区域")
            require(conflict is None,f"{label} 与固定位置 {conflict} 的间距不足")
            self.fixed[slot] = (position,point)

    def place(self, slot, offset):
        if slot in self.fixed:
            position,point = self.fixed[slot]
        else:
            # Each slot owns a deterministic candidate stream. Rejection in one
            # stream never advances the random numbers used for another slot.
            prefix = f"{self.seed}/{self.key}/{slot}/scatter/".encode("ascii")
            report = self.report
            for attempt in range(self.limit):
                bits = hashlib.sha256(prefix+bytes([attempt])).digest()
                x = (int.from_bytes(bits[:8],"big")>>11) / 2**53
                y = (int.from_bytes(bits[8:16],"big")>>11) / 2**53
                position = [round(x*self.w,6),round(y*self.h,6),0]
                point = [a+b for a,b in zip(position,offset)]
                report["attempts"] += 1
                conflict = self.reserve(point,slot)
                if conflict is None:
                    break
                report["rejected_bounds" if conflict=="bounds" else "rejected_distance"] += 1
            else:
                report["missing"] += 1
                report["unplaced"].append(slot)
                report["reason"] = "达到单点尝试上限，请检查区域大小、间距和位置偏移"
                return None
        self.report["placed"] += 1
        return position,point


def expand_arrays(s,assets,modules,origin,yaw,catalog):
    varied = s["version"] in ("1.3","1.4","1.5")
    areas = {}
    paths = {}
    modern = s["version"] == "1.1" or s["version"] in MODULE_VERSIONS
    placements, seeds = {}, {}
    f=s["frame"]
    require(isinstance(s["arrays"],list) and s["arrays"],"arrays 至少包含一个阵列")
    ids, out, slots, skipped, budget = set(), [], 0, 0, 0
    for a in s["arrays"]:
        on_path = s["version"] in ("1.4","1.5") and isinstance(a,dict) and "path" in a
        scatter = s["version"]=="1.5" and isinstance(a,dict) and "scatter" in a
        pattern = "scatter" if scatter else "path" if on_path else "counts spacing_cm"
        fields(a,"array","id module start_cm "+pattern,
               "yaw_deg skip overrides" + (" variation" if varied else ""))
        key = name(a["id"])
        require(key not in ids, "阵列 id 重复 "+key)
        ids.add(key)
        require(name(a["module"]) in modules, key+" 引用了未知模块")
        start=vector(a["start_cm"],key+".start_cm")
        heading=num(a.get("yaw_deg",0),key+".yaw_deg")
        if scatter:
            area = ScatterArea(a,start,heading,MAX_PARTS-budget)
            areas[key] = area.report
            if isinstance(a.get("variation"),dict):
                a["variation"].setdefault("seed",area.seed)
        sample = variation_rule(a, modules) if "variation" in a else None
        if sample:
            seeds[key] = a["variation"]["seed"]
        if scatter:
            nx,ny = area.count,1
        elif on_path:
            stations, lanes, orient, extra, paths[key] = path_stations(
                a["path"],key,start,heading,MAX_PARTS-budget)
            nx,ny = len(stations),len(lanes)
        else:
            nx,ny = vector(a["counts"],key+".counts",2)
            require(all(type(n) is int and n>0 for n in (nx,ny)),key+" 数量须为正整数")
            require(budget + nx*ny <= MAX_PARTS, f"总零件预算超过 {MAX_PARTS}")
            dx,dy = vector(a["spacing_cm"],key+".spacing_cm",2)
            require(dx>=0 and dy>=0 and (nx==1 or dx>0) and (ny==1 or dy>0),key+" 重复轴间距必须大于零")
        skip=a.get("skip",[])
        edits=a.get("overrides",{})
        require(isinstance(skip,list) and all(isinstance(k,str) for k in skip)
                and isinstance(edits,dict),key+" skip 或 overrides 类型错误")
        omit=set(skip)
        require(len(omit)==len(skip) and not omit.intersection(edits),key+" 保留位重复或与微调冲突")
        valid={f"{i}:{j}" for i in range(nx) for j in range(ny)}
        require((omit | edits.keys()) <= valid, key+" 槽位越界，使用从 0 开始的 i:j")
        skipped+=len(omit)
        if scatter:
            area.prepare(edits,omit)
        for i in range(nx):
            for j in range(ny):
                slot=f"{i}:{j}"
                slot_id = key+"/"+slot
                if sample and slot not in edits:
                    module, offset, turn, factor = sample(slot)
                    mode = "sampled"
                else:
                    edit = edits.get(slot, {})
                    fields(edit,slot_id,"","offset_cm yaw_deg"+(" module scale" if varied else "")
                           +(" position_cm" if scatter else ""))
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
                ex,ey,ez = offset
                if scatter:
                    result = area.place(slot,offset)
                    if result is None:
                        continue
                    position, point = result
                    pivot = transform(start,heading,point)
                    angle = heading+turn
                    if mode=="default":
                        mode = "sampled"
                elif on_path:
                    centerline, tangent, distance = stations[i]
                    pivot = transform(centerline,tangent,[ex,lanes[j]+ey,ez])
                    angle = (tangent if orient=="tangent" else heading)+extra+turn
                else:
                    pivot=transform(start,heading,[i*dx+ex,j*dy+ey,ez])
                    angle=heading+turn
                slots+=1
                if varied:
                    placements[slot_id] = dict(module=module, mode=mode, scale=factor,
                                               offset_cm=offset, yaw_deg=turn,
                                               local_cm=pivot, local_yaw=angle%360)
                    if scatter:
                        placements[slot_id].update(position_cm=position,area_cm=point)
                    elif on_path:
                        placements[slot_id].update(distance_cm=distance, lane_cm=lanes[j],
                                                   tangent_deg=tangent%360)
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
    require(out or areas,"所有位置均被跳过，未生成任何零件")
    return dict(version=s["version"],name=s["name"],frame=f,assets=assets,instances=out,
                **({"areas":areas} if areas else {}),
                **({"paths": paths} if paths else {}),
                **(dict(placements=placements,seeds=seeds) if varied else {}),
                **({"catalog_source":catalog["source"] if catalog else "inline"} if modern else {}),
                summary=dict(slots=slots,skipped=skipped,parts=len(out),
                             **(dict(target=sum(r["target"] for r in areas.values()),
                                     placed=sum(r["placed"] for r in areas.values()),
                                     missing=sum(r["missing"] for r in areas.values())) if areas else {}),
                             meshes=len({assets[o["asset"]]["mesh"] for o in out})))
