//! Pure-Rust flat-torus 2D unrolling rendered via `layout-render` (SVG/PNG/PDF).
//!
//! Supports both the single fundamental domain and vector-native 8-direction periodic tiling
//! with vertical dashed and horizontal dotted seam boundaries.

use std::path::Path;

use layout_render::{StrokeStyle, SvgDocument, TextStyle, write_svg_output};

use crate::coordinates::CoordinateResult;
use crate::crossing::CrossingResult;
use crate::domain::vertical_bounds;
use crate::error::ToroidalError;
use crate::subdivision::SubdividedGraph;

const DEFAULT_NODE_DIAMETER_IN: f64 = 0.42;
const NODE_OUTLINE_PT: f64 = 1.0;
const DUMMY_RADIUS_PT: f64 = 2.98;
const DUMMY_OUTLINE_PT: f64 = 0.35;
const EDGE_COLOR: &str = "#333333";
const FADED_EDGE_COLOR: &str = "#666666";
const SURROUNDING_BG: &str = "#e8e8e8";
const SURROUNDING_ALPHA: f64 = 0.35;
const FONT_SIZE_PT: f64 = 10.0;
const EDGE_WIDTH_PT: f64 = 1.0;

/// Options controlling flat-torus SVG/PNG/PDF rendering.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct ToroidalDrawOptions {
    /// Whether to draw dummy vertices as small gray circles.
    pub draw_dummy_nodes: bool,
    /// Whether to surround the fundamental domain with 8 faded periodic copies.
    pub tile_surroundings: bool,
    /// Whether to draw `L0`, `L1`, ... layer labels (plain mode only).
    pub show_layer_labels: bool,
    /// Whether to render vertex labels and blue-filled circles (set `false` for compact white-circle panels).
    pub show_node_labels: bool,
    /// Optional fraction of domain width/height shown as surrounding faded tiles (default `0.5`).
    pub tile_pad_fraction: Option<f64>,
    /// Optional target panel size `(width_pt, height_pt)` for 1:1 paper-figure rendering.
    /// When set, draws at exact final point scale using the publication palette (`#F3F4F6` tiles, `#E5E7EB` guides).
    pub target_box_pt: Option<(f64, f64)>,
    /// Optional y/x aspect factor in paper-panel mode (e.g. `0.35` gives `~2.85d` horizontal layer pitch).
    pub aspect_ratio: Option<f64>,
    /// Optional horizontal tile padding fraction overriding `tile_pad_fraction`.
    pub tile_pad_x_fraction: Option<f64>,
    /// Optional vertical tile padding fraction overriding `tile_pad_fraction`.
    pub tile_pad_y_fraction: Option<f64>,
    /// Optional vertex circle radius in points (paper-panel mode).
    pub node_radius_pt: Option<f64>,
    /// Optional edge stroke width in points (paper-panel mode).
    pub edge_width_pt: Option<f64>,
    /// Optional arrowhead scale in points matching matplotlib `mutation_scale` (paper-panel mode).
    pub arrow_scale_pt: Option<f64>,
    /// Whether to draw the dashed/dotted seam rectangle around the fundamental domain.
    pub show_seam_frame: bool,
    /// Whether to draw vertical layer guides as thin solid lines instead of dashed lines.
    pub solid_guides: bool,
    /// Rasterization DPI when saving PNG output.
    pub dpi: f32,
}

impl Default for ToroidalDrawOptions {
    fn default() -> Self {
        Self {
            draw_dummy_nodes: false,
            tile_surroundings: false,
            show_layer_labels: true,
            show_node_labels: true,
            tile_pad_fraction: None,
            target_box_pt: None,
            aspect_ratio: None,
            tile_pad_x_fraction: None,
            tile_pad_y_fraction: None,
            node_radius_pt: None,
            edge_width_pt: None,
            arrow_scale_pt: None,
            show_seam_frame: true,
            solid_guides: false,
            dpi: 180.0,
        }
    }
}

