//! Exact integer crossing arithmetic between cyclically adjacent layers.
//!
//! Mirrors `torus_layout.crossing.lib.crossings`.

use crate::subdivision::SubdividedGraph;

/// Return `(shift, correction)` for doubled-integer crossing arithmetic.
#[inline]
#[must_use]
pub fn integer_pair_terms(p0: usize, p1: usize, q0: usize, q1: usize) -> (i64, i64) {
    let x = i64::from(q0 > p0) - i64::from(q0 < p0);
    let y = i64::from(q1 > p1) - i64::from(q1 < p1);
    (y - x, x.abs() + y.abs() - 2)
}

/// Exact number of crossings between two segments `(p0 -> p1, w1)` and `(q0 -> q1, w2)`.
///
/// Uses Euclidean floor division (`div_euclid(2)`) to match Python's `// 2`.
#[inline]
#[must_use]
pub fn pair_cross_integer(p0: usize, p1: usize, w1: i32, q0: usize, q1: usize, w2: i32) -> i64 {
    let (shift, correction) = integer_pair_terms(p0, p1, q0, q1);
    let center = 2 * i64::from(w2 - w1) + shift;
    ((center.abs() + correction).div_euclid(2)).max(0)
}

/// Total number of pairwise crossings across all cyclically adjacent layer strips.
#[must_use]
pub fn count_all_crossings(sub: &SubdividedGraph, order: &[Vec<usize>], winding: &[i32]) -> usize {
    let m = order.len();
    if m < 2 {
        return 0;
    }

    let mut node_layer = vec![0usize; sub.node_count];
    let mut node_pos = vec![0usize; sub.node_count];
    for (layer, nodes) in order.iter().enumerate() {
        for (idx, &node) in nodes.iter().enumerate() {
            node_layer[node] = layer;
            node_pos[node] = idx;
        }
    }

    let mut strips: Vec<Vec<(usize, usize, i32)>> = vec![Vec::new(); m];
    for (edge_idx, &(u, v)) in sub.edges.iter().enumerate() {
        let lu = node_layer[u];
        let lv = node_layer[v];
        if lv == (lu + 1) % m {
            strips[lu].push((node_pos[u], node_pos[v], winding[edge_idx]));
        }
    }

    let mut total: i64 = 0;
    for strip in &strips {
        for i in 0..strip.len() {
            let (p0, p1, w1) = strip[i];
            for &(q0, q1, w2) in &strip[i + 1..] {
                total += pair_cross_integer(p0, p1, w1, q0, q1, w2);
            }
        }
    }
    usize::try_from(total).unwrap_or(usize::MAX)
}
