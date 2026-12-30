//! Step 1: exact minimum wrap count (`T*`) via SCC lazy-cut min-FAS + binary search for `L*`.
//!
//! Mirrors `torus_layout.layering.search` (Gurobi, unit span only).

use std::collections::HashMap;
use std::time::Instant;

use gurobi_rs::Env;
use layout_core::{SimpleDigraph, canonicalize_fas_flags, decompose_scc, ranks_fit_unit_span};

use crate::error::ToroidalError;
use crate::layering::certificate::SolverTraceEntry;
use crate::layering::fas_cuts::solve_min_fas_component;
use crate::layering::minimize_wraps::solve_fixed_layers;
use crate::layering::model::RawLayerAssignment;
use crate::solver::{NormalizedStatus, SolverConfig};

/// Result of Step 1 (`T*` and `L*` search).
#[derive(Debug, Clone, PartialEq)]
pub struct LayerSearchResult {
    /// Minimum layer count `L*` achieving `torus_count`.
    pub layer_count: usize,
    /// Minimum wrap count `T*`.
    pub torus_count: usize,
    /// Wall-clock time for Step 1 in seconds.
    pub runtime: f64,
    /// Sum of Gurobi solver runtimes in seconds.
    pub solver_time: f64,
    /// Normalized overall status (`Optimal` iff both `T*` and `L*` are proven).
    pub status: NormalizedStatus,
    /// Feasible assignment attaining `(layer_count, torus_count)`.
    pub initial_assignment: RawLayerAssignment,
    /// Inter-SCC edges proven to have zero wraps (present when `T*` was proven optimal).
    pub fixed_zero_mask: Option<Vec<bool>>,
    /// Per-SCC wrap budgets `(edge_indices, budget)` when `T*` was proven optimal.
    pub scc_budgets: Option<Vec<(Vec<usize>, usize)>>,
}

/// Compress used integer ranks to contiguous `0..k-1` for unit-span assignments.
#[must_use]
pub fn compress_layers_unit_span(ranks: &[usize]) -> (usize, Vec<usize>) {
    if ranks.is_empty() {
        return (1, Vec::new());
    }
    let mut used = ranks.to_vec();
    used.sort_unstable();
    used.dedup();
    let mut map: HashMap<usize, usize> = HashMap::with_capacity(used.len());
    for (idx, &layer) in used.iter().enumerate() {
        map.insert(layer, idx);
    }
    let compressed = ranks.iter().map(|r| map[r]).collect();
    (used.len().max(1), compressed)
}

