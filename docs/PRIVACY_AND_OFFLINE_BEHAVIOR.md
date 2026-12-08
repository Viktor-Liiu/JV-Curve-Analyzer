# Privacy and offline behavior

J-V Curve Analyzer is designed as a local, offline-first Windows desktop application. It does not
require an account, cloud service, database, or Internet connection to analyze measurements. The
app has no analytics, advertising or remote artwork downloads.

## GitHub update checks in 1.0.0

Five seconds after a normal portable launch, if enabled and no check succeeded in the last
24 hours, a background worker asks GitHub for the latest stable release. Disable automatic
checks under **Help → Automatically check for updates**. Manual checks remain available.
GitHub receives normal HTTPS request metadata, including the public IP address and an
application user agent with the installed version. Requests contain no measurement data,
file paths, account tokens or device identifiers. When the API omits the asset digest the
app reads a small checksum file. Downloading and applying a new program requires confirmation.
The updater validates the ZIP hash and Windows version, keeps a local backup of the previous
runtime and waits for the replacement window to open. Source runs never self-replace.

## Measurement data

Measurement CSV files are read-only inputs. The application reads them to parse and analyze J-V
curves, but does not rename, move, edit, or delete them. It does not upload curve arrays,
measurement filenames, calculated metrics, or QC results.

The application never writes back to measurement CSV files. User-requested output can include:

- analysis CSV export;
- PNG or SVG plot save;
- PNG or SVG clipboard copy; or
- copying About/System Information text to the clipboard.

Exports are written to the destination chosen by the user. The analyzer's overwrite checks protect
measurement and unknown CSV files from being replaced by an analysis export.

Separately, normal operation maintains local application settings and rotating logs as described
below.

## Local settings and logs

Qt stores per-user settings for window geometry, splitter sizes, the last selected folder, Quick
Access pins, plot choices, manual axis limits, and the last plot-export directory. On Windows the
exact storage location is chosen by `QSettings` and is shown in About/System Information.
An optional `JV Curve Analyzer.portable.ini` file next to the Windows executable selects
a separate local profile. This file can include absolute folder paths. Keep it private.

Application logs are stored under:

```text
%LOCALAPPDATA%\Viktor Liu\J-V Curve Analyzer\logs\
```

Logs can contain operational metadata and local paths, including a selected or scanned folder.
They do not intentionally record curve arrays or source CSV contents. Rotating logs are limited to
the current file plus three backups of up to approximately 1 MB each.

Opt-in diagnostics can additionally record:

- timer and deferred-callback names;
- filesystem-model signal names;
- worker lifecycle and thread-role metadata;
- draw and settings-save counts;
- heartbeat delay, CPU time, memory use, Python thread count, and Windows process thread count; and
- a compact Python thread-name/ID/alive/daemon map plus Python thread stacks when a UI stall is
  detected.

Diagnostic events are kept in a bounded in-memory ring before they are written to the log. Python
stack traces and local paths can still reveal usernames, directory names, or installed software,
so review logs before sharing them publicly. Native process dumps and Windows Performance Recorder
traces can contain substantially more process and system data and should be handled as sensitive
debugging artifacts.

The pre-stack thread map contains scheduler metadata only: declared Python thread names,
interpreter identifiers, native identifiers, and alive/daemon flags. It does not include thread
targets, arguments, curve data, filenames, or credentials. The stack dump that follows can still
contain source paths and must be reviewed separately.

In diagnostics mode, the existing background diagnostics observer writes one `[IDLE_HEALTH]`
state summary every 60 seconds. A normal on-time 100 ms Qt heartbeat is arithmetic-only; a delayed
recovery tick can write one fallback state/event log. Ordinary launches do not enable this
monitor, and there is no telemetry destination; diagnostic output goes only to the same local
rotating application log and console.

## Quick Access, mapped drives, and UNC paths

Saved Quick Access paths are retained without checking their current existence during model
construction. They use a generic local folder icon and begin with an unknown availability state.
A selected Quick Access or remembered folder is validated using at most two daemon probes before it is
opened in the ordinary folder tree.

The folder tree disables `QFileSystemModel` change watching, custom directory icons and symlink resolution. Explicit
Refresh asks the model to gather the selected location again. These policies reduce background
Windows Shell activity and avoid synchronous startup icon/existence probes for saved network
locations.

Windows may nevertheless use SMB, a mapped-drive provider, DNS, shell components, or other local
OS services when:

- a mapped drive is visible in the all-drives tree;
- a remembered remote folder is validated after startup;
- the user opens or expands a mapped drive or UNC-backed location;
- the user chooses a remote export location; or
- an external diagnostic tool captures system activity.

Those are operating-system filesystem requests, not application telemetry. A remote path can still
be slow or unavailable. Saved-path probes and export filesystem work run outside the Qt
main thread. Test the actual network provider used by your lab with the
[manual test notes](MANUAL_UI_TESTS.md).

Copy System Info replaces executable/settings/log paths with a redaction marker;
those paths remain visible locally in About. Clipboard publication is verified and failures are
shown without terminating the application. User-selected exports are still local/remote filesystem
writes to the chosen destination, never uploads to an application service.

## External links and local assets

The About dialog includes the verified author profile:

<https://github.com/Viktor-Liiu>

Opening that link is a deliberate user action and hands the URL to the default browser. Network
access, browser history, and any GitHub cookies are then controlled by the browser, GitHub, and the
user's network configuration.

The author avatar is a packaged local resource. About does not fetch it from GitHub at runtime.
The development-time source and attribution are recorded in the implementation/release
documentation.

The build checks the About portrait in the executable and again after extracting the ZIP.
See the [asset provenance](AVATAR_PROVENANCE.md) for its SHA-256 digest.

## Sharing a diagnostic report

Before sharing logs, screenshots, dumps, ETL traces, copied system information, or settings
exports:

1. Review visible folder names, usernames, machine names, mapped-drive letters, and UNC servers.
2. Remove measurement files and any unrelated application data from the capture bundle.
3. Prefer the smallest artifact that still demonstrates the problem.
4. Share native dumps only with a trusted maintainer through an appropriate private channel.

The repository intentionally ignores common logs, dumps, traces, local settings exports, build
outputs, and temporary capture directories.
