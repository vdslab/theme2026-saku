//! Cyclic coordinate assignment (Bachmaier et al., 2012: Algorithms 1–8).
//!
//! Mirrors `src/cylindrical_layout/coordinate_assignment.py`.

use std::collections::{HashSet, VecDeque};

use crate::error::CylindricalError;
use crate::subdivision::ProperCyclicGraph;

const COORDINATE_TOL: f64 = 1e-9;

/// Output coordinates in the left-to-right 2D cylindrical unrolling.
#[derive(Debug, Clone, PartialEq)]
pub struct CylindricalCoordinates {
    /// `(x, y)` coordinate for each original and dummy vertex.
    pub positions: Vec<(f64, f64)>,
    /// Number of cyclic layers `k`.
    pub layer_count: usize,
    /// Minimum y coordinate across all vertices.
    pub min_y: f64,
    /// Maximum y coordinate across all vertices.
    pub max_y: f64,
    /// Y coordinates of vertices in layer 0 (duplicated on the right seam when drawing).
    pub duplicated_first_layer_y: Vec<(usize, f64)>,
    /// Maximum number of complex SCCs encountered across the 4 direction runs.
    pub complex_scc_count: usize,
    /// Number of direction runs that required skewing.
    pub skewed_runs: usize,
}

struct RunGraph {
    total_nodes: usize,
    original_count: usize,
    layer_count: usize,
    order: Vec<Vec<usize>>,
    node_layer: Vec<usize>,
    node_pos: Vec<usize>,
    upper_neighbors: Vec<Vec<usize>>,
}

impl RunGraph {
    fn is_dummy(&self, node: usize) -> bool {
        node >= self.original_count
    }

    fn is_inner(&self, u: usize, v: usize) -> bool {
        self.is_dummy(u) && self.is_dummy(v)
    }
}

fn make_run_graph(
    graph: &ProperCyclicGraph,
    order: &[Vec<usize>],
    flip_horizontal: bool,
    flip_vertical: bool,
) -> RunGraph {
    let k = graph.layer_count;
    let mut new_order = vec![Vec::new(); k];
    let mut node_layer = vec![0usize; graph.total_nodes];
    let mut node_pos = vec![0usize; graph.total_nodes];

    for (layer, nodes_in_layer) in order.iter().enumerate() {
        let target_layer = if flip_vertical { k - 1 - layer } else { layer };
        let mut list = nodes_in_layer.clone();
        if flip_horizontal {
            list.reverse();
        }
        for (pos, &v) in list.iter().enumerate() {
            node_layer[v] = target_layer;
            node_pos[v] = pos;
        }
        new_order[target_layer] = list;
    }

    let mut upper_neighbors = vec![Vec::new(); graph.total_nodes];
    for &(u, v) in &graph.segments {
        let (src, dst) = if flip_vertical { (v, u) } else { (u, v) };
        upper_neighbors[dst].push(src);
    }
    for nbs in &mut upper_neighbors {
        nbs.sort_by_key(|&u| node_pos[u]);
    }

    RunGraph {
        total_nodes: graph.total_nodes,
        original_count: graph.original_count,
        layer_count: k,
        order: new_order,
        node_layer,
        node_pos,
        upper_neighbors,
    }
}

type BlockLinks = (
    Vec<Option<usize>>,
    Vec<Option<usize>>,
    Vec<Option<usize>>,
    Vec<Option<usize>>,
);

