from __future__ import annotations

import os
import re
import runpy
import shutil
import subprocess
import sys
import tomllib
from importlib.metadata import version
from pathlib import Path

import pytest

from jv_curve_analyzer.version import (
    AUTHOR_NAME,
    GITHUB_REPOSITORY,
    __release_date__,
    __version__,
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]
EXPECTED_VERSION = __version__


@pytest.mark.skipif(sys.platform != "win32", reason="Windows DLL dependency resolution")
def test_spec_isolates_dll_search_from_inherited_path_and_restores_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from PyInstaller.depend.bindepend import resolve_library_path

    inherited = str(tmp_path / "unrelated-application") + os.pathsep + os.environ["PATH"]
    monkeypatch.setenv("PATH", inherited)
    windows_root = Path(os.environ["SystemRoot"])

    class AnalysisReached(Exception):
        pass

    def inspect_analysis(*args: object, **kwargs: object) -> None:
        assert str(tmp_path / "unrelated-application") not in os.environ["PATH"]
        assert Path(os.environ["PATH"].split(os.pathsep)[0]) == windows_root / "System32"
        # Exercise the actual resolver that previously collected the wrong ICU.
        resolved = resolve_library_path("icuuc.dll")
        assert resolved is not None
        assert Path(resolved).samefile(windows_root / "System32" / "icuuc.dll")
        raise AnalysisReached

    with pytest.raises(AnalysisReached):
        runpy.run_path(
            str(PROJECT_ROOT / "packaging" / "JVCurveAnalyzer.spec"),
            init_globals={
                "SPECPATH": str(PROJECT_ROOT / "packaging"),
                "Analysis": inspect_analysis,
            },
        )
    assert os.environ["PATH"] == inherited


def test_pyinstaller_spec_is_valid_python_and_configures_onedir_release() -> None:
    spec_path = PROJECT_ROOT / "packaging" / "JVCurveAnalyzer.spec"
    spec_text = spec_path.read_text(encoding="utf-8")

    compile(spec_text, str(spec_path), "exec")
    assert 'name="JV Curve Analyzer"' in spec_text
    assert "console=False" in spec_text
    assert 'collect_data_files("matplotlib")' in spec_text
    assert 'resource_root = package_root / "resources"' in spec_text
    assert "COLLECT(" in spec_text


