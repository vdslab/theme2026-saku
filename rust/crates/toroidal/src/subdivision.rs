//! Unit-span cyclic dummy node insertion and dummy-block grouping.
//!
//! Mirrors `torus_layout.subdivision`.

use layout_core::{NodeLabel, SimpleDigraph};

use crate::error::ToroidalError;

/// Validated cyclic layer assignment over original vertices `0..node_count`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct LayerAssignment {
    /// Ordered layers `0..m`, each containing original vertex indices.
    pub layers: Vec<Vec<usize>>,
    /// Left-to-right torus wrap flags aligned with `graph.edges()`.
    pub torus_flags: Vec<bool>,
}

/// Proper cyclic layered digraph after inserting unit-span dummy vertices.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SubdividedGraph {
    /// Number of original (non-dummy) vertices (`0..original_node_count`).
    pub original_node_count: usize,
    /// Original vertex labels aligned with `0..original_node_count`.
    pub original_labels: Vec<NodeLabel>,
    /// Total number of vertices including inserted dummies.
    pub node_count: usize,
    /// Directed unit-span segments `(u, v)`.
    pub edges: Vec<(usize, usize)>,
    /// Ordered layers `0..m` with original vertices followed by inserted dummy vertices.
    pub layers: Vec<Vec<usize>>,
    /// Left-to-right torus wrap flag aligned with `edges`.
    pub torus_flags: Vec<bool>,
    /// Number of subdivided segments produced for each original edge.
    pub segment_counts: Vec<usize>,
}

impl SubdividedGraph {
    /// Returns `true` if `node` is an inserted dummy vertex.
    #[must_use]
    pub fn is_dummy(&self, node: usize) -> bool {
        node >= self.original_node_count
    }

    /// Returns the number of cyclic layers.
    #[must_use]
    pub fn layer_count(&self) -> usize {
        self.layers.len()
    }
}

/// Insert unit-span dummy vertices along every forward cyclic edge.
///
/// Mirrors `torus_layout.subdivision.insert_dummy_nodes`.
///
/// # Errors
///
/// Returns [`ToroidalError::InvalidLayerAssignment`] if `torus_flags` length does not match
/// `graph.edges().len()` or if a vertex index is out of bounds.
pub fn insert_dummy_nodes(
    graph: &SimpleDigraph,
    assignment: &LayerAssignment,
) -> Result<SubdividedGraph, ToroidalError> {
    if assignment.torus_flags.len() != graph.edges().len() {
        return Err(ToroidalError::InvalidLayerAssignment(format!(
            "torus_flags length {} does not match edge count {}",
            assignment.torus_flags.len(),
            graph.edges().len()
        )));
    }

    let orig_n = graph.node_count();
    let m = assignment.layers.len();
    let mut new_layers: Vec<Vec<usize>> = assignment.layers.clone();
    let mut node_to_layer: Vec<Option<usize>> = vec![None; orig_n];

    // Iterating in ascending layer order picks the last matching layer, matching Python.
    for (layer_idx, nodes) in assignment.layers.iter().enumerate() {
        for &node in nodes {
            if node >= orig_n {
                return Err(ToroidalError::InvalidLayerAssignment(format!(
                    "layer {layer_idx} contains out-of-range node {node} (node_count={orig_n})"
                )));
            }
            node_to_layer[node] = Some(layer_idx);
        }
    }

    let mut next_dummy = orig_n;
    let mut new_edges = Vec::with_capacity(graph.edges().len());
    let mut new_flags = Vec::with_capacity(graph.edges().len());
    let mut segment_counts = Vec::with_capacity(graph.edges().len());

    for (edge_idx, &(u, v)) in graph.edges().iter().enumerate() {
        let t_uv = assignment.torus_flags[edge_idx];
        let (Some(i_u), Some(i_v)) = (node_to_layer[u], node_to_layer[v]) else {
            segment_counts.push(1);
            new_edges.push((u, v));
            new_flags.push(t_uv);
            continue;
        };

        let forward_steps = (i_v + m - i_u) % m;
        segment_counts.push(forward_steps.max(1));

        if forward_steps == 0 || forward_steps == 1 {
            new_edges.push((u, v));
            new_flags.push(t_uv);
            continue;
        }

        let mut prev = u;
        for s in 1..forward_steps {
            let next_idx = (i_u + s) % m;
            let dummy = next_dummy;
            next_dummy += 1;
            new_layers[next_idx].push(dummy);
            new_edges.push((prev, dummy));
            let cur_idx = (i_u + s - 1) % m;
            let wrap_segment = cur_idx == m - 1 && next_idx == 0;
            new_flags.push(wrap_segment);
            prev = dummy;
        }

        new_edges.push((prev, v));
        let last_from_idx = (i_u + forward_steps - 1) % m;
        let last_wrap = last_from_idx == m - 1 && i_v == 0;
        new_flags.push(last_wrap);
    }

    Ok(SubdividedGraph {
        original_node_count: orig_n,
        original_labels: graph.labels().to_vec(),
        node_count: next_dummy,
        edges: new_edges,
        layers: new_layers,
        torus_flags: new_flags,
        segment_counts,
    })
}

