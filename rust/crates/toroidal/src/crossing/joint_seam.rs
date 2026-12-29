//! Joint seam and common-turn optimization with A*-pruned acyclic block search.
//!
//! Mirrors `torus_layout.crossing.joint_seam`.

use std::cmp::Reverse;
use std::collections::{BinaryHeap, HashMap, HashSet};

use serde::{Deserialize, Serialize};

use crate::crossing::seam::seam_score;
use crate::error::ToroidalError;
use crate::subdivision::{SubdividedGraph, build_dummy_blocks};

const COST_INF: usize = usize::MAX / 4;

/// Diagnostics matching Python's `JointSeamStats`.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct JointSeamStats {
    /// Whether A* search was invoked because the relaxed optimum contained a block cycle.
    pub used_astar: bool,
    /// Whether the returned solution is guaranteed optimal (not cut off by `max_expansions`).
    pub exact_optimal: bool,
    /// Number of A* search nodes expanded.
    pub expansions: usize,
    /// Unconstrained relaxed seam cost (`None` if infeasible).
    pub relaxed_cost: Option<usize>,
    /// Final seam cost (`None` if infeasible).
    pub final_cost: Option<usize>,
    /// Upper bound obtained from the uniform topological cut (`None` if infeasible).
    pub uniform_upper_bound: Option<usize>,
    /// Whether A* terminated due to reaching `max_expansions`.
    pub hit_expansion_limit: bool,
}

impl Default for JointSeamStats {
    fn default() -> Self {
        Self {
            used_astar: false,
            exact_optimal: true,
            expansions: 0,
            relaxed_cost: None,
            final_cost: None,
            uniform_upper_bound: None,
            hit_expansion_limit: false,
        }
    }
}

#[derive(Debug, Clone, Copy)]
struct Segment {
    source: usize,
    target: usize,
    winding: i32,
    internal: bool,
    edge_id: usize,
    direction: i32,
}

type CostTables = Vec<Vec<Vec<usize>>>;
type PairCosts = (Vec<usize>, Vec<Vec<Segment>>, CostTables);
type Embedding = (Vec<Vec<usize>>, Vec<i32>);

/// Compact transitive-closure bitmatrix supporting arbitrary block counts (`> 64`).
#[derive(Debug, Clone, PartialEq, Eq)]
struct Reachability {
    n: usize,
    words: usize,
    bits: Vec<u64>,
}

impl Reachability {
    fn empty(n: usize) -> Self {
        let words = n.div_ceil(64).max(1);
        Self {
            n,
            words,
            bits: vec![0u64; n * words],
        }
    }

    #[inline]
    fn has(&self, from: usize, to: usize) -> bool {
        let word = to / 64;
        let bit = to % 64;
        (self.bits[from * self.words + word] >> bit) & 1 != 0
    }

    fn extend(&self, pairs: &[(usize, usize)]) -> Option<Self> {
        if pairs.is_empty() {
            return Some(self.clone());
        }
        let mut next = self.clone();
        let w = next.words;
        let n = next.n;
        let mut added = vec![0u64; w];

        for &(a, c) in pairs {
            if a == c || next.has(c, a) {
                return None;
            }
            if next.has(a, c) {
                continue;
            }
            let c_word = c / 64;
            let c_bit = c % 64;
            let a_word = a / 64;
            let a_mask = 1u64 << (a % 64);

            for k in 0..w {
                added[k] = next.bits[c * w + k];
            }
            added[c_word] |= 1u64 << c_bit;

            for k in 0..w {
                next.bits[a * w + k] |= added[k];
            }
            for x in 0..n {
                if next.bits[x * w + a_word] & a_mask != 0 {
                    let row = x * w;
                    for k in 0..w {
                        next.bits[row + k] |= added[k];
                    }
                }
            }
        }
        Some(next)
    }
}

fn adjust_frequency(
    counts: &mut HashMap<i32, usize>,
    freq_sizes: &mut HashMap<usize, usize>,
    value: i32,
    delta: isize,
    maximum: usize,
) -> usize {
    let old = counts.get(&value).copied().unwrap_or(0);
    let new = (old as isize + delta) as usize;
    if old > 0 {
        *freq_sizes.entry(old).or_insert(0) -= 1;
    }
    if new > 0 {
        *freq_sizes.entry(new).or_insert(0) += 1;
        counts.insert(value, new);
    } else {
        counts.remove(&value);
    }
    let m = maximum.max(new);
    if m == 0 || freq_sizes.get(&m).copied().unwrap_or(0) > 0 {
        m
    } else {
        m - 1
    }
}

