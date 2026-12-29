//! Radial crossing reduction (Bachmaier, 2007 §IV; Bachmaier et al., 2011).
//!
//! Implements the paper's `global-sifting` path (seeded by `cartesian-barycenter`),
//! falling back to `sifting` when `layer_count <= 2`, and fixed to `angle_difference="geometric"`.

use std::collections::{HashMap, HashSet};
use std::f64::consts::TAU;

use layout_core::ProperHierarchy;

use crate::error::RadialError;

/// Radial embedding holding per-layer vertex orders, edge windings, and crossing count.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct RadialEmbedding {
    /// Ordered vertex IDs per layer (`0..order.len()`).
    pub order: Vec<Vec<usize>>,
    /// Integer winding offset for each hierarchy segment `(u, v)`.
    pub winding: HashMap<(usize, usize), isize>,
    /// Total radial crossing count across all bands.
    pub crossings: usize,
}

#[inline]
fn sign(value: isize) -> isize {
    isize::from(value > 0) - isize::from(value < 0)
}

#[inline]
fn crossings_from_signs(source_sign: isize, target_sign: isize, delta: isize) -> isize {
    let raw =
        (2 * delta + target_sign - source_sign).abs() + source_sign.abs() + target_sign.abs() - 2;
    (raw / 2).max(0)
}

#[inline]
fn pair_crossings(
    first: (usize, usize),
    second: (usize, usize),
    positions: &[usize],
    winding: &HashMap<(usize, usize), isize>,
) -> isize {
    let src_sign = sign(positions[second.0] as isize - positions[first.0] as isize);
    let dst_sign = sign(positions[second.1] as isize - positions[first.1] as isize);
    let delta = winding[&second] - winding[&first];
    crossings_from_signs(src_sign, dst_sign, delta)
}

#[inline]
fn is_inner(edge: (usize, usize), original_count: usize) -> bool {
    edge.0 >= original_count && edge.1 >= original_count
}

fn build_positions(order: &[Vec<usize>], total_nodes: usize) -> Vec<usize> {
    let mut pos = vec![0usize; total_nodes];
    for nodes in order {
        for (i, &v) in nodes.iter().enumerate() {
            pos[v] = i;
        }
    }
    pos
}

fn count_boundary(
    edges: &[(usize, usize)],
    positions: &[usize],
    winding: &HashMap<(usize, usize), isize>,
) -> usize {
    let mut total = 0isize;
    for (i, &first) in edges.iter().enumerate() {
        for &second in &edges[i + 1..] {
            total += pair_crossings(first, second, positions, winding);
        }
    }
    total as usize
}

/// Count total radial crossings across all adjacent-layer bands.
#[must_use]
pub fn count_crossings(
    order: &[Vec<usize>],
    edges: &[(usize, usize)],
    node_to_layer: &[usize],
    winding: &HashMap<(usize, usize), isize>,
) -> usize {
    let k = order.len();
    if k < 2 {
        return 0;
    }
    let positions = build_positions(order, node_to_layer.len());
    let mut bands = vec![Vec::new(); k - 1];
    for &edge in edges {
        bands[node_to_layer[edge.0]].push(edge);
    }
    bands
        .iter()
        .map(|b| count_boundary(b, &positions, winding))
        .sum()
}

/// Assign shortest angular route (`-1`, `0`, or `+1`) to each hierarchy segment.
#[must_use]
pub fn assign_winding_numbers(
    order: &[Vec<usize>],
    edges: &[(usize, usize)],
    total_nodes: usize,
) -> HashMap<(usize, usize), isize> {
    let mut pos = vec![0usize; total_nodes];
    let mut count = vec![1usize; total_nodes];
    for nodes in order {
        let len = nodes.len();
        for (idx, &v) in nodes.iter().enumerate() {
            pos[v] = idx;
            count[v] = len;
        }
    }
    let mut winding = HashMap::with_capacity(edges.len());
    for &(u, v) in edges {
        let su = pos[u] as i128;
        let cu = count[u] as i128;
        let tv = pos[v] as i128;
        let cv = count[v] as i128;
        let twice_diff = 2 * (tv * cu - su * cv);
        let denom = cu * cv;
        let w = if twice_diff > denom {
            -1
        } else if twice_diff < -denom {
            1
        } else {
            0
        };
        winding.insert((u, v), w);
    }
    winding
}

/// Rotate `order[layer]` clockwise by `steps`, preserving the radial embedding.
pub fn rotate_level(
    order: &mut [Vec<usize>],
    winding: &mut HashMap<(usize, usize), isize>,
    layer: usize,
    steps: isize,
    incoming: &[(usize, usize)],
    outgoing: &[(usize, usize)],
) {
    let nodes = &order[layer];
    if nodes.is_empty() || steps == 0 {
        return;
    }
    let size = nodes.len() as isize;
    let turns = steps.div_euclid(size);
    let split = steps.rem_euclid(size) as usize;
    let moved: HashSet<usize> = nodes[..split].iter().copied().collect();
    order[layer].rotate_left(split);
    for &edge in incoming {
        if let Some(w) = winding.get_mut(&edge) {
            *w -= turns + isize::from(moved.contains(&edge.1));
        }
    }
    for &edge in outgoing {
        if let Some(w) = winding.get_mut(&edge) {
            *w += turns + isize::from(moved.contains(&edge.0));
        }
    }
}

