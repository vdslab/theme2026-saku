//! Four-pass Brandes--Koepf vertical alignment, compaction, and median balancing.
//!
//! Mirrors `torus_layout.coordinates.brandes_koepf` and `coordinates.api.compute_positions`.

use std::collections::{HashSet, VecDeque};

use crate::coordinates::periodic::{center_in_period, drawing_period, project_all_layers};
use crate::error::ToroidalError;
use crate::subdivision::SubdividedGraph;

struct DisjointBlocks {
    parent: Vec<usize>,
    layers: Vec<Vec<u64>>,
    sizes: Vec<usize>,
    words: usize,
}

impl DisjointBlocks {
    fn new(order: &[Vec<usize>], node_count: usize) -> Self {
        let words = order.len().div_ceil(64).max(1);
        let parent: Vec<usize> = (0..node_count).collect();
        let mut layers = vec![vec![0u64; words]; node_count];
        let sizes = vec![1usize; node_count];
        for (layer_idx, nodes) in order.iter().enumerate() {
            let w = layer_idx / 64;
            let bit = 1u64 << (layer_idx % 64);
            for &node in nodes {
                layers[node][w] |= bit;
            }
        }
        Self {
            parent,
            layers,
            sizes,
            words,
        }
    }

    fn find(&mut self, node: usize) -> usize {
        if self.parent[node] != node {
            let p = self.parent[node];
            self.parent[node] = self.find(p);
        }
        self.parent[node]
    }

    fn union(&mut self, first: usize, second: usize) -> bool {
        let mut r1 = self.find(first);
        let mut r2 = self.find(second);
        if r1 == r2 {
            return false;
        }
        for k in 0..self.words {
            if (self.layers[r1][k] & self.layers[r2][k]) != 0 {
                return false;
            }
        }
        if self.sizes[r1] < self.sizes[r2] {
            std::mem::swap(&mut r1, &mut r2);
        }
        self.parent[r2] = r1;
        for k in 0..self.words {
            self.layers[r1][k] |= self.layers[r2][k];
        }
        self.sizes[r1] += self.sizes[r2];
        true
    }

    fn block_of(&mut self) -> Vec<usize> {
        (0..self.parent.len()).map(|n| self.find(n)).collect()
    }
}

fn mark_conflicts(
    sub: &SubdividedGraph,
    order: &[Vec<usize>],
    winding: &[i32],
    node_to_layer: &[usize],
    positions: &[usize],
) -> Vec<bool> {
    let m = order.len();
    let mut conflicts = vec![false; sub.edges.len()];
    if m < 2 {
        return conflicts;
    }

    for fixed_layer in 0..m - 1 {
        let free_layer = fixed_layer + 1;
        let layer_edges: Vec<usize> = sub
            .edges
            .iter()
            .enumerate()
            .filter_map(|(eid, &(u, v))| {
                (node_to_layer[u] == fixed_layer
                    && node_to_layer[v] == free_layer
                    && !sub.torus_flags[eid]
                    && winding[eid] == 0)
                    .then_some(eid)
            })
            .collect();

        for i in 0..layer_edges.len() {
            let e1 = layer_edges[i];
            let (u1, v1) = sub.edges[e1];
            let first_inner = sub.is_dummy(u1) && sub.is_dummy(v1);
            for &e2 in &layer_edges[i + 1..] {
                let (u2, v2) = sub.edges[e2];
                if u1 == u2 || v1 == v2 {
                    continue;
                }
                let src_delta = positions[u1] as isize - positions[u2] as isize;
                let dst_delta = positions[v1] as isize - positions[v2] as isize;
                if src_delta * dst_delta >= 0 {
                    continue;
                }
                let second_inner = sub.is_dummy(u2) && sub.is_dummy(v2);
                if first_inner && !second_inner {
                    conflicts[e2] = true;
                } else if second_inner && !first_inner {
                    conflicts[e1] = true;
                } else if first_inner && second_inner {
                    conflicts[e1] = true;
                    conflicts[e2] = true;
                }
            }
        }
    }

    conflicts
}

