# Release checklist

## Before creating a tag

1. Set the version and date in `src/jv_curve_analyzer/version.py`. Update the package README,
   release notes, artifact links and version test. Verify the official repository name.
2. Check that the public sample is synthetic. Exclude raw measurements, settings, logs, access
   credentials, machine paths, personal screenshots and developer-only build outputs.
3. Run the full Windows test suite, scientific tests and Ruff, Black and mypy. Review failures
   and skipped checks individually. Windows CI must execute the junction-cycle test.
4. Check the [manual matrix](MANUAL_UI_TESTS.md), including high-DPI screens and large PNGs.
   Compare the seven reference values. Review the actual PNG and SVG and decode the files.
5. Build with `scripts/build_windows.ps1`. Test the direct executable and a fresh extraction
   outside the repository. Verify the file version, product identity and expected runtime files.
6. Rehearse update staging, helper startup, replacement and rollback in an isolated folder.
   Confirm a neighboring user file is intact. Check failure and cancellation with no network.

## Publication

Push a tag such as `v1.0.1` matching the package version. Only the official repository can
publish with the included workflow. Inspect the completed jobs and the stable release page.
Verify both the portable ZIP and its `.zip.sha256` companion. Do not overwrite an existing
release with different bytes. Check that a previous version offers the release, that declining
does not change any file, and that the new version no longer offers itself.

The hosted Windows build exercises the native clipboard. A normal local build uses the
offscreen Qt clipboard for the copy checks so it leaves your desktop clipboard untouched.
For a post-publication check in a disposable extraction, run the following in PowerShell.
The executable exits with code zero when it finds the current release and the second
automatic check respects the 24-hour cooldown.

```powershell
$env:JV_RELEASE_CHECK_LATEST = '1'
try {
    $app = Start-Process -FilePath '.\JV Curve Analyzer.exe' -ArgumentList '--gui-smoke' -PassThru -Wait
    if ($app.ExitCode -ne 0) { throw "Release check failed ($($app.ExitCode))" }
} finally {
    Remove-Item Env:JV_RELEASE_CHECK_LATEST
}
```

Inspect the latest release's two assets and digest independently. Do not treat a successful
API check as a test of the full install path. Rehearse a confirmed upgrade and an interrupted
startup in separate copies, using a private test build instead of a public test tag.