/// Balance a band rotation using the exact geometric signed span in Eq. (4).
pub fn balance_level_rotation(
    order: &mut [Vec<usize>],
    winding: &mut HashMap<(usize, usize), isize>,
    level: usize,
    incoming: &[(usize, usize)],
    outgoing: &[(usize, usize)],
) {
    if incoming.is_empty() || order[level].is_empty() || order[level - 1].is_empty() {
        return;
    }
    let n_fixed = order[level - 1].len() as i128;
    let n_free = order[level].len() as i128;
    let m = incoming.len() as i128;

    let mut fixed_pos = HashMap::with_capacity(order[level - 1].len());
    for (i, &v) in order[level - 1].iter().enumerate() {
        fixed_pos.insert(v, i as i128);
    }
    let mut free_pos = HashMap::with_capacity(order[level].len());
    for (i, &v) in order[level].iter().enumerate() {
        free_pos.insert(v, i as i128);
    }

    let mut sum_free_w = 0i128;
    let mut sum_fixed = 0i128;
    for &(u, v) in incoming {
        sum_free_w += free_pos[&v] + n_free * winding[&(u, v)] as i128;
        sum_fixed += fixed_pos[&u];
    }
    // Exact equivalent of floor(span * n_free / m + 1/2).
    let num = n_fixed * sum_free_w - n_free * sum_fixed;
    let den = n_fixed * m;
    let rotation = (2 * num + den).div_euclid(2 * den) as isize;
    rotate_level(order, winding, level, rotation, incoming, outgoing);
}

type LayerOrderAndWinding = (Vec<Vec<usize>>, HashMap<(usize, usize), isize>);

/// Shorten non-inner spirals by ±1 turn when crossings do not increase.
#[allow(clippy::too_many_arguments)]
pub fn tighten_band_windings(
    order_u: &[usize],
    order_v: &[usize],
    band_edges: &[(usize, usize)],
    winding: &mut HashMap<(usize, usize), isize>,
    original_count: usize,
    angles: Option<&[f64]>,
    allow_crossing_reduction: bool,
    max_abs_winding: Option<isize>,
) {
    let nu = order_u.len();
    let nv = order_v.len();
    if nu == 0 || nv == 0 || band_edges.is_empty() {
        return;
    }
    let max_node = order_u
        .iter()
        .chain(order_v.iter())
        .copied()
        .max()
        .unwrap_or(0);
    let mut pos = vec![0usize; max_node + 1];
    for (i, &v) in order_u.iter().enumerate() {
        pos[v] = i;
    }
    for (i, &v) in order_v.iter().enumerate() {
        pos[v] = i;
    }

    let span_of = |u: usize, v: usize, offset: isize| -> f64 {
        if let Some(ang) = angles {
            ((ang[v] - ang[u] + TAU * offset as f64) / TAU).abs()
        } else {
            (pos[v] as f64 / nv as f64 - pos[u] as f64 / nu as f64 + offset as f64).abs()
        }
    };

    let mut changed = true;
    while changed {
        changed = false;
        for &edge in band_edges {
            if is_inner(edge, original_count) {
                continue;
            }
            let (u, v) = edge;
            let w = winding[&edge];
            if let Some(cap) = max_abs_winding
                && w.abs() > cap
            {
                continue;
            }
            let mut best_w = w;
            let mut best_span = span_of(u, v, w);
            let mut best_dx = 0isize;
            let cur_x: isize = band_edges
                .iter()
                .filter(|&&o| o != edge)
                .map(|&o| pair_crossings(edge, o, &pos, winding))
                .sum();
            for dw in [-1isize, 1isize] {
                let cand_w = w + dw;
                let span1 = span_of(u, v, cand_w);
                winding.insert(edge, cand_w);
                let cand_x: isize = band_edges
                    .iter()
                    .filter(|&&o| o != edge)
                    .map(|&o| pair_crossings(edge, o, &pos, winding))
                    .sum();
                let dx = cand_x - cur_x;
                if (allow_crossing_reduction && dx < best_dx)
                    || (dx == best_dx && span1 < best_span - 1e-9)
                {
                    best_w = cand_w;
                    best_span = span1;
                    best_dx = dx;
                }
            }
            winding.insert(edge, best_w);
            if best_w != w {
                changed = true;
            }
        }
    }
}

fn order_dummy_chains(
    order: &mut [Vec<usize>],
    inner_boundaries: &[Vec<(usize, usize)>],
    original_count: usize,
) -> Result<(), RadialError> {
    let mut predecessors: HashMap<usize, usize> = HashMap::new();
    let mut successors: HashSet<usize> = HashSet::new();
    for boundary in inner_boundaries {
        for &(u, v) in boundary {
            if !successors.insert(u) || predecessors.insert(v, u).is_some() {
                return Err(RadialError::AlgorithmInvariant(
                    "inner segments must form vertex-disjoint dummy chains".into(),
                ));
            }
        }
    }

    let mut chain_order: HashMap<usize, usize> = HashMap::new();
    for layer_nodes in order.iter_mut() {
        for &node in layer_nodes.iter() {
            if node >= original_count {
                let ord = if let Some(&pred) = predecessors.get(&node) {
                    chain_order[&pred]
                } else {
                    chain_order.len()
                };
                chain_order.insert(node, ord);
            }
        }
        let mut dummies: Vec<usize> = layer_nodes
            .iter()
            .copied()
            .filter(|n| chain_order.contains_key(n))
            .collect();
        dummies.sort_by_key(|n| chain_order[n]);
        let mut it = dummies.into_iter();
        for slot in layer_nodes.iter_mut() {
            if chain_order.contains_key(slot) {
                *slot = it.next().expect("dummy count matches");
            }
        }
    }
    Ok(())
}

