//! Error types for the radial Sugiyama layout pipeline.

use thiserror::Error;

/// Errors returned by the radial layout pipeline and renderer.
#[derive(Debug, Error)]
pub enum RadialError {
    /// Core graph validation or preprocessing error.
    #[error(transparent)]
    Core(#[from] layout_core::CoreError),
    /// Rendering or export error.
    #[error(transparent)]
    Render(#[from] layout_render::RenderError),
    /// Invalid user-supplied parameter.
    #[error("invalid radial layout parameter: {0}")]
    InvalidParameter(String),
    /// Internal algorithm invariant violation.
    #[error("radial layout invariant violated: {0}")]
    AlgorithmInvariant(String),
}
