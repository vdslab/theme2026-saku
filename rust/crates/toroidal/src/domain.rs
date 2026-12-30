//! Shared vertical domain bounds for coordinates, drawing, and metrics.

/// Vertical fundamental-domain bounds `(y_min, y_max)` for the given period and maximum layer size.
///
/// Matches `torus_layout.domain.vertical_bounds`.
#[must_use]
pub fn vertical_bounds(period: f64, max_layer_size: usize) -> (f64, f64) {
    let lower = -period / (2.0 * max_layer_size.max(1) as f64);
    (lower, lower + period)
}
