//! Cylindrical (cyclic layered) layout pipeline (Bachmaier et al., 2008/2011/2012).

pub mod coordinate_assignment;
pub mod crossing_reduction;
pub mod drawing;
pub mod error;
pub mod layer_assignment;
pub mod pipeline;
pub mod subdivision;

pub use coordinate_assignment::{CylindricalCoordinates, assign_coordinates};
pub use crossing_reduction::{CyclicOrderingResult, count_crossings, reduce_crossings};
pub use drawing::{CylindricalDrawOptions, draw_cylindrical_to_path, render_cylindrical_svg};
pub use error::CylindricalError;
pub use layer_assignment::{
    CyclicLevelingConfig, CyclicLevelingResult, assign_layers_se_mst, cyclic_span,
    default_layers_and_capacity, total_cyclic_span,
};
pub use pipeline::{CylindricalConfig, CylindricalPipelineResult, run_pipeline};
pub use subdivision::{ProperCyclicGraph, insert_dummy_nodes};

/// Returns the crate name for smoke testing.
#[must_use]
pub fn name() -> &'static str {
    "cylindrical"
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
        assert_eq!(name(), "cylindrical");
    }

    #[test]
    fn handles_empty_and_single_vertex() {
        let empty = SimpleDigraph::from_indexed(0, vec![]).unwrap();
        let res = run_pipeline(&empty, &CylindricalConfig::default()).unwrap();
        assert_eq!(res.leveling.layer_count, 0);
        assert_eq!(res.ordering.crossings, 0);

        let single = SimpleDigraph::from_indexed(1, vec![]).unwrap();
        let res = run_pipeline(&single, &CylindricalConfig::default()).unwrap();
        assert_eq!(res.leveling.layer_count, 1);
        assert_eq!(res.coordinates.positions.len(), 1);
    }

    #[test]
    fn layouts_directed_cycles_with_valid_spacing_and_exports() {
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
                (2, 5),
                (4, 1),
            ],
        )
        .unwrap();
        let res = run_pipeline(&g, &CylindricalConfig::default()).unwrap();
        assert!(res.leveling.layer_count >= 2);
        assert_eq!(res.coordinates.positions.len(), res.subdivided.total_nodes);
        for layer_nodes in &res.ordering.order {
            for pair in layer_nodes.windows(2) {
                assert!(
                    res.coordinates.positions[pair[1]].1 - res.coordinates.positions[pair[0]].1
                        >= 1.0 - 1e-9
                );
            }
        }

        let svg = render_cylindrical_svg(
            &res,
            &CylindricalDrawOptions {
                tile_surroundings: true,
                draw_dummy_nodes: true,
                ..CylindricalDrawOptions::default()
            },
        );
        let png = render_svg_to_png_bytes(&svg, 2.0).unwrap();
        let pdf = render_svg_to_pdf_bytes(&svg).unwrap();
        assert!(png.starts_with(b"\x89PNG\r\n\x1a\n"));
        assert!(pdf.starts_with(b"%PDF-"));
    }
}
