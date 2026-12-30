//! Exact cyclic seam selection with range-add/min segment-tree dynamic programming.
//!
//! Mirrors `torus_layout.crossing.seam`.

use crate::error::ToroidalError;
use crate::subdivision::SubdividedGraph;

const INFINITY: i64 = 1_000_000_000_000_000_000;

struct RangeMinimum {
    size: usize,
    minimum: Vec<i64>,
    lazy: Vec<i64>,
    argmin: Vec<usize>,
}

impl RangeMinimum {
    fn new(values: &[i64]) -> Self {
        let mut size = 1usize;
        while size < values.len() {
            size *= 2;
        }
        let mut minimum = vec![INFINITY; 2 * size];
        let lazy = vec![0i64; 2 * size];
        let mut argmin = vec![0usize; 2 * size];
        for i in 0..size {
            argmin[size + i] = i;
        }
        minimum[size..size + values.len()].copy_from_slice(values);
        let mut tree = Self {
            size,
            minimum,
            lazy,
            argmin,
        };
        for idx in (1..size).rev() {
            tree.pull(idx);
        }
        tree
    }

    fn pull(&mut self, idx: usize) {
        let left = 2 * idx;
        let right = left + 1;
        let child = if self.minimum[left] <= self.minimum[right] {
            left
        } else {
            right
        };
        self.minimum[idx] = self.minimum[child] + self.lazy[idx];
        self.argmin[idx] = self.argmin[child];
    }

    fn add(&mut self, start: usize, stop: usize, delta: i64) {
        if start < stop && delta != 0 {
            self.add_rec(1, 0, self.size, start, stop, delta);
        }
    }

    fn add_rec(
        &mut self,
        idx: usize,
        left: usize,
        right: usize,
        start: usize,
        stop: usize,
        delta: i64,
    ) {
        if start <= left && right <= stop {
            self.minimum[idx] += delta;
            self.lazy[idx] += delta;
            return;
        }
        let mid = (left + right) / 2;
        if start < mid {
            self.add_rec(2 * idx, left, mid, start, stop, delta);
        }
        if stop > mid {
            self.add_rec(2 * idx + 1, mid, right, start, stop, delta);
        }
        self.pull(idx);
    }
}

struct StripPair {
    source_size: usize,
    target_size: usize,
    segments: Vec<(usize, usize, i32, i64)>,
    initial: Vec<i64>,
    events: Vec<Vec<(usize, i64, i64)>>,
}

fn prepare_pair(
    source_size: usize,
    target_size: usize,
    segments: Vec<(usize, usize, i32, i64)>,
) -> StripPair {
    let mut baseline = 0i64;
    let mut difference = vec![0i64; source_size + 1];
    let mut events: Vec<Vec<(usize, i64, i64)>> = vec![Vec::new(); target_size];

    for &(source, target, winding, weight) in &segments {
        if winding != 0 {
            baseline += weight;
        }
        let nz_p1 = i64::from(winding + 1 != 0);
        let nz_0 = i64::from(winding != 0);
        let nz_m1 = i64::from(winding - 1 != 0);
        difference[source + 1] += weight * (nz_p1 - nz_0);
        let prefix = weight * (nz_m1 - nz_0);
        let suffix = weight * (nz_0 - nz_p1);
        if prefix != 0 || suffix != 0 {
            events[target].push((source + 1, prefix, suffix));
        }
    }

    let mut initial = Vec::with_capacity(source_size);
    let mut value = baseline;
    for &delta in &difference[..source_size] {
        value += delta;
        initial.push(value);
    }

    StripPair {
        source_size,
        target_size,
        segments,
        initial,
        events,
    }
}

fn transition(values: &[i64], pair: &StripPair) -> (Vec<i64>, Vec<usize>) {
    let init: Vec<i64> = values
        .iter()
        .zip(&pair.initial)
        .map(|(&v, &c)| v + c)
        .collect();
    let mut tree = RangeMinimum::new(&init);
    let mut result = Vec::with_capacity(pair.target_size);
    let mut parents = Vec::with_capacity(pair.target_size);
    result.push(tree.minimum[1]);
    parents.push(tree.argmin[1]);

    for boundary in 0..pair.target_size.saturating_sub(1) {
        for &(split, prefix, suffix) in &pair.events[boundary] {
            tree.add(0, split, prefix);
            tree.add(split, pair.source_size, suffix);
        }
        result.push(tree.minimum[1]);
        parents.push(tree.argmin[1]);
    }
    (result, parents)
}

fn closing_costs(pair: &StripPair, target_gap: usize) -> Vec<i64> {
    let mut difference = vec![0i64; pair.source_size + 1];
    let mut baseline = 0i64;
    for &(source, target, winding, weight) in &pair.segments {
        let adjusted = winding - i32::from(target < target_gap);
        let nz_adj = i64::from(adjusted != 0);
        let nz_adj_p1 = i64::from(adjusted + 1 != 0);
        baseline += weight * nz_adj;
        difference[source + 1] += weight * (nz_adj_p1 - nz_adj);
    }
    let mut result = Vec::with_capacity(pair.source_size);
    let mut value = baseline;
    for &delta in &difference[..pair.source_size] {
        value += delta;
        result.push(value);
    }
    result
}

/// Count subdivided edge occurrences with nonzero vertical winding.
#[must_use]
pub fn count_seam_segments(winding: &[i32]) -> usize {
    winding.iter().filter(|&&w| w != 0).count()
}