fn strip_costs(strip: &[Segment], source_size: usize, target_size: usize) -> Vec<Vec<usize>> {
    let mut events: Vec<Vec<(usize, i32, bool)>> = vec![Vec::new(); target_size];
    for seg in strip {
        events[seg.target].push((seg.source, seg.winding, seg.internal));
    }

    let mut table = Vec::with_capacity(source_size);
    for a in 0..source_size {
        let mut counts: HashMap<i32, usize> = HashMap::new();
        let mut internal_counts: HashMap<i32, usize> = HashMap::new();
        for seg in strip {
            let value = seg.winding + i32::from(seg.source < a);
            *counts.entry(value).or_insert(0) += 1;
            if seg.internal {
                *internal_counts.entry(value).or_insert(0) += 1;
            }
        }
        let mut freq_sizes: HashMap<usize, usize> = HashMap::new();
        let mut maximum = 0usize;
        for &cnt in counts.values() {
            *freq_sizes.entry(cnt).or_insert(0) += 1;
            if cnt > maximum {
                maximum = cnt;
            }
        }

        let mut row = Vec::with_capacity(target_size);
        for (b, group) in events.iter().enumerate() {
            let cost = if internal_counts.is_empty() {
                strip.len() - maximum
            } else if internal_counts.len() == 1 {
                let (&only_val, _) = internal_counts.iter().next().expect("len == 1");
                strip.len() - counts[&only_val]
            } else {
                COST_INF
            };
            row.push(cost);

            if b + 1 == target_size {
                break;
            }
            for &(p, winding, internal) in group {
                let value = winding + i32::from(p < a);
                maximum = adjust_frequency(&mut counts, &mut freq_sizes, value, -1, maximum);
                maximum = adjust_frequency(&mut counts, &mut freq_sizes, value - 1, 1, maximum);
                if internal {
                    let entry = internal_counts.get_mut(&value).expect("internal present");
                    *entry -= 1;
                    if *entry == 0 {
                        internal_counts.remove(&value);
                    }
                    *internal_counts.entry(value - 1).or_insert(0) += 1;
                }
            }
        }
        table.push(row);
    }
    table
}

fn pair_costs(
    sub: &SubdividedGraph,
    order: &[Vec<usize>],
    winding: &[i32],
    rotated_layers: &[usize],
) -> Result<PairCosts, ToroidalError> {
    let m = rotated_layers.len();
    let sizes: Vec<usize> = rotated_layers
        .iter()
        .map(|&l| order[l].len().max(1))
        .collect();
    let mut location = vec![(0usize, 0usize); sub.node_count];
    for (i, &layer) in rotated_layers.iter().enumerate() {
        for (rank, &u) in order[layer].iter().enumerate() {
            location[u] = (i, rank);
        }
    }

    let mut strips: Vec<Vec<Segment>> = vec![Vec::new(); m];
    for (edge_id, &(u, v)) in sub.edges.iter().enumerate() {
        let (mut i, mut p) = location[u];
        let (j, mut q) = location[v];
        let diff = (j + m - i) % m;
        if i == j || (diff != 1 && diff != m - 1) {
            return Err(ToroidalError::InvalidEmbedding(
                "joint optimization requires cyclic adjacent-layer segments".to_string(),
            ));
        }
        let mut w = winding[edge_id];
        let mut direction = 1;
        if j != (i + 1) % m || (m == 2 && i == 1) {
            i = j;
            std::mem::swap(&mut p, &mut q);
            w = -w;
            direction = -1;
        }
        strips[i].push(Segment {
            source: p,
            target: q,
            winding: w,
            internal: sub.is_dummy(u) && sub.is_dummy(v),
            edge_id,
            direction,
        });
    }

    let tables = strips
        .iter()
        .enumerate()
        .map(|(i, strip)| strip_costs(strip, sizes[i], sizes[(i + 1) % m]))
        .collect();
    Ok((sizes, strips, tables))
}