fn score_bands(
    order: &[Vec<usize>],
    boundaries: &[Vec<(usize, usize)>],
    inner_boundaries: &[Vec<(usize, usize)>],
    winding: &HashMap<(usize, usize), isize>,
    total_nodes: usize,
) -> Vec<(usize, usize)> {
    let positions = build_positions(order, total_nodes);
    (0..boundaries.len())
        .map(|l| {
            (
                count_boundary(&inner_boundaries[l], &positions, winding),
                count_boundary(&boundaries[l], &positions, winding),
            )
        })
        .collect()
}

fn total_score(scores: &[(usize, usize)]) -> (usize, usize) {
    scores
        .iter()
        .fold((0, 0), |(ai, at), &(i, t)| (ai + i, at + t))
}

fn cartesian_barycenter_boundary(
    fixed: &[usize],
    free: &mut [usize],
    edges: &[(usize, usize)],
    winding: &mut HashMap<(usize, usize), isize>,
    total_nodes: usize,
) {
    let mut locations: HashMap<usize, (f64, f64)> = HashMap::with_capacity(fixed.len());
    for (i, &node) in fixed.iter().enumerate() {
        let theta = TAU * i as f64 / fixed.len() as f64;
        locations.insert(node, (theta.cos(), theta.sin()));
    }
    let mut neighbors: HashMap<usize, Vec<(f64, f64)>> = HashMap::new();
    for &(u, v) in edges {
        neighbors.entry(v).or_default().push(locations[&u]);
    }

    let mut new_angles: Vec<(usize, f64)> = Vec::new();
    let free_len = free.len() as f64;
    for (i, &v) in free.iter().enumerate() {
        let Some(nbs) = neighbors.get(&v) else {
            continue;
        };
        let x: f64 = nbs.iter().map(|p| p.0).sum::<f64>() / nbs.len() as f64;
        let y: f64 = nbs.iter().map(|p| p.1).sum::<f64>() / nbs.len() as f64;
        let ang = if x.hypot(y) <= 1e-15 {
            TAU * i as f64 / free_len
        } else {
            let yy = if y.abs() <= 1e-15 { 0.0 } else { y };
            yy.atan2(x).rem_euclid(TAU)
        };
        new_angles.push((v, ang));
    }

    let active_set: HashSet<usize> = new_angles.iter().map(|&(v, _)| v).collect();
    new_angles.sort_by(|a, b| a.1.total_cmp(&b.1));
    let mut it = new_angles.into_iter().map(|(v, _)| v);
    for slot in free.iter_mut() {
        if active_set.contains(slot) {
            *slot = it.next().expect("active node count matches");
        }
    }

    let pair_order = [fixed.to_vec(), free.to_vec()];
    for (edge, w) in assign_winding_numbers(&pair_order, edges, total_nodes) {
        winding.insert(edge, w);
    }
}

fn sift_boundary(
    fixed: &[usize],
    free: &mut Vec<usize>,
    edges: &[(usize, usize)],
    winding: &mut HashMap<(usize, usize), isize>,
    original_count: usize,
    total_nodes: usize,
    inner_weight: isize,
) {
    if free.len() <= 1 {
        for &edge in edges {
            winding.insert(edge, 0);
        }
        return;
    }

    let mut pos = vec![0usize; total_nodes];
    for (i, &node) in fixed.iter().enumerate() {
        pos[node] = i;
    }
    for (i, &node) in free.iter().enumerate() {
        pos[node] = i;
    }

    let mut incident: HashMap<usize, Vec<(usize, usize)>> = HashMap::new();
    for &edge in edges {
        incident.entry(edge.1).or_default().push(edge);
    }

    let eval_cross = |first: (usize, usize),
                      second: (usize, usize),
                      p: &[usize],
                      w: &HashMap<(usize, usize), isize>|
     -> isize {
        let count = pair_crossings(first, second, p, w);
        if is_inner(first, original_count) && is_inner(second, original_count) {
            count * inner_weight
        } else {
            count
        }
    };

    let snapshot = free.to_vec();
    for node in snapshot {
        let Some(mut moving) = incident.get(&node).cloned() else {
            continue;
        };
        if moving.is_empty() {
            continue;
        }
        moving.sort_by_key(|edge| pos[edge.0]);
        let cur_idx = free.iter().position(|&v| v == node).expect("node in free");
        free.remove(cur_idx);
        free.insert(0, node);
        for (i, &member) in free.iter().enumerate() {
            pos[member] = i;
        }
        for &edge in &moving {
            winding.insert(edge, 1);
        }

        let mut best_position = 0usize;
        let mut best_offsets = vec![1isize; moving.len()];
        let mut best_change = 0isize;
        let mut change = 0isize;
        let mut parting = 0usize;

        for position in 0..(free.len() - 1) {
            while parting < 2 * moving.len() {
                let edge = moving[parting % moving.len()];
                let before: isize = edges
                    .iter()
                    .filter(|&&o| o != edge)
                    .map(|&o| eval_cross(edge, o, &pos, winding))
                    .sum();
                *winding.get_mut(&edge).expect("edge in winding") -= 1;
                let after: isize = edges
                    .iter()
                    .filter(|&&o| o != edge)
                    .map(|&o| eval_cross(edge, o, &pos, winding))
                    .sum();
                if after > before {
                    *winding.get_mut(&edge).expect("edge in winding") += 1;
                    break;
                }
                change += after - before;
                parting += 1;
            }

            if position == 0 || change < best_change {
                best_position = position;
                best_change = change;
                best_offsets = moving.iter().map(|e| winding[e]).collect();
            }
            if position + 1 < free.len() {
                let successor = free[position + 1];
                let empty = Vec::new();
                let succ_edges = incident.get(&successor).unwrap_or(&empty);
                for &a in &moving {
                    for &b in succ_edges {
                        change -= eval_cross(a, b, &pos, winding);
                    }
                }
                free.swap(position, position + 1);
                pos[successor] = position;
                pos[node] = position + 1;
                for &a in &moving {
                    for &b in succ_edges {
                        change += eval_cross(a, b, &pos, winding);
                    }
                }
            }
        }

        let now_idx = free.iter().position(|&v| v == node).expect("node in free");
        free.remove(now_idx);
        free.insert(best_position, node);
        for (i, &member) in free.iter().enumerate() {
            pos[member] = i;
        }
        for (&edge, &off) in moving.iter().zip(best_offsets.iter()) {
            winding.insert(edge, off);
        }
    }
}