fn build_cyclic_block_graph(rg: &RunGraph) -> BlockLinks {
    let n = rg.total_nodes;
    let mut up = vec![None; n];
    let mut down = vec![None; n];
    let mut left = vec![None; n];
    let mut right = vec![None; n];
    let mut marked: HashSet<(usize, usize)> = HashSet::new();
    let k = rg.layer_count;

    for i in 0..k {
        let j = (i + 1) % k;
        let upper_layer = &rg.order[i];
        let lower_layer = &rg.order[j];
        if lower_layer.is_empty() {
            continue;
        }

        // Type-1 conflict marking (Algorithm 2, lines 5-18).
        let mut k0 = 0usize;
        let mut left_idx = 0usize;
        let upper_last = upper_layer.len().saturating_sub(1);
        for (c, &vc) in lower_layer.iter().enumerate() {
            let mut inner_pred = None;
            if rg.is_dummy(vc) {
                for &cand_u in &rg.upper_neighbors[vc] {
                    if rg.is_dummy(cand_u) {
                        inner_pred = Some(cand_u);
                        break;
                    }
                }
            }
            if c == lower_layer.len() - 1 || inner_pred.is_some() {
                let k1 = inner_pred.map_or(upper_last, |p| rg.node_pos[p]);
                while left_idx <= c {
                    let vl = lower_layer[left_idx];
                    for &vk in &rg.upper_neighbors[vl] {
                        if rg.is_inner(vk, vl) {
                            continue;
                        }
                        let pk = rg.node_pos[vk];
                        if pk < k0 || pk > k1 {
                            marked.insert((vk, vl));
                        }
                    }
                    left_idx += 1;
                }
                if inner_pred.is_some() {
                    k0 = k1;
                }
            }
        }

        // Block edges and median alignment (Algorithm 2, lines 19-28).
        let mut r: isize = -1;
        for (c, &vc) in lower_layer.iter().enumerate() {
            if c + 1 < lower_layer.len() {
                let nxt = lower_layer[c + 1];
                right[vc] = Some(nxt);
                left[nxt] = Some(vc);
            }
            let preds = &rg.upper_neighbors[vc];
            let d = preds.len();
            if d == 0 {
                continue;
            }
            let medians = [(d - 1) / 2, d / 2];
            for m in medians {
                if up[vc].is_some() {
                    break;
                }
                let um = preds[m];
                if !marked.contains(&(um, vc)) && r < rg.node_pos[um] as isize && down[um].is_none()
                {
                    up[vc] = Some(um);
                    down[um] = Some(vc);
                    r = rg.node_pos[um] as isize;
                }
            }
        }
    }

    (up, down, left, right)
}

fn normalize_blocks(rg: &RunGraph, up: &mut [Option<usize>], down: &mut [Option<usize>]) {
    let k = rg.layer_count;
    let mut visited = vec![false; rg.total_nodes];

    for start in 0..rg.total_nodes {
        if visited[start] {
            continue;
        }
        let mut cur = start;
        let mut seen_local = Vec::new();
        let mut seen_set = HashSet::new();
        let mut is_closed = false;
        loop {
            if !seen_set.insert(cur) {
                is_closed = true;
                break;
            }
            seen_local.push(cur);
            match up[cur] {
                Some(prv) => cur = prv,
                None => break,
            }
        }

        if is_closed {
            let cycle_start = seen_local
                .iter()
                .position(|&x| x == cur)
                .expect("closed cycle must contain cur");
            let cycle = &seen_local[cycle_start..];
            let mut cut_done = false;
            for idx in 0..cycle.len() {
                let v = cycle[idx];
                let u = cycle[(idx + 1) % cycle.len()];
                if !rg.is_inner(u, v) {
                    down[u] = None;
                    up[v] = None;
                    cut_done = true;
                    break;
                }
            }
            if !cut_done {
                let v = cycle[0];
                let u = cycle[1 % cycle.len()];
                down[u] = None;
                up[v] = None;
            }
        }

        let top = cur;
        let mut trace = Some(top);
        let mut last_outer_src: Option<usize> = None;
        let mut last_outer_w = 0usize;
        let mut w = 0usize;
        while let Some(node) = trace {
            visited[node] = true;
            let Some(nxt) = down[node] else {
                break;
            };
            w += 1;
            if !rg.is_inner(node, nxt) {
                last_outer_src = Some(node);
                last_outer_w = w;
            }
            if w == k
                && let Some(src) = last_outer_src
                && let Some(cut_dst) = down[src]
            {
                down[src] = None;
                up[cut_dst] = None;
                w -= last_outer_w;
                last_outer_src = None;
                last_outer_w = 0;
            }
            trace = Some(nxt);
        }
    }
}

