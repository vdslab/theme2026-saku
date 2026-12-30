//! Graph representations and JSON input/output types.

use std::collections::{HashMap, HashSet};
use std::fmt;

use serde::{Deserialize, Serialize};

use crate::error::CoreError;

/// Vertex label matching Python's `int | str` contract in JSON inputs.
#[derive(Debug, Clone, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(untagged)]
pub enum NodeLabel {
    /// Integer vertex identifier.
    Int(i64),
    /// String vertex identifier.
    Str(String),
}

impl fmt::Display for NodeLabel {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Int(v) => write!(f, "{v}"),
            Self::Str(s) => f.write_str(s),
        }
    }
}

/// Raw JSON graph format (`{"nodes": [...], "edges": [[u, v], ...]}`).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct RawGraphJson {
    /// Vertex labels in input order.
    pub nodes: Vec<NodeLabel>,
    /// Directed edges as `[source, target]` pairs in input order.
    pub edges: Vec<[NodeLabel; 2]>,
}

/// Indexed simple directed graph preserving first-seen node and edge ordering.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SimpleDigraph {
    labels: Vec<NodeLabel>,
    edges: Vec<(usize, usize)>,
}

impl SimpleDigraph {
    /// Build a loopless simple digraph from raw JSON, rejecting self-loops and unknown endpoints.
    ///
    /// Duplicate nodes and duplicate edges are removed while preserving first occurrence order.
    ///
    /// # Errors
    ///
    /// Returns [`CoreError::InvalidEdgeEndpoint`] or [`CoreError::SelfLoop`] on invalid input.
    pub fn from_raw(raw: &RawGraphJson) -> Result<Self, CoreError> {
        Self::build_from_raw(raw, false)
    }

    /// Normalize a raw JSON graph by dropping self-loops and duplicate edges while preserving order.
    ///
    /// Matches `cylindrical_layout::layer_assignment::normalize_simple_digraph`.
    ///
    /// # Errors
    ///
    /// Returns [`CoreError::InvalidEdgeEndpoint`] if an edge references an unknown node.
    pub fn from_raw_normalized(raw: &RawGraphJson) -> Result<Self, CoreError> {
        Self::build_from_raw(raw, true)
    }

    fn build_from_raw(raw: &RawGraphJson, drop_self_loops: bool) -> Result<Self, CoreError> {
        let mut labels = Vec::with_capacity(raw.nodes.len());
        let mut index_of: HashMap<NodeLabel, usize> = HashMap::with_capacity(raw.nodes.len());
        for label in &raw.nodes {
            if !index_of.contains_key(label) {
                let id = labels.len();
                index_of.insert(label.clone(), id);
                labels.push(label.clone());
            }
        }

        let mut edges = Vec::with_capacity(raw.edges.len());
        let mut seen = HashSet::with_capacity(raw.edges.len());
        for [src, dst] in &raw.edges {
            let Some(&u) = index_of.get(src) else {
                return Err(CoreError::InvalidEdgeEndpoint {
                    endpoint: src.to_string(),
                });
            };
            let Some(&v) = index_of.get(dst) else {
                return Err(CoreError::InvalidEdgeEndpoint {
                    endpoint: dst.to_string(),
                });
            };
            if u == v {
                if drop_self_loops {
                    continue;
                }
                return Err(CoreError::SelfLoop {
                    node: src.to_string(),
                });
            }
            if seen.insert((u, v)) {
                edges.push((u, v));
            }
        }

        Ok(Self { labels, edges })
    }

    /// Build a loopless simple digraph from `0..node_count` vertex indices.
    ///
    /// # Errors
    ///
    /// Returns [`CoreError::InvalidEdgeEndpoint`] or [`CoreError::SelfLoop`] on invalid input.
    pub fn from_indexed(
        node_count: usize,
        raw_edges: Vec<(usize, usize)>,
    ) -> Result<Self, CoreError> {
        let labels = (0..node_count)
            .map(|i| NodeLabel::Int(i64::try_from(i).expect("node index fits in i64")))
            .collect();
        let mut edges = Vec::with_capacity(raw_edges.len());
        let mut seen = HashSet::with_capacity(raw_edges.len());
        for (u, v) in raw_edges {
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
            if u == v {
                return Err(CoreError::SelfLoop {
                    node: u.to_string(),
                });
            }
            if seen.insert((u, v)) {
                edges.push((u, v));
            }
        }
        Ok(Self { labels, edges })
    }

    /// Number of vertices.
    #[must_use]
    pub fn node_count(&self) -> usize {
        self.labels.len()
    }

    /// Number of unique directed edges.
    #[must_use]
    pub fn edge_count(&self) -> usize {
        self.edges.len()
    }

    /// Directed edges as indexed `(source, target)` pairs.
    #[must_use]
    pub fn edges(&self) -> &[(usize, usize)] {
        &self.edges
    }

    /// Original vertex labels in indexed order.
    #[must_use]
    pub fn labels(&self) -> &[NodeLabel] {
        &self.labels
    }

    /// Original label for a vertex index.
    #[must_use]
    pub fn label(&self, id: usize) -> &NodeLabel {
        &self.labels[id]
    }

    /// Convert back to the raw JSON representation.
    #[must_use]
    pub fn to_raw_json(&self) -> RawGraphJson {
        RawGraphJson {
            nodes: self.labels.clone(),
            edges: self
                .edges
                .iter()
                .map(|&(u, v)| [self.labels[u].clone(), self.labels[v].clone()])
                .collect(),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn from_raw_deduplicates_and_preserves_order() {
        let raw: RawGraphJson = serde_json::from_str(
            r#"{"nodes":["b","a","b","c"],"edges":[["b","a"],["b","a"],["a","c"]]}"#,
        )
        .unwrap();
        let g = SimpleDigraph::from_raw(&raw).unwrap();
        assert_eq!(g.node_count(), 3);
        assert_eq!(g.edges(), &[(0, 1), (1, 2)]);
        assert_eq!(g.label(0), &NodeLabel::Str("b".to_string()));
        assert_eq!(g.to_raw_json().nodes.len(), 3);
    }

    #[test]
    fn from_raw_rejects_self_loop_and_unknown_endpoint() {
        let self_loop = RawGraphJson {
            nodes: vec![NodeLabel::Int(0), NodeLabel::Int(1)],
            edges: vec![[NodeLabel::Int(0), NodeLabel::Int(0)]],
        };
        assert!(matches!(
            SimpleDigraph::from_raw(&self_loop),
            Err(CoreError::SelfLoop { .. })
        ));

        let normalized = SimpleDigraph::from_raw_normalized(&self_loop).unwrap();
        assert_eq!(normalized.edge_count(), 0);

        let missing = RawGraphJson {
            nodes: vec![NodeLabel::Int(0)],
            edges: vec![[NodeLabel::Int(0), NodeLabel::Int(9)]],
        };
        assert!(matches!(
            SimpleDigraph::from_raw(&missing),
            Err(CoreError::InvalidEdgeEndpoint { .. })
        ));
    }

    #[test]
    fn from_indexed_validates_bounds_and_deduplicates() {
        let g = SimpleDigraph::from_indexed(3, vec![(0, 1), (0, 1), (1, 2)]).unwrap();
        assert_eq!(g.edges(), &[(0, 1), (1, 2)]);
        assert!(matches!(
            SimpleDigraph::from_indexed(2, vec![(0, 2)]),
            Err(CoreError::InvalidEdgeEndpoint { .. })
        ));
        assert!(matches!(
            SimpleDigraph::from_indexed(2, vec![(1, 1)]),
            Err(CoreError::SelfLoop { .. })
        ));
    }
}
