//! Global sifting with Bachmaier et al. (2011) §5.4 monotonic parting scan.
//!
//! Mirrors `torus_layout.crossing.paper_sifting` with `optimize_work = true`.

use std::collections::{HashMap, HashSet};

use serde::{Deserialize, Serialize};

use crate::crossing::crossings::{count_all_crossings, integer_pair_terms, pair_cross_integer};
use crate::error::ToroidalError;
use crate::subdivision::{SubdividedGraph, build_dummy_blocks};

/// Execution counters matching Python's `Paper54Stats`.
#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct Paper54Stats {
    /// Number of completed sifting rounds.
    pub rounds_completed: usize,
    /// Number of adjacent block swaps executed.
    pub swap_steps: usize,
    /// Number of wrap-around moves from end to front executed.
    pub wrap_steps: usize,
    /// Number of parting frontier evaluations tested.
    pub parting_tests: usize,
    /// Number of parting winding advances applied.
    pub parting_advances: usize,
    /// Number of edge-pair crossing evaluations performed.
    pub edge_pair_evals: usize,
    /// Total crossing count recorded at the end of each round.
    pub round_crossings: Vec<usize>,
}

#[derive(Debug, Clone, Copy)]
struct FrontierEntry {
    edge_id: usize,
    delta: i64,
}

#[derive(Debug, Clone, Copy)]
struct StripFrontiers {
    neg: Option<FrontierEntry>,
    pos: Option<FrontierEntry>,
}

impl StripFrontiers {
    fn empty() -> Self {
        Self {
            neg: None,
            pos: None,
        }
    }

    fn is_empty(self) -> bool {
        self.neg.is_none() && self.pos.is_none()
    }

    fn get(self, change: i32) -> Option<FrontierEntry> {
        if change < 0 { self.neg } else { self.pos }
    }

    fn set(&mut self, change: i32, entry: Option<FrontierEntry>) {
        if change < 0 {
            self.neg = entry;
        } else {
            self.pos = entry;
        }
    }
}

struct Paper54State<'a> {
    sub: &'a SubdividedGraph,
    m: usize,
    order: Vec<Vec<usize>>,
    pos: Vec<usize>,
    winding: Vec<i32>,
    sequence: Vec<usize>,
    block_layers: Vec<Vec<(usize, usize)>>,
    block_layer_node: Vec<Vec<Option<usize>>>,
    strips: Vec<Vec<usize>>,
    block_strip_edges: Vec<Vec<Vec<usize>>>,
    block_in_outer: Vec<Vec<Vec<usize>>>,
    block_out_outer: Vec<Vec<Vec<usize>>>,
    edge_multiplicity: Vec<i64>,
    stats: Paper54Stats,
}

impl<'a> Paper54State<'a> {
    fn count_pair(&mut self, e1: usize, e2: usize) -> i64 {
        self.stats.edge_pair_evals += 1;
        let (u1, v1) = self.sub.edges[e1];
        let (u2, v2) = self.sub.edges[e2];
        pair_cross_integer(
            self.pos[u1],
            self.pos[v1],
            self.winding[e1],
            self.pos[u2],
            self.pos[v2],
            self.winding[e2],
        )
    }

    #[allow(clippy::too_many_arguments)]
    fn parting_pair_delta(
        &mut self,
        p0: usize,
        p1: usize,
        w_e: i32,
        change: i32,
        q0: usize,
        q1: usize,
        w_f: i32,
    ) -> i64 {
        self.stats.edge_pair_evals += 2;
        let (shift, correction) = integer_pair_terms(p0, p1, q0, q1);
        let center = 2 * i64::from(w_f - w_e) + shift;
        let after = ((center - 2 * i64::from(change)).abs() + correction)
            .div_euclid(2)
            .max(0);
        let before = (center.abs() + correction).div_euclid(2).max(0);
        after - before
    }

