# J-V Curve Analyzer 1.0.0

## Architecture

The analysis pipeline reads one immutable content snapshot, parses the required CSV columns,
converts current to current density and keeps acquisition order for quality control.
The processed voltage array is stably sorted. Cached records have content fingerprints and a
bounded lifetime. Folder workers return results with generation identifiers so obsolete scans
cannot replace a newer selection. An in-progress scan disables export of stale results.

The preview and export paths share Matplotlib renderers. A plot snapshot captures the figure
size in inches when the user requests a copy or save. The export figure has the same full
canvas bounds and preview layout. It does not mutate the visible figure. The Qt legend and
details panel remain outside that canvas. PNG uses 300 DPI and faster lossless compression.
For PNG, the GUI thread draws a separate Agg figure at 300 DPI and takes a snapshot of its
pixels. A worker encodes the PNG. Clipboard publication reuses the RGBA pixels directly,
avoiding a second decode. Matplotlib and clipboard calls stay on the GUI thread. File checks
and publication run in workers. A generation check and cancellation flag protect closing
windows and prevent a late worker from replacing a newer request.

The portable updater separates release discovery, validation and installation. GitHub metadata
identifies one stable, versioned asset. A background worker verifies size, digest, archive
entries and Windows identity. An independent helper waits for the original program to exit,
backs up the managed files and waits for the new window to acknowledge startup. Other files in
the app folder stay in place. An error during replacement or startup triggers rollback.
A release digest verifies the download against the official repository. It is not an
independent code signature. The optional portable INI and the default per-user settings
are both outside the three managed paths. Updates verify an installed manifest before
replacement, reject extra runtime libraries at the root and retain the last verified backup.

## Windows qualification

The following measurements were taken during qualification on Windows 11 x64 with Python
3.14.5, Qt 6.11.1 and Matplotlib 3.11.1. They describe the tested workload on one machine.
The baseline is the initial 1.0 release candidate. Timings vary with the machine, desktop
load, monitor configuration and filesystem.

### Measurement and file integrity

Both the independent local instrument trace and the public synthetic trace yielded 91
points and the same seven metrics at 0.049 cm². The original file's digest and modification
time stayed unchanged. The tests retain the steep-slope warning for the public fixture.

| Metric | Reference |
| --- | ---: |
| Voc (V) | 0.786888898397 |
| Jsc (mA/cm²) | 32.97681915581352 |
| Vmpp (V) | 0.65647 |
| Jmpp (mA/cm²) | 30.793877551020408 |
| Pmax (mW/cm²) | 20.215256795918368 |
| FF | 0.7790352007778868 |
| PCE (%) | 20.215256795918368 |

A surplus field in the first data row could make the parser infer an index and shift the
measurement columns. A NUL byte could silently truncate a number. The reader now detects
both cases before analysis. Tests also cover a locked source and destination, concurrent
append, rename and deletion, malformed text, duplicate headers and non-finite data.
An unavailable UNC share was exercised with a local test endpoint. A failed folder request
keeps its pin. An older request can no longer undo a newer selection.

### Responsiveness

The batch test read 1,200 synthetic 91-point CSVs. It switched folders 15 times, changed
pixel area 35 times, repeated four cached scans and five CSV exports, and exercised window
minimize, maximize and restore. Each exported batch was validated row by row.

| Workload | Initial candidate | Optimized |
| --- | ---: | ---: |
| Cold folder analysis | 5.302 s | 4.423 s |
| Four cached scans, range per scan | 2.257–2.537 s | 1.207–1.275 s |
| Longest interval between 10 ms GUI timer ticks | 1,384 ms | 200 ms |
| Resolving 1,050 identical file names in different folders | 10.08 s | 0.02 s |

Sort keys are prepared once per row. Column autosizing measures a bounded sample.
Duplicate display names are resolved by grouping colliding path suffixes. Cached scans and
area changes did not reparse unchanged CSVs. Closing during active work took 6.54 ms in
this run. Resident memory rose from 195 to 224 MiB with 1,356 records in the cache.

The next table reports median button-handler times from three alternating runs per build.
The Qt offscreen window was 3840 × 2160, the plot was 1712 × 1672 logical pixels and the
300 DPI output was 4280 × 4180 pixels. An isolated clipboard received the plot MIME data.

| PNG action | Initial candidate | Optimized |
| --- | ---: | ---: |
| Copy one curve | 521 ms | 170 ms |
| Save one curve | 412 ms | 170 ms |
| Copy 100 curves | 540 ms | 198 ms |
| Save 100 curves | 452 ms | 208 ms |

Encoding continues after the button handler returns. Median time to clipboard completion
was about 459 ms for both selections. A separate 21-cycle test of 100-curve copy and save
kept two live figures after collection. Sampled resident memory peaked at 467 MiB and
ended at 326 MiB, up from 320 MiB. Thread counts returned to one Python and 32 native
threads at each sample. No unbounded figure growth was observed in this run.

### Layout and export

The matrix combined five Qt scale factors (100%, 125%, 150%, 175%, 200%), three display
sizes (1920 × 1080, 2560 × 1440, 3840 × 2160) and five selections (1, 18, 50, 100, 125).
The 125-row case confirmed the top-100 preview. Across 75 splitter changes and 300 copy
and save actions, the PNG dimensions followed the canvas at 300 DPI and the SVG viewBox
followed the same physical size at 72 points per inch. The external legend stayed outside
the SVG. Twenty-four comparisons found pixel-identical RGBA output with the earlier encoder.
An additional run covered 216 resizes and 48 exports. The longest timer interval was 298 ms.

Thirty native Qt layout cases exercised single and overlay views on an isolated Windows
desktop. These used software scaling. Small canvases now place the metrics box beside the
axes when needed. Windows table selection uses the system's paired highlight and text
colors to keep the selected measurements legible.

### Portable installation and rollback

The release pipeline checks the PE architecture, GUI subsystem, identity and version,
verifies the runtime manifest after extraction, and exercises the real executable.
The GUI smoke reads 18 synthetic files, checks About and Details, switches from one curve
to an overlay, decodes both export formats and checks CSV and settings persistence.
The optional INI is also checked through a normal application launch.

A private, earlier PyInstaller build exercised the update controller with a local copy of
the GitHub metadata and package stream. The helper waited for the old process, verified
the installed files, and started the replacement with a one-time acknowledgement. A
separate run terminated the new process before its main window was ready. The helper
restored and launched the previous version. Both runs preserved area, pins and an adjacent
user CSV. No test release was published. Other tests cover offline checks, cooldown,
cancelled downloads, malformed and oversized archives, changed files, insufficient space,
DLL search hazards, multiple instances, locked files and backup retention.

Power loss or termination of the helper during the multi-file switch can require manual
recovery. Keep the original folder, including any backup, and extract a verified package
in a new directory. Restore only the optional user INI. Never combine two runtimes.

## Validation boundaries

The public test curve is a synthetic 91-point regression fixture. Its seven metric expectations
match the established reference. The private instrument trace is excluded. Checks cover
numerical and parsing errors, scan cancellation, application shutdown, multi-selection,
clipboard formats, figure dimensions, update integrity, rollback and file preservation.

Windows tests include both offscreen Qt cases and packaged startup and export checks.
A large 300-DPI PNG can briefly occupy the UI thread during drawing. Physical mixed-monitor transitions,
disconnected network drives, and prolonged idle use depend on the host environment.
A limited observation cannot exclude an intermittent native hang. See the
[manual checks](MANUAL_UI_TESTS.md) for additional qualification.
