//! Cyclic layer assignment via `se-mst` (Bachmaier et al., 2008).
//!
//! Mirrors `src/cylindrical_layout/layer_assignment.py` for the `se-mst` method
//! referenced in the paper.

use std::cmp::Ordering;
use std::collections::BinaryHeap;

use layout_core::SimpleDigraph;

use crate::error::CylindricalError;

/// Configuration for `se-mst` cyclic leveling.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct CyclicLevelingConfig {
    /// Optional fixed layer count `k`; defaults to `max(2, ceil(sqrt(2n)))`.
    pub layer_count: Option<usize>,
    /// Optional per-layer capacity `omega`.
    pub capacity: Option<usize>,
    /// Maximum number of evenly spaced start vertices.
    pub max_starts: usize,
    /// Maximum number of force-based refinement iterations per start.
    pub max_iterations: usize,
}

impl Default for CyclicLevelingConfig {
    fn default() -> Self {
        Self {
            layer_count: None,
            capacity: None,
            max_starts: 30,
            max_iterations: 100,
        }
    }
}

/// Output of cyclic layer assignment.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct CyclicLevelingResult {
    /// Assigned cyclic layer index in `0..layer_count` for each original vertex.
    pub node_to_layer: Vec<usize>,
    /// Number of cyclic layers `k`.
    pub layer_count: usize,
    /// Per-layer capacity `omega`.
    pub capacity: usize,
    /// Sum of cyclic edge spans across all original edges.
    pub total_span: usize,
}

/// Return the cyclic span of directed edge `(u -> v)` on `layer_count` layers.
///
/// Same-layer edges wrap all the way around and have span `layer_count`.
#[must_use]
pub fn cyclic_span(u_layer: usize, v_layer: usize, layer_count: usize) -> usize {
    if u_layer < v_layer {
        v_layer - u_layer
    } else {
        v_layer + layer_count - u_layer
    }
}

/// Compute the total cyclic span across all edges.
#[must_use]
pub fn total_cyclic_span(
    edges: &[(usize, usize)],
    node_to_layer: &[usize],
    layer_count: usize,
) -> usize {
    edges
        .iter()
        .map(|&(u, v)| cyclic_span(node_to_layer[u], node_to_layer[v], layer_count))
        .sum()
}

/// Return Bachmaier et al. (2008) §5 default `(k, omega)` for `node_count` vertices.
#[must_use]
pub fn default_layers_and_capacity(node_count: usize) -> (usize, usize) {
    if node_count <= 1 {
        return (1, 1);
    }
    let root = ((2 * node_count) as f64).sqrt().ceil() as usize;
    let k = root.max(2);
    let omega = root.max(1).max(node_count.div_ceil(k));
    (k, omega)
}

#[derive(Clone, Copy, Debug)]
struct MinF64Entry {
    prio: f64,
    node: usize,
    version: usize,
}

impl PartialEq for MinF64Entry {
    fn eq(&self, other: &Self) -> bool {
        self.prio.total_cmp(&other.prio) == Ordering::Equal
            && self.node == other.node
            && self.version == other.version
    }
}

impl Eq for MinF64Entry {}

impl PartialOrd for MinF64Entry {
    fn partial_cmp(&self, other: &Self) -> Option<Ordering> {
        Some(self.cmp(other))
    }
}