fn relaxed_paths(sizes: &[usize], tables: &CostTables) -> (usize, Option<Vec<usize>>, CostTables) {
    let m = sizes.len();
    let mut best_cost = COST_INF;
    let mut best_gaps: Option<Vec<usize>> = None;
    let mut remaining: CostTables = Vec::with_capacity(m);

    for start in 0..sizes[0] {
        let mut h: Vec<Vec<usize>> = vec![Vec::new(); m];
        h[m - 1] = tables[m - 1].iter().map(|row| row[start]).collect();
        let mut choices: Vec<Vec<usize>> = vec![Vec::new(); m - 1];
        let mut suffix_rank: Vec<usize> = (0..sizes[m - 1]).collect();

        for i in (0..m - 1).rev() {
            let mut hi = Vec::with_capacity(tables[i].len());
            let mut ci = Vec::with_capacity(tables[i].len());
            for row in &tables[i] {
                let (cost, _, b) = row
                    .iter()
                    .zip(&h[i + 1])
                    .enumerate()
                    .map(|(b, (&ec, &rem))| {
                        (ec.saturating_add(rem).min(COST_INF), suffix_rank[b], b)
                    })
                    .min()
                    .expect("non-empty row");
                hi.push(cost);
                ci.push(b);
            }
            h[i] = hi;
            choices[i] = ci;
            if i > 0 {
                let mut ranked_cuts: Vec<usize> = (0..sizes[i]).collect();
                ranked_cuts.sort_by_key(|&a| suffix_rank[choices[i][a]]);
                let mut next_rank = vec![0usize; sizes[i]];
                for (r, a) in ranked_cuts.into_iter().enumerate() {
                    next_rank[a] = r;
                }
                suffix_rank = next_rank;
            }
        }

        if h[0][start] < best_cost {
            best_cost = h[0][start];
            let mut gaps = Vec::with_capacity(m);
            gaps.push(start);
            for cuts in &choices {
                gaps.push(cuts[*gaps.last().expect("non-empty")]);
            }
            best_gaps = Some(gaps);
        }
        remaining.push(h);
    }

    (best_cost, best_gaps, remaining)
}

fn cut_pairs(blocks: &[usize], gap: usize) -> Vec<(usize, usize)> {
    if blocks.len() < 2 {
        return Vec::new();
    }
    let mut rotated = Vec::with_capacity(blocks.len());
    rotated.extend_from_slice(&blocks[gap..]);
    rotated.extend_from_slice(&blocks[..gap]);
    let mut seen = HashSet::with_capacity(rotated.len());
    let mut out = Vec::with_capacity(rotated.len().saturating_sub(1));
    for pair in rotated.windows(2) {
        let p = (pair[0], pair[1]);
        if seen.insert(p) {
            out.push(p);
        }
    }
    out
}

fn acyclic_block_order(layer_pairs: &[Vec<(usize, usize)>]) -> bool {
    let mut successors: HashMap<usize, Vec<usize>> = HashMap::new();
    let mut indegree: HashMap<usize, usize> = HashMap::new();
    for pairs in layer_pairs {
        for &(a, b) in pairs {
            successors.entry(a).or_default().push(b);
            indegree.entry(a).or_insert(0);
            *indegree.entry(b).or_insert(0) += 1;
        }
    }
    let mut ready: Vec<usize> = indegree
        .iter()
        .filter(|&(_, &deg)| deg == 0)
        .map(|(&b, _)| b)
        .collect();
    let mut processed = 0usize;
    while let Some(a) = ready.pop() {
        processed += 1;
        if let Some(succs) = successors.get(&a) {
            for &b in succs {
                let deg = indegree.get_mut(&b).expect("present");
                *deg -= 1;
                if *deg == 0 {
                    ready.push(b);
                }
            }
        }
    }
    processed == indegree.len()
}

/// Match Python's `graphlib.TopologicalSorter.static_order()` generation order.
fn topological_sorter_static_order(blocks_by_layer: &[Vec<usize>]) -> Option<Vec<usize>> {
    let mut nodes: Vec<usize> = Vec::new();
    let mut node_to_idx: HashMap<usize, usize> = HashMap::new();
    let add_node = |block: usize, nodes: &mut Vec<usize>, map: &mut HashMap<usize, usize>| {
        if let Some(&idx) = map.get(&block) {
            idx
        } else {
            let idx = nodes.len();
            nodes.push(block);
            map.insert(block, idx);
            idx
        }
    };

    for blocks in blocks_by_layer {
        for &b in blocks {
            add_node(b, &mut nodes, &mut node_to_idx);
        }
    }

    let n = nodes.len();
    let mut successors: Vec<Vec<usize>> = vec![Vec::new(); n];
    let mut indegree: Vec<usize> = vec![0; n];
    let mut pred_sets: Vec<HashSet<usize>> = vec![HashSet::new(); n];

    for blocks in blocks_by_layer {
        for pair in blocks.windows(2) {
            let a = node_to_idx[&pair[0]];
            let b = node_to_idx[&pair[1]];
            if pred_sets[b].insert(a) {
                successors[a].push(b);
                indegree[b] += 1;
            }
        }
    }

    let mut ready: Vec<usize> = (0..n).filter(|&i| indegree[i] == 0).collect();
    let mut order = Vec::with_capacity(n);
    while !ready.is_empty() {
        let batch = std::mem::take(&mut ready);
        for u in batch {
            order.push(nodes[u]);
            for &v in &successors[u] {
                indegree[v] -= 1;
                if indegree[v] == 0 {
                    ready.push(v);
                }
            }
        }
    }

    if order.len() == n { Some(order) } else { None }
}

