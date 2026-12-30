//! Persistent JSONL batch experiment runner sharing one Gurobi `Env` across requests.

use std::collections::{HashMap, HashSet};
use std::io::{self, BufRead, Write};
use std::path::PathBuf;
use std::time::Instant;

use cylindrical::{
    CylindricalConfig, CylindricalDrawOptions, draw_cylindrical_to_path, render_cylindrical_svg,
    run_pipeline as run_cylindrical,
};
use layout_core::{RawGraphJson, SimpleDigraph, assign_layers_network_simplex, remove_cycles};
use layout_render::write_svg_output;
use radial::{
    RadialConfig, RadialDrawOptions, draw_radial_to_path, render_radial_svg,
    run_pipeline as run_radial,
};
use serde::Deserialize;
use serde_json::{Value, json};
use toroidal::coordinates::{
    CoordinateMethod, MIN_NODE_GAP, assign_coordinates, assign_coordinates_with_env,
};
use toroidal::crossing::{
    CrossingConfig, CrossingResult, SeamMethod, count_all_crossings, initial_order,
    optimize_joint_seam_with_options, process_sequential_boundaries, reduce_crossings, seam_score,
    sift_blocks_paper_54,
};
use toroidal::drawing::{ToroidalDrawOptions, render_toroidal_svg, save_toroidal_drawing};
use toroidal::error::ToroidalError;
use toroidal::layering::{assign_layers_with_env, solve_fixed_layers};
use toroidal::solver::{Env, LicenseMode, SolverConfig, SolverTuning, create_env};
use toroidal::subdivision::insert_dummy_nodes;

#[derive(Deserialize)]
#[serde(tag = "op", rename_all = "snake_case")]
enum Request {
    ToroidalPair {
        graph: RawGraphJson,
        #[serde(default)]
        time_limit: Option<f64>,
        #[serde(default)]
        run_no_ywrap: bool,
        #[serde(default = "default_rounds")]
        rounds: usize,
        #[serde(default)]
        threads: Option<i32>,
        #[serde(default)]
        tuning: Option<SolverTuning>,
    },
    ToroidalFixedLayers {
        graph: RawGraphJson,
        layer_count: usize,
        #[serde(default)]
        time_limit: Option<f64>,
    },
    ToroidalStageAblation {
        graph: RawGraphJson,
        #[serde(default)]
        time_limit: Option<f64>,
        #[serde(default = "default_rounds")]
        rounds: usize,
    },
    Cylindrical {
        graph: RawGraphJson,
        #[serde(default = "default_rounds")]
        rounds: usize,
    },
    Radial {
        graph: RawGraphJson,
        #[serde(default = "default_rounds")]
        rounds: usize,
    },
    NetworkSimplex {
        graph: RawGraphJson,
    },
    Render {
        method: String,
        graph: RawGraphJson,
        #[serde(default)]
        output_path: Option<PathBuf>,
        #[serde(default)]
        tile: bool,
        #[serde(default)]
        dummies: bool,
        #[serde(default = "default_true")]
        show_layer_labels: bool,
        #[serde(default = "default_true")]
        show_node_labels: bool,
        #[serde(default)]
        tile_pad_fraction: Option<f64>,
        #[serde(default)]
        target_box_pt: Option<(f64, f64)>,
        #[serde(default)]
        aspect_ratio: Option<f64>,
        #[serde(default)]
        tile_pad_x_fraction: Option<f64>,
        #[serde(default)]
        tile_pad_y_fraction: Option<f64>,
        #[serde(default)]
        node_radius_pt: Option<f64>,
        #[serde(default)]
        edge_width_pt: Option<f64>,
        #[serde(default)]
        arrow_scale_pt: Option<f64>,
        #[serde(default = "default_true")]
        show_seam_frame: bool,
        #[serde(default)]
        solid_guides: bool,
        #[serde(default = "default_dpi")]
        dpi: f32,
        #[serde(default)]
        time_limit: Option<f64>,
        #[serde(default = "default_rounds")]
        rounds: usize,
    },
    SvgToPdf {
        svg: String,
        output_path: PathBuf,
    },
}

fn default_rounds() -> usize {
    5
}

fn default_true() -> bool {
    true
}

fn default_dpi() -> f32 {
    300.0
}

fn solver_cfg(time_limit: Option<f64>) -> SolverConfig {
    SolverConfig {
        license: LicenseMode::Wls,
        verbose: false,
        time_limit,
        threads: 0,
        seed: 0,
        mip_gap: 0.0,
        tuning: SolverTuning::recommended(),
    }
}