fn run_cartesian_barycenter(
    hierarchy: &ProperHierarchy,
    rounds: usize,
) -> Result<LayerOrderAndWinding, RadialError> {
    let k = hierarchy.layers.len();
    let total_nodes = hierarchy.total_nodes;
    let original_count = hierarchy.original_count;
    let mut order = hierarchy.layers.clone();
    if k < 2 {
        return Ok((order, HashMap::new()));
    }

    let mut boundaries = vec![Vec::new(); k - 1];
    let mut inner_boundaries = vec![Vec::new(); k - 1];
    for &edge in &hierarchy.edges {
        let l = hierarchy.node_to_layer[edge.0];
        boundaries[l].push(edge);
        if is_inner(edge, original_count) {
            inner_boundaries[l].push(edge);
        }
    }

    let mut winding = assign_winding_numbers(&order, &hierarchy.edges, total_nodes);
    let mut scores = score_bands(
        &order,
        &boundaries,
        &inner_boundaries,
        &winding,
        total_nodes,
    );
    if scores.iter().any(|&(inner, _)| inner > 0) {
        order_dummy_chains(&mut order, &inner_boundaries, original_count)?;
        winding = assign_winding_numbers(&order, &hierarchy.edges, total_nodes);
        scores = score_bands(
            &order,
            &boundaries,
            &inner_boundaries,
            &winding,
            total_nodes,
        );
    }

    let mut best = order.clone();
    let mut best_winding = winding.clone();
    let mut best_score = total_score(&scores);

    for _ in 0..rounds {
        let before_round = best_score;
        let dirs: &[bool] = if k == 2 { &[true] } else { &[true, false] };
        for &downward in dirs {
            if downward {
                for layer in 0..(k - 1) {
                    let fixed = order[layer].clone();
                    cartesian_barycenter_boundary(
                        &fixed,
                        &mut order[layer + 1],
                        &boundaries[layer],
                        &mut winding,
                        total_nodes,
                    );
                }
            } else {
                for layer in (0..(k - 1)).rev() {
                    let fixed = order[layer + 1].clone();
                    let rev_edges: Vec<(usize, usize)> =
                        boundaries[layer].iter().map(|&(u, v)| (v, u)).collect();
                    let mut rev_winding: HashMap<(usize, usize), isize> = boundaries[layer]
                        .iter()
                        .map(|&(u, v)| ((v, u), -winding[&(u, v)]))
                        .collect();
                    cartesian_barycenter_boundary(
                        &fixed,
                        &mut order[layer],
                        &rev_edges,
                        &mut rev_winding,
                        total_nodes,
                    );
                    for &(u, v) in &boundaries[layer] {
                        winding.insert((u, v), -rev_winding[&(v, u)]);
                    }
                }
            }
            winding = assign_winding_numbers(&order, &hierarchy.edges, total_nodes);
            scores = score_bands(
                &order,
                &boundaries,
                &inner_boundaries,
                &winding,
                total_nodes,
            );
            let current = total_score(&scores);
            if current < best_score {
                best = order.clone();
                best_winding = winding.clone();
                best_score = current;
            }
        }
        if best_score == (0, 0) || best_score == before_round {
            break;
        }
        order = best.clone();
        winding = best_winding.clone();
    }

    Ok((best, best_winding))
}

