//! Gurobi environment setup, parameter helpers, and status normalization.

use std::env;

pub use gurobi_rs::Env;
use gurobi_rs::{Model, Status, param};
use serde::{Deserialize, Serialize};
use thiserror::Error;

/// License acquisition mode for Gurobi environments.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Default)]
pub enum LicenseMode {
    /// Use Web License Service credentials from environment variables (or `.env`).
    #[default]
    Wls,
    /// Use a local Gurobi license file without falling back to WLS.
    Local,
}

/// Opt-in structure-driven Gurobi tuning parameters (A-2 #8 and #9).
///
/// All fields default to `None` / `false`, leaving Gurobi at its unmodified defaults.
#[derive(Debug, Clone, Copy, PartialEq, Default, Serialize, Deserialize)]
#[serde(default)]
pub struct SolverTuning {
    /// A-2 #8: `BranchPriority` assigned to free binary wrap variables `t` (`y` gets `0`).
    pub branch_priority_t: Option<i32>,
    /// A-2 #8: Set `VarHintVal` on free `t` variables from `initial_assignment.flags`.
    pub var_hint_from_warmstart: bool,
    /// A-2 #9: `MIPFocus` for Step 1a (`Torus_MinFAS_LazyCut`).
    pub mip_focus_step1a: Option<i32>,
    /// A-2 #9: `MIPFocus` for Step 1b (`Torus_Minimize_Torus_Edges`).
    pub mip_focus_step1b: Option<i32>,
    /// A-2 #9: `MIPFocus` for Step 2 (`Torus_Balance_Diff`).
    pub mip_focus_step2: Option<i32>,
    /// A-2 #9: `NoRelHeurTime` for Step 2 (`Torus_Balance_Diff`, typically `0.0` when warm-started).
    pub no_rel_heur_time_step2: Option<f64>,
    /// A-2 #9: Global `Cuts` aggressiveness.
    pub cuts: Option<i32>,
    /// A-2 #9: `ZeroHalfCuts` aggressiveness.
    pub zero_half_cuts: Option<i32>,
    /// A-2 #9: `ImpliedCuts` aggressiveness.
    pub implied_cuts: Option<i32>,
    /// A-2 #9: `Presolve` level.
    pub presolve: Option<i32>,
    /// A-2 #9: `VarBranch` strategy (`3` = strong branching).
    pub var_branch: Option<i32>,
    /// A-2 #9: `Symmetry` detection level.
    pub symmetry: Option<i32>,
    /// A-2 #9: `MIPGapAbs` absolute optimality gap (safe at `<= 0.5` for integer objectives).
    pub mip_gap_abs: Option<f64>,
}

impl SolverTuning {
    /// Empirically best structure-driven tuning preset (`best_f4_f5_f6`).
    ///
    /// Combines proof-focused `MIPFocus=2` on Step 1b/Step 2, `NoRelHeurTime=0` on the
    /// warm-started Step 2 model, and targeted `ZeroHalfCuts=2`, `ImpliedCuts=2`, `Presolve=2`.
    /// Works identically with `threads = 1` (deterministic) or `threads = 0` (multi-threaded).
    #[must_use]
    pub const fn recommended() -> Self {
        Self {
            branch_priority_t: None,
            var_hint_from_warmstart: false,
            mip_focus_step1a: None,
            mip_focus_step1b: Some(2),
            mip_focus_step2: Some(2),
            no_rel_heur_time_step2: Some(0.0),
            cuts: None,
            zero_half_cuts: Some(2),
            implied_cuts: Some(2),
            presolve: Some(2),
            var_branch: None,
            symmetry: None,
            mip_gap_abs: None,
        }
    }
}

/// Common solver execution settings shared across models in a pipeline run.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct SolverConfig {
    /// License acquisition mode.
    pub license: LicenseMode,
    /// Whether to print Gurobi console output (`OutputFlag = 1`).
    pub verbose: bool,
    /// Per-model time limit in seconds (`None` leaves Gurobi's default).
    pub time_limit: Option<f64>,
    /// Number of solver threads (`0` lets Gurobi choose automatically; `1` for deterministic single-threaded runs).
    pub threads: i32,
    /// Random seed passed to Gurobi.
    pub seed: i32,
    /// Relative MIP optimality gap tolerance.
    pub mip_gap: f64,
    /// Structure-driven Gurobi tuning parameters (defaults to [`SolverTuning::recommended`]).
    pub tuning: SolverTuning,
}

impl Default for SolverConfig {
    fn default() -> Self {
        Self {
            license: LicenseMode::Wls,
            verbose: false,
            time_limit: Some(10.0),
            threads: 0,
            seed: 0,
            mip_gap: 0.0,
            tuning: SolverTuning::recommended(),
        }
    }
}

/// Solver-independent termination status matching the Python contract.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "UPPERCASE")]
pub enum NormalizedStatus {
    /// Proven optimal solution is available.
    Optimal,
    /// Incumbent solution is available, but optimality was not proven.
    Feasible,
    /// Model was proven infeasible (or worse than cutoff).
    Infeasible,
    /// No conclusive result or solution is available.
    Unknown,
}

/// Returns `true` when Gurobi finished with a usable incumbent solution.
#[must_use]
pub fn has_assignment(status: Status, sol_count: i32) -> bool {
    matches!(
        status,
        Status::Optimal | Status::TimeLimit | Status::SubOptimal | Status::UserObjLimit
    ) && sol_count > 0
}

