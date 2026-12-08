# Manual Windows checks

Use a disposable copy of the app and the synthetic fixture in a dedicated folder. Do not
test overwrites, locked resources or interrupted upgrades against research data.

| Scenario | Expected result |
| --- | --- |
| Switch folders repeatedly while scanning, then change pixel area | Only the last request updates the table. Export is unavailable while results are stale |
| Resize the window and drag each splitter | The selected curve and axis limits persist, and its figures follow the current canvas |
| Copy and save both formats with and without transparency | PNG decodes at 300 DPI, SVG has matching proportions and the external Qt legend stays out of the plot |
| Select 1, 2, 50, 51, 100 and 101 curves | Preview mode follows the documented thresholds. Above 100 the full selection remains intact |
| Mix valid, warning and invalid rows | Invalid files remain in the results CSV. Invalid curves are not plotted |
| Leave an overlay idle and return to single-curve mode | No additional work is triggered by idle time, and the interface responds to selection |
| Disconnect a mapped drive, minimize and restore, then close | Local folders remain usable and close does not wait on stalled I/O |
| Move a window across physical monitors with different scaling | Labels, controls, plot bounds and figure proportions remain readable |
| Cancel an update, then try a corrupt ZIP or an unavailable network | The existing installation remains usable |
| Start a valid update, then simulate a startup failure in a test copy | The old application and user files remain recoverable |

Use `--diagnostics` to log event-loop delays, or `--trace-idle 900` for a timed observation.
If an intermittent hang recurs, collect a native process dump in a private location. Review all
logs and dumps for sensitive contents before sharing. An offscreen test cannot reproduce every
Windows driver, network or display configuration.
