//! Smoke tests verifying gurobi-rs 2.0 + Gurobi 14.0 features required by Toroidal.

use std::collections::VecDeque;
use std::path::Path;

use gurobi_rs::callback::{Callback, CbResult};
use gurobi_rs::prelude::*;
use toroidal::solver::{
    LicenseMode, NormalizedStatus, SolverConfig, SolverError, apply_common_params, create_env,
    normalize_gurobi_status,
};

fn solve_small_mip(config: &SolverConfig) -> Result<(), Box<dyn std::error::Error>> {
    let env = create_env(config)?;
    let mut model = Model::with_env("smoke_mip", &env)?;
    apply_common_params(&mut model, config)?;

    let x = add_binvar!(model, name: "x", obj: 2.0)?;
    let y = add_binvar!(model, name: "y", obj: 1.0)?;
    model.add_constr("cover", c!(x + y >= 1))?;
    model.set_attr(attr::ModelSense, ModelSense::Minimize)?;
    model.optimize()?;

    let status = model.status()?;
    let sol_count = model.get_attr(attr::SolCount)?;
    assert_eq!(
        normalize_gurobi_status(status, sol_count > 0),
        NormalizedStatus::Optimal
    );
    assert!((model.get_attr(attr::ObjVal)? - 1.0).abs() < 1e-9);
    assert!((model.get_obj_attr(attr::X, &x)? - 0.0).abs() < 1e-9);
    assert!((model.get_obj_attr(attr::X, &y)? - 1.0).abs() < 1e-9);
    Ok(())
}

#[test]
#[ignore = "requires a local gurobi.lic file"]
fn smoke_local_license_mip() -> Result<(), Box<dyn std::error::Error>> {
    let config = SolverConfig {
        license: LicenseMode::Local,
        ..SolverConfig::default()
    };
    solve_small_mip(&config)
}

fn has_local_license_file() -> bool {
    if std::env::var_os("GRB_LICENSE_FILE").is_some_and(|p| Path::new(&p).exists()) {
        return true;
    }
    if let Some(home) = std::env::var_os("HOME")
        && Path::new(&home).join("gurobi.lic").exists()
    {
        return true;
    }
    [
        "/Library/gurobi1400/macos_universal2/gurobi.lic",
        "/Library/gurobi1400/gurobi.lic",
        "/opt/gurobi/gurobi.lic",
    ]
    .iter()
    .any(|p| Path::new(p).exists())
}

#[test]
fn smoke_local_mode_does_not_fallback_to_wls() {
    let config = SolverConfig {
        license: LicenseMode::Local,
        ..SolverConfig::default()
    };
    match create_env(&config) {
        Ok(_) => assert!(
            has_local_license_file(),
            "Local mode succeeded unexpectedly without a local gurobi.lic"
        ),
        Err(SolverError::Gurobi(gurobi_rs::Error::FromAPI(_, 10009))) => {
            assert!(
                !has_local_license_file(),
                "Local mode failed with no-license despite gurobi.lic existing"
            );
        }
        Err(other) => panic!("unexpected error in Local mode: {other}"),
    }
}

#[test]
fn smoke_wls_license_mip() -> Result<(), Box<dyn std::error::Error>> {
    let config = SolverConfig {
        license: LicenseMode::Wls,
        ..SolverConfig::default()
    };
    solve_small_mip(&config)
}

fn find_directed_cycle(n: usize, edges: &[(usize, usize)]) -> Option<Vec<usize>> {
    let mut adj = vec![Vec::new(); n];
    for (idx, &(u, v)) in edges.iter().enumerate() {
        adj[u].push((v, idx));
    }

    // BFS from each edge's target back to its source finds a shortest cycle containing it.
    let mut parent = vec![None; n];
    let mut queue = VecDeque::new();
    for (start_idx, &(u, v)) in edges.iter().enumerate() {
        if u == v {
            return Some(vec![start_idx]);
        }
        parent.fill(None);
        parent[v] = Some((v, start_idx));
        queue.clear();
        queue.push_back(v);
        let mut found = false;
        while let Some(cur) = queue.pop_front() {
            for &(nxt, eidx) in &adj[cur] {
                if parent[nxt].is_none() {
                    parent[nxt] = Some((cur, eidx));
                    if nxt == u {
                        found = true;
                        break;
                    }
                    queue.push_back(nxt);
                }
            }
            if found {
                break;
            }
        }
        if found {
            let mut cycle = vec![start_idx];
            let mut cur = u;
            while cur != v {
                let (prev, eidx) = parent[cur].unwrap();
                cycle.push(eidx);
                cur = prev;
            }
            return Some(cycle);
        }
    }
    None
}

struct CycleCutCallback<'a> {
    edges: &'a [(usize, usize)],
    vars: &'a [Var],
    n: usize,
    cuts_added: usize,
}

