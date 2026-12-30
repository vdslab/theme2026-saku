//! Step 2: minimum total edge span (`diff`) with simplex LP warm start.
//!
//! Mirrors `torus_layout.layering.balance.diff` (Gurobi, unit span, uniform weight).

use std::time::Instant;

use gurobi_rs::prelude::*;
use layout_core::{SimpleDigraph, ranks_fit_unit_span, reconstruct_integer_layers_unit_span};

use crate::error::ToroidalError;
use crate::layering::certificate::{SolverTraceEntry, record_model_trace};
use crate::layering::model::{
    INTEGER_TOLERANCE, RawLayerAssignment, SccBoundMode, add_layer_variables_and_constraints,
    read_assignment, valid_warm_start,
};
use crate::solver::{NormalizedStatus, SolverConfig, apply_common_params, has_assignment};
use crate::subdivision::LayerAssignment;

/// Complete output of Step 2 (`diff` balance optimization).
#[derive(Debug, Clone, PartialEq)]
pub struct LayeringOutput {
    /// Layer assignment ready for dummy insertion.
    pub assignment: LayerAssignment,
    /// Integer rank per original vertex `0..node_count`.
    pub ranks: Vec<usize>,
    /// Total directed cyclic span `sum(y[v] - y[u] + L * t[e])`.
    pub total_span: usize,
    /// Normalized solver status.
    pub status: NormalizedStatus,
    /// Wall-clock runtime of Step 2 in seconds.
    pub runtime: f64,
    /// Total Gurobi solver time in seconds (including warm/recovery LPs).
    pub solver_time: f64,
}

fn span_coefficients(node_count: usize, edges: &[(usize, usize)]) -> Vec<f64> {
    let mut coeff = vec![0.0f64; node_count];
    for &(u, v) in edges {
        coeff[u] -= 1.0;
        coeff[v] += 1.0;
    }
    coeff
}

fn compute_total_span(
    edges: &[(usize, usize)],
    ranks: &[usize],
    flags: &[bool],
    layer_count: usize,
) -> usize {
    edges
        .iter()
        .zip(flags)
        .map(|(&(u, v), &wraps)| {
            let diff = ranks[v] as isize - ranks[u] as isize
                + if wraps { layer_count as isize } else { 0 };
            diff.max(0) as usize
        })
        .sum()
}

fn build_layer_assignment(
    node_count: usize,
    layer_count: usize,
    ranks: &[usize],
    flags: &[bool],
) -> LayerAssignment {
    let mut layers = vec![Vec::new(); layer_count.max(1)];
    for (v, &r) in ranks.iter().enumerate().take(node_count) {
        layers[r].push(v);
    }
    LayerAssignment {
        layers,
        torus_flags: flags.to_vec(),
    }
}

fn solve_fixed_t_lp(
    node_count: usize,
    edges: &[(usize, usize)],
    flags: &[bool],
    layer_count: usize,
    env: &Env,
    trace: &mut Vec<SolverTraceEntry>,
) -> Result<(Option<Vec<usize>>, f64), ToroidalError> {
    let coeff = span_coefficients(node_count, edges);
    let torus_count = flags.iter().filter(|&&f| f).count();

    let mut model = Model::with_env("Torus_Balance_Diff_WarmLP", env)?;
    let ub = (layer_count - 1) as f64;
    let y_vars: Vec<Var> = (0..node_count)
        .map(|v| {
            model.add_var(
                &format!("y_{v}"),
                VarType::Continuous,
                coeff[v],
                0.0,
                ub,
                [],
            )
        })
        .collect::<Result<Vec<_>, _>>()?;

    for (eidx, (&(u, v), &wraps)) in edges.iter().zip(flags).enumerate() {
        if wraps {
            model.add_constr(&format!("diff_{eidx}"), c!(y_vars[u] - y_vars[v] >= 1.0))?;
        } else {
            model.add_constr(&format!("diff_{eidx}"), c!(y_vars[v] - y_vars[u] >= 1.0))?;
        }
    }

    model.set_attr(attr::ObjCon, (layer_count * torus_count) as f64)?;
    model.set_attr(attr::ModelSense, ModelSense::Minimize)?;
    model.set_param(param::Method, 1)?; // Dual simplex returns a vertex of the TU polytope.
    model.set_param(param::Threads, 1)?;
    model.set_param(param::Seed, 0)?;
    model.set_param(param::TimeLimit, 5.0)?;
    model.optimize()?;

    let (status, sol_count, _norm, runtime) =
        record_model_trace("Torus_Balance_Diff_WarmLP", &model, trace)?;
    if !has_assignment(status, sol_count) {
        return Ok((None, runtime));
    }

    let vals = model.get_obj_attr_batch(attr::X, y_vars)?;
    let mut ranks = Vec::with_capacity(node_count);
    for val in vals {
        let r = val.round();
        if (val - r).abs() > INTEGER_TOLERANCE {
            return Ok((None, runtime));
        }
        ranks.push(r.max(0.0) as usize);
    }

    if !ranks_fit_unit_span(node_count, edges, &ranks, flags, layer_count) {
        return Ok((None, runtime));
    }
    Ok((Some(ranks), runtime))
}

