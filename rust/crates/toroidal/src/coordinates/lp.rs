//! Fixed-embedding toroidal L1 / bend-penalized LP coordinate assignment (paper Sec. 4.3).
//!
//! Mirrors `torus_layout.coordinates.optimization.optimize_positions` for `method="torus_lp"`.

use gurobi_rs::prelude::*;

use crate::coordinates::CoordinateResult;
use crate::domain::vertical_bounds;
use crate::error::ToroidalError;
use crate::solver::{SolverConfig, apply_common_params};
use crate::subdivision::SubdividedGraph;

const COORDINATE_FEASIBILITY_TOL: f64 = 1e-9;
const COORDINATE_OPTIMALITY_TOL: f64 = 1e-9;
const COORDINATE_BARRIER_TOL: f64 = 1e-10;
const COORDINATE_DOMAIN_MARGIN: f64 = 1e-8;

/// Minimize weighted lifted L1 displacement plus optional dummy-vertex bend penalty.
///
/// Requires `bend_weight >= 0.0`. When `bend_weight > 0.0`, every edge must have unit
/// horizontal span across cyclic layers.
///
/// # Errors
///
/// Returns [`ToroidalError::InvalidCoordinates`] on invalid inputs or non-optimal solve,
/// or [`ToroidalError::Solver`] on Gurobi API failures.
#[allow(clippy::too_many_arguments)]
pub fn optimize_positions_lp(
    sub: &SubdividedGraph,
    order: &[Vec<usize>],
    winding: &[i32],
    period: f64,
    min_gap: f64,
    bend_weight: f64,
    env: &Env,
    solver_cfg: &SolverConfig,
) -> Result<CoordinateResult, ToroidalError> {
    if !bend_weight.is_finite() || bend_weight < 0.0 {
        return Err(ToroidalError::InvalidCoordinates(
            "bend_weight must be finite and non-negative".to_string(),
        ));
    }
    if sub.node_count == 0 {
        return Ok(CoordinateResult {
            positions: Vec::new(),
            period,
        });
    }

    let m = order.len();
    let mut node_layer = vec![0usize; sub.node_count];
    for (layer_idx, nodes) in order.iter().enumerate() {
        for &node in nodes {
            node_layer[node] = layer_idx;
        }
    }

    if bend_weight > 0.0 {
        for (eid, &(u, v)) in sub.edges.iter().enumerate() {
            let wrap = usize::from(sub.torus_flags[eid]) * m;
            let dx = node_layer[v] as isize - node_layer[u] as isize + wrap as isize;
            if dx != 1 {
                return Err(ToroidalError::InvalidCoordinates(
                    "bend penalty requires unit horizontal edge spans".to_string(),
                ));
            }
        }
    }

    let mut incoming: Vec<Vec<usize>> = vec![Vec::new(); sub.node_count];
    let mut outgoing: Vec<Vec<usize>> = vec![Vec::new(); sub.node_count];
    for (eid, &(u, v)) in sub.edges.iter().enumerate() {
        incoming[v].push(eid);
        outgoing[u].push(eid);
    }

    let max_layer_size = order.iter().map(Vec::len).max().unwrap_or(1);
    let (lower, upper) = vertical_bounds(period, max_layer_size);
    let margin = COORDINATE_DOMAIN_MARGIN.max(min_gap * COORDINATE_DOMAIN_MARGIN);

    let mut model = Model::with_env("Torus_Coord_LP", env)?;
    apply_common_params(&mut model, solver_cfg)?;
    model.set_param(param::FeasibilityTol, COORDINATE_FEASIBILITY_TOL)?;
    model.set_param(param::OptimalityTol, COORDINATE_OPTIMALITY_TOL)?;
    model.set_param(param::BarConvTol, COORDINATE_BARRIER_TOL)?;

    let y_vars: Vec<Var> = (0..sub.node_count)
        .map(|node| {
            model.add_var(
                &format!("y_{node}"),
                VarType::Continuous,
                0.0,
                lower + margin,
                upper - margin,
                [],
            )
        })
        .collect::<Result<Vec<_>, _>>()?;

    for (layer_idx, nodes) in order.iter().enumerate() {
        for pair in nodes.windows(2) {
            model.add_constr(
                &format!("sep_{layer_idx}_{}_{}", pair[0], pair[1]),
                c!(y_vars[pair[1]] - y_vars[pair[0]] >= min_gap),
            )?;
        }
        if let (Some(&first), Some(&last)) = (nodes.first(), nodes.last()) {
            model.add_constr(
                &format!("per_{layer_idx}"),
                c!(y_vars[last] - y_vars[first] <= period - min_gap),
            )?;
        }
    }

    // Build edge L1 epigraph variables: a_e >= |y[v] - y[u] + w[e] * period|.
    for (eid, &(u, v)) in sub.edges.iter().enumerate() {
        let offset = f64::from(winding[eid]) * period;
        let a_e = model.add_var(
            &format!("ae_{eid}"),
            VarType::Continuous,
            1.0,
            0.0,
            f64::INFINITY,
            [],
        )?;
        model.add_constr(
            &format!("ae_pos_{eid}"),
            c!(a_e >= y_vars[v] - y_vars[u] + offset),
        )?;
        model.add_constr(
            &format!("ae_neg_{eid}"),
            c!(a_e >= y_vars[u] - y_vars[v] - offset),
        )?;
    }

    // Build dummy-bend L1 epigraph variables: b_d >= |delta_j - delta_i|.
    if bend_weight > 0.0 {
        for node in sub.original_node_count..sub.node_count {
            if incoming[node].len() == 1 && outgoing[node].len() == 1 {
                let i = incoming[node][0];
                let j = outgoing[node][0];
                let (ui, vi) = sub.edges[i];
                let (uj, vj) = sub.edges[j];
                let offset = (f64::from(winding[j]) - f64::from(winding[i])) * period;
                let b_d = model.add_var(
                    &format!("bd_{node}"),
                    VarType::Continuous,
                    bend_weight,
                    0.0,
                    f64::INFINITY,
                    [],
                )?;
                let diff_expr = (y_vars[vj] - y_vars[uj]) - (y_vars[vi] - y_vars[ui]) + offset;
                model.add_constr(&format!("bd_pos_{node}"), c!(b_d >= diff_expr))?;
                let neg_expr = (y_vars[vi] - y_vars[ui]) - (y_vars[vj] - y_vars[uj]) - offset;
                model.add_constr(&format!("bd_neg_{node}"), c!(b_d >= neg_expr))?;
            }
        }
    }

    model.set_attr(attr::ModelSense, ModelSense::Minimize)?;
    model.optimize()?;

    let status = model.status()?;
    if status != Status::Optimal {
        return Err(ToroidalError::InvalidCoordinates(format!(
            "coordinate LP optimization failed: status={status:?}"
        )));
    }

    let y_vals = model.get_obj_attr_batch(attr::X, y_vars)?;
    let positions: Vec<(f64, f64)> = (0..sub.node_count)
        .map(|node| (node_layer[node] as f64, y_vals[node]))
        .collect();

    Ok(CoordinateResult { positions, period })
}