fn run_two_layer_sifting(
    hierarchy: &ProperHierarchy,
    rounds: usize,
) -> Result<LayerOrderAndWinding, RadialError> {
    let k = hierarchy.layers.len();
    let total_nodes = hierarchy.total_nodes;
    let original_count = hierarchy.original_count;
    let mut order = hierarchy.layers.clone();
    if k < 2 {
        return Ok((order, HashMap::new()));
    }

    let mut boundaries = vec![Vec::new(); k - 1];
    let mut inner_boundaries = vec![Vec::new(); k - 1];
    for &edge in &hierarchy.edges {
        let l = hierarchy.node_to_layer[edge.0];
        boundaries[l].push(edge);
        if is_inner(edge, original_count) {
            inner_boundaries[l].push(edge);
        }
    }

    let mut winding: HashMap<(usize, usize), isize> =
        hierarchy.edges.iter().map(|&e| (e, 0)).collect();
    let mut scores = score_bands(
        &order,
        &boundaries,
        &inner_boundaries,
        &winding,
        total_nodes,
    );
    if scores.iter().any(|&(inner, _)| inner > 0) {
        order_dummy_chains(&mut order, &inner_boundaries, original_count)?;
        scores = score_bands(
            &order,
            &boundaries,
            &inner_boundaries,
            &winding,
            total_nodes,
        );
    }

    let mut best = order.clone();
    let mut best_winding = winding.clone();
    let mut best_score = total_score(&scores);
    let inner_weight = hierarchy.edges.len() as isize;

    for _ in 0..rounds {
        let before_round = best_score;
        let fixed = order[0].clone();
        sift_boundary(
            &fixed,
            &mut order[1],
            &boundaries[0],
            &mut winding,
            original_count,
            total_nodes,
            inner_weight,
        );
        scores = score_bands(
            &order,
            &boundaries,
            &inner_boundaries,
            &winding,
            total_nodes,
        );
        let current = total_score(&scores);
        if current < best_score {
            best = order.clone();
            best_winding = winding.clone();
            best_score = current;
        }
        if best_score == (0, 0) || best_score == before_round {
            break;
        }
        order = best.clone();
        winding = best_winding.clone();
    }

    if best[1].len() == 1 {
        for &edge in &boundaries[0] {
            best_winding.insert(edge, 0);
        }
    } else {
        balance_level_rotation(&mut best, &mut best_winding, 1, &boundaries[0], &[]);
    }

    Ok((best, best_winding))
}

fn nx_topological_sort(n: usize, adj: &[Vec<usize>]) -> Option<Vec<usize>> {
    let mut indeg = vec![0usize; n];
    for list in adj {
        for &v in list {
            indeg[v] += 1;
        }
    }
    let mut zero: Vec<usize> = (0..n).filter(|&v| indeg[v] == 0).collect();
    let mut result = Vec::with_capacity(n);
    while !zero.is_empty() {
        let mut next_zero = Vec::new();
        for &u in &zero {
            result.push(u);
            for &v in &adj[u] {
                indeg[v] -= 1;
                if indeg[v] == 0 {
                    next_zero.push(v);
                }
            }
        }
        zero = next_zero;
    }
    (result.len() == n).then_some(result)
}

