//! Network simplex layer assignment matching `src/radial_layout/layer_assignment.py`.

use std::cmp::Ordering;
use std::collections::{HashMap, HashSet, VecDeque};

use crate::error::CoreError;
use crate::scc::topological_order;

/// Assign non-negative integer layers minimizing total edge span via Network Simplex.
///
/// Mirrors Gansner et al. (1993) with zero-cost radial density balancing as implemented
/// in `src/radial_layout/layer_assignment.py`.
///
/// # Errors
///
/// Returns [`CoreError::InvalidEdgeEndpoint`] for out-of-range endpoints and
/// [`CoreError::GraphHasCycle`] if the input contains a directed cycle.
pub fn assign_layers_network_simplex(
    node_count: usize,
    edges: &[(usize, usize)],
) -> Result<Vec<usize>, CoreError> {
    if node_count == 0 {
        return Ok(Vec::new());
    }
    for &(u, v) in edges {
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
    }
    if topological_order(node_count, edges).is_none() {
        return Err(CoreError::GraphHasCycle);
    }

    // Weakly connected components in ascending minimum vertex order.
    let mut undirected = vec![Vec::new(); node_count];
    for &(u, v) in edges {
        undirected[u].push(v);
        undirected[v].push(u);
    }

    let mut visited = vec![false; node_count];
    let mut components: Vec<Vec<usize>> = Vec::new();
    let mut comp_of = vec![0usize; node_count];
    for start in 0..node_count {
        if visited[start] {
            continue;
        }
        let cid = components.len();
        let mut comp = vec![start];
        visited[start] = true;
        let mut head = 0usize;
        while head < comp.len() {
            let cur = comp[head];
            head += 1;
            for &nxt in &undirected[cur] {
                if !visited[nxt] {
                    visited[nxt] = true;
                    comp.push(nxt);
                }
            }
        }
        comp.sort_unstable();
        for &v in &comp {
            comp_of[v] = cid;
        }
        components.push(comp);
    }

    let mut comp_edges: Vec<Vec<(usize, usize)>> = vec![Vec::new(); components.len()];
    for &(u, v) in edges {
        comp_edges[comp_of[u]].push((u, v));
    }

    let mut ranks = vec![0isize; node_count];
    let mut comp_max = Vec::with_capacity(components.len());
    let mut outermost = 0isize;
    for (cid, comp) in components.iter().enumerate() {
        let ce = &comp_edges[cid];
        if ce.is_empty() {
            comp_max.push(0);
            continue;
        }
        let local_ranks = network_simplex_component(comp, ce);
        let mut max_r = isize::MIN;
        for (&node, &r) in comp.iter().zip(local_ranks.iter()) {
            ranks[node] = r;
            if r > max_r {
                max_r = r;
            }
        }
        if max_r > outermost {
            outermost = max_r;
        }
        comp_max.push(max_r);
    }

    if components.len() > 1 {
        for (cid, comp) in components.iter().enumerate() {
            let shift = outermost - comp_max[cid];
            if shift != 0 {
                for &node in comp {
                    ranks[node] += shift;
                }
            }
        }
    }

    let min_rank = ranks.iter().copied().min().unwrap_or(0);
    Ok(ranks
        .into_iter()
        .map(|r| usize::try_from(r - min_rank).expect("shifted rank is non-negative"))
        .collect())
}

