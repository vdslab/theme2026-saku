//! End-to-end cylindrical layout pipeline assembling all four phases.

use std::time::Instant;

use layout_core::SimpleDigraph;

use crate::coordinate_assignment::{CylindricalCoordinates, assign_coordinates};
use crate::crossing_reduction::{CyclicOrderingResult, reduce_crossings};
use crate::error::CylindricalError;
use crate::layer_assignment::{CyclicLevelingConfig, CyclicLevelingResult, assign_layers_se_mst};
use crate::subdivision::{ProperCyclicGraph, insert_dummy_nodes};

/// Configuration for the cylindrical layout pipeline.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct CylindricalConfig {
    /// Cyclic leveling settings (`se-mst`).
    pub leveling: CyclicLevelingConfig,
    /// Number of global k-level sifting rounds.
    pub rounds: usize,
    /// Horizontal spacing between adjacent layers.
    pub layer_gap: f64,
    /// Minimum vertical spacing between consecutive vertices in a layer.
    pub min_node_gap: f64,
}

impl Default for CylindricalConfig {
    fn default() -> Self {
        Self {
            leveling: CyclicLevelingConfig::default(),
            rounds: 5,
            layer_gap: 1.0,
            min_node_gap: 1.0,
        }
    }
}

/// Complete output and per-stage timings of the cylindrical pipeline.
#[derive(Debug, Clone)]
pub struct CylindricalPipelineResult {
    /// Input simple directed graph.
    pub graph: SimpleDigraph,
    /// Cyclic layer assignment result.
    pub leveling: CyclicLevelingResult,
    /// Subdivided proper cyclic graph.
    pub subdivided: ProperCyclicGraph,
    /// Crossing reduction ordering result.
    pub ordering: CyclicOrderingResult,
    /// Final 2D unrolled coordinates.
    pub coordinates: CylindricalCoordinates,
    /// Elapsed wall time (seconds) for leveling.
    pub leveling_time: f64,
    /// Elapsed wall time (seconds) for dummy insertion.
    pub subdivision_time: f64,
    /// Elapsed wall time (seconds) for crossing reduction.
    pub crossing_time: f64,
    /// Elapsed wall time (seconds) for coordinate assignment.
    pub coordinate_time: f64,
}

/// Run the full cylindrical layout pipeline (`se-mst` -> subdivision -> global sifting -> cyclic BK).
///
/// # Errors
///
/// Returns [`CylindricalError`] if any stage encounters invalid configuration or an invariant failure.
pub fn run_pipeline(
    graph: &SimpleDigraph,
    config: &CylindricalConfig,
) -> Result<CylindricalPipelineResult, CylindricalError> {
    let t0 = Instant::now();
    let leveling = assign_layers_se_mst(graph, &config.leveling)?;
    let leveling_time = t0.elapsed().as_secs_f64();

    let t0 = Instant::now();
    let subdivided = insert_dummy_nodes(graph, &leveling);
    let subdivision_time = t0.elapsed().as_secs_f64();

    let t0 = Instant::now();
    let ordering = reduce_crossings(&subdivided, config.rounds)?;
    let crossing_time = t0.elapsed().as_secs_f64();

    let t0 = Instant::now();
    let coordinates = assign_coordinates(
        &subdivided,
        &ordering.order,
        config.layer_gap,
        config.min_node_gap,
    )?;
    let coordinate_time = t0.elapsed().as_secs_f64();

    Ok(CylindricalPipelineResult {
        graph: graph.clone(),
        leveling,
        subdivided,
        ordering,
        coordinates,
        leveling_time,
        subdivision_time,
        crossing_time,
        coordinate_time,
    })
}