fn global_radial_sifting(
    hierarchy: &ProperHierarchy,
    order: &mut [Vec<usize>],
    winding: &mut HashMap<(usize, usize), isize>,
    rounds: usize,
) {
    let k = order.len();
    let edge_list = &hierarchy.edges;
    if k == 0 || edge_list.is_empty() {
        return;
    }
    let original_count = hierarchy.original_count;
    let total_nodes = hierarchy.total_nodes;
    let node_layers = &hierarchy.node_to_layer;
    let mut work_order = order.to_vec();
    let mut work_winding = winding.clone();
    let at_center = work_order[0].len() == 1;

    let mut bands = vec![Vec::new(); k - 1];
    let mut inner_by_level = vec![Vec::new(); k];
    let mut next_dummy: HashMap<usize, usize> = HashMap::new();
    let mut prev_dummy: HashMap<usize, usize> = HashMap::new();
    for &edge in edge_list {
        let (u, v) = edge;
        bands[node_layers[u]].push(edge);
        if is_inner(edge, original_count) {
            inner_by_level[node_layers[v]].push(edge);
            next_dummy.insert(u, v);
            prev_dummy.insert(v, u);
        }
    }

    for (level, nodes) in work_order.iter().enumerate() {
        if nodes.len() == 1 {
            if level > 0 {
                for &edge in &bands[level - 1] {
                    work_winding.insert(edge, 0);
                }
            }
            if level < k - 1 {
                for &edge in &bands[level] {
                    work_winding.insert(edge, 0);
                }
            }
        }
    }

    // Ensure every inner segment has winding 0 before building the global block order.
    for level in 1..k {
        if inner_by_level[level].is_empty() {
            continue;
        }
        let common = inner_by_level[level]
            .iter()
            .map(|e| work_winding[e])
            .min()
            .unwrap_or(0);
        for &edge in &bands[level - 1] {
            *work_winding.get_mut(&edge).expect("edge exists") -= common;
        }
    }
    for level in 1..k {
        if inner_by_level[level].is_empty() {
            continue;
        }
        if inner_by_level[level]
            .iter()
            .any(|e| work_winding[e] < 0 || work_winding[e] > 1)
        {
            let common = inner_by_level[level]
                .iter()
                .map(|e| work_winding[e])
                .min()
                .unwrap_or(0);
            for &edge in &bands[level - 1] {
                *work_winding.get_mut(&edge).expect("edge exists") -= common;
            }
        }
        let wraps: HashSet<usize> = inner_by_level[level]
            .iter()
            .filter(|&&e| work_winding[&e] == 1)
            .map(|&e| e.1)
            .collect();
        if !wraps.is_empty() {
            let steps = work_order[level]
                .iter()
                .enumerate()
                .filter(|(_, n)| wraps.contains(n))
                .map(|(i, _)| i + 1)
                .max()
                .unwrap_or(0) as isize;
            let outgoing = if level < k - 1 {
                bands[level].as_slice()
            } else {
                &[]
            };
            rotate_level(
                &mut work_order,
                &mut work_winding,
                level,
                steps,
                &bands[level - 1],
                outgoing,
            );
        }
    }

    let mut blocks: Vec<Vec<usize>> = Vec::new();
    let mut seen = vec![false; total_nodes];
    for (level, nodes) in work_order.iter().enumerate() {
        if at_center && level == 0 {
            continue;
        }
        for &node in nodes {
            if seen[node] {
                continue;
            }
            if node < original_count {
                blocks.push(vec![node]);
                seen[node] = true;
            } else if !prev_dummy.contains_key(&node) {
                let mut chain = vec![node];
                seen[node] = true;
                let mut current = node;
                while let Some(&nxt) = next_dummy.get(&current) {
                    chain.push(nxt);
                    seen[nxt] = true;
                    current = nxt;
                }
                blocks.push(chain);
            }
        }
    }
    if blocks.len() <= 1 {
        return;
    }

    let mut node_to_block = vec![0usize; total_nodes];
    for (bi, block) in blocks.iter().enumerate() {
        for &v in block {
            node_to_block[v] = bi;
        }
    }

    // Build precedence DAG preserving edge insertion order (matching nx.DiGraph).
    let mut prec_adj: Vec<Vec<usize>> = vec![Vec::new(); blocks.len()];
    let mut prec_seen: Vec<HashSet<usize>> = vec![HashSet::new(); blocks.len()];
    for (level, nodes) in work_order.iter().enumerate() {
        if at_center && level == 0 {
            continue;
        }
        for pair in nodes.windows(2) {
            let u = node_to_block[pair[0]];
            let v = node_to_block[pair[1]];
            if prec_seen[u].insert(v) {
                prec_adj[u].push(v);
            }
        }
    }

    let mut block_order = if let Some(topo) = nx_topological_sort(blocks.len(), &prec_adj) {
        topo
    } else {
        let mut norm_pos = vec![0.0_f64; total_nodes];
        for nodes in &work_order {
            let size = nodes.len().max(1) as f64;
            for (idx, &node) in nodes.iter().enumerate() {
                norm_pos[node] = (idx as f64 + 0.5) / size;
            }
        }
        let mut ord: Vec<usize> = (0..blocks.len()).collect();
        ord.sort_by(|&a, &b| {
            let sa = blocks[a].iter().map(|&v| norm_pos[v]).sum::<f64>() / blocks[a].len() as f64;
            let sb = blocks[b].iter().map(|&v| norm_pos[v]).sum::<f64>() / blocks[b].len() as f64;
            sa.total_cmp(&sb).then_with(|| a.cmp(&b))
        });
        let mut block_rank = vec![0usize; blocks.len()];
        for (idx, &bi) in ord.iter().enumerate() {
            block_rank[bi] = idx;
        }
        for (level, nodes) in work_order.iter_mut().enumerate() {
            if at_center && level == 0 {
                continue;
            }
            nodes.sort_by_key(|&v| block_rank[node_to_block[v]]);
        }
        for &edge in edge_list {
            if is_inner(edge, original_count) {
                work_winding.insert(edge, 0);
            }
        }
        ord
    };

    let block_layer_node: Vec<HashMap<usize, usize>> = blocks
        .iter()
        .map(|b| b.iter().map(|&v| (node_layers[v], v)).collect())
        .collect();
    let mut block_band_edges: Vec<HashMap<usize, Vec<(usize, usize)>>> =
        vec![HashMap::new(); blocks.len()];
    let mut block_in: Vec<Vec<(usize, (usize, usize))>> = vec![Vec::new(); blocks.len()];
    let mut block_out: Vec<Vec<(usize, (usize, usize))>> = vec![Vec::new(); blocks.len()];
    for (level, band_edges) in bands.iter().enumerate() {
        if at_center && level == 0 {
            continue;
        }
        for &edge in band_edges {
            let bu = node_to_block[edge.0];
            let bv = node_to_block[edge.1];
            block_band_edges[bu].entry(level).or_default().push(edge);
            if bv != bu {
                block_band_edges[bv].entry(level).or_default().push(edge);
                block_out[bu].push((level, edge));
                block_in[bv].push((level, edge));
            }
        }
    }

    let mut pos = build_positions(&work_order, total_nodes);

    let swap_blocks = |b1: usize,
                       b2: usize,
                       wo: &mut [Vec<usize>],
                       p: &mut [usize],
                       ww: &HashMap<(usize, usize), isize>|
     -> isize {
        let mut shared = Vec::new();
        for &level in block_layer_node[b1].keys() {
            if block_layer_node[b2].contains_key(&level) {
                shared.push(level);
            }
        }
        if shared.is_empty() {
            return 0;
        }
        let mut affected_set = HashSet::new();
        for &level in &shared {
            if level > 0 && !(at_center && level - 1 == 0) {
                affected_set.insert(level - 1);
            }
            if level < bands.len() {
                affected_set.insert(level);
            }
        }
        let mut delta = 0isize;
        for &band_level in &affected_set {
            if let (Some(e1s), Some(e2s)) = (
                block_band_edges[b1].get(&band_level),
                block_band_edges[b2].get(&band_level),
            ) {
                for &e1 in e1s {
                    for &e2 in e2s {
                        delta -= pair_crossings(e1, e2, p, ww);
                    }
                }
            }
        }
        for &level in &shared {
            let n1 = block_layer_node[b1][&level];
            let n2 = block_layer_node[b2][&level];
            let i1 = p[n1];
            let i2 = p[n2];
            wo[level].swap(i1, i2);
            p.swap(n1, n2);
        }
        for &band_level in &affected_set {
            if let (Some(e1s), Some(e2s)) = (
                block_band_edges[b1].get(&band_level),
                block_band_edges[b2].get(&band_level),
            ) {
                for &e1 in e1s {
                    for &e2 in e2s {
                        delta += pair_crossings(e1, e2, p, ww);
                    }
                }
            }
        }
        delta
    };

    let move_block = |bi: usize,
                      mut cur_idx: usize,
                      target_idx: usize,
                      bo: &mut [usize],
                      wo: &mut [Vec<usize>],
                      p: &mut [usize],
                      ww: &HashMap<(usize, usize), isize>|
     -> isize {
        let mut delta = 0isize;
        while cur_idx > target_idx {
            let other = bo[cur_idx - 1];
            delta += swap_blocks(other, bi, wo, p, ww);
            bo.swap(cur_idx - 1, cur_idx);
            cur_idx -= 1;
        }
        while cur_idx < target_idx {
            let other = bo[cur_idx + 1];
            delta += swap_blocks(bi, other, wo, p, ww);
            bo.swap(cur_idx, cur_idx + 1);
            cur_idx += 1;
        }
        delta
    };

    let n_blocks = block_order.len();
    for _ in 0..rounds {
        let mut improved = false;
        let mut rank_in_order = vec![0usize; blocks.len()];
        for (idx, &bi) in block_order.iter().enumerate() {
            rank_in_order[bi] = idx;
        }
        let mut sift_list: Vec<usize> = (0..blocks.len()).collect();
        sift_list.sort_by_key(|&bi| {
            let deg = (block_in[bi].len() + block_out[bi].len()) as isize;
            (-deg, rank_in_order[bi])
        });

        for bi in sift_list {
            let inc_in = &block_in[bi];
            let inc_out = &block_out[bi];
            if inc_in.is_empty() && inc_out.is_empty() {
                continue;
            }
            if blocks[bi].len() == 1 && work_order[node_layers[blocks[bi][0]]].len() == 1 {
                continue;
            }
            let mut inc_in_sorted = inc_in.clone();
            inc_in_sorted.sort_by_key(|item| pos[item.1.0]);
            let mut inc_out_sorted = inc_out.clone();
            inc_out_sorted.sort_by_key(|item| pos[item.1.1]);
            let in_layer = node_layers[blocks[bi][0]];
            let out_layer = node_layers[*blocks[bi].last().expect("non-empty block")];

            let orig_idx = block_order
                .iter()
                .position(|&x| x == bi)
                .expect("block in order");
            let orig_w: Vec<((usize, usize), isize)> = inc_in_sorted
                .iter()
                .chain(inc_out_sorted.iter())
                .map(|&(_, e)| (e, work_winding[&e]))
                .collect();
            let mut best_idx = orig_idx;
            let mut best_w = orig_w.clone();
            let mut best_delta = 0isize;
            let mut best_abs_w: isize = orig_w.iter().map(|(_, v)| v.abs()).sum();

            let mut cur_delta = move_block(
                bi,
                orig_idx,
                0,
                &mut block_order,
                &mut work_order,
                &mut pos,
                &work_winding,
            );
            for &(level, edge) in &inc_in_sorted {
                let band = &bands[level];
                cur_delta -= band
                    .iter()
                    .filter(|&&o| o != edge)
                    .map(|&o| pair_crossings(edge, o, &pos, &work_winding))
                    .sum::<isize>();
                work_winding.insert(edge, 1);
                cur_delta += band
                    .iter()
                    .filter(|&&o| o != edge)
                    .map(|&o| pair_crossings(edge, o, &pos, &work_winding))
                    .sum::<isize>();
            }
            for &(level, edge) in &inc_out_sorted {
                let band = &bands[level];
                cur_delta -= band
                    .iter()
                    .filter(|&&o| o != edge)
                    .map(|&o| pair_crossings(edge, o, &pos, &work_winding))
                    .sum::<isize>();
                work_winding.insert(edge, -1);
                cur_delta += band
                    .iter()
                    .filter(|&&o| o != edge)
                    .map(|&o| pair_crossings(edge, o, &pos, &work_winding))
                    .sum::<isize>();
            }

            let mut part_in = 0usize;
            let mut part_out = 0usize;
            let mut moved_in = true;
            let mut moved_out = true;
            for idx in 0..n_blocks {
                if moved_in {
                    while part_in < 2 * inc_in_sorted.len() {
                        let (level, edge) = inc_in_sorted[part_in % inc_in_sorted.len()];
                        let band = &bands[level];
                        let before: isize = band
                            .iter()
                            .filter(|&&o| o != edge)
                            .map(|&o| pair_crossings(edge, o, &pos, &work_winding))
                            .sum();
                        *work_winding.get_mut(&edge).expect("edge exists") -= 1;
                        let after: isize = band
                            .iter()
                            .filter(|&&o| o != edge)
                            .map(|&o| pair_crossings(edge, o, &pos, &work_winding))
                            .sum();
                        if after > before {
                            *work_winding.get_mut(&edge).expect("edge exists") += 1;
                            break;
                        }
                        cur_delta += after - before;
                        part_in += 1;
                    }
                }
                if moved_out {
                    while part_out < 2 * inc_out_sorted.len() {
                        let (level, edge) = inc_out_sorted[part_out % inc_out_sorted.len()];
                        let band = &bands[level];
                        let before: isize = band
                            .iter()
                            .filter(|&&o| o != edge)
                            .map(|&o| pair_crossings(edge, o, &pos, &work_winding))
                            .sum();
                        *work_winding.get_mut(&edge).expect("edge exists") += 1;
                        let after: isize = band
                            .iter()
                            .filter(|&&o| o != edge)
                            .map(|&o| pair_crossings(edge, o, &pos, &work_winding))
                            .sum();
                        if after > before {
                            *work_winding.get_mut(&edge).expect("edge exists") -= 1;
                            break;
                        }
                        cur_delta += after - before;
                        part_out += 1;
                    }
                }

                let cur_abs_w: isize = inc_in_sorted
                    .iter()
                    .chain(inc_out_sorted.iter())
                    .map(|&(_, e)| work_winding[&e].abs())
                    .sum();
                if cur_delta < best_delta || (cur_delta == best_delta && cur_abs_w < best_abs_w) {
                    best_delta = cur_delta;
                    best_idx = idx;
                    best_abs_w = cur_abs_w;
                    best_w = inc_in_sorted
                        .iter()
                        .chain(inc_out_sorted.iter())
                        .map(|&(_, e)| (e, work_winding[&e]))
                        .collect();
                }

                if idx + 1 < n_blocks {
                    let other = block_order[idx + 1];
                    moved_in = block_layer_node[other].contains_key(&in_layer);
                    moved_out = block_layer_node[other].contains_key(&out_layer);
                    cur_delta += swap_blocks(bi, other, &mut work_order, &mut pos, &work_winding);
                    block_order.swap(idx, idx + 1);
                }
            }

            move_block(
                bi,
                n_blocks - 1,
                best_idx,
                &mut block_order,
                &mut work_order,
                &mut pos,
                &work_winding,
            );
            for (e, w) in best_w {
                work_winding.insert(e, w);
            }
            if best_delta < 0 {
                improved = true;
            }
        }
        if !improved {
            break;
        }
    }

    let work_score = (
        count_crossings(&work_order, edge_list, node_layers, &work_winding),
        edge_list
            .iter()
            .filter(|&&e| !is_inner(e, original_count))
            .map(|e| work_winding[e].unsigned_abs())
            .sum::<usize>(),
    );
    let orig_score = (
        count_crossings(order, edge_list, node_layers, winding),
        edge_list
            .iter()
            .filter(|&&e| !is_inner(e, original_count))
            .map(|e| winding[e].unsigned_abs())
            .sum::<usize>(),
    );
    if work_score <= orig_score {
        order.clone_from_slice(&work_order);
        *winding = work_winding;
    }
}

