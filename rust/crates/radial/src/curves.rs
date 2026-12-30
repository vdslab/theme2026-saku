//! Spiral curve sampling for radial layouts matching `src/radial_layout/curves.py`.

use std::collections::{HashMap, VecDeque};
use std::f64::consts::TAU;

use crate::error::RadialError;

/// Compute per-segment sampling steps according to Eq. (5) and crossing coupling.
///
/// # Errors
///
/// Returns [`RadialError::InvalidParameter`] if `quality` is not finite and positive.
pub fn sampling_steps(
    polar: &[(f64, f64)],
    winding: &HashMap<(usize, usize), isize>,
    quality: f64,
) -> Result<HashMap<(usize, usize), usize>, RadialError> {
    if !quality.is_finite() || quality <= 0.0 {
        return Err(RadialError::InvalidParameter(
            "curve quality must be finite and positive".into(),
        ));
    }

    let mut steps_by_segment: HashMap<(usize, usize), usize> =
        HashMap::with_capacity(winding.len());
    // Group segments by exact (inner_radius, outer_radius) bits matching Python float tuple keys.
    type BandItem = ((usize, usize), f64, f64, f64);
    let mut bands: HashMap<(u64, u64), Vec<BandItem>> = HashMap::new();

    for (&(u, v), &offset) in winding {
        let (inner, start) = polar[u];
        let (outer, end) = polar[v];
        let span = if inner != 0.0 {
            (end - start + TAU * offset as f64).abs()
        } else {
            0.0
        };
        if span == 0.0 {
            steps_by_segment.insert((u, v), 1);
            continue;
        }
        let radial_level = outer / (outer - inner);
        let s1 = (radial_level * span / TAU * quality).ceil() as usize;
        let s2 = (radial_level * span * span * 0.5).floor() as usize + 1;
        let steps = s1.max(s2);
        steps_by_segment.insert((u, v), steps);
        bands
            .entry((inner.to_bits(), outer.to_bits()))
            .or_default()
            .push((
                (u, v),
                start,
                end + TAU * offset as f64,
                span / steps as f64,
            ));
    }

    for segs in bands.values() {
        let m = segs.len();
        if m < 2 {
            continue;
        }
        let mut adj = vec![Vec::new(); m];
        for i in 0..m {
            let (_, a_start, a_end, a_step) = segs[i];
            for (j, &(_, b_start, b_end, b_step)) in segs.iter().enumerate().skip(i + 1) {
                let d_start = a_start - b_start;
                let d_end = a_end - b_end;
                let (lo, hi) = if d_start <= d_end {
                    (d_start, d_end)
                } else {
                    (d_end, d_start)
                };
                let err = a_step + b_step;
                if ((lo - err) / TAU).ceil() <= ((hi + err) / TAU).floor() {
                    adj[i].push(j);
                    adj[j].push(i);
                }
            }
        }

        let mut visited = vec![false; m];
        let mut queue = VecDeque::new();
        for start in 0..m {
            if visited[start] {
                continue;
            }
            visited[start] = true;
            queue.push_back(start);
            let mut comp = Vec::new();
            let mut max_steps = 1usize;
            while let Some(cur) = queue.pop_front() {
                comp.push(cur);
                let s = steps_by_segment[&segs[cur].0];
                if s > max_steps {
                    max_steps = s;
                }
                for &nxt in &adj[cur] {
                    if !visited[nxt] {
                        visited[nxt] = true;
                        queue.push_back(nxt);
                    }
                }
            }
            for idx in comp {
                steps_by_segment.insert(segs[idx].0, max_steps);
            }
        }
    }

    Ok(steps_by_segment)
}

/// Sample a radial edge chain into a Cartesian polyline.
#[must_use]
pub fn sample_chain(
    chain: &[usize],
    polar: &[(f64, f64)],
    winding: &HashMap<(usize, usize), isize>,
    steps_by_segment: &HashMap<(usize, usize), usize>,
) -> Vec<(f64, f64)> {
    let mut sampled = Vec::new();
    for (seg_idx, pair) in chain.windows(2).enumerate() {
        let src = pair[0];
        let dst = pair[1];
        let (r_start, mut a_start) = polar[src];
        let (r_end, a_end) = polar[dst];
        let delta = if r_start == 0.0 {
            a_start = a_end;
            0.0
        } else {
            a_end - a_start + TAU * winding[&(src, dst)] as f64
        };
        let steps = steps_by_segment.get(&(src, dst)).copied().unwrap_or(1);
        let first_step = usize::from(seg_idx > 0);
        for step in first_step..steps {
            let ratio = step as f64 / steps as f64;
            let r = r_start + ratio * (r_end - r_start);
            let a = a_start + ratio * delta;
            sampled.push((r * a.cos(), r * a.sin()));
        }
        sampled.push((r_end * a_end.cos(), r_end * a_end.sin()));
    }
    sampled
}