fn network_simplex_component(comp: &[usize], edges: &[(usize, usize)]) -> Vec<isize> {
    let n = comp.len();
    let mut local_of = HashMap::with_capacity(n);
    for (i, &node) in comp.iter().enumerate() {
        local_of.insert(node, i);
    }

    let mut unique_edges: Vec<(usize, usize)> = Vec::new();
    let mut weights: Vec<isize> = Vec::new();
    let mut edge_index: HashMap<(usize, usize), usize> = HashMap::new();
    for &(u, v) in edges {
        let lu = local_of[&u];
        let lv = local_of[&v];
        if let Some(&idx) = edge_index.get(&(lu, lv)) {
            weights[idx] += 1;
        } else {
            let idx = unique_edges.len();
            edge_index.insert((lu, lv), idx);
            unique_edges.push((lu, lv));
            weights.push(1);
        }
    }

    let m = unique_edges.len();
    let mut preds = vec![Vec::new(); n];
    let mut succs = vec![Vec::new(); n];
    let mut in_weight = vec![0isize; n];
    let mut out_weight = vec![0isize; n];
    for (idx, &(u, v)) in unique_edges.iter().enumerate() {
        let w = weights[idx];
        succs[u].push(v);
        preds[v].push(u);
        out_weight[u] += w;
        in_weight[v] += w;
    }

    // Initial feasible ranking via topological forward pass.
    let mut indegree: Vec<usize> = preds.iter().map(Vec::len).collect();
    let mut queue: VecDeque<usize> = (0..n).filter(|&i| indegree[i] == 0).collect();
    let mut rank = vec![0isize; n];
    while let Some(u) = queue.pop_front() {
        let mut r = 0isize;
        for &p in &preds[u] {
            let cand = rank[p] + 1;
            if cand > r {
                r = cand;
            }
        }
        rank[u] = r;
        for &v in &succs[u] {
            indegree[v] -= 1;
            if indegree[v] == 0 {
                queue.push_back(v);
            }
        }
    }

    // Build tight feasible spanning tree starting from comp[0] (local index 0).
    let mut tree_edges: Vec<usize> = Vec::with_capacity(n.saturating_sub(1));
    let mut in_tree = vec![false; n];
    in_tree[0] = true;
    let mut in_tree_count = 1usize;

    while in_tree_count < n {
        let mut added = true;
        while added {
            added = false;
            for (idx, &(u, v)) in unique_edges.iter().enumerate() {
                if (in_tree[u] != in_tree[v]) && (rank[v] - rank[u] == 1) {
                    tree_edges.push(idx);
                    if !in_tree[u] {
                        in_tree[u] = true;
                        in_tree_count += 1;
                    }
                    if !in_tree[v] {
                        in_tree[v] = true;
                        in_tree_count += 1;
                    }
                    added = true;
                }
            }
        }
        if in_tree_count == n {
            break;
        }

        let mut best_slack: Option<isize> = None;
        let mut best_edge = 0usize;
        let mut best_dir = 0isize;
        for (idx, &(u, v)) in unique_edges.iter().enumerate() {
            if in_tree[u] && !in_tree[v] {
                let slack = (rank[v] - rank[u]) - 1;
                if best_slack.is_none_or(|cur| slack < cur) {
                    best_slack = Some(slack);
                    best_edge = idx;
                    best_dir = -1;
                }
            } else if in_tree[v] && !in_tree[u] {
                let slack = (rank[v] - rank[u]) - 1;
                if best_slack.is_none_or(|cur| slack < cur) {
                    best_slack = Some(slack);
                    best_edge = idx;
                    best_dir = 1;
                }
            }
        }
        let slack = best_slack.expect("component is connected so a bridging edge exists");
        let delta = slack * (-best_dir);
        if delta != 0 {
            for i in 0..n {
                if in_tree[i] {
                    rank[i] += delta;
                }
            }
        }
        tree_edges.push(best_edge);
        let (eu, ev) = unique_edges[best_edge];
        if !in_tree[eu] {
            in_tree[eu] = true;
            in_tree_count += 1;
        }
        if !in_tree[ev] {
            in_tree[ev] = true;
            in_tree_count += 1;
        }
    }

    // Pivot loop mirroring Python's exact cut_value and enter tie-breaking.
    let max_pivots = (10 * n * m).max(100);
    let mut seen_zero_trees: HashSet<Vec<usize>> = HashSet::new();
    let mut adj: Vec<Vec<(usize, usize)>> = vec![Vec::new(); n];
    let mut tail = vec![false; n];
    let mut best_tail = vec![false; n];
    let mut bfs = Vec::with_capacity(n);

    for _ in 0..max_pivots {
        for list in &mut adj {
            list.clear();
        }
        for &eidx in &tree_edges {
            let (u, v) = unique_edges[eidx];
            adj[u].push((v, eidx));
            adj[v].push((u, eidx));
        }

        let mut best_cut_val = 0isize;
        let mut leave_pos: Option<usize> = None;
        for (pos, &te) in tree_edges.iter().enumerate() {
            let tu = unique_edges[te].0;
            tail.fill(false);
            bfs.clear();
            tail[tu] = true;
            bfs.push(tu);
            let mut head = 0usize;
            while head < bfs.len() {
                let cur = bfs[head];
                head += 1;
                for &(nxt, eidx) in &adj[cur] {
                    if eidx != te && !tail[nxt] {
                        tail[nxt] = true;
                        bfs.push(nxt);
                    }
                }
            }
            let mut val = 0isize;
            for (idx, &(a, b)) in unique_edges.iter().enumerate() {
                let a_in = tail[a];
                let b_in = tail[b];
                if a_in && !b_in {
                    val += weights[idx];
                } else if !a_in && b_in {
                    val -= weights[idx];
                }
            }
            if val < best_cut_val {
                best_cut_val = val;
                leave_pos = Some(pos);
                best_tail.copy_from_slice(&tail);
            }
        }

        let Some(leave_idx_in_tree) = leave_pos else {
            break;
        };

        let mut enter: Option<usize> = None;
        let mut min_slack: Option<isize> = None;
        for (idx, &(a, b)) in unique_edges.iter().enumerate() {
            if !best_tail[a] && best_tail[b] {
                let slack = (rank[b] - rank[a]) - 1;
                if min_slack.is_none_or(|cur| slack < cur) {
                    min_slack = Some(slack);
                    enter = Some(idx);
                }
            }
        }
        let (Some(enter_eidx), Some(slack)) = (enter, min_slack) else {
            break;
        };

        if slack == 0 {
            let mut next_tree = tree_edges.clone();
            next_tree[leave_idx_in_tree] = enter_eidx;
            next_tree.sort_unstable();
            if !seen_zero_trees.insert(next_tree) {
                break;
            }
        } else {
            seen_zero_trees.clear();
        }

        tree_edges.remove(leave_idx_in_tree);
        tree_edges.push(enter_eidx);
        if slack != 0 {
            for i in 0..n {
                if best_tail[i] {
                    rank[i] -= slack;
                }
            }
        }
    }

    let min_r = rank.iter().copied().min().unwrap_or(0);
    if min_r != 0 {
        for r in &mut rank {
            *r -= min_r;
        }
    }

    // Zero-cost radial density balancing (3 passes).
    let max_r = rank.iter().copied().max().unwrap_or(0) as usize;
    let mut counts = vec![0usize; max_r + 1];
    for &r in &rank {
        counts[r as usize] += 1;
    }
    for _ in 0..3 {
        let mut moved = false;
        for node in 0..n {
            if in_weight[node] == out_weight[node] && in_weight[node] > 0 {
                let lo = preds[node].iter().map(|&p| rank[p]).max().unwrap_or(0) + 1;
                let hi = succs[node].iter().map(|&s| rank[s]).min().unwrap_or(0) - 1;
                if lo < hi {
                    let cur = rank[node];
                    counts[cur as usize] -= 1;
                    let mut best_r = lo;
                    let mut best_density = counts[lo as usize] as f64 / (lo as f64 + 1.0);
                    for r in (lo + 1)..=hi {
                        let density = counts[r as usize] as f64 / (r as f64 + 1.0);
                        let cmp = density
                            .total_cmp(&best_density)
                            .then_with(|| (-r).cmp(&(-best_r)));
                        if cmp == Ordering::Less {
                            best_r = r;
                            best_density = density;
                        }
                    }
                    rank[node] = best_r;
                    counts[best_r as usize] += 1;
                    if best_r != cur {
                        moved = true;
                    }
                }
            }
        }
        if !moved {
            break;
        }
    }

    rank
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn empty_and_isolated_vertices() {
        assert_eq!(
            assign_layers_network_simplex(0, &[]).unwrap(),
            Vec::<usize>::new()
        );
        assert_eq!(
            assign_layers_network_simplex(3, &[]).unwrap(),
            vec![0, 0, 0]
        );
    }

    #[test]
    fn rejects_cycle_and_oob() {
        assert!(matches!(
            assign_layers_network_simplex(2, &[(0, 1), (1, 0)]),
            Err(CoreError::GraphHasCycle)
        ));
        assert!(matches!(
            assign_layers_network_simplex(2, &[(0, 2)]),
            Err(CoreError::InvalidEdgeEndpoint { .. })
        ));
    }

    #[test]
    fn minimizes_span_on_diamond_with_parallel_edges() {
        let edges = [(0, 1), (0, 2), (1, 3), (2, 3), (0, 3)];
        let ranks = assign_layers_network_simplex(4, &edges).unwrap();
        assert_eq!(ranks, vec![0, 1, 1, 2]);
        let span_sum: usize = edges.iter().map(|&(u, v)| ranks[v] - ranks[u]).sum();
        assert_eq!(span_sum, 6);
    }

    #[test]
    fn aligns_multiple_components_to_outermost() {
        let edges = [(0, 1), (1, 2), (3, 4)];
        let ranks = assign_layers_network_simplex(5, &edges).unwrap();
        assert_eq!(ranks, vec![0, 1, 2, 1, 2]);
    }

    #[test]
    fn balances_equal_weight_middle_node() {
        // 0->1->3 and 0->2->3; plus extra chain 0->4->5->3 forces rank[3]=3 so nodes 1,2 can sit on 1 or 2.
        let edges = [(0, 1), (1, 3), (0, 2), (2, 3), (0, 4), (4, 5), (5, 3)];
        let ranks = assign_layers_network_simplex(6, &edges).unwrap();
        assert_eq!(ranks[0], 0);
        assert_eq!(ranks[3], 3);
        assert!(ranks[1] >= 1 && ranks[1] <= 2);
        assert!(ranks[2] >= 1 && ranks[2] <= 2);
        // Node 1 shifts to layer 2 (2/2 vs 1/3), then node 2 stays on layer 1 (1/2 vs 2/3).
        assert_eq!(ranks[1], 2);
        assert_eq!(ranks[2], 1);
    }
}