fn axis_crossing_times(start: f64, end: f64, minimum: f64, period: f64) -> Vec<f64> {
    let delta = end - start;
    if delta.abs() <= 1e-15 {
        return Vec::new();
    }
    let lower = start.min(end);
    let upper = start.max(end);
    let first_idx = ((lower - minimum) / period).floor() as i64 + 1;
    let last_idx = ((upper - minimum) / period).ceil() as i64 - 1;
    let mut times = Vec::new();
    for idx in first_idx..=last_idx {
        let boundary = minimum + idx as f64 * period;
        let t = (boundary - start) / delta;
        if t > 0.0 && t < 1.0 {
            times.push(t);
        }
    }
    times
}

/// Split a straight universal-cover segment into fundamental-domain segments.
///
/// Mirrors `torus_layout.drawing.geometry.periodic_edge_segments`.
#[allow(clippy::too_many_arguments)]
#[must_use]
pub fn periodic_edge_segments(
    start: (f64, f64),
    end: (f64, f64),
    x_min: f64,
    x_max: f64,
    y_min: f64,
    y_max: f64,
    horizontal_winding: i32,
    vertical_winding: i32,
) -> Vec<((f64, f64), (f64, f64))> {
    let width = x_max - x_min;
    let height = y_max - y_min;
    let lifted_end = (
        end.0 + f64::from(horizontal_winding) * width,
        end.1 + f64::from(vertical_winding) * height,
    );

    let mut times = vec![0.0, 1.0];
    times.extend(axis_crossing_times(start.0, lifted_end.0, x_min, width));
    times.extend(axis_crossing_times(start.1, lifted_end.1, y_min, height));
    times.sort_by(f64::total_cmp);

    let mut unique: Vec<f64> = Vec::with_capacity(times.len());
    for t in times {
        if unique.last().is_none_or(|&prev| (t - prev).abs() > 1e-12) {
            unique.push(t);
        }
    }

    let dx = lifted_end.0 - start.0;
    let dy = lifted_end.1 - start.1;
    let mut segments = Vec::with_capacity(unique.len().saturating_sub(1));
    for pair in unique.windows(2) {
        let lt = pair[0];
        let rt = pair[1];
        let mt = 0.5 * (lt + rt);
        let mx = start.0 + mt * dx;
        let my = start.1 + mt * dy;
        let x_tile = ((mx - x_min) / width).floor();
        let y_tile = ((my - y_min) / height).floor();
        let a = (
            start.0 + lt * dx - x_tile * width,
            start.1 + lt * dy - y_tile * height,
        );
        let b = (
            start.0 + rt * dx - x_tile * width,
            start.1 + rt * dy - y_tile * height,
        );
        segments.push((a, b));
    }
    segments
}

fn fit_marker_margins(lower: f64, upper: f64, ranges: &[(f64, f64, f64)]) -> (f64, f64) {
    let span = upper - lower;
    let mut scale = 1.0f64;
    for &(first, _, start_margin) in ranges {
        for &(_, last, end_margin) in ranges {
            if last > first {
                scale = scale.min((span - start_margin - end_margin) / (last - first));
            }
        }
    }
    let mut earliest = f64::NEG_INFINITY;
    let mut latest = f64::INFINITY;
    for &(first, last, margin) in ranges {
        earliest = earliest.max(margin - scale * (first - lower));
        latest = latest.min(span - margin - scale * (last - lower));
    }
    let shift = earliest.max(latest.min(0.0)) + (1.0 - scale) * lower;
    (scale, shift)
}

fn min_vertical_gap(
    sub: &SubdividedGraph,
    positions: &[(f64, f64)],
    y_span: f64,
    draw_dummy_nodes: bool,
) -> f64 {
    let mut by_layer: std::collections::BTreeMap<i64, Vec<f64>> = std::collections::BTreeMap::new();
    for (node, &(x, y)) in positions.iter().enumerate() {
        if !draw_dummy_nodes && sub.is_dummy(node) {
            continue;
        }
        let key = (x * 1_000_000.0).round() as i64;
        by_layer.entry(key).or_default().push(y);
    }

    let mut min_gap = if y_span > 0.0 { y_span } else { 1.0 };
    let mut found = false;
    for ys in by_layer.values_mut() {
        if ys.len() < 2 {
            continue;
        }
        ys.sort_by(f64::total_cmp);
        for w in ys.windows(2) {
            let g = w[1] - w[0];
            if g > 0.0 {
                min_gap = min_gap.min(g);
                found = true;
            }
        }
        let wrap = y_span - (ys[ys.len() - 1] - ys[0]);
        if wrap > 0.0 {
            min_gap = min_gap.min(wrap);
            found = true;
        }
    }
    if found { min_gap } else { 1.0 }
}