    fn parting_delta(&mut self, edge_id: usize, change: i32, strip_idx: usize) -> i64 {
        let e = self.sub.edges[edge_id];
        let (p0, p1, w) = (self.pos[e.0], self.pos[e.1], self.winding[edge_id]);
        let mut delta = 0i64;
        for idx in 0..self.strips[strip_idx].len() {
            let other_id = self.strips[strip_idx][idx];
            let other = self.sub.edges[other_id];
            if other != e {
                delta += self.parting_pair_delta(
                    p0,
                    p1,
                    w,
                    change,
                    self.pos[other.0],
                    self.pos[other.1],
                    self.winding[other_id],
                );
            }
        }
        delta
    }

    fn parting_delta_subset(&mut self, edge_id: usize, change: i32, subset: &[usize]) -> i64 {
        let e = self.sub.edges[edge_id];
        let (p0, p1, w) = (self.pos[e.0], self.pos[e.1], self.winding[edge_id]);
        let mut delta = 0i64;
        for &other_id in subset {
            let other = self.sub.edges[other_id];
            if other != e {
                delta += self.parting_pair_delta(
                    p0,
                    p1,
                    w,
                    change,
                    self.pos[other.0],
                    self.pos[other.1],
                    self.winding[other_id],
                );
            }
        }
        delta
    }

    fn parting_frontier(
        &mut self,
        strip_idx: usize,
        change: i32,
        incident: &[usize],
        ptr: usize,
    ) -> Option<FrontierEntry> {
        let len = incident.len();
        if ptr < 3 * len {
            let edge_id = incident[ptr % len];
            if change * self.winding[edge_id] < 1 {
                let delta = self.parting_delta(edge_id, change, strip_idx);
                return Some(FrontierEntry { edge_id, delta });
            }
        }
        None
    }

    fn block_affected_crossings(&mut self, block: usize) -> i64 {
        let mut total = 0i64;
        for strip_idx in 0..self.m {
            let inc = self.block_strip_edges[block][strip_idx].clone();
            if inc.is_empty() {
                continue;
            }
            let inc_pairs: HashSet<(usize, usize)> =
                inc.iter().map(|&eid| self.sub.edges[eid]).collect();
            let others: Vec<usize> = self.strips[strip_idx]
                .iter()
                .copied()
                .filter(|&eid| !inc_pairs.contains(&self.sub.edges[eid]))
                .collect();
            for &e1 in &inc {
                for &e2 in &others {
                    total += self.count_pair(e1, e2);
                }
            }
            for i in 0..inc.len() {
                for &e2 in &inc[i + 1..] {
                    total += self.count_pair(inc[i], e2);
                }
            }
        }
        total
    }

