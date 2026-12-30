//! Error types for the cylindrical (cyclic layered) layout pipeline.

use thiserror::Error;

/// Errors returned by the cylindrical layout pipeline and renderer.
#[derive(Debug, Error)]
pub enum CylindricalError {
    /// Core graph validation or preprocessing error.
    #[error(transparent)]
    Core(#[from] layout_core::CoreError),
    /// Rendering or export error.
    #[error(transparent)]
    Render(#[from] layout_render::RenderError),
    /// Provided layer count is zero.
    #[error("layer count must be at least 1, got {0}")]
    InvalidLayerCount(usize),
    /// Layer capacity cannot hold all vertices.
    #[error(
        "capacity ({capacity}) * layer_count ({layer_count}) must be >= node_count ({node_count})"
    )]
    InsufficientCapacity {
        /// Per-layer vertex capacity.
        capacity: usize,
        /// Number of cyclic layers.
        layer_count: usize,
        /// Number of vertices.
        node_count: usize,
    },
    /// Internal algorithm invariant violation.
    #[error("cylindrical layout invariant violated: {0}")]
    AlgorithmInvariant(String),
}
