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

/// Common solver execution settings shared across models in a pipeline run.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct SolverConfig {
    /// License acquisition mode.
    pub license: LicenseMode,
    /// Whether to print Gurobi console output (`OutputFlag = 1`).
    pub verbose: bool,
    /// Per-model time limit in seconds (`None` leaves Gurobi's default).
    pub time_limit: Option<f64>,
    /// Number of solver threads (`1` for deterministic single-threaded runs).
    pub threads: i32,
    /// Random seed passed to Gurobi.
    pub seed: i32,
    /// Relative MIP optimality gap tolerance.
    pub mip_gap: f64,
}

impl Default for SolverConfig {
    fn default() -> Self {
        Self {
            license: LicenseMode::Wls,
            verbose: false,
            time_limit: Some(10.0),
            threads: 1,
            seed: 0,
            mip_gap: 0.0,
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
