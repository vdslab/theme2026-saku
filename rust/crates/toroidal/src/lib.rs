//! Flat-torus Sugiyama layout pipeline (Toroidal).

pub mod coordinates;
pub mod crossing;
pub mod domain;
pub mod drawing;
pub mod error;
pub mod layering;
pub mod pipeline;
pub mod solver;
pub mod subdivision;

/// Returns the crate name for smoke testing.
#[must_use]
pub fn name() -> &'static str {
    "toroidal"
}

/// Confirms workspace dependencies are wired up.
#[must_use]
pub fn summary() -> String {
    format!(
        "{}: {}, {}",
        name(),
        layout_core::crate_name(),
        layout_render::describe()
    )
}

#[cfg(test)]
mod tests {
    use super::name;

    #[test]
    fn smoke_returns_name() {
        assert_eq!(name(), "toroidal");
    }
}
