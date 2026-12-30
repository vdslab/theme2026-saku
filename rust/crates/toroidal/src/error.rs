//! Error types for the toroidal layout pipeline.

use thiserror::Error;

/// Errors produced by toroidal subdivision, crossing reduction, seam optimization,
/// coordinate assignment, ILP/LP solving, or rendering.
#[derive(Debug, Error)]
pub enum ToroidalError {
    /// Input graph failed validation (e.g., invalid endpoints or self-loops).
    #[error("invalid graph: {0}")]
    InvalidGraph(String),

    /// Layer assignment failed validation.
    #[error("invalid layer assignment: {0}")]
    InvalidLayerAssignment(String),

    /// Crossing/embedding structure failed validation.
    #[error("invalid embedding: {0}")]
    InvalidEmbedding(String),

    /// Joint seam optimization could not achieve zero dummy-to-dummy seam crossings
    /// with an acyclic unsplit block order.
    #[error("joint seam optimization is infeasible with zero internal seams")]
    JointSeamInfeasible,

    /// Unsplit dummy block precedence constraints contain a cycle.
    #[error("unsplit dummy block constraints contain a cycle")]
    UnsplitBlockOrderCycle,

    /// Coordinate assignment inputs or parameters failed validation.
    #[error("invalid coordinates: {0}")]
    InvalidCoordinates(String),

    /// Layering failed to produce a feasible solution.
    #[error("layering failed: {0}")]
    LayeringFailed(String),

    /// Error returned by the Gurobi solver layer.
    #[error(transparent)]
    Solver(#[from] crate::solver::SolverError),

    /// Error returned by the SVG/PNG/PDF renderer.
    #[error(transparent)]
    Render(#[from] layout_render::RenderError),
}

impl From<gurobi_rs::Error> for ToroidalError {
    fn from(err: gurobi_rs::Error) -> Self {
        Self::Solver(crate::solver::SolverError::Gurobi(err))
    }
}
