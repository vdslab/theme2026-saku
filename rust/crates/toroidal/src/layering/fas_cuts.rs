//! Short-cycle inequalities and lazy directed-cycle cuts for minimum feedback arc sets.
//!
//! Mirrors `torus_layout.layering.lib.fas_cuts`.

use std::collections::{HashMap, HashSet, VecDeque};

use gurobi_rs::callback::{Callback, CbResult};
use gurobi_rs::prelude::*;
use layout_core::decompose_scc;

use crate::error::ToroidalError;
use crate::layering::certificate::{SolverTraceEntry, record_model_trace};
use crate::solver::{NormalizedStatus, SolverConfig, apply_common_params};

/// Find edge-disjoint antiparallel 2-cycle edge-index pairs.
#[must_use]
pub fn find_two_cycles(edges: &[(usize, usize)]) -> Vec<(usize, usize)> {
    let mut by_pair: HashMap<(usize, usize), usize> = HashMap::with_capacity(edges.len());
    for (idx, &(u, v)) in edges.iter().enumerate() {
        by_pair.entry((u, v)).or_insert(idx);
    }

    let mut remaining = vec![true; edges.len()];
    let mut cycles = Vec::new();
    for (idx, &(u, v)) in edges.iter().enumerate() {
        if u == v || !remaining[idx] {
            continue;
        }
        if let Some(&rev_idx) = by_pair.get(&(v, u))
            && remaining[rev_idx]
        {
            cycles.push((idx, rev_idx));
            remaining[idx] = false;
            remaining[rev_idx] = false;
        }
    }
    cycles
}

/// Find directed 3-cycles as triples of edge indices, up to `max_cycles`.
#[must_use]
pub fn find_three_cycles(edges: &[(usize, usize)], max_cycles: usize) -> Vec<[usize; 3]> {
    if max_cycles == 0 {
        return Vec::new();
    }

    let mut node_index: HashMap<usize, usize> = HashMap::new();
    let mut get_id = |node: usize| -> usize {
        if let Some(&id) = node_index.get(&node) {
            id
        } else {
            let id = node_index.len();
            node_index.insert(node, id);
            id
        }
    };

    let mut remapped = Vec::with_capacity(edges.len());
    for (eidx, &(u, v)) in edges.iter().enumerate() {
        remapped.push((get_id(u), get_id(v), eidx));
    }
    let n = node_index.len();
    let mut outgoing: Vec<Vec<(usize, usize)>> = vec![Vec::new(); n];
    let mut outgoing_seen: Vec<HashSet<usize>> = vec![HashSet::new(); n];
    let mut incoming: Vec<HashMap<usize, usize>> = vec![HashMap::new(); n];

    for (a, b, eidx) in remapped {
        if outgoing_seen[a].insert(b) {
            outgoing[a].push((b, eidx));
        }
        incoming[b].entry(a).or_insert(eidx);
    }

    let mut cycles = Vec::new();
    for a in 0..n {
        if incoming[a].is_empty() {
            continue;
        }
        for &(b, e_ab) in &outgoing[a] {
            if b <= a {
                continue;
            }
            for &(c, e_bc) in &outgoing[b] {
                if c != b
                    && c > a
                    && let Some(&e_ca) = incoming[a].get(&c)
                {
                    cycles.push([e_ab, e_bc, e_ca]);
                    if cycles.len() == max_cycles {
                        return cycles;
                    }
                }
            }
        }
    }
    cycles
}

