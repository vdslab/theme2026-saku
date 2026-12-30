//! Concentric radial layout renderer via `layout-render` (SVG/PNG/PDF).

use std::collections::{HashMap, HashSet};
use std::f64::consts::{PI, TAU};
use std::path::Path;

use layout_render::{StrokeStyle, SvgDocument, TextStyle, write_svg_output};

use crate::curves::{sample_chain, sampling_steps};
use crate::error::RadialError;
use crate::pipeline::RadialPipelineResult;

const NODE_RADIUS_BASE_PT: f64 = 12.0;
const DRAWING_MARGIN: f64 = 0.75;
const MAX_SIDE_PT: f64 = 640.0;
const MIN_SIDE_PT: f64 = 320.0;

/// Options controlling radial SVG/PNG/PDF export.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct RadialDrawOptions {
    /// Spiral sampling quality factor from Eq. (5) (default `24.0`).
    pub quality: f64,
    /// Whether to draw ring labels `L0`, `L1`, ...
    pub show_ring_labels: bool,
    /// Whether to draw vertex labels and blue-filled circles (set `false` for compact white-circle panels).
    pub show_node_labels: bool,
    /// Optional target panel size `(width_pt, height_pt)` for 1:1 paper-figure rendering.
    pub target_box_pt: Option<(f64, f64)>,
    /// Optional vertex circle radius in points (paper-panel mode).
    pub node_radius_pt: Option<f64>,
    /// Optional edge stroke width in points (paper-panel mode).
    pub edge_width_pt: Option<f64>,
    /// Optional arrowhead scale in points matching matplotlib `mutation_scale` (paper-panel mode).
    pub arrow_scale_pt: Option<f64>,
    /// Whether to draw concentric layer guide circles as thin solid lines instead of dashed lines.
    pub solid_guides: bool,
    /// Rasterization DPI for PNG outputs.
    pub dpi: f32,
}

impl Default for RadialDrawOptions {
    fn default() -> Self {
        Self {
            quality: 24.0,
            show_ring_labels: true,
            show_node_labels: true,
            target_box_pt: None,
            node_radius_pt: None,
            edge_width_pt: None,
            arrow_scale_pt: None,
            solid_guides: false,
            dpi: 180.0,
        }
    }
}

fn dist(a: (f64, f64), b: (f64, f64)) -> f64 {
    (a.0 - b.0).hypot(a.1 - b.1)
}

fn choose_ring_label_angle(positions: &[(f64, f64)]) -> f64 {
    let node_angles: Vec<f64> = positions
        .iter()
        .filter(|&&(x, y)| x.hypot(y) > 1e-6)
        .map(|&(x, y)| y.atan2(x).rem_euclid(TAU))
        .collect();
    if node_angles.is_empty() {
        return PI * 0.75;
    }
    let mut best_angle = PI * 0.75;
    let mut best_score = -1.0_f64;
    let preferred = PI * 0.65;
    for step in 0..24 {
        let cand = TAU * step as f64 / 24.0;
        let min_dist = node_angles
            .iter()
            .map(|&ang| {
                let d = (cand - ang).abs();
                d.min(TAU - d)
            })
            .fold(f64::INFINITY, f64::min);
        let pd = (cand - preferred).abs();
        let pref_bias = 1e-4 * (1.0 - pd.min(TAU - pd) / PI);
        let score = min_dist + pref_bias;
        if score > best_score {
            best_score = score;
            best_angle = cand;
        }
    }
    best_angle
}

