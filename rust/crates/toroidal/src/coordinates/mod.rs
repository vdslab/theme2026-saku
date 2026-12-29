//! Toroidal coordinate assignment (non-LP methods and Sec. 4.3 L1/bend LPs).

pub mod blocks;
pub mod brandes_koepf;
pub mod lp;
pub mod periodic;

use gurobi_rs::Env;
use serde::{Deserialize, Serialize};

use crate::coordinates::blocks::{
    place_dummy_blocks_midpoint, place_dummy_blocks_with_targets, prepare_dummy_blocks_unsplit,
};
use crate::coordinates::brandes_koepf::compute_bk_positions;
use crate::coordinates::lp::optimize_positions_lp;
use crate::coordinates::periodic::{center_in_period, drawing_period};
use crate::crossing::CrossingResult;
use crate::error::ToroidalError;
use crate::solver::{SolverConfig, create_env};
use crate::subdivision::SubdividedGraph;

/// Default minimum vertical separation between consecutive nodes within a layer.
pub const MIN_NODE_GAP: f64 = 1.0;

/// Default bend penalty weight for `CoordinateMethod::BendLp`.
pub const DEFAULT_BEND_WEIGHT: f64 = 1.0;

/// Coordinate assignment method (paper Sec. 3.4 & Sec. 4.3).
#[derive(Debug, Clone, Copy, Default, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum CoordinateMethod {
    /// Proposed unsplit dummy-block periodic Brandes--Koepf (default, paper Alg. 1).
    #[default]
    PeriodicBk,
    /// Ablation variant using midpoint guides `(lower + latest) / 2` instead of 4-pass BK.
    PeriodicBkMidpoint,
    /// Standard 4-pass Brandes--Koepf with periodic projection.
    StandardBk,
    /// Equal integer vertical spacing within each layer (`uniform` baseline).
    EqualSpacing,
    /// Fixed-embedding L1 edge displacement LP (`torus_lp`, `bend_weight = 0`).
    L1Lp,
    /// Fixed-embedding L1 displacement + dummy bend penalty LP (`torus_lp`, `bend_weight > 0`).
    BendLp {
        /// Weight multiplying dummy-vertex slope-change L1 terms.
        bend_weight: f64,
    },
}

/// Output coordinates and shared vertical torus period.
#[derive(Debug, Clone, PartialEq)]
pub struct CoordinateResult {
    /// `(x, y)` coordinates indexed by vertex ID `0..sub.node_count`.
    pub positions: Vec<(f64, f64)>,
    /// Vertical torus period matching `y_max - y_min`.
    pub period: f64,
}

/// Assign vertex coordinates using the selected method, reusing `env` for LP methods.
///
/// # Errors
///
/// Returns [`ToroidalError`] if `min_gap` is invalid, block constraints cycle,
/// projection overflows the period, or LP solving fails.
pub fn assign_coordinates_with_env(
    sub: &SubdividedGraph,
    crossing: &CrossingResult,
    method: CoordinateMethod,
    min_gap: f64,
    env: Option<&Env>,
    solver_cfg: &SolverConfig,
) -> Result<CoordinateResult, ToroidalError> {
    if !min_gap.is_finite() || min_gap <= 0.0 {
        return Err(ToroidalError::InvalidCoordinates(
            "min_gap must be a finite positive number".to_string(),
        ));
    }

    match method {
        CoordinateMethod::PeriodicBk => {
            let (block_of, constraints) = prepare_dummy_blocks_unsplit(sub, &crossing.order)?;
            let period = constraints.period as f64 * min_gap;
            let (initial, _) = compute_bk_positions(
                sub,
                &crossing.order,
                &crossing.winding,
                min_gap,
                Some(period),
                false,
            )?;
            let target_y: Vec<f64> = initial.iter().map(|&(_, y)| y).collect();
            let positions = place_dummy_blocks_with_targets(
                sub,
                &crossing.order,
                &block_of,
                &constraints,
                &target_y,
                min_gap,
            );
            Ok(CoordinateResult { positions, period })
        }
        CoordinateMethod::PeriodicBkMidpoint => {
            let (block_of, constraints) = prepare_dummy_blocks_unsplit(sub, &crossing.order)?;
            let period = constraints.period as f64 * min_gap;
            let positions =
                place_dummy_blocks_midpoint(sub, &crossing.order, &block_of, &constraints, min_gap);
            Ok(CoordinateResult { positions, period })
        }
        CoordinateMethod::StandardBk => {
            let (positions, period) =
                compute_bk_positions(sub, &crossing.order, &crossing.winding, min_gap, None, true)?;
            Ok(CoordinateResult { positions, period })
        }
        CoordinateMethod::EqualSpacing => {
            let period = drawing_period(&crossing.order, min_gap);
            let mut y_by_node = vec![0.0f64; sub.node_count];
            for nodes in &crossing.order {
                for (j, &node) in nodes.iter().enumerate() {
                    y_by_node[node] = j as f64 * min_gap;
                }
            }
            center_in_period(&mut y_by_node, period, min_gap);
            let mut positions = vec![(0.0, 0.0); sub.node_count];
            for (layer_idx, nodes) in crossing.order.iter().enumerate() {
                let x = layer_idx as f64;
                for &node in nodes {
                    positions[node] = (x, y_by_node[node]);
                }
            }
            Ok(CoordinateResult { positions, period })
        }
        CoordinateMethod::L1Lp => {
            let period = drawing_period(&crossing.order, min_gap);
            let owned_env;
            let env_ref = if let Some(e) = env {
                e
            } else {
                owned_env = create_env(solver_cfg)?;
                &owned_env
            };
            optimize_positions_lp(
                sub,
                &crossing.order,
                &crossing.winding,
                period,
                min_gap,
                0.0,
                env_ref,
                solver_cfg,
            )
        }
        CoordinateMethod::BendLp { bend_weight } => {
            let period = drawing_period(&crossing.order, min_gap);
            let owned_env;
            let env_ref = if let Some(e) = env {
                e
            } else {
                owned_env = create_env(solver_cfg)?;
                &owned_env
            };
            optimize_positions_lp(
                sub,
                &crossing.order,
                &crossing.winding,
                period,
                min_gap,
                bend_weight,
                env_ref,
                solver_cfg,
            )
        }
    }
}

/// Assign vertex coordinates using the selected method (creates a Gurobi env only for LP modes).
///
/// # Errors
///
/// Returns [`ToroidalError`] if `min_gap` is invalid, block constraints cycle,
/// projection overflows the period, or LP solving fails.
pub fn assign_coordinates(
    sub: &SubdividedGraph,
    crossing: &CrossingResult,
    method: CoordinateMethod,
    min_gap: f64,
) -> Result<CoordinateResult, ToroidalError> {
    assign_coordinates_with_env(
        sub,
        crossing,
        method,
        min_gap,
        None,
        &SolverConfig::default(),
    )
}