    fn swap_blocks(
        &mut self,
        b1: usize,
        b2: usize,
        mut active: Option<&mut [StripFrontiers]>,
    ) -> (i64, Vec<usize>) {
        let mut shared = Vec::new();
        for &(layer, n1) in &self.block_layers[b1] {
            if let Some(n2) = self.block_layer_node[b2][layer] {
                shared.push((layer, n1, n2));
            }
        }
        if shared.is_empty() {
            return (0, Vec::new());
        }

        let mut affected = Vec::with_capacity(shared.len() * 2);
        for &(layer, _, _) in &shared {
            let prev = (layer + self.m - 1) % self.m;
            if !affected.contains(&prev) {
                affected.push(prev);
            }
            if !affected.contains(&layer) {
                affected.push(layer);
            }
        }

        let mut delta = 0i64;
        for &strip_idx in &affected {
            let e1s = self.block_strip_edges[b1][strip_idx].clone();
            let e2s = self.block_strip_edges[b2][strip_idx].clone();
            if !e1s.is_empty() && !e2s.is_empty() {
                for &e1 in &e1s {
                    for &e2 in &e2s {
                        if self.sub.edges[e1] != self.sub.edges[e2] {
                            delta -= self.count_pair(e1, e2);
                        }
                    }
                }
                if let Some(ref mut act) = active {
                    let f = act[strip_idx];
                    if !f.is_empty() {
                        if let Some(entry) = f.neg {
                            let d = self.parting_delta_subset(entry.edge_id, -1, &e2s);
                            act[strip_idx].neg = Some(FrontierEntry {
                                edge_id: entry.edge_id,
                                delta: entry.delta - d,
                            });
                        }
                        if let Some(entry) = f.pos {
                            let d = self.parting_delta_subset(entry.edge_id, 1, &e2s);
                            act[strip_idx].pos = Some(FrontierEntry {
                                edge_id: entry.edge_id,
                                delta: entry.delta - d,
                            });
                        }
                    }
                }
            }
        }

        for &(layer, n1, n2) in &shared {
            let i1 = self.pos[n1];
            let i2 = self.pos[n2];
            self.order[layer].swap(i1, i2);
            self.pos[n1] = i2;
            self.pos[n2] = i1;
        }

        for &strip_idx in &affected {
            let e1s = self.block_strip_edges[b1][strip_idx].clone();
            let e2s = self.block_strip_edges[b2][strip_idx].clone();
            if !e1s.is_empty() && !e2s.is_empty() {
                for &e1 in &e1s {
                    for &e2 in &e2s {
                        if self.sub.edges[e1] != self.sub.edges[e2] {
                            delta += self.count_pair(e1, e2);
                        }
                    }
                }
                if let Some(ref mut act) = active {
                    let f = act[strip_idx];
                    if !f.is_empty() {
                        if let Some(entry) = f.neg {
                            let d = self.parting_delta_subset(entry.edge_id, -1, &e2s);
                            act[strip_idx].neg = Some(FrontierEntry {
                                edge_id: entry.edge_id,
                                delta: entry.delta + d,
                            });
                        }
                        if let Some(entry) = f.pos {
                            let d = self.parting_delta_subset(entry.edge_id, 1, &e2s);
                            act[strip_idx].pos = Some(FrontierEntry {
                                edge_id: entry.edge_id,
                                delta: entry.delta + d,
                            });
                        }
                    }
                }
            }
        }

        (delta, affected)
    }

    fn move_block_to_front_wrap(&mut self, block: usize) -> i64 {
        let mut delta = -self.block_affected_crossings(block);
        let layers_for_block = self.block_layers[block].clone();
        for (layer, node) in layers_for_block {
            let idx = self.pos[node];
            if idx != 0 {
                let removed = self.order[layer].remove(idx);
                self.order[layer].insert(0, removed);
                for (k, &n) in self.order[layer].iter().enumerate() {
                    self.pos[n] = k;
                }
            }
        }
        for strip_idx in 0..self.m {
            for &edge_id in &self.block_in_outer[block][strip_idx] {
                self.winding[edge_id] = (self.winding[edge_id] + 1).min(1);
            }
            for &edge_id in &self.block_out_outer[block][strip_idx] {
                self.winding[edge_id] = (self.winding[edge_id] - 1).max(-1);
            }
        }
        delta += self.block_affected_crossings(block);
        delta
    }

    fn move_block_to_index(&mut self, block: usize, mut cur_idx: usize, target_idx: usize) {
        while cur_idx > target_idx {
            let other = self.sequence[cur_idx - 1];
            for &(layer, n_block) in &self.block_layers[block] {
                if let Some(n_other) = self.block_layer_node[other][layer] {
                    let i1 = self.pos[n_other];
                    let i2 = self.pos[n_block];
                    self.order[layer].swap(i1, i2);
                    self.pos[n_other] = i2;
                    self.pos[n_block] = i1;
                }
            }
            self.sequence.swap(cur_idx - 1, cur_idx);
            cur_idx -= 1;
        }
        while cur_idx < target_idx {
            let other = self.sequence[cur_idx + 1];
            for &(layer, n_block) in &self.block_layers[block] {
                if let Some(n_other) = self.block_layer_node[other][layer] {
                    let i1 = self.pos[n_block];
                    let i2 = self.pos[n_other];
                    self.order[layer].swap(i1, i2);
                    self.pos[n_block] = i2;
                    self.pos[n_other] = i1;
                }
            }
            self.sequence.swap(cur_idx, cur_idx + 1);
            cur_idx += 1;
        }
    }
}

