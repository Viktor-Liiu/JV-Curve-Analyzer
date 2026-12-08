# <img src="src/jv_curve_analyzer/resources/jv_curve_analyzer.svg" width="42" alt=""> J-V Curve Analyzer

![Windows 10 and 11 x64](https://img.shields.io/badge/Windows-10%20%7C%2011%20x64-0078D4)
![Python 3.14](https://img.shields.io/badge/Python-3.14-3776AB)
[![Stable release](https://img.shields.io/github/v/release/Viktor-Liiu/JV-Curve-Analyzer)](https://github.com/Viktor-Liiu/JV-Curve-Analyzer/releases/latest)
[![Windows tests](https://github.com/Viktor-Liiu/JV-Curve-Analyzer/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/Viktor-Liiu/JV-Curve-Analyzer/actions/workflows/tests.yml)

**Batch analysis and plotting for photovoltaic current-density–voltage measurements on Windows.**

**[Download Latest Release](https://github.com/Viktor-Liiu/JV-Curve-Analyzer/releases/latest)** · [Windows x64 ZIP for v1.0.0](https://github.com/Viktor-Liiu/JV-Curve-Analyzer/releases/download/v1.0.0/JV-Curve-Analyzer-v1.0.0-Windows-x64.zip) · [Report a problem](https://github.com/Viktor-Liiu/JV-Curve-Analyzer/issues)

Open a folder of instrument CSV files, compare devices, review quality warnings and copy a
figure straight into a report. The program processes measurements locally and leaves the
input files unchanged. No Python installation, database or account is required to use the
portable build.

![Windows application showing a batch of synthetic cells and the selected cell's J-V curve](docs/application.png)

| Single curve with measured MPP | Six-cell overlay |
|:---:|:---:|
| ![Single J-V export with Voc, Jsc, FF and PCE](docs/preview.png) | ![Six synthetic scans exported from the overlay canvas](docs/overlay.png) |

The screenshot and plots use synthetic scans. The curves illustrate the interface and do
not represent experimental results.

## Start in three steps

1. Choose the Windows x64 ZIP from the [latest release](https://github.com/Viktor-Liiu/JV-Curve-Analyzer/releases/latest). The v1.1.1 build includes Box Plot Analyzer and five interface languages.
2. Extract the entire archive to its own writable folder on Windows 10 or 11 (x64).
   Keep `JV Curve Analyzer.exe`, `_internal` and `README.txt` together. Double-click the EXE
   in the extracted folder. No administrator privileges are needed.
3. Select your measurement folder and verify **Pixel Area** before comparing efficiencies.
   Select one row to inspect a curve or Ctrl/Shift-select rows to overlay them.

The executable is unsigned. You can check the download with
`Get-FileHash .\JV-Curve-Analyzer-v1.1.1-Windows-x64.zip -Algorithm SHA256` in PowerShell
and compare it with the accompanying `.zip.sha256` file. Use the release assets for the
Windows app. GitHub's source archives are for developers.

**Carrying your preferences between PCs** is optional. By default, the app uses your Windows
profile so earlier preferences remain available. To start a separate portable profile,
close the app and create an empty file named `JV Curve Analyzer.portable.ini` beside the EXE.
Check that Windows hasn't added a `.txt` extension. On the next launch, preferences and
Quick Access pins use that file. Keep it with the app when moving the folder. Pins use
absolute paths and may need to be updated if drive letters change. The INI can contain
private paths. Keep it out of shared ZIPs. Diagnostic logs remain in your Windows profile.

## What the software reads

Use comma-delimited UTF-8 CSV files, optionally with a BOM. One file should contain one scan.
The column names below are case-sensitive and the current must be in **amperes**.

```csv
V (V),I (A)
-0.85,-0.00020
-0.75,0.00050
-0.60,0.00140
-0.40,0.00152
-0.20,0.00157
0.00,0.00160
0.05,0.00161
```

Try the [synthetic 91-point sample](tests/fixtures/Synthetic%20Cell%201.csv) for a reproducible example.
At 0.049 cm² it produces Voc 0.786889 V, Jsc 32.9768 mA/cm², FF 0.779035 and PCE 20.2153%.
The steep-slope warning is intentional. This fixture is constructed for regression testing.

Extra columns, blank lines and comment lines beginning with `#` are ignored. Invalid numeric
pairs are omitted with a warning. Parsing needs at least three finite pairs. Quality control
can still reject a short or incomplete scan. An unreadable file receives its own invalid row.
Files containing embedded NUL bytes or inconsistent extra fields should be re-exported from
the instrument. Keep the original measurements for comparison.

## How metrics are calculated

The fixed measurement profile uses **V = −Vinput**, **J = 1000 × I / A** in mA/cm², and
**100 mW/cm²** irradiance. The pixel area A defaults to 0.049 cm² and is editable.
Verify the instrument's polarity, area and units before using the results.

| Metric | Method |
| --- | --- |
| Jsc (mA/cm²) | Short-circuit current density, linearly interpolated at V = 0 without extrapolation |
| Voc (V) | Open-circuit voltage at the linearly interpolated current-zero crossing. For a typical positive Jsc, the first nonnegative crossing is preferred |
| Vmpp (V), Jmpp (mA/cm²) | Voltage and current density at the measured generating point with the largest eligible V × J |
| Pmax | Vmpp × Jmpp in mW/cm² |
| FF | Pmax / (Voc × Jsc), reported as a fraction |
| PCE | 100 × Pmax / incident power density, reported as a percentage |

The original acquisition order is retained for quality checks. Metrics use a voltage-sorted
copy, without smoothing, fitting or automated outlier removal. **Scan Direction** in the
CSV is fixed to `reverse` by the instrument profile. It cannot classify forward/reverse pairs
or establish hysteresis. The desktop workflow uses the generic J-V quality policy.

## Review and export

- **Include Subfolders** scans recursively. **Refresh** re-reads the selected folder.
  Right-click a folder to pin it in Quick Access.
- **Details** shows metrics, measurement information and warning explanations. Review
  warnings and exclude invalid rows as appropriate before calculating batch statistics.
- **Overlays** show up to 50 curves with a full legend or 51–100 with thinner lines.
  Above 100 plottable curves you can preview the highest-PCE 100. The table selection remains intact.
- **Plot** controls markers, the power area, the ideal rectangle, the metric box and the grid.
  **Limits** changes display bounds only. Use **Auto Limits** to reset them.
- **Copy PNG / Save PNG / Copy SVG / Save SVG** use the current plot canvas. Resize the
  window or drag a splitter before exporting. The aspect ratio, margins and relative text
  sizes follow the preview. PNG is rendered at 300 DPI, so its pixel count can exceed the
  screen pixel count. SVG remains vector-based. The outside interactive overlay legend,
  table and controls are excluded. Transparent backgrounds are optional.
- **Export CSV** includes every record in the current scan, including warning and invalid
  rows, in natural path order. Table sorting and selection do not restrict the exported batch.
  The file uses UTF-8 with BOM and preserves numerical precision.

## Interface language

The Windows application starts in English. Choose **Language** → **English**,
**简体中文**, **繁體中文**, **Русский** or **日本語** and restart the application.
Your choice stays in the current settings profile. Scientific figure labels,
CSV headers and copied diagnostic reports remain in English. File names,
group names and custom titles keep the exact text you entered.

## Box Plot Analyzer · Windows v1.1

![Four box plots comparing 80 synthetic measurements in four groups](docs/box-plots.png)

The example uses synthetic measurements. The steep-slope warnings are intentional.

1. Open **Box Plot Analyzer** with **Ctrl+B**. The workspace starts with the current
   results and selection. **Add CSVs** and **Add folder** append measurements from
   other locations. Set the area before importing. Each file keeps its own area.
2. Ctrl-click files 1, 3 and 5, choose **+ New group**, and name the group Control.
   Repeat for files 2, 4 and 6. Shift-click selects a range. You can also right-click
   selected rows in the main results table to create a group.
3. Select a group and assign files to it. A file moves out of its old group when
   reassigned. Unassigned files stay available. Drag a group to reorder it, or
   double-click to change its name and color. File identity uses the full path.
4. Hover over a box for summary statistics or over a point for its source. Click a
   point to review its J-V curve and quality details. Right-click to move, exclude
   or restore it. Double-click an empty part of a panel to enlarge it or return to
   the overview. **Statistics** shows all four metrics for every group.
5. In **Plot settings**, customize axes, titles, markers, box colors, ticks and
   spacing. Save a style template for future projects. FF initially uses percent.
   Changing to a fraction converts the FF bounds and step. Manual limits only affect
   presentation. Jitter moves points horizontally and remains stable across redraws.
6. **Export** copies or saves the current view as SVG or PNG. Select 300 or 600 DPI
   for PNG. You can also save four separate figures and either CSV table. The grouped
   measurements CSV includes file paths, pixel areas and review decisions. Transparent
   backgrounds are optional. The PNG limit is 80 megapixels per image.

### Number labels and titles

In **Plot settings → Values**, select any combination of **Maximum**, **Minimum**,
**Mean**, **Median**, **Q1** and **Q3**. They start off. The controls for lines and
markers work independently. Automatic precision uses four significant digits.
You can also choose 0–6 decimal places. Values outside a manual axis range stay
in the statistics and are hidden in the plot. PNG and SVG exports use the same settings.

**Plot settings → Text → Title style** switches between the default **Short names**
(Voc, Jsc, FF, PCE) and **Full names**. A custom title in **Axes** takes precedence.
Clear the custom field to use the selected style. Projects and templates saved
by v1.1.0 retain their original long titles and visible statistic labels.

### Reading the statistics

Each included file contributes at most one finite value to each metric. An absent
metric can reduce that panel's sample count. Warnings remain included. Invalid rows
start excluded and require a recorded manual review. No outliers are dropped from
the calculations. Inspect the underlying data before overriding a quality decision.

The box spans the 25th and 75th percentiles with the median inside. Quantiles use
linear interpolation at zero-based rank `(n − 1) × p`. The default whiskers reach
the most extreme observations inside the 1.5 × IQR fences. Other choices include
min–max, 5–95%, 10–90%, mean ± SD and mean ± SE. Min and max always refer to actual
observations. SD uses the sample denominator n − 1. SE is SD divided by √n. Both
are unavailable for one observation. This version reports descriptive statistics only.

### Saving a project

Save a `.jvbox` file with **Ctrl+S**. It contains file references, source hashes,
areas, groups, exclusions, review state and plotting options. Keep the original
measurements in place. On opening, the application reanalyzes the source CSVs and
excludes changed or unavailable sources pending review. Network and linked paths
require explicit re-import. Save projects separately from the program directory.
Review paths before sharing a project or table. Close the workspace before updating.

## Updates and privacy

The portable app checks [GitHub Releases](https://github.com/Viktor-Liiu/JV-Curve-Analyzer/releases)
in the background on launch, at most once per 24 hours after a successful check.
Use **Help → Check for Updates** at any time, or uncheck **Automatically check for updates**
for offline-only operation. Analysis works without a network connection.

A newer stable version prompts you before downloading and restarting. The app checks the
ZIP size and SHA-256 digest, validates the package and Windows version information, stages
the new runtime, saves the old one in a local `.jv-backup-…` folder and restarts automatically.
If startup fails, the helper attempts to restore the previous files. Keep the app on a
writable local drive with enough free space. Close other copies before updating.
No further manual extraction is required. The updater checks the installed runtime against
its manifest before replacement. Leave the three packaged entries unchanged. Keep your
measurements and exports in a separate data folder. If you modify a managed file, restore
the original package in a fresh folder and copy your optional INI across.
Versions before 1.0 require one manual download. Source checkouts never overwrite themselves.

Only the official repository supplies updates. GitHub receives normal HTTPS connection
metadata and the app version. No CSV contents, local paths, or analysis results are sent.
The checksums protect download integrity. They do not provide an independent publisher signature.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| No results | Select a folder with CSV files, enable subfolders if needed, then refresh |
| Missing or implausible metrics | Check the two headers, units, area, polarity and coverage of both zero crossings |
| Cropped data | Switch back to Auto Limits |
| Update unavailable | Check connectivity, available space and folder permissions. A fresh ZIP is also available on Releases |
| Power loss during an update | Keep the old folder and any backups intact. Extract a verified ZIP into a new folder. If you used portable settings, copy only your INI into the new folder |
| Unresponsive window | Record the operation and number of curves. Run with `--diagnostics` and review local logs before sharing |

[Privacy and local data](docs/PRIVACY_AND_OFFLINE_BEHAVIOR.md) · [Engineering report](docs/IMPLEMENTATION_REPORT.md) · [Validation checklist](docs/RELEASE_CHECKLIST.md) · [Change history](CHANGELOG.md)

## Build from source

Use 64-bit Python 3.14 and [uv](https://docs.astral.sh/uv/) on Windows.

```powershell
uv sync --frozen --all-extras --python 3.14
uv run python -m jv_curve_analyzer
$env:QT_QPA_PLATFORM = "offscreen"
uv run pytest -q -p no:cacheprovider
uv run ruff check .
uv run black --check .
uv run mypy src
.\scripts\build_windows.ps1
```

The build script runs regression checks, packages the app with PyInstaller, tests the
executable and a freshly extracted ZIP, and produces the archive and its checksum under
`release/`. The [Windows workflow](.github/workflows/build-windows.yml) builds on main
and on request. A matching stable `vX.Y.Z` tag in the official repository enables publication
after validation. The [test workflow](.github/workflows/tests.yml) also runs on pull requests.

## Author and license

Developed by [Xuanyu (Viktor) Liu](https://github.com/Viktor-Liiu).
Copyright © 2026 Xuanyu (Viktor) Liu. This repository currently has no software license file.
Third-party components retain their respective licenses.