/// Return `(internal_nonzero, total_nonzero)` seam segment counts.
#[must_use]
pub fn seam_score(sub: &SubdividedGraph, winding: &[i32]) -> (usize, usize) {
    let mut internal = 0usize;
    let mut total = 0usize;
    for (edge_idx, &(u, v)) in sub.edges.iter().enumerate() {
        if winding[edge_idx] != 0 {
            total += 1;
            if sub.is_dummy(u) && sub.is_dummy(v) {
                internal += 1;
            }
        }
    }
    (internal, total)
}

/// Minimize seam segments over all cyclic gap rotations (prioritizing zero internal seams).
///
/// Mirrors `torus_layout.crossing.seam.optimize_seam(..., prioritize_internal=True)`.
///
/// # Errors
///
/// Returns [`ToroidalError::InvalidEmbedding`] if an edge does not lie between cyclically
/// adjacent layers.
pub fn optimize_seam(
    sub: &SubdividedGraph,
    order: &[Vec<usize>],
    winding: &[i32],
) -> Result<(Vec<Vec<usize>>, Vec<i32>), ToroidalError> {
    let m = order.len();
    if m < 2 || sub.edges.is_empty() {
        return Ok((order.to_vec(), winding.to_vec()));
    }

    let start = (0..m)
        .min_by_key(|&i| order[i].len().max(1))
        .expect("m >= 2");
    let rotated_layers: Vec<usize> = (0..m).map(|k| (start + k) % m).collect();

    let mut location: Vec<(usize, usize)> = vec![(0, 0); sub.node_count];
    for (rot_idx, &layer) in rotated_layers.iter().enumerate() {
        for (pos, &node) in order[layer].iter().enumerate() {
            location[node] = (rot_idx, pos);
        }
    }

    let internal_penalty = (sub.edges.len() + 1) as i64;
    let mut groups: Vec<Vec<(usize, usize, i32, i64)>> = vec![Vec::new(); m];
    for (edge_idx, &(u, v)) in sub.edges.iter().enumerate() {
        let (source, p) = location[u];
        let (target, q) = location[v];
        let w = winding[edge_idx];
        let weight = 1 + if sub.is_dummy(u) && sub.is_dummy(v) {
            internal_penalty
        } else {
            0
        };
        if m == 2 && source != target {
            if source == 0 {
                groups[0].push((p, q, w, weight));
            } else {
                groups[0].push((q, p, -w, weight));
            }
        } else if target == (source + 1) % m {
            groups[source].push((p, q, w, weight));
        } else if source == (target + 1) % m {
            groups[target].push((q, p, -w, weight));
        } else {
            return Err(ToroidalError::InvalidEmbedding(
                "seam optimization requires edges between cyclic adjacent layers".to_string(),
            ));
        }
    }

    let sizes: Vec<usize> = rotated_layers
        .iter()
        .map(|&l| order[l].len().max(1))
        .collect();
    let pairs: Vec<StripPair> = groups
        .into_iter()
        .enumerate()
        .map(|(i, segs)| prepare_pair(sizes[i], sizes[(i + 1) % m], segs))
        .collect();

    let (internal, total) = seam_score(sub, winding);
    let mut best_cost = internal_penalty * internal as i64 + total as i64;
    let mut best_gaps: Option<Vec<usize>> = None;

    for start_gap in 0..pairs[0].source_size {
        let mut values = vec![INFINITY; pairs[0].source_size];
        values[start_gap] = 0;
        let mut parents = Vec::with_capacity(pairs.len() - 1);
        for pair in &pairs[..pairs.len() - 1] {
            let (next_vals, prev) = transition(&values, pair);
            values = next_vals;
            parents.push(prev);
        }
        let closing = closing_costs(&pairs[pairs.len() - 1], start_gap);
        let (end, cost) = (0..values.len())
            .map(|gap| (gap, values[gap] + closing[gap]))
            .min_by_key(|&(gap, c)| (c, gap))
            .expect("non-empty values");
        if cost >= best_cost {
            continue;
        }
        best_cost = cost;
        let mut gaps = Vec::with_capacity(pairs.len());
        let mut cur = end;
        gaps.push(cur);
        for prev in parents.iter().rev() {
            cur = prev[cur];
            gaps.push(cur);
        }
        gaps.reverse();
        best_gaps = Some(gaps);
    }

    let Some(gaps) = best_gaps else {
        return Ok((order.to_vec(), winding.to_vec()));
    };

    let mut shifts = vec![0i32; sub.node_count];
    let mut new_order = order.to_vec();
    for (&layer, &gap) in rotated_layers.iter().zip(&gaps) {
        let nodes = &order[layer];
        for (pos, &node) in nodes.iter().enumerate() {
            shifts[node] = i32::from(pos < gap);
        }
        let mut rotated = Vec::with_capacity(nodes.len());
        rotated.extend_from_slice(&nodes[gap..]);
        rotated.extend_from_slice(&nodes[..gap]);
        new_order[layer] = rotated;
    }

    let mut new_winding = winding.to_vec();
    for (edge_idx, &(u, v)) in sub.edges.iter().enumerate() {
        new_winding[edge_idx] = winding[edge_idx] + shifts[u] - shifts[v];
    }

    Ok((new_order, new_winding))
}
