//! Global k-level sifting crossing reduction (Bachmaier et al., 2011).
//!
//! Mirrors `src/cylindrical_layout/crossing_reduction.py` (`global-sifting`).

use std::collections::{HashMap, HashSet};

use crate::error::CylindricalError;
use crate::subdivision::ProperCyclicGraph;

/// Output of crossing reduction on a proper cyclic k-level graph.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct CyclicOrderingResult {
    /// Linear vertex order per cyclic layer (`0..layer_count`).
    pub order: Vec<Vec<usize>>,
    /// Total crossing count summed over all cyclic strips `i -> (i+1)%k`.
    pub crossings: usize,
}

fn strip_crossings(
    upper_order: &[usize],
    lower_order: &[usize],
    segments: &[(usize, usize)],
) -> usize {
    if segments.len() < 2 || lower_order.is_empty() {
        return 0;
    }
    let max_node = upper_order
        .iter()
        .chain(lower_order.iter())
        .copied()
        .max()
        .unwrap_or(0);
    let mut up_pos = vec![0usize; max_node + 1];
    let mut lo_pos = vec![0usize; max_node + 1];
    for (i, &v) in upper_order.iter().enumerate() {
        up_pos[v] = i;
    }
    for (i, &v) in lower_order.iter().enumerate() {
        lo_pos[v] = i;
    }

    let mut pairs: Vec<(usize, usize)> = segments
        .iter()
        .map(|&(u, v)| (up_pos[u], lo_pos[v]))
        .collect();
    pairs.sort_unstable();

    // Fenwick tree counting inversions among lower positions strictly greater than current.
    let max_lo = lower_order.len();
    let mut tree = vec![0usize; max_lo + 1];
    let mut crossings = 0usize;
    let mut i = 0usize;
    let m = pairs.len();
    while i < m {
        let u_key = pairs[i].0;
        let mut j = i;
        while j < m && pairs[j].0 == u_key {
            let mut idx = pairs[j].1 + 1;
            let mut s = 0usize;
            while idx > 0 {
                s += tree[idx];
                idx &= idx - 1;
            }
            crossings += i - s;
            j += 1;
        }
        for &(_, lo) in &pairs[i..j] {
            let mut idx = lo + 1;
            while idx <= max_lo {
                tree[idx] += 1;
                idx += idx.isolate_lowest_one();
            }
        }
        i = j;
    }
    crossings
}

/// Count total crossings across all cyclic strips `i -> (i+1)%k`.
#[must_use]
pub fn count_crossings(graph: &ProperCyclicGraph, order: &[Vec<usize>]) -> usize {
    let k = graph.layer_count;
    if k < 2 {
        return 0;
    }
    let mut strips = vec![Vec::new(); k];
    for &(u, v) in &graph.segments {
        strips[graph.node_to_layer[u]].push((u, v));
    }
    (0..k)
        .map(|i| strip_crossings(&order[i], &order[(i + 1) % k], &strips[i]))
        .sum()
}

fn build_blocks(graph: &ProperCyclicGraph) -> Vec<Vec<usize>> {
    let mut blocks: Vec<Vec<usize>> = (0..graph.original_count).map(|v| vec![v]).collect();
    for path in &graph.edge_paths {
        if path.len() > 2 {
            blocks.push(path[1..path.len() - 1].to_vec());
        }
    }
    blocks
}

fn initial_block_sequence(graph: &ProperCyclicGraph, blocks: &[Vec<usize>]) -> Vec<usize> {
    let mut norm_pos = vec![0.0_f64; graph.total_nodes];
    for nodes in &graph.layers {
        let denom = nodes.len().max(1) as f64;
        for (idx, &v) in nodes.iter().enumerate() {
            norm_pos[v] = (idx as f64 + 0.5) / denom;
        }
    }
    let mut scores: Vec<(f64, usize)> = blocks
        .iter()
        .enumerate()
        .map(|(b_id, block)| {
            let avg = block.iter().map(|&v| norm_pos[v]).sum::<f64>() / block.len() as f64;
            (avg, b_id)
        })
        .collect();
    scores.sort_by(|a, b| a.0.total_cmp(&b.0).then_with(|| a.1.cmp(&b.1)));
    scores.into_iter().map(|(_, b_id)| b_id).collect()
}

