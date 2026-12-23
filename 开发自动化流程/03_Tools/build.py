"""Build complete snapshots, never append to previous output."""
import argparse
import json
import os
from pathlib import Path
import tempfile

from layout import build_file, load, unique

ROOT = Path(__file__).resolve().parents[1]


def publish(path, text):
    with tempfile.NamedTemporaryFile(dir=path.parent, encoding="utf-8", mode="w",
                                     suffix=".tmp",delete=False) as f:
        temp = Path(f.name)
        f.write(text)
    try:
        os.replace(temp,path)
    finally:
        temp.unlink(missing_ok=True)


def generate(config, destination=None):
    plan=build_file(config)
    if destination is None:
        parent = Path(config).resolve().parent
        # Keep version examples and their output together. External configs keep the old default.
        base = parent if parent.parent == ROOT and parent.match("V[0-9]*.[0-9]*") else ROOT
        destination = base / "05_Output"
    folder=destination/plan["name"]
    encoded=json.dumps(plan,ensure_ascii=False,allow_nan=False,separators=(",",":"))
    template=(ROOT/"03_Tools"/"view.html").read_text(encoding="utf8")
    html=template.replace("/*PLAN*/",encoded.replace("<",r"\u003c"))
    folder.mkdir(parents=True,exist_ok=True)
    publish(folder/"preview.html",html)
    publish(folder/"layout.json",encoded+"\n")
    return folder,plan["summary"]


if __name__=="__main__":
    parser=argparse.ArgumentParser(description="Build scene JSON and a self-contained preview.")
    parser.add_argument("config",type=Path,nargs="+")
    parser.add_argument("--out",type=Path,help="Override the per-version output directory")
    parser.add_argument("--open",action="store_true",dest="show")
    args=parser.parse_args()
    try:
        for config in args.config:
            folder,stats=generate(config,args.out)
            print(folder.name,stats,folder/"preview.html")
            if args.show:
                import webbrowser
                webbrowser.open((folder/"preview.html").resolve().as_uri())
    except (ValueError, OSError) as exc:
        parser.exit(1, f"Build failed: {exc}\n")
