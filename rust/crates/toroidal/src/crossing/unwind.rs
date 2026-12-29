//! Subtract a common integer winding per cyclically adjacent layer pair (UNWIND-LEVEL).
//!
//! Mirrors `torus_layout.crossing.unwind`.

use std::collections::HashMap;

use crate::error::ToroidalError;
use crate::subdivision::SubdividedGraph;

/// Normalize inner-segment windings without changing node orders.
///
/// # Errors
///
/// Returns [`ToroidalError::InvalidEmbedding`] if an edge does not connect cyclically
/// adjacent layers.
pub fn unwind_levels(
    sub: &SubdividedGraph,
    order: &[Vec<usize>],
    winding: &[i32],
    include_non_inner: bool,
) -> Result<(Vec<Vec<usize>>, Vec<i32>), ToroidalError> {
    let m = order.len();
    if m < 2 || sub.edges.is_empty() {
        return Ok((order.to_vec(), winding.to_vec()));
    }

    let mut location = vec![None; sub.node_count];
    for (layer_idx, nodes) in order.iter().enumerate() {
        for &node in nodes {
            location[node] = Some(layer_idx);
        }
    }

    let mut groups: Vec<Vec<(usize, i32)>> = vec![Vec::new(); m];
    let mut minimum: Vec<Option<i32>> = vec![None; m];
    let mut frequencies: Vec<HashMap<i32, usize>> = vec![HashMap::new(); m];

    for (edge_idx, &(u, v)) in sub.edges.iter().enumerate() {
        let (Some(source), Some(target)) = (location[u], location[v]) else {
            return Err(ToroidalError::InvalidEmbedding(
                "unwinding requires all edge endpoints in the order".to_string(),
            ));
        };
        let (pair, direction) = if m == 2 && source != target {
            (0, if source == 0 { 1 } else { -1 })
        } else if target == (source + 1) % m {
            (source, 1)
        } else if source == (target + 1) % m {
            (target, -1)
        } else {
            return Err(ToroidalError::InvalidEmbedding(
                "unwinding requires cyclic adjacent-layer segments".to_string(),
            ));
        };
        groups[pair].push((edge_idx, direction));
        let value = direction * winding[edge_idx];
        *frequencies[pair].entry(value).or_insert(0) += 1;
        if sub.is_dummy(u) && sub.is_dummy(v) {
            minimum[pair] = Some(match minimum[pair] {
                Some(cur) => cur.min(value),
                None => value,
            });
        }
    }

    if include_non_inner {
        for pair in 0..m {
            if minimum[pair].is_none() && !frequencies[pair].is_empty() {
                let best = frequencies[pair]
                    .iter()
                    .min_by_key(|&(&val, &freq)| (std::cmp::Reverse(freq), val.abs(), val))
                    .map(|(&val, _)| val);
                minimum[pair] = best;
            }
        }
    }

    if minimum.iter().all(|v| v.unwrap_or(0) == 0) {
        return Ok((order.to_vec(), winding.to_vec()));
    }

    let mut new_winding = winding.to_vec();
    for pair in 0..m {
        if let Some(shift) = minimum[pair]
            && shift != 0
        {
            for &(edge_idx, direction) in &groups[pair] {
                new_winding[edge_idx] -= direction * shift;
            }
        }
    }

    Ok((order.to_vec(), new_winding))
}
