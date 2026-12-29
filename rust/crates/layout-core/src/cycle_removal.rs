//! Eades--Lin--Smyth cycle removal heuristic matching `src/layout_common/cycle_removal.py`.

use std::collections::HashSet;

use crate::error::CoreError;

/// Result of reversing a feedback edge set to obtain a DAG.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct CycleRemovalResult {
    /// Oriented DAG edges in the same order as the deduplicated input edges.
    pub dag_edges: Vec<(usize, usize)>,
    /// Whether the corresponding deduplicated input edge was reversed.
    pub reversed_flags: Vec<bool>,
    /// Original edges that were reversed, in input order.
    pub reversed_edges: Vec<(usize, usize)>,
}

/// Remove directed cycles using the Eades--Lin--Smyth greedy heuristic.
///
/// Matches Python's tie-breaking exactly: sinks (ascending index), then sources
/// (ascending index), then vertex maximizing `(out_degree - in_degree, -index)`.
///
/// # Errors
///
/// Returns [`CoreError::InvalidEdgeEndpoint`] for out-of-range endpoints and
/// [`CoreError::SelfLoop`] if a self-loop is present.
pub fn remove_cycles(
    node_count: usize,
    raw_edges: &[(usize, usize)],
) -> Result<CycleRemovalResult, CoreError> {
    let mut edges = Vec::with_capacity(raw_edges.len());
    let mut seen = HashSet::with_capacity(raw_edges.len());
    for &(u, v) in raw_edges {
        if u >= node_count {
            return Err(CoreError::InvalidEdgeEndpoint {
                endpoint: u.to_string(),
            });
        }
        if v >= node_count {
            return Err(CoreError::InvalidEdgeEndpoint {
                endpoint: v.to_string(),
            });
        }
        if u == v {
            return Err(CoreError::SelfLoop {
                node: u.to_string(),
            });
        }
        if seen.insert((u, v)) {
            edges.push((u, v));
        }
    }

    let mut remaining = vec![true; node_count];
    let mut remaining_count = node_count;
    let mut left = Vec::with_capacity(node_count);
    let mut right = Vec::with_capacity(node_count);
    let mut indegree = vec![0usize; node_count];
    let mut outdegree = vec![0usize; node_count];

    while remaining_count > 0 {
        indegree.fill(0);
        outdegree.fill(0);
        for &(u, v) in &edges {
            if remaining[u] && remaining[v] {
                outdegree[u] += 1;
                indegree[v] += 1;
            }
        }

        let mut removed_sink = false;
        for node in 0..node_count {
            if remaining[node] && outdegree[node] == 0 {
                remaining[node] = false;
                remaining_count -= 1;
                right.push(node);
                removed_sink = true;
            }
        }
        if removed_sink {
            continue;
        }

        let mut removed_source = false;
        for node in 0..node_count {
            if remaining[node] && indegree[node] == 0 {
                remaining[node] = false;
                remaining_count -= 1;
                left.push(node);
                removed_source = true;
            }
        }
        if removed_source {
            continue;
        }

        let mut best_node = 0usize;
        let mut best_key: Option<(isize, isize)> = None;
        for node in 0..node_count {
            if !remaining[node] {
                continue;
            }
            let diff = outdegree[node] as isize - indegree[node] as isize;
            let key = (diff, -(node as isize));
            if best_key.is_none_or(|cur| key > cur) {
                best_key = Some(key);
                best_node = node;
            }
        }
        remaining[best_node] = false;
        remaining_count -= 1;
        left.push(best_node);
    }

    let mut position = vec![0usize; node_count];
    for (pos, &node) in left.iter().chain(right.iter().rev()).enumerate() {
        position[node] = pos;
    }

    let mut dag_edges = Vec::with_capacity(edges.len());
    let mut reversed_flags = Vec::with_capacity(edges.len());
    let mut reversed_edges = Vec::new();
    for &(u, v) in &edges {
        if position[u] > position[v] {
            reversed_flags.push(true);
            reversed_edges.push((u, v));
            dag_edges.push((v, u));
        } else {
            reversed_flags.push(false);
            dag_edges.push((u, v));
        }
    }

    Ok(CycleRemovalResult {
        dag_edges,
        reversed_flags,
        reversed_edges,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::scc::topological_order;

    #[test]
    fn dag_has_no_reversals() {
        let res = remove_cycles(4, &[(0, 1), (1, 2), (2, 3), (0, 2)]).unwrap();
        assert!(res.reversed_edges.is_empty());
        assert_eq!(res.dag_edges, vec![(0, 1), (1, 2), (2, 3), (0, 2)]);
    }

    #[test]
    fn two_cycle_tie_breaks_to_lower_index_first() {
        let res = remove_cycles(2, &[(0, 1), (1, 0)]).unwrap();
        assert_eq!(res.reversed_edges, vec![(1, 0)]);
        assert_eq!(res.dag_edges, vec![(0, 1), (0, 1)]);
        assert_eq!(res.reversed_flags, vec![false, true]);
    }

    #[test]
    fn three_cycle_produces_acyclic_result() {
        let res = remove_cycles(3, &[(0, 1), (1, 2), (2, 0)]).unwrap();
        assert_eq!(res.reversed_edges.len(), 1);
        assert!(topological_order(3, &res.dag_edges).is_some());
    }

    #[test]
    fn rejects_self_loop_and_oob() {
        assert!(matches!(
            remove_cycles(2, &[(0, 0)]),
            Err(CoreError::SelfLoop { .. })
        ));
        assert!(matches!(
            remove_cycles(2, &[(0, 2)]),
            Err(CoreError::InvalidEdgeEndpoint { .. })
        ));
    }
}
