//! Shared unit-span Big-M ILP variables, warm start checks, and solution extraction.
//!
//! Mirrors `torus_layout.layering.lib.model` and `results.py` (unit span only).

use gurobi_rs::prelude::*;
use layout_core::{ranks_fit_unit_span, reconstruct_integer_layers_unit_span};

use crate::error::ToroidalError;
use crate::layering::fas_cuts::add_short_cycle_constraints;
use crate::solver::SolverTuning;

/// Tolerance for checking integrality of Gurobi MIP/LP variable values.
pub const INTEGER_TOLERANCE: f64 = 1e-6;

/// Constraint sense for per-SCC torus wrap budgets.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SccBoundMode {
    /// Exact equality (`== budget`).
    Eq,
    /// Lower bound (`>= budget`).
    Ge,
}

/// Raw vertex ranks `0..layer_count` and edge wrap flags aligned with `edges`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct RawLayerAssignment {
    /// Integer layer rank for each vertex `0..node_count`.
    pub ranks: Vec<usize>,
    /// Wrap flag for each directed edge in `edges`.
    pub flags: Vec<bool>,
}

/// Configure Big-M integrality and feasibility tolerances based on layer count.
///
/// # Errors
///
/// Returns [`ToroidalError::Solver`] if Gurobi rejects any parameter.
pub fn configure_big_m_tolerances(
    model: &mut Model,
    layer_count: usize,
    strict: bool,
) -> Result<(), ToroidalError> {
    if strict {
        model.set_param(param::IntFeasTol, 1e-9)?;
        model.set_param(param::FeasibilityTol, 1e-9)?;
    } else if layer_count >= 100 {
        let l = layer_count as f64;
        model.set_param(param::IntFeasTol, (0.01 / l).clamp(1e-9, 1e-5))?;
        model.set_param(param::FeasibilityTol, (0.01 / l).clamp(1e-9, 1e-6))?;
    }
    Ok(())
}

/// Check whether `initial` satisfies all constraints of the current ILP formulation.
#[allow(clippy::too_many_arguments)]
#[must_use]
pub fn valid_warm_start(
    node_count: usize,
    edges: &[(usize, usize)],
    layer_count: usize,
    torus_count: Option<usize>,
    max_torus_count: Option<usize>,
    fixed_zero_mask: Option<&[bool]>,
    scc_budgets: Option<&[(Vec<usize>, usize)]>,
    scc_bound_mode: SccBoundMode,
    initial: &RawLayerAssignment,
) -> bool {
    if !ranks_fit_unit_span(
        node_count,
        edges,
        &initial.ranks,
        &initial.flags,
        layer_count,
    ) {
        return false;
    }
    if let Some(mask) = fixed_zero_mask {
        for (&is_fixed, &flag) in mask.iter().zip(&initial.flags) {
            if is_fixed && flag {
                return false;
            }
        }
    }
    let count = initial.flags.iter().filter(|&&f| f).count();
    if let Some(exact) = torus_count
        && count != exact
    {
        return false;
    }
    if let Some(cap) = max_torus_count
        && count > cap
    {
        return false;
    }
    if let Some(budgets) = scc_budgets {
        for (edge_indices, budget) in budgets {
            let comp_count = edge_indices
                .iter()
                .filter(|&&idx| initial.flags[idx])
                .count();
            if comp_count < *budget || (scc_bound_mode == SccBoundMode::Eq && comp_count > *budget)
            {
                return false;
            }
        }
    }
    true
}

