//! Error types for SVG construction and raster/vector export.

use thiserror::Error;

/// Errors produced when parsing, rendering, or writing SVG outputs.
#[derive(Debug, Error)]
pub enum RenderError {
    /// Failed to parse an SVG document.
    #[error("failed to parse SVG: {0}")]
    SvgParse(String),
    /// Failed to allocate a pixmap or encode PNG output.
    #[error("failed to encode PNG: {0}")]
    PngEncode(String),
    /// Failed to convert SVG into PDF.
    #[error("failed to convert SVG to PDF: {0}")]
    PdfConvert(String),
    /// Requested output file extension is not supported.
    #[error("unsupported output format: {0}")]
    UnsupportedFormat(String),
    /// Requested raster scale factor is not finite and positive.
    #[error("invalid render scale factor: {0}")]
    InvalidScale(f32),
    /// Filesystem I/O error.
    #[error(transparent)]
    Io(#[from] std::io::Error),
}
