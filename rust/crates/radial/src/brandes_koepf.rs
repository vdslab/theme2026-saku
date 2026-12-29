//! Four-direction Brandes--Köpf within-layer coordinate assignment for radial hierarchies.
//!
//! Mirrors `src/radial_layout/brandes_koepf.py` (`compact_globally = false`).

use std::collections::{HashMap, HashSet};

use layout_core::topological_order;

/// Compute within-layer horizontal coordinates using four-pass Brandes--Köpf.
///
/// Returns a vector indexed by node ID (`None` for excluded nodes such as a singleton center).
#[must_use]
pub fn assign_within_layer_coordinates(
    layers: &[(usize, Vec<usize>)],
    edges: &[(usize, usize)],
    original_count: usize,
    total_nodes: usize,
    separation: &HashMap<usize, f64>,
) -> Vec<Option<f64>> {
    let mut node_to_layer: Vec<Option<usize>> = vec![None; total_nodes];
    for (idx, (_, nodes)) in layers.iter().enumerate() {
        for &v in nodes {
            node_to_layer[v] = Some(idx);
        }
    }
    let conflicts =
        mark_inner_segment_conflicts(layers, edges, &node_to_layer, original_count, total_nodes);

    let mut assignments: Vec<Vec<Option<f64>>> = Vec::with_capacity(4);
    let mut horizontal_dirs = Vec::with_capacity(4);

    for align_with_predecessors in [true, false] {
        for left_to_right in [true, false] {
            let mut oriented: Vec<(usize, Vec<usize>)> = layers
                .iter()
                .map(|(lvl, nodes)| {
                    let mut list = nodes.clone();
                    if !left_to_right {
                        list.reverse();
                    }
                    (*lvl, list)
                })
                .collect();
            if !align_with_predecessors {
                oriented.reverse();
            }

            let root = vertical_alignment(
                &oriented,
                edges,
                &conflicts,
                align_with_predecessors,
                total_nodes,
            );
            let mut coords = horizontal_compaction(&oriented, &root, separation, total_nodes);
            if !left_to_right {
                for slot in coords.iter_mut().flatten() {
                    *slot = -*slot;
                }
            }
            assignments.push(coords);
            horizontal_dirs.push(left_to_right);
        }
    }

    align_to_narrowest(&mut assignments, &horizontal_dirs);

    let mut result = vec![None; total_nodes];
    for node in 0..total_nodes {
        if node_to_layer[node].is_none() {
            continue;
        }
        let mut vals = [
            assignments[0][node].unwrap_or(0.0),
            assignments[1][node].unwrap_or(0.0),
            assignments[2][node].unwrap_or(0.0),
            assignments[3][node].unwrap_or(0.0),
        ];
        vals.sort_by(f64::total_cmp);
        result[node] = Some((vals[1] + vals[2]) * 0.5);
    }
    result
}

fn mark_inner_segment_conflicts(
    layers: &[(usize, Vec<usize>)],
    edges: &[(usize, usize)],
    node_to_layer: &[Option<usize>],
    original_count: usize,
    total_nodes: usize,
) -> HashSet<(usize, usize)> {
    let mut pos = vec![0usize; total_nodes];
    for (_, nodes) in layers {
        for (idx, &v) in nodes.iter().enumerate() {
            pos[v] = idx;
        }
    }
    let mut by_boundary: Vec<Vec<(usize, usize)>> = vec![Vec::new(); layers.len()];
    for &edge in edges {
        if let Some(li) = node_to_layer[edge.0] {
            by_boundary[li].push(edge);
        }
    }

    let mut conflicts = HashSet::new();
    for (li, boundary_edges) in by_boundary.iter().enumerate() {
        if boundary_edges.is_empty() || li + 1 >= layers.len() {
            continue;
        }
        let sources = &layers[li].1;
        let mut inner_targets: HashMap<usize, Vec<isize>> = HashMap::new();
        for &(u, v) in boundary_edges {
            if u >= original_count && v >= original_count {
                inner_targets.entry(u).or_default().push(pos[v] as isize);
            }
        }
        if inner_targets.is_empty() {
            continue;
        }

        let mut left_max = HashMap::with_capacity(sources.len());
        let mut bound = -1isize;
        for &node in sources {
            left_max.insert(node, bound);
            if let Some(targets) = inner_targets.get(&node) {
                for &t in targets {
                    bound = bound.max(t);
                }
            }
        }
        let mut right_min = HashMap::with_capacity(sources.len());
        bound = layers[li + 1].1.len() as isize;
        for &node in sources.iter().rev() {
            right_min.insert(node, bound);
            if let Some(targets) = inner_targets.get(&node) {
                for &t in targets {
                    bound = bound.min(t);
                }
            }
        }
        for &(u, v) in boundary_edges {
            if (u < original_count || v < original_count)
                && !((left_max[&u]..=right_min[&u]).contains(&(pos[v] as isize)))
            {
                conflicts.insert((u, v));
            }
        }
    }
    conflicts
}

