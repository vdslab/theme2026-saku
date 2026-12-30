//! Fixed-layer torus wrap minimization (used by binary search and Sec. 4.1 comparisons).
//!
//! Mirrors `torus_layout.layering.minimize_wraps` (Gurobi, unit span only).

use gurobi_rs::prelude::*;

use crate::error::ToroidalError;
use crate::layering::certificate::{SolverTraceEntry, record_model_trace};
use crate::layering::model::{
    RawLayerAssignment, SccBoundMode, add_layer_variables_and_constraints, read_assignment,
};
use crate::solver::{NormalizedStatus, SolverConfig, apply_common_params, has_assignment};

/// Result of solving the fixed-layer wrap-minimization ILP.
#[derive(Debug, Clone, PartialEq)]
pub struct FixedLayerSolve {
    /// Feasible assignment if found.
    pub assignment: Option<RawLayerAssignment>,
    /// Number of wrapping edges in `assignment`.
    pub torus_count: Option<usize>,
    /// Normalized termination status.
    pub status: NormalizedStatus,
    /// Total Gurobi runtime in seconds (including retry pass if triggered).
    pub runtime: f64,
}

/// Minimize wrapping edges for a fixed `layer_count` (unit span, uniform weight).
///
/// When `max_torus_count` is `Some(cap)`, sets `BestBdStop` and `BestObjStop` to `cap + 0.01`
/// for fast binary-search feasibility probing.
///
/// # Errors
///
/// Returns [`ToroidalError::InvalidLayerAssignment`] if `layer_count == 0`, or
/// [`ToroidalError::Solver`] on Gurobi API failures.
#[allow(clippy::too_many_arguments)]
pub fn solve_fixed_layers(
    node_count: usize,
    edges: &[(usize, usize)],
    layer_count: usize,
    max_torus_count: Option<usize>,
    initial_assignment: Option<&RawLayerAssignment>,
    fixed_zero_mask: Option<&[bool]>,
    scc_budgets: Option<&[(Vec<usize>, usize)]>,
    env: &Env,
    solver_cfg: &SolverConfig,
    trace: &mut Vec<SolverTraceEntry>,
) -> Result<FixedLayerSolve, ToroidalError> {
    if layer_count < 1 {
        return Err(ToroidalError::InvalidLayerAssignment(
            "layer_count must be positive".to_string(),
        ));
    }
    if !edges.is_empty() && layer_count < 2 {
        return Ok(FixedLayerSolve {
            assignment: None,
            torus_count: None,
            status: NormalizedStatus::Infeasible,
            runtime: 0.0,
        });
    }

    let effective_budgets = if max_torus_count.is_some() && scc_budgets.is_none_or(|b| b.len() < 2)
    {
        None
    } else {
        scc_budgets
    };
    let scc_mode = if max_torus_count.is_some() {
        SccBoundMode::Ge
    } else {
        SccBoundMode::Eq
    };

    let mut total_runtime = 0.0;
    let mut last_status = NormalizedStatus::Unknown;
    let mut last_assignment: Option<RawLayerAssignment> = None;
    let mut last_count: Option<usize> = None;

    for strict in [false, true] {
        let mut model = Model::with_env("Torus_Minimize_Torus_Edges", env)?;
        apply_common_params(&mut model, solver_cfg)?;
        if let Some(focus) = solver_cfg.tuning.mip_focus_step1b {
            model.set_param(param::MIPFocus, focus)?;
        }

        let (y_vars, t_vars) = add_layer_variables_and_constraints(
            &mut model,
            node_count,
            edges,
            layer_count,
            None,
            max_torus_count,
            fixed_zero_mask,
            effective_budgets,
            scc_mode,
            initial_assignment,
            strict,
            &solver_cfg.tuning,
        )?;

        let mut obj = Expr::default();
        for tv in t_vars.iter().flatten() {
            obj = obj + *tv;
        }
        model.set_objective(obj, ModelSense::Minimize)?;

        if let Some(cap) = max_torus_count {
            let stop = cap as f64 + 0.01;
            model.set_param(param::BestBdStop, stop)?;
            model.set_param(param::BestObjStop, stop)?;
        }

        model.optimize()?;
        let (status, sol_count, normalized, runtime) =
            record_model_trace("Torus_Minimize_Torus_Edges", &model, trace)?;
        total_runtime += runtime;
        let solved = has_assignment(status, sol_count);

        if !solved {
            last_assignment = None;
            last_count = None;
            last_status = normalized;
            if let Some(cap) = max_torus_count {
                let bound = model
                    .get_attr(attr::ObjBound)
                    .ok()
                    .filter(|v| v.is_finite() && v.abs() < 1e90);
                if status == Status::Infeasible
                    || (matches!(
                        status,
                        Status::Optimal | Status::UserObjLimit | Status::TimeLimit | Status::CutOff
                    ) && bound.is_some_and(|b| b > cap as f64 + 1e-4))
                {
                    last_status = NormalizedStatus::Infeasible;
                } else {
                    last_status = NormalizedStatus::Unknown;
                }
            }
            break;
        }

        let (maybe_assign, _) = read_assignment(
            &model,
            node_count,
            edges,
            &y_vars,
            &t_vars,
            fixed_zero_mask,
            layer_count,
            true,
        )?;

        let Some(assign) = maybe_assign else {
            last_assignment = None;
            last_count = None;
            last_status = NormalizedStatus::Unknown;
            // Retry with strict numerical tolerances if integer reconstruction failed.
            continue;
        };

        let count = assign.flags.iter().filter(|&&f| f).count();
        if let Some(cap) = max_torus_count
            && count > cap
        {
            let bound = model
                .get_attr(attr::ObjBound)
                .ok()
                .filter(|v| v.is_finite() && v.abs() < 1e90);
            last_assignment = None;
            last_count = None;
            last_status = if status == Status::Infeasible
                || (matches!(
                    status,
                    Status::Optimal | Status::UserObjLimit | Status::TimeLimit | Status::CutOff
                ) && bound.is_some_and(|b| b > cap as f64 + 1e-4))
            {
                NormalizedStatus::Infeasible
            } else {
                NormalizedStatus::Unknown
            };
            break;
        }

        last_assignment = Some(assign);
        last_count = Some(count);
        last_status = normalized;
        break;
    }

    Ok(FixedLayerSolve {
        assignment: last_assignment,
        torus_count: last_count,
        status: last_status,
        runtime: total_runtime,
    })
}
