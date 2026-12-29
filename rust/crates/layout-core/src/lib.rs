//! Core graph types, preprocessing, and shared layout interfaces.

pub mod cycle_removal;
pub mod error;
pub mod graph;
pub mod hierarchy;
pub mod network_simplex;
pub mod scc;

pub use cycle_removal::{CycleRemovalResult, remove_cycles};
pub use error::CoreError;
pub use graph::{NodeLabel, RawGraphJson, SimpleDigraph};
pub use hierarchy::{ProperHierarchy, insert_dummy_nodes};
pub use network_simplex::assign_layers_network_simplex;
pub use scc::{
    SccDecomposition, canonicalize_fas_flags, decompose_scc, ranks_fit_unit_span,
    reconstruct_integer_layers_unit_span, topological_order,
};

/// Returns the crate version string for smoke testing.
#[must_use]
pub fn crate_name() -> &'static str {
    "layout-core"
}

#[cfg(test)]
mod tests {
    use super::crate_name;

    #[test]
    fn smoke_returns_name() {
        assert_eq!(crate_name(), "layout-core");
    }
}
