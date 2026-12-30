//! CLI helper that runs the full Gurobi-backed toroidal pipeline and prints JSON stdout.

use std::io::{self, Read};
use std::path::PathBuf;

use layout_core::{RawGraphJson, SimpleDigraph};
use serde::{Deserialize, Serialize};
use toroidal::coordinates::{CoordinateMethod, MIN_NODE_GAP, assign_coordinates_with_env};
use toroidal::crossing::JointSeamStats;
use toroidal::drawing::{ToroidalDrawOptions, save_toroidal_drawing};
use toroidal::layering::LayeringCertificate;
use toroidal::pipeline::{ToroidalConfig, ToroidalTimings, run_pipeline};
use toroidal::solver::{LicenseMode, NormalizedStatus, SolverConfig, create_env};

#[derive(Deserialize)]
struct RenderPaths {
    plain: Option<PathBuf>,
    tiled: Option<PathBuf>,
}

#[derive(Deserialize)]
struct InputPayload {
    graph: RawGraphJson,
    #[serde(default = "default_time_limit")]
    time_limit: f64,
    #[serde(default)]
    local_license: bool,
    #[serde(default)]
    test_lp_coords: bool,
    render: Option<RenderPaths>,
}

fn default_time_limit() -> f64 {
    10.0
}

#[derive(Serialize)]
struct LpSummary {
    period: f64,
    positions: Vec<(f64, f64)>,
    objective: f64,
}

#[derive(Serialize)]
struct OutputPayload {
    torus_count: usize,
    layer_count: usize,
    total_span: usize,
    search_status: NormalizedStatus,
    balance_status: NormalizedStatus,
    certificate: LayeringCertificate,
    ranks: Vec<usize>,
    torus_flags: Vec<bool>,
    sub_node_count: usize,
    sub_edges: Vec<(usize, usize)>,
    sub_layers: Vec<Vec<usize>>,
    sub_torus_flags: Vec<bool>,
    crossing_order: Vec<Vec<usize>>,
    crossing_winding: Vec<i32>,
    crossings: usize,
    seam_stats: Option<JointSeamStats>,
    coord_period: f64,
    coord_positions: Vec<(f64, f64)>,
    l1_lp: Option<LpSummary>,
    bend_lp: Option<LpSummary>,
    timings: ToroidalTimings,
}

fn lp_objective(
    sub: &toroidal::subdivision::SubdividedGraph,
    winding: &[i32],
    positions: &[(f64, f64)],
    period: f64,
    bend_weight: f64,
) -> f64 {
    let mut incoming: Vec<Vec<usize>> = vec![Vec::new(); sub.node_count];
    let mut outgoing: Vec<Vec<usize>> = vec![Vec::new(); sub.node_count];
    let mut disp: Vec<f64> = Vec::with_capacity(sub.edges.len());
    let mut total = 0.0;

    for (eid, &(u, v)) in sub.edges.iter().enumerate() {
        incoming[v].push(eid);
        outgoing[u].push(eid);
        let d = positions[v].1 - positions[u].1 + f64::from(winding[eid]) * period;
        disp.push(d);
        total += d.abs();
    }

    if bend_weight > 0.0 {
        for node in sub.original_node_count..sub.node_count {
            if incoming[node].len() == 1 && outgoing[node].len() == 1 {
                let i = incoming[node][0];
                let j = outgoing[node][0];
                total += bend_weight * (disp[j] - disp[i]).abs();
            }
        }
    }
    total
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let mut input = String::new();
    io::stdin().read_to_string(&mut input)?;
    let payload: InputPayload = serde_json::from_str(&input)?;

    let graph = SimpleDigraph::from_raw(&payload.graph)?;
    let solver = SolverConfig {
        license: if payload.local_license {
            LicenseMode::Local
        } else {
            LicenseMode::Wls
        },
        time_limit: Some(payload.time_limit),
        ..SolverConfig::default()
    };
    let config = ToroidalConfig {
        solver,
        ..ToroidalConfig::default()
    };

    let res = run_pipeline(&graph, &config)?;

    if let Some(ref paths) = payload.render {
        if let Some(ref p) = paths.plain {
            save_toroidal_drawing(
                &res.subdivided,
                &res.crossing,
                &res.coordinates,
                &ToroidalDrawOptions::default(),
                p,
            )?;
        }
        if let Some(ref p) = paths.tiled {
            save_toroidal_drawing(
                &res.subdivided,
                &res.crossing,
                &res.coordinates,
                &ToroidalDrawOptions {
                    tile_surroundings: true,
                    show_layer_labels: false,
                    ..ToroidalDrawOptions::default()
                },
                p,
            )?;
        }
    }

    let (l1_lp, bend_lp) = if payload.test_lp_coords {
        let env = create_env(&solver)?;
        let l1 = assign_coordinates_with_env(
            &res.subdivided,
            &res.crossing,
            CoordinateMethod::L1Lp,
            MIN_NODE_GAP,
            Some(&env),
            &solver,
        )?;
        let l1_obj = lp_objective(
            &res.subdivided,
            &res.crossing.winding,
            &l1.positions,
            l1.period,
            0.0,
        );
        let bend = assign_coordinates_with_env(
            &res.subdivided,
            &res.crossing,
            CoordinateMethod::BendLp { bend_weight: 1.0 },
            MIN_NODE_GAP,
            Some(&env),
            &solver,
        )?;
        let bend_obj = lp_objective(
            &res.subdivided,
            &res.crossing.winding,
            &bend.positions,
            bend.period,
            1.0,
        );
        (
            Some(LpSummary {
                period: l1.period,
                positions: l1.positions,
                objective: l1_obj,
            }),
            Some(LpSummary {
                period: bend.period,
                positions: bend.positions,
                objective: bend_obj,
            }),
        )
    } else {
        (None, None)
    };

    let out = OutputPayload {
        torus_count: res.layering.search.torus_count,
        layer_count: res.layering.search.layer_count,
        total_span: res.layering.balance.total_span,
        search_status: res.layering.search.status,
        balance_status: res.layering.balance.status,
        certificate: res.layering.certificate,
        ranks: res.layering.balance.ranks,
        torus_flags: res.layering.balance.assignment.torus_flags,
        sub_node_count: res.subdivided.node_count,
        sub_edges: res.subdivided.edges,
        sub_layers: res.subdivided.layers,
        sub_torus_flags: res.subdivided.torus_flags,
        crossing_order: res.crossing.order,
        crossing_winding: res.crossing.winding,
        crossings: res.crossing.crossings,
        seam_stats: res.crossing.seam_stats,
        coord_period: res.coordinates.period,
        coord_positions: res.coordinates.positions,
        l1_lp,
        bend_lp,
        timings: res.timings,
    };

    println!("{}", serde_json::to_string(&out)?);
    Ok(())
}