/// Build unit-span `y` (integer) and free `t` (binary) variables and constraints.
///
/// Returns `(y_vars, t_vars)` where `t_vars[e]` is `None` for fixed-zero inter-SCC edges.
///
/// # Errors
///
/// Returns [`ToroidalError::Solver`] on Gurobi API failures.
#[allow(clippy::too_many_arguments)]
pub fn add_layer_variables_and_constraints(
    model: &mut Model,
    node_count: usize,
    edges: &[(usize, usize)],
    layer_count: usize,
    torus_count: Option<usize>,
    max_torus_count: Option<usize>,
    fixed_zero_mask: Option<&[bool]>,
    scc_budgets: Option<&[(Vec<usize>, usize)]>,
    scc_bound_mode: SccBoundMode,
    initial_assignment: Option<&RawLayerAssignment>,
    strict_tolerances: bool,
    tuning: &SolverTuning,
) -> Result<(Vec<Var>, Vec<Option<Var>>), ToroidalError> {
    configure_big_m_tolerances(model, layer_count, strict_tolerances)?;

    let ub = (layer_count - 1) as f64;
    let y_vars: Vec<Var> = (0..node_count)
        .map(|v| model.add_var(&format!("y_{v}"), VarType::Integer, 0.0, 0.0, ub, []))
        .collect::<Result<Vec<_>, _>>()?;

    let mut t_vars: Vec<Option<Var>> = Vec::with_capacity(edges.len());
    let mut free_edges: Vec<(usize, usize)> = Vec::new();
    let mut free_t_vars: Vec<Var> = Vec::new();

    for (eidx, &edge) in edges.iter().enumerate() {
        let is_fixed_zero = fixed_zero_mask.is_some_and(|m| m[eidx]);
        if is_fixed_zero {
            t_vars.push(None);
        } else {
            let tv = model.add_var(&format!("t_{eidx}"), VarType::Binary, 0.0, 0.0, 1.0, [])?;
            t_vars.push(Some(tv));
            free_edges.push(edge);
            free_t_vars.push(tv);
        }
    }

    let mut base_rows = 0usize;
    if let Some(exact) = torus_count {
        let mut expr = Expr::default();
        for &tv in &free_t_vars {
            expr = expr + tv;
        }
        model.add_constr("fixed_torus_count", c!(expr == exact as f64))?;
        base_rows += 1;
    }

    if let Some(budgets) = scc_budgets {
        for (k, (edge_indices, budget)) in budgets.iter().enumerate() {
            let mut expr = Expr::default();
            for &eidx in edge_indices {
                if let Some(tv) = t_vars[eidx] {
                    expr = expr + tv;
                }
            }
            match scc_bound_mode {
                SccBoundMode::Eq => {
                    model.add_constr(&format!("scc_eq_{k}"), c!(expr == *budget as f64))?;
                }
                SccBoundMode::Ge => {
                    model.add_constr(&format!("scc_ge_{k}"), c!(expr >= *budget as f64))?;
                }
            }
            base_rows += 1;
        }
    }

    let big_m = layer_count as f64;
    for (eidx, &(u, v)) in edges.iter().enumerate() {
        if let Some(flag) = t_vars[eidx] {
            model.add_constr(
                &format!("wrap_b_{eidx}"),
                c!(y_vars[u] - y_vars[v] >= 1.0 - big_m * (1.0 - flag)),
            )?;
            model.add_constr(
                &format!("norm_{eidx}"),
                c!(y_vars[v] - y_vars[u] >= 1.0 - big_m * flag),
            )?;
            base_rows += 2;
        } else {
            model.add_constr(&format!("fixz_{eidx}"), c!(y_vars[v] - y_vars[u] >= 1.0))?;
            base_rows += 1;
        }
    }

    if !free_edges.is_empty() {
        add_short_cycle_constraints(model, &free_edges, &free_t_vars, base_rows, true)?;
    }

    model.update()?;

    if let Some(pri) = tuning.branch_priority_t {
        for v in &y_vars {
            model.set_obj_attr(attr::BranchPriority, v, 0)?;
        }
        for tv in t_vars.iter().flatten() {
            model.set_obj_attr(attr::BranchPriority, tv, pri)?;
        }
    }

    if tuning.var_hint_from_warmstart
        && let Some(initial) = initial_assignment
        && initial.flags.len() == edges.len()
    {
        for (maybe_t, &flag) in t_vars.iter().zip(&initial.flags) {
            if let Some(tv) = maybe_t {
                model.set_obj_attr(attr::VarHintVal, tv, if flag { 1.0 } else { 0.0 })?;
            }
        }
    }

    if let Some(initial) = initial_assignment
        && valid_warm_start(
            node_count,
            edges,
            layer_count,
            torus_count,
            max_torus_count,
            fixed_zero_mask,
            scc_budgets,
            scc_bound_mode,
            initial,
        )
    {
        for (v, &rank) in y_vars.iter().zip(&initial.ranks) {
            model.set_obj_attr(attr::Start, v, rank as f64)?;
        }
        for (maybe_t, &flag) in t_vars.iter().zip(&initial.flags) {
            if let Some(tv) = maybe_t {
                model.set_obj_attr(attr::Start, tv, if flag { 1.0 } else { 0.0 })?;
            }
        }
    }

    Ok((y_vars, t_vars))
}

/// Extract integer ranks and wrap flags from a solved model, optionally restoring exact integrality.
///
/// Returns `(assignment, any_non_integral_y)`.
///
/// # Errors
///
/// Returns [`ToroidalError::Solver`] if reading variable attributes fails.
#[allow(clippy::too_many_arguments)]
pub fn read_assignment(
    model: &Model,
    node_count: usize,
    edges: &[(usize, usize)],
    y_vars: &[Var],
    t_vars: &[Option<Var>],
    fixed_zero_mask: Option<&[bool]>,
    layer_count: usize,
    restore_integer: bool,
) -> Result<(Option<RawLayerAssignment>, bool), ToroidalError> {
    let y_vals = model.get_obj_attr_batch(attr::X, y_vars.iter().copied())?;
    let mut ranks = Vec::with_capacity(node_count);
    let mut any_non_exact = false;
    let mut any_non_tol = false;
    for val in y_vals {
        let r = val.round();
        if val != r {
            any_non_exact = true;
        }
        if (val - r).abs() > INTEGER_TOLERANCE {
            any_non_tol = true;
        }
        ranks.push(r.max(0.0) as usize);
    }

    let mut flags = Vec::with_capacity(edges.len());
    for (eidx, maybe_tv) in t_vars.iter().enumerate() {
        let is_fixed_zero = fixed_zero_mask.is_some_and(|m| m[eidx]);
        if is_fixed_zero {
            flags.push(false);
        } else if let Some(tv) = maybe_tv {
            let val = model.get_obj_attr(attr::X, tv)?;
            flags.push(val > 0.5);
        } else {
            flags.push(false);
        }
    }

    if restore_integer
        && (any_non_exact || !ranks_fit_unit_span(node_count, edges, &ranks, &flags, layer_count))
    {
        let Some((restored_ranks, _)) =
            reconstruct_integer_layers_unit_span(node_count, edges, &flags, layer_count)
        else {
            return Ok((None, any_non_tol));
        };
        if !ranks_fit_unit_span(node_count, edges, &restored_ranks, &flags, layer_count) {
            return Ok((None, any_non_tol));
        }
        ranks = restored_ranks;
    }

    Ok((Some(RawLayerAssignment { ranks, flags }), any_non_tol))
}
