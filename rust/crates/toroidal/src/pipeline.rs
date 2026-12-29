//! End-to-end toroidal Sugiyama layout pipeline reusing one shared Gurobi `Env`.

use std::time::Instant;

use layout_core::SimpleDigraph;
use serde::{Deserialize, Serialize};

use crate::coordinates::{
    CoordinateMethod, CoordinateResult, MIN_NODE_GAP, assign_coordinates_with_env,
};
use crate::crossing::{CrossingConfig, CrossingResult, reduce_crossings};
use crate::error::ToroidalError;
use crate::layering::{FullLayeringResult, assign_layers_with_env};
use crate::solver::{SolverConfig, create_env};
use crate::subdivision::{SubdividedGraph, insert_dummy_nodes};

/// Configuration for the full toroidal layout pipeline.
#[derive(Debug, Clone, PartialEq)]
pub struct ToroidalConfig {
    /// Gurobi solver license/budget configuration.
    pub solver: SolverConfig,
    /// Crossing reduction and seam optimization configuration.
    pub crossing: CrossingConfig,
    /// Coordinate assignment method.
    pub coordinate_method: CoordinateMethod,
    /// Minimum vertical separation between consecutive nodes within a layer.
    pub min_gap: f64,
}

impl Default for ToroidalConfig {
    fn default() -> Self {
        Self {
            solver: SolverConfig::default(),
            crossing: CrossingConfig::default(),
            coordinate_method: CoordinateMethod::default(),
            min_gap: MIN_NODE_GAP,
        }
    }
}

/// Per-stage wall-clock timings in seconds.
#[derive(Debug, Clone, Copy, Default, PartialEq, Serialize, Deserialize)]
pub struct ToroidalTimings {
    /// Step 1 (`T*`, `L*`) runtime.
    pub search_sec: f64,
    /// Step 2 (`diff` balance) runtime.
    pub balance_sec: f64,
    /// Dummy-node subdivision runtime.
    pub subdivision_sec: f64,
    /// Crossing reduction (initialization + sifting) runtime.
    pub sifting_sec: f64,
    /// Seam optimization DP / A* runtime.
    pub seam_dp_sec: f64,
    /// Total crossing reduction and seam optimization runtime.
    pub crossing_sec: f64,
    /// Coordinate assignment runtime.
    pub coordinate_sec: f64,
}

/// Complete output of the toroidal layout pipeline.
#[derive(Debug, Clone, PartialEq)]
pub struct ToroidalPipelineResult {
    /// Step 1 & Step 2 layering outputs, trace, and optimality certificate.
    pub layering: FullLayeringResult,
    /// Proper cyclic graph after unit-span dummy insertion.
    pub subdivided: SubdividedGraph,
    /// Final in-layer ordering, vertical windings, crossings, and diagnostics.
    pub crossing: CrossingResult,
    /// Final node coordinates and vertical torus period.
    pub coordinates: CoordinateResult,
    /// Per-stage wall-clock timings.
    pub timings: ToroidalTimings,
}

/// Execute the full toroidal layout pipeline using a single shared Gurobi [`gurobi_rs::Env`].
///
/// # Errors
///
/// Returns [`ToroidalError`] if environment creation, layering, subdivision, crossing
/// reduction, seam optimization, or coordinate assignment fails.
pub fn run_pipeline(
    graph: &SimpleDigraph,
    config: &ToroidalConfig,
) -> Result<ToroidalPipelineResult, ToroidalError> {
    let env = create_env(&config.solver)?;
    let layering = assign_layers_with_env(graph, &env, &config.solver)?;

    let t_sub = Instant::now();
    let subdivided = insert_dummy_nodes(graph, &layering.balance.assignment)?;
    let subdivision_sec = t_sub.elapsed().as_secs_f64();

    let t_cross = Instant::now();
    let crossing = reduce_crossings(&subdivided, config.crossing)?;
    let crossing_sec = t_cross.elapsed().as_secs_f64();

    let t_coord = Instant::now();
    let coordinates = assign_coordinates_with_env(
        &subdivided,
        &crossing,
        config.coordinate_method,
        config.min_gap,
        Some(&env),
        &config.solver,
    )?;
    let coordinate_sec = t_coord.elapsed().as_secs_f64();

    let timings = ToroidalTimings {
        search_sec: layering.search.runtime,
        balance_sec: layering.balance.runtime,
        subdivision_sec,
        sifting_sec: crossing.sifting_sec,
        seam_dp_sec: crossing.seam_dp_sec,
        crossing_sec,
        coordinate_sec,
    };

    Ok(ToroidalPipelineResult {
        layering,
        subdivided,
        crossing,
        coordinates,
        timings,
    })
}