fn ensure_env<'a>(
    slot: &'a mut Option<Env>,
    cfg: &SolverConfig,
) -> Result<&'a Env, Box<dyn std::error::Error>> {
    if slot.is_none() {
        *slot = Some(create_env(cfg)?);
    }
    Ok(slot.as_ref().expect("env initialized"))
}

fn wrap_crossing(
    sub: &toroidal::subdivision::SubdividedGraph,
    order: Vec<Vec<usize>>,
    winding: Vec<i32>,
    sifting_sec: f64,
    seam_dp_sec: f64,
) -> CrossingResult {
    let crossings = count_all_crossings(sub, &order, &winding);
    CrossingResult {
        order,
        winding,
        crossings,
        sifting_stats: toroidal::crossing::Paper54Stats::default(),
        seam_stats: None,
        sifting_sec,
        seam_dp_sec,
    }
}

fn handle_toroidal_pair(
    raw: &RawGraphJson,
    time_limit: Option<f64>,
    run_no_ywrap: bool,
    rounds: usize,
    threads: Option<i32>,
    tuning: Option<SolverTuning>,
    env_slot: &mut Option<Env>,
) -> Result<Value, Box<dyn std::error::Error>> {
    let graph = SimpleDigraph::from_raw(raw)?;
    let mut cfg = solver_cfg(time_limit);
    if let Some(th) = threads {
        cfg.threads = th;
    }
    if let Some(tu) = tuning {
        cfg.tuning = tu;
    }
    let env = ensure_env(env_slot, &cfg)?;

    let t_total = Instant::now();
    let layering = assign_layers_with_env(&graph, env, &cfg)?;
    let t_sub = Instant::now();
    let sub = insert_dummy_nodes(&graph, &layering.balance.assignment)?;
    let sub_sec = t_sub.elapsed().as_secs_f64();

    let cross_cfg = CrossingConfig {
        rounds,
        allow_y_wrap: true,
        seam_method: SeamMethod::Joint,
        ..CrossingConfig::default()
    };
    let crossing = reduce_crossings(&sub, cross_cfg)?;

    let t_coord = Instant::now();
    let coords = assign_coordinates_with_env(
        &sub,
        &crossing,
        CoordinateMethod::PeriodicBk,
        MIN_NODE_GAP,
        Some(env),
        &cfg,
    )?;
    let coord_sec = t_coord.elapsed().as_secs_f64();
    let total_sec = t_total.elapsed().as_secs_f64();

    let (inner_seam, total_seam) = seam_score(&sub, &crossing.winding);

    let no_ywrap = if run_no_ywrap {
        let t_nw = Instant::now();
        let nw_cfg = CrossingConfig {
            rounds,
            allow_y_wrap: false,
            seam_method: SeamMethod::None,
            ..CrossingConfig::default()
        };
        let nw_cross = reduce_crossings(&sub, nw_cfg)?;
        let t_nwc = Instant::now();
        let (nw_coords, coord_method_used) =
            match assign_coordinates(&sub, &nw_cross, CoordinateMethod::PeriodicBk, MIN_NODE_GAP) {
                Ok(c) => (c, "brandes_koepf_blocks_unsplit"),
                Err(ToroidalError::UnsplitBlockOrderCycle) => (
                    assign_coordinates(
                        &sub,
                        &nw_cross,
                        CoordinateMethod::StandardBk,
                        MIN_NODE_GAP,
                    )?,
                    "brandes_koepf",
                ),
                Err(e) => return Err(e.into()),
            };
        let nw_coord_sec = t_nwc.elapsed().as_secs_f64();
        let nw_total_sec = t_nw.elapsed().as_secs_f64();
        json!({
            "order": nw_cross.order,
            "winding": nw_cross.winding,
            "crossings": nw_cross.crossings,
            "positions": nw_coords.positions,
            "period": nw_coords.period,
            "coord_method_used": coord_method_used,
            "timings_sec": {
                "sifting": nw_cross.sifting_sec,
                "coordinates": nw_coord_sec,
                "total": nw_total_sec,
                "total_with_layering": layering.search.runtime + layering.balance.runtime + sub_sec + nw_total_sec,
            }
        })
    } else {
        Value::Null
    };

    Ok(json!({
        "ok": true,
        "layer_count": layering.search.layer_count,
        "torus_count": layering.search.torus_count,
        "total_span": layering.balance.total_span,
        "ranks": layering.balance.ranks,
        "torus_flags": layering.balance.assignment.torus_flags,
        "search_status": layering.search.status,
        "balance_status": layering.balance.status,
        "certificate": layering.certificate,
        "subdivided": {
            "original_node_count": sub.original_node_count,
            "node_count": sub.node_count,
            "edges": sub.edges,
            "layers": sub.layers,
            "torus_flags": sub.torus_flags,
            "segment_counts": sub.segment_counts,
        },
        "crossing": {
            "order": crossing.order,
            "winding": crossing.winding,
            "crossings": crossing.crossings,
            "internal_seam": inner_seam,
            "seam_segments": total_seam,
            "seam_stats": crossing.seam_stats,
        },
        "coordinates": {
            "positions": coords.positions,
            "period": coords.period,
        },
        "timings_sec": {
            "search": layering.search.runtime,
            "balance": layering.balance.runtime,
            "search_solver": layering.search.solver_time,
            "balance_solver": layering.balance.solver_time,
            "subdivision": sub_sec,
            "sifting": crossing.sifting_sec,
            "seam_dp": crossing.seam_dp_sec,
            "coordinates": coord_sec,
            "total": total_sec,
        },
        "no_ywrap": no_ywrap,
    }))
}

