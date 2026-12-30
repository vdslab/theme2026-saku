//! Dump `radial` pipeline results as JSON and optionally render SVG/PNG/PDF.

use std::env;
use std::io::{self, Read};
use std::path::PathBuf;

use layout_core::{RawGraphJson, SimpleDigraph};
use radial::{
    RadialConfig, RadialDrawOptions, draw_radial_to_path, run_pipeline, sample_chain,
    sampling_steps,
};
use serde::Serialize;

#[derive(Serialize)]
struct RadialDump {
    reversed_edges: Vec<[usize; 2]>,
    ranks: Vec<usize>,
    layer_count: usize,
    dummy_count: usize,
    crossings: usize,
    radii: Vec<f64>,
    polar_original: Vec<[f64; 2]>,
    cartesian_original: Vec<[f64; 2]>,
    sampled_point_counts: Vec<usize>,
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let args: Vec<String> = env::args().collect();
    let mut render_prefix: Option<String> = None;
    let mut i = 1;
    while i < args.len() {
        if args[i] == "--render" {
            render_prefix = args.get(i + 1).cloned();
            i += 2;
        } else {
            i += 1;
        }
    }

    let mut input = String::new();
    io::stdin().read_to_string(&mut input)?;
    let raw: RawGraphJson = serde_json::from_str(&input)?;
    let graph = SimpleDigraph::from_raw(&raw)?;
    let res = run_pipeline(&graph, &RadialConfig::default())?;

    if let Some(prefix) = render_prefix {
        let options = RadialDrawOptions::default();
        for ext in ["svg", "png", "pdf"] {
            let path = PathBuf::from(format!("{prefix}.{ext}"));
            draw_radial_to_path(&res, &path, &options)?;
        }
    }

    let steps = sampling_steps(&res.coordinates.polar, &res.coordinates.winding, 24.0)?;
    let sampled_point_counts: Vec<usize> = res
        .hierarchy
        .chains
        .iter()
        .map(|chain| {
            sample_chain(
                chain,
                &res.coordinates.polar,
                &res.coordinates.winding,
                &steps,
            )
            .len()
        })
        .collect();

    let n = res.graph.node_count();
    let dump = RadialDump {
        reversed_edges: res.reversed_edges.iter().map(|&(u, v)| [u, v]).collect(),
        ranks: res.ranks,
        layer_count: res.hierarchy.layers.len(),
        dummy_count: res.hierarchy.dummy_count(),
        crossings: res.embedding.crossings,
        radii: res.coordinates.radii,
        polar_original: res.coordinates.polar[..n]
            .iter()
            .map(|&(r, a)| [r, a])
            .collect(),
        cartesian_original: res.coordinates.cartesian[..n]
            .iter()
            .map(|&(x, y)| [x, y])
            .collect(),
        sampled_point_counts,
    };

    println!("{}", serde_json::to_string(&dump)?);
    Ok(())
}
