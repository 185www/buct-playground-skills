#!/usr/bin/env python3
"""Pixel-diff matching full-page PNG renders; semantic review remains separate."""
import argparse
import json
import re
from pathlib import Path
from PIL import Image, ImageChops, ImageStat


def page_no(path):
    m = re.search(r"(\d+)$", path.stem)
    return int(m.group(1)) if m else -1


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--before", required=True)
    p.add_argument("--after", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--targets", type=int, nargs="*", default=[])
    p.add_argument("--image-dir")
    a = p.parse_args()
    before = {page_no(x): x for x in Path(a.before).glob("*.png")}
    after = {page_no(x): x for x in Path(a.after).glob("*.png")}
    if set(before) != set(after) or -1 in before or -1 in after:
        raise SystemExit("Page PNG sets differ or filenames lack numeric suffixes")
    image_dir = Path(a.image_dir) if a.image_dir else None
    if image_dir:
        image_dir.mkdir(parents=True, exist_ok=True)
    pages = []
    for n in sorted(before):
        x, y = Image.open(before[n]).convert("RGB"), Image.open(after[n]).convert("RGB")
        if x.size != y.size:
            raise SystemExit(f"Page {n} dimensions differ")
        d = ImageChops.difference(x, y)
        # Count a pixel when any RGB channel differs; never round through luminance.
        red, green, blue = d.split()
        channel_max = ImageChops.lighter(ImageChops.lighter(red, green), blue)
        mask = channel_max.point(lambda v: 255 if v else 0)
        changed = mask.histogram()[255]
        ratio = changed / (x.size[0] * x.size[1])
        mean = sum(ImageStat.Stat(d).mean) / 3
        item = {"page": n, "before": before[n].name, "after": after[n].name,
                "changed_pixels": changed, "changed_fraction": ratio,
                "mean_absolute_rgb_difference": mean, "target": n in a.targets}
        pages.append(item)
        if image_dir and changed:
            # Amplify only the diagnostic diff, never either deliverable page.
            mask.save(image_dir / f"page-{n}-diff-mask.png")
    unexpected = [x["page"] for x in pages if not x["target"] and x["changed_pixels"]]
    missing_target = [x["page"] for x in pages if x["target"] and not x["changed_pixels"]]
    report = {"before": str(Path(a.before).resolve()), "after": str(Path(a.after).resolve()),
              "target_pages": a.targets, "pages": pages,
              "unexpected_non_target_render_changes": unexpected,
              "target_pages_without_render_change": missing_target,
              "non_target_render_stable": not unexpected,
              "note": "Pixel stability and visual differences do not certify scientific correctness."}
    out = Path(a.out); out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"pages": len(pages), "unexpected_non_target_render_changes": unexpected,
                      "target_pages_without_render_change": missing_target}))
    if unexpected:
        raise SystemExit(2)

if __name__ == "__main__":
    main()
