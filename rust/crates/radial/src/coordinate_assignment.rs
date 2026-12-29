//! Polar and Cartesian coordinate assignment for radial embeddings (Bachmaier, 2007 §5).
//!
//! Mirrors `src/radial_layout/coordinate_assignment.py` (`method = "brandes-koepf"`).

use std::collections::{HashMap, HashSet};
use std::f64::consts::TAU;

use layout_core::ProperHierarchy;

use crate::brandes_koepf::assign_within_layer_coordinates;
use crate::crossing_reduction::{
    RadialEmbedding, balance_level_rotation, rotate_level, tighten_band_windings,
};
use crate::error::RadialError;

/// Polar and Cartesian coordinates of a radial hierarchy layout.
#[derive(Debug, Clone, PartialEq)]
pub struct RadialCoordinates {
    /// `(x, y)` Cartesian coordinates indexed by vertex ID.
    pub cartesian: Vec<(f64, f64)>,
    /// `(radius, angle_rad)` polar coordinates indexed by vertex ID.
    pub polar: Vec<(f64, f64)>,
    /// Concentric radius for each layer (`0..radii.len()`).
    pub radii: Vec<f64>,
    /// Final winding offsets after ray rotations and tightening.
    pub winding: HashMap<(usize, usize), isize>,
}

fn has_crossing_inner_segments(
    order: &[Vec<usize>],
    inner_by_level: &[Vec<(usize, usize)>],
    winding: &HashMap<(usize, usize), isize>,
) -> bool {
    for (level, edges) in inner_by_level.iter().enumerate() {
        if edges.is_empty() || level == 0 {
            continue;
        }
        let target_order = &order[level];
        let period = target_order.len() as isize;
        let mut positions: HashMap<usize, isize> = HashMap::with_capacity(target_order.len());
        for (i, &v) in target_order.iter().enumerate() {
            positions.insert(v, i as isize);
        }
        let mut lifts_by_source: HashMap<usize, Vec<isize>> = HashMap::new();
        for &(u, v) in edges {
            lifts_by_source
                .entry(u)
                .or_default()
                .push(positions[&v] + period * winding[&(u, v)]);
        }
        let mut first: Option<isize> = None;
        let mut last: Option<isize> = None;
        for &node in &order[level - 1] {
            let Some(lifts) = lifts_by_source.get(&node) else {
                continue;
            };
            let low = *lifts.iter().min().expect("non-empty lifts");
            let high = *lifts.iter().max().expect("non-empty lifts");
            if first.is_none() {
                first = Some(low);
            }
            if last.is_some_and(|l| l > low) || high - first.expect("set") > period {
                return true;
            }
            last = Some(high);
        }
    }
    false
}

fn select_valid_ray_rotation(
    fixed: &[usize],
    level_order: &[usize],
    band_edges: &[(usize, usize)],
    inner_edges: &[(usize, usize)],
    winding: &HashMap<(usize, usize), isize>,
    outgoing_edges: &[(usize, usize)],
) -> usize {
    let n_lvl = level_order.len();
    let n_fixed = fixed.len();
    if n_lvl == 0 || n_fixed == 0 {
        return 0;
    }
    let mut fixed_pos: HashMap<usize, i128> = HashMap::with_capacity(n_fixed);
    for (i, &v) in fixed.iter().enumerate() {
        fixed_pos.insert(v, i as i128);
    }

    let mut best_score: Option<(isize, isize, i128, usize)> = None;
    let mut best_k = 0usize;
    let nf = n_fixed as i128;
    let nl = n_lvl as i128;

    for k in 0..n_lvl {
        let moved: HashSet<usize> = level_order[..k].iter().copied().collect();
        let mut cand_in: HashMap<(usize, usize), isize> = HashMap::with_capacity(band_edges.len());
        for &edge in band_edges {
            cand_in.insert(edge, winding[&edge] - isize::from(moved.contains(&edge.1)));
        }
        let common = inner_edges.iter().map(|e| cand_in[e]).min().unwrap_or(0);
        if common != 0 {
            for val in cand_in.values_mut() {
                *val -= common;
            }
        }
        if inner_edges.iter().any(|e| cand_in[e] != 0) {
            continue;
        }

        let mut cand_pos: HashMap<usize, i128> = HashMap::with_capacity(n_lvl);
        for (idx, &v) in level_order[k..]
            .iter()
            .chain(level_order[..k].iter())
            .enumerate()
        {
            cand_pos.insert(v, idx as i128);
        }
        let in_abs_w: isize = band_edges.iter().map(|e| cand_in[e].abs()).sum();
        let out_abs_w: isize = outgoing_edges
            .iter()
            .map(|e| (winding[e] + isize::from(moved.contains(&e.0))).abs())
            .sum();
        // Exact numerator over common denominator `n_lvl * n_fixed`.
        let mean_abs_span_num: i128 = band_edges
            .iter()
            .map(|&(u, v)| {
                cand_pos[&v] * nf - fixed_pos[&u] * nl + cand_in[&(u, v)] as i128 * nl * nf
            })
            .sum::<i128>()
            .abs();
        let score = (in_abs_w + out_abs_w, in_abs_w, mean_abs_span_num, k);
        if best_score.is_none_or(|cur| score < cur) {
            best_score = Some(score);
            best_k = k;
        }
    }
    best_k
}

