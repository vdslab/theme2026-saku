//! Unified CLI for cylindrical, radial, and toroidal layout pipelines.

use std::fs;
use std::io::{self, Read};
use std::path::PathBuf;

use cylindrical::{
    CylindricalConfig, CylindricalDrawOptions, draw_cylindrical_to_path,
    run_pipeline as run_cylindrical,
};
use layout_core::{RawGraphJson, SimpleDigraph};
use radial::{RadialConfig, RadialDrawOptions, draw_radial_to_path, run_pipeline as run_radial};
use serde::Serialize;
use toroidal::coordinates::{CoordinateMethod, DEFAULT_BEND_WEIGHT};
use toroidal::crossing::{CrossingConfig, SeamMethod, seam_score};
use toroidal::drawing::{ToroidalDrawOptions, save_toroidal_drawing};
use toroidal::pipeline::{ToroidalConfig, run_pipeline as run_toroidal};
use toroidal::solver::{LicenseMode, SolverConfig};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Method {
    Toroidal,
    Cylindrical,
    Radial,
}

#[derive(Debug, Clone, PartialEq)]
struct CliArgs {
    method: Method,
    input: Option<PathBuf>,
    output: Option<PathBuf>,
    render: Option<PathBuf>,
    tile: bool,
    dummies: bool,
    no_layer_labels: bool,
    dpi: f32,
    rounds: usize,
    // Toroidal-only options (paper-required subset).
    no_ywrap: bool,
    seam: SeamMethod,
    coord: CoordinateMethod,
    bend_weight: f64,
    time_limit: f64,
    local_license: bool,
    verbose_solver: bool,
}

impl Default for CliArgs {
    fn default() -> Self {
        Self {
            method: Method::Toroidal,
            input: None,
            output: None,
            render: None,
            tile: false,
            dummies: false,
            no_layer_labels: false,
            dpi: 180.0,
            rounds: 5,
            no_ywrap: false,
            seam: SeamMethod::Joint,
            coord: CoordinateMethod::PeriodicBk,
            bend_weight: DEFAULT_BEND_WEIGHT,
            time_limit: 10.0,
            local_license: false,
            verbose_solver: false,
        }
    }
}

fn usage() -> &'static str {
    "Usage: layout-cli <toroidal|cylindrical|radial> [OPTIONS]\n\
\n\
Common options:\n\
  --input <path>        Read graph JSON from file (default: stdin, or '-')\n\
  --output <path>       Write JSON output to file (default: stdout)\n\
  --render <path>       Render drawing to .svg, .png, or .pdf\n\
  --tile                Draw faded periodic surrounding tiles (toroidal, cylindrical)\n\
  --dummies             Draw dummy vertices\n\
  --no-layer-labels     Hide L0, L1, ... guide labels\n\
  --dpi <f32>           Rasterization DPI for PNG export (default: 180)\n\
  --rounds <usize>      Crossing-reduction sifting rounds (default: 5)\n\
  -h, --help            Print this help message\n\
\n\
Toroidal options:\n\
  --no-ywrap            Disable vertical torus wraps (paper Table 1 control)\n\
  --seam <mode>         joint | sequential | none (default: joint)\n\
  --coord <method>      periodic_bk | periodic_bk_midpoint | standard_bk |\n\
                        equal_spacing | l1_lp | bend_lp (default: periodic_bk)\n\
  --bend-weight <f64>   Bend weight for bend_lp (default: 1.0)\n\
  --time-limit <f64>    Gurobi per-model time limit in seconds (default: 10.0)\n\
  --local-license       Use local Gurobi license without WLS fallback\n\
  --verbose-solver      Enable Gurobi console output\n"
}

fn parse_next_value<I>(iter: &mut I, flag: &str) -> Result<String, String>
where
    I: Iterator<Item = String>,
{
    iter.next()
        .ok_or_else(|| format!("missing value for {flag}"))
}