/// Add 2-cycle and bounded 3-cycle constraints over binary edge variables `t_vars`.
///
/// # Errors
///
/// Returns [`ToroidalError::Solver`] if Gurobi rejects any constraint.
pub fn add_short_cycle_constraints(
    model: &mut Model,
    edges: &[(usize, usize)],
    t_vars: &[Var],
    base_rows: usize,
    bound_wrapped_cycles: bool,
) -> Result<(), ToroidalError> {
    let two_cycles = find_two_cycles(edges);
    for (k, &(i, j)) in two_cycles.iter().enumerate() {
        model.add_constr(&format!("cyc2_{k}"), c!(t_vars[i] + t_vars[j] == 1.0))?;
    }

    let remaining_rows = 1600isize - base_rows as isize - two_cycles.len() as isize;
    let max_cycles = remaining_rows.clamp(0, 400) as usize;
    let three_cycles = find_three_cycles(edges, max_cycles);
    let add_upper_bounds =
        bound_wrapped_cycles && (2 * three_cycles.len()) as isize <= remaining_rows;

    for (k, &[i, j, l]) in three_cycles.iter().enumerate() {
        model.add_constr(
            &format!("cyc3_lo_{k}"),
            c!(t_vars[i] + t_vars[j] + t_vars[l] >= 1.0),
        )?;
        if add_upper_bounds {
            model.add_constr(
                &format!("cyc3_hi_{k}"),
                c!(t_vars[i] + t_vars[j] + t_vars[l] <= 2.0),
            )?;
        }
    }
    Ok(())
}

fn shortest_return_path(start: usize, end: usize, adjacency: &[Vec<(usize, usize)>]) -> Vec<usize> {
    let n = adjacency.len();
    let mut parent: Vec<Option<(usize, usize)>> = vec![None; n];
    parent[start] = Some((start, usize::MAX));
    let mut queue = VecDeque::new();
    queue.push_back(start);

    while parent[end].is_none() {
        let Some(u) = queue.pop_front() else {
            break;
        };
        for &(v, eidx) in &adjacency[u] {
            if parent[v].is_none() {
                parent[v] = Some((u, eidx));
                queue.push_back(v);
            }
        }
    }

    let mut path = Vec::new();
    let mut cur = end;
    while cur != start {
        let (prev, eidx) = parent[cur].expect("path exists within SCC");
        path.push(eidx);
        cur = prev;
    }
    path.reverse();
    path
}

fn find_violated_cycles(
    node_count: usize,
    zero_edges: &[(usize, usize, usize)],
) -> Vec<Vec<usize>> {
    let plain_edges: Vec<(usize, usize)> = zero_edges.iter().map(|&(u, v, _)| (u, v)).collect();
    let decomp = decompose_scc(node_count, &plain_edges);

    let mut cycles: Vec<Vec<usize>> = Vec::new();
    let mut covered: HashSet<usize> = HashSet::new();
    let mut adj: Vec<Vec<(usize, usize)>> = vec![Vec::new(); node_count];

    for (comp_idx, intra) in decomp.intra_edges.iter().enumerate() {
        if intra.is_empty() {
            continue;
        }
        // Gather zero-edges with original edge IDs belonging to this SCC.
        let mut comp_zero: Vec<(usize, usize, usize)> = Vec::new();
        for &(u, v, orig_idx) in zero_edges {
            if decomp.component_of[u] == comp_idx && decomp.component_of[v] == comp_idx {
                comp_zero.push((u, v, orig_idx));
                adj[u].push((v, orig_idx));
            }
        }

        for &(u, v, orig_idx) in &comp_zero {
            if u == v && covered.insert(orig_idx) {
                cycles.push(vec![orig_idx]);
            }
        }
        for &(u, v, orig_idx) in &comp_zero {
            if !covered.contains(&orig_idx) {
                let mut cycle = Vec::new();
                cycle.push(orig_idx);
                cycle.extend(shortest_return_path(v, u, &adj));
                for &eid in &cycle {
                    covered.insert(eid);
                }
                cycles.push(cycle);
            }
        }

        for &(u, _, _) in &comp_zero {
            adj[u].clear();
        }
    }

    cycles
}

struct MinFasCallback<'a> {
    node_count: usize,
    local_edges: &'a [(usize, usize)],
    vars: &'a [Var],
}

