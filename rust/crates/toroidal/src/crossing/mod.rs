//! Toroidal crossing reduction (`paper-54`) and seam optimization (`joint`, `sequential`, `none`).

pub mod crossings;
pub mod initialization;
pub mod joint_seam;
pub mod paper_sifting;
pub mod seam;
pub mod unwind;

use std::time::Instant;

use serde::{Deserialize, Serialize};

use crate::error::ToroidalError;
use crate::subdivision::SubdividedGraph;

pub use crossings::count_all_crossings;
pub use initialization::initial_order;
pub use joint_seam::{
    JointSeamStats, optimize_joint_seam_with_options, optimize_joint_seam_with_stats,
};
pub use paper_sifting::{Paper54Stats, sift_blocks_paper_54};
pub use seam::{count_seam_segments, optimize_seam, seam_score};
pub use unwind::unwind_levels;

/// Default maximum A* expansions in joint seam optimization.
pub const DEFAULT_MAX_ASTAR_EXPANSIONS: usize = 50_000;

/// Seam optimization strategy after crossing reduction.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum SeamMethod {
    /// Joint seam and common-turn optimization with A*-pruned acyclic block search (default).
    #[default]
    Joint,
    /// Sequential `unwind_levels` + `optimize_seam` comparison mode (paper Sec. 4.2).
    Sequential,
    /// Skip boundary rotation and seam optimization (inspect raw sifting output).
    None,
}

/// Configuration for toroidal crossing reduction and seam optimization.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct CrossingConfig {
    /// Number of global sifting rounds (paper default: 5).
    pub rounds: usize,
    /// Allow vertical torus wraps (`false` reproduces the `No y-wrap*` control).
    pub allow_y_wrap: bool,
    /// Seam optimization strategy after sifting.
    pub seam_method: SeamMethod,
    /// Maximum A* expansions for joint seam optimization.
    pub max_astar_expansions: usize,
}

impl Default for CrossingConfig {
    fn default() -> Self {
        Self {
            rounds: 5,
            allow_y_wrap: true,
            seam_method: SeamMethod::Joint,
            max_astar_expansions: DEFAULT_MAX_ASTAR_EXPANSIONS,
        }
    }
}

/// Output of toroidal crossing reduction and seam optimization.
#[derive(Debug, Clone, PartialEq)]
pub struct CrossingResult {
    /// Final vertex ordering inside each layer `0..m`.
    pub order: Vec<Vec<usize>>,
    /// Vertical torus winding number for each edge in `sub.edges`.
    pub winding: Vec<i32>,
    /// Total crossing count across all cyclically adjacent strips.
    pub crossings: usize,
    /// Sifting kernel statistics.
    pub sifting_stats: Paper54Stats,
    /// Joint seam optimization statistics (present only when `SeamMethod::Joint` ran).
    pub seam_stats: Option<JointSeamStats>,
    /// Wall-clock runtime of initialization + sifting in seconds.
    pub sifting_sec: f64,
    /// Wall-clock runtime of seam optimization in seconds.
    pub seam_dp_sec: f64,
}

/// Run circular barycenter initialization, `paper-54` sifting, and optional seam optimization.
///
/// Mirrors `torus_layout.crossing.api.reduce_crossings` restricted to paper-required options.
///
/// # Errors
///
/// Returns [`ToroidalError::InvalidEmbedding`] on invalid proper cyclic structure or
/// [`ToroidalError::JointSeamInfeasible`] when joint seam optimization cannot eliminate all
/// dummy-to-dummy seam crossings with an acyclic unsplit block order.
pub fn reduce_crossings(
    sub: &SubdividedGraph,
    config: CrossingConfig,
) -> Result<CrossingResult, ToroidalError> {
    let t_sift = Instant::now();
    let init = initial_order(sub);
    let (order, winding, sifting_stats) =
        sift_blocks_paper_54(sub, &init, config.rounds, config.allow_y_wrap)?;
    let sifting_sec = t_sift.elapsed().as_secs_f64();

    if !config.allow_y_wrap || config.seam_method == SeamMethod::None {
        let crossings = count_all_crossings(sub, &order, &winding);
        return Ok(CrossingResult {
            order,
            winding,
            crossings,
            sifting_stats,
            seam_stats: None,
            sifting_sec,
            seam_dp_sec: 0.0,
        });
    }

    let t_seam = Instant::now();
    match config.seam_method {
        SeamMethod::Joint => {
            let (maybe_res, seam_stats) =
                optimize_joint_seam_with_stats(sub, &order, &winding, config.max_astar_expansions)?;
            let seam_dp_sec = t_seam.elapsed().as_secs_f64();
            let Some((final_order, final_winding)) = maybe_res else {
                return Err(ToroidalError::JointSeamInfeasible);
            };
            let crossings = count_all_crossings(sub, &final_order, &final_winding);
            Ok(CrossingResult {
                order: final_order,
                winding: final_winding,
                crossings,
                sifting_stats,
                seam_stats: Some(seam_stats),
                sifting_sec,
                seam_dp_sec,
            })
        }
        SeamMethod::Sequential => {
            let (final_order, final_winding) =
                process_sequential_boundaries(sub, &order, &winding)?;
            let seam_dp_sec = t_seam.elapsed().as_secs_f64();
            let crossings = count_all_crossings(sub, &final_order, &final_winding);
            Ok(CrossingResult {
                order: final_order,
                winding: final_winding,
                crossings,
                sifting_stats,
                seam_stats: None,
                sifting_sec,
                seam_dp_sec,
            })
        }
        SeamMethod::None => unreachable!("handled above"),
    }
}

/// Mirror Python's `_process_boundaries` sequential (`legacy`) path with `unwind=True, optimize_seams=True`.
pub fn process_sequential_boundaries(
    sub: &SubdividedGraph,
    order: &[Vec<usize>],
    winding: &[i32],
) -> Result<(Vec<Vec<usize>>, Vec<i32>), ToroidalError> {
    let early_unwind = unwind_levels(sub, order, winding, true)?;
    let mut best = optimize_seam(sub, &early_unwind.0, &early_unwind.1)?;

    let inner_only = unwind_levels(sub, order, winding, false)?;
    let cut_first = if inner_only == early_unwind {
        best.clone()
    } else {
        optimize_seam(sub, &inner_only.0, &inner_only.1)?
    };
    let late_unwind = unwind_levels(sub, &cut_first.0, &cut_first.1, true)?;
    let candidate = if late_unwind != cut_first {
        optimize_seam(sub, &late_unwind.0, &late_unwind.1)?
    } else {
        cut_first
    };

    if seam_score(sub, &candidate.1) < seam_score(sub, &best.1) {
        best = candidate;
    }
    Ok(best)
}