fn handle_toroidal_fixed_layers(
    raw: &RawGraphJson,
    layer_count: usize,
    time_limit: Option<f64>,
    env_slot: &mut Option<Env>,
) -> Result<Value, Box<dyn std::error::Error>> {
    let graph = SimpleDigraph::from_raw(raw)?;
    let cfg = solver_cfg(time_limit);
    let env = ensure_env(env_slot, &cfg)?;
    let mut trace = Vec::new();
    let solved = solve_fixed_layers(
        graph.node_count(),
        graph.edges(),
        layer_count,
        None,
        None,
        None,
        None,
        env,
        &cfg,
        &mut trace,
    )?;
    let (ranks, flags) = match solved.assignment {
        Some(a) => (Some(a.ranks), Some(a.flags)),
        None => (None, None),
    };
    Ok(json!({
        "ok": true,
        "torus_count": solved.torus_count,
        "status": solved.status,
        "runtime_sec": solved.runtime,
        "ranks": ranks,
        "flags": flags,
    }))
}

fn handle_stage_ablation(
    raw: &RawGraphJson,
    time_limit: Option<f64>,
    rounds: usize,
    env_slot: &mut Option<Env>,
) -> Result<Value, Box<dyn std::error::Error>> {
    let graph = SimpleDigraph::from_raw(raw)?;
    let cfg = solver_cfg(time_limit);
    let env = ensure_env(env_slot, &cfg)?;

    let layering = assign_layers_with_env(&graph, env, &cfg)?;
    let sub = insert_dummy_nodes(&graph, &layering.balance.assignment)?;

    // Initial (0 rounds) and sifted (5 rounds, no seam optimization)
    let init = initial_order(&sub);
    let zero_w = vec![0i32; sub.edges.len()];
    let init_cross = count_all_crossings(&sub, &init, &zero_w);
    let (init_inner, init_total) = seam_score(&sub, &zero_w);

    let t_sift = Instant::now();
    let (sift_ord, sift_w, _sift_stats) = sift_blocks_paper_54(&sub, &init, rounds, true)?;
    let sift_ms = t_sift.elapsed().as_secs_f64() * 1000.0;
    let sift_cross = count_all_crossings(&sub, &sift_ord, &sift_w);
    let (sift_inner, sift_total) = seam_score(&sub, &sift_w);

    // Sequential cut
    let t_seq = Instant::now();
    let (seq_ord, seq_w) = process_sequential_boundaries(&sub, &sift_ord, &sift_w)?;
    let seq_ms = t_seq.elapsed().as_secs_f64() * 1000.0;
    let seq_cross = count_all_crossings(&sub, &seq_ord, &seq_w);
    let (seq_inner, seq_total) = seam_score(&sub, &seq_w);

    // Relaxed DP (no acyclic constraint)
    let t_rel = Instant::now();
    let (rel_opt, rel_stats) =
        optimize_joint_seam_with_options(&sub, &sift_ord, &sift_w, false, 50_000)?;
    let rel_ms = t_rel.elapsed().as_secs_f64() * 1000.0;
    let (rel_ord, rel_w) = rel_opt.ok_or(ToroidalError::JointSeamInfeasible)?;

    // A*-free uniform cut (max_expansions = 0)
    let t_uni = Instant::now();
    let (uni_opt, uni_stats) = optimize_joint_seam_with_options(&sub, &sift_ord, &sift_w, true, 0)?;
    let uni_ms = t_uni.elapsed().as_secs_f64() * 1000.0;
    let (uni_ord, uni_w) = uni_opt.ok_or(ToroidalError::JointSeamInfeasible)?;
    let (uni_inner, uni_total) = seam_score(&sub, &uni_w);

    // Full joint A* (max_expansions = 50_000)
    let t_jnt = Instant::now();
    let (jnt_opt, jnt_stats) =
        optimize_joint_seam_with_options(&sub, &sift_ord, &sift_w, true, 50_000)?;
    let jnt_ms = t_jnt.elapsed().as_secs_f64() * 1000.0;
    let (jnt_ord, jnt_w) = jnt_opt.ok_or(ToroidalError::JointSeamInfeasible)?;
    let jnt_cross = count_all_crossings(&sub, &jnt_ord, &jnt_w);
    let (jnt_inner, jnt_total) = seam_score(&sub, &jnt_w);

    let jnt_res = wrap_crossing(
        &sub,
        jnt_ord.clone(),
        jnt_w.clone(),
        sift_ms / 1000.0,
        jnt_ms / 1000.0,
    );

    // Coordinate methods on the joint embedding
    let coord_specs: [(&str, CoordinateMethod); 6] = [
        ("uniform", CoordinateMethod::EqualSpacing),
        ("brandes_koepf", CoordinateMethod::StandardBk),
        ("brandes_koepf_blocks_unsplit", CoordinateMethod::PeriodicBk),
        ("periodic_bk_midpoint", CoordinateMethod::PeriodicBkMidpoint),
        ("torus_lp", CoordinateMethod::L1Lp),
        (
            "torus_lp_bend",
            CoordinateMethod::BendLp { bend_weight: 1.0 },
        ),
    ];
    let mut coords_out = serde_json::Map::new();
    for (name, method) in coord_specs {
        let t0 = Instant::now();
        let c = assign_coordinates_with_env(&sub, &jnt_res, method, MIN_NODE_GAP, Some(env), &cfg)?;
        let ms = t0.elapsed().as_secs_f64() * 1000.0;
        coords_out.insert(
            name.to_string(),
            json!({
                "period": c.period,
                "positions": c.positions,
                "coord_ms": ms,
            }),
        );
    }

    Ok(json!({
        "ok": true,
        "layer_count": layering.search.layer_count,
        "torus_count": layering.search.torus_count,
        "total_span": layering.balance.total_span,
        "subdivided": {
            "original_node_count": sub.original_node_count,
            "node_count": sub.node_count,
            "edges": sub.edges,
            "layers": sub.layers,
            "torus_flags": sub.torus_flags,
            "segment_counts": sub.segment_counts,
        },
        "initial": {
            "order": init,
            "crossings": init_cross,
            "internal_seam": init_inner,
            "seam_segments": init_total,
        },
        "sifted": {
            "order": sift_ord,
            "winding": sift_w,
            "crossings": sift_cross,
            "internal_seam": sift_inner,
            "seam_segments": sift_total,
            "ms": sift_ms,
        },
        "sequential": {
            "order": seq_ord,
            "winding": seq_w,
            "crossings": seq_cross,
            "internal_seam": seq_inner,
            "seam_segments": seq_total,
            "ms": seq_ms,
        },
        "relaxed": {
            "order": rel_ord,
            "winding": rel_w,
            "stats": rel_stats,
            "ms": rel_ms,
        },
        "uniform_cut": {
            "order": uni_ord,
            "winding": uni_w,
            "internal_seam": uni_inner,
            "seam_segments": uni_total,
            "stats": uni_stats,
            "ms": uni_ms,
        },
        "joint": {
            "order": jnt_ord,
            "winding": jnt_w,
            "crossings": jnt_cross,
            "internal_seam": jnt_inner,
            "seam_segments": jnt_total,
            "stats": jnt_stats,
            "ms": jnt_ms,
        },
        "coordinates": coords_out,
    }))
}

