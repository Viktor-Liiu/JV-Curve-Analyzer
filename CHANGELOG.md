# Changelog

## 1.1.1 — 2026-12-11

- Open **Box Plot Analyzer** with **Ctrl+B**. Group curves from multiple folders,
  compare Voc, Jsc, FF and PCE, and inspect individual measurements and group statistics.
- Save a project as `.jvbox`. Export one panel or all four as PNG or SVG with an
  optional transparent background, or save the data and statistics as CSV.
- Choose English (default), Simplified Chinese, Traditional Chinese, Russian or
  Japanese from the Language menu. Restart to apply the saved choice.
- Show minimum, maximum, mean, median, Q1 and Q3 values independently in box
  plots and exports. Choose automatic precision or zero to six decimal places.
- Use Voc, Jsc, FF and PCE as the default panel titles. Full names and custom
  titles remain available. Reopening a v1.1.0 project preserves its title style.

## 1.1.0 — 2026-12-08

- Open Box Plot Analyzer with Ctrl+B. Combine measurement folders, assign nonadjacent
  files to exclusive groups and inspect Voc, Jsc, FF and PCE side by side.
- Review source curves from individual points. Warning rows remain included. Invalid
  rows require review before any finite metrics can enter the statistics.
- Save groups, per-file areas, exclusions, reviews and plot settings as a local
  `.jvbox` project. Modified or missing sources are flagged when the project reopens.
- Customize axes, labels, statistical markers, colors and templates. Export the full
  figure or separate panels in SVG or 300/600 DPI PNG, and save both CSV tables.
- Preserve the existing measurement formulas, QC policy and Windows ZIP update format.

## 1.0.0 — 2026-12-08

- PNG and SVG copy and save actions follow the current plot canvas, including its aspect
  ratio, axis bounds, margins, markers, metric choices and transparency. PNG remains 300 DPI.
- Portable Windows builds can check GitHub Releases on launch or on demand. A confirmed
  update downloads in the background, validates the archive, backs up the old runtime and
  restarts the app. Analysis works offline.
- Keep settings and Quick Access pins beside the executable with an optional portable INI.
- Large PNG exports compress in the background. Batch sorting, repeated file names and
  rapid folder changes take less work on the UI thread.
- The parser rejects embedded NUL bytes and surplus fields that could shift the measurement
  columns. The measurement profile, formulas and QC thresholds are unchanged.
- A versioned Windows workflow tests builds and publishes a ZIP and SHA-256 file for
  matching release tags. The public regression sample is synthetic.

## Earlier versions

- **0.3.3** hardened content caching, cancellation, non-finite metrics, file publication,
  clipboard handling and Windows DLL discovery.
- **0.3.1–0.3.2** introduced responsive plot layouts, collapsible details and idle diagnostics.
- **0.3.0** added persistent axis limits and refined plot controls.
- **0.1–0.2** established the analysis, quality checks, batch selection and export workflows.