fn offset_parallel_polyline(
    points: &[(f64, f64)],
    offset: f64,
    ramp_distance: f64,
) -> Vec<(f64, f64)> {
    let mut clean: Vec<(f64, f64)> = Vec::with_capacity(points.len());
    for &pt in points {
        if clean.last().is_none_or(|&last| dist(last, pt) > 1e-12) {
            clean.push(pt);
        }
    }
    if clean.len() < 2 || offset.abs() <= 1e-12 {
        return points.to_vec();
    }

    let mut seg_len = Vec::with_capacity(clean.len() - 1);
    let mut tangents = Vec::with_capacity(clean.len() - 1);
    let mut normals = Vec::with_capacity(clean.len() - 1);
    let mut cum_len = vec![0.0_f64];
    for pair in clean.windows(2) {
        let dx = pair[1].0 - pair[0].0;
        let dy = pair[1].1 - pair[0].1;
        let length = dx.hypot(dy);
        seg_len.push(length);
        cum_len.push(cum_len.last().copied().unwrap_or(0.0) + length);
        let tx = dx / length;
        let ty = dy / length;
        tangents.push((tx, ty));
        normals.push((-ty, tx));
    }

    let total_length = *cum_len.last().unwrap_or(&0.0);
    if total_length <= 1e-12 {
        return points.to_vec();
    }
    let effective_ramp = (total_length * 0.5).min(ramp_distance.max(1e-9));
    let envelope = |s: f64| -> f64 {
        if effective_ramp <= 1e-12 {
            return 0.0;
        }
        let u = s.min(total_length - s);
        if u <= 0.0 {
            0.0
        } else if u < effective_ramp {
            (0.5 * PI * u / effective_ramp).sin()
        } else {
            1.0
        }
    };

    let m = seg_len.len();
    let mut out = Vec::with_capacity(clean.len() * 2);
    out.push(clean[0]);
    for j in 0..m {
        let a = clean[j];
        let t = tangents[j];
        let n = normals[j];
        let o_mid = offset * envelope(cum_len[j] + seg_len[j] * 0.5);
        if j > 0 {
            let o_v = offset * envelope(cum_len[j]);
            let np = normals[j - 1];
            let avg_x = (np.0 + n.0) * 0.5;
            let avg_y = (np.1 + n.1) * 0.5;
            let norm = avg_x.hypot(avg_y);
            if norm > 1e-6 {
                out.push((a.0 + o_v * avg_x / norm, a.1 + o_v * avg_y / norm));
            } else {
                out.push((a.0 + o_v * n.0, a.1 + o_v * n.1));
            }
        }
        if seg_len[j] > 1e-6 {
            let mid_x = a.0 + seg_len[j] * 0.5 * t.0 + o_mid * n.0;
            let mid_y = a.1 + seg_len[j] * 0.5 * t.1 + o_mid * n.1;
            out.push((mid_x, mid_y));
        }
    }
    out.push(*clean.last().expect("non-empty"));
    out
}

type Point = (f64, f64);
type TrimmedPolyline = (Vec<Point>, Point, Point);

fn trim_polyline_end(points: &[Point], shrink: f64) -> Option<TrimmedPolyline> {
    if points.len() < 2 {
        return None;
    }
    let mut remaining = shrink.max(0.0);
    let mut trimmed = points.to_vec();
    while trimmed.len() >= 2 {
        let last = trimmed[trimmed.len() - 1];
        let prev = trimmed[trimmed.len() - 2];
        let seg = dist(prev, last);
        if seg <= 1e-9 {
            trimmed.pop();
            continue;
        }
        if seg > remaining {
            let ratio = (seg - remaining) / seg;
            let tip = (
                prev.0 + (last.0 - prev.0) * ratio,
                prev.1 + (last.1 - prev.1) * ratio,
            );
            trimmed.pop();
            trimmed.push(tip);
            let dx = tip.0 - prev.0;
            let dy = tip.1 - prev.1;
            let d = dx.hypot(dy).max(1e-9);
            return Some((trimmed, tip, (dx / d, dy / d)));
        }
        remaining -= seg;
        trimmed.pop();
    }
    None
}

