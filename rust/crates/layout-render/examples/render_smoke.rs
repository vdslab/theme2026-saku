//! Smoke-render an SVG, PNG, and PDF demonstrating all shared rendering primitives.

use std::env;
use std::path::PathBuf;

use layout_render::{StrokeStyle, SvgDocument, TextStyle, write_svg_output};

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let prefix = env::args()
        .nth(1)
        .unwrap_or_else(|| "/tmp/layout_render_smoke".to_string());

    let mut doc = SvgDocument::new(360.0, 200.0).with_background("#ffffff");
    doc.add_clip_rect("domain", 60.0, 30.0, 240.0, 140.0);

    // Light gray periodic surroundings outside fundamental domain.
    doc.add_rect(0.0, 0.0, 60.0, 200.0, Some("#e8e8e8"), None, None);
    doc.add_rect(300.0, 0.0, 60.0, 200.0, Some("#e8e8e8"), None, None);
    doc.add_rect(60.0, 0.0, 240.0, 30.0, Some("#e8e8e8"), None, None);
    doc.add_rect(60.0, 170.0, 240.0, 30.0, Some("#e8e8e8"), None, None);

    // Clipped subtle layer guide inside fundamental domain.
    doc.begin_group(Some("guides"), Some("domain"), Some(0.8));
    let guide = StrokeStyle::dashed("#cbd5e1", 0.9, "3,3");
    doc.add_line((120.0, 0.0), (120.0, 200.0), &guide);
    doc.add_line((240.0, 0.0), (240.0, 200.0), &guide);
    doc.end_group();

    // Seam border.
    let seam = StrokeStyle::dashed("#8c959f", 1.2, "5,3");
    doc.add_rect(60.0, 30.0, 240.0, 140.0, None, Some(&seam), None);

    // Faded periodic continuation edge.
    doc.begin_group(Some("periodic"), None, Some(0.35));
    let fwd = StrokeStyle::solid("#333333", 1.2);
    doc.add_arrow_segment((240.0, 100.0), (340.0, 70.0), &fwd, 7.0, 4.5, 0.0);
    doc.end_group();

    // Forward solid black and backward orange dashed arrows.
    let bwd = StrokeStyle::dashed("#d55e00", 1.3, "4,3");
    doc.add_arrow_segment((120.0, 70.0), (240.0, 70.0), &fwd, 8.0, 5.0, 14.0);
    doc.add_arrow_segment((120.0, 70.0), (240.0, 130.0), &fwd, 8.0, 5.0, 14.0);
    doc.add_arrow_segment((240.0, 130.0), (120.0, 130.0), &bwd, 8.0, 5.0, 14.0);

    // Nodes and labels.
    let node_stroke = StrokeStyle::solid("#2b5c8f", 1.3);
    let label_style = TextStyle {
        font_size: 10.0,
        fill: "#17334a".to_string(),
        weight: "bold",
        ..TextStyle::default()
    };
    for (x, y, label) in [
        (120.0, 70.0, "v0"),
        (240.0, 70.0, "v1"),
        (240.0, 130.0, "v2"),
        (120.0, 130.0, "v3"),
    ] {
        doc.add_circle(x, y, 13.0, Some("#e8f1fa"), Some(&node_stroke));
        doc.add_text(x, y, label, &label_style);
    }

    let svg = doc.to_svg_string();
    for ext in ["svg", "png", "pdf"] {
        let out = PathBuf::from(format!("{prefix}.{ext}"));
        write_svg_output(&svg, &out, 144.0)?;
        println!("wrote {}", out.display());
    }
    Ok(())
}
