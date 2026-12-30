//! Deterministic SVG 1.1 document builder shared across PNG and PDF exports.

use std::fmt::Write as _;

/// Stroke attributes for SVG lines, polylines, polygons, paths, and outlines.
#[derive(Debug, Clone, PartialEq)]
pub struct StrokeStyle {
    /// Stroke color (CSS hex or color name).
    pub color: String,
    /// Stroke width in SVG user units.
    pub width: f64,
    /// Stroke opacity in `[0.0, 1.0]`.
    pub opacity: f64,
    /// Optional SVG `stroke-dasharray` specification (e.g. `"4,3"`).
    pub dasharray: Option<String>,
    /// SVG `stroke-linecap` attribute value.
    pub linecap: &'static str,
}

impl Default for StrokeStyle {
    fn default() -> Self {
        Self {
            color: "#333333".to_string(),
            width: 1.0,
            opacity: 1.0,
            dasharray: None,
            linecap: "round",
        }
    }
}

impl StrokeStyle {
    /// Solid stroke with the given color and width.
    #[must_use]
    pub fn solid(color: impl Into<String>, width: f64) -> Self {
        Self {
            color: color.into(),
            width,
            ..Self::default()
        }
    }

    /// Dashed stroke with the given color, width, and dasharray string.
    #[must_use]
    pub fn dashed(color: impl Into<String>, width: f64, dasharray: impl Into<String>) -> Self {
        Self {
            color: color.into(),
            width,
            dasharray: Some(dasharray.into()),
            ..Self::default()
        }
    }

    /// Return a copy of this style with the specified opacity.
    #[must_use]
    pub fn with_opacity(mut self, opacity: f64) -> Self {
        self.opacity = opacity;
        self
    }
}

/// Text attributes for SVG labels.
#[derive(Debug, Clone, PartialEq)]
pub struct TextStyle {
    /// Font size in SVG user units.
    pub font_size: f64,
    /// Text fill color.
    pub fill: String,
    /// SVG `text-anchor` value (`"start"`, `"middle"`, `"end"`).
    pub anchor: &'static str,
    /// SVG `font-weight` value (`"normal"`, `"bold"`, etc.).
    pub weight: &'static str,
    /// SVG `font-family` value.
    pub font_family: &'static str,
}

impl Default for TextStyle {
    fn default() -> Self {
        Self {
            font_size: 10.0,
            fill: "#111111".to_string(),
            anchor: "middle",
            weight: "normal",
            font_family: "sans-serif",
        }
    }
}

/// Structured SVG 1.1 document builder.
#[derive(Debug, Clone)]
pub struct SvgDocument {
    width: f64,
    height: f64,
    view_box: Option<(f64, f64, f64, f64)>,
    background: Option<String>,
    defs: Vec<String>,
    body: Vec<String>,
    open_groups: usize,
}

impl SvgDocument {
    /// Create a new SVG document with the given physical width and height (in pt/px units).
    #[must_use]
    pub fn new(width: f64, height: f64) -> Self {
        Self {
            width,
            height,
            view_box: None,
            background: None,
            defs: Vec::new(),
            body: Vec::new(),
            open_groups: 0,
        }
    }

    /// Set a custom SVG `viewBox`.
    #[must_use]
    pub fn with_view_box(mut self, min_x: f64, min_y: f64, width: f64, height: f64) -> Self {
        self.view_box = Some((min_x, min_y, width, height));
        self
    }

    /// Fill the entire canvas with a background color.
    #[must_use]
    pub fn with_background(mut self, color: impl Into<String>) -> Self {
        self.background = Some(color.into());
        self
    }

    /// Register a rectangular `<clipPath>` in `<defs>`.
    pub fn add_clip_rect(&mut self, id: &str, x: f64, y: f64, width: f64, height: f64) {
        let escaped_id = xml_escape(id);
        self.defs.push(format!(
            r#"<clipPath id="{escaped_id}"><rect x="{}" y="{}" width="{}" height="{}"/></clipPath>"#,
            fmt_num(x),
            fmt_num(y),
            fmt_num(width),
            fmt_num(height)
        ));
    }