impl Callback for MinFasCallback<'_> {
    fn callback(&mut self, w: Where) -> CbResult {
        if let Where::MIPSol(ctx) = w {
            let vals = ctx.get_solution(self.vars)?;
            let mut zero_edges = Vec::new();
            for (idx, (&(u, v), &val)) in self.local_edges.iter().zip(vals.iter()).enumerate() {
                if val < 0.5 {
                    zero_edges.push((u, v, idx));
                }
            }
            for cycle in find_violated_cycles(self.node_count, &zero_edges) {
                let mut expr = Expr::default();
                for eidx in cycle {
                    expr = expr + self.vars[eidx];
                }
                ctx.add_lazy(c!(expr >= 1.0))?;
            }
        }
        Ok(())
    }
}

/// Output of solving the binary-only minimum feedback arc set ILP for one SCC.
pub type MinFasResult = (Option<Vec<bool>>, Option<usize>, NormalizedStatus, f64);

/// Solve the minimum feedback arc set ILP for one SCC using binary variables and lazy cycle cuts.
///
/// Mirrors `torus_layout.layering.lib.fas_cuts.solve_min_fas_component_gurobi`.
///
/// # Errors
///
/// Returns [`ToroidalError::Solver`] on Gurobi API failures.
pub fn solve_min_fas_component(
    component_nodes: &[usize],
    comp_edges: &[(usize, usize)],
    env: &Env,
    solver_cfg: &SolverConfig,
    trace: &mut Vec<SolverTraceEntry>,
) -> Result<MinFasResult, ToroidalError> {
    if comp_edges.is_empty() {
        return Ok((Some(Vec::new()), Some(0), NormalizedStatus::Optimal, 0.0));
    }

    // Remap component vertices to dense 0..local_n for compact SCC/BFS callbacks.
    let mut global_to_local: HashMap<usize, usize> = HashMap::with_capacity(component_nodes.len());
    for (local, &global) in component_nodes.iter().enumerate() {
        global_to_local.insert(global, local);
    }
    let local_n = component_nodes.len();
    let local_edges: Vec<(usize, usize)> = comp_edges
        .iter()
        .map(|&(u, v)| (global_to_local[&u], global_to_local[&v]))
        .collect();

    let mut model = Model::with_env("Torus_MinFAS_LazyCut", env)?;
    apply_common_params(&mut model, solver_cfg)?;
    if let Some(focus) = solver_cfg.tuning.mip_focus_step1a {
        model.set_param(param::MIPFocus, focus)?;
    }
    model.set_param(param::LazyConstraints, 1)?;

    let t_vars: Vec<Var> = (0..local_edges.len())
        .map(|i| model.add_var(&format!("t_{i}"), VarType::Binary, 1.0, 0.0, 1.0, []))
        .collect::<Result<Vec<_>, _>>()?;

    let self_loops: Vec<usize> = local_edges
        .iter()
        .enumerate()
        .filter_map(|(i, &(u, v))| (u == v).then_some(i))
        .collect();
    add_short_cycle_constraints(&mut model, &local_edges, &t_vars, self_loops.len(), false)?;
    for (k, &idx) in self_loops.iter().enumerate() {
        model.add_constr(&format!("loop_{k}"), c!(t_vars[idx] == 1.0))?;
    }
    model.set_attr(attr::ModelSense, ModelSense::Minimize)?;
    model.update()?;

    let mut cb = MinFasCallback {
        node_count: local_n,
        local_edges: &local_edges,
        vars: &t_vars,
    };
    model.optimize_with_callback(&mut cb)?;

    let (_status, sol_count, normalized, runtime) =
        record_model_trace("Torus_MinFAS_LazyCut", &model, trace)?;
    if sol_count == 0 {
        return Ok((None, None, normalized, runtime));
    }

    let vals = model.get_obj_attr_batch(attr::X, t_vars)?;
    let flags: Vec<bool> = vals.into_iter().map(|v| v > 0.5).collect();
    let count = flags.iter().filter(|&&f| f).count();
    Ok((Some(flags), Some(count), normalized, runtime))
}