fn compute_blocks(
    nodes: &[usize],
    up: &[Option<usize>],
    down: &[Option<usize>],
) -> (Vec<Vec<usize>>, Vec<usize>) {
    let max_node = nodes.iter().copied().max().unwrap_or(0);
    let mut blocks = Vec::new();
    let mut block_of = vec![0usize; max_node + 1];
    for &v in nodes {
        if up[v].is_some() {
            continue;
        }
        let b_id = blocks.len();
        let mut block = Vec::new();
        let mut cur = Some(v);
        while let Some(node) = cur {
            block.push(node);
            block_of[node] = b_id;
            cur = down[node];
        }
        blocks.push(block);
    }
    (blocks, block_of)
}

fn compute_sccs(
    n: usize,
    up: &[Option<usize>],
    down: &[Option<usize>],
    right: &[Option<usize>],
) -> (Vec<Vec<usize>>, Vec<usize>) {
    let mut adj = vec![Vec::with_capacity(3); n];
    for v in 0..n {
        if let Some(u) = up[v] {
            adj[v].push(u);
        }
        if let Some(d) = down[v] {
            adj[v].push(d);
        }
        if let Some(r) = right[v] {
            adj[v].push(r);
        }
    }

    let mut next_idx = 0usize;
    let mut indices = vec![usize::MAX; n];
    let mut lowlink = vec![0usize; n];
    let mut on_stack = vec![false; n];
    let mut tarjan_stack = Vec::new();
    let mut sccs = Vec::new();
    let mut scc_of = vec![0usize; n];
    let mut call_stack: Vec<(usize, usize)> = Vec::new();

    for start in 0..n {
        if indices[start] != usize::MAX {
            continue;
        }
        indices[start] = next_idx;
        lowlink[start] = next_idx;
        next_idx += 1;
        tarjan_stack.push(start);
        on_stack[start] = true;
        call_stack.push((start, 0));

        while let Some((v, nb_idx)) = call_stack.pop() {
            if nb_idx < adj[v].len() {
                call_stack.push((v, nb_idx + 1));
                let w = adj[v][nb_idx];
                if indices[w] == usize::MAX {
                    indices[w] = next_idx;
                    lowlink[w] = next_idx;
                    next_idx += 1;
                    tarjan_stack.push(w);
                    on_stack[w] = true;
                    call_stack.push((w, 0));
                } else if on_stack[w] && indices[w] < lowlink[v] {
                    lowlink[v] = indices[w];
                }
            } else {
                if lowlink[v] == indices[v] {
                    let scc_id = sccs.len();
                    let mut comp = Vec::new();
                    while let Some(w) = tarjan_stack.pop() {
                        on_stack[w] = false;
                        scc_of[w] = scc_id;
                        comp.push(w);
                        if w == v {
                            break;
                        }
                    }
                    sccs.push(comp);
                }
                if let Some(&(parent, _)) = call_stack.last() {
                    lowlink[parent] = lowlink[parent].min(lowlink[v]);
                }
            }
        }
    }

    (sccs, scc_of)
}

