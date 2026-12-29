//! Unsplit dummy-block vertical coordinate assignment.
//!
//! Mirrors `torus_layout.coordinates.blocks` (`split = False`).

use std::collections::HashSet;

use crate::domain::vertical_bounds;
use crate::error::ToroidalError;
use crate::subdivision::{SubdividedGraph, build_dummy_blocks};

/// Precedence DAG and feasible rank bounds for unsplit dummy blocks (in units of `min_gap`).
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct BlockConstraints {
    /// Topological ordering of block IDs.
    pub order: Vec<usize>,
    /// Unique predecessor block IDs for each block ID.
    pub predecessors: Vec<Vec<usize>>,
    /// Minimum rank (`>= max rank in any layer`).
    pub lower: Vec<usize>,
    /// Earliest feasible rank propagated through the precedence DAG.
    pub earliest: Vec<usize>,
    /// Maximum feasible rank within `period`.
    pub latest: Vec<usize>,
    /// Shared integer period (in units of `min_gap`).
    pub period: usize,
}

/// Build unsplit dummy-block constraints from the fixed layer order.
///
/// # Errors
///
/// Returns [`ToroidalError::UnsplitBlockOrderCycle`] if layer precedences between blocks cycle,
/// or [`ToroidalError::InvalidEmbedding`] if dummy paths are malformed.
pub fn prepare_dummy_blocks_unsplit(
    sub: &SubdividedGraph,
    order: &[Vec<usize>],
) -> Result<(Vec<usize>, BlockConstraints), ToroidalError> {
    let groups = build_dummy_blocks(sub)?;
    let n_blocks = groups.len();
    let mut block_of = vec![0usize; sub.node_count];
    for (b, group) in groups.iter().enumerate() {
        for &node in group {
            block_of[node] = b;
        }
    }

    let mut lower = vec![0usize; n_blocks];
    let mut trailing = vec![0usize; n_blocks];
    let mut pred_sets: Vec<HashSet<usize>> = vec![HashSet::new(); n_blocks];
    let mut predecessors: Vec<Vec<usize>> = vec![Vec::new(); n_blocks];
    let mut successors: Vec<Vec<usize>> = vec![Vec::new(); n_blocks];
    let mut seen_blocks = vec![false; n_blocks];
    let mut block_insert_order = Vec::with_capacity(n_blocks);

    for nodes in order {
        let len = nodes.len();
        for (rank, &node) in nodes.iter().enumerate() {
            let b = block_of[node];
            if !seen_blocks[b] {
                seen_blocks[b] = true;
                block_insert_order.push(b);
            }
            if rank > lower[b] {
                lower[b] = rank;
            }
            let trail = len - rank;
            if trail > trailing[b] {
                trailing[b] = trail;
            }
            if rank > 0 {
                let prev = block_of[nodes[rank - 1]];
                if pred_sets[b].insert(prev) {
                    predecessors[b].push(prev);
                    successors[prev].push(b);
                }
            }
        }
    }

    // Generation-by-generation topological sort matching Python's `graphlib.TopologicalSorter`.
    let mut indegree: Vec<usize> = predecessors.iter().map(Vec::len).collect();
    let mut ready: Vec<usize> = block_insert_order
        .iter()
        .copied()
        .filter(|&b| indegree[b] == 0)
        .collect();
    let mut sequence = Vec::with_capacity(block_insert_order.len());
    while !ready.is_empty() {
        let batch = std::mem::take(&mut ready);
        for b in batch {
            sequence.push(b);
            for &succ in &successors[b] {
                indegree[succ] -= 1;
                if indegree[succ] == 0 {
                    ready.push(succ);
                }
            }
        }
    }

    if sequence.len() != block_insert_order.len() {
        return Err(ToroidalError::UnsplitBlockOrderCycle);
    }

    let mut earliest = lower.clone();
    for &b in &sequence {
        for &succ in &successors[b] {
            let cand = earliest[b] + 1;
            if cand > earliest[succ] {
                earliest[succ] = cand;
            }
        }
    }

    let period = sequence
        .iter()
        .map(|&b| earliest[b] + trailing[b])
        .max()
        .unwrap_or(1);

    let mut latest: Vec<usize> = trailing.iter().map(|&t| period - t).collect();
    for &b in sequence.iter().rev() {
        for &succ in &successors[b] {
            let lim = latest[succ] - 1;
            if lim < latest[b] {
                latest[b] = lim;
            }
        }
        if latest[b] < lower[b] {
            return Err(ToroidalError::UnsplitBlockOrderCycle);
        }
    }

    Ok((
        block_of,
        BlockConstraints {
            order: sequence,
            predecessors,
            lower,
            earliest,
            latest,
            period,
        },
    ))
}