fn vertical_alignment(
    layers: &[(usize, Vec<usize>)],
    edges: &[(usize, usize)],
    conflicts: &HashSet<(usize, usize)>,
    align_with_predecessors: bool,
    total_nodes: usize,
) -> Vec<usize> {
    let mut nodes = Vec::new();
    let mut root: Vec<usize> = (0..total_nodes).collect();
    let mut align: Vec<usize> = (0..total_nodes).collect();
    let mut pos = vec![0usize; total_nodes];
    for (_, layer_nodes) in layers {
        for (idx, &v) in layer_nodes.iter().enumerate() {
            nodes.push(v);
            pos[v] = idx;
        }
    }

    let mut incident: Vec<Vec<usize>> = vec![Vec::new(); total_nodes];
    for &(u, v) in edges {
        let (fixed, free) = if align_with_predecessors {
            (u, v)
        } else {
            (v, u)
        };
        incident[fixed].push(free);
    }
    let mut neighbors: Vec<Vec<usize>> = vec![Vec::new(); total_nodes];
    for &fixed in &nodes {
        for &free in &incident[fixed] {
            neighbors[free].push(fixed);
        }
    }

    // `layers` is already in scan order (ascending for predecessor alignment, descending otherwise).
    for (_, layer_nodes) in layers.iter().skip(1) {
        let mut last_aligned: isize = -1;
        for &node in layer_nodes {
            let nbs = &neighbors[node];
            if nbs.is_empty() {
                continue;
            }
            let left = (nbs.len() - 1) / 2;
            let right = nbs.len() / 2;
            let medians: &[usize] = if left == right {
                &[left]
            } else {
                &[left, right]
            };
            for &mi in medians {
                let nb = nbs[mi];
                let edge = if align_with_predecessors {
                    (nb, node)
                } else {
                    (node, nb)
                };
                if align[node] == node
                    && !conflicts.contains(&edge)
                    && last_aligned < pos[nb] as isize
                {
                    align[nb] = node;
                    root[node] = root[nb];
                    align[node] = root[node];
                    last_aligned = pos[nb] as isize;
                }
            }
        }
    }

    root
}