fn uniform_cut(blocks_by_layer: &[Vec<usize>], tables: &CostTables) -> (usize, Option<Vec<usize>>) {
    let Some(sequence) = topological_sorter_static_order(blocks_by_layer) else {
        return (COST_INF, None);
    };
    let layer_count = blocks_by_layer.len();
    if sequence.is_empty() {
        return (0, Some(vec![0; layer_count]));
    }

    let mut ranks: HashMap<usize, usize> = HashMap::with_capacity(sequence.len());
    for (r, &b) in sequence.iter().enumerate() {
        ranks.insert(b, r);
    }
    let layer_ranks: Vec<Vec<usize>> = blocks_by_layer
        .iter()
        .map(|blocks| blocks.iter().map(|b| ranks[b]).collect())
        .collect();
    let mut layers_of_rank: Vec<Vec<usize>> = vec![Vec::new(); sequence.len()];
    for (i, row) in layer_ranks.iter().enumerate() {
        let mut seen = HashSet::with_capacity(row.len());
        for &r in row {
            if seen.insert(r) {
                layers_of_rank[r].push(i);
            }
        }
    }

    let mut ptrs = vec![0usize; layer_count];
    let mut gaps = vec![0usize; layer_count];
    let mut finite_cost = 0usize;
    let mut inf_count = 0usize;
    for table in tables.iter().take(layer_count) {
        let c = table[0][0];
        if c >= COST_INF {
            inf_count += 1;
        } else {
            finite_cost += c;
        }
    }

    let mut best_cost = if inf_count > 0 { COST_INF } else { finite_cost };
    let mut best_gaps = if inf_count == 0 {
        Some(gaps.clone())
    } else {
        None
    };

    for r in 1..sequence.len() {
        let changed = &layers_of_rank[r - 1];
        if changed.is_empty() {
            continue;
        }
        let mut affected = Vec::with_capacity(changed.len() * 2);
        for &i in changed {
            let prev = (i + layer_count - 1) % layer_count;
            if !affected.contains(&prev) {
                affected.push(prev);
            }
            if !affected.contains(&i) {
                affected.push(i);
            }
        }

        for &s in &affected {
            let old_cost = tables[s][gaps[s]][gaps[(s + 1) % layer_count]];
            if old_cost >= COST_INF {
                inf_count -= 1;
            } else {
                finite_cost -= old_cost;
            }
        }

        for &i in changed {
            let row = &layer_ranks[i];
            let mut p = ptrs[i];
            while p < row.len() && row[p] < r {
                p += 1;
            }
            ptrs[i] = p;
            gaps[i] = p % row.len();
        }

        for &s in &affected {
            let new_cost = tables[s][gaps[s]][gaps[(s + 1) % layer_count]];
            if new_cost >= COST_INF {
                inf_count += 1;
            } else {
                finite_cost += new_cost;
            }
        }

        if inf_count == 0 && finite_cost < best_cost {
            best_cost = finite_cost;
            best_gaps = Some(gaps.clone());
        }
    }

    (best_cost, best_gaps)
}

#[derive(Eq, PartialEq)]
struct HeapItem {
    f: usize,
    g: usize,
    tie: usize,
    start: usize,
    path: Vec<usize>,
    reach: Reachability,
}

impl Ord for HeapItem {
    fn cmp(&self, other: &Self) -> std::cmp::Ordering {
        Reverse((self.f, self.g, self.tie)).cmp(&Reverse((other.f, other.g, other.tie)))
    }
}

impl PartialOrd for HeapItem {
    fn partial_cmp(&self, other: &Self) -> Option<std::cmp::Ordering> {
        Some(self.cmp(other))
    }
}