fn parse_args<I>(args: I) -> Result<Option<CliArgs>, String>
where
    I: IntoIterator<Item = String>,
{
    let mut iter = args.into_iter();
    let Some(first) = iter.next() else {
        return Err("missing method argument (<toroidal|cylindrical|radial>)".to_string());
    };
    if first == "-h" || first == "--help" {
        return Ok(None);
    }
    let method = match first.as_str() {
        "toroidal" => Method::Toroidal,
        "cylindrical" => Method::Cylindrical,
        "radial" => Method::Radial,
        other => return Err(format!("unknown method: {other}")),
    };

    let mut cfg = CliArgs {
        method,
        ..CliArgs::default()
    };
    let mut coord_name = String::from("periodic_bk");

    while let Some(arg) = iter.next() {
        match arg.as_str() {
            "-h" | "--help" => return Ok(None),
            "--input" => {
                let val = parse_next_value(&mut iter, "--input")?;
                cfg.input = if val == "-" {
                    None
                } else {
                    Some(PathBuf::from(val))
                };
            }
            "--output" => {
                let val = parse_next_value(&mut iter, "--output")?;
                cfg.output = Some(PathBuf::from(val));
            }
            "--render" => {
                let val = parse_next_value(&mut iter, "--render")?;
                cfg.render = Some(PathBuf::from(val));
            }
            "--tile" => cfg.tile = true,
            "--dummies" => cfg.dummies = true,
            "--no-layer-labels" => cfg.no_layer_labels = true,
            "--dpi" => {
                let val = parse_next_value(&mut iter, "--dpi")?;
                cfg.dpi = val
                    .parse::<f32>()
                    .map_err(|_| format!("invalid --dpi value: {val}"))?;
            }
            "--rounds" => {
                let val = parse_next_value(&mut iter, "--rounds")?;
                cfg.rounds = val
                    .parse::<usize>()
                    .map_err(|_| format!("invalid --rounds value: {val}"))?;
            }
            "--no-ywrap" => {
                if method != Method::Toroidal {
                    return Err("--no-ywrap is only supported for toroidal".to_string());
                }
                cfg.no_ywrap = true;
            }
            "--seam" => {
                if method != Method::Toroidal {
                    return Err("--seam is only supported for toroidal".to_string());
                }
                let val = parse_next_value(&mut iter, "--seam")?;
                cfg.seam = match val.as_str() {
                    "joint" => SeamMethod::Joint,
                    "sequential" => SeamMethod::Sequential,
                    "none" => SeamMethod::None,
                    other => return Err(format!("unknown --seam mode: {other}")),
                };
            }
            "--coord" => {
                if method != Method::Toroidal {
                    return Err("--coord is only supported for toroidal".to_string());
                }
                coord_name = parse_next_value(&mut iter, "--coord")?;
            }
            "--bend-weight" => {
                if method != Method::Toroidal {
                    return Err("--bend-weight is only supported for toroidal".to_string());
                }
                let val = parse_next_value(&mut iter, "--bend-weight")?;
                cfg.bend_weight = val
                    .parse::<f64>()
                    .map_err(|_| format!("invalid --bend-weight value: {val}"))?;
            }
            "--time-limit" => {
                if method != Method::Toroidal {
                    return Err("--time-limit is only supported for toroidal".to_string());
                }
                let val = parse_next_value(&mut iter, "--time-limit")?;
                cfg.time_limit = val
                    .parse::<f64>()
                    .map_err(|_| format!("invalid --time-limit value: {val}"))?;
            }
            "--local-license" => {
                if method != Method::Toroidal {
                    return Err("--local-license is only supported for toroidal".to_string());
                }
                cfg.local_license = true;
            }
            "--verbose-solver" => {
                if method != Method::Toroidal {
                    return Err("--verbose-solver is only supported for toroidal".to_string());
                }
                cfg.verbose_solver = true;
            }
            other => return Err(format!("unknown flag: {other}")),
        }
    }

    if method == Method::Toroidal {
        cfg.coord = match coord_name.as_str() {
            "periodic_bk" => CoordinateMethod::PeriodicBk,
            "periodic_bk_midpoint" => CoordinateMethod::PeriodicBkMidpoint,
            "standard_bk" => CoordinateMethod::StandardBk,
            "equal_spacing" => CoordinateMethod::EqualSpacing,
            "l1_lp" => CoordinateMethod::L1Lp,
            "bend_lp" => CoordinateMethod::BendLp {
                bend_weight: cfg.bend_weight,
            },
            other => return Err(format!("unknown --coord method: {other}")),
        };
    }

    Ok(Some(cfg))
}