fn handle_cylindrical(
    raw: &RawGraphJson,
    rounds: usize,
) -> Result<Value, Box<dyn std::error::Error>> {
    let graph = SimpleDigraph::from_raw(raw)?;
    let cfg = CylindricalConfig {
        rounds,
        ..CylindricalConfig::default()
    };
    let t_total = Instant::now();
    let res = run_cylindrical(&graph, &cfg)?;
    let total_sec = t_total.elapsed().as_secs_f64();
    Ok(json!({
        "ok": true,
        "node_to_layer": res.leveling.node_to_layer,
        "layer_count": res.leveling.layer_count,
        "total_span": res.leveling.total_span,
        "original_count": res.subdivided.original_count,
        "total_nodes": res.subdivided.total_nodes,
        "layers": res.subdivided.layers,
        "segments": res.subdivided.segments,
        "edge_paths": res.subdivided.edge_paths,
        "wrap_edge_flags": res.subdivided.wrap_edge_flags,
        "order": res.ordering.order,
        "crossings": res.ordering.crossings,
        "positions": res.coordinates.positions,
        "timings_sec": {
            "leveling": res.leveling_time,
            "subdivision": res.subdivision_time,
            "crossing": res.crossing_time,
            "coordinates": res.coordinate_time,
            "total": total_sec,
        },
    }))
}

