//! Error types for core graph and preprocessing operations.

use thiserror::Error;

/// Errors produced when validating, normalizing, or preprocessing directed graphs.
#[derive(Debug, Error)]
pub enum CoreError {
    /// An edge references a vertex not present in the graph's node set.
    #[error("edge endpoint does not exist in node set: {endpoint}")]
    InvalidEdgeEndpoint {
        /// Display form of the missing endpoint.
        endpoint: String,
    },
    /// A self-loop was encountered where a loopless graph is required.
    #[error("self-loop is not allowed on node: {node}")]
    SelfLoop {
        /// Display form of the offending node.
        node: String,
    },
    /// An acyclic graph was required, but at least one directed cycle exists.
    #[error("graph contains a directed cycle")]
    GraphHasCycle,
    /// Rank vector length does not match the number of vertices.
    #[error("invalid rank slice length: expected {expected}, got {actual}")]
    InvalidRankLength {
        /// Expected number of vertices.
        expected: usize,
        /// Actual length of the provided rank slice.
        actual: usize,
    },
    /// An edge does not strictly advance to a later layer.
    #[error("edge ({u}, {v}) does not advance forward: rank[{u}]={rank_u}, rank[{v}]={rank_v}")]
    NonForwardEdge {
        /// Source vertex index.
        u: usize,
        /// Target vertex index.
        v: usize,
        /// Layer rank of `u`.
        rank_u: usize,
        /// Layer rank of `v`.
        rank_v: usize,
    },
    /// Filesystem I/O error.
    #[error(transparent)]
    Io(#[from] std::io::Error),
    /// JSON serialization or deserialization error.
    #[error(transparent)]
    Json(#[from] serde_json::Error),
}