def test_windows_build_script_has_guarded_release_pipeline() -> None:
    script = (PROJECT_ROOT / "scripts" / "build_windows.ps1").read_text(encoding="utf-8")

    assert "Get-VerifiedChildPath" in script
    assert ".venv\\Scripts\\python.exe" in script
    assert '-m", "pytest' in script
    assert '".tmp_pytest_build_$PID-$RunId"' in script
    assert '".tmp_pytest_science_build_$PID-$RunId"' in script
    assert '$RunId = [guid]::NewGuid().ToString("N")' in script
    assert "pe.FILE_HEADER.Machine != 0x8664" in script
    assert "pe.OPTIONAL_HEADER.Subsystem != 2" in script
    assert '"--basetemp", $PytestBaseTemp' in script
    assert "Focused scientific regression tests" in script
    assert "-ArgumentList (@(" in script
    assert ") + $ScientificTestPaths)" in script
    assert "tests\\test_reference_curve.py" in script
    assert "tests\\test_release_smoke.py" in script
    assert '-m", "PyInstaller' in script
    assert '"--release-smoke"' in script
    assert '"--gui-smoke"' in script
    assert "Synthetic Cell 1.csv" in script
    assert "struct.calcsize('P')" in script
    assert "requires a 64-bit Python interpreter" in script
    assert '$env:QT_QPA_PLATFORM = "offscreen"' in script
    assert '$env:QT_QPA_PLATFORM = "windows"' in script
    assert "$PreviousTestQtPlatform" in script
    assert "same deterministic platform locally and in CI" in script
    assert script.count("[System.Environment]::SetEnvironmentVariable(") == 3
    assert script.count("Invoke-BoundedProcess") == 7
    assert script.count('@("--gui-smoke")') == 3
    assert script.count('@("--release-smoke",') == 2
    assert '"--trace-idle", "3"' in script
    assert "JV Curve Analyzer.portable.ini" in script
    assert 'SimpleMatch "geometry="' in script
    assert "$Process.WaitForExit($TimeoutMilliseconds)" in script
    assert "$Process.Kill()" in script
    assert "Wait = $true" not in script
    assert "Assert-PackagedMetadata" in script
    assert "FileVersion" in script
    assert "ProductVersion" in script
    assert '"JV-Curve-Analyzer-v$Version-Windows-x64.zip"' in script
    assert "Invoke-CompressArchiveWithRetry" in script
    assert "write_runtime_manifest(Path(sys.argv[1]))" in script
    assert "_verify_installation(Path(sys.argv[1]))" in script
    assert "_internal/jv-runtime.sha256" in script
    assert "Isolated Qt clipboard" in script
    assert "_internal/jv_curve_analyzer/resources/author/viktor_github_avatar.png" in script
    for name in (
        "base_library.zip",
        "PySide6/QtCore.pyd",
        "PySide6/plugins/platforms/qwindows.dll",
    ):
        assert f'"_internal/{name}"' in script
    assert "MaximumAttempts = 6" in script
    assert "Start-Sleep -Milliseconds $RetryDelayMilliseconds" in script
    assert "Compress-Archive" in script
    assert "Expand-Archive" in script
    assert "jv-release-validation-" in script
    assert "-WorkingDirectory $ExtractionRoot" in script
    assert "$ExtractionParent = [System.IO.Path]::GetTempPath()" in script
    assert "Freshly extracted reference-curve smoke test" in script
    assert "Freshly extracted native splash" in script
    assert "_entries(archive)" in script
    assert "_check_binary(Path(sys.argv[2]), sys.argv[3])" in script
    assert '"-c", $UpdateCheck, $ZipPath, $OutputExe, $Version' in script
    assert script.count("Get-FileHash -Algorithm SHA256") == 2
    assert "Executable SHA-256:" in script
    assert "ZIP SHA-256:" in script
    assert '"$ZipPath.sha256"' in script
    assert (
        "Preserve-VerifiedBuildTarget -ProjectRoot $ProjectRoot -TargetPath $ChecksumPath" in script
    )
    assert "[System.IO.FileMode]::CreateNew" in script
    assert '$ZipSha256.ToLowerInvariant() + "  " + $ZipName' in script
    assert '"-m", "black", "--check", "."' in script
    assert "Perovskite Lab Tracker" not in script
    assert "\\Users\\" not in script


def test_release_readme_and_workflows_name_the_exact_artifact() -> None:
    expected_zip = f"JV-Curve-Analyzer-v{EXPECTED_VERSION}-Windows-x64.zip"
    readme = (PROJECT_ROOT / "packaging" / "README.txt").read_text(encoding="utf-8")
    tests_workflow = (PROJECT_ROOT / ".github" / "workflows" / "tests.yml").read_text(
        encoding="utf-8"
    )
    build_workflow = (PROJECT_ROOT / ".github" / "workflows" / "build-windows.yml").read_text(
        encoding="utf-8"
    )

    assert expected_zip in readme
    assert f"{expected_zip}.sha256" in readme
    assert f"Release date: {__release_date__}" in readme
    assert 'python-version: "3.14"' in tests_workflow
    assert "uv sync --frozen --all-extras" in tests_workflow
    assert "JV-Curve-Analyzer-v${{ env.APP_VERSION }}-Windows-x64.zip" in build_workflow
    assert "-SkipTests" not in build_workflow
    assert 'JV_RELEASE_TEST_CLIPBOARD: "1"' in build_workflow
    assert "actions/upload-artifact@" in build_workflow
    for workflow in (tests_workflow, build_workflow):
        assert "astral-sh/setup-uv@" in workflow
        pins = re.findall(r"uses: \S+@(\S+)", workflow)
        assert pins and all(re.fullmatch(r"[0-9a-f]{40}", pin) for pin in pins)
    assert "workflow_dispatch:" in build_workflow
    assert "workflow_dispatch:" in tests_workflow
    assert "softprops/action-gh-release" not in build_workflow
    assert "JV-Curve-Analyzer-v${{ env.APP_VERSION }}-Windows-x64.zip.sha256" in build_workflow


