"""Compose paired figures from saved real-graph benchmark drawings."""

import argparse
import csv
from pathlib import Path

from matplotlib.font_manager import FontProperties, findfont
from PIL import Image, ImageDraw, ImageFont, ImageOps

GROUPS = {
    "cyclic_examples": (
        ("iscas89_circuits-s27", "ISCAS'89 s27"),
        ("student_government-ask-recall", "Student Government / ask-recall"),
        ("bank_wiring_room-rdhlp", "Bank Wiring Room / help"),
        ("mcgrew_preschool-none", "McGrew preschool"),
    ),
    "quality_limits": (
        ("dutch_classrooms-school3-w1", "Dutch classrooms / school 3, wave 1"),
        ("aquanet-arctic-seas", "AquaNet / Arctic seas"),
        ("itc99-b02-opt", "ITC'99 b02 optimized"),
        ("dutch_classrooms-school9-w2", "Dutch classrooms / school 9, wave 2"),
    ),
    "dag_controls": (
        ("north-g-20-45", "AT&T / North g.20.45"),
        ("gallery-pprof", "Graphviz Gallery / gzip CPU profile"),
    ),
}


def image_panel(path, *, context):
    with Image.open(path) as file:
        graphic = file.convert("RGB")
    if context:
        width, height = graphic.size
        # The renderer gives the center tile half the image in each direction.
        graphic = graphic.crop(
            (width // 6, height // 6, width - width // 6, height - height // 6)
        )
    ratio = min(670 / graphic.width, 420 / graphic.height)
    return graphic.resize(
        (round(graphic.width * ratio), round(graphic.height * ratio)),
        Image.Resampling.LANCZOS,
    )


def comparison(output, name, cases, report):
    normal = findfont(FontProperties(family="DejaVu Sans"))
    bold = findfont(FontProperties(family="DejaVu Sans", weight="bold"))
    font = ImageFont.truetype(normal, 20)
    feature = ImageFont.truetype(bold, 24)
    panels = []
    size = 26
    for key, title in cases:
        row = report[key]
        torus = image_panel(output / "cases" / f"{key}_torus.png", context=True)
        dot = image_panel(output / "cases" / f"{key}_dot.png", context=False)
        height = max(torus.height, dot.height)
        panels.append((row, title, torus, dot, height))
        size += height + 114
    canvas = Image.new("RGB", (1440, size), "white")
    draw = ImageDraw.Draw(canvas)
    top = 20
    for row, title, torus, dot, height in panels:
        draw.text(
            (22, top),
            f"{title}   {row['n']} nodes / {row['m']} arcs",
            font=feature,
            fill="#101828",
        )
        captions = (
            f"Torus  |  {row['torus_geometric_crossings']} crossings"
            f" · {row['torus_x_seam_edges']}/{row['torus_y_seam_edges']} x/y seam arcs",
            f"Graphviz dot  |  {row['dot_geometric_crossings']} crossings"
            f" · {row['dot_reverse_direction_edges']} backward arcs",
        )
        for x, graphic, caption in zip((22, 735), (torus, dot), captions, strict=True):
            draw.text((x, top + 40), caption, font=font, fill="#344054")
            canvas.paste(
                graphic,
                (
                    x + (680 - graphic.width) // 2,
                    top + 71 + (height - graphic.height) // 2,
                ),
            )
        top += height + 92
        draw.line((22, top, 1418, top), fill="#e4e7ec", width=1)
        top += 22
    ImageOps.expand(canvas, border=1, fill="#e4e7ec").save(
        output / f"{name}.png", optimize=True
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    with (args.output / "scores.csv").open() as stream:
        report = {r["id"]: r for r in csv.DictReader(stream)}
    for name, cases in GROUPS.items():
        comparison(args.output, name, cases, report)


if __name__ == "__main__":
    main()
