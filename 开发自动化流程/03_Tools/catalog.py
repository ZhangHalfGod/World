"""Validate and summarize a catalog. Optionally create a one-mesh configuration."""
import argparse
import json
from pathlib import Path

from layout import load, measure, validate_catalog, build


def example(path, asset_id, output, height):
    path, output = Path(path).resolve(), Path(output).resolve()
    if output.suffix.lower() != ".json":
        raise ValueError("示例文件须为 JSON")
    catalog = load(path)
    source = {
        "version":"1.1","name":"MeshTrial",
        "catalog":path.relative_to(output.parent).as_posix(),
        "frame":{"origin_cm":[0,0,0],"yaw_deg":0},
        "assets":{"sample":{"asset_id":asset_id,"target_height_cm":height,
                            "scale_mode":"uniform","pivot":"auto_bottom_center"}},
        "modules":{"unit":[{"asset":"sample","offset_cm":[0,0,0]}]},
        "arrays":[{"id":"group","module":"unit","counts":[1,1],
                   "spacing_cm":[0,0],"start_cm":[0,0,0]}]
    }
    build(source,catalog)
    with output.open("x",encoding="utf8") as f:
        json.dump(source,f,indent=2,ensure_ascii=False)
        f.write("\n")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description="Inspect bounds in cm. Generate an optional trial scene.")
    parser.add_argument("catalog",type=Path)
    parser.add_argument("--asset",help="只查看此 ID")
    parser.add_argument("--example",type=Path,help="在目录所在文件夹或上级文件夹创建单模型配置")
    parser.add_argument("--height",type=float,default=1400)
    args=parser.parse_args()
    try:
        data=load(args.catalog)
        rows=validate_catalog(data)
        print(f"{data['source']} | {len(rows)} assets | cm")
        if args.asset and args.asset not in rows:
            raise ValueError("没有此资产 ID")
        for key in ([args.asset] if args.asset else sorted(rows)[:20]):
            size,center,bottom=measure(rows[key]["bounds"],key)
            print(key,"size",size,"bottom center",bottom)
        if not args.asset and len(rows)>20:
            print("显示前 20 项，使用 --asset 按 ID 查询")
        if args.example:
            if not args.asset:
                raise ValueError("请用 --asset 指定 ID")
            example(args.catalog,args.asset,args.example,args.height)
            print("Created",args.example)
    except (ValueError,OSError) as exc:
        parser.exit(1,f"Catalog error: {exc}\n")
