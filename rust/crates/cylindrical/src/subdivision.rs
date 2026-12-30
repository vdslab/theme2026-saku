//! Dummy-node insertion producing a proper cyclic k-level graph.
//!
//! Mirrors `src/cylindrical_layout/subdivision.py`.

use layout_core::SimpleDigraph;

use crate::layer_assignment::{CyclicLevelingResult, cyclic_span};

/// Proper cyclic k-level graph where every segment connects consecutive layers `i -> (i+1)%k`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ProperCyclicGraph {
    /// Number of original (non-dummy) vertices (`0..original_count`).
    pub original_count: usize,
    /// Total vertices including inserted dummy vertices.
    pub total_nodes: usize,
    /// Deduplicated original directed edges.
    pub original_edges: Vec<(usize, usize)>,
    /// Unit-span cyclic segments after subdivision.
    pub segments: Vec<(usize, usize)>,
    /// Vertices on each cyclic layer (`0..layer_count`).
    pub layers: Vec<Vec<usize>>,
    /// Layer assignment for every original and dummy vertex.
    pub node_to_layer: Vec<usize>,
    /// Number of cyclic layers `k`.
    pub layer_count: usize,
    /// Expanded vertex path for each original edge, aligned with `original_edges`.
    pub edge_paths: Vec<Vec<usize>>,
    /// Whether each original edge wraps (`l(u) >= l(v)`), aligned with `original_edges`.
    pub wrap_edge_flags: Vec<bool>,
}

impl ProperCyclicGraph {
    /// Returns `true` if `node_id` is an inserted dummy vertex.
    #[must_use]
    pub fn is_dummy(&self, node_id: usize) -> bool {
        node_id >= self.original_count
    }

    /// Returns the total number of inserted dummy vertices.
    #[must_use]
    pub fn dummy_count(&self) -> usize {
        self.total_nodes - self.original_count
    }
}

/// Insert `span - 1` dummy vertices along every edge with cyclic span `> 1`.
///
/// Same-layer edges (`l(u) == l(v)`) have span `k` and pass through all other `k - 1` layers.
#[must_use]
pub fn insert_dummy_nodes(
    graph: &SimpleDigraph,
    leveling: &CyclicLevelingResult,
) -> ProperCyclicGraph {
    let n = graph.node_count();
    let k = leveling.layer_count;
    let mut node_to_layer = leveling.node_to_layer.clone();
    let mut layers = vec![Vec::new(); k];
    for (v, &layer) in leveling.node_to_layer.iter().enumerate() {
        layers[layer].push(v);
    }

    let original_edges = graph.edges().to_vec();
    let mut next_dummy = n;
    let mut segments = Vec::new();
    let mut edge_paths = Vec::with_capacity(original_edges.len());
    let mut wrap_edge_flags = Vec::with_capacity(original_edges.len());

    for &(u, v) in &original_edges {
        let ul = leveling.node_to_layer[u];
        let vl = leveling.node_to_layer[v];
        wrap_edge_flags.push(ul >= vl);
        let span = cyclic_span(ul, vl, k);
        if span == 1 {
            segments.push((u, v));
            edge_paths.push(vec![u, v]);
            continue;
        }

        let mut path = Vec::with_capacity(span + 1);
        path.push(u);
        for step in 1..span {
            let d_layer = (ul + step) % k;
            let dummy = next_dummy;
            next_dummy += 1;
            node_to_layer.push(d_layer);
            layers[d_layer].push(dummy);
            path.push(dummy);
        }
        path.push(v);
        for pair in path.windows(2) {
            segments.push((pair[0], pair[1]));
        }
        edge_paths.push(path);
    }

    ProperCyclicGraph {
        original_count: n,
        total_nodes: next_dummy,
        original_edges,
        segments,
        layers,
        node_to_layer,
        layer_count: k,
        edge_paths,
        wrap_edge_flags,
    }
}