/// Find `(T*, L*)` using per-SCC binary-only lazy-cut min-FAS followed by binary search on `L`.
///
/// # Errors
///
/// Returns [`ToroidalError::LayeringFailed`] if any SCC or canonicalization fails to find a
/// feasible solution, or [`ToroidalError::Solver`] on Gurobi API failures.
pub fn find_minimum_configuration(
    graph: &SimpleDigraph,
    env: &Env,
    solver_cfg: &SolverConfig,
    trace: &mut Vec<SolverTraceEntry>,
) -> Result<LayerSearchResult, ToroidalError> {
    let started = Instant::now();
    let n = graph.node_count();
    let edges = graph.edges();

    if edges.is_empty() {
        return Ok(LayerSearchResult {
            layer_count: 1,
            torus_count: 0,
            runtime: started.elapsed().as_secs_f64(),
            solver_time: 0.0,
            status: NormalizedStatus::Optimal,
            initial_assignment: RawLayerAssignment {
                ranks: vec![0; n],
                flags: Vec::new(),
            },
            fixed_zero_mask: None,
            scc_budgets: None,
        });
    }

    let decomp = decompose_scc(n, edges);
    let mut fixed_zero_mask = vec![false; edges.len()];
    let mut comp_edge_indices: Vec<Vec<usize>> = vec![Vec::new(); decomp.components.len()];
    for (eidx, &(u, v)) in edges.iter().enumerate() {
        let cu = decomp.component_of[u];
        if cu == decomp.component_of[v] {
            comp_edge_indices[cu].push(eidx);
        } else {
            fixed_zero_mask[eidx] = true;
        }
    }

    let mut flags = vec![false; edges.len()];
    let mut budgets: Vec<(Vec<usize>, usize)> = Vec::new();
    let mut proved_optimal = true;
    let mut solver_time = 0.0;

    for (comp_idx, comp_nodes) in decomp.components.iter().enumerate() {
        let e_indices = &comp_edge_indices[comp_idx];
        if e_indices.is_empty() {
            continue;
        }
        let comp_edges: Vec<(usize, usize)> = e_indices.iter().map(|&i| edges[i]).collect();
        let (maybe_flags, maybe_count, status, runtime) =
            solve_min_fas_component(comp_nodes, &comp_edges, env, solver_cfg, trace)?;
        solver_time += runtime;
        let (Some(comp_flags), Some(count)) = (maybe_flags, maybe_count) else {
            return Err(ToroidalError::LayeringFailed(format!(
                "min-FAS failed for SCC {comp_idx} (status={status:?})"
            )));
        };
        proved_optimal = proved_optimal && status == NormalizedStatus::Optimal;
        for (&eidx, flag) in e_indices.iter().zip(comp_flags) {
            flags[eidx] = flag;
        }
        budgets.push((e_indices.clone(), count));
    }

    let Some((canon_flags, ranks, mut best_layers)) = canonicalize_fas_flags(n, edges, &flags)
    else {
        return Err(ToroidalError::LayeringFailed(
            "failed to canonicalize min-FAS flags into a DAG".to_string(),
        ));
    };

    let mut target_count = canon_flags.iter().filter(|&&f| f).count();
    let mut scc_budgets = if proved_optimal { Some(budgets) } else { None };
    let mut probe_fixed_zero = if proved_optimal {
        Some(fixed_zero_mask)
    } else {
        None
    };
    let mut best_assignment = RawLayerAssignment {
        ranks,
        flags: canon_flags,
    };

    let mut left = 2usize;
    let mut right = best_layers.saturating_sub(1);
    while left <= right {
        let mid = (left + right) / 2;
        if ranks_fit_unit_span(
            n,
            edges,
            &best_assignment.ranks,
            &best_assignment.flags,
            mid,
        ) {
            best_layers = mid;
            right = mid.saturating_sub(1);
            continue;
        }

        let trial = solve_fixed_layers(
            n,
            edges,
            mid,
            Some(target_count),
            Some(&best_assignment),
            probe_fixed_zero.as_deref(),
            scc_budgets.as_deref(),
            env,
            solver_cfg,
            trace,
        )?;
        solver_time += trial.runtime;

        if let (Some(assign), Some(count)) = (trial.assignment, trial.torus_count)
            && count <= target_count
        {
            if count < target_count {
                target_count = count;
                scc_budgets = None;
                probe_fixed_zero = None;
                proved_optimal = false;
            }
            let (compressed_l, compressed_ranks) = compress_layers_unit_span(&assign.ranks);
            best_layers = compressed_l.min(mid);
            best_assignment = RawLayerAssignment {
                ranks: compressed_ranks,
                flags: assign.flags,
            };
            right = best_layers.saturating_sub(1);
        } else {
            if trial.status != NormalizedStatus::Infeasible {
                proved_optimal = false;
            }
            left = mid + 1;
        }
    }

    Ok(LayerSearchResult {
        layer_count: best_layers,
        torus_count: target_count,
        runtime: started.elapsed().as_secs_f64(),
        solver_time,
        status: if proved_optimal {
            NormalizedStatus::Optimal
        } else {
            NormalizedStatus::Feasible
        },
        initial_assignment: best_assignment,
        fixed_zero_mask: probe_fixed_zero,
        scc_budgets,
    })
}