fn handle_radial(raw: &RawGraphJson, rounds: usize) -> Result<Value, Box<dyn std::error::Error>> {
    let graph = SimpleDigraph::from_raw(raw)?;
    let cfg = RadialConfig {
        rounds,
        ..RadialConfig::default()
    };
    let t_total = Instant::now();
    let res = run_radial(&graph, &cfg)?;
    let total_sec = t_total.elapsed().as_secs_f64();
    let winding: Vec<isize> = res
        .hierarchy
        .edges
        .iter()
        .map(|e| *res.coordinates.winding.get(e).unwrap_or(&0))
        .collect();
    Ok(json!({
        "ok": true,
        "reversed_edges": res.reversed_edges,
        "layout_edges": res.layout_edges,
        "ranks": res.ranks,
        "hierarchy": {
            "original_count": res.hierarchy.original_count,
            "total_nodes": res.hierarchy.total_nodes,
            "layers": res.hierarchy.layers,
            "edges": res.hierarchy.edges,
            "chains": res.hierarchy.chains,
        },
        "order": res.embedding.order,
        "winding": winding,
        "crossings": res.embedding.crossings,
        "radii": res.coordinates.radii,
        "polar": res.coordinates.polar,
        "cartesian": res.coordinates.cartesian,
        "timings_sec": {
            "cycle_removal": res.cycle_removal_time,
            "layering": res.layering_time,
            "subdivision": res.subdivision_time,
            "crossing": res.crossing_time,
            "coordinates": res.coordinate_time,
            "total": total_sec,
        },
    }))
}

fn handle_network_simplex(raw: &RawGraphJson) -> Result<Value, Box<dyn std::error::Error>> {
    let graph = SimpleDigraph::from_raw(raw)?;
    let t0 = Instant::now();
    let acyclic = remove_cycles(graph.node_count(), graph.edges())?;
    let mut layout_edges = Vec::with_capacity(acyclic.dag_edges.len());
    let mut seen = HashSet::with_capacity(acyclic.dag_edges.len());
    for &e in &acyclic.dag_edges {
        if seen.insert(e) {
            layout_edges.push(e);
        }
    }
    let ranks = assign_layers_network_simplex(graph.node_count(), &layout_edges)?;
    let runtime = t0.elapsed().as_secs_f64();

    let mut counts: HashMap<usize, usize> = HashMap::new();
    for &r in &ranks {
        *counts.entry(r).or_insert(0) += 1;
    }
    let layer_count = counts.len();
    let max_width = counts.values().copied().max().unwrap_or(0);
    let span_sum: usize = layout_edges
        .iter()
        .map(|&(u, v)| ranks[v].saturating_sub(ranks[u]))
        .sum();
    Ok(json!({
        "ok": true,
        "ranks": ranks,
        "reversed_count": acyclic.reversed_edges.len(),
        "layer_count": layer_count,
        "max_width": max_width,
        "span_sum": span_sum,
        "runtime_sec": runtime,
    }))
}

#[derive(Default)]
struct PaperRenderStyle {
    target_box_pt: Option<(f64, f64)>,
    aspect_ratio: Option<f64>,
    tile_pad_x_fraction: Option<f64>,
    tile_pad_y_fraction: Option<f64>,
    node_radius_pt: Option<f64>,
    edge_width_pt: Option<f64>,
    arrow_scale_pt: Option<f64>,
    show_seam_frame: bool,
    solid_guides: bool,
}