impl Callback for CycleCutCallback<'_> {
    fn callback(&mut self, w: Where) -> CbResult {
        if let Where::MIPSol(ctx) = w {
            let vals = ctx.get_solution(self.vars)?;
            let mut active_edges = Vec::new();
            let mut active_to_orig = Vec::new();
            for (idx, (&edge, &val)) in self.edges.iter().zip(vals.iter()).enumerate() {
                if val < 0.5 {
                    active_edges.push(edge);
                    active_to_orig.push(idx);
                }
            }
            if let Some(cycle_local) = find_directed_cycle(self.n, &active_edges) {
                let mut expr = Expr::default();
                for local_idx in cycle_local {
                    expr = expr + self.vars[active_to_orig[local_idx]];
                }
                ctx.add_lazy(c!(expr >= 1))?;
                self.cuts_added += 1;
            }
        }
        Ok(())
    }
}

#[test]
fn smoke_lazy_cycle_cuts() -> Result<(), Box<dyn std::error::Error>> {
    let config = SolverConfig {
        license: LicenseMode::Wls,
        ..SolverConfig::default()
    };
    let env = create_env(&config)?;
    let mut model = Model::with_env("smoke_lazy_fas", &env)?;
    apply_common_params(&mut model, &config)?;
    model.set_param(param::LazyConstraints, 1)?;

    // Two 3-cycles sharing vertex 0 (0->1->2->0, 0->3->4->0) plus a 2-cycle (1<->3).
    // Minimum FAS size is 3 (e.g., {(2,0), (4,0), (1,3)} or {(0,1), (0,3), (3,1)} -> wait:
    // removing (2,0), (4,0), (3,1) breaks all three cycles; removing any 2 edges leaves a cycle:
    // 0->1->2->0 and 0->3->4->0 are edge-disjoint (need >= 2), and 1<->3 is edge-disjoint from both (need >= 1), so optimum is exactly 3.
    let n = 5;
    let edges = vec![
        (0, 1),
        (1, 2),
        (2, 0),
        (0, 3),
        (3, 4),
        (4, 0),
        (1, 3),
        (3, 1),
    ];
    let vars: Vec<Var> = edges
        .iter()
        .enumerate()
        .map(|(i, _)| add_binvar!(model, name: &format!("t_{i}"), obj: 1.0))
        .collect::<Result<Vec<_>, _>>()?;
    model.set_attr(attr::ModelSense, ModelSense::Minimize)?;

    let mut cb = CycleCutCallback {
        edges: &edges,
        vars: &vars,
        n,
        cuts_added: 0,
    };
    model.optimize_with_callback(&mut cb)?;

    assert_eq!(model.status()?, Status::Optimal);
    assert!(cb.cuts_added > 0, "expected at least one lazy cycle cut");
    let obj = model.get_attr(attr::ObjVal)?;
    assert!((obj - 3.0).abs() < 1e-9, "expected min FAS = 3, got {obj}");

    let vals = model.get_obj_attr_batch(attr::X, vars)?;
    let remaining: Vec<(usize, usize)> = edges
        .iter()
        .zip(vals.iter())
        .filter_map(|(&e, &v)| (v < 0.5).then_some(e))
        .collect();
    assert!(
        find_directed_cycle(n, &remaining).is_none(),
        "remaining graph must be acyclic"
    );
    Ok(())
}

#[test]
fn smoke_mip_start_and_early_stop() -> Result<(), Box<dyn std::error::Error>> {
    let config = SolverConfig {
        license: LicenseMode::Wls,
        ..SolverConfig::default()
    };
    let env = create_env(&config)?;
    let mut model = Model::with_env("smoke_start_stop", &env)?;
    apply_common_params(&mut model, &config)?;
    model.set_param(param::BestBdStop, 1.01)?;
    model.set_param(param::BestObjStop, 1.01)?;

    // 3-cycle on L = 3 layers: optimum wraps = 1.
    let n = 3usize;
    let layer_count = 3.0_f64;
    let edges = [(0usize, 1usize), (1, 2), (2, 0)];
    #[allow(clippy::unnecessary_cast)]
    let y: Vec<Var> = (0..n)
        .map(|v| add_intvar!(model, name: &format!("y_{v}"), bounds: 0.0..(layer_count - 1.0)))
        .collect::<Result<Vec<_>, _>>()?;
    let t: Vec<Var> = edges
        .iter()
        .enumerate()
        .map(|(i, _)| add_binvar!(model, name: &format!("t_{i}"), obj: 1.0))
        .collect::<Result<Vec<_>, _>>()?;

    for (i, &(u, v)) in edges.iter().enumerate() {
        model.add_constr(
            &format!("fwd_{i}"),
            c!(y[v] - y[u] + layer_count * t[i] >= 1.0),
        )?;
        model.add_constr(
            &format!("rev_{i}"),
            c!(y[u] - y[v] >= 1.0 - layer_count * (1.0 - t[i])),
        )?;
    }
    model.set_attr(attr::ModelSense, ModelSense::Minimize)?;
    model.update()?;

    // Supply a valid MIP start: y = [0, 1, 2], t = [0, 0, 1].
    for (v, start) in y.iter().zip([0.0, 1.0, 2.0]) {
        model.set_obj_attr(attr::Start, v, start)?;
    }
    for (tv, start) in t.iter().zip([0.0, 0.0, 1.0]) {
        model.set_obj_attr(attr::Start, tv, start)?;
    }

    model.optimize()?;
    let status = model.status()?;
    let sol_count = model.get_attr(attr::SolCount)?;
    let obj_bound = model.get_attr(attr::ObjBound)?;
    let runtime = model.get_attr(attr::Runtime)?;
    assert!(sol_count >= 1);
    assert!(runtime >= 0.0);
    assert!(obj_bound.is_finite());
    assert!(matches!(status, Status::Optimal | Status::UserObjLimit));
    assert!(model.get_attr(attr::ObjVal)? <= 1.0 + 1e-6);
    Ok(())
}