fn scc_winding(
    comp: &[usize],
    comp_set: &HashSet<usize>,
    up: &[Option<usize>],
    down: &[Option<usize>],
    right: &[Option<usize>],
) -> Result<isize, CylindricalError> {
    let max_node = comp.iter().copied().max().unwrap_or(0);
    let mut parent: Vec<Option<(usize, isize)>> = vec![None; max_node + 1];
    let mut visited = vec![false; max_node + 1];
    let mut queue = VecDeque::new();

    for &a in comp {
        let Some(b) = right[a] else {
            continue;
        };
        if !comp_set.contains(&b) {
            continue;
        }
        for &v in comp {
            visited[v] = false;
            parent[v] = None;
        }
        visited[b] = true;
        queue.clear();
        queue.push_back(b);
        let mut found = false;
        while let Some(cur) = queue.pop_front() {
            if cur == a {
                found = true;
                break;
            }
            for (cand, dl) in [
                (down[cur], 1isize),
                (up[cur], -1isize),
                (right[cur], 0isize),
            ] {
                if let Some(nxt) = cand
                    && comp_set.contains(&nxt)
                    && !visited[nxt]
                {
                    visited[nxt] = true;
                    parent[nxt] = Some((cur, dl));
                    queue.push_back(nxt);
                }
            }
        }
        if found {
            let mut total = 0isize;
            let mut cur_n = a;
            while cur_n != b {
                let Some((prev_n, dl)) = parent[cur_n] else {
                    return Err(CylindricalError::AlgorithmInvariant(
                        "broken parent chain in scc_winding".into(),
                    ));
                };
                total += dl;
                cur_n = prev_n;
            }
            if total == 0 {
                return Err(CylindricalError::AlgorithmInvariant(
                    "found a ring with zero winding inside complex SCC".into(),
                ));
            }
            return Ok(if total > 0 { 1 } else { -1 });
        }
    }

    Err(CylindricalError::AlgorithmInvariant(
        "could not locate a simple ring inside complex SCC".into(),
    ))
}

