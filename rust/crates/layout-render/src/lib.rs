//! Vector rendering foundation (SVG, PNG, PDF).

pub mod error;
pub mod export;
pub mod svg;

pub use error::RenderError;
pub use export::{render_svg_to_pdf_bytes, render_svg_to_png_bytes, write_svg_output};
pub use svg::{StrokeStyle, SvgDocument, TextStyle};

/// Returns the crate name together with its core dependency name.
#[must_use]
pub fn describe() -> String {
    format!("layout-render ({})", layout_core::crate_name())
}

#[cfg(test)]
mod tests {
    use super::describe;

    #[test]
    fn smoke_describe() {
        assert_eq!(describe(), "layout-render (layout-core)");
    }
}
