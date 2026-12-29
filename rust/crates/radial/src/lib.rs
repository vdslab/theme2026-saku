//! Radial Sugiyama layout pipeline (Bachmaier, 2007; Bachmaier et al., 2011).

pub mod brandes_koepf;
pub mod coordinate_assignment;
pub mod crossing_reduction;
pub mod curves;
pub mod drawing;
pub mod error;
pub mod pipeline;

pub use coordinate_assignment::{RadialCoordinates, assign_coordinates};
pub use crossing_reduction::{
    RadialEmbedding, assign_winding_numbers, balance_level_rotation, count_crossings,
    reduce_crossings, rotate_level, tighten_band_windings,
};
pub use curves::{sample_chain, sampling_steps};
pub use drawing::{RadialDrawOptions, draw_radial_to_path, render_radial_svg};
pub use error::RadialError;
pub use pipeline::{RadialConfig, RadialPipelineResult, run_pipeline};

/// Returns the crate name for smoke testing.
#[must_use]
pub fn name() -> &'static str {
    "radial"
}

/// Confirms workspace dependencies are wired up.
#[must_use]
pub fn summary() -> String {
    format!(
        "{}: {}, {}",
        name(),
        layout_core::crate_name(),
        layout_render::describe()
    )
}

#[cfg(test)]
mod tests {
    use layout_core::SimpleDigraph;
    use layout_render::{render_svg_to_pdf_bytes, render_svg_to_png_bytes};

    use super::*;

    #[test]
    fn smoke_returns_name() {
        assert_eq!(name(), "radial");
    }

    #[test]
    fn handles_empty_and_single_and_two_layer_fallback() {
        let empty = SimpleDigraph::from_indexed(0, vec![]).unwrap();
        let res = run_pipeline(&empty, &RadialConfig::default()).unwrap();
        assert_eq!(res.hierarchy.layers.len(), 0);
        assert_eq!(res.embedding.crossings, 0);

        let single = SimpleDigraph::from_indexed(1, vec![]).unwrap();
        let res = run_pipeline(&single, &RadialConfig::default()).unwrap();
        assert_eq!(res.hierarchy.layers.len(), 1);
        assert_eq!(res.coordinates.cartesian.len(), 1);

        let two_cycle = SimpleDigraph::from_indexed(2, vec![(0, 1), (1, 0)]).unwrap();
        let res = run_pipeline(&two_cycle, &RadialConfig::default()).unwrap();
        assert_eq!(res.hierarchy.layers.len(), 2);
        assert_eq!(res.reversed_edges.len(), 1);
    }

    #[test]
    fn layouts_cycle_and_exports_svg_png_pdf() {
        let g = SimpleDigraph::from_indexed(
            6,
            vec![
                (0, 1),
                (1, 2),
                (2, 3),
                (3, 4),
                (4, 5),
                (5, 0),
                (0, 3),
                (3, 0),
                (2, 5),
            ],
        )
        .unwrap();
        let res = run_pipeline(&g, &RadialConfig::default()).unwrap();
        assert!(res.hierarchy.layers.len() >= 3);
        let svg = render_radial_svg(&res, &RadialDrawOptions::default()).unwrap();
        let png = render_svg_to_png_bytes(&svg, 2.0).unwrap();
        let pdf = render_svg_to_pdf_bytes(&svg).unwrap();
        assert!(png.starts_with(b"\x89PNG\r\n\x1a\n"));
        assert!(pdf.starts_with(b"%PDF-"));
    }
}