fn horizontal_compaction(
    layers: &[(usize, Vec<usize>)],
    root: &[usize],
    separation: &HashMap<usize, f64>,
    total_nodes: usize,
) -> Vec<Option<f64>> {
    // Map active root blocks to compact indices in insertion order (matching Python dict).
    let mut block_id_of: Vec<Option<usize>> = vec![None; total_nodes];
    let mut block_node_order: Vec<usize> = Vec::new();
    for (_, nodes) in layers {
        for &v in nodes {
            let r = root[v];
            if block_id_of[r].is_none() {
                block_id_of[r] = Some(block_node_order.len());
                block_node_order.push(r);
            }
        }
    }
    let nb = block_node_order.len();
    let mut edge_gap: HashMap<(usize, usize), f64> = HashMap::new();
    let mut succs: Vec<Vec<usize>> = vec![Vec::new(); nb];
    let mut preds: Vec<Vec<(usize, f64)>> = vec![Vec::new(); nb];

    for (lvl, nodes) in layers {
        let gap = separation[lvl];
        for pair in nodes.windows(2) {
            let a = block_id_of[root[pair[0]]].expect("block exists");
            let b = block_id_of[root[pair[1]]].expect("block exists");
            let entry = edge_gap.entry((a, b)).or_insert_with(|| {
                succs[a].push(b);
                0.0
            });
            if gap > *entry {
                *entry = gap;
            }
        }
    }
    let mut block_edges = Vec::with_capacity(edge_gap.len());
    for a in 0..nb {
        for &b in &succs[a] {
            let g = edge_gap[&(a, b)];
            preds[b].push((a, g));
            block_edges.push((a, b));
        }
    }

    // Partition blocks into classes by BFS from first unvisited block.
    let mut class_id: Vec<Option<usize>> = vec![None; nb];
    let mut classes: Vec<Vec<usize>> = Vec::new();
    for (_, nodes) in layers {
        for &v in nodes {
            let b = block_id_of[root[v]].expect("block exists");
            if class_id[b].is_some() {
                continue;
            }
            let cid = classes.len();
            let mut members = vec![b];
            class_id[b] = Some(cid);
            let mut head = 0usize;
            while head < members.len() {
                let m = members[head];
                head += 1;
                for &s in &succs[m] {
                    if class_id[s].is_none() {
                        class_id[s] = Some(cid);
                        members.push(s);
                    }
                }
            }
            classes.push(members);
        }
    }

    let topo = topological_order(nb, &block_edges).expect("block graph must be acyclic");
    let mut block_coords = vec![0.0_f64; nb];
    for &b in &topo {
        let mut best = 0.0_f64;
        let mut has = false;
        let cb = class_id[b];
        for &(p, gap) in &preds[b] {
            if class_id[p] == cb {
                let cand = block_coords[p] + gap;
                if !has || cand > best {
                    best = cand;
                    has = true;
                }
            }
        }
        block_coords[b] = best;
    }

    for (cid, members) in classes.iter().enumerate() {
        let mut min_shift = f64::INFINITY;
        for &left in members {
            for &right in &succs[left] {
                if class_id[right] != Some(cid) {
                    let gap = edge_gap[&(left, right)];
                    let cand = block_coords[right] - block_coords[left] - gap;
                    if cand < min_shift {
                        min_shift = cand;
                    }
                }
            }
        }
        if min_shift.is_finite() {
            for &b in members {
                block_coords[b] += min_shift;
            }
        }
    }

    let mut coords = vec![None; total_nodes];
    for (_, nodes) in layers {
        for &v in nodes {
            let b = block_id_of[root[v]].expect("block exists");
            coords[v] = Some(block_coords[b]);
        }
    }
    coords
}

fn align_to_narrowest(assignments: &mut [Vec<Option<f64>>], horizontal_dirs: &[bool]) {
    let bounds: Vec<(f64, f64, f64)> = assignments
        .iter()
        .map(|a| {
            let mut lo = f64::INFINITY;
            let mut hi = f64::NEG_INFINITY;
            for v in a.iter().flatten() {
                lo = lo.min(*v);
                hi = hi.max(*v);
            }
            if !lo.is_finite() {
                (0.0, 0.0, 0.0)
            } else {
                (lo, hi, hi - lo)
            }
        })
        .collect();
    let ref_idx = (0..bounds.len())
        .min_by(|&a, &b| bounds[a].2.total_cmp(&bounds[b].2).then_with(|| a.cmp(&b)))
        .unwrap_or(0);
    let (ref_lo, ref_hi, _) = bounds[ref_idx];
    for (i, a) in assignments.iter_mut().enumerate() {
        let (lo, hi, _) = bounds[i];
        let shift = if horizontal_dirs[i] {
            ref_lo - lo
        } else {
            ref_hi - hi
        };
        for slot in a.iter_mut().flatten() {
            *slot += shift;
        }
    }
}
