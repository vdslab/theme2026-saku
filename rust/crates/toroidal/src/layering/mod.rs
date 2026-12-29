//! Two-step Gurobi cyclic layering (min-FAS lazy cuts, binary search for `L*`, `diff` balance).

pub mod balance_diff;
pub mod certificate;
pub mod fas_cuts;
pub mod minimize_wraps;
pub mod model;
pub mod search;

use gurobi_rs::Env;
use layout_core::SimpleDigraph;

use crate::error::ToroidalError;
use crate::solver::{SolverConfig, create_env};

pub use balance_diff::{LayeringOutput, optimize_diff};
pub use certificate::{LayeringCertificate, SolverTraceEntry, check_layering_certificates};
pub use minimize_wraps::{FixedLayerSolve, solve_fixed_layers};
pub use model::RawLayerAssignment;
pub use search::{LayerSearchResult, compress_layers_unit_span, find_minimum_configuration};

/// Full layering result including solver trace and optimality certificate.
#[derive(Debug, Clone, PartialEq)]
pub struct FullLayeringResult {
    /// Step 1 search result (`T*`, `L*`).
    pub search: LayerSearchResult,
    /// Step 2 span-balanced assignment.
    pub balance: LayeringOutput,
    /// Solver trace recorded across all Gurobi models in Steps 1 and 2.
    pub trace: Vec<SolverTraceEntry>,
    /// Optimality certificates derived from `trace`.
    pub certificate: LayeringCertificate,
}

/// Run Steps 1 and 2 using an existing shared Gurobi [`Env`].
///
/// # Errors
///
/// Returns [`ToroidalError`] if either optimization stage fails.
pub fn assign_layers_with_env(
    graph: &SimpleDigraph,
    env: &Env,
    solver_cfg: &SolverConfig,
) -> Result<FullLayeringResult, ToroidalError> {
    let mut trace = Vec::new();
    let search = find_minimum_configuration(graph, env, solver_cfg, &mut trace)?;
    let balance = optimize_diff(
        graph,
        search.torus_count,
        search.layer_count,
        Some(&search.initial_assignment),
        search.fixed_zero_mask.as_deref(),
        search.scc_budgets.as_deref(),
        env,
        solver_cfg,
        &mut trace,
    )?;
    let certificate =
        check_layering_certificates(&trace, Some(search.layer_count), Some(search.torus_count));
    Ok(FullLayeringResult {
        search,
        balance,
        trace,
        certificate,
    })
}

/// Run Steps 1 and 2 creating a single shared Gurobi [`Env`] for the call.
///
/// # Errors
///
/// Returns [`ToroidalError`] if environment creation or optimization fails.
pub fn assign_layers(
    graph: &SimpleDigraph,
    solver_cfg: &SolverConfig,
) -> Result<FullLayeringResult, ToroidalError> {
    let env = create_env(solver_cfg)?;
    assign_layers_with_env(graph, &env, solver_cfg)
}
