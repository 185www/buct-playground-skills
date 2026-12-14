#!/usr/bin/env python3
"""Build and optionally run a MINIMAL SYNTHETIC LabelGuard example.

This is not a formal challenge answer and contains no public/hidden case data.
It creates the input image at runtime; no pre-generated figure is bundled.
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

from PIL import Image, ImageDraw, ImageFont


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, help="new empty directory for synthetic input/work/output")
    parser.add_argument("--execute", action="store_true", help="run inspect/render; status remains needs_review")
    args = parser.parse_args()
    root = Path(args.root).resolve()
    if root.exists() and any(root.iterdir()):
        raise SystemExit("refusing a non-empty example root")
    input_dir, work, output = root / "input", root / "work", root / "output"
    input_dir.mkdir(parents=True)
    work.mkdir()
    output.mkdir()
    match = subprocess.run(["fc-match", "-f", "%{file}", "DejaVu Sans"],
                           check=True, capture_output=True, text=True)
    font_path = match.stdout.strip()
    image = Image.new("RGB", (640, 360), "white")
    draw = ImageDraw.Draw(image)
    old = ImageFont.truetype(font_path, 25)
    fixed = ImageFont.truetype(font_path, 22)
    draw.text((40, 38), "Difusion coefficent", font=old, fill="#202020")
    draw.rounded_rectangle((55, 175, 235, 260), radius=12, fill="#dcecff", outline="#175a9c", width=3)
    draw.text((105, 202), "Sample", font=fixed, fill="#17354d")
    draw.line((250, 218, 510, 218), fill="#b32b35", width=5)
    draw.polygon([(510, 205), (535, 218), (510, 231)], fill="#b32b35")
    source = input_dir / "source.png"
    image.save(source, "PNG")
    contract = {
        "type": "object",
        "properties": {
            "case_id": {"type":"string", "const":"SYNTH-MINIMAL-EN"},
            "output_image": {"type":"string"}, "label_audit": {"type":"string"},
            "status": {"type":"string", "enum":["needs_review","pass","fail"]},
            "sources": {"type":"array"}, "uncertainty": {"type":"array"},
            "change_records": {"type":"array"},
        },
        "required": ["case_id","output_image","label_audit","status"],
        "additionalProperties": False,
    }
    case = {
        "case_id":"SYNTH-MINIMAL-EN", "synthetic":True, "source_image":"source.png",
        "output":{"language_version":"en"},
        "labels":[{"label_id":"L01","object":"top title","original_text":"Difusion coefficent",
                   "target_text":"Diffusion coefficient"}],
        "output_contract":contract,
    }
    write_json(input_dir / "case.json", case)
    (input_dir / "task.md").write_text(
        "Minimal synthetic example. Change only L01; preserve the node and arrow. Output English only.\n",
        encoding="utf-8")
    plan = {
        "schema_version":"1.0", "case_id":"SYNTH-MINIMAL-EN", "source_image":"source.png",
        "source_sha256":hashlib.sha256(source.read_bytes()).hexdigest(),
        "language_version":"en", "language_version_raw":"en",
        "language_version_source":"case.json:/output/language_version",
        "defaults":{"font":font_path,"size":28,"min_size":16,"color":"#16232d",
                    "solid_fill":"#ffffff","allow_fallback":False},
        "protected_regions":[
            {"id":"fixed-node","kind":"node_and_unspecified_text","bbox":[45,165,245,270]},
            {"id":"fixed-arrow","kind":"arrow_and_endpoints","bbox":[240,195,545,240],"min_clearance":3},
        ],
        "labels":[{
            "label_id":"L01","object":"top title","original_text":"Difusion coefficent",
            "targets":{"en":"Diffusion coefficient"},"target_text":"Diffusion coefficient",
            "target_sources":{"en":"case.json:/labels/0/target_text"},
            "language_version":"en","layout_joiner":"",
            "lines":[{"text":"Diffusion coefficient","language":"en"}],
            "old_bbox":[30,25,350,85],"layout_box":[30,20,610,105],
            "align":"left","valign":"center","size":28,"min_size":16,
        }],
        "result_values":{"case_id":"@case_id","output_image":"@output_image",
                         "label_audit":"@label_audit","status":"@status",
                         "sources":"@sources","uncertainty":"@uncertainty","change_records":"@change_records"},
        "output":{"image":"edited.png"},
    }
    plan_path = work / "edit-plan.json"
    write_json(plan_path, plan)
    script = Path(__file__).resolve().parents[1] / "scripts/labelguard.py"
    commands = [
        [sys.executable,str(script),"inspect","--input-dir",str(input_dir),"--work",str(work)],
        [sys.executable,str(script),"render","--plan",str(plan_path),"--input-dir",str(input_dir),
         "--work",str(work),"--output-dir",str(output)],
    ]
    print("Synthetic example commands:")
    for command in commands:
        print(" ".join(command))
        if args.execute:
            subprocess.run(command, check=True)
    print("No independent visual review is synthesized; final status remains needs_review until a real review.")


if __name__ == "__main__":
    main()
