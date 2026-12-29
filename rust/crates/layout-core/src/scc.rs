//! Strongly connected components, topological ordering, and unit-span rank checks.
//!
//! Mirrors `src/torus_layout/layering/lib/scc.py`.

use std::collections::{HashSet, VecDeque};

/// Strongly connected component decomposition ordered by first vertex appearance.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SccDecomposition {
    /// Vertex indices belonging to each component, ordered by first appearance in `0..node_count`.
    pub components: Vec<Vec<usize>>,
    /// Edges internal to each component, aligned with `components`.
    pub intra_edges: Vec<Vec<(usize, usize)>>,
    /// Deduplicated edges crossing between distinct components in input order.
    pub inter_edges: Vec<(usize, usize)>,
    /// Component index for each vertex in `0..node_count`.
    pub component_of: Vec<usize>,
}

/// Decompose a directed graph into SCCs using iterative Tarjan's algorithm.
#[must_use]
pub fn decompose_scc(node_count: usize, edges: &[(usize, usize)]) -> SccDecomposition {
    let mut adjacency = vec![Vec::new(); node_count];
    for &(u, v) in edges {
        adjacency[u].push(v);
    }

    let mut indices = vec![usize::MAX; node_count];
    let mut low = vec![0usize; node_count];
    let mut active = vec![false; node_count];
    let mut stack = Vec::new();
    let mut raw_comp_of = vec![0usize; node_count];
    let mut next_index = 0usize;
    let mut raw_comp_count = 0usize;

    let mut dfs: Vec<(usize, usize)> = Vec::new();
    for root in 0..node_count {
        if indices[root] != usize::MAX {
            continue;
        }
        indices[root] = next_index;
        low[root] = next_index;
        next_index += 1;
        active[root] = true;
        stack.push(root);
        dfs.push((root, 0));

        while let Some((u, edge_pos)) = dfs.pop() {
            if edge_pos < adjacency[u].len() {
                let v = adjacency[u][edge_pos];
                dfs.push((u, edge_pos + 1));
                if indices[v] == usize::MAX {
                    indices[v] = next_index;
                    low[v] = next_index;
                    next_index += 1;
                    active[v] = true;
                    stack.push(v);
                    dfs.push((v, 0));
                } else if active[v] {
                    low[u] = low[u].min(indices[v]);
                }
                continue;
            }

            if let Some(&(parent, _)) = dfs.last() {
                low[parent] = low[parent].min(low[u]);
            }
            if low[u] == indices[u] {
                while let Some(member) = stack.pop() {
                    active[member] = false;
                    raw_comp_of[member] = raw_comp_count;
                    if member == u {
                        break;
                    }
                }
                raw_comp_count += 1;
            }
        }
    }

    // Re-index components by first vertex occurrence in 0..node_count.
    let mut remap = vec![usize::MAX; raw_comp_count];
    let mut component_of = vec![0usize; node_count];
    let mut components: Vec<Vec<usize>> = Vec::new();
    for v in 0..node_count {
        let raw = raw_comp_of[v];
        let cid = if remap[raw] == usize::MAX {
            let id = components.len();
            remap[raw] = id;
            components.push(Vec::new());
            id
        } else {
            remap[raw]
        };
        component_of[v] = cid;
        components[cid].push(v);
    }

    let mut intra_edges = vec![Vec::new(); components.len()];
    let mut inter_edges = Vec::new();
    let mut seen_inter = HashSet::new();
    for &(u, v) in edges {
        let cu = component_of[u];
        if cu == component_of[v] {
            intra_edges[cu].push((u, v));
        } else if seen_inter.insert((u, v)) {
            inter_edges.push((u, v));
        }
    }

    SccDecomposition {
        components,
        intra_edges,
        inter_edges,
        component_of,
    }
}

/// Compute a deterministic Kahn topological order, or `None` if a cycle exists.
#[must_use]
pub fn topological_order(node_count: usize, edges: &[(usize, usize)]) -> Option<Vec<usize>> {
    let mut adjacency = vec![Vec::new(); node_count];
    let mut indegree = vec![0usize; node_count];
    for &(u, v) in edges {
        adjacency[u].push(v);
        indegree[v] += 1;
    }

    let mut queue: VecDeque<usize> = (0..node_count).filter(|&v| indegree[v] == 0).collect();
    let mut order = Vec::with_capacity(node_count);
    while let Some(u) = queue.pop_front() {
        order.push(u);
        for &v in &adjacency[u] {
            indegree[v] -= 1;
            if indegree[v] == 0 {
                queue.push_back(v);
            }
        }
    }

    (order.len() == node_count).then_some(order)
}

