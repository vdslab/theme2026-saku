//! Periodic projection onto one torus fundamental domain preserving order and minimum gap.
//!
//! Mirrors `torus_layout.coordinates.periodic`.

use crate::error::ToroidalError;

/// Default fundamental-domain vertical period: `max(1, max_layer_size) * min_gap`.
#[must_use]
pub fn drawing_period(order: &[Vec<usize>], min_gap: f64) -> f64 {
    let max_layer_size = order.iter().map(Vec::len).max().unwrap_or(1);
    (max_layer_size as f64 * min_gap).max(min_gap)
}

/// Center vertical coordinates in `[0, period - min_gap]`.
pub fn center_in_period(y: &mut [f64], period: f64, min_gap: f64) {
    if y.is_empty() {
        return;
    }
    let mut lower = f64::INFINITY;
    let mut upper = f64::NEG_INFINITY;
    for &val in y.iter() {
        if val < lower {
            lower = val;
        }
        if val > upper {
            upper = val;
        }
    }
    let current_center = (lower + upper) / 2.0;
    let domain_center = (period - min_gap) / 2.0;
    let shift = domain_center - current_center;
    for val in y.iter_mut() {
        *val += shift;
    }
}

/// Pool-adjacent-violators isotonic non-decreasing regression.
#[must_use]
pub fn isotonic_non_decreasing(values: &[f64]) -> Vec<f64> {
    struct Block {
        sum: f64,
        weight: usize,
        start: usize,
        end: usize,
    }

    let mut blocks: Vec<Block> = Vec::with_capacity(values.len());
    for (idx, &value) in values.iter().enumerate() {
        blocks.push(Block {
            sum: value,
            weight: 1,
            start: idx,
            end: idx,
        });
        while blocks.len() >= 2 {
            let len = blocks.len();
            let left_mean = blocks[len - 2].sum / blocks[len - 2].weight as f64;
            let right_mean = blocks[len - 1].sum / blocks[len - 1].weight as f64;
            if left_mean <= right_mean {
                break;
            }
            let right = blocks.pop().expect("len >= 2");
            let left = blocks.last_mut().expect("len >= 1");
            left.sum += right.sum;
            left.weight += right.weight;
            left.end = right.end;
        }
    }

    let mut fitted = vec![0.0; values.len()];
    for block in blocks {
        let value = block.sum / block.weight as f64;
        for slot in &mut fitted[block.start..=block.end] {
            *slot = value;
        }
    }
    fitted
}

/// Project ordered layer targets onto `[0, period)` with cyclic separation `>= min_gap`.
///
/// # Errors
///
/// Returns [`ToroidalError::InvalidCoordinates`] if `targets.len() * min_gap > period + 1e-12`.
pub fn project_ordered_periodic(
    targets: &[f64],
    period: f64,
    min_gap: f64,
) -> Result<Vec<f64>, ToroidalError> {
    if targets.is_empty() {
        return Ok(Vec::new());
    }
    let required = targets.len() as f64 * min_gap;
    if required > period + 1e-12 {
        return Err(ToroidalError::InvalidCoordinates(
            "the torus period is too small for the requested min_gap".to_string(),
        ));
    }
    let shifted: Vec<f64> = targets
        .iter()
        .enumerate()
        .map(|(i, &t)| t - i as f64 * min_gap)
        .collect();
    let fitted = isotonic_non_decreasing(&shifted);
    let slack = (period - required).max(0.0);
    Ok(fitted
        .into_iter()
        .enumerate()
        .map(|(i, v)| v.clamp(0.0, slack) + i as f64 * min_gap)
        .collect())
}

/// Project every layer in `order` onto the periodic vertical fundamental domain.
///
/// # Errors
///
/// Returns [`ToroidalError::InvalidCoordinates`] if any layer cannot fit within `period`.
pub fn project_all_layers(
    y: &mut [f64],
    order: &[Vec<usize>],
    period: f64,
    min_gap: f64,
) -> Result<(), ToroidalError> {
    for nodes in order {
        let targets: Vec<f64> = nodes.iter().map(|&n| y[n]).collect();
        let projected = project_ordered_periodic(&targets, period, min_gap)?;
        for (&node, val) in nodes.iter().zip(projected) {
            y[node] = val;
        }
    }
    Ok(())
}