fn vertical_alignment(
    sub: &SubdividedGraph,
    order: &[Vec<usize>],
    winding: &[i32],
    node_to_layer: &[usize],
    positions: &[usize],
    conflicts: &[bool],
    scan_forward: bool,
) -> Vec<usize> {
    let m = order.len();
    let mut dsu = DisjointBlocks::new(order, sub.node_count);
    let mut incoming: Vec<Vec<usize>> = vec![Vec::new(); sub.node_count];
    let mut outgoing: Vec<Vec<usize>> = vec![Vec::new(); sub.node_count];

    for (eid, &(u, v)) in sub.edges.iter().enumerate() {
        if sub.torus_flags[eid] || winding[eid] != 0 {
            continue;
        }
        incoming[v].push(eid);
        outgoing[u].push(eid);
    }

    let layer_scan: Vec<usize> = if scan_forward {
        (1..m).collect()
    } else {
        (0..m.saturating_sub(1)).rev().collect()
    };

    for layer in layer_scan {
        let fixed_layer = if scan_forward { layer - 1 } else { layer + 1 };
        let mut last_fixed_pos: isize = -1;
        for &node in &order[layer] {
            let mut source_edges: Vec<usize> = if scan_forward {
                incoming[node]
                    .iter()
                    .copied()
                    .filter(|&eid| node_to_layer[sub.edges[eid].0] == fixed_layer)
                    .collect()
            } else {
                outgoing[node]
                    .iter()
                    .copied()
                    .filter(|&eid| node_to_layer[sub.edges[eid].1] == fixed_layer)
                    .collect()
            };
            if source_edges.is_empty() {
                continue;
            }
            source_edges.sort_by_key(|&eid| {
                let fixed_node = if scan_forward {
                    sub.edges[eid].0
                } else {
                    sub.edges[eid].1
                };
                positions[fixed_node]
            });

            let mid = source_edges.len() / 2;
            let candidates: &[usize] = if source_edges.len() % 2 == 1 {
                &source_edges[mid..=mid]
            } else {
                &source_edges[mid - 1..=mid]
            };

            for &eid in candidates {
                if conflicts[eid] {
                    continue;
                }
                let fixed_node = if scan_forward {
                    sub.edges[eid].0
                } else {
                    sub.edges[eid].1
                };
                let fixed_pos = positions[fixed_node] as isize;
                if fixed_pos <= last_fixed_pos {
                    continue;
                }
                if dsu.union(node, fixed_node) {
                    last_fixed_pos = fixed_pos;
                    break;
                }
            }
        }
    }

    dsu.block_of()
}

fn horizontal_compaction(
    order: &[Vec<usize>],
    block_of: &[usize],
    node_count: usize,
    min_gap: f64,
) -> Result<Vec<f64>, ToroidalError> {
    let mut blocks: Vec<usize> = Vec::new();
    let mut seen_block = vec![false; node_count];
    for nodes in order {
        for &node in nodes {
            let b = block_of[node];
            if !seen_block[b] {
                seen_block[b] = true;
                blocks.push(b);
            }
        }
    }

    let mut constraints: HashSet<(usize, usize)> = HashSet::new();
    for nodes in order {
        let mut prev: Option<usize> = None;
        for &node in nodes {
            let b = block_of[node];
            if let Some(p) = prev
                && p != b
            {
                constraints.insert((p, b));
            }
            prev = Some(b);
        }
    }

    let mut graph: Vec<Vec<usize>> = vec![Vec::new(); node_count];
    let mut indegree = vec![0usize; node_count];
    for (p, b) in constraints {
        graph[p].push(b);
        indegree[b] += 1;
    }

    let mut block_y = vec![0.0f64; node_count];
    let mut queue: VecDeque<usize> = blocks
        .iter()
        .copied()
        .filter(|&b| indegree[b] == 0)
        .collect();
    let mut visited = 0usize;
    while let Some(b) = queue.pop_front() {
        visited += 1;
        let next_min = block_y[b] + min_gap;
        for &nb in &graph[b] {
            if next_min > block_y[nb] {
                block_y[nb] = next_min;
            }
            indegree[nb] -= 1;
            if indegree[nb] == 0 {
                queue.push_back(nb);
            }
        }
    }

    if visited != blocks.len() {
        return Err(ToroidalError::InvalidCoordinates(
            "alignment block constraints contain a cycle".to_string(),
        ));
    }

    Ok((0..node_count).map(|n| block_y[block_of[n]]).collect())
}