fn compact_and_skew_complex_scc(
    comp: &[usize],
    rg: &RunGraph,
    up: &[Option<usize>],
    down: &[Option<usize>],
    left: &[Option<usize>],
    right: &[Option<usize>],
) -> Result<Vec<(usize, f64)>, CylindricalError> {
    let k = rg.layer_count;
    let comp_set: HashSet<usize> = comp.iter().copied().collect();
    let wind = scc_winding(comp, &comp_set, up, down, right)?;
    let flip = wind < 0;

    let n = rg.total_nodes;
    let mut s_up = vec![None; n];
    let mut s_down = vec![None; n];
    let mut s_left = vec![None; n];
    let mut s_right = vec![None; n];
    let mut s_layer = vec![0isize; n];

    for &v in comp {
        if flip {
            s_up[v] = down[v].filter(|x| comp_set.contains(x));
            s_down[v] = up[v].filter(|x| comp_set.contains(x));
            s_layer[v] = (k - 1 - rg.node_layer[v]) as isize;
        } else {
            s_up[v] = up[v].filter(|x| comp_set.contains(x));
            s_down[v] = down[v].filter(|x| comp_set.contains(x));
            s_layer[v] = rg.node_layer[v] as isize;
        }
        s_left[v] = left[v].filter(|x| comp_set.contains(x));
        s_right[v] = right[v].filter(|x| comp_set.contains(x));
    }

    // Algorithm 4, line 1: leftmost block bottom inside the SCC.
    let Some(&start_v) = comp
        .iter()
        .find(|&&v| s_left[v].is_none() && s_down[v].is_none())
    else {
        return Err(CylindricalError::AlgorithmInvariant(
            "complex SCC violates Lemma 4 (no leftmost block bottom)".into(),
        ));
    };

    // Algorithm 4, lines 2-12: cut path.
    let mut cut_edges = Vec::new();
    let mut cur = Some(start_v);
    let mut steps = 0usize;
    while let Some(node) = cur {
        steps += 1;
        if steps > comp.len() + 2 {
            return Err(CylindricalError::AlgorithmInvariant(
                "cutSCC path did not terminate".into(),
            ));
        }
        if let Some(u) = s_up[node] {
            if let Some(lu) = s_left[u] {
                s_left[u] = None;
                s_right[lu] = None;
                cut_edges.push((lu, u));
            }
            cur = Some(u);
        } else {
            cur = s_right[node];
        }
    }

    // Algorithm 4, lines 13-30: non-periodic unfolded layer assignment via BFS.
    let mut unfolded_layer: Vec<Option<isize>> = vec![None; n];
    unfolded_layer[start_v] = Some(s_layer[start_v]);
    let mut queue = VecDeque::new();
    queue.push_back(start_v);
    let mut visited_count = 1usize;

    while let Some(u) = queue.pop_front() {
        let lu_val = unfolded_layer[u].expect("queued node has unfolded layer");
        for (nb_opt, delta) in [
            (s_left[u], 0isize),
            (s_right[u], 0isize),
            (s_up[u], -1isize),
            (s_down[u], 1isize),
        ] {
            if let Some(nb) = nb_opt
                && unfolded_layer[nb].is_none()
            {
                unfolded_layer[nb] = Some(lu_val + delta);
                visited_count += 1;
                queue.push_back(nb);
            }
        }
    }
    if visited_count != comp.len() {
        return Err(CylindricalError::AlgorithmInvariant(
            "cutSCC disconnected the strongly connected component".into(),
        ));
    }

    // Block DAG topological sort.
    let (blocks, block_of) = compute_blocks(comp, &s_up, &s_down);
    let b_count = blocks.len();
    let mut b_out: Vec<HashSet<usize>> = vec![HashSet::new(); b_count];
    let mut indeg = vec![0usize; b_count];
    for &u in comp {
        if let Some(ru) = s_right[u] {
            let bu = block_of[u];
            let bv = block_of[ru];
            if bu != bv && b_out[bu].insert(bv) {
                indeg[bv] += 1;
            }
        }
    }

    let mut topo = Vec::with_capacity(b_count);
    let mut q_b: VecDeque<usize> = (0..b_count).filter(|&b| indeg[b] == 0).collect();
    while let Some(b) = q_b.pop_front() {
        topo.push(b);
        for &nxt_b in &b_out[b] {
            indeg[nxt_b] -= 1;
            if indeg[nxt_b] == 0 {
                q_b.push_back(nxt_b);
            }
        }
    }
    if topo.len() != b_count {
        return Err(CylindricalError::AlgorithmInvariant(
            "block graph remained cyclic after cutSCC".into(),
        ));
    }

    // Algorithm 5: compactBlocks.
    let l_min = comp
        .iter()
        .map(|&v| unfolded_layer[v].expect("assigned"))
        .min()
        .unwrap_or(0);
    let l_max = comp
        .iter()
        .map(|&v| unfolded_layer[v].expect("assigned"))
        .max()
        .unwrap_or(0);
    let span = usize::try_from(l_max - l_min + 1).expect("non-negative span");
    let mut x_last = vec![-1.0_f64; span];
    let mut x_prime = vec![0.0_f64; n];

    for &b in &topo {
        let mut max_last = f64::NEG_INFINITY;
        for &v in &blocks[b] {
            let lv = (unfolded_layer[v].expect("assigned") - l_min) as usize;
            if x_last[lv] > max_last {
                max_last = x_last[lv];
            }
        }
        let pos_val = max_last + 1.0;
        for &v in &blocks[b] {
            x_prime[v] = pos_val;
            let lv = (unfolded_layer[v].expect("assigned") - l_min) as usize;
            x_last[lv] = pos_val;
        }
    }

    let mut x_right = vec![f64::INFINITY; span];
    for &b in topo.iter().rev() {
        if !b_out[b].is_empty() {
            let mut min_r = f64::INFINITY;
            let mut has_out = false;
            for &v in &blocks[b] {
                if s_right[v].is_some() {
                    has_out = true;
                    let lv = (unfolded_layer[v].expect("assigned") - l_min) as usize;
                    if x_right[lv] < min_r {
                        min_r = x_right[lv];
                    }
                }
            }
            if has_out && min_r.is_finite() {
                let pos_val = min_r - 1.0;
                for &v in &blocks[b] {
                    x_prime[v] = pos_val;
                }
            }
        }
        for &v in &blocks[b] {
            let lv = (unfolded_layer[v].expect("assigned") - l_min) as usize;
            if x_prime[v] < x_right[lv] {
                x_right[lv] = x_prime[v];
            }
        }
    }

    let mut width_s = cut_edges
        .iter()
        .map(|&(u, v)| x_prime[u] - x_prime[v] + 1.0)
        .fold(f64::NEG_INFINITY, f64::max);
    if !width_s.is_finite() || width_s <= 0.0 {
        width_s = 1.0;
    }

    // Algorithm 6: skew.
    let inv_slope = width_s / k as f64;
    Ok(comp
        .iter()
        .map(|&v| {
            let lv = unfolded_layer[v].expect("assigned") as f64;
            (v, x_prime[v] - inv_slope * lv)
        })
        .collect())
}