/// Build an SVG 1.1 document showing the radial layout with spiral edges.
///
/// # Errors
///
/// Returns [`RadialError`] if `options.quality` is invalid.
pub fn render_radial_svg(
    result: &RadialPipelineResult,
    options: &RadialDrawOptions,
) -> Result<String, RadialError> {
    let coords = &result.coordinates;
    let n = result.graph.node_count();
    let is_paper = options.target_box_pt.is_some();
    let outer_radius = coords.radii.iter().copied().fold(1.0_f64, f64::max);
    let steps_by_seg = sampling_steps(&coords.polar, &coords.winding, options.quality)?;
    let max_curve_r = result
        .hierarchy
        .chains
        .iter()
        .flat_map(|chain| sample_chain(chain, &coords.polar, &coords.winding, &steps_by_seg))
        .map(|(x, y)| x.hypot(y))
        .fold(outer_radius, f64::max);
    let limit = if is_paper {
        max_curve_r + max_curve_r * 0.12 + 0.3
    } else {
        outer_radius + DRAWING_MARGIN
    };
    let (side, pad) = if let Some((box_w, box_h)) = options.target_box_pt {
        (box_w.min(box_h), 0.0)
    } else {
        (
            (outer_radius * 2.0 * 44.0).clamp(MIN_SIDE_PT, MAX_SIDE_PT),
            12.0,
        )
    };
    let scale = (side - 2.0 * pad) / (2.0 * limit);
    let center = side * 0.5;
    let to_svg =
        |(mx, my): (f64, f64)| -> (f64, f64) { (center + mx * scale, center - my * scale) };

    // Determine marker scale from nearest pair of original nodes.
    let mut nearest = f64::INFINITY;
    for i in 0..n {
        for j in (i + 1)..n {
            let d = dist(coords.cartesian[i], coords.cartesian[j]);
            if d < nearest {
                nearest = d;
            }
        }
    }
    let node_r = if let Some(r) = options.node_radius_pt {
        r
    } else if nearest.is_finite() {
        let base = if options.show_node_labels {
            NODE_RADIUS_BASE_PT
        } else {
            9.5
        };
        base.min(nearest * scale * 0.36).max(5.5)
    } else if options.show_node_labels {
        NODE_RADIUS_BASE_PT
    } else {
        9.5
    };
    let marker_scale = node_r / NODE_RADIUS_BASE_PT;
    let (arrow_len, arrow_w) = if let Some(a_scale) = options.arrow_scale_pt {
        (0.62 * a_scale, 0.50 * a_scale)
    } else if is_paper {
        (0.62 * 6.4, 0.50 * 6.4)
    } else {
        (8.5 * marker_scale.max(0.6), 5.2 * marker_scale.max(0.6))
    };

    let mut doc = SvgDocument::new(side, side).with_background("#ffffff");

    // Concentric guide circles.
    let ring_stroke = if options.solid_guides || is_paper {
        StrokeStyle::solid("#e5e7eb", 0.5)
    } else {
        StrokeStyle::dashed("#c7c7c7", 0.85, "2,3")
    };
    for &r in &coords.radii {
        if r > 0.0 {
            doc.add_circle(center, center, r * scale, None, Some(&ring_stroke));
        }
    }

    // Spiral edges.
    let reversed_set: HashSet<(usize, usize)> = result.reversed_edges.iter().copied().collect();
    let chain_index: HashMap<(usize, usize), usize> = result
        .layout_edges
        .iter()
        .enumerate()
        .map(|(i, &e)| (e, i))
        .collect();

    let mut grouped: HashMap<(usize, usize), Vec<(usize, usize)>> = HashMap::new();
    let mut group_order = Vec::new();
    for &orig in result.graph.edges() {
        let layout_edge = if reversed_set.contains(&orig) {
            (orig.1, orig.0)
        } else {
            orig
        };
        let entry = grouped.entry(layout_edge).or_insert_with(|| {
            group_order.push(layout_edge);
            Vec::new()
        });
        entry.push(orig);
    }

    let edge_w = options
        .edge_width_pt
        .unwrap_or(if options.show_node_labels { 1.1 } else { 1.5 });
    let fwd_stroke = if is_paper {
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
    let rev_stroke = if is_paper {
        let dash = format!("{:.2},{:.2}", 4.0 * edge_w, 2.0 * edge_w);
        StrokeStyle::dashed("#d55e00", edge_w, dash).with_opacity(0.88)
    } else {
        StrokeStyle::dashed(
            "#d55e00",
            if options.show_node_labels { 1.15 } else { 1.6 },
            "5,3.5",
        )
    };
    let shrink_end = if is_paper {
        node_r * 0.90
    } else {
        node_r + 1.0
    };

    for layout_edge in group_order {
        let ci = chain_index[&layout_edge];
        let base_pts = sample_chain(
            &result.hierarchy.chains[ci],
            &coords.polar,
            &coords.winding,
            &steps_by_seg,
        );
        let group = &grouped[&layout_edge];
        if group.len() == 1 {
            let orig = group[0];
            let is_rev = reversed_set.contains(&orig);
            let mut pts = base_pts;
            if is_rev {
                pts.reverse();
            }
            let svg_pts: Vec<(f64, f64)> = pts.into_iter().map(to_svg).collect();
            draw_spiral_arrow(
                &mut doc,
                &svg_pts,
                if is_rev { &rev_stroke } else { &fwd_stroke },
                shrink_end,
                arrow_len,
                arrow_w,
            );
        } else {
            let total_len: f64 = base_pts.windows(2).map(|w| dist(w[0], w[1])).sum();
            let mut max_off = 0.14 * total_len;
            if nearest.is_finite() {
                max_off = max_off.min(0.18 * nearest);
            }
            let node_r_data = node_r / scale;
            let min_off = 3.0 / scale;
            let half_sep = (0.42 * node_r_data).max(min_off).min(max_off);
            let ramp = (2.5 * node_r_data).max(0.5);
            let mut ordered = group.clone();
            ordered.sort_by_key(|e| (reversed_set.contains(e), e.0, e.1));
            let k = ordered.len();
            for (idx, orig) in ordered.into_iter().enumerate() {
                let is_rev = reversed_set.contains(&orig);
                let slot = if k == 2 {
                    if is_rev { -1.0 } else { 1.0 }
                } else {
                    2.0 * idx as f64 - (k - 1) as f64
                };
                let mut pts = offset_parallel_polyline(&base_pts, slot * half_sep, ramp);
                if is_rev {
                    pts.reverse();
                }
                let svg_pts: Vec<(f64, f64)> = pts.into_iter().map(to_svg).collect();
                draw_spiral_arrow(
                    &mut doc,
                    &svg_pts,
                    if is_rev { &rev_stroke } else { &fwd_stroke },
                    shrink_end,
                    arrow_len,
                    arrow_w,
                );
            }
        }
    }

    // Ring labels placed at the clearest angular gap.
    if options.show_ring_labels && n > 0 {
        let label_angle = choose_ring_label_angle(&coords.cartesian[..n]);
        let rlabel_style = TextStyle {
            font_size: 7.5,
            fill: "#555555".to_string(),
            ..TextStyle::default()
        };
        for (lvl, &r) in coords.radii.iter().enumerate() {
            let rr = if r == 0.0 { 0.42 } else { r };
            let (lx, ly) = to_svg((rr * label_angle.cos(), rr * label_angle.sin()));
            doc.add_rect(
                lx - 7.5,
                ly - 5.5,
                15.0,
                11.0,
                Some("#ffffff"),
                None,
                Some(2.0),
            );
            doc.add_text(lx, ly, &format!("L{lvl}"), &rlabel_style);
        }
    }

    // Original vertices and labels.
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
        if is_paper {
            0.75
        } else if options.show_node_labels {
            1.1 * marker_scale.max(0.6)
        } else {
            1.5
        },
    );
    let label_style = TextStyle {
        font_size: (9.5 * marker_scale).clamp(6.0, 10.0),
        fill: "#111111".to_string(),
        ..TextStyle::default()
    };
    for (v, &pos) in coords.cartesian.iter().enumerate().take(n) {
        let (cx, cy) = to_svg(pos);
        doc.add_circle(cx, cy, node_r, Some(node_fill), Some(&node_stroke));
        if options.show_node_labels {
            doc.add_text(cx, cy, &result.graph.label(v).to_string(), &label_style);
        }
    }

    Ok(doc.to_svg_string())
}