fn paper_figure_size_pt(
    num_layers: usize,
    y_span: f64,
    min_y_gap: f64,
    node_diameter_in: f64,
) -> (f64, f64) {
    let min_unit_x = 1.05f64.max(node_diameter_in * 2.75);
    let min_unit_y = 0.67f64.max(node_diameter_in * 1.59) / min_y_gap.max(0.25);
    let width_in = 3.4f64.max(num_layers as f64 * min_unit_x);
    let height_in = 2.4f64.max(y_span * min_unit_y);
    (width_in * 72.0, height_in * 72.0)
}

#[allow(clippy::too_many_arguments)]
fn draw_domain_contents(
    doc: &mut SvgDocument,
    sub: &SubdividedGraph,
    crossing: &CrossingResult,
    positions: &[(f64, f64)],
    layer_xs: &[f64],
    x_min: f64,
    x_max: f64,
    y_min: f64,
    y_max: f64,
    origin_x: f64,
    origin_y: f64,
    dom_w: f64,
    dom_h: f64,
    options: &ToroidalDrawOptions,
    node_r: f64,
    faded: bool,
) {
    let sx = |mx: f64| origin_x + (mx - x_min) / (x_max - x_min) * dom_w;
    let sy = |my: f64| origin_y + (my - y_min) / (y_max - y_min) * dom_h;

    let is_paper = options.target_box_pt.is_some();
    if !is_paper || !faded {
        let guide_stroke = if options.solid_guides || is_paper {
            StrokeStyle::solid("#e5e7eb", 0.5)
        } else {
            StrokeStyle::dashed(if faded { "#b0b0b0" } else { "#c7c7c7" }, 0.8, "2,3")
        };
        for &lx in layer_xs {
            let px = sx(lx);
            doc.add_line((px, origin_y), (px, origin_y + dom_h), &guide_stroke);
        }
    }

    let edge_w = options
        .edge_width_pt
        .unwrap_or(if options.show_node_labels {
            EDGE_WIDTH_PT
        } else {
            1.45
        });
    let edge_color = if is_paper {
        if faded { "#64748b" } else { "#333333" }
    } else if faded {
        FADED_EDGE_COLOR
    } else if options.show_node_labels {
        EDGE_COLOR
    } else {
        "#222222"
    };
    let mut edge_stroke = StrokeStyle::solid(edge_color, edge_w);
    if is_paper && !faded {
        edge_stroke = edge_stroke.with_opacity(0.88);
    }
    let arrow_fill = edge_color;
    let arrow_opacity = if is_paper && !faded { Some(0.88) } else { None };

    let node_shrink = |node: usize| -> f64 {
        if sub.is_dummy(node) {
            if options.draw_dummy_nodes {
                DUMMY_RADIUS_PT + 0.8
            } else {
                0.0
            }
        } else if is_paper {
            node_r * 0.90
        } else {
            node_r + 0.8
        }
    };

    for (eid, &(u, v)) in sub.edges.iter().enumerate() {
        let h_wind = i32::from(sub.torus_flags[eid]);
        let v_wind = crossing.winding[eid];
        let segments = periodic_edge_segments(
            positions[u],
            positions[v],
            x_min,
            x_max,
            y_min,
            y_max,
            h_wind,
            v_wind,
        );
        let seg_count = segments.len();
        for (idx, (a, b)) in segments.into_iter().enumerate() {
            let mut p0 = (sx(a.0), sy(a.1));
            let mut p1 = (sx(b.0), sy(b.1));
            let dx = p1.0 - p0.0;
            let dy = p1.1 - p0.1;
            let len = dx.hypot(dy);
            if len <= 1e-6 {
                continue;
            }
            let ux = dx / len;
            let uy = dy / len;
            let mut sa = if idx == 0 { node_shrink(u) } else { 0.0 };
            let mut sb = if idx == seg_count - 1 {
                node_shrink(v)
            } else {
                0.0
            };
            let st = sa + sb;
            if st > len / 2.0 {
                let ratio = len / (2.0 * st);
                sa *= ratio;
                sb *= ratio;
            }
            p0 = (p0.0 + ux * sa, p0.1 + uy * sa);
            p1 = (p1.0 - ux * sb, p1.1 - uy * sb);

            let is_arrow = idx == seg_count - 1 && !sub.is_dummy(v);
            if is_arrow {
                let rem = (len - sa - sb).max(0.0);
                let (arrow_len, arrow_hw, shaft_frac) =
                    if let Some(a_scale) = options.arrow_scale_pt {
                        ((rem * 0.85).min(0.62 * a_scale), 0.25 * a_scale, 0.72)
                    } else if is_paper {
                        ((rem * 0.85).min(0.62 * 6.4), 0.25 * 6.4, 0.72)
                    } else {
                        (
                            (rem * 0.7).clamp(0.0, 7.5),
                            (rem * 0.7).clamp(0.0, 7.5) * 0.42,
                            0.75,
                        )
                    };
                let shaft_end = (
                    p1.0 - ux * arrow_len * shaft_frac,
                    p1.1 - uy * arrow_len * shaft_frac,
                );
                doc.add_line(p0, shaft_end, &edge_stroke);
                if arrow_len > 0.4 {
                    let base = (p1.0 - ux * arrow_len, p1.1 - uy * arrow_len);
                    let nx = -uy;
                    let ny = ux;
                    let tri = [
                        p1,
                        (base.0 + nx * arrow_hw, base.1 + ny * arrow_hw),
                        (base.0 - nx * arrow_hw, base.1 - ny * arrow_hw),
                    ];
                    if arrow_opacity.is_some() {
                        doc.begin_group(None, None, arrow_opacity);
                        doc.add_polygon(&tri, Some(arrow_fill), None);
                        doc.end_group();
                    } else {
                        doc.add_polygon(&tri, Some(arrow_fill), None);
                    }
                }
            } else {
                doc.add_line(p0, p1, &edge_stroke);
            }
        }
    }

    let node_fill = if is_paper {
        if faded { "#e2e8f0" } else { "#ffffff" }
    } else if !options.show_node_labels {
        if faded { "#f4f4f4" } else { "#ffffff" }
    } else if faded {
        "#efefef"
    } else {
        "#e8f1fa"
    };
    let node_outline_color = if is_paper {
        if faded { "#94a3b8" } else { "#1f2937" }
    } else if !options.show_node_labels {
        if faded { "#888888" } else { "#222222" }
    } else if faded {
        "#7a7a7a"
    } else {
        "#2b5c8f"
    };
    let node_outline = StrokeStyle::solid(
        node_outline_color,
        if is_paper {
            0.75
        } else if options.show_node_labels {
            NODE_OUTLINE_PT
        } else {
            1.4
        },
    );
    let label_style = TextStyle {
        font_size: FONT_SIZE_PT,
        fill: if faded {
            "#444444".to_string()
        } else {
            "#111111".to_string()
        },
        anchor: "middle",
        weight: "normal",
        font_family: "sans-serif",
    };

    for node in 0..sub.original_node_count {
        let cx = sx(positions[node].0);
        let cy = sy(positions[node].1);
        doc.add_circle(cx, cy, node_r, Some(node_fill), Some(&node_outline));
        if options.show_node_labels {
            doc.add_text(cx, cy, &sub.original_labels[node].to_string(), &label_style);
        }
    }

    if options.draw_dummy_nodes {
        let dummy_fill = if faded { "#888888" } else { "#777777" };
        let dummy_outline = StrokeStyle::solid("#ffffff", DUMMY_OUTLINE_PT);
        for &(mx, my) in positions
            .iter()
            .take(sub.node_count)
            .skip(sub.original_node_count)
        {
            let cx = sx(mx);
            let cy = sy(my);
            doc.add_circle(
                cx,
                cy,
                DUMMY_RADIUS_PT,
                Some(dummy_fill),
                Some(&dummy_outline),
            );
        }
    }
}