fn compact_sccs(
    rg: &RunGraph,
    sccs: &[Vec<usize>],
    scc_of: &[usize],
    right: &[Option<usize>],
    x_local: &[f64],
) -> Result<Vec<f64>, CylindricalError> {
    let k = rg.layer_count;
    let s_count = sccs.len();
    let mut s_out: Vec<HashSet<usize>> = vec![HashSet::new(); s_count];
    let mut indeg = vec![0usize; s_count];
    for u in 0..rg.total_nodes {
        if let Some(ru) = right[u] {
            let su = scc_of[u];
            let sv = scc_of[ru];
            if su != sv && s_out[su].insert(sv) {
                indeg[sv] += 1;
            }
        }
    }

    let mut topo = Vec::with_capacity(s_count);
    let mut q: VecDeque<usize> = (0..s_count).filter(|&s| indeg[s] == 0).collect();
    while let Some(s) = q.pop_front() {
        topo.push(s);
        for &nxt in &s_out[s] {
            indeg[nxt] -= 1;
            if indeg[nxt] == 0 {
                q.push_back(nxt);
            }
        }
    }
    if topo.len() != s_count {
        return Err(CylindricalError::AlgorithmInvariant(
            "SCC graph is not acyclic".into(),
        ));
    }

    let mut x_left = vec![-1.0_f64; k];
    let mut x_global = vec![0.0_f64; rg.total_nodes];
    for &s in &topo {
        let comp = &sccs[s];
        let dx = comp
            .iter()
            .map(|&v| x_local[v] - x_left[rg.node_layer[v]])
            .fold(f64::INFINITY, f64::min);
        for &v in comp {
            let xv = x_local[v] - dx + 1.0;
            x_global[v] = xv;
            let lv = rg.node_layer[v];
            if xv > x_left[lv] {
                x_left[lv] = xv;
            }
        }
    }

    let mut x_right = vec![f64::INFINITY; k];
    for &s in topo.iter().rev() {
        let comp = &sccs[s];
        if !s_out[s].is_empty() {
            let dx = comp
                .iter()
                .map(|&v| x_right[rg.node_layer[v]] - x_global[v])
                .fold(f64::INFINITY, f64::min);
            if dx.is_finite() {
                for &v in comp {
                    x_global[v] += dx - 1.0;
                }
            }
        }
        for &v in comp {
            let lv = rg.node_layer[v];
            if x_global[v] < x_right[lv] {
                x_right[lv] = x_global[v];
            }
        }
    }

    Ok(x_global)
}

fn run_single_direction(
    graph: &ProperCyclicGraph,
    order: &[Vec<usize>],
    flip_horizontal: bool,
    flip_vertical: bool,
) -> Result<(Vec<f64>, usize), CylindricalError> {
    let rg = make_run_graph(graph, order, flip_horizontal, flip_vertical);
    let (mut up, mut down, left, right) = build_cyclic_block_graph(&rg);
    normalize_blocks(&rg, &mut up, &mut down);
    let (sccs, scc_of) = compute_sccs(rg.total_nodes, &up, &down, &right);

    let mut x_local = vec![0.0_f64; rg.total_nodes];
    let mut complex_count = 0usize;
    for comp in &sccs {
        if comp.len() == 1 {
            x_local[comp[0]] = 0.0;
            continue;
        }
        let comp_set: HashSet<usize> = comp.iter().copied().collect();
        let is_single_block = comp
            .iter()
            .all(|&v| right[v].is_none_or(|rv| !comp_set.contains(&rv)));
        if is_single_block {
            for &v in comp {
                x_local[v] = 0.0;
            }
        } else {
            complex_count += 1;
            for (v, val) in compact_and_skew_complex_scc(comp, &rg, &up, &down, &left, &right)? {
                x_local[v] = val;
            }
        }
    }

    let mut x_global = compact_sccs(&rg, &sccs, &scc_of, &right, &x_local)?;
    if flip_horizontal {
        for v in &mut x_global {
            *v = -*v;
        }
    }
    Ok((x_global, complex_count))
}