/// Place unsplit dummy blocks near the mean of per-node guide coordinates (in data units).
///
/// Mirrors `torus_layout.coordinates.blocks.place_dummy_blocks`.
#[must_use]
pub fn place_dummy_blocks_with_targets(
    sub: &SubdividedGraph,
    order: &[Vec<usize>],
    block_of: &[usize],
    constraints: &BlockConstraints,
    target_y_per_node: &[f64],
    min_gap: f64,
) -> Vec<(f64, f64)> {
    let n_blocks = constraints.lower.len();
    let mut sum_y = vec![0.0f64; n_blocks];
    let mut count_y = vec![0usize; n_blocks];
    for nodes in order {
        for &node in nodes {
            let b = block_of[node];
            sum_y[b] += target_y_per_node[node] / min_gap;
            count_y[b] += 1;
        }
    }

    let mut coords = vec![0.0f64; n_blocks];
    for &b in &constraints.order {
        let mut lo = constraints.lower[b] as f64;
        for &pred in &constraints.predecessors[b] {
            let cand = coords[pred] + 1.0;
            if cand > lo {
                lo = cand;
            }
        }
        let target = sum_y[b] / count_y[b].max(1) as f64;
        coords[b] = target.max(lo).min(constraints.latest[b] as f64);
    }

    let max_layer_size = sub.layers.iter().map(Vec::len).max().unwrap_or(1);
    let (y_min, y_max) = vertical_bounds(constraints.period as f64, max_layer_size);
    let mut lo = f64::INFINITY;
    let mut hi = f64::NEG_INFINITY;
    for &b in &constraints.order {
        let v = coords[b];
        if v < lo {
            lo = v;
        }
        if v > hi {
            hi = v;
        }
    }
    let shift = if lo.is_finite() && (lo <= y_min || hi >= y_max) {
        (y_min + y_max - lo - hi) / 2.0
    } else {
        0.0
    };

    let mut positions = vec![(0.0, 0.0); sub.node_count];
    for (layer_idx, nodes) in order.iter().enumerate() {
        let x = layer_idx as f64;
        for &node in nodes {
            positions[node] = (x, (coords[block_of[node]] + shift) * min_gap);
        }
    }
    positions
}

/// Place unsplit dummy blocks using the midpoint guide `(earliest[b] + latest[b]) / 2` (paper Sec. 4.3).
#[must_use]
pub fn place_dummy_blocks_midpoint(
    sub: &SubdividedGraph,
    order: &[Vec<usize>],
    block_of: &[usize],
    constraints: &BlockConstraints,
    min_gap: f64,
) -> Vec<(f64, f64)> {
    let target_y: Vec<f64> = (0..sub.node_count)
        .map(|node| {
            let b = block_of[node];
            0.5 * (constraints.earliest[b] + constraints.latest[b]) as f64 * min_gap
        })
        .collect();
    place_dummy_blocks_with_targets(sub, order, block_of, constraints, &target_y, min_gap)
}

#[cfg(test)]
mod tests {
    use layout_core::SimpleDigraph;

    use super::*;
    use crate::subdivision::{LayerAssignment, insert_dummy_nodes};

    #[test]
    fn places_unsplit_dummy_blocks_within_period() {
        let g = SimpleDigraph::from_indexed(3, vec![(0, 2), (1, 2)]).unwrap();
        let assign = LayerAssignment {
            layers: vec![vec![0], vec![1], vec![2]],
            torus_flags: vec![false, false],
        };
        let sub = insert_dummy_nodes(&g, &assign).unwrap();
        let (block_of, c) = prepare_dummy_blocks_unsplit(&sub, &sub.layers).unwrap();
        let pos = place_dummy_blocks_midpoint(&sub, &sub.layers, &block_of, &c, 1.0);
        assert_eq!(pos.len(), sub.node_count);
        assert!(c.period >= 2);
    }
}