def test_tag_publication_is_separate_from_build_and_checks_the_release_identity() -> None:
    workflow = (PROJECT_ROOT / ".github/workflows/build-windows.yml").read_text(encoding="utf-8")
    build, publish = workflow.split("\n  publish:\n")
    assert "tags:" in build and "'v[0-9]+.[0-9]+.[0-9]+'" in build
    assert "contents: read" in build and "contents: write" not in build
    assert "persist-credentials: false" in build
    assert '$env:GITHUB_REF_NAME -cne "v$version"' in build
    assert "$repository -ne $env:GITHUB_REPOSITORY" in build
    assert "gh release" not in build.lower()
    assert "github.event_name == 'push' && github.ref_type == 'tag'" in publish
    assert "!github.event.deleted" in publish
    assert "needs: build" in publish and "contents: write" in publish
    assert "actions/checkout" not in publish
    assert "actions/download-artifact@" in publish
    assert "JV-Curve-Analyzer-${{ github.ref_name }}-Windows-x64" in publish
    assert "Get-FileHash -Algorithm SHA256 -LiteralPath $zip" in publish
    assert '$expected -cne "$digest  $zip"' in publish
    assert "$commit -ne $env:GITHUB_SHA" in publish
    assert 'gh release create $tag $zip "$zip.sha256"' in publish
    assert "--verify-tag" in publish and "--clobber" not in publish


