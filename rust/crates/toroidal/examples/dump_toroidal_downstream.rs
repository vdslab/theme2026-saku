//! CLI helper that runs toroidal non-ILP downstream stages from JSON stdin and prints JSON stdout.

use std::io::{self, Read};
use std::path::PathBuf;

use layout_core::{RawGraphJson, SimpleDigraph};
use serde::{Deserialize, Serialize};
use toroidal::coordinates::{CoordinateMethod, CoordinateResult, MIN_NODE_GAP, assign_coordinates};
use toroidal::crossing::{
    CrossingConfig, JointSeamStats, Paper54Stats, SeamMethod, initial_order, reduce_crossings,
    seam_score,
};
use toroidal::drawing::{ToroidalDrawOptions, save_toroidal_drawing};
use toroidal::error::ToroidalError;
use toroidal::subdivision::{LayerAssignment, insert_dummy_nodes};

#[derive(Deserialize)]
struct RenderPaths {
    plain: Option<PathBuf>,
    tiled: Option<PathBuf>,
    dummies: Option<PathBuf>,
}

#[derive(Deserialize)]
struct InputPayload {
    graph: RawGraphJson,
    layers: Vec<Vec<usize>>,
    torus_flags: Vec<bool>,
    #[serde(default = "default_rounds")]
    rounds: usize,
    render: Option<RenderPaths>,
}

fn default_rounds() -> usize {
    5
}

#[derive(Serialize)]
struct SubdivisionOut {
    node_count: usize,
    edges: Vec<(usize, usize)>,
    layers: Vec<Vec<usize>>,
    torus_flags: Vec<bool>,
    segment_counts: Vec<usize>,
}

#[derive(Serialize)]
struct CoordsOut {
    period: f64,
    positions: Vec<(f64, f64)>,
}

impl From<&CoordinateResult> for CoordsOut {
    fn from(c: &CoordinateResult) -> Self {
        Self {
            period: c.period,
            positions: c.positions.clone(),
        }
    }
}

#[derive(Serialize)]
struct JointOut {
    ok: bool,
    error: Option<String>,
    order: Option<Vec<Vec<usize>>>,
    winding: Option<Vec<i32>>,
    crossings: Option<usize>,
    sifting_stats: Option<Paper54Stats>,
    seam_stats: Option<JointSeamStats>,
    periodic_bk: Option<CoordsOut>,
    periodic_bk_midpoint: Option<CoordsOut>,
    periodic_bk_error: Option<String>,
    standard_bk: Option<CoordsOut>,
    equal_spacing: Option<CoordsOut>,
}

#[derive(Serialize)]
struct SequentialOut {
    order: Vec<Vec<usize>>,
    winding: Vec<i32>,
    crossings: usize,
    seam_score: (usize, usize),
}

#[derive(Serialize)]
struct NoYWrapOut {
    order: Vec<Vec<usize>>,
    winding: Vec<i32>,
    crossings: usize,
    sifting_stats: Paper54Stats,
}

#[derive(Serialize)]
struct OutputPayload {
    subdivision: SubdivisionOut,
    initial_order: Vec<Vec<usize>>,
    paper54_joint: JointOut,
    paper54_sequential: SequentialOut,
    paper54_no_ywrap: NoYWrapOut,
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let mut input = String::new();
    io::stdin().read_to_string(&mut input)?;
    let payload: InputPayload = serde_json::from_str(&input)?;

    let graph = SimpleDigraph::from_raw(&payload.graph)?;
    let assignment = LayerAssignment {
        layers: payload.layers,
        torus_flags: payload.torus_flags,
    };
    let sub = insert_dummy_nodes(&graph, &assignment)?;
    let init = initial_order(&sub);