/// Run radial crossing reduction (`global-sifting`, falling back to `sifting` for `L <= 2`).
///
/// # Errors
///
/// Returns [`RadialError`] if `rounds == 0` or inner dummy segments fail disjointness checks.
pub fn reduce_crossings(
    hierarchy: &ProperHierarchy,
    rounds: usize,
) -> Result<RadialEmbedding, RadialError> {
    if rounds == 0 {
        return Err(RadialError::InvalidParameter(
            "rounds must be positive".into(),
        ));
    }
    let k = hierarchy.layers.len();
    if k < 2 {
        return Ok(RadialEmbedding {
            order: hierarchy.layers.clone(),
            winding: HashMap::new(),
            crossings: 0,
        });
    }

    if k <= 2 {
        let (order, winding) = run_two_layer_sifting(hierarchy, rounds)?;
        let crossings =
            count_crossings(&order, &hierarchy.edges, &hierarchy.node_to_layer, &winding);
        return Ok(RadialEmbedding {
            order,
            winding,
            crossings,
        });
    }

    let (mut best, mut best_winding) = run_cartesian_barycenter(hierarchy, rounds)?;
    let mut boundaries = vec![Vec::new(); k - 1];
    let mut inner_boundaries = vec![Vec::new(); k - 1];
    for &edge in &hierarchy.edges {
        let l = hierarchy.node_to_layer[edge.0];
        boundaries[l].push(edge);
        if is_inner(edge, hierarchy.original_count) {
            inner_boundaries[l].push(edge);
        }
    }

    let scores = score_bands(
        &best,
        &boundaries,
        &inner_boundaries,
        &best_winding,
        hierarchy.total_nodes,
    );
    let best_score = total_score(&scores);
    if best_score.0 == 0 && best_score.1 > 0 {
        global_radial_sifting(hierarchy, &mut best, &mut best_winding, rounds);
    }

    for layer in 0..(k - 1) {
        if best[layer + 1].len() == 1 {
            for &edge in &boundaries[layer] {
                best_winding.insert(edge, 0);
            }
        } else {
            let outgoing = if layer + 1 < boundaries.len() {
                boundaries[layer + 1].as_slice()
            } else {
                &[]
            };
            balance_level_rotation(
                &mut best,
                &mut best_winding,
                layer + 1,
                &boundaries[layer],
                outgoing,
            );
        }
    }

    let crossings = count_crossings(
        &best,
        &hierarchy.edges,
        &hierarchy.node_to_layer,
        &best_winding,
    );
    Ok(RadialEmbedding {
        order: best,
        winding: best_winding,
        crossings,
    })
}