/// Group each original vertex as a singleton block and each nonbranching dummy path as one block.
///
/// Mirrors `torus_layout.subdivision.build_dummy_blocks`, preserving block ordering:
/// singletons `0..original_node_count`, followed by dummy chains ordered by their head vertex id.
///
/// # Errors
///
/// Returns [`ToroidalError::InvalidEmbedding`] if any dummy vertex branches or forms a cycle.
pub fn build_dummy_blocks(sub: &SubdividedGraph) -> Result<Vec<Vec<usize>>, ToroidalError> {
    let orig_n = sub.original_node_count;
    let total_n = sub.node_count;
    let mut following: Vec<Option<usize>> = vec![None; total_n];
    let mut incoming: Vec<Option<usize>> = vec![None; total_n];

    let mut seen_edges = std::collections::HashSet::with_capacity(sub.edges.len());
    for &(u, v) in &sub.edges {
        if !seen_edges.insert((u, v)) {
            continue;
        }
        if sub.is_dummy(u) {
            if following[u].is_some() {
                return Err(ToroidalError::InvalidEmbedding(
                    "dummy blocks require nonbranching dummy paths".to_string(),
                ));
            }
            following[u] = Some(v);
        }
        if sub.is_dummy(v) {
            if incoming[v].is_some() {
                return Err(ToroidalError::InvalidEmbedding(
                    "dummy blocks require nonbranching dummy paths".to_string(),
                ));
            }
            incoming[v] = Some(u);
        }
    }

    for node in orig_n..total_n {
        if following[node].is_none() || incoming[node].is_none() {
            return Err(ToroidalError::InvalidEmbedding(
                "dummy blocks require complete dummy paths".to_string(),
            ));
        }
    }

    let mut blocks: Vec<Vec<usize>> = Vec::with_capacity(orig_n);
    for node in 0..orig_n {
        blocks.push(vec![node]);
    }

    let mut covered = orig_n;
    for (head, slot) in incoming.iter().enumerate().take(total_n).skip(orig_n) {
        let Some(prev) = *slot else {
            continue;
        };
        if sub.is_dummy(prev) {
            continue;
        }
        let mut path = vec![head];
        let mut cur = head;
        while let Some(next) = following[cur] {
            if !sub.is_dummy(next) {
                break;
            }
            if path.len() > total_n {
                return Err(ToroidalError::InvalidEmbedding(
                    "dummy path contains a cycle".to_string(),
                ));
            }
            path.push(next);
            cur = next;
        }
        covered += path.len();
        blocks.push(path);
    }

    if covered != total_n {
        return Err(ToroidalError::InvalidEmbedding(
            "dummy blocks require dummy paths between original vertices".to_string(),
        ));
    }

    Ok(blocks)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn subdivides_long_and_wrapping_edges() {
        let g = SimpleDigraph::from_indexed(3, vec![(0, 2), (2, 1)]).unwrap();
        let assign = LayerAssignment {
            layers: vec![vec![0], vec![1], vec![2]],
            torus_flags: vec![false, true],
        };
        let sub = insert_dummy_nodes(&g, &assign).unwrap();
        assert_eq!(sub.node_count, 5);
        assert_eq!(sub.segment_counts, vec![2, 2]);
        assert_eq!(sub.edges, vec![(0, 3), (3, 2), (2, 4), (4, 1)]);
        assert_eq!(sub.torus_flags, vec![false, false, true, false]);
        assert_eq!(sub.layers, vec![vec![0, 4], vec![1, 3], vec![2]]);
        let blocks = build_dummy_blocks(&sub).unwrap();
        assert_eq!(blocks, vec![vec![0], vec![1], vec![2], vec![3], vec![4]]);
    }
}
