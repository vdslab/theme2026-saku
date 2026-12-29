//! Circular barycenter initial layer ordering.
//!
//! Mirrors `torus_layout.crossing.initialization`.

use std::f64::consts::TAU;

use crate::subdivision::SubdividedGraph;

/// Compute the initial layer order via one forward circular barycenter sweep.
#[must_use]
pub fn initial_order(sub: &SubdividedGraph) -> Vec<Vec<usize>> {
    let mut order = sub.layers.clone();
    let m = order.len();
    if m == 0 {
        return order;
    }

    let mut is_fixed = vec![false; sub.node_count];
    let mut is_free = vec![false; sub.node_count];
    let mut neighbors: Vec<Vec<usize>> = vec![Vec::new(); sub.node_count];
    let mut fixed_pos: Vec<(f64, f64)> = vec![(0.0, 0.0); sub.node_count];
    let mut fixed_angle: Vec<f64> = vec![0.0; sub.node_count];
    let mut free_idx: Vec<usize> = vec![0; sub.node_count];

    for i in 0..m {
        let fixed_layer = i;
        let free_layer = (i + 1) % m;
        if order[fixed_layer].is_empty() {
            continue;
        }

        for (idx, &node) in order[fixed_layer].iter().enumerate() {
            is_fixed[node] = true;
            let theta = TAU * idx as f64 / order[fixed_layer].len() as f64;
            fixed_pos[node] = (theta.cos(), theta.sin());
            fixed_angle[node] = theta;
        }
        for (idx, &node) in order[free_layer].iter().enumerate() {
            is_free[node] = true;
            free_idx[node] = idx;
            neighbors[node].clear();
        }

        for &(u, v) in &sub.edges {
            if is_fixed[u] && is_free[v] {
                neighbors[v].push(u);
            }
        }

        let free_len = order[free_layer].len().max(1) as f64;
        let mut keyed: Vec<(f64, usize)> = order[free_layer]
            .iter()
            .map(|&node| {
                let adj = &neighbors[node];
                let angle = if adj.is_empty() {
                    TAU * free_idx[node] as f64 / free_len
                } else {
                    let mut bx = 0.0;
                    let mut by = 0.0;
                    for &nbr in adj {
                        bx += fixed_pos[nbr].0;
                        by += fixed_pos[nbr].1;
                    }
                    if bx.abs() < 1e-9 && by.abs() < 1e-9 {
                        fixed_angle[adj[0]]
                    } else {
                        let a = by.atan2(bx);
                        if a < 0.0 { a + TAU } else { a }
                    }
                };
                (angle, node)
            })
            .collect();

        // Rust's slice sort is stable, matching Python's Timsort tie-breaking.
        keyed.sort_by(|a, b| a.0.total_cmp(&b.0));
        for (slot, (_, node)) in order[free_layer].iter_mut().zip(keyed) {
            *slot = node;
        }

        for &node in &order[fixed_layer] {
            is_fixed[node] = false;
        }
        for &node in &order[free_layer] {
            is_free[node] = false;
            neighbors[node].clear();
        }
    }

    order
}