fn read_input_graph(input: Option<&PathBuf>) -> Result<SimpleDigraph, Box<dyn std::error::Error>> {
    let text = match input {
        Some(path) => fs::read_to_string(path)?,
        None => {
            let mut buf = String::new();
            io::stdin().read_to_string(&mut buf)?;
            buf
        }
    };

    let value: serde_json::Value = serde_json::from_str(&text)?;
    let graph_val = value.get("graph").unwrap_or(&value);
    let raw: RawGraphJson = serde_json::from_value(graph_val.clone())?;
    Ok(SimpleDigraph::from_raw(&raw)?)
}

fn write_output_json(
    output: Option<&PathBuf>,
    json: &str,
) -> Result<(), Box<dyn std::error::Error>> {
    if let Some(path) = output {
        if let Some(parent) = path.parent()
            && !parent.as_os_str().is_empty()
        {
            fs::create_dir_all(parent)?;
        }
        fs::write(path, format!("{json}\n"))?;
    } else {
        println!("{json}");
    }
    Ok(())
}

#[derive(Serialize)]
struct ToroidalSummary {
    method: &'static str,
    node_count: usize,
    edge_count: usize,
    layer_count: usize,
    dummy_count: usize,
    torus_count: usize,
    total_span: usize,
    crossings: usize,
    seam_score: (usize, usize),
    search_status: toroidal::solver::NormalizedStatus,
    balance_status: toroidal::solver::NormalizedStatus,
    certificate: toroidal::layering::LayeringCertificate,
    seam_stats: Option<toroidal::crossing::JointSeamStats>,
    period: f64,
    timings_ms: serde_json::Value,
    positions: Vec<(f64, f64)>,
    rendered_path: Option<String>,
}

#[derive(Serialize)]
struct CylindricalSummary {
    method: &'static str,
    node_count: usize,
    edge_count: usize,
    layer_count: usize,
    dummy_count: usize,
    wrap_count: usize,
    total_span: usize,
    crossings: usize,
    timings_ms: serde_json::Value,
    positions: Vec<(f64, f64)>,
    rendered_path: Option<String>,
}

#[derive(Serialize)]
struct RadialSummary {
    method: &'static str,
    node_count: usize,
    edge_count: usize,
    layer_count: usize,
    dummy_count: usize,
    reversed_edge_count: usize,
    crossings: usize,
    timings_ms: serde_json::Value,
    positions: Vec<(f64, f64)>,
    rendered_path: Option<String>,
}