/// Assign polar and Cartesian coordinates to a radial embedding.
///
/// # Errors
///
/// Returns [`RadialError`] if `layer_gap <= 0` or inner dummy segments cross.
pub fn assign_coordinates(
    hierarchy: &ProperHierarchy,
    embedding: &RadialEmbedding,
    layer_gap: f64,
    start_angle: f64,
) -> Result<RadialCoordinates, RadialError> {
    if !layer_gap.is_finite() || layer_gap <= 0.0 {
        return Err(RadialError::InvalidParameter(
            "layer_gap must be positive".into(),
        ));
    }
    let k = hierarchy.layers.len();
    let total_nodes = hierarchy.total_nodes;
    let original_count = hierarchy.original_count;
    if total_nodes == 0 || k == 0 {
        return Ok(RadialCoordinates {
            cartesian: Vec::new(),
            polar: Vec::new(),
            radii: Vec::new(),
            winding: embedding.winding.clone(),
        });
    }

    let mut order = embedding.order.clone();
    let mut winding = embedding.winding.clone();
    let node_layers = &hierarchy.node_to_layer;

    let mut boundaries = vec![Vec::new(); k];
    let mut inner_by_level = vec![Vec::new(); k];
    for &edge in &hierarchy.edges {
        let level = node_layers[edge.1];
        boundaries[level].push(edge);
        if edge.0 >= original_count && edge.1 >= original_count {
            inner_by_level[level].push(edge);
        }
    }

    if has_crossing_inner_segments(&order, &inner_by_level, &winding) {
        return Err(RadialError::AlgorithmInvariant(
            "Bachmaier coordinate assignment requires no crossing inner segments".into(),
        ));
    }

    let at_center = order[0].len() == 1;
    if at_center && k > 1 {
        for &edge in &boundaries[1] {
            winding.insert(edge, 0);
        }
    }

    let unwind = |level: usize, w: &mut HashMap<(usize, usize), isize>| {
        if inner_by_level[level].is_empty() {
            return;
        }
        let common = inner_by_level[level]
            .iter()
            .map(|e| w[e])
            .min()
            .unwrap_or(0);
        if common != 0 {
            for &edge in &boundaries[level] {
                *w.get_mut(&edge).expect("edge in winding") -= common;
            }
        }
    };

    // Algorithm 3: unwind every inner level first.
    for (level, inner) in inner_by_level.iter().enumerate().take(k) {
        if !inner.is_empty() {
            unwind(level, &mut winding);
        }
    }

    let mut dirty_levels = vec![false; k];
    for level in 0..k {
        if level == 0 || (at_center && level == 1) {
            continue;
        }
        if !inner_by_level[level].is_empty() {
            unwind(level, &mut winding);
            let outgoing = if level + 1 < k {
                boundaries[level + 1].as_slice()
            } else {
                &[]
            };
            let steps = select_valid_ray_rotation(
                &order[level - 1],
                &order[level],
                &boundaries[level],
                &inner_by_level[level],
                &winding,
                outgoing,
            );
            if steps != 0 {
                rotate_level(
                    &mut order,
                    &mut winding,
                    level,
                    steps as isize,
                    &boundaries[level],
                    outgoing,
                );
                if level + 1 < k {
                    dirty_levels[level + 1] = true;
                }
            }
            unwind(level, &mut winding);
        } else if dirty_levels[level] && !boundaries[level].is_empty() {
            if order[level].len() == 1 {
                for &edge in &boundaries[level] {
                    winding.insert(edge, 0);
                }
            } else {
                let prev_order = order[level].clone();
                let prev_w: Vec<isize> = boundaries[level].iter().map(|e| winding[e]).collect();
                let outgoing = if level + 1 < k {
                    boundaries[level + 1].as_slice()
                } else {
                    &[]
                };
                balance_level_rotation(
                    &mut order,
                    &mut winding,
                    level,
                    &boundaries[level],
                    outgoing,
                );
                let changed_w = boundaries[level]
                    .iter()
                    .zip(prev_w.iter())
                    .any(|(e, &old)| winding[e] != old);
                if (order[level] != prev_order || changed_w) && level + 1 < k {
                    dirty_levels[level + 1] = true;
                }
            }
        }
    }

    let offset = if at_center { 0.0 } else { 0.5 };
    let radii: Vec<f64> = (0..k)
        .map(|lvl| layer_gap * (lvl as f64 + offset))
        .collect();

    let remaining: Vec<(usize, Vec<usize>)> = order
        .iter()
        .enumerate()
        .filter(|&(lvl, _)| !(at_center && lvl == 0))
        .map(|(lvl, nodes)| (lvl, nodes.clone()))
        .collect();
    let separation: HashMap<usize, f64> = remaining
        .iter()
        .map(|&(lvl, _)| (lvl, layer_gap / radii[lvl]))
        .collect();
    let uncut_edges: Vec<(usize, usize)> = hierarchy
        .edges
        .iter()
        .copied()
        .filter(|&edge| {
            winding.get(&edge).copied().unwrap_or(0) == 0
                && !(at_center && node_layers[edge.0] == 0)
        })
        .collect();

    let horizontal = assign_within_layer_coordinates(
        &remaining,
        &uncut_edges,
        original_count,
        total_nodes,
        &separation,
    );

    let mut min_h = f64::INFINITY;
    let mut max_h = f64::NEG_INFINITY;
    for v in horizontal.iter().flatten() {
        min_h = min_h.min(*v);
        max_h = max_h.max(*v);
    }
    let origin = if min_h.is_finite() { min_h } else { 0.0 };
    let max_h = if max_h.is_finite() { max_h } else { 0.0 };
    let min_sep = separation.values().copied().fold(f64::INFINITY, f64::min);
    let min_sep = if min_sep.is_finite() { min_sep } else { 0.0 };
    let global_span = max_h - origin + min_sep;

    let mut level_span = 0.0_f64;
    let mut has_level = false;
    for (lvl, nodes) in &remaining {
        if nodes.is_empty() {
            continue;
        }
        let mut lo = f64::INFINITY;
        let mut hi = f64::NEG_INFINITY;
        for &v in nodes {
            let hv = horizontal[v].expect("remaining node has horizontal coord");
            lo = lo.min(hv);
            hi = hi.max(hv);
        }
        let span = hi - lo + separation[lvl];
        if !has_level || span > level_span {
            level_span = span;
            has_level = true;
        }
    }
    if !has_level {
        level_span = 1.0;
    }
    let period = global_span.max(level_span);

    let angles: Vec<f64> = (0..total_nodes)
        .map(|v| horizontal[v].map_or(0.0, |hv| TAU * (hv - origin) / period))
        .collect();

    let polar: Vec<(f64, f64)> = (0..total_nodes)
        .map(|v| (radii[node_layers[v]], start_angle + angles[v]))
        .collect();
    let cartesian: Vec<(f64, f64)> = polar
        .iter()
        .map(|&(r, a)| (r * a.cos(), r * a.sin()))
        .collect();

    for level in 1..k {
        if radii[level - 1] == 0.0 || boundaries[level].is_empty() {
            continue;
        }
        tighten_band_windings(
            &order[level - 1],
            &order[level],
            &boundaries[level],
            &mut winding,
            original_count,
            Some(&angles),
            false,
            Some(1),
        );
    }

    Ok(RadialCoordinates {
        cartesian,
        polar,
        radii,
        winding,
    })
}
