//! End-to-end radial Sugiyama layout pipeline.

use std::collections::HashSet;
use std::time::Instant;

use layout_core::{
    ProperHierarchy, SimpleDigraph, assign_layers_network_simplex, insert_dummy_nodes,
    remove_cycles,
};

use crate::coordinate_assignment::{RadialCoordinates, assign_coordinates};
use crate::crossing_reduction::{RadialEmbedding, reduce_crossings};
use crate::error::RadialError;

/// Configuration for the radial Sugiyama pipeline.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct RadialConfig {
    /// Number of crossing-reduction rounds (default `5`).
    pub rounds: usize,
    /// Radial spacing between consecutive concentric layers (default `1.0`).
    pub layer_gap: f64,
    /// Starting reference ray angle in radians (default `0.0`).
    pub start_angle: f64,
}

impl Default for RadialConfig {
    fn default() -> Self {
        Self {
            rounds: 5,
            layer_gap: 1.0,
            start_angle: 0.0,
        }
    }
}

/// Complete output and per-stage timings of the radial layout pipeline.
#[derive(Debug, Clone)]
pub struct RadialPipelineResult {
    /// Input simple directed graph.
    pub graph: SimpleDigraph,
    /// Original edges reversed during cycle removal (in input order).
    pub reversed_edges: Vec<(usize, usize)>,
    /// Deduplicated oriented DAG edges passed to layering and subdivision.
    pub layout_edges: Vec<(usize, usize)>,
    /// Network simplex layer ranks for original vertices.
    pub ranks: Vec<usize>,
    /// Subdivided proper hierarchy.
    pub hierarchy: ProperHierarchy,
    /// Crossing-reduced radial embedding.
    pub embedding: RadialEmbedding,
    /// Final polar and Cartesian coordinates.
    pub coordinates: RadialCoordinates,
    /// Elapsed wall time (seconds) for cycle removal.
    pub cycle_removal_time: f64,
    /// Elapsed wall time (seconds) for network simplex layering.
    pub layering_time: f64,
    /// Elapsed wall time (seconds) for dummy insertion.
    pub subdivision_time: f64,
    /// Elapsed wall time (seconds) for crossing reduction.
    pub crossing_time: f64,
    /// Elapsed wall time (seconds) for coordinate assignment.
    pub coordinate_time: f64,
}

/// Run the full radial pipeline (Eades--Lin--Smyth -> Network Simplex -> subdivision ->
/// global radial sifting -> Radial Brandes--Köpf).
///
/// # Errors
///
/// Returns [`RadialError`] if any stage fails validation or violates an invariant.
pub fn run_pipeline(
    graph: &SimpleDigraph,
    config: &RadialConfig,
) -> Result<RadialPipelineResult, RadialError> {
    let n = graph.node_count();

    let t0 = Instant::now();
    let acyclic = remove_cycles(n, graph.edges())?;
    let mut layout_edges = Vec::with_capacity(acyclic.dag_edges.len());
    let mut seen = HashSet::with_capacity(acyclic.dag_edges.len());
    for &e in &acyclic.dag_edges {
        if seen.insert(e) {
            layout_edges.push(e);
        }
    }
    let cycle_removal_time = t0.elapsed().as_secs_f64();

    let t0 = Instant::now();
    let ranks = assign_layers_network_simplex(n, &layout_edges)?;
    let layering_time = t0.elapsed().as_secs_f64();

    let t0 = Instant::now();
    let hierarchy = insert_dummy_nodes(n, &layout_edges, &ranks)?;
    let subdivision_time = t0.elapsed().as_secs_f64();

    let t0 = Instant::now();
    let embedding = reduce_crossings(&hierarchy, config.rounds)?;
    let crossing_time = t0.elapsed().as_secs_f64();

    let t0 = Instant::now();
    let coordinates =
        assign_coordinates(&hierarchy, &embedding, config.layer_gap, config.start_angle)?;
    let coordinate_time = t0.elapsed().as_secs_f64();

    Ok(RadialPipelineResult {
        graph: graph.clone(),
        reversed_edges: acyclic.reversed_edges,
        layout_edges,
        ranks,
        hierarchy,
        embedding,
        coordinates,
        cycle_removal_time,
        layering_time,
        subdivision_time,
        crossing_time,
        coordinate_time,
    })
}