fn draw_spiral_arrow(
    doc: &mut SvgDocument,
    points: &[(f64, f64)],
    stroke: &StrokeStyle,
    shrink_end: f64,
    arrow_len: f64,
    arrow_w: f64,
) {
    let Some((trimmed, tip, dir)) = trim_polyline_end(points, shrink_end) else {
        return;
    };
    if let Some((shaft, base, _)) = trim_polyline_end(&trimmed, arrow_len * 0.72) {
        let poly_base = trim_polyline_end(&trimmed, arrow_len)
            .map(|(_, b, _)| b)
            .unwrap_or(base);
        doc.add_polyline(&shaft, stroke);
        let nx = -dir.1;
        let ny = dir.0;
        let half_w = 0.5 * arrow_w;
        let left = (poly_base.0 + nx * half_w, poly_base.1 + ny * half_w);
        let right = (poly_base.0 - nx * half_w, poly_base.1 - ny * half_w);
        if (stroke.opacity - 1.0).abs() > 1e-6 {
            doc.begin_group(None, None, Some(stroke.opacity));
            doc.add_polygon(&[tip, left, right], Some(&stroke.color), None);
            doc.end_group();
        } else {
            doc.add_polygon(&[tip, left, right], Some(&stroke.color), None);
        }
    } else {
        doc.add_polyline(&trimmed, stroke);
    }
}

/// Render a radial layout directly to `.svg`, `.png`, or `.pdf`.
///
/// # Errors
///
/// Returns [`RadialError`] if sampling, rendering, or writing fails.
pub fn draw_radial_to_path(
    result: &RadialPipelineResult,
    path: &Path,
    options: &RadialDrawOptions,
) -> Result<(), RadialError> {
    let svg = render_radial_svg(result, options)?;
    write_svg_output(&svg, path, options.dpi)?;
    Ok(())
}