fn order_from_sequence(
    graph: &ProperCyclicGraph,
    sequence: &[usize],
    node_block: &[usize],
) -> Vec<Vec<usize>> {
    let mut rank = vec![0usize; sequence.len()];
    for (pos, &b_id) in sequence.iter().enumerate() {
        rank[b_id] = pos;
    }
    graph
        .layers
        .iter()
        .map(|layer_nodes| {
            let mut sorted = layer_nodes.clone();
            sorted.sort_by_key(|&v| rank[node_block[v]]);
            sorted
        })
        .collect()
}

fn neighbor_crossing_delta(left: &[usize], right: &[usize], position: &[usize]) -> isize {
    if left.is_empty() || right.is_empty() {
        return 0;
    }
    if left.len() == 1 && right.len() == 1 {
        let a = position[left[0]];
        let b = position[right[0]];
        return isize::from(a < b) - isize::from(a > b);
    }

    let mut delta = 0isize;
    let mut j = 0usize;
    let rlen = right.len();
    for &node in left {
        let rank = position[node];
        while j < rlen && position[right[j]] < rank {
            j += 1;
        }
        let equal = isize::from(j < rlen && right[j] == node);
        delta += rlen as isize - 2 * j as isize - equal;
    }
    delta
}

fn swap_shared_neighbors(
    left: usize,
    right: usize,
    neighbors: &[usize],
    reverse: &mut [Vec<usize>],
    slots: &mut [HashMap<usize, usize>],
) {
    for &node in neighbors {
        let Some(&right_idx) = slots[node].get(&right) else {
            continue;
        };
        let left_idx = slots[node][&left];
        reverse[node].swap(left_idx, right_idx);
        slots[node].insert(left, right_idx);
        slots[node].insert(right, left_idx);
    }
}

#[allow(clippy::too_many_arguments)]
fn swap_adjacent(
    left_idx: usize,
    k: usize,
    sequence: &mut [usize],
    block_layers: &[HashMap<usize, usize>],
    position: &mut [usize],
    incoming: &mut [Vec<usize>],
    outgoing: &mut [Vec<usize>],
    in_slots: &mut [HashMap<usize, usize>],
    out_slots: &mut [HashMap<usize, usize>],
) -> isize {
    let left = sequence[left_idx];
    let right = sequence[left_idx + 1];
    sequence.swap(left_idx, left_idx + 1);
    let left_layers = &block_layers[left];
    let right_layers = &block_layers[right];

    let mut shared: Vec<usize> = left_layers
        .keys()
        .copied()
        .filter(|layer| right_layers.contains_key(layer))
        .collect();
    shared.sort_unstable();

    let mut delta = 0isize;
    for &layer in &shared {
        let u = left_layers[&layer];
        let v = right_layers[&layer];
        delta += neighbor_crossing_delta(&incoming[u], &incoming[v], position);
        delta += neighbor_crossing_delta(&outgoing[u], &outgoing[v], position);

        let next_layer = (layer + 1) % k;
        if let (Some(&u_next), Some(&v_next)) =
            (left_layers.get(&next_layer), right_layers.get(&next_layer))
        {
            if out_slots[u].contains_key(&u_next) && out_slots[v].contains_key(&v_next) {
                delta -= 2;
            }
            if out_slots[u].contains_key(&v_next) && out_slots[v].contains_key(&u_next) {
                delta += 2;
            }
        }
    }

    for &layer in &shared {
        let u = left_layers[&layer];
        let v = right_layers[&layer];
        let u_out = outgoing[u].clone();
        swap_shared_neighbors(u, v, &u_out, incoming, in_slots);
        let u_in = incoming[u].clone();
        swap_shared_neighbors(u, v, &u_in, outgoing, out_slots);
        position.swap(u, v);
    }
    delta
}