impl Ord for MinF64Entry {
    fn cmp(&self, other: &Self) -> Ordering {
        // Reverse order so BinaryHeap acts as a min-heap matching Python's heapq tuple order.
        other
            .prio
            .total_cmp(&self.prio)
            .then_with(|| other.node.cmp(&self.node))
            .then_with(|| other.version.cmp(&self.version))
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
struct ForceEntry {
    neg_force: isize,
    node: usize,
    version: usize,
}

impl PartialOrd for ForceEntry {
    fn partial_cmp(&self, other: &Self) -> Option<Ordering> {
        Some(self.cmp(other))
    }
}

impl Ord for ForceEntry {
    fn cmp(&self, other: &Self) -> Ordering {
        other
            .neg_force
            .cmp(&self.neg_force)
            .then_with(|| other.node.cmp(&self.node))
            .then_with(|| other.version.cmp(&self.version))
    }
}

fn first_non_full_layer(counts: &[usize], capacity: usize) -> Result<usize, CylindricalError> {
    counts
        .iter()
        .position(|&c| c < capacity)
        .ok_or_else(|| CylindricalError::AlgorithmInvariant("no layer with spare capacity".into()))
}

#[allow(clippy::too_many_arguments)]
fn best_level_for_node(
    node: usize,
    outgoing: &[Vec<usize>],
    incoming: &[Vec<usize>],
    placed: &[bool],
    level: &[usize],
    counts: &[usize],
    capacity: usize,
    k: usize,
    include_self_layer: bool,
) -> Result<(usize, usize, usize), CylindricalError> {
    let mut incident = 0usize;
    for &w in &outgoing[node] {
        if placed[w] {
            incident += 1;
        }
    }
    for &u in &incoming[node] {
        if placed[u] {
            incident += 1;
        }
    }
    if incident == 0 {
        return Ok((first_non_full_layer(counts, capacity)?, 0, 0));
    }

    let current = level[node];
    let mut best_layer: Option<usize> = None;
    let mut best_sum = 0usize;
    let mut best_sq = 0usize;
    for (cand, &count) in counts.iter().enumerate().take(k) {
        if count >= capacity && !(include_self_layer && placed[node] && cand == current) {
            continue;
        }
        let mut span_sum = 0usize;
        let mut span_sq = 0usize;
        for &w in &outgoing[node] {
            if placed[w] {
                let s = cyclic_span(cand, level[w], k);
                span_sum += s;
                span_sq += s * s;
            }
        }
        for &u in &incoming[node] {
            if placed[u] {
                let s = cyclic_span(level[u], cand, k);
                span_sum += s;
                span_sq += s * s;
            }
        }
        if best_layer.is_none()
            || span_sum < best_sum
            || (span_sum == best_sum && span_sq < best_sq)
        {
            best_layer = Some(cand);
            best_sum = span_sum;
            best_sq = span_sq;
        }
    }

    Ok((
        best_layer.ok_or_else(|| {
            CylindricalError::AlgorithmInvariant("no feasible layer for node".into())
        })?,
        best_sum,
        incident,
    ))
}

#[allow(clippy::too_many_arguments)]
fn mst_min_avg_leveling(
    n: usize,
    outgoing: &[Vec<usize>],
    incoming: &[Vec<usize>],
    undirected: &[Vec<usize>],
    k: usize,
    capacity: usize,
    start_index: usize,
) -> Result<Vec<usize>, CylindricalError> {
    let mut placed = vec![false; n];
    let mut level = vec![0usize; n];
    let mut counts = vec![0usize; k];
    let mut version = vec![0usize; n];
    let mut heap: BinaryHeap<MinF64Entry> = BinaryHeap::new();

    for offset in 0..n {
        let root = (start_index + offset) % n;
        if placed[root] {
            continue;
        }
        let chosen = first_non_full_layer(&counts, capacity)?;
        placed[root] = true;
        level[root] = chosen;
        counts[chosen] += 1;

        for &nb in &undirected[root] {
            if !placed[nb] {
                let (_, span_sum, incident) = best_level_for_node(
                    nb, outgoing, incoming, &placed, &level, &counts, capacity, k, false,
                )?;
                version[nb] += 1;
                let prio = if incident == 0 {
                    f64::INFINITY
                } else {
                    span_sum as f64 / incident as f64
                };
                heap.push(MinF64Entry {
                    prio,
                    node: nb,
                    version: version[nb],
                });
            }
        }

        while let Some(entry) = heap.pop() {
            let v = entry.node;
            if placed[v] || entry.version != version[v] {
                continue;
            }
            let (chosen, _, _) = best_level_for_node(
                v, outgoing, incoming, &placed, &level, &counts, capacity, k, false,
            )?;
            placed[v] = true;
            level[v] = chosen;
            counts[chosen] += 1;

            for &nb in &undirected[v] {
                if !placed[nb] {
                    let (_, span_sum, incident) = best_level_for_node(
                        nb, outgoing, incoming, &placed, &level, &counts, capacity, k, false,
                    )?;
                    version[nb] += 1;
                    let prio = if incident == 0 {
                        f64::INFINITY
                    } else {
                        span_sum as f64 / incident as f64
                    };
                    heap.push(MinF64Entry {
                        prio,
                        node: nb,
                        version: version[nb],
                    });
                }
            }
        }
    }

    Ok(level)
}

fn node_force(
    node: usize,
    outgoing: &[Vec<usize>],
    incoming: &[Vec<usize>],
    level: &[usize],
    k: usize,
) -> usize {
    let ul = level[node];
    let out_sum: usize = outgoing[node]
        .iter()
        .map(|&w| cyclic_span(ul, level[w], k))
        .sum();
    let in_sum: usize = incoming[node]
        .iter()
        .map(|&u| cyclic_span(level[u], ul, k))
        .sum();
    out_sum + in_sum
}

#[allow(clippy::too_many_arguments)]
fn force_based_leveling(
    n: usize,
    outgoing: &[Vec<usize>],
    incoming: &[Vec<usize>],
    undirected: &[Vec<usize>],
    mut level: Vec<usize>,
    k: usize,
    capacity: usize,
    max_iterations: usize,
) -> Result<Vec<usize>, CylindricalError> {
    let placed = vec![true; n];
    let mut counts = vec![0usize; k];
    for &l in &level {
        counts[l] += 1;
    }

    for _ in 0..max_iterations {
        let mut improved = false;
        let mut version = vec![0usize; n];
        let mut forces: Vec<usize> = (0..n)
            .map(|v| node_force(v, outgoing, incoming, &level, k))
            .collect();
        let mut heap: BinaryHeap<ForceEntry> = (0..n)
            .map(|v| ForceEntry {
                neg_force: -(forces[v] as isize),
                node: v,
                version: 0,
            })
            .collect();
        let mut visited = vec![false; n];

        while let Some(entry) = heap.pop() {
            let v = entry.node;
            if visited[v] || entry.version != version[v] {
                continue;
            }
            visited[v] = true;
            let old_layer = level[v];
            let old_force = forces[v];
            let (best_layer, best_force, incident) = best_level_for_node(
                v, outgoing, incoming, &placed, &level, &counts, capacity, k, true,
            )?;
            if incident == 0 || best_layer == old_layer || best_force >= old_force {
                continue;
            }
            counts[old_layer] -= 1;
            counts[best_layer] += 1;
            level[v] = best_layer;
            forces[v] = best_force;
            improved = true;
            for &nb in &undirected[v] {
                if !visited[nb] {
                    forces[nb] = node_force(nb, outgoing, incoming, &level, k);
                    version[nb] += 1;
                    heap.push(ForceEntry {
                        neg_force: -(forces[nb] as isize),
                        node: nb,
                        version: version[nb],
                    });
                }
            }
        }
        if !improved {
            break;
        }
    }

    Ok(level)
}

/// Assign cyclic layers using Bachmaier et al. (2008) `se-mst` (MST-min-avg + force refinement).
///
/// # Errors
///
/// Returns [`CylindricalError`] if `layer_count == 0`, capacity is insufficient, or an invariant fails.
pub fn assign_layers_se_mst(
    graph: &SimpleDigraph,
    config: &CyclicLevelingConfig,
) -> Result<CyclicLevelingResult, CylindricalError> {
    let n = graph.node_count();
    if n == 0 {
        return Ok(CyclicLevelingResult {
            node_to_layer: Vec::new(),
            layer_count: 0,
            capacity: 0,
            total_span: 0,
        });
    }

    let (default_k, default_omega) = default_layers_and_capacity(n);
    let k = config.layer_count.unwrap_or(default_k);
    if k == 0 {
        return Err(CylindricalError::InvalidLayerCount(0));
    }
    let min_capacity = n.div_ceil(k);
    let omega = match config.capacity {
        None => default_omega.max(min_capacity),
        Some(c) if c < min_capacity => {
            return Err(CylindricalError::InsufficientCapacity {
                capacity: c,
                layer_count: k,
                node_count: n,
            });
        }
        Some(c) => c,
    };

    if n == 1 || k == 1 {
        let node_to_layer = vec![0usize; n];
        let total_span = total_cyclic_span(graph.edges(), &node_to_layer, k);
        return Ok(CyclicLevelingResult {
            node_to_layer,
            layer_count: k,
            capacity: omega,
            total_span,
        });
    }

    let mut outgoing = vec![Vec::new(); n];
    let mut incoming = vec![Vec::new(); n];
    let mut undirected = vec![Vec::new(); n];
    for &(u, v) in graph.edges() {
        outgoing[u].push(v);
        incoming[v].push(u);
        undirected[u].push(v);
        undirected[v].push(u);
    }

    let starts = config.max_starts.clamp(1, n);
    let start_indices: Vec<usize> = if starts < n {
        let denom = (starts - 1).max(1) as f64;
        (0..starts)
            .map(|i| ((i * (n - 1)) as f64 / denom).round_ties_even() as usize)
            .collect()
    } else {
        (0..n).collect()
    };

    let mut best_level: Option<Vec<usize>> = None;
    let mut best_span = 0usize;
    for idx in start_indices {
        let init = mst_min_avg_leveling(n, &outgoing, &incoming, &undirected, k, omega, idx)?;
        let cand = force_based_leveling(
            n,
            &outgoing,
            &incoming,
            &undirected,
            init,
            k,
            omega,
            config.max_iterations,
        )?;
        let span = total_cyclic_span(graph.edges(), &cand, k);
        if best_level.is_none() || span < best_span {
            best_level = Some(cand);
            best_span = span;
        }
    }

    Ok(CyclicLevelingResult {
        node_to_layer: best_level.expect("at least one start index was evaluated"),
        layer_count: k,
        capacity: omega,
        total_span: best_span,
    })
}