def test_release_version_is_consistent_across_non_runtime_metadata() -> None:
    pyproject = tomllib.loads((PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    lock = tomllib.loads((PROJECT_ROOT / "uv.lock").read_text(encoding="utf-8"))
    windows_metadata = (PROJECT_ROOT / "packaging" / "windows_version_info.txt").read_text(
        encoding="utf-8"
    )

    locked_project = next(
        package for package in lock["package"] if package["name"] == "jv-curve-analyzer"
    )

    assert "version" in pyproject["project"]["dynamic"]
    assert pyproject["tool"]["setuptools"]["dynamic"]["version"]["attr"] == (
        "jv_curve_analyzer.version.__version__"
    )
    assert pyproject["project"]["authors"] == [{"name": "Xuanyu (Viktor) Liu"}]
    # Editable projects with dynamic metadata deliberately omit a fixed lock version.
    assert locked_project["source"] == {"editable": "."}
    assert version("jv-curve-analyzer") == EXPECTED_VERSION
    from PyInstaller.utils.win32 import versioninfo

    version_tuple = (*map(int, EXPECTED_VERSION.split(".")), 0)
    metadata = eval(
        windows_metadata,
        {
            **vars(versioninfo),
            "VERSION": EXPECTED_VERSION,
            "VERSION_TUPLE": version_tuple,
            "AUTHOR": AUTHOR_NAME,
            "COPYRIGHT": f"Copyright {__release_date__[-4:]} {AUTHOR_NAME}",
        },
    )
    assert isinstance(metadata, versioninfo.VSVersionInfo)
    encoded = metadata.toRaw()
    for value in (
        EXPECTED_VERSION,
        AUTHOR_NAME,
        "J-V Curve Analyzer",
        f"Copyright {__release_date__[-4:]}",
    ):
        assert value.encode("utf-16le") in encoded


def test_public_release_docs_avoid_machine_paths_and_unsupported_claims() -> None:
    release_docs = [
        PROJECT_ROOT / "README.md",
        PROJECT_ROOT / "CHANGELOG.md",
        PROJECT_ROOT / "packaging" / "README.txt",
        PROJECT_ROOT / "docs" / "MANUAL_UI_TESTS.md",
        PROJECT_ROOT / "docs" / "RELEASE_CHECKLIST.md",
        PROJECT_ROOT / "docs" / "IMPLEMENTATION_REPORT.md",
    ]
    combined = "\n".join(path.read_text(encoding="utf-8") for path in release_docs)
    readme = release_docs[0].read_text(encoding="utf-8")
    pyproject = tomllib.loads((PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8"))

    assert "\\Users\\" not in combined
    assert "/Users/" not in combined
    assert ".codex/attachments" not in combined
    assert ".codex\\attachments" not in combined
    assert f"https://github.com/{GITHUB_REPOSITORY}/releases" in readme
    assert "No repository-specific download URL is documented yet." not in readme
    assert "no software license file" in readme
    assert "license" not in pyproject["project"]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows PowerShell build guards")
def test_build_guards_execute_containment_reparse_and_preservation(tmp_path: Path) -> None:
    """Execute the actual functions without executing the release pipeline."""
    script_path = PROJECT_ROOT / "scripts" / "build_windows.ps1"
    # The parser selects function ASTs, not fragile source substring boundaries.
    command = r"""
param($Source, $Scratch)
$ErrorActionPreference = 'Stop'
$Ast = [System.Management.Automation.Language.Parser]::ParseFile($Source, [ref]$null, [ref]$null)
$Functions = $Ast.FindAll({
    param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst]
}, $false)
foreach ($Function in $Functions) { . ([scriptblock]::Create($Function.Extent.Text)) }
$Root = Join-Path $Scratch 'workspace'
$Outside = Join-Path $Scratch 'outside'
New-Item -ItemType Directory -Path $Root, $Outside | Out-Null
foreach ($Bad in @($Root, $Outside, (Join-Path $Root '..\outside\file'))) {
    $Rejected = $false
    try { Get-VerifiedChildPath $Root $Bad | Out-Null } catch { $Rejected = $true }
    if (-not $Rejected) { throw 'Containment guard accepted an unsafe target' }
}
$Output = Join-Path $Root 'dist\app'
New-Item -ItemType Directory -Path $Output | Out-Null
[IO.File]::WriteAllText((Join-Path $Output 'keep.txt'), 'original bytes')
Preserve-VerifiedBuildTarget $Root $Output
$Preserved = @(Get-ChildItem -LiteralPath (Join-Path $Root 'build') -Recurse -Filter keep.txt)
if ($Preserved.Count -ne 1 -or
    [IO.File]::ReadAllText($Preserved[0].FullName) -ne 'original bytes') {
    throw 'Previous generated output was not preserved intact'
}
$Link = Join-Path $Root 'junction'
try {
    New-Item -ItemType Junction -Path $Link -Target $Outside | Out-Null
} catch {
    # Sandboxed Windows accounts may have read-only access to reparse points.
    # Exercise the very same rejection on an existing junction without writing there.
    if ($env:CI -or $_.Exception.Message -notmatch 'Access is denied') { throw }
    $Root = [IO.Path]::GetPathRoot($env:SystemRoot)
    $Link = Join-Path $Root 'Documents and Settings'
    if ((Get-Item -LiteralPath $Link -Force).LinkType -ne 'Junction') { throw }
}
foreach ($Bad in @($Link, (Join-Path $Link 'not-created-yet'))) {
    $Rejected = $false
    try { Get-VerifiedChildPath $Root $Bad | Out-Null } catch {
        if ($_.Exception.Message -notlike '*reparse-point build target*') { throw }
        $Rejected = $true
    }
    if (-not $Rejected) { throw 'Reparse-point guard accepted a junction target' }
}
Write-Output 'BEHAVIORAL_GUARDS_PASSED'
"""
    harness = tmp_path / "build-guard-test.ps1"
    harness.write_text(command, encoding="utf-8")
    result = subprocess.run(
        [
            shutil.which("pwsh") or "powershell",
            "-NoProfile",
            "-File",
            str(harness),
            str(script_path),
            str(tmp_path),
        ],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "BEHAVIORAL_GUARDS_PASSED" in result.stdout
