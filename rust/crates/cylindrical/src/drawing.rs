//! Left-to-right 2D cylindrical unrolling rendered via `layout-render` (SVG/PNG/PDF).

use std::collections::HashSet;
use std::path::Path;

use layout_render::{StrokeStyle, SvgDocument, TextStyle, write_svg_output};

use crate::error::CylindricalError;
use crate::pipeline::CylindricalPipelineResult;

const NODE_RADIUS_PT: f64 = 12.0;
const DUMMY_HALF_PT: f64 = 2.8;
const SURROUNDING_ALPHA: f64 = 0.32;
const MAX_WIDTH_PT: f64 = 840.0;
const MAX_HEIGHT_PT: f64 = 560.0;

/// Options controlling cylindrical SVG/PNG/PDF rendering.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct CylindricalDrawOptions {
    /// Whether to draw dummy vertices as small squares.
    pub draw_dummy_nodes: bool,
    /// Whether to render faded periodic copies left and right of the fundamental domain.
    pub tile_surroundings: bool,
    /// Whether to show `L0`, `L1`, ... guide labels.
    pub show_layer_labels: bool,
    /// Whether to draw vertex labels and blue-filled circles (set `false` for compact white-circle panels).
    pub show_node_labels: bool,
    /// Optional fraction of period width shown as left/right faded tiles (default `0.5`).
    pub tile_pad_fraction: Option<f64>,
    /// Optional target panel size `(width_pt, height_pt)` for 1:1 paper-figure rendering.
    pub target_box_pt: Option<(f64, f64)>,
    /// Optional y/x aspect factor in paper-panel mode (e.g. `0.35` gives `~2.85d` horizontal layer pitch).
    pub aspect_ratio: Option<f64>,
    /// Optional vertex circle radius in points (paper-panel mode).
    pub node_radius_pt: Option<f64>,
    /// Optional edge stroke width in points (paper-panel mode).
    pub edge_width_pt: Option<f64>,
    /// Optional arrowhead scale in points matching matplotlib `mutation_scale` (paper-panel mode).
    pub arrow_scale_pt: Option<f64>,
    /// Whether to draw dashed vertical seam lines around the fundamental domain.
    pub show_seam_frame: bool,
    /// Whether to draw vertical layer guides as thin solid lines instead of dashed lines.
    pub solid_guides: bool,
    /// Horizontal spacing between adjacent layers in model coordinates.
    pub layer_gap: f64,
    /// Rasterization DPI when saving PNG files.
    pub dpi: f32,
}

impl Default for CylindricalDrawOptions {
    fn default() -> Self {
        Self {
            draw_dummy_nodes: false,
            tile_surroundings: false,
            show_layer_labels: true,
            show_node_labels: true,
            tile_pad_fraction: None,
            target_box_pt: None,
            aspect_ratio: None,
            node_radius_pt: None,
            edge_width_pt: None,
            arrow_scale_pt: None,
            show_seam_frame: true,
            solid_guides: false,
            layer_gap: 1.0,
            dpi: 180.0,
        }
    }
}