fn run_cli(cfg: CliArgs) -> Result<(), Box<dyn std::error::Error>> {
    let graph = read_input_graph(cfg.input.as_ref())?;
    let json = match cfg.method {
        Method::Toroidal => {
            let tcfg = ToroidalConfig {
                solver: SolverConfig {
                    license: if cfg.local_license {
                        LicenseMode::Local
                    } else {
                        LicenseMode::Wls
                    },
                    verbose: cfg.verbose_solver,
                    time_limit: Some(cfg.time_limit),
                    ..SolverConfig::default()
                },
                crossing: CrossingConfig {
                    rounds: cfg.rounds,
                    allow_y_wrap: !cfg.no_ywrap,
                    seam_method: if cfg.no_ywrap {
                        SeamMethod::None
                    } else {
                        cfg.seam
                    },
                    ..CrossingConfig::default()
                },
                coordinate_method: cfg.coord,
                ..ToroidalConfig::default()
            };
            let res = run_toroidal(&graph, &tcfg)?;
            let rendered_path = if let Some(ref path) = cfg.render {
                let draw_opts = ToroidalDrawOptions {
                    draw_dummy_nodes: cfg.dummies,
                    tile_surroundings: cfg.tile,
                    show_layer_labels: !cfg.no_layer_labels && !cfg.tile,
                    dpi: cfg.dpi,
                    ..ToroidalDrawOptions::default()
                };
                save_toroidal_drawing(
                    &res.subdivided,
                    &res.crossing,
                    &res.coordinates,
                    &draw_opts,
                    path,
                )?;
                Some(path.display().to_string())
            } else {
                None
            };
            let t = res.timings;
            let total_ms = (t.search_sec
                + t.balance_sec
                + t.subdivision_sec
                + t.crossing_sec
                + t.coordinate_sec)
                * 1000.0;
            let summary = ToroidalSummary {
                method: "toroidal",
                node_count: graph.node_count(),
                edge_count: graph.edge_count(),
                layer_count: res.layering.search.layer_count,
                dummy_count: res.subdivided.node_count - res.subdivided.original_node_count,
                torus_count: res.layering.search.torus_count,
                total_span: res.layering.balance.total_span,
                crossings: res.crossing.crossings,
                seam_score: seam_score(&res.subdivided, &res.crossing.winding),
                search_status: res.layering.search.status,
                balance_status: res.layering.balance.status,
                certificate: res.layering.certificate,
                seam_stats: res.crossing.seam_stats,
                period: res.coordinates.period,
                timings_ms: serde_json::json!({
                    "search": t.search_sec * 1000.0,
                    "balance": t.balance_sec * 1000.0,
                    "subdivision": t.subdivision_sec * 1000.0,
                    "crossing": t.crossing_sec * 1000.0,
                    "coordinates": t.coordinate_sec * 1000.0,
                    "total": total_ms,
                }),
                positions: res.coordinates.positions,
                rendered_path,
            };
            serde_json::to_string(&summary)?
        }
        Method::Cylindrical => {
            let ccfg = CylindricalConfig {
                rounds: cfg.rounds,
                ..CylindricalConfig::default()
            };
            let res = run_cylindrical(&graph, &ccfg)?;
            let rendered_path = if let Some(ref path) = cfg.render {
                let draw_opts = CylindricalDrawOptions {
                    draw_dummy_nodes: cfg.dummies,
                    tile_surroundings: cfg.tile,
                    show_layer_labels: !cfg.no_layer_labels,
                    dpi: cfg.dpi,
                    ..CylindricalDrawOptions::default()
                };
                draw_cylindrical_to_path(&res, path, &draw_opts)?;
                Some(path.display().to_string())
            } else {
                None
            };
            let wrap_count = res
                .subdivided
                .wrap_edge_flags
                .iter()
                .filter(|&&f| f)
                .count();
            let total_ms = (res.leveling_time
                + res.subdivision_time
                + res.crossing_time
                + res.coordinate_time)
                * 1000.0;
            let summary = CylindricalSummary {
                method: "cylindrical",
                node_count: graph.node_count(),
                edge_count: graph.edge_count(),
                layer_count: res.leveling.layer_count,
                dummy_count: res.subdivided.total_nodes - res.subdivided.original_count,
                wrap_count,
                total_span: res.leveling.total_span,
                crossings: res.ordering.crossings,
                timings_ms: serde_json::json!({
                    "leveling": res.leveling_time * 1000.0,
                    "subdivision": res.subdivision_time * 1000.0,
                    "crossing": res.crossing_time * 1000.0,
                    "coordinates": res.coordinate_time * 1000.0,
                    "total": total_ms,
                }),
                positions: res.coordinates.positions,
                rendered_path,
            };
            serde_json::to_string(&summary)?
        }
        Method::Radial => {
            let rcfg = RadialConfig {
                rounds: cfg.rounds,
                ..RadialConfig::default()
            };
            let res = run_radial(&graph, &rcfg)?;
            let rendered_path = if let Some(ref path) = cfg.render {
                let draw_opts = RadialDrawOptions {
                    show_ring_labels: !cfg.no_layer_labels,
                    dpi: cfg.dpi,
                    ..RadialDrawOptions::default()
                };
                draw_radial_to_path(&res, path, &draw_opts)?;
                Some(path.display().to_string())
            } else {
                None
            };
            let total_ms = (res.cycle_removal_time
                + res.layering_time
                + res.subdivision_time
                + res.crossing_time
                + res.coordinate_time)
                * 1000.0;
            let summary = RadialSummary {
                method: "radial",
                node_count: graph.node_count(),
                edge_count: graph.edge_count(),
                layer_count: res.hierarchy.layers.len(),
                dummy_count: res.hierarchy.dummy_count(),
                reversed_edge_count: res.reversed_edges.len(),
                crossings: res.embedding.crossings,
                timings_ms: serde_json::json!({
                    "cycle_removal": res.cycle_removal_time * 1000.0,
                    "layering": res.layering_time * 1000.0,
                    "subdivision": res.subdivision_time * 1000.0,
                    "crossing": res.crossing_time * 1000.0,
                    "coordinates": res.coordinate_time * 1000.0,
                    "total": total_ms,
                }),
                positions: res.coordinates.cartesian,
                rendered_path,
            };
            serde_json::to_string(&summary)?
        }
    };

    write_output_json(cfg.output.as_ref(), &json)
}