fn draw_seam_frame(
    doc: &mut SvgDocument,
    left: f64,
    top: f64,
    width: f64,
    height: f64,
    color: &str,
    stroke_w: f64,
) {
    let v_seam = StrokeStyle::dashed(color, stroke_w, "5,3.5");
    let h_seam = StrokeStyle::dashed(color, stroke_w, "1.5,3");
    let right = left + width;
    let bottom = top + height;
    doc.add_line((left, top), (left, bottom), &v_seam);
    doc.add_line((right, top), (right, bottom), &v_seam);
    doc.add_line((left, top), (right, top), &h_seam);
    doc.add_line((left, bottom), (right, bottom), &h_seam);
}

/// Build an SVG 1.1 document showing the flat-torus 2D unrolling.
#[must_use]
pub fn render_toroidal_svg(
    sub: &SubdividedGraph,
    crossing: &CrossingResult,
    coords: &CoordinateResult,
    options: &ToroidalDrawOptions,
) -> String {
    let num_layers = sub.layer_count().max(1);
    let max_layer_size = sub.layers.iter().map(Vec::len).max().unwrap_or(1);
    let x_min = -0.5;
    let x_max = num_layers as f64 - 0.5;
    let (y_min, y_max) = vertical_bounds(coords.period, max_layer_size);
    let y_span = (y_max - y_min).max(1.0);

    if let Some((box_w, box_h)) = options.target_box_pt {
        let node_r = options.node_radius_pt.unwrap_or(2.0);
        let dom_units_x = (x_max - x_min).max(1.0);
        let dom_units_y = y_span;
        let aspect = options.aspect_ratio.unwrap_or(1.0).max(0.05);
        let base_pad = options
            .tile_pad_fraction
            .unwrap_or(1.0 / 3.0)
            .clamp(0.0, 1.0);
        let (pad_x_frac, pad_y_frac) = if options.tile_surroundings {
            (
                options
                    .tile_pad_x_fraction
                    .unwrap_or(base_pad)
                    .clamp(0.0, 1.0),
                options
                    .tile_pad_y_fraction
                    .unwrap_or(base_pad)
                    .clamp(0.0, 1.0),
            )
        } else {
            (0.0, 0.0)
        };
        let total_units_x = dom_units_x * (1.0 + 2.0 * pad_x_frac);
        let total_units_y = dom_units_y * (1.0 + 2.0 * pad_y_frac) * aspect;
        let unit_x_pt = (box_w / total_units_x).min(box_h / total_units_y);
        let unit_y_pt = unit_x_pt * aspect;
        let dom_w = dom_units_x * unit_x_pt;
        let dom_h = dom_units_y * unit_y_pt;
        let left_w = dom_w * pad_x_frac;
        let top_h = dom_h * pad_y_frac;
        let total_w = dom_w + 2.0 * left_w;
        let total_h = dom_h + 2.0 * top_h;
        let layer_xs: Vec<f64> = (0..num_layers).map(|l| l as f64).collect();
        let mut doc = SvgDocument::new(total_w, total_h).with_background("#ffffff");
        if options.tile_surroundings {
            doc.add_rect(0.0, 0.0, total_w, total_h, Some("#f3f4f6"), None, None);
            doc.add_rect(left_w, top_h, dom_w, dom_h, Some("#ffffff"), None, None);
            let mut tile_idx = 0usize;
            for dy in [-1i32, 0, 1] {
                for dx in [-1i32, 0, 1] {
                    if dx == 0 && dy == 0 {
                        continue;
                    }
                    let ox = left_w + f64::from(dx) * dom_w;
                    let oy = top_h + f64::from(dy) * dom_h;
                    let clip_id = format!("tile_clip_{tile_idx}");
                    tile_idx += 1;
                    let cx = ox.max(0.0);
                    let cy = oy.max(0.0);
                    let cw = (ox + dom_w).min(total_w) - cx;
                    let ch = (oy + dom_h).min(total_h) - cy;
                    if cw <= 0.0 || ch <= 0.0 {
                        continue;
                    }
                    doc.add_clip_rect(&clip_id, cx, cy, cw, ch);
                    doc.begin_group(None, Some(&clip_id), Some(0.28));
                    draw_domain_contents(
                        &mut doc,
                        sub,
                        crossing,
                        &coords.positions,
                        &layer_xs,
                        x_min,
                        x_max,
                        y_min,
                        y_max,
                        ox,
                        oy,
                        dom_w,
                        dom_h,
                        options,
                        node_r,
                        true,
                    );
                    doc.end_group();
                }
            }
        }
        doc.add_clip_rect("center_clip", left_w, top_h, dom_w, dom_h);
        doc.begin_group(Some("torus_center"), Some("center_clip"), None);
        draw_domain_contents(
            &mut doc,
            sub,
            crossing,
            &coords.positions,
            &layer_xs,
            x_min,
            x_max,
            y_min,
            y_max,
            left_w,
            top_h,
            dom_w,
            dom_h,
            options,
            node_r,
            false,
        );
        doc.end_group();
        if options.show_seam_frame {
            draw_seam_frame(&mut doc, left_w, top_h, dom_w, dom_h, "#666666", 0.85);
        }
        return doc.to_svg_string();
    }

    let node_r = if options.show_node_labels {
        DEFAULT_NODE_DIAMETER_IN * 72.0 / 2.0
    } else {
        11.0
    };
    let node_diameter_in = (node_r * 2.0 + NODE_OUTLINE_PT) / 72.0;
    let min_y_gap = min_vertical_gap(sub, &coords.positions, y_span, options.draw_dummy_nodes);
    let (dom_w, dom_h) = paper_figure_size_pt(num_layers, y_span, min_y_gap, node_diameter_in);

    // Inset vertex centers so outlines never clip at the seam boundaries.
    let border_pad = if options.tile_surroundings { 2.0 } else { 1.2 };
    let orig_radius_pt = node_r + NODE_OUTLINE_PT / 2.0 + border_pad;
    let dummy_radius_pt = if options.draw_dummy_nodes {
        DUMMY_RADIUS_PT + DUMMY_OUTLINE_PT / 2.0 + border_pad
    } else {
        0.0
    };

    let compute_range = |axis: usize, lower: f64, upper: f64, dom_len: f64| -> (f64, f64) {
        let mut ranges = Vec::new();
        let mut collect = |is_dummy: bool, radius_pt: f64| {
            let mut mn = f64::INFINITY;
            let mut mx = f64::NEG_INFINITY;
            for (node, &(x, y)) in coords.positions.iter().enumerate() {
                if sub.is_dummy(node) != is_dummy {
                    continue;
                }
                let v = if axis == 0 { x } else { y };
                if v < mn {
                    mn = v;
                }
                if v > mx {
                    mx = v;
                }
            }
            if mn.is_finite() {
                let margin = (radius_pt / dom_len).max(1e-10) * (upper - lower);
                ranges.push((mn, mx, margin));
            }
        };
        collect(false, orig_radius_pt);
        if options.draw_dummy_nodes {
            collect(true, dummy_radius_pt);
        }
        if ranges.is_empty() {
            (1.0, 0.0)
        } else {
            fit_marker_margins(lower, upper, &ranges)
        }
    };

    let (x_scale, x_shift) = compute_range(0, x_min, x_max, dom_w);
    let (y_scale, y_shift) = compute_range(1, y_min, y_max, dom_h);

    let positions: Vec<(f64, f64)> = coords
        .positions
        .iter()
        .map(|&(x, y)| (x_scale * x + x_shift, y_scale * y + y_shift))
        .collect();
    let layer_xs: Vec<f64> = (0..num_layers)
        .map(|l| x_scale * l as f64 + x_shift)
        .collect();

    if options.tile_surroundings {
        let pad_frac = options.tile_pad_fraction.unwrap_or(0.5).clamp(0.05, 1.0);
        let left_w = dom_w * pad_frac;
        let top_h = dom_h * pad_frac;
        let total_w = dom_w + 2.0 * left_w;
        let total_h = dom_h + 2.0 * top_h;
        let mut doc = SvgDocument::new(total_w, total_h).with_background("#ffffff");
        doc.add_rect(0.0, 0.0, total_w, total_h, Some(SURROUNDING_BG), None, None);
        doc.add_rect(left_w, top_h, dom_w, dom_h, Some("#ffffff"), None, None);

        // 8 surrounding faded tiles clipped to the viewport.
        let mut tile_idx = 0usize;
        for dy in [-1i32, 0, 1] {
            for dx in [-1i32, 0, 1] {
                if dx == 0 && dy == 0 {
                    continue;
                }
                let ox = left_w + f64::from(dx) * dom_w;
                let oy = top_h + f64::from(dy) * dom_h;
                let clip_id = format!("tile_clip_{tile_idx}");
                tile_idx += 1;
                let cx = ox.max(0.0);
                let cy = oy.max(0.0);
                let cw = (ox + dom_w).min(total_w) - cx;
                let ch = (oy + dom_h).min(total_h) - cy;
                if cw <= 0.0 || ch <= 0.0 {
                    continue;
                }
                doc.add_clip_rect(&clip_id, cx, cy, cw, ch);
                doc.begin_group(None, Some(&clip_id), Some(SURROUNDING_ALPHA));
                draw_domain_contents(
                    &mut doc, sub, crossing, &positions, &layer_xs, x_min, x_max, y_min, y_max, ox,
                    oy, dom_w, dom_h, options, node_r, true,
                );
                doc.end_group();
            }
        }

        // Crisp center fundamental domain.
        doc.add_clip_rect("center_clip", left_w, top_h, dom_w, dom_h);
        doc.begin_group(Some("torus_center"), Some("center_clip"), None);
        draw_domain_contents(
            &mut doc, sub, crossing, &positions, &layer_xs, x_min, x_max, y_min, y_max, left_w,
            top_h, dom_w, dom_h, options, node_r, false,
        );
        doc.end_group();

        if options.show_seam_frame {
            draw_seam_frame(&mut doc, left_w, top_h, dom_w, dom_h, "#666666", 1.1);
        }
        doc.to_svg_string()
    } else {
        let pad_x = 12.0;
        let pad_top = 12.0;
        let pad_bottom = if options.show_layer_labels {
            24.0
        } else {
            12.0
        };
        let total_w = dom_w + 2.0 * pad_x;
        let total_h = dom_h + pad_top + pad_bottom;
        let mut doc = SvgDocument::new(total_w, total_h).with_background("#ffffff");
        doc.add_clip_rect("domain_clip", pad_x, pad_top, dom_w, dom_h);
        doc.begin_group(Some("torus_domain"), Some("domain_clip"), None);
        draw_domain_contents(
            &mut doc, sub, crossing, &positions, &layer_xs, x_min, x_max, y_min, y_max, pad_x,
            pad_top, dom_w, dom_h, options, node_r, false,
        );
        doc.end_group();

        draw_seam_frame(&mut doc, pad_x, pad_top, dom_w, dom_h, "#8a8a8a", 0.9);

        if options.show_layer_labels {
            let label_style = TextStyle {
                font_size: FONT_SIZE_PT - 1.0,
                fill: "#333333".to_string(),
                anchor: "middle",
                weight: "normal",
                font_family: "sans-serif",
            };
            let ty = pad_top + dom_h + 13.0;
            for (l, &lx) in layer_xs.iter().enumerate() {
                let tx = pad_x + (lx - x_min) / (x_max - x_min) * dom_w;
                doc.add_text(tx, ty, &format!("L{l}"), &label_style);
            }
        }
        doc.to_svg_string()
    }
}

/// Render and write the flat-torus layout to `.svg`, `.png`, or `.pdf`.
///
/// # Errors
///
/// Returns [`ToroidalError::Render`] on unsupported extensions or I/O/rasterization failures.
pub fn save_toroidal_drawing(
    sub: &SubdividedGraph,
    crossing: &CrossingResult,
    coords: &CoordinateResult,
    options: &ToroidalDrawOptions,
    path: &Path,
) -> Result<(), ToroidalError> {
    let svg = render_toroidal_svg(sub, crossing, coords, options);
    write_svg_output(&svg, path, options.dpi)?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn periodic_segments_split_on_both_seams() {
        let segs = periodic_edge_segments((2.0, 2.0), (0.0, 0.0), -0.5, 2.5, -0.5, 2.5, 1, 1);
        assert_eq!(segs.len(), 2);
        // Crossing happens at t = 0.5 -> (2.5, 2.5) wrapping to (-0.5, -0.5)
        assert!((segs[0].1.0 - 2.5).abs() < 1e-12 || (segs[0].1.1 - 2.5).abs() < 1e-12);
    }
}