/// Convert a Gurobi [`Status`] and solution availability into [`NormalizedStatus`].
#[must_use]
pub fn normalize_gurobi_status(status: Status, has_solution: bool) -> NormalizedStatus {
    match status {
        Status::Optimal if has_solution => NormalizedStatus::Optimal,
        Status::Infeasible | Status::CutOff => NormalizedStatus::Infeasible,
        Status::TimeLimit | Status::SubOptimal | Status::UserObjLimit if has_solution => {
            NormalizedStatus::Feasible
        }
        _ => NormalizedStatus::Unknown,
    }
}

/// Errors produced when configuring or running Gurobi.
#[derive(Debug, Error)]
pub enum SolverError {
    /// A required WLS environment variable is missing (value never logged).
    #[error("missing required WLS environment variable: {name}")]
    MissingWlsVar {
        /// Environment variable name.
        name: &'static str,
    },
    /// A WLS environment variable could not be parsed as expected (value never logged).
    #[error("invalid WLS environment variable: {name}")]
    InvalidWlsVar {
        /// Environment variable name.
        name: &'static str,
    },
    /// Underlying Gurobi API error.
    #[error(transparent)]
    Gurobi(#[from] gurobi_rs::Error),
}

fn read_wls_var(name: &'static str) -> Result<String, SolverError> {
    env::var(name)
        .ok()
        .filter(|v| !v.is_empty())
        .ok_or(SolverError::MissingWlsVar { name })
}

/// Create a started Gurobi [`Env`] to be shared across models in one pipeline run.
///
/// In [`LicenseMode::Wls`], credentials are read from `GRB_WLSACCESSID`, `GRB_WLSSECRET`,
/// and `GRB_LICENSEID`, loading `.env` from the current or parent directories if present.
/// Credential values are never included in error messages.
///
/// # Errors
///
/// Returns [`SolverError`] if WLS variables are missing/invalid or Gurobi fails to start.
pub fn create_env(config: &SolverConfig) -> Result<Env, SolverError> {
    let mut env = Env::empty()?;
    env.set(param::OutputFlag, i32::from(config.verbose))?;

    match config.license {
        LicenseMode::Local => {
            // Do not read WLS credentials or fall back to WLS on failure.
        }
        LicenseMode::Wls => {
            // Best-effort load of `.env` from current or ancestor directories; existing env vars win.
            let _ = dotenvy::dotenv();
            let access_id = read_wls_var("GRB_WLSACCESSID")?;
            let secret = read_wls_var("GRB_WLSSECRET")?;
            let license_id_raw = read_wls_var("GRB_LICENSEID")?;
            let license_id: i32 =
                license_id_raw
                    .parse()
                    .map_err(|_| SolverError::InvalidWlsVar {
                        name: "GRB_LICENSEID",
                    })?;

            env.set(param::WLSAccessID, access_id)?;
            env.set(param::WLSSecret, secret)?;
            env.set(param::LicenseID, license_id)?;
        }
    }

    Ok(env.start()?)
}

/// Apply common reproducibility and budget parameters to a model.
///
/// # Errors
///
/// Returns [`SolverError::Gurobi`] if Gurobi rejects any parameter value.
pub fn apply_common_params(model: &mut Model, config: &SolverConfig) -> Result<(), SolverError> {
    if let Some(limit) = config.time_limit {
        model.set_param(param::TimeLimit, limit)?;
    }
    model.set_param(param::Threads, config.threads)?;
    model.set_param(param::Seed, config.seed)?;
    model.set_param(param::MIPGap, config.mip_gap)?;
    let t = &config.tuning;
    if let Some(v) = t.cuts {
        model.set_param(param::Cuts, v)?;
    }
    if let Some(v) = t.zero_half_cuts {
        model.set_param(param::ZeroHalfCuts, v)?;
    }
    if let Some(v) = t.implied_cuts {
        model.set_param(param::ImpliedCuts, v)?;
    }
    if let Some(v) = t.presolve {
        model.set_param(param::Presolve, v)?;
    }
    if let Some(v) = t.var_branch {
        model.set_param(param::VarBranch, v)?;
    }
    if let Some(v) = t.symmetry {
        model.set_param(param::Symmetry, v)?;
    }
    if let Some(v) = t.mip_gap_abs {
        model.set_param(param::MIPGapAbs, v)?;
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn normalize_status_matches_python_contract() {
        assert_eq!(
            normalize_gurobi_status(Status::Optimal, true),
            NormalizedStatus::Optimal
        );
        assert_eq!(
            normalize_gurobi_status(Status::Optimal, false),
            NormalizedStatus::Unknown
        );
        assert_eq!(
            normalize_gurobi_status(Status::Infeasible, false),
            NormalizedStatus::Infeasible
        );
        assert_eq!(
            normalize_gurobi_status(Status::CutOff, false),
            NormalizedStatus::Infeasible
        );
        assert_eq!(
            normalize_gurobi_status(Status::TimeLimit, true),
            NormalizedStatus::Feasible
        );
        assert_eq!(
            normalize_gurobi_status(Status::SubOptimal, true),
            NormalizedStatus::Feasible
        );
        assert_eq!(
            normalize_gurobi_status(Status::UserObjLimit, true),
            NormalizedStatus::Feasible
        );
        assert_eq!(
            normalize_gurobi_status(Status::TimeLimit, false),
            NormalizedStatus::Unknown
        );
        assert_eq!(
            normalize_gurobi_status(Status::Loaded, false),
            NormalizedStatus::Unknown
        );
    }
}
