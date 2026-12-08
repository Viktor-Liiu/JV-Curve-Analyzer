J-V CURVE ANALYZER 1.0.0
========================

J-V Curve Analyzer is a standalone Windows application for browsing,
analyzing, comparing, and exporting photovoltaic current-density/voltage curves.
It reads measurement CSV files without renaming, moving, editing, or deleting
them.

RUNNING THE PORTABLE APPLICATION
--------------------------------

1. Extract the entire ZIP archive to a dedicated folder you can write to.
2. Keep "JV Curve Analyzer.exe", "_internal" and "README.txt" together.
3. Double-click "JV Curve Analyzer.exe".

All analysis works offline, without administrator rights, an account or a
separate Python installation. The Windows binary is unsigned and may trigger
a SmartScreen warning.

Settings normally belong to your Windows profile. To keep a separate profile
with the app, close it and create an empty "JV Curve Analyzer.portable.ini"
beside the EXE before launching. Your preferences and Quick Access pins will
use that file. It can include private paths. Do not distribute it. Logs stay
in your Windows profile.

UPDATES
-------

The app checks GitHub Releases for stable updates. You can also check for
updates from Help. Save your work before accepting an update. The app verifies
the download against its SHA-256 digest, installs it and restarts. Keep
measurements and exports outside the application folder. A network connection
is required for updates. A failed check does not block local analysis.
Close other copies before updating. Do not edit README.txt or the files in
_internal. A verified update replaces the packaged files, leaves your optional
INI intact and keeps a backup of the previous version. If startup fails the
helper attempts to restore the backup. You can turn off automatic checks in
Help and check manually whenever you want.

MEASUREMENT FILES
-----------------

Input must be a comma-delimited UTF-8 CSV with the exact columns "V (V)" and
"I (A)". Voltage is inverted and current retains its source sign. The default
active pixel area is 0.049 cm^2 and can be changed in the toolbar. The fixed
measurement profile and scientific algorithms are described in the repository
README.

FOLDER NAVIGATION
-----------------

Quick Access provides Home, Desktop, Documents, Downloads, and persistent custom
pins. The ordinary folder tree keeps complete directory names and a horizontal
scrollbar. Selecting a deep folder reveals its basename while still allowing the
tree to be scrolled left to inspect parent folders.

PLOTS, LIMITS, AND EXPORT
-------------------------

The single-curve legend and selected Voc, Jsc, FF, and PCE rows share one
lower-left information box. Plot controls independently show or hide curve
elements, legend entries, metric rows, and the grid.

Axis limits are display-only. Auto Limits derives the range from the curves
actually shown. Apply Limits activates validated manual X/Y bounds that persist
across selection, overlay, refresh, and export changes without recalculating any
metric or modifying source data.

Copy PNG, Save PNG, Copy SVG and Save SVG follow the current plot size and
aspect ratio. Resize the plot before copying or saving to change the output.
Choose Transparent background to remove the background fill. Multi-curve
previews use a separate scrollable interactive legend. For selections above
100 plottable curves, you can preview the highest-PCE 100 while keeping the
full table selection.

ABOUT AND SUPPORT INFORMATION
-----------------------------

Help > About J-V Curve Analyzer shows application/release identity, the author
profile, capability summaries, runtime information, measurement settings, and
paths needed for diagnostics. Copy System Info creates a plain-text report with
machine and network paths redacted.

The author profile is:

    Xuanyu (Viktor) Liu
    https://github.com/Viktor-Liiu

DEVELOPMENT AND BUILD
---------------------

From a source checkout:

    uv sync --extra dev
    uv run python -m jv_curve_analyzer

Run validation and create the Windows package with:

    uv run pytest
    uv run ruff check .
    uv run black --check .
    uv run mypy src
    .\scripts\build_windows.ps1

The build requires 64-bit Python 3.14, runs scientific and packaged-GUI smoke
checks, and writes:

    .\release\JV-Curve-Analyzer-v1.0.0-Windows-x64.zip
    .\release\JV-Curve-Analyzer-v1.0.0-Windows-x64.zip.sha256

The local build creates files only. On the official GitHub repository,
pushing a matching stable vX.Y.Z tag triggers the tested release workflow.

Version: 1.0.0
Release date: December 8, 2026
Release channel: Stable Release
Author: Xuanyu (Viktor) Liu