/// Assign 2D coordinates by averaging four cyclic Brandes--Köpf runs (Algorithms 1 & 8).
///
/// # Errors
///
/// Returns [`CylindricalError::AlgorithmInvariant`] if any cyclic SCC invariant or minimum
/// layer spacing constraint is violated.
pub fn assign_coordinates(
    graph: &ProperCyclicGraph,
    order: &[Vec<usize>],
    layer_gap: f64,
    min_node_gap: f64,
) -> Result<CylindricalCoordinates, CylindricalError> {
    let k = graph.layer_count;
    if graph.total_nodes == 0 {
        return Ok(CylindricalCoordinates {
            positions: Vec::new(),
            layer_count: k,
            min_y: 0.0,
            max_y: 0.0,
            duplicated_first_layer_y: Vec::new(),
            complex_scc_count: 0,
            skewed_runs: 0,
        });
    }

    if k == 1 {
        let mut positions = vec![(0.0, 0.0); graph.total_nodes];
        let mut duplicated = Vec::with_capacity(order[0].len());
        for (idx, &v) in order[0].iter().enumerate() {
            let y = idx as f64 * min_node_gap;
            positions[v] = (0.0, y);
            duplicated.push((v, y));
        }
        let max_y = order[0].len().saturating_sub(1) as f64 * min_node_gap;
        return Ok(CylindricalCoordinates {
            positions,
            layer_count: k,
            min_y: 0.0,
            max_y,
            duplicated_first_layer_y: duplicated,
            complex_scc_count: 0,
            skewed_runs: 0,
        });
    }

    let mut runs = Vec::with_capacity(4);
    let mut max_complex_sccs = 0usize;
    let mut skewed_runs = 0usize;
    for flip_h in [false, true] {
        for flip_v in [false, true] {
            let (coords, c_count) = run_single_direction(graph, order, flip_h, flip_v)?;
            runs.push(coords);
            if c_count > 0 {
                skewed_runs += 1;
            }
            if c_count > max_complex_sccs {
                max_complex_sccs = c_count;
            }
        }
    }

    let avg_p: Vec<f64> = (0..graph.total_nodes)
        .map(|v| (runs[0][v] + runs[1][v] + runs[2][v] + runs[3][v]) * 0.25)
        .collect();
    let min_p = avg_p.iter().copied().fold(f64::INFINITY, f64::min);
    let positions: Vec<(f64, f64)> = (0..graph.total_nodes)
        .map(|v| {
            (
                graph.node_to_layer[v] as f64 * layer_gap,
                (avg_p[v] - min_p) * min_node_gap,
            )
        })
        .collect();

    for (layer, nodes_in_layer) in order.iter().enumerate() {
        for pair in nodes_in_layer.windows(2) {
            let a = pair[0];
            let b = pair[1];
            let gap = positions[b].1 - positions[a].1;
            if gap < min_node_gap - COORDINATE_TOL {
                return Err(CylindricalError::AlgorithmInvariant(format!(
                    "layer {layer} violates minimum spacing: {a} -> {b} gap={gap}"
                )));
            }
        }
    }

    let min_y = positions.iter().map(|p| p.1).fold(f64::INFINITY, f64::min);
    let max_y = positions
        .iter()
        .map(|p| p.1)
        .fold(f64::NEG_INFINITY, f64::max);
    let duplicated_first_layer_y = order[0].iter().map(|&v| (v, positions[v].1)).collect();

    Ok(CylindricalCoordinates {
        positions,
        layer_count: k,
        min_y,
        max_y,
        duplicated_first_layer_y,
        complex_scc_count: max_complex_sccs,
        skewed_runs,
    })
}