fn align_to_narrowest(variants: &mut [Vec<f64>], horizontal_dirs: &[bool]) {
    if variants.is_empty() {
        return;
    }
    let mut bounds: Vec<(f64, f64, f64)> = Vec::with_capacity(variants.len());
    for variant in variants.iter() {
        let mut lower = f64::INFINITY;
        let mut upper = f64::NEG_INFINITY;
        for &v in variant {
            if v < lower {
                lower = v;
            }
            if v > upper {
                upper = v;
            }
        }
        if !lower.is_finite() {
            lower = 0.0;
            upper = 0.0;
        }
        bounds.push((lower, upper, upper - lower));
    }

    let mut ref_idx = 0usize;
    let mut best_span = bounds[0].2;
    for (i, &(_, _, span)) in bounds.iter().enumerate().skip(1) {
        if span < best_span {
            best_span = span;
            ref_idx = i;
        }
    }
    let (ref_lower, ref_upper, _) = bounds[ref_idx];

    for ((variant, &fwd), &(lower, upper, _)) in
        variants.iter_mut().zip(horizontal_dirs).zip(&bounds)
    {
        let shift = if fwd {
            ref_lower - lower
        } else {
            ref_upper - upper
        };
        for v in variant.iter_mut() {
            *v += shift;
        }
    }
}

fn balanced_coordinates(variants: &[Vec<f64>], node_count: usize) -> Vec<f64> {
    let mut out = vec![0.0; node_count];
    let mut vals = [0.0f64; 4];
    for (node, slot) in out.iter_mut().enumerate() {
        for (k, variant) in variants.iter().enumerate() {
            vals[k] = variant[node];
        }
        vals.sort_by(f64::total_cmp);
        *slot = (vals[1] + vals[2]) / 2.0;
    }
    out
}

/// Compute 4-pass Brandes--Koepf positions (`x = layer_idx`, periodic-centered `y`).
///
/// Mirrors `torus_layout.coordinates.api.compute_positions`.
///
/// # Errors
///
/// Returns [`ToroidalError::InvalidCoordinates`] if compaction cycles or projection overflows period.
pub fn compute_bk_positions(
    sub: &SubdividedGraph,
    order: &[Vec<usize>],
    winding: &[i32],
    min_gap: f64,
    period_override: Option<f64>,
    project_periodic: bool,
) -> Result<(Vec<(f64, f64)>, f64), ToroidalError> {
    if order.is_empty() {
        return Ok((Vec::new(), min_gap));
    }

    let period = period_override.unwrap_or_else(|| drawing_period(order, min_gap));
    let mut node_to_layer = vec![0usize; sub.node_count];
    for (layer_idx, nodes) in order.iter().enumerate() {
        for &node in nodes {
            node_to_layer[node] = layer_idx;
        }
    }

    let mut variants: Vec<Vec<f64>> = Vec::with_capacity(4);
    let mut h_dirs: Vec<bool> = Vec::with_capacity(4);
    for scan_forward in [true, false] {
        for horizontal_forward in [true, false] {
            let oriented: Vec<Vec<usize>> = if horizontal_forward {
                order.to_vec()
            } else {
                order
                    .iter()
                    .map(|nodes| nodes.iter().copied().rev().collect())
                    .collect()
            };
            let mut positions = vec![0usize; sub.node_count];
            for nodes in &oriented {
                for (idx, &node) in nodes.iter().enumerate() {
                    positions[node] = idx;
                }
            }
            let conflicts = mark_conflicts(sub, &oriented, winding, &node_to_layer, &positions);
            let block_of = vertical_alignment(
                sub,
                &oriented,
                winding,
                &node_to_layer,
                &positions,
                &conflicts,
                scan_forward,
            );
            let mut y_vals = horizontal_compaction(&oriented, &block_of, sub.node_count, min_gap)?;
            if !horizontal_forward {
                for v in &mut y_vals {
                    *v = -*v;
                }
            }
            variants.push(y_vals);
            h_dirs.push(horizontal_forward);
        }
    }

    align_to_narrowest(&mut variants, &h_dirs);
    let mut y_by_node = balanced_coordinates(&variants, sub.node_count);
    center_in_period(&mut y_by_node, period, min_gap);
    if project_periodic {
        project_all_layers(&mut y_by_node, order, period, min_gap)?;
    }

    let mut positions = vec![(0.0, 0.0); sub.node_count];
    for (layer_idx, nodes) in order.iter().enumerate() {
        let x = layer_idx as f64;
        for &node in nodes {
            positions[node] = (x, y_by_node[node]);
        }
    }
    Ok((positions, period))
}