    /// Open a `<g>` group with optional id, clip-path id, and opacity.
    pub fn begin_group(&mut self, id: Option<&str>, clip_path: Option<&str>, opacity: Option<f64>) {
        let mut tag = String::from("<g");
        if let Some(gid) = id {
            let _ = write!(tag, r#" id="{}""#, xml_escape(gid));
        }
        if let Some(cp) = clip_path {
            let _ = write!(tag, r#" clip-path="url(#{})""#, xml_escape(cp));
        }
        if let Some(op) = opacity {
            let _ = write!(tag, r#" opacity="{}""#, fmt_num(op));
        }
        tag.push('>');
        self.body.push(tag);
        self.open_groups += 1;
    }

    /// Close the most recently opened `<g>` group.
    pub fn end_group(&mut self) {
        if self.open_groups > 0 {
            self.body.push("</g>".to_string());
            self.open_groups -= 1;
        }
    }

    /// Append a `<rect>` element.
    #[allow(clippy::too_many_arguments)]
    pub fn add_rect(
        &mut self,
        x: f64,
        y: f64,
        width: f64,
        height: f64,
        fill: Option<&str>,
        stroke: Option<&StrokeStyle>,
        rx: Option<f64>,
    ) {
        let mut el = format!(
            r#"<rect x="{}" y="{}" width="{}" height="{}""#,
            fmt_num(x),
            fmt_num(y),
            fmt_num(width),
            fmt_num(height)
        );
        if let Some(r) = rx {
            let _ = write!(el, r#" rx="{}" ry="{}""#, fmt_num(r), fmt_num(r));
        }
        write_fill_attr(&mut el, fill);
        write_stroke_attrs(&mut el, stroke);
        el.push_str("/>");
        self.body.push(el);
    }

    /// Append a `<circle>` element.
    pub fn add_circle(
        &mut self,
        cx: f64,
        cy: f64,
        r: f64,
        fill: Option<&str>,
        stroke: Option<&StrokeStyle>,
    ) {
        let mut el = format!(
            r#"<circle cx="{}" cy="{}" r="{}""#,
            fmt_num(cx),
            fmt_num(cy),
            fmt_num(r)
        );
        write_fill_attr(&mut el, fill);
        write_stroke_attrs(&mut el, stroke);
        el.push_str("/>");
        self.body.push(el);
    }

    /// Append a `<line>` element.
    pub fn add_line(&mut self, p0: (f64, f64), p1: (f64, f64), stroke: &StrokeStyle) {
        let mut el = format!(
            r#"<line x1="{}" y1="{}" x2="{}" y2="{}" fill="none""#,
            fmt_num(p0.0),
            fmt_num(p0.1),
            fmt_num(p1.0),
            fmt_num(p1.1)
        );
        write_stroke_attrs(&mut el, Some(stroke));
        el.push_str("/>");
        self.body.push(el);
    }

    /// Append a `<polyline>` element.
    pub fn add_polyline(&mut self, points: &[(f64, f64)], stroke: &StrokeStyle) {
        if points.len() < 2 {
            return;
        }
        let mut el = format!(r#"<polyline points="{}" fill="none""#, fmt_points(points));
        write_stroke_attrs(&mut el, Some(stroke));
        el.push_str("/>");
        self.body.push(el);
    }

    /// Append a `<polygon>` element.
    pub fn add_polygon(
        &mut self,
        points: &[(f64, f64)],
        fill: Option<&str>,
        stroke: Option<&StrokeStyle>,
    ) {
        if points.len() < 3 {
            return;
        }
        let mut el = format!(r#"<polygon points="{}""#, fmt_points(points));
        write_fill_attr(&mut el, fill);
        write_stroke_attrs(&mut el, stroke);
        el.push_str("/>");
        self.body.push(el);
    }

    /// Append a `<path>` element using raw SVG path commands `d`.
    pub fn add_path(&mut self, d: &str, fill: Option<&str>, stroke: Option<&StrokeStyle>) {
        let mut el = format!(r#"<path d="{}""#, xml_escape(d));
        write_fill_attr(&mut el, fill);
        write_stroke_attrs(&mut el, stroke);
        el.push_str("/>");
        self.body.push(el);
    }

    /// Append an XML-escaped `<text>` element centered vertically with `dominant-baseline="central"`.
    pub fn add_text(&mut self, x: f64, y: f64, text: &str, style: &TextStyle) {
        let el = format!(
            r#"<text x="{}" y="{}" font-family="{}" font-size="{}" font-weight="{}" fill="{}" text-anchor="{}" dominant-baseline="central">{}</text>"#,
            fmt_num(x),
            fmt_num(y),
            xml_escape(style.font_family),
            fmt_num(style.font_size),
            xml_escape(style.weight),
            xml_escape(&style.fill),
            xml_escape(style.anchor),
            xml_escape(text)
        );
        self.body.push(el);
    }

    /// Append a directed line segment ending in a triangular `<polygon>` arrowhead.
    ///
    /// Using an explicit polygon guarantees consistent rendering across `resvg` and `svg2pdf`.
    /// Zero-length or ultra-short segments are handled safely without panicking.
    pub fn add_arrow_segment(
        &mut self,
        p0: (f64, f64),
        p1: (f64, f64),
        stroke: &StrokeStyle,
        arrow_len: f64,
        arrow_width: f64,
        shrink_target: f64,
    ) {
        let dx = p1.0 - p0.0;
        let dy = p1.1 - p0.1;
        let len = dx.hypot(dy);
        if len <= 1e-9 {
            return;
        }
        let ux = dx / len;
        let uy = dy / len;
        let avail = len - shrink_target.max(0.0);
        if avail <= 1e-6 {
            return;
        }

        let tip = (p0.0 + ux * avail, p0.1 + uy * avail);
        let eff_len = arrow_len.max(0.0).min(avail);
        let shaft_end = (tip.0 - ux * eff_len, tip.1 - uy * eff_len);
        if avail - eff_len > 1e-6 {
            self.add_line(p0, shaft_end, stroke);
        }

        if eff_len > 1e-6 && arrow_width > 1e-6 {
            let half_w = 0.5 * arrow_width * (eff_len / arrow_len.max(eff_len));
            let nx = -uy;
            let ny = ux;
            let left = (shaft_end.0 + nx * half_w, shaft_end.1 + ny * half_w);
            let right = (shaft_end.0 - nx * half_w, shaft_end.1 - ny * half_w);
            let mut el = format!(
                r#"<polygon points="{}" fill="{}""#,
                fmt_points(&[tip, left, right]),
                xml_escape(&stroke.color)
            );
            if (stroke.opacity - 1.0).abs() > 1e-6 {
                let _ = write!(el, r#" fill-opacity="{}""#, fmt_num(stroke.opacity));
            }
            el.push_str(r#" stroke="none"/>"#);
            self.body.push(el);
        }
    }

    /// Render the document to a deterministic SVG 1.1 string.
    #[must_use]
    pub fn to_svg_string(&self) -> String {
        let (vb_x, vb_y, vb_w, vb_h) = self.view_box.unwrap_or((0.0, 0.0, self.width, self.height));
        let mut out = String::new();
        let _ = writeln!(out, r#"<?xml version="1.0" encoding="UTF-8"?>"#);
        let _ = writeln!(
            out,
            r#"<svg xmlns="http://www.w3.org/2000/svg" version="1.1" width="{}" height="{}" viewBox="{} {} {} {}">"#,
            fmt_num(self.width),
            fmt_num(self.height),
            fmt_num(vb_x),
            fmt_num(vb_y),
            fmt_num(vb_w),
            fmt_num(vb_h)
        );
        if !self.defs.is_empty() {
            out.push_str("<defs>\n");
            for def in &self.defs {
                out.push_str(def);
                out.push('\n');
            }
            out.push_str("</defs>\n");
        }
        if let Some(bg) = &self.background {
            let _ = writeln!(
                out,
                r#"<rect x="{}" y="{}" width="{}" height="{}" fill="{}"/>"#,
                fmt_num(vb_x),
                fmt_num(vb_y),
                fmt_num(vb_w),
                fmt_num(vb_h),
                xml_escape(bg)
            );
        }
        for line in &self.body {
            out.push_str(line);
            out.push('\n');
        }
        for _ in 0..self.open_groups {
            out.push_str("</g>\n");
        }
        out.push_str("</svg>\n");
        out
    }
}

fn fmt_num(v: f64) -> String {
    if !v.is_finite() {
        return "0".to_string();
    }
    let s = format!("{v:.4}");
    let trimmed = s.trim_end_matches('0').trim_end_matches('.');
    if trimmed == "-0" || trimmed.is_empty() {
        "0".to_string()
    } else {
        trimmed.to_string()
    }
}

fn fmt_points(points: &[(f64, f64)]) -> String {
    let mut out = String::new();
    for (i, &(x, y)) in points.iter().enumerate() {
        if i > 0 {
            out.push(' ');
        }
        let _ = write!(out, "{},{}", fmt_num(x), fmt_num(y));
    }
    out
}

fn write_fill_attr(out: &mut String, fill: Option<&str>) {
    match fill {
        Some(color) => {
            let _ = write!(out, r#" fill="{}""#, xml_escape(color));
        }
        None => out.push_str(r#" fill="none""#),
    }
}

fn write_stroke_attrs(out: &mut String, stroke: Option<&StrokeStyle>) {
    match stroke {
        Some(s) => {
            let _ = write!(
                out,
                r#" stroke="{}" stroke-width="{}" stroke-linecap="{}""#,
                xml_escape(&s.color),
                fmt_num(s.width),
                xml_escape(s.linecap)
            );
            if (s.opacity - 1.0).abs() > 1e-6 {
                let _ = write!(out, r#" stroke-opacity="{}""#, fmt_num(s.opacity));
            }
            if let Some(dash) = &s.dasharray {
                let _ = write!(out, r#" stroke-dasharray="{}""#, xml_escape(dash));
            }
        }
        None => out.push_str(r#" stroke="none""#),
    }
}

fn xml_escape(input: &str) -> String {
    let mut out = String::with_capacity(input.len());
    for ch in input.chars() {
        match ch {
            '&' => out.push_str("&amp;"),
            '<' => out.push_str("&lt;"),
            '>' => out.push_str("&gt;"),
            '"' => out.push_str("&quot;"),
            '\'' => out.push_str("&apos;"),
            _ => out.push(ch),
        }
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn builds_svg_with_escaped_text_and_auto_closed_group() {
        let mut doc = SvgDocument::new(200.0, 100.0).with_background("#ffffff");
        doc.add_clip_rect("c1", 0.0, 0.0, 100.0, 100.0);
        doc.begin_group(Some("g1"), Some("c1"), Some(0.5));
        doc.add_text(10.0, 20.0, "a < b & \"c\" 'd'", &TextStyle::default());
        let svg = doc.to_svg_string();
        assert!(svg.contains("<svg "));
        assert!(svg.contains(r#"clip-path="url(#c1)""#));
        assert!(svg.contains("a &lt; b &amp; &quot;c&quot; &apos;d&apos;"));
        assert!(svg.contains("</g>\n</svg>"));
    }

    #[test]
    fn arrow_handles_zero_and_short_segments_safely() {
        let mut doc = SvgDocument::new(100.0, 100.0);
        let style = StrokeStyle::solid("#000000", 1.2);
        doc.add_arrow_segment((10.0, 10.0), (10.0, 10.0), &style, 8.0, 5.0, 4.0);
        doc.add_arrow_segment((10.0, 10.0), (15.0, 10.0), &style, 8.0, 5.0, 10.0);
        doc.add_arrow_segment((10.0, 10.0), (15.0, 10.0), &style, 8.0, 5.0, 1.0);
        doc.add_arrow_segment((10.0, 50.0), (90.0, 50.0), &style, 8.0, 5.0, 6.0);
        let svg = doc.to_svg_string();
        assert_eq!(svg.matches("<polygon ").count(), 2);
        assert_eq!(svg.matches("<line ").count(), 1);
    }
}
