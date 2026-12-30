//! Dummy-node subdivision matching `src/layout_common/hierarchy.py`.

use crate::error::CoreError;

/// Proper layered hierarchy where every segment spans exactly one layer.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ProperHierarchy {
    /// Number of original (non-dummy) vertices (`0..original_count`).
    pub original_count: usize,
    /// Total vertices including inserted dummy vertices.
    pub total_nodes: usize,
    /// Vertices grouped by layer index (`0..layers.len()`).
    pub layers: Vec<Vec<usize>>,
    /// Unit-span directed segments after subdivision.
    pub edges: Vec<(usize, usize)>,
    /// Expanded vertex path for each input edge, aligned with the input edge slice.
    pub chains: Vec<Vec<usize>>,
    /// Layer assignment for every original and dummy vertex.
    pub node_to_layer: Vec<usize>,
}

impl ProperHierarchy {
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

/// Replace every long edge `(u, v)` with a chain of unit-span segments via dummy vertices.
///
/// Dummy vertices receive consecutive IDs starting at `node_count` in input edge order,
/// and layer order from `ranks[u] + 1` to `ranks[v] - 1`.
///
/// # Errors
///
/// Returns [`CoreError::InvalidRankLength`] if `ranks.len() != node_count`,
/// [`CoreError::InvalidEdgeEndpoint`] if an edge endpoint is out of range, or
/// [`CoreError::NonForwardEdge`] if `ranks[v] <= ranks[u]`.
pub fn insert_dummy_nodes(
    node_count: usize,
    edges: &[(usize, usize)],
    ranks: &[usize],
) -> Result<ProperHierarchy, CoreError> {
    if ranks.len() != node_count {
        return Err(CoreError::InvalidRankLength {
            expected: node_count,
            actual: ranks.len(),
        });
    }

    let max_rank = ranks.iter().copied().max();
    let layer_count = max_rank.map_or(0, |m| m + 1);
    let mut layers: Vec<Vec<usize>> = vec![Vec::new(); layer_count];
    let mut node_to_layer = ranks.to_vec();
    for (node, &layer) in ranks.iter().enumerate() {
        layers[layer].push(node);
    }

    let mut next_dummy = node_count;
    let mut proper_edges = Vec::new();
    let mut chains = Vec::with_capacity(edges.len());

    for &(u, v) in edges {
        if u >= node_count {
            return Err(CoreError::InvalidEdgeEndpoint {
                endpoint: u.to_string(),
            });
        }
        if v >= node_count {
            return Err(CoreError::InvalidEdgeEndpoint {
                endpoint: v.to_string(),
            });
        }
        let ru = ranks[u];
        let rv = ranks[v];
        if rv <= ru {
            return Err(CoreError::NonForwardEdge {
                u,
                v,
                rank_u: ru,
                rank_v: rv,
            });
        }

        let mut path = Vec::with_capacity(rv - ru + 1);
        path.push(u);
        for (layer, bucket) in layers.iter_mut().enumerate().take(rv).skip(ru + 1) {
            let dummy = next_dummy;
            next_dummy += 1;
            bucket.push(dummy);
            node_to_layer.push(layer);
            path.push(dummy);
        }
        path.push(v);
        for pair in path.windows(2) {
            proper_edges.push((pair[0], pair[1]));
        }
        chains.push(path);
    }

    Ok(ProperHierarchy {
        original_count: node_count,
        total_nodes: next_dummy,
        layers,
        edges: proper_edges,
        chains,
        node_to_layer,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn subdivides_long_edge_in_order() {
        let h = insert_dummy_nodes(3, &[(0, 2), (0, 1), (1, 2)], &[0, 1, 2]).unwrap();
        assert_eq!(h.original_count, 3);
        assert_eq!(h.total_nodes, 4);
        assert_eq!(h.dummy_count(), 1);
        assert!(!h.is_dummy(2));
        assert!(h.is_dummy(3));
        assert_eq!(h.layers, vec![vec![0], vec![1, 3], vec![2]]);
        assert_eq!(h.chains, vec![vec![0, 3, 2], vec![0, 1], vec![1, 2]]);
        assert_eq!(h.edges, vec![(0, 3), (3, 2), (0, 1), (1, 2)]);
        assert_eq!(h.node_to_layer, vec![0, 1, 2, 1]);
    }

    #[test]
    fn empty_graph_yields_empty_hierarchy() {
        let h = insert_dummy_nodes(0, &[], &[]).unwrap();
        assert_eq!(h.layers.len(), 0);
        assert_eq!(h.dummy_count(), 0);
    }

    #[test]
    fn rejects_invalid_rank_length_and_non_forward_edge() {
        assert!(matches!(
            insert_dummy_nodes(2, &[], &[0]),
            Err(CoreError::InvalidRankLength {
                expected: 2,
                actual: 1
            })
        ));
        assert!(matches!(
            insert_dummy_nodes(2, &[(0, 1)], &[1, 1]),
            Err(CoreError::NonForwardEdge { .. })
        ));
    }
}