/// Build an SVG 1.1 document showing the cylindrical 2D unrolling.
#[must_use]
pub fn render_cylindrical_svg(
    result: &CylindricalPipelineResult,
    options: &CylindricalDrawOptions,
) -> String {
    let sub = &result.subdivided;
    let coords = &result.coordinates;
    let k = sub.layer_count.max(1);
    let layer_gap = options.layer_gap;
    let period_x = k as f64 * layer_gap;
    let left_seam = -0.5 * layer_gap;
    let right_seam = left_seam + period_x;
    let min_y = coords.min_y;
    let max_y = coords.max_y;
    let span_y = (max_y - min_y).max(1.0);

    let is_paper = options.target_box_pt.is_some();
    let margin_x = if is_paper {
        0.15 * layer_gap
    } else {
        0.45 * layer_gap
    };
    let margin_y = if is_paper {
        0.35_f64.max(0.06 * span_y)
    } else {
        0.65
    };
    let (x_lo, x_hi) = if options.tile_surroundings {
        let pad_frac = options.tile_pad_fraction.unwrap_or(0.5).clamp(0.05, 1.0);
        let pad = pad_frac * period_x;
        (left_seam - pad, right_seam + pad)
    } else {
        (left_seam - margin_x, right_seam + margin_x)
    };
    let y_lo = min_y - margin_y;
    let y_hi = max_y + margin_y;

    let width_units = (x_hi - x_lo).max(1.0);
    let height_units = (y_hi - y_lo).max(1.0);
    let (scale_x, scale_y, pad_pt) = if let Some((box_w, box_h)) = options.target_box_pt {
        let aspect = options.aspect_ratio.unwrap_or(1.0).max(0.05);
        let sx = (box_w / width_units).min(box_h / (height_units * aspect));
        (sx, sx * aspect, 0.0)
    } else {
        let s = (MAX_WIDTH_PT / width_units)
            .min(MAX_HEIGHT_PT / height_units)
            .clamp(24.0, 54.0);
        (s, s, 16.0)
    };
    let scale = scale_x;
    let svg_w = width_units * scale_x + 2.0 * pad_pt;
    let svg_h = height_units * scale_y + 2.0 * pad_pt;

    let to_svg = |(mx, my): (f64, f64)| -> (f64, f64) {
        (
            pad_pt + (mx - x_lo) * scale_x,
            pad_pt + (my - y_lo) * scale_y,
        )
    };

    let mut doc = SvgDocument::new(svg_w, svg_h).with_background("#ffffff");
    let (clip_x, clip_y) = to_svg((x_lo, y_lo));
    doc.add_clip_rect(
        "cyl_canvas",
        clip_x,
        clip_y,
        width_units * scale_x,
        height_units * scale_y,
    );

    doc.begin_group(Some("cyl_root"), Some("cyl_canvas"), None);

    // Subtle gray background for periodic surrounding strips.
    if options.tile_surroundings {
        if is_paper {
            let (bx, by) = to_svg((x_lo, y_lo));
            doc.add_rect(
                bx,
                by,
                width_units * scale_x,
                height_units * scale_y,
                Some("#f3f4f6"),
                None,
                None,
            );
            let (cx, cy) = to_svg((left_seam, y_lo));
            doc.add_rect(
                cx,
                cy,
                period_x * scale_x,
                height_units * scale_y,
                Some("#ffffff"),
                None,
                None,
            );
        } else {
            let band_top = min_y - 0.38;
            let band_bot = max_y + 0.38;
            let band_h = (band_bot - band_top) * scale_y;
            let (lx, ly) = to_svg((x_lo, band_top));
            doc.add_rect(
                lx,
                ly,
                (left_seam - x_lo) * scale_x,
                band_h,
                Some("#e8e8e8"),
                None,
                None,
            );
            let (rx, ry) = to_svg((right_seam, band_top));
            doc.add_rect(
                rx,
                ry,
                (x_hi - right_seam) * scale_x,
                band_h,
                Some("#e8e8e8"),
                None,
                None,
            );
        }
    }

    // Layer guide lines and labels.
    let guide_offsets: &[f64] = if options.tile_surroundings && !is_paper {
        &[-period_x, 0.0, period_x]
    } else {
        &[0.0]
    };
    let guide_stroke = if options.solid_guides || is_paper {
        StrokeStyle::solid("#e5e7eb", 0.5)
    } else {
        StrokeStyle::dashed("#d0d7de", 0.85, "3,3")
    };
    let layer_label_style = TextStyle {
        font_size: 8.5,
        fill: "#57606a".to_string(),
        anchor: "middle",
        weight: "normal",
        font_family: "sans-serif",
    };
    let (guide_top, guide_bot) = if is_paper {
        (y_lo, y_hi)
    } else {
        (min_y - 0.35, max_y + 0.35)
    };
    for &ox in guide_offsets {
        let alpha = if ox == 0.0 { 1.0 } else { SURROUNDING_ALPHA };
        doc.begin_group(None, None, if alpha < 1.0 { Some(alpha) } else { None });
        for layer in 0..k {
            let lx = layer as f64 * layer_gap + ox;
            if lx < x_lo || lx > x_hi {
                continue;
            }
            doc.add_line(
                to_svg((lx, guide_top)),
                to_svg((lx, guide_bot)),
                &guide_stroke,
            );
            if options.show_layer_labels && !is_paper {
                let (tx, ty) = to_svg((lx, min_y - 0.48));
                doc.add_text(tx, ty, &format!("L{layer}"), &layer_label_style);
            }
        }
        doc.end_group();
    }

    // Periodic left and right seam lines.
    if options.show_seam_frame {
        let seam_stroke = StrokeStyle::dashed("#8c959f", 1.2, "4,3");
        for seam_x in [left_seam, right_seam] {
            doc.add_line(
                to_svg((seam_x, min_y - 0.38)),
                to_svg((seam_x, max_y + 0.38)),
                &seam_stroke,
            );
        }
    }

    let node_r = if let Some(r) = options.node_radius_pt {
        r
    } else if options.show_node_labels {
        (NODE_RADIUS_PT * (scale / 48.0)).clamp(6.5, 13.0)
    } else {
        (8.0 * (scale / 48.0)).clamp(4.5, 8.0)
    };
    let (arrow_len, arrow_w) = if let Some(a_scale) = options.arrow_scale_pt {
        (0.62 * a_scale, 0.50 * a_scale)
    } else if is_paper {
        (0.62 * 6.4, 0.50 * 6.4)
    } else {
        (
            (7.5 * (scale / 48.0)).clamp(4.5, 8.5),
            (4.8 * (scale / 48.0)).clamp(3.0, 5.5),
        )
    };
    let edge_w = options
        .edge_width_pt
        .unwrap_or(if options.show_node_labels { 1.1 } else { 1.2 });
    let main_edge = if is_paper {
        StrokeStyle::solid("#333333", edge_w).with_opacity(0.88)
    } else {
        StrokeStyle::solid(
            if options.show_node_labels {
                "#333333"
            } else {
                "#222222"
            },
            edge_w,
        )
    };
    let copy_edge = if is_paper {
        StrokeStyle::solid("#64748b", edge_w).with_opacity(0.28)
    } else {
        StrokeStyle::solid("#7a828c", 1.0).with_opacity(SURROUNDING_ALPHA)
    };

    let terminal_segments: HashSet<(usize, usize)> = sub
        .edge_paths
        .iter()
        .filter(|path| path.len() >= 2)
        .map(|path| (path[path.len() - 2], path[path.len() - 1]))
        .collect();

    for &(u, v) in &sub.segments {
        let pu = coords.positions[u];
        let pv = coords.positions[v];
        let lu = sub.node_to_layer[u];
        let lv = sub.node_to_layer[v];
        let wraps = k > 1 && lu == k - 1 && lv == 0;
        let is_term = terminal_segments.contains(&(u, v));
        let shrink = if is_term {
            if is_paper {
                node_r * 0.90
            } else {
                node_r + 1.0
            }
        } else {
            0.0
        };

        if !wraps {
            draw_seg(
                &mut doc,
                to_svg(pu),
                to_svg(pv),
                &main_edge,
                is_term,
                arrow_len,
                arrow_w,
                shrink,
            );
            if options.tile_surroundings {
                for ox in [-period_x, period_x] {
                    let a = (pu.0 + ox, pu.1);
                    let b = (pv.0 + ox, pv.1);
                    if a.0.max(b.0) < x_lo || a.0.min(b.0) > x_hi {
                        continue;
                    }
                    draw_seg(
                        &mut doc,
                        to_svg(a),
                        to_svg(b),
                        &copy_edge,
                        is_term,
                        arrow_len,
                        arrow_w,
                        shrink,
                    );
                }
            }
        } else {
            let dx = (pv.0 + period_x) - pu.0;
            let t = if dx.abs() > 1e-12 {
                (right_seam - pu.0) / dx
            } else {
                0.5
            };
            let y_seam = pu.1 + t * (pv.1 - pu.1);

            draw_seg(
                &mut doc,
                to_svg(pu),
                to_svg((right_seam, y_seam)),
                &main_edge,
                false,
                arrow_len,
                arrow_w,
                0.0,
            );
            draw_seg(
                &mut doc,
                to_svg((left_seam, y_seam)),
                to_svg(pv),
                &main_edge,
                is_term,
                arrow_len,
                arrow_w,
                shrink,
            );

            if options.tile_surroundings {
                draw_seg(
                    &mut doc,
                    to_svg((pu.0 - period_x, pu.1)),
                    to_svg((left_seam, y_seam)),
                    &copy_edge,
                    false,
                    arrow_len,
                    arrow_w,
                    0.0,
                );
                draw_seg(
                    &mut doc,
                    to_svg((right_seam, y_seam)),
                    to_svg((pv.0 + period_x, pv.1)),
                    &copy_edge,
                    is_term,
                    arrow_len,
                    arrow_w,
                    shrink,
                );
            }
        }
    }

    let font_size = if span_y < 30.0 {
        (9.5 * (scale / 48.0)).clamp(6.5, 10.0)
    } else {
        7.0
    };

    // Surrounding copy nodes.
    if options.tile_surroundings {
        let copy_stroke = StrokeStyle::solid(
            if is_paper { "#94a3b8" } else { "#adb5bd" },
            if is_paper { 0.75 } else { 1.0 },
        );
        let copy_label = TextStyle {
            font_size,
            fill: "#57606a".to_string(),
            ..TextStyle::default()
        };
        let copy_alpha = if is_paper { 0.30 } else { SURROUNDING_ALPHA };
        for ox in [-period_x, period_x] {
            doc.begin_group(None, None, Some(copy_alpha));
            for (v, &(mx, my)) in coords.positions.iter().enumerate().take(sub.original_count) {
                let sx = mx + ox;
                if sx < x_lo || sx > x_hi {
                    continue;
                }
                let (cx, cy) = to_svg((sx, my));
                let copy_fill = if is_paper {
                    "#e2e8f0"
                } else if options.show_node_labels {
                    "#eceff2"
                } else {
                    "#f4f4f4"
                };
                doc.add_circle(cx, cy, node_r, Some(copy_fill), Some(&copy_stroke));
                if options.show_node_labels {
                    doc.add_text(cx, cy, &result.graph.label(v).to_string(), &copy_label);
                }
            }
            if options.draw_dummy_nodes {
                let d_stroke = StrokeStyle::solid("#adb5bd", 0.8);
                for &(mx, my) in coords
                    .positions
                    .iter()
                    .take(sub.total_nodes)
                    .skip(sub.original_count)
                {
                    let sx = mx + ox;
                    if sx < x_lo || sx > x_hi {
                        continue;
                    }
                    let (cx, cy) = to_svg((sx, my));
                    doc.add_rect(
                        cx - DUMMY_HALF_PT,
                        cy - DUMMY_HALF_PT,
                        2.0 * DUMMY_HALF_PT,
                        2.0 * DUMMY_HALF_PT,
                        Some("#ffffff"),
                        Some(&d_stroke),
                        None,
                    );
                }
            }
            doc.end_group();
        }
    }

    // Main domain original nodes.
    let node_fill = if options.show_node_labels {
        "#e8f1fa"
    } else {
        "#ffffff"
    };
    let node_stroke = StrokeStyle::solid(
        if is_paper {
            "#1f2937"
        } else if options.show_node_labels {
            "#2b5c8f"
        } else {
            "#222222"
        },
        if is_paper { 0.75 } else { 1.1 },
    );
    let label_style = TextStyle {
        font_size,
        fill: "#1f2328".to_string(),
        ..TextStyle::default()
    };
    for (v, &pos) in coords.positions.iter().enumerate().take(sub.original_count) {
        let (cx, cy) = to_svg(pos);
        doc.add_circle(cx, cy, node_r, Some(node_fill), Some(&node_stroke));
        if options.show_node_labels {
            doc.add_text(cx, cy, &result.graph.label(v).to_string(), &label_style);
        }
    }

    if options.draw_dummy_nodes {
        let d_stroke = StrokeStyle::solid("#6e7781", 0.8);
        for &pos in coords
            .positions
            .iter()
            .take(sub.total_nodes)
            .skip(sub.original_count)
        {
            let (cx, cy) = to_svg(pos);
            doc.add_rect(
                cx - DUMMY_HALF_PT,
                cy - DUMMY_HALF_PT,
                2.0 * DUMMY_HALF_PT,
                2.0 * DUMMY_HALF_PT,
                Some("#ffffff"),
                Some(&d_stroke),
                None,
            );
        }
    }

    doc.end_group();
    doc.to_svg_string()
}

#[allow(clippy::too_many_arguments)]
fn draw_seg(
    doc: &mut SvgDocument,
    p0: (f64, f64),
    p1: (f64, f64),
    stroke: &StrokeStyle,
    with_arrow: bool,
    arrow_len: f64,
    arrow_w: f64,
    shrink: f64,
) {
    if with_arrow {
        doc.add_arrow_segment(p0, p1, stroke, arrow_len, arrow_w, shrink);
    } else {
        doc.add_line(p0, p1, stroke);
    }
}

/// Render a cylindrical layout directly to `.svg`, `.png`, or `.pdf`.
///
/// # Errors
///
/// Returns [`CylindricalError::Render`] if rendering or writing fails.
pub fn draw_cylindrical_to_path(
    result: &CylindricalPipelineResult,
    path: &Path,
    options: &CylindricalDrawOptions,
) -> Result<(), CylindricalError> {
    let svg = render_cylindrical_svg(result, options);
    write_svg_output(&svg, path, options.dpi)?;
    Ok(())
}