/// Check whether integer ranks and wrap flags satisfy unit-span cyclic constraints.
#[must_use]
pub fn ranks_fit_unit_span(
    node_count: usize,
    edges: &[(usize, usize)],
    ranks: &[usize],
    flags: &[bool],
    layer_count: usize,
) -> bool {
    if ranks.len() != node_count || flags.len() != edges.len() || layer_count == 0 {
        return false;
    }
    if ranks.iter().any(|&r| r >= layer_count) {
        return false;
    }
    let max_diff = layer_count as isize - 1;
    for (&(u, v), &wraps) in edges.iter().zip(flags.iter()) {
        let ru = ranks[u] as isize;
        let rv = ranks[v] as isize;
        let diff = if wraps { ru - rv } else { rv - ru };
        if diff < 1 || diff > max_diff {
            return false;
        }
    }
    true
}

/// Reconstruct minimum longest-path integer layers for unit-span fixed wrap flags.
///
/// Returns `(ranks, used_layers)` if the residual graph is acyclic and fits within `layer_count`.
#[must_use]
pub fn reconstruct_integer_layers_unit_span(
    node_count: usize,
    edges: &[(usize, usize)],
    flags: &[bool],
    layer_count: usize,
) -> Option<(Vec<usize>, usize)> {
    if flags.len() != edges.len() {
        return None;
    }
    let oriented: Vec<(usize, usize)> = edges
        .iter()
        .zip(flags.iter())
        .map(|(&(u, v), &wraps)| if wraps { (v, u) } else { (u, v) })
        .collect();
    let order = topological_order(node_count, &oriented)?;
    let mut successors = vec![Vec::new(); node_count];
    for &(u, v) in &oriented {
        successors[u].push(v);
    }
    let mut ranks = vec![0usize; node_count];
    for &u in &order {
        for &v in &successors[u] {
            let candidate = ranks[u] + 1;
            if candidate > ranks[v] {
                ranks[v] = candidate;
            }
        }
    }
    let used = ranks.iter().copied().max().map_or(0, |m| m + 1);
    (used <= layer_count).then_some((ranks, used))
}

/// Canonicalize feedback-arc wrap flags via topological ordering and unit-span reconstruction.
///
/// Returns `(canonical_flags, ranks, used_layers)` or `None` if non-wrap edges contain a cycle.
#[must_use]
pub fn canonicalize_fas_flags(
    node_count: usize,
    edges: &[(usize, usize)],
    flags: &[bool],
) -> Option<(Vec<bool>, Vec<usize>, usize)> {
    if flags.len() != edges.len() {
        return None;
    }
    let non_wrap: Vec<(usize, usize)> = edges
        .iter()
        .zip(flags.iter())
        .filter_map(|(&e, &wraps)| (!wraps).then_some(e))
        .collect();
    let order = topological_order(node_count, &non_wrap)?;
    let mut position = vec![0usize; node_count];
    for (pos, &node) in order.iter().enumerate() {
        position[node] = pos;
    }
    let canonical: Vec<bool> = edges
        .iter()
        .map(|&(u, v)| position[u] > position[v])
        .collect();
    let (ranks, used) =
        reconstruct_integer_layers_unit_span(node_count, edges, &canonical, node_count.max(1))?;
    Some((canonical, ranks, used))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn decompose_scc_preserves_first_seen_order() {
        let edges = [(0, 1), (1, 0), (1, 2), (2, 3), (3, 2), (1, 2)];
        let d = decompose_scc(4, &edges);
        assert_eq!(d.components, vec![vec![0, 1], vec![2, 3]]);
        assert_eq!(d.component_of, vec![0, 0, 1, 1]);
        assert_eq!(d.intra_edges[0], vec![(0, 1), (1, 0)]);
        assert_eq!(d.intra_edges[1], vec![(2, 3), (3, 2)]);
        assert_eq!(d.inter_edges, vec![(1, 2)]);
    }

    #[test]
    fn topological_order_detects_cycles() {
        assert_eq!(topological_order(3, &[(0, 1), (1, 2)]), Some(vec![0, 1, 2]));
        assert_eq!(topological_order(2, &[(0, 1), (1, 0)]), None);
    }

    #[test]
    fn canonicalize_and_ranks_fit_unit_span() {
        let edges = [(0, 1), (1, 2), (2, 0)];
        let flags = [false, false, true];
        let (canon, ranks, used) = canonicalize_fas_flags(3, &edges, &flags).unwrap();
        assert_eq!(used, 3);
        assert!(ranks_fit_unit_span(3, &edges, &ranks, &canon, used));
        assert!(!ranks_fit_unit_span(3, &edges, &ranks, &canon, 2));
    }

    #[test]
    fn self_loop_stays_in_intra_edges() {
        let d = decompose_scc(2, &[(0, 0), (0, 1)]);
        assert_eq!(d.components, vec![vec![0], vec![1]]);
        assert_eq!(d.intra_edges[0], vec![(0, 0)]);
        assert_eq!(d.inter_edges, vec![(0, 1)]);
    }
}