fn search_acyclic_paths(
    blocks_by_layer: &[Vec<usize>],
    tables: &CostTables,
    remaining: &CostTables,
    stats: &mut JointSeamStats,
    max_expansions: usize,
) -> Option<Vec<usize>> {
    let (mut upper, mut best_gaps) = uniform_cut(blocks_by_layer, tables);
    if best_gaps.is_some() {
        stats.uniform_upper_bound = Some(upper);
    }
    if let Some(relaxed) = stats.relaxed_cost
        && upper == relaxed
    {
        stats.final_cost = Some(upper);
        return best_gaps;
    }

    let mut block_index: HashMap<usize, usize> = HashMap::new();
    for blocks in blocks_by_layer {
        for &b in blocks {
            let next_id = block_index.len();
            block_index.entry(b).or_insert(next_id);
        }
    }
    let indexed_layers: Vec<Vec<usize>> = blocks_by_layer
        .iter()
        .map(|blocks| blocks.iter().map(|b| block_index[b]).collect())
        .collect();
    let pair_table: Vec<Vec<Vec<(usize, usize)>>> = indexed_layers
        .iter()
        .map(|blocks| {
            (0..blocks.len().max(1))
                .map(|gap| cut_pairs(blocks, gap))
                .collect()
        })
        .collect();
    let empty_reach = Reachability::empty(block_index.len());

    stats.used_astar = true;
    let mut tie = 0usize;
    let mut pq: BinaryHeap<HeapItem> = BinaryHeap::new();
    for (start, h) in remaining.iter().enumerate() {
        if h[0][start] < upper
            && let Some(start_reach) = empty_reach.extend(&pair_table[0][start])
        {
            pq.push(HeapItem {
                f: h[0][start],
                g: 0,
                tie,
                start,
                path: vec![start],
                reach: start_reach,
            });
            tie += 1;
        }
    }

    while stats.expansions < max_expansions {
        let Some(item) = pq.pop() else {
            break;
        };
        if item.f >= upper {
            pq.clear();
            break;
        }
        stats.expansions += 1;
        let i = item.path.len() - 1;
        if i == tables.len() - 1 {
            upper = item.f;
            best_gaps = Some(item.path);
            pq.clear();
            break;
        }
        let last = item.path[i];
        for (b, (&cost, &rem)) in tables[i][last]
            .iter()
            .zip(&remaining[item.start][i + 1])
            .enumerate()
        {
            let new_g = item.g.saturating_add(cost).min(COST_INF);
            let new_f = new_g.saturating_add(rem).min(COST_INF);
            if new_f < upper
                && let Some(next_reach) = item.reach.extend(&pair_table[i + 1][b])
            {
                let mut next_path = Vec::with_capacity(item.path.len() + 1);
                next_path.extend_from_slice(&item.path);
                next_path.push(b);
                pq.push(HeapItem {
                    f: new_f,
                    g: new_g,
                    tie,
                    start: item.start,
                    path: next_path,
                    reach: next_reach,
                });
                tie += 1;
            }
        }
    }

    stats.hit_expansion_limit = !pq.is_empty() && stats.expansions >= max_expansions;
    stats.exact_optimal = !stats.hit_expansion_limit;
    stats.final_cost = if upper < COST_INF { Some(upper) } else { None };
    best_gaps
}

