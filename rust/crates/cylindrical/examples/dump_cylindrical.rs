//! Dump `cylindrical` pipeline results as JSON and optionally render SVG/PNG/PDF.

use std::env;
use std::io::{self, Read};
use std::path::PathBuf;

use cylindrical::{
    CylindricalConfig, CylindricalDrawOptions, draw_cylindrical_to_path, run_pipeline,
};
use layout_core::{RawGraphJson, SimpleDigraph};
use serde::Serialize;

#[derive(Serialize)]
struct CylindricalDump {
    layer_count: usize,
    capacity: usize,
    total_span: usize,
    node_to_layer: Vec<usize>,
    dummy_count: usize,
    crossings: usize,
    order_original_only: Vec<Vec<usize>>,
    positions_original: Vec<[f64; 2]>,
    min_y: f64,
    max_y: f64,
    complex_scc_count: usize,
    skewed_runs: usize,
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let args: Vec<String> = env::args().collect();
    let mut render_prefix: Option<String> = None;
    let mut tile_surroundings = false;
    let mut i = 1;
    while i < args.len() {
        match args[i].as_str() {
            "--render" => {
                render_prefix = args.get(i + 1).cloned();
                i += 2;
            }
            "--tile" => {
                tile_surroundings = true;
                i += 1;
            }
            _ => i += 1,
        }
    }

    let mut input = String::new();
    io::stdin().read_to_string(&mut input)?;
    let raw: RawGraphJson = serde_json::from_str(&input)?;
    let graph = SimpleDigraph::from_raw_normalized(&raw)?;
    let res = run_pipeline(&graph, &CylindricalConfig::default())?;

    if let Some(prefix) = render_prefix {
        let options = CylindricalDrawOptions {
            tile_surroundings,
            ..CylindricalDrawOptions::default()
        };
        for ext in ["svg", "png", "pdf"] {
            let path = PathBuf::from(format!("{prefix}.{ext}"));
            draw_cylindrical_to_path(&res, &path, &options)?;
        }
    }

    let n = res.subdivided.original_count;
    let dump = CylindricalDump {
        layer_count: res.leveling.layer_count,
        capacity: res.leveling.capacity,
        total_span: res.leveling.total_span,
        node_to_layer: res.leveling.node_to_layer,
        dummy_count: res.subdivided.dummy_count(),
        crossings: res.ordering.crossings,
        order_original_only: res
            .ordering
            .order
            .iter()
            .map(|layer| layer.iter().copied().filter(|&v| v < n).collect())
            .collect(),
        positions_original: res.coordinates.positions[..n]
            .iter()
            .map(|&(x, y)| [x, y])
            .collect(),
        min_y: res.coordinates.min_y,
        max_y: res.coordinates.max_y,
        complex_scc_count: res.coordinates.complex_scc_count,
        skewed_runs: res.coordinates.skewed_runs,
    };

    println!("{}", serde_json::to_string(&dump)?);
    Ok(())
}