pub type SiftingOutput = (Vec<Vec<usize>>, Vec<i32>, Paper54Stats);

/// Run Bachmaier et al. (2011) §5.4 global sifting with monotonic parting scan.
///
/// Always uses `optimize_work = true`. When `allow_y_wrap = false`, performs a linear
/// scan with all vertical windings fixed at zero.
///
/// # Errors
///
/// Returns [`ToroidalError::InvalidEmbedding`] if blocks violate proper cyclic constraints.
pub fn sift_blocks_paper_54(
    sub: &SubdividedGraph,
    initial_order: &[Vec<usize>],
    rounds: usize,
    allow_y_wrap: bool,
) -> Result<SiftingOutput, ToroidalError> {
    let m = initial_order.len();
    let edge_count = sub.edges.len();
    let stats = Paper54Stats::default();
    if m < 2 {
        return Ok((initial_order.to_vec(), vec![0; edge_count], stats));
    }

    let blocks = build_dummy_blocks(sub)?;
    for block in &blocks {
        if block.len() >= m {
            return Err(ToroidalError::InvalidEmbedding(
                "global sifting requires original edge spans of at most one horizontal period"
                    .to_string(),
            ));
        }
    }

    let n_blocks = blocks.len();
    let mut node_block = vec![0usize; sub.node_count];
    for (b, nodes) in blocks.iter().enumerate() {
        for &node in nodes {
            node_block[node] = b;
        }
    }

    let mut node_layer = vec![0usize; sub.node_count];
    for (layer, nodes) in initial_order.iter().enumerate() {
        for &node in nodes {
            node_layer[node] = layer;
        }
    }

    let mut block_layers: Vec<Vec<(usize, usize)>> = Vec::with_capacity(n_blocks);
    let mut block_layer_node: Vec<Vec<Option<usize>>> = Vec::with_capacity(n_blocks);
    for nodes in &blocks {
        let mut bl = Vec::with_capacity(nodes.len());
        let mut by_layer = vec![None; m];
        for &node in nodes {
            let l = node_layer[node];
            if by_layer[l].is_some() {
                return Err(ToroidalError::InvalidEmbedding(
                    "global sifting requires at most one vertex per block in each layer"
                        .to_string(),
                ));
            }
            by_layer[l] = Some(node);
            bl.push((l, node));
        }
        block_layers.push(bl);
        block_layer_node.push(by_layer);
    }

    // Build initial block sequence in first-seen order across layers.
    let mut seen_block = vec![false; n_blocks];
    let mut sequence = Vec::with_capacity(n_blocks);
    for nodes in initial_order {
        for &node in nodes {
            let b = node_block[node];
            if !seen_block[b] {
                seen_block[b] = true;
                sequence.push(b);
            }
        }
    }

    let mut rank = vec![0usize; n_blocks];
    for (i, &b) in sequence.iter().enumerate() {
        rank[b] = i;
    }

    let order: Vec<Vec<usize>> = initial_order
        .iter()
        .map(|nodes| {
            let mut sorted = nodes.clone();
            sorted.sort_by_key(|&node| rank[node_block[node]]);
            sorted
        })
        .collect();

    let mut strips: Vec<Vec<usize>> = vec![Vec::new(); m];
    let mut assigned_edges = 0usize;
    for (edge_id, &(u, v)) in sub.edges.iter().enumerate() {
        let lu = node_layer[u];
        let lv = node_layer[v];
        if lv == (lu + 1) % m {
            strips[lu].push(edge_id);
            assigned_edges += 1;
        }
    }
    if assigned_edges != edge_count {
        return Err(ToroidalError::InvalidEmbedding(
            "global sifting requires edges between consecutive cyclic layers".to_string(),
        ));
    }

    if sequence.len() <= 1 {
        return Ok((order, vec![0; edge_count], stats));
    }

    let mut block_strip_edges: Vec<Vec<Vec<usize>>> = vec![vec![Vec::new(); m]; n_blocks];
    let mut block_in_outer: Vec<Vec<Vec<usize>>> = vec![vec![Vec::new(); m]; n_blocks];
    let mut block_out_outer: Vec<Vec<Vec<usize>>> = vec![vec![Vec::new(); m]; n_blocks];
    for (strip_idx, strip_edges) in strips.iter().enumerate() {
        for &edge_id in strip_edges {
            let (u, v) = sub.edges[edge_id];
            let bu = node_block[u];
            let bv = node_block[v];
            block_strip_edges[bu][strip_idx].push(edge_id);
            if bv != bu {
                block_strip_edges[bv][strip_idx].push(edge_id);
            }
            let is_outer = !(sub.is_dummy(u) && sub.is_dummy(v));
            if is_outer {
                block_out_outer[bu][strip_idx].push(edge_id);
                block_in_outer[bv][strip_idx].push(edge_id);
            }
        }
    }

    let mut pos = vec![0usize; sub.node_count];
    for nodes in &order {
        for (idx, &node) in nodes.iter().enumerate() {
            pos[node] = idx;
        }
    }

    let mut edge_multiplicity = vec![1i64; edge_count];
    if allow_y_wrap {
        let mut counts: HashMap<(usize, usize), i64> = HashMap::with_capacity(edge_count);
        for &e in &sub.edges {
            *counts.entry(e).or_insert(0) += 1;
        }
        for (edge_id, &e) in sub.edges.iter().enumerate() {
            edge_multiplicity[edge_id] = counts[&e];
        }
    }

    let mut total_crossings = count_all_crossings(sub, &order, &vec![0; edge_count]);
    let mut st = Paper54State {
        sub,
        m,
        order,
        pos,
        winding: vec![0; edge_count],
        sequence,
        block_layers,
        block_layer_node,
        strips,
        block_strip_edges,
        block_in_outer,
        block_out_outer,
        edge_multiplicity,
        stats,
    };

    let seq_len = st.sequence.len();
    let mut active = vec![StripFrontiers::empty(); m];

    for _round_idx in 0..rounds {
        let visits = st.sequence.clone();
        let mut improved = false;

        for block in visits {
            if st.block_strip_edges[block].iter().all(Vec::is_empty) {
                continue;
            }
            let orig_idx = st
                .sequence
                .iter()
                .position(|&b| b == block)
                .expect("block present in sequence");

            if !allow_y_wrap {
                let mut cur_delta = 0i64;
                for idx in (1..=orig_idx).rev() {
                    let other = st.sequence[idx - 1];
                    let (delta, _) = st.swap_blocks(other, block, None);
                    cur_delta += delta;
                    st.sequence.swap(idx - 1, idx);
                    st.stats.swap_steps += 1;
                }
                let mut cur_idx = 0usize;
                let mut best_idx = orig_idx;
                let mut best_delta = 0i64;
                for candidate in 0..seq_len {
                    if candidate > 0 {
                        let other = st.sequence[candidate];
                        let (delta, _) = st.swap_blocks(block, other, None);
                        cur_delta += delta;
                        st.sequence.swap(cur_idx, candidate);
                        cur_idx = candidate;
                        st.stats.swap_steps += 1;
                    }
                    if cur_delta < best_delta {
                        best_idx = cur_idx;
                        best_delta = cur_delta;
                    }
                }
                st.move_block_to_index(block, cur_idx, best_idx);
                if best_delta < 0 {
                    total_crossings = (total_crossings as i64 + best_delta) as usize;
                    improved = true;
                }
                continue;
            }

            let mut in_strips: Vec<(usize, Vec<usize>)> = Vec::new();
            for strip_idx in 0..m {
                let inc = &st.block_in_outer[block][strip_idx];
                if !inc.is_empty() {
                    let mut sorted = inc.clone();
                    sorted.sort_by_key(|&eid| st.pos[st.sub.edges[eid].0]);
                    in_strips.push((strip_idx, sorted));
                }
            }
            let mut out_strips: Vec<(usize, Vec<usize>)> = Vec::new();
            for strip_idx in 0..m {
                let out = &st.block_out_outer[block][strip_idx];
                if !out.is_empty() {
                    let mut sorted = out.clone();
                    sorted.sort_by_key(|&eid| st.pos[st.sub.edges[eid].1]);
                    out_strips.push((strip_idx, sorted));
                }
            }

            let mut orig_w: Vec<(usize, i32)> = Vec::new();
            for (_, inc) in &in_strips {
                for &eid in inc {
                    orig_w.push((eid, st.winding[eid]));
                }
            }
            for (_, out) in &out_strips {
                for &eid in out {
                    orig_w.push((eid, st.winding[eid]));
                }
            }

            let mut best_idx = orig_idx;
            let mut best_w = orig_w;
            let mut best_delta = 0i64;

            let mut cur_delta = -st.block_affected_crossings(block);
            for (_, inc) in &in_strips {
                for &eid in inc {
                    st.winding[eid] = 1;
                }
            }
            for (_, out) in &out_strips {
                for &eid in out {
                    st.winding[eid] = -1;
                }
            }
            cur_delta += st.block_affected_crossings(block);

            for slot in &mut active {
                *slot = StripFrontiers::empty();
            }
            let mut in_ptrs = vec![0usize; in_strips.len()];
            let mut out_ptrs = vec![0usize; out_strips.len()];
            let mut cur_idx = orig_idx;

            for step in 0..seq_len {
                let changed_strips: Option<Vec<usize>> = if step > 0 {
                    if cur_idx < seq_len - 1 {
                        let other = st.sequence[cur_idx + 1];
                        let (delta, affected) = st.swap_blocks(block, other, Some(&mut active));
                        cur_delta += delta;
                        st.sequence.swap(cur_idx, cur_idx + 1);
                        cur_idx += 1;
                        st.stats.swap_steps += 1;
                        Some(affected)
                    } else {
                        cur_delta += st.move_block_to_front_wrap(block);
                        let moved = st.sequence.remove(cur_idx);
                        st.sequence.insert(0, moved);
                        cur_idx = 0;
                        st.stats.wrap_steps += 1;
                        None
                    }
                } else {
                    None
                };

                if changed_strips.is_none() {
                    for slot in &mut active {
                        *slot = StripFrontiers::empty();
                    }
                    for (idx, (strip_idx, incident)) in in_strips.iter().enumerate() {
                        let f = st.parting_frontier(*strip_idx, -1, incident, in_ptrs[idx]);
                        active[*strip_idx].set(-1, f);
                    }
                    for (idx, (strip_idx, incident)) in out_strips.iter().enumerate() {
                        let f = st.parting_frontier(*strip_idx, 1, incident, out_ptrs[idx]);
                        active[*strip_idx].set(1, f);
                    }
                }

                // Scan 1: incoming outer edges (change = -1)
                for (idx, (strip_idx, incident)) in in_strips.iter().enumerate() {
                    let s = *strip_idx;
                    if let Some(ref changed) = changed_strips
                        && !changed.contains(&s)
                    {
                        continue;
                    }
                    let mut ptr = in_ptrs[idx];
                    while let Some(entry) = active[s].get(-1) {
                        st.stats.parting_tests += 1;
                        if entry.delta > 0 {
                            break;
                        }
                        let eid = entry.edge_id;
                        let old_w = st.winding[eid];
                        let new_w = old_w - 1;
                        st.winding[eid] = new_w;
                        let mult = st.edge_multiplicity[eid];
                        cur_delta += mult * entry.delta;
                        ptr += 1;
                        st.stats.parting_advances += 1;

                        if let Some(opp) = active[s].get(1) {
                            let new_opp_delta = if st.sub.edges[opp.edge_id] == st.sub.edges[eid] {
                                st.parting_delta(opp.edge_id, 1, s)
                            } else {
                                let oe = st.sub.edges[opp.edge_id];
                                let ee = st.sub.edges[eid];
                                let ow = st.winding[opp.edge_id];
                                let d_new = st.parting_pair_delta(
                                    st.pos[oe.0],
                                    st.pos[oe.1],
                                    ow,
                                    1,
                                    st.pos[ee.0],
                                    st.pos[ee.1],
                                    new_w,
                                );
                                let d_old = st.parting_pair_delta(
                                    st.pos[oe.0],
                                    st.pos[oe.1],
                                    ow,
                                    1,
                                    st.pos[ee.0],
                                    st.pos[ee.1],
                                    old_w,
                                );
                                opp.delta + mult * (d_new - d_old)
                            };
                            active[s].set(
                                1,
                                Some(FrontierEntry {
                                    edge_id: opp.edge_id,
                                    delta: new_opp_delta,
                                }),
                            );
                        }

                        let next_f = st.parting_frontier(s, -1, incident, ptr);
                        active[s].set(-1, next_f);
                    }
                    in_ptrs[idx] = ptr;
                }

                // Scan 2: outgoing outer edges (change = +1)
                for (idx, (strip_idx, incident)) in out_strips.iter().enumerate() {
                    let s = *strip_idx;
                    if let Some(ref changed) = changed_strips
                        && !changed.contains(&s)
                    {
                        continue;
                    }
                    let mut ptr = out_ptrs[idx];
                    while let Some(entry) = active[s].get(1) {
                        st.stats.parting_tests += 1;
                        if entry.delta > 0 {
                            break;
                        }
                        let eid = entry.edge_id;
                        let old_w = st.winding[eid];
                        let new_w = old_w + 1;
                        st.winding[eid] = new_w;
                        let mult = st.edge_multiplicity[eid];
                        cur_delta += mult * entry.delta;
                        ptr += 1;
                        st.stats.parting_advances += 1;

                        if let Some(opp) = active[s].get(-1) {
                            let new_opp_delta = if st.sub.edges[opp.edge_id] == st.sub.edges[eid] {
                                st.parting_delta(opp.edge_id, -1, s)
                            } else {
                                let oe = st.sub.edges[opp.edge_id];
                                let ee = st.sub.edges[eid];
                                let ow = st.winding[opp.edge_id];
                                let d_new = st.parting_pair_delta(
                                    st.pos[oe.0],
                                    st.pos[oe.1],
                                    ow,
                                    -1,
                                    st.pos[ee.0],
                                    st.pos[ee.1],
                                    new_w,
                                );
                                let d_old = st.parting_pair_delta(
                                    st.pos[oe.0],
                                    st.pos[oe.1],
                                    ow,
                                    -1,
                                    st.pos[ee.0],
                                    st.pos[ee.1],
                                    old_w,
                                );
                                opp.delta + mult * (d_new - d_old)
                            };
                            active[s].set(
                                -1,
                                Some(FrontierEntry {
                                    edge_id: opp.edge_id,
                                    delta: new_opp_delta,
                                }),
                            );
                        }

                        let next_f = st.parting_frontier(s, 1, incident, ptr);
                        active[s].set(1, next_f);
                    }
                    out_ptrs[idx] = ptr;
                }

                if cur_delta < best_delta {
                    best_delta = cur_delta;
                    best_idx = cur_idx;
                    best_w.clear();
                    for (_, inc) in &in_strips {
                        for &eid in inc {
                            best_w.push((eid, st.winding[eid]));
                        }
                    }
                    for (_, out) in &out_strips {
                        for &eid in out {
                            best_w.push((eid, st.winding[eid]));
                        }
                    }
                }
            }

            if cur_idx != best_idx {
                st.move_block_to_index(block, cur_idx, best_idx);
            }
            for &(eid, w) in &best_w {
                st.winding[eid] = w;
            }
            if best_delta < 0 {
                total_crossings = (total_crossings as i64 + best_delta) as usize;
                improved = true;
            }
        }

        st.stats.rounds_completed += 1;
        st.stats.round_crossings.push(total_crossings);
        if !improved {
            break;
        }
    }

    Ok((st.order, st.winding, st.stats))
}