/// Minimize total edge span subject to fixed `(torus_count, layer_count)`.
///
/// Mirrors `torus_layout.layering.balance.diff._optimize_diff_gurobi` (unit span, uniform weight).
///
/// # Errors
///
/// Returns [`ToroidalError::LayeringFailed`] if no feasible assignment is found, or
/// [`ToroidalError::Solver`] on Gurobi API failures.
#[allow(clippy::too_many_arguments)]
pub fn optimize_diff(
    graph: &SimpleDigraph,
    torus_count: usize,
    layer_count: usize,
    initial_assignment: Option<&RawLayerAssignment>,
    fixed_zero_mask: Option<&[bool]>,
    scc_budgets: Option<&[(Vec<usize>, usize)]>,
    env: &Env,
    solver_cfg: &SolverConfig,
    trace: &mut Vec<SolverTraceEntry>,
) -> Result<LayeringOutput, ToroidalError> {
    let started = Instant::now();
    let n = graph.node_count();
    let edges = graph.edges();
    if layer_count < 1 {
        return Err(ToroidalError::InvalidLayerAssignment(
            "layer_count must be positive".to_string(),
        ));
    }

    let coeff = span_coefficients(n, edges);
    let mut aux_runtime = 0.0;
    let warm_holder: Option<RawLayerAssignment>;
    let mut warm_ref = initial_assignment;

    if let Some(init) = initial_assignment
        && valid_warm_start(
            n,
            edges,
            layer_count,
            Some(torus_count),
            None,
            fixed_zero_mask,
            scc_budgets,
            SccBoundMode::Eq,
            init,
        )
    {
        let (maybe_lp_ranks, lp_time) =
            solve_fixed_t_lp(n, edges, &init.flags, layer_count, env, trace)?;
        aux_runtime += lp_time;
        if let Some(lp_ranks) = maybe_lp_ranks {
            let gain: f64 = coeff
                .iter()
                .zip(&lp_ranks)
                .zip(&init.ranks)
                .map(|((&c, &new_r), &old_r)| c * (new_r as f64 - old_r as f64))
                .sum();
            if gain <= 1e-7 {
                warm_holder = Some(RawLayerAssignment {
                    ranks: lp_ranks,
                    flags: init.flags.clone(),
                });
                warm_ref = warm_holder.as_ref();
            }
        }
    }

    let mut model = Model::with_env("Torus_Balance_Diff", env)?;
    apply_common_params(&mut model, solver_cfg)?;
    if let Some(focus) = solver_cfg.tuning.mip_focus_step2 {
        model.set_param(param::MIPFocus, focus)?;
    }
    if let Some(nr_time) = solver_cfg.tuning.no_rel_heur_time_step2 {
        model.set_param(param::NoRelHeurTime, nr_time)?;
    }

    let (y_vars, t_vars) = add_layer_variables_and_constraints(
        &mut model,
        n,
        edges,
        layer_count,
        Some(torus_count),
        None,
        fixed_zero_mask,
        scc_budgets,
        SccBoundMode::Eq,
        warm_ref,
        false,
        &solver_cfg.tuning,
    )?;

    let mut obj = Expr::default();
    for (v, &c) in y_vars.iter().zip(&coeff) {
        if c != 0.0 {
            obj = obj + c * *v;
        }
    }
    model.set_objective(obj, ModelSense::Minimize)?;
    model.set_attr(attr::ObjCon, (layer_count * torus_count) as f64)?;
    model.optimize()?;

    let (status, sol_count, mut normalized, mip_runtime) =
        record_model_trace("Torus_Balance_Diff", &model, trace)?;
    let solved = has_assignment(status, sol_count);
    if !solved {
        return Err(ToroidalError::LayeringFailed(format!(
            "balance diff failed (status={normalized:?})"
        )));
    }

    let (maybe_assign, any_non_tol) = read_assignment(
        &model,
        n,
        edges,
        &y_vars,
        &t_vars,
        fixed_zero_mask,
        layer_count,
        false,
    )?;
    let Some(mut assign) = maybe_assign else {
        return Err(ToroidalError::LayeringFailed(
            "failed to extract assignment from balance diff model".to_string(),
        ));
    };

    if any_non_tol || !ranks_fit_unit_span(n, edges, &assign.ranks, &assign.flags, layer_count) {
        let (maybe_restored, rec_time) =
            solve_fixed_t_lp(n, edges, &assign.flags, layer_count, env, trace)?;
        aux_runtime += rec_time;
        if let Some(restored_ranks) = maybe_restored {
            assign.ranks = restored_ranks;
            let recovered_cost =
                compute_total_span(edges, &assign.ranks, &assign.flags, layer_count) as f64;
            let obj_val = model.get_attr(attr::ObjVal).unwrap_or(f64::INFINITY);
            if recovered_cost > obj_val + 1e-5 {
                normalized = NormalizedStatus::Feasible;
            }
        } else {
            normalized = NormalizedStatus::Feasible;
            if !ranks_fit_unit_span(n, edges, &assign.ranks, &assign.flags, layer_count) {
                let Some((rec_ranks, _)) =
                    reconstruct_integer_layers_unit_span(n, edges, &assign.flags, layer_count)
                else {
                    return Err(ToroidalError::LayeringFailed(
                        "failed to restore integer layers after balance diff".to_string(),
                    ));
                };
                assign.ranks = rec_ranks;
            }
        }
    }

    let total_span = compute_total_span(edges, &assign.ranks, &assign.flags, layer_count);
    let assignment = build_layer_assignment(n, layer_count, &assign.ranks, &assign.flags);
    Ok(LayeringOutput {
        assignment,
        ranks: assign.ranks,
        total_span,
        status: normalized,
        runtime: started.elapsed().as_secs_f64(),
        solver_time: mip_runtime + aux_runtime,
    })
}