    let joint_cfg = CrossingConfig {
        rounds: payload.rounds,
        allow_y_wrap: true,
        seam_method: SeamMethod::Joint,
        ..CrossingConfig::default()
    };
    let joint_out = match reduce_crossings(&sub, joint_cfg) {
        Ok(res) => {
            let (periodic_bk, periodic_bk_midpoint, periodic_bk_error) =
                match assign_coordinates(&sub, &res, CoordinateMethod::PeriodicBk, MIN_NODE_GAP) {
                    Ok(c) => {
                        let mid = assign_coordinates(
                            &sub,
                            &res,
                            CoordinateMethod::PeriodicBkMidpoint,
                            MIN_NODE_GAP,
                        )?;
                        if let Some(ref paths) = payload.render {
                            if let Some(ref p) = paths.plain {
                                save_toroidal_drawing(
                                    &sub,
                                    &res,
                                    &c,
                                    &ToroidalDrawOptions::default(),
                                    p,
                                )?;
                            }
                            if let Some(ref p) = paths.tiled {
                                save_toroidal_drawing(
                                    &sub,
                                    &res,
                                    &c,
                                    &ToroidalDrawOptions {
                                        tile_surroundings: true,
                                        show_layer_labels: false,
                                        ..ToroidalDrawOptions::default()
                                    },
                                    p,
                                )?;
                            }
                            if let Some(ref p) = paths.dummies {
                                save_toroidal_drawing(
                                    &sub,
                                    &res,
                                    &c,
                                    &ToroidalDrawOptions {
                                        draw_dummy_nodes: true,
                                        ..ToroidalDrawOptions::default()
                                    },
                                    p,
                                )?;
                            }
                        }
                        (Some(CoordsOut::from(&c)), Some(CoordsOut::from(&mid)), None)
                    }
                    Err(ToroidalError::UnsplitBlockOrderCycle) => {
                        (None, None, Some("unsplit_cycle".to_string()))
                    }
                    Err(e) => return Err(e.into()),
                };
            let standard_bk =
                assign_coordinates(&sub, &res, CoordinateMethod::StandardBk, MIN_NODE_GAP)?;
            let equal_spacing =
                assign_coordinates(&sub, &res, CoordinateMethod::EqualSpacing, MIN_NODE_GAP)?;
            JointOut {
                ok: true,
                error: None,
                order: Some(res.order),
                winding: Some(res.winding),
                crossings: Some(res.crossings),
                sifting_stats: Some(res.sifting_stats),
                seam_stats: res.seam_stats,
                periodic_bk,
                periodic_bk_midpoint,
                periodic_bk_error,
                standard_bk: Some(CoordsOut::from(&standard_bk)),
                equal_spacing: Some(CoordsOut::from(&equal_spacing)),
            }
        }
        Err(ToroidalError::JointSeamInfeasible) => JointOut {
            ok: false,
            error: Some("joint_infeasible".to_string()),
            order: None,
            winding: None,
            crossings: None,
            sifting_stats: None,
            seam_stats: None,
            periodic_bk: None,
            periodic_bk_midpoint: None,
            periodic_bk_error: None,
            standard_bk: None,
            equal_spacing: None,
        },
        Err(e) => return Err(e.into()),
    };

    let seq_cfg = CrossingConfig {
        rounds: payload.rounds,
        allow_y_wrap: true,
        seam_method: SeamMethod::Sequential,
        ..CrossingConfig::default()
    };
    let seq_res = reduce_crossings(&sub, seq_cfg)?;
    let seq_score = seam_score(&sub, &seq_res.winding);

    let nowr_cfg = CrossingConfig {
        rounds: payload.rounds,
        allow_y_wrap: false,
        seam_method: SeamMethod::None,
        ..CrossingConfig::default()
    };
    let nowr_res = reduce_crossings(&sub, nowr_cfg)?;

    let out = OutputPayload {
        subdivision: SubdivisionOut {
            node_count: sub.node_count,
            edges: sub.edges,
            layers: sub.layers,
            torus_flags: sub.torus_flags,
            segment_counts: sub.segment_counts,
        },
        initial_order: init,
        paper54_joint: joint_out,
        paper54_sequential: SequentialOut {
            order: seq_res.order,
            winding: seq_res.winding,
            crossings: seq_res.crossings,
            seam_score: seq_score,
        },
        paper54_no_ywrap: NoYWrapOut {
            order: nowr_res.order,
            winding: nowr_res.winding,
            crossings: nowr_res.crossings,
            sifting_stats: nowr_res.sifting_stats,
        },
    };

    println!("{}", serde_json::to_string(&out)?);
    Ok(())
}