#[allow(clippy::too_many_arguments)]
fn handle_render(
    method: &str,
    raw: &RawGraphJson,
    output_path: Option<PathBuf>,
    tile: bool,
    dummies: bool,
    show_layer_labels: bool,
    show_node_labels: bool,
    tile_pad_fraction: Option<f64>,
    style: &PaperRenderStyle,
    dpi: f32,
    time_limit: Option<f64>,
    rounds: usize,
    env_slot: &mut Option<Env>,
) -> Result<Value, Box<dyn std::error::Error>> {
    let graph = SimpleDigraph::from_raw(raw)?;
    match method {
        "toroidal" => {
            let scfg = solver_cfg(time_limit);
            let env = ensure_env(env_slot, &scfg)?;
            let layered = assign_layers_with_env(&graph, env, &scfg)?;
            let sub = insert_dummy_nodes(&graph, &layered.balance.assignment)?;
            let crossing = reduce_crossings(
                &sub,
                CrossingConfig {
                    rounds,
                    seam_method: SeamMethod::Joint,
                    ..CrossingConfig::default()
                },
            )?;
            let coords =
                assign_coordinates(&sub, &crossing, CoordinateMethod::PeriodicBk, MIN_NODE_GAP)?;
            let opts = ToroidalDrawOptions {
                draw_dummy_nodes: dummies,
                tile_surroundings: tile,
                show_layer_labels: show_layer_labels && !tile,
                show_node_labels,
                tile_pad_fraction,
                target_box_pt: style.target_box_pt,
                aspect_ratio: style.aspect_ratio,
                tile_pad_x_fraction: style.tile_pad_x_fraction,
                tile_pad_y_fraction: style.tile_pad_y_fraction,
                node_radius_pt: style.node_radius_pt,
                edge_width_pt: style.edge_width_pt,
                arrow_scale_pt: style.arrow_scale_pt,
                show_seam_frame: style.show_seam_frame,
                solid_guides: style.solid_guides,
                dpi,
            };
            if let Some(path) = output_path {
                save_toroidal_drawing(&sub, &crossing, &coords, &opts, &path)?;
                Ok(json!({
                    "ok": true,
                    "path": path.display().to_string(),
                    "crossings": crossing.crossings,
                    "layers": layered.search.layer_count,
                    "x_wraps": layered.search.torus_count,
                    "dummies": sub.node_count - sub.original_node_count,
                }))
            } else {
                let svg = render_toroidal_svg(&sub, &crossing, &coords, &opts);
                Ok(json!({
                    "ok": true,
                    "svg": svg,
                    "crossings": crossing.crossings,
                    "layers": layered.search.layer_count,
                    "x_wraps": layered.search.torus_count,
                    "dummies": sub.node_count - sub.original_node_count,
                }))
            }
        }
        "cylindrical" => {
            let res = run_cylindrical(
                &graph,
                &CylindricalConfig {
                    rounds,
                    ..CylindricalConfig::default()
                },
            )?;
            let opts = CylindricalDrawOptions {
                draw_dummy_nodes: dummies,
                tile_surroundings: tile,
                show_layer_labels,
                show_node_labels,
                tile_pad_fraction,
                target_box_pt: style.target_box_pt,
                aspect_ratio: style.aspect_ratio,
                node_radius_pt: style.node_radius_pt,
                edge_width_pt: style.edge_width_pt,
                arrow_scale_pt: style.arrow_scale_pt,
                show_seam_frame: style.show_seam_frame,
                solid_guides: style.solid_guides,
                dpi,
                ..CylindricalDrawOptions::default()
            };
            if let Some(path) = output_path {
                draw_cylindrical_to_path(&res, &path, &opts)?;
                Ok(json!({
                    "ok": true,
                    "path": path.display().to_string(),
                    "crossings": res.ordering.crossings,
                    "layers": res.subdivided.layer_count,
                    "dummies": res.subdivided.total_nodes - res.subdivided.original_count,
                }))
            } else {
                let svg = render_cylindrical_svg(&res, &opts);
                Ok(json!({
                    "ok": true,
                    "svg": svg,
                    "crossings": res.ordering.crossings,
                    "layers": res.subdivided.layer_count,
                    "dummies": res.subdivided.total_nodes - res.subdivided.original_count,
                }))
            }
        }
        "radial" => {
            let res = run_radial(
                &graph,
                &RadialConfig {
                    rounds,
                    ..RadialConfig::default()
                },
            )?;
            let opts = RadialDrawOptions {
                show_ring_labels: show_layer_labels,
                show_node_labels,
                target_box_pt: style.target_box_pt,
                node_radius_pt: style.node_radius_pt,
                edge_width_pt: style.edge_width_pt,
                arrow_scale_pt: style.arrow_scale_pt,
                solid_guides: style.solid_guides,
                dpi,
                ..RadialDrawOptions::default()
            };
            if let Some(path) = output_path {
                draw_radial_to_path(&res, &path, &opts)?;
                Ok(json!({
                    "ok": true,
                    "path": path.display().to_string(),
                    "crossings": res.embedding.crossings,
                    "reversed": res.reversed_edges.len(),
                }))
            } else {
                let svg = render_radial_svg(&res, &opts)?;
                Ok(json!({
                    "ok": true,
                    "svg": svg,
                    "crossings": res.embedding.crossings,
                    "reversed": res.reversed_edges.len(),
                }))
            }
        }
        other => Err(format!("unknown render method: {other}").into()),
    }
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let stdin = io::stdin();
    let stdout = io::stdout();
    let mut out = stdout.lock();
    let mut env_slot: Option<Env> = None;

    for line in stdin.lock().lines() {
        let line = line?;
        if line.trim().is_empty() {
            continue;
        }
        let resp = match serde_json::from_str::<Request>(&line) {
            Ok(req) => {
                let res = match req {
                    Request::ToroidalPair {
                        graph,
                        time_limit,
                        run_no_ywrap,
                        rounds,
                        threads,
                        tuning,
                    } => handle_toroidal_pair(
                        &graph,
                        time_limit,
                        run_no_ywrap,
                        rounds,
                        threads,
                        tuning,
                        &mut env_slot,
                    ),
                    Request::ToroidalFixedLayers {
                        graph,
                        layer_count,
                        time_limit,
                    } => {
                        handle_toroidal_fixed_layers(&graph, layer_count, time_limit, &mut env_slot)
                    }
                    Request::ToroidalStageAblation {
                        graph,
                        time_limit,
                        rounds,
                    } => handle_stage_ablation(&graph, time_limit, rounds, &mut env_slot),
                    Request::Cylindrical { graph, rounds } => handle_cylindrical(&graph, rounds),
                    Request::Radial { graph, rounds } => handle_radial(&graph, rounds),
                    Request::NetworkSimplex { graph } => handle_network_simplex(&graph),
                    Request::Render {
                        method,
                        graph,
                        output_path,
                        tile,
                        dummies,
                        show_layer_labels,
                        show_node_labels,
                        tile_pad_fraction,
                        target_box_pt,
                        aspect_ratio,
                        tile_pad_x_fraction,
                        tile_pad_y_fraction,
                        node_radius_pt,
                        edge_width_pt,
                        arrow_scale_pt,
                        show_seam_frame,
                        solid_guides,
                        dpi,
                        time_limit,
                        rounds,
                    } => {
                        let style = PaperRenderStyle {
                            target_box_pt,
                            aspect_ratio,
                            tile_pad_x_fraction,
                            tile_pad_y_fraction,
                            node_radius_pt,
                            edge_width_pt,
                            arrow_scale_pt,
                            show_seam_frame,
                            solid_guides,
                        };
                        handle_render(
                            &method,
                            &graph,
                            output_path,
                            tile,
                            dummies,
                            show_layer_labels,
                            show_node_labels,
                            tile_pad_fraction,
                            &style,
                            dpi,
                            time_limit,
                            rounds,
                            &mut env_slot,
                        )
                    }
                    Request::SvgToPdf { svg, output_path } => write_svg_output(
                        &svg,
                        &output_path,
                        180.0,
                    )
                    .map(|()| json!({ "ok": true, "path": output_path.display().to_string() }))
                    .map_err(Into::into),
                };
                match res {
                    Ok(v) => v,
                    Err(err) => json!({ "ok": false, "error": err.to_string() }),
                }
            }
            Err(err) => json!({ "ok": false, "error": format!("parse error: {err}") }),
        };
        writeln!(out, "{resp}")?;
        out.flush()?;
    }
    Ok(())
}
