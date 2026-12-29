//! Export SVG strings to SVG files, rasterized PNGs (`resvg`), and vector PDFs (`svg2pdf`).

use std::fs;
use std::path::Path;
use std::sync::{Arc, OnceLock};

use resvg::tiny_skia::{Pixmap, Transform};
use svg2pdf::{ConversionOptions, PageOptions};

use crate::error::RenderError;

fn system_fontdb_resvg() -> Arc<resvg::usvg::fontdb::Database> {
    static DB: OnceLock<Arc<resvg::usvg::fontdb::Database>> = OnceLock::new();
    DB.get_or_init(|| {
        let mut db = resvg::usvg::fontdb::Database::new();
        db.load_system_fonts();
        Arc::new(db)
    })
    .clone()
}

fn system_fontdb_pdf() -> Arc<svg2pdf::usvg::fontdb::Database> {
    static DB: OnceLock<Arc<svg2pdf::usvg::fontdb::Database>> = OnceLock::new();
    DB.get_or_init(|| {
        let mut db = svg2pdf::usvg::fontdb::Database::new();
        db.load_system_fonts();
        Arc::new(db)
    })
    .clone()
}

/// Rasterize an SVG document to PNG bytes at the given scale factor (`1.0` = 72 DPI).
///
/// # Errors
///
/// Returns [`RenderError::InvalidScale`], [`RenderError::SvgParse`], or [`RenderError::PngEncode`].
pub fn render_svg_to_png_bytes(svg: &str, scale: f32) -> Result<Vec<u8>, RenderError> {
    if !scale.is_finite() || scale <= 0.0 {
        return Err(RenderError::InvalidScale(scale));
    }
    let options = resvg::usvg::Options {
        fontdb: system_fontdb_resvg(),
        ..resvg::usvg::Options::default()
    };
    let tree = resvg::usvg::Tree::from_str(svg, &options)
        .map_err(|e| RenderError::SvgParse(e.to_string()))?;
    let size = tree.size();
    let width = (size.width() * scale).ceil().max(1.0) as u32;
    let height = (size.height() * scale).ceil().max(1.0) as u32;
    let mut pixmap = Pixmap::new(width, height).ok_or_else(|| {
        RenderError::PngEncode(format!("failed to allocate {width}x{height} pixmap"))
    })?;
    let transform = Transform::from_scale(scale, scale);
    resvg::render(&tree, transform, &mut pixmap.as_mut());
    pixmap
        .encode_png()
        .map_err(|e| RenderError::PngEncode(e.to_string()))
}

/// Convert an SVG document to vector PDF bytes via `svg2pdf`.
///
/// # Errors
///
/// Returns [`RenderError::SvgParse`] or [`RenderError::PdfConvert`].
pub fn render_svg_to_pdf_bytes(svg: &str) -> Result<Vec<u8>, RenderError> {
    let options = svg2pdf::usvg::Options {
        fontdb: system_fontdb_pdf(),
        ..svg2pdf::usvg::Options::default()
    };
    let tree = svg2pdf::usvg::Tree::from_str(svg, &options)
        .map_err(|e| RenderError::SvgParse(e.to_string()))?;
    svg2pdf::to_pdf(&tree, ConversionOptions::default(), PageOptions::default())
        .map_err(|e| RenderError::PdfConvert(e.to_string()))
}

/// Write an SVG document to disk as `.svg`, `.png`, or `.pdf` based on file extension.
///
/// Parent directories are created automatically if missing. For `.png`, `dpi / 72.0` is used
/// as the rasterization scale factor.
///
/// # Errors
///
/// Returns [`RenderError`] on unsupported extensions, invalid scale, parse/render failures, or I/O errors.
pub fn write_svg_output(svg: &str, path: &Path, dpi: f32) -> Result<(), RenderError> {
    let ext = path
        .extension()
        .and_then(|e| e.to_str())
        .map(str::to_ascii_lowercase)
        .unwrap_or_default();

    let bytes = match ext.as_str() {
        "svg" => svg.as_bytes().to_vec(),
        "png" => render_svg_to_png_bytes(svg, dpi / 72.0)?,
        "pdf" => render_svg_to_pdf_bytes(svg)?,
        other => return Err(RenderError::UnsupportedFormat(other.to_string())),
    };

    if let Some(parent) = path.parent()
        && !parent.as_os_str().is_empty()
    {
        fs::create_dir_all(parent)?;
    }
    fs::write(path, bytes)?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::svg::{StrokeStyle, SvgDocument, TextStyle};

    fn sample_svg() -> String {
        let mut doc = SvgDocument::new(120.0, 80.0).with_background("#ffffff");
        doc.add_rect(
            10.0,
            10.0,
            100.0,
            60.0,
            Some("#e8f1fa"),
            Some(&StrokeStyle::solid("#2b5c8f", 1.2)),
            Some(4.0),
        );
        doc.add_arrow_segment(
            (25.0, 40.0),
            (95.0, 40.0),
            &StrokeStyle::solid("#333333", 1.5),
            8.0,
            5.0,
            0.0,
        );
        doc.add_circle(
            25.0,
            40.0,
            8.0,
            Some("#ffffff"),
            Some(&StrokeStyle::solid("#2b5c8f", 1.2)),
        );
        doc.add_text(25.0, 40.0, "A", &TextStyle::default());
        doc.to_svg_string()
    }

    #[test]
    fn renders_non_uniform_png_with_magic_header() {
        let png = render_svg_to_png_bytes(&sample_svg(), 2.0).unwrap();
        assert!(png.starts_with(b"\x89PNG\r\n\x1a\n"));
        assert!(png.len() > 200);
    }

    #[test]
    fn renders_vector_pdf_with_magic_header() {
        let pdf = render_svg_to_pdf_bytes(&sample_svg()).unwrap();
        assert!(pdf.starts_with(b"%PDF-"));
        assert!(pdf.len() > 200);
    }

    #[test]
    fn rejects_invalid_scale_and_extension() {
        assert!(matches!(
            render_svg_to_png_bytes(&sample_svg(), 0.0),
            Err(RenderError::InvalidScale(_))
        ));
        assert!(matches!(
            write_svg_output(&sample_svg(), Path::new("/tmp/out.bmp"), 72.0),
            Err(RenderError::UnsupportedFormat(_))
        ));
    }
}