/// Minimize seam segments subject to zero dummy-to-dummy seams and optional acyclic blocks.
///
/// When `require_acyclic_blocks` is `false`, returns the relaxed cyclic DP optimum directly.
///
/// # Errors
///
/// Returns [`ToroidalError::InvalidEmbedding`] if the embedding violates proper cyclic structure.
pub fn optimize_joint_seam_with_options(
    sub: &SubdividedGraph,
    order: &[Vec<usize>],
    winding: &[i32],
    require_acyclic_blocks: bool,
    max_expansions: usize,
) -> Result<(Option<Embedding>, JointSeamStats), ToroidalError> {
    let mut stats = JointSeamStats::default();
    if sub.edges.is_empty() {
        stats.relaxed_cost = Some(0);
        stats.final_cost = Some(0);
        return Ok((Some((order.to_vec(), winding.to_vec())), stats));
    }

    let m = order.len();
    if m < 2 {
        let (internal, total) = seam_score(sub, winding);
        if internal == 0 {
            stats.relaxed_cost = Some(total);
            stats.final_cost = Some(total);
            return Ok((Some((order.to_vec(), winding.to_vec())), stats));
        }
        return Ok((None, stats));
    }

    let start_layer = (0..m)
        .min_by_key(|&i| order[i].len().max(1))
        .expect("m >= 2");
    let rotated_layers: Vec<usize> = (0..m).map(|k| (start_layer + k) % m).collect();
    let (sizes, strips, tables) = pair_costs(sub, order, winding, &rotated_layers)?;
    let (relaxed, maybe_gaps, remaining) = relaxed_paths(&sizes, &tables);
    stats.relaxed_cost = if relaxed < COST_INF {
        Some(relaxed)
    } else {
        None
    };

    let Some(mut best_gaps) = maybe_gaps else {
        return Ok((None, stats));
    };
    stats.final_cost = Some(relaxed);

    let blocks = build_dummy_blocks(sub)?;
    if require_acyclic_blocks {
        let mut block_of = vec![0usize; sub.node_count];
        for (b, nodes) in blocks.iter().enumerate() {
            for &node in nodes {
                block_of[node] = b;
            }
        }
        let blocks_by_layer: Vec<Vec<usize>> = rotated_layers
            .iter()
            .map(|&l| order[l].iter().map(|&n| block_of[n]).collect())
            .collect();
        let initial_pairs: Vec<Vec<(usize, usize)>> = blocks_by_layer
            .iter()
            .zip(&best_gaps)
            .map(|(blocks, &gap)| cut_pairs(blocks, gap))
            .collect();

        if !acyclic_block_order(&initial_pairs) {
            let Some(acyclic_gaps) = search_acyclic_paths(
                &blocks_by_layer,
                &tables,
                &remaining,
                &mut stats,
                max_expansions,
            ) else {
                return Ok((None, stats));
            };
            best_gaps = acyclic_gaps;
        }
    }

    let mut new_order = order.to_vec();
    let mut new_winding = winding.to_vec();
    for (i, (&layer, &a)) in rotated_layers.iter().zip(&best_gaps).enumerate() {
        let nodes = &order[layer];
        let mut rotated = Vec::with_capacity(nodes.len());
        rotated.extend_from_slice(&nodes[a..]);
        rotated.extend_from_slice(&nodes[..a]);
        new_order[layer] = rotated;

        let b = best_gaps[(i + 1) % m];
        let mut counts: HashMap<i32, usize> = HashMap::new();
        let mut required: Option<i32> = None;
        let mut adjusted = Vec::with_capacity(strips[i].len());
        for seg in &strips[i] {
            let val = seg.winding + i32::from(seg.source < a) - i32::from(seg.target < b);
            *counts.entry(val).or_insert(0) += 1;
            if seg.internal && required.is_none() {
                required = Some(val);
            }
            adjusted.push((val, seg.edge_id, seg.direction));
        }
        let req = required.unwrap_or_else(|| {
            counts
                .iter()
                .min_by_key(|&(&val, &cnt)| (std::cmp::Reverse(cnt), val.abs(), val))
                .map_or(0, |(&val, _)| val)
        });
        for (val, edge_id, direction) in adjusted {
            new_winding[edge_id] = direction * (val - req);
        }
    }

    Ok((Some((new_order, new_winding)), stats))
}

/// Minimize seam segments subject to zero dummy-to-dummy seams and acyclic unsplit blocks.
///
/// Mirrors `torus_layout.crossing.joint_seam.optimize_joint_seam_with_stats`.
///
/// # Errors
///
/// Returns [`ToroidalError::InvalidEmbedding`] if the embedding violates proper cyclic structure.
pub fn optimize_joint_seam_with_stats(
    sub: &SubdividedGraph,
    order: &[Vec<usize>],
    winding: &[i32],
    max_expansions: usize,
) -> Result<(Option<Embedding>, JointSeamStats), ToroidalError> {
    optimize_joint_seam_with_options(sub, order, winding, true, max_expansions)
}

#[cfg(test)]
mod tests {
    use super::Reachability;

    #[test]
    fn reachability_handles_over_64_blocks_and_detects_cycles() {
        let empty = Reachability::empty(130);
        let r1 = empty.extend(&[(0, 70), (70, 129)]).unwrap();
        assert!(r1.has(0, 70));
        assert!(r1.has(0, 129));
        assert!(r1.has(70, 129));
        assert!(!r1.has(129, 0));
        assert!(r1.extend(&[(129, 0)]).is_none());
        assert!(r1.extend(&[(70, 70)]).is_none());
    }
}