/// Reduce crossings via incremental swap-based global k-level sifting.
///
/// # Errors
///
/// Returns [`CylindricalError::AlgorithmInvariant`] if any block visits the same layer twice.
pub fn reduce_crossings(
    graph: &ProperCyclicGraph,
    rounds: usize,
) -> Result<CyclicOrderingResult, CylindricalError> {
    let k = graph.layer_count;
    if k < 2 || rounds == 0 {
        let order = graph.layers.clone();
        let crossings = count_crossings(graph, &order);
        return Ok(CyclicOrderingResult { order, crossings });
    }

    let blocks = build_blocks(graph);
    let mut node_block = vec![0usize; graph.total_nodes];
    let mut block_layers = Vec::with_capacity(blocks.len());
    for (b_id, block) in blocks.iter().enumerate() {
        let mut map = HashMap::with_capacity(block.len());
        for &v in block {
            node_block[v] = b_id;
            let layer = graph.node_to_layer[v];
            if map.insert(layer, v).is_some() {
                return Err(CylindricalError::AlgorithmInvariant(format!(
                    "block {b_id} has multiple vertices on layer {layer}"
                )));
            }
        }
        block_layers.push(map);
    }

    let mut sequence = initial_block_sequence(graph, &blocks);
    let initial_order = order_from_sequence(graph, &sequence, &node_block);
    let mut total_cross = count_crossings(graph, &initial_order) as isize;
    let mut position = vec![0usize; graph.total_nodes];
    for layer_nodes in &initial_order {
        for (idx, &v) in layer_nodes.iter().enumerate() {
            position[v] = idx;
        }
    }

    // Preserve segment order while deduplicating is already guaranteed by SimpleDigraph + subdivision.
    let mut incoming = vec![Vec::new(); graph.total_nodes];
    let mut outgoing = vec![Vec::new(); graph.total_nodes];
    let mut seen_seg = HashSet::with_capacity(graph.segments.len());
    for &(u, v) in &graph.segments {
        if seen_seg.insert((u, v)) {
            outgoing[u].push(v);
            incoming[v].push(u);
        }
    }
    for adj in incoming.iter_mut().chain(outgoing.iter_mut()) {
        adj.sort_by_key(|&v| position[v]);
    }
    let mut in_slots: Vec<HashMap<usize, usize>> = incoming
        .iter()
        .map(|nbs| nbs.iter().enumerate().map(|(i, &v)| (v, i)).collect())
        .collect();
    let mut out_slots: Vec<HashMap<usize, usize>> = outgoing
        .iter()
        .map(|nbs| nbs.iter().enumerate().map(|(i, &v)| (v, i)).collect())
        .collect();

    for _ in 0..rounds {
        if total_cross == 0 {
            break;
        }
        let mut improved = false;
        let round_blocks = sequence.clone();
        let seq_len = sequence.len();
        for block in round_blocks {
            let original = sequence
                .iter()
                .position(|&b| b == block)
                .expect("block must stay in sequence");
            let mut best_index = original;
            let mut best_delta = 0isize;
            let mut delta = 0isize;

            for idx in (0..original).rev() {
                delta += swap_adjacent(
                    idx,
                    k,
                    &mut sequence,
                    &block_layers,
                    &mut position,
                    &mut incoming,
                    &mut outgoing,
                    &mut in_slots,
                    &mut out_slots,
                );
            }
            for idx in 0..seq_len {
                if delta < best_delta {
                    best_index = idx;
                    best_delta = delta;
                }
                if idx + 1 < seq_len {
                    delta += swap_adjacent(
                        idx,
                        k,
                        &mut sequence,
                        &block_layers,
                        &mut position,
                        &mut incoming,
                        &mut outgoing,
                        &mut in_slots,
                        &mut out_slots,
                    );
                }
            }
            for idx in (best_index..seq_len.saturating_sub(1)).rev() {
                swap_adjacent(
                    idx,
                    k,
                    &mut sequence,
                    &block_layers,
                    &mut position,
                    &mut incoming,
                    &mut outgoing,
                    &mut in_slots,
                    &mut out_slots,
                );
            }
            if best_delta < 0 {
                total_cross += best_delta;
                improved = true;
            }
        }
        if !improved {
            break;
        }
    }

    let order = order_from_sequence(graph, &sequence, &node_block);
    let crossings = count_crossings(graph, &order);
    Ok(CyclicOrderingResult { order, crossings })
}
