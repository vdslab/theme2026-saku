"""Compose experiment figures from the same tiled images as the torus CLI."""

from dataclasses import replace

from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.font_manager import FontProperties
from PIL import Image

from torus_layout.drawing import DrawingOptions, create_context_image
from torus_layout.domain import vertical_bounds


def torus_panel(graph, crossing, coordinates, *, options=None, inches_per_unit=None):
    options = options or DrawingOptions(dpi=160)
    if inches_per_unit is not None:
        width = len(graph.layers)
        ymin, ymax = vertical_bounds(
            coordinates.period, max(map(len, graph.layers.values()))
        )
        options = replace(
            options, figsize=(width * inches_per_unit, (ymax - ymin) * inches_per_unit)
        )
    return create_context_image(graph, crossing, coordinates, options=options)


def show_panel(ax, image, title):
    ax.imshow(image, interpolation="antialiased")
    ax.set_axis_off()
    ax.set_title(title)


def load_panel(path):
    with Image.open(path) as image:
        white = Image.new("RGBA", image.size, "white")
        return Image.alpha_composite(white, image.convert("RGBA")).convert("RGB")


def save_comparison(path, panels, *, title=None, vertical=False, also=()):
    """Lay out whole panels at a shared pixel scale, accounting for titles."""
    dpi = 160
    sizes = [image.size for image, _ in panels]
    gap, margin = 18, 12
    fig = Figure(dpi=dpi, facecolor="white")
    renderer = FigureCanvasAgg(fig).get_renderer()
    label_font = FontProperties(size=8)
    title_font = FontProperties(size=12)
    panel_widths = []
    for (w, _), (_, label) in zip(sizes, panels, strict=True):
        text_width = max(
            renderer.get_text_width_height_descent(line, label_font, False)[0]
            for line in label.split("\n")
        )
        panel_widths.append(max(w, int(text_width + 2 * margin)))
    caption = 73
    header = 34 if title else 0
    if vertical:
        width = max(panel_widths)
        height = sum(h + caption for _, h in sizes) + gap * (len(sizes) - 1)
    else:
        width = sum(panel_widths) + gap * (len(sizes) - 1)
        height = max(h for _, h in sizes) + caption
    if title:
        title_width, _, _ = renderer.get_text_width_height_descent(
            title, title_font, False
        )
        width = max(width, int(title_width))
    width += 2 * margin
    height += 2 * margin + header
    fig.set_size_inches(width / dpi, height / dpi)
    if title:
        fig.text(
            0.5,
            1 - margin / height,
            title,
            ha="center",
            va="top",
            fontproperties=title_font,
        )
    left = (width - sum(panel_widths) - gap * (len(sizes) - 1)) / 2
    top = height - margin - header
    for (image, label), (w, h), column in zip(panels, sizes, panel_widths, strict=True):
        x = (width - w) / 2 if vertical else left + (column - w) / 2
        y = top - caption - h
        fig.text(
            (x + w / 2) / width,
            (top - 4) / height,
            label,
            ha="center",
            va="top",
            fontproperties=label_font,
        )
        fig.figimage(image, xo=round(x), yo=round(y), origin="upper")
        if vertical:
            top = y - gap
        else:
            left += column + gap
    for destination in (path, *also):
        fig.savefig(destination, dpi=dpi, facecolor="white")