#[test]
fn smoke_simplex_lp_warmstart() -> Result<(), Box<dyn std::error::Error>> {
    let config = SolverConfig {
        license: LicenseMode::Wls,
        ..SolverConfig::default()
    };
    let env = create_env(&config)?;
    let mut model = Model::with_env("smoke_simplex_lp", &env)?;
    apply_common_params(&mut model, &config)?;
    model.set_param(param::Method, 1)?; // Dual simplex

    // Fixed-t difference constraints for a 4-node DAG: 0->1, 0->2, 1->3, 2->3, 0->3.
    let n = 4usize;
    let edges = vec![(0usize, 1usize), (0, 2), (1, 3), (2, 3), (0, 3)];
    let mut coeff = vec![0.0_f64; n];
    for &(u, v) in &edges {
        coeff[u] -= 1.0;
        coeff[v] += 1.0;
    }
    #[allow(clippy::unnecessary_cast)]
    let y: Vec<Var> = (0..n)
        .map(|v| add_ctsvar!(model, name: &format!("y_{v}"), bounds: 0.0..3.0, obj: coeff[v]))
        .collect::<Result<Vec<_>, _>>()?;
    for (i, &(u, v)) in edges.iter().enumerate() {
        model.add_constr(&format!("diff_{i}"), c!(y[v] - y[u] >= 1.0))?;
    }
    model.set_attr(attr::ModelSense, ModelSense::Minimize)?;
    model.optimize()?;

    assert_eq!(model.status()?, Status::Optimal);
    let vals = model.get_obj_attr_batch(attr::X, y)?;
    for v in &vals {
        assert!(
            (*v - v.round()).abs() < 1e-9,
            "simplex vertex must be integral, got {v}"
        );
    }
    // Optimal span sum is (1-0) + (1-0) + (2-1) + (2-1) + (2-0) = 6.
    assert!((model.get_attr(attr::ObjVal)? - 6.0).abs() < 1e-9);
    Ok(())
}

#[test]
fn smoke_solver_tuning_solves_cyclic_graph_optimally() -> Result<(), Box<dyn std::error::Error>> {
    use layout_core::SimpleDigraph;
    use toroidal::layering::assign_layers_with_env;
    use toroidal::solver::SolverTuning;

    let default_cfg = SolverConfig::default();
    assert_eq!(default_cfg.threads, 0);
    assert_eq!(default_cfg.tuning, SolverTuning::recommended());

    let tuning = SolverTuning {
        branch_priority_t: Some(10),
        var_hint_from_warmstart: true,
        mip_focus_step1a: Some(2),
        mip_focus_step1b: Some(1),
        mip_focus_step2: Some(2),
        no_rel_heur_time_step2: Some(0.0),
        cuts: None,
        zero_half_cuts: Some(2),
        implied_cuts: Some(2),
        presolve: Some(2),
        var_branch: None,
        symmetry: Some(2),
        mip_gap_abs: Some(0.5),
    };
    let config = SolverConfig {
        license: LicenseMode::Wls,
        time_limit: Some(10.0),
        tuning,
        ..SolverConfig::default()
    };
    let env = create_env(&config)?;
    // Directed 4-cycle with one chord: min wrap count T* = 1.
    let graph = SimpleDigraph::from_indexed(4, vec![(0, 1), (1, 2), (2, 3), (3, 0), (0, 2)])?;
    let res = assign_layers_with_env(&graph, &env, &config)?;
    assert_eq!(res.search.torus_count, 1);
    assert_eq!(res.search.status, NormalizedStatus::Optimal);
    assert_eq!(res.balance.status, NormalizedStatus::Optimal);
    Ok(())
}