fn main() {
    match parse_args(std::env::args().skip(1)) {
        Ok(Some(cfg)) => {
            if let Err(err) = run_cli(cfg) {
                eprintln!("error: {err}");
                std::process::exit(1);
            }
        }
        Ok(None) => {
            print!("{}", usage());
        }
        Err(msg) => {
            eprintln!("error: {msg}\n\n{}", usage());
            std::process::exit(2);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn to_args(items: &[&str]) -> Vec<String> {
        items.iter().map(|s| (*s).to_string()).collect()
    }

    #[test]
    fn parses_all_three_methods_and_toroidal_flags() {
        let t = parse_args(to_args(&[
            "toroidal",
            "--no-ywrap",
            "--seam",
            "sequential",
            "--coord",
            "bend_lp",
            "--bend-weight",
            "2.5",
            "--tile",
            "--rounds",
            "3",
            "--time-limit",
            "15",
            "--local-license",
        ]))
        .unwrap()
        .unwrap();
        assert_eq!(t.method, Method::Toroidal);
        assert!(t.no_ywrap);
        assert_eq!(t.seam, SeamMethod::Sequential);
        assert_eq!(t.coord, CoordinateMethod::BendLp { bend_weight: 2.5 });
        assert!(t.tile);
        assert_eq!(t.rounds, 3);
        assert!(t.local_license);

        let c = parse_args(to_args(&["cylindrical", "--tile", "--dummies"]))
            .unwrap()
            .unwrap();
        assert_eq!(c.method, Method::Cylindrical);
        assert!(c.tile);
        assert!(c.dummies);

        let r = parse_args(to_args(&["radial", "--no-layer-labels"]))
            .unwrap()
            .unwrap();
        assert_eq!(r.method, Method::Radial);
        assert!(r.no_layer_labels);
    }

    #[test]
    fn rejects_invalid_method_and_toroidal_only_flags() {
        assert!(parse_args(to_args(&["unknown"])).is_err());
        assert!(parse_args(to_args(&["cylindrical", "--no-ywrap"])).is_err());
        assert!(parse_args(to_args(&["radial", "--seam", "joint"])).is_err());
        assert!(parse_args(to_args(&["toroidal", "--bogus"])).is_err());
    }
}
