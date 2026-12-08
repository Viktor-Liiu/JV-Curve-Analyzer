[CmdletBinding()]
param(
    [switch]$SkipTests,
    [switch]$SkipQualityChecks,
    [switch]$SkipReleaseSmoke
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

function Invoke-CheckedCommand {
    param(
        [Parameter(Mandatory = $true)]
        [string]$Description,

        [Parameter(Mandatory = $true)]
        [string]$FilePath,

        [Parameter(Mandatory = $true)]
        [string[]]$ArgumentList
    )

    Write-Host "==> $Description"
    & $FilePath @ArgumentList
    $ExitCode = $LASTEXITCODE
    if ($ExitCode -ne 0) {
        throw "$Description failed with exit code $ExitCode."
    }
}

function Invoke-BoundedProcess {
    param(
        [Parameter(Mandatory = $true)]
        [string]$Description,

        [Parameter(Mandatory = $true)]
        [string]$FilePath,

        [Parameter(Mandatory = $true)]
        [string[]]$ArgumentList,

        [int]$TimeoutMilliseconds = 60000,

        [string]$WorkingDirectory = (Get-Location).Path
    )

    Write-Host "==> $Description"
    $Process = Start-Process `
        -FilePath $FilePath `
        -ArgumentList $ArgumentList `
        -WorkingDirectory $WorkingDirectory `
        -WindowStyle Hidden `
        -PassThru
    if (-not $Process.WaitForExit($TimeoutMilliseconds)) {
        if (-not $Process.HasExited) {
            $Process.Kill()
            [void]$Process.WaitForExit(5000)
        }
        throw "$Description timed out after $($TimeoutMilliseconds / 1000) seconds."
    }
    if ($Process.ExitCode -ne 0) {
        throw "$Description failed with exit code $($Process.ExitCode)."
    }
}

function Invoke-CompressArchiveWithRetry {
    param(
        [Parameter(Mandatory = $true)]
        [string]$SourceDirectory,

        [Parameter(Mandatory = $true)]
        [string]$DestinationPath,

        [int]$MaximumAttempts = 6,

        [int]$RetryDelayMilliseconds = 1000
    )

    for ($Attempt = 1; $Attempt -le $MaximumAttempts; $Attempt++) {
        if (Test-Path -LiteralPath $DestinationPath) {
            Remove-Item -LiteralPath $DestinationPath -Force
        }
        try {
            Compress-Archive `
                -Path (Join-Path $SourceDirectory "*") `
                -DestinationPath $DestinationPath `
                -CompressionLevel Optimal `
                -ErrorAction Stop
            return
        }
        catch {
            if ($Attempt -eq $MaximumAttempts) {
                throw
            }
            Write-Warning (
                "Archive attempt $Attempt failed because a packaged file was temporarily " +
                "unavailable. Retrying in $RetryDelayMilliseconds ms."
            )
            Start-Sleep -Milliseconds $RetryDelayMilliseconds
        }
    }
}

function Get-VerifiedChildPath {
    param(
        [Parameter(Mandatory = $true)]
        [string]$ProjectRoot,

        [Parameter(Mandatory = $true)]
        [string]$CandidatePath
    )

    $Root = [System.IO.Path]::GetFullPath($ProjectRoot).TrimEnd('\', '/')
    $Candidate = [System.IO.Path]::GetFullPath($CandidatePath).TrimEnd('\', '/')
    $RootPrefix = $Root + [System.IO.Path]::DirectorySeparatorChar

    if (-not $Candidate.StartsWith($RootPrefix, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "Refusing to use a build target outside the repository: $Candidate"
    }

    # Lexical containment alone is insufficient when a build directory is a junction.
    $Ancestor = $Candidate
    while ($Ancestor.Length -ge $Root.Length) {
        if (Test-Path -LiteralPath $Ancestor) {
            $Item = Get-Item -LiteralPath $Ancestor -Force
            if (($Item.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0) {
                throw "Refusing to use a reparse-point build target: $Ancestor"
            }
        }
        if ($Ancestor -eq $Root) { break }
        $Ancestor = [System.IO.Path]::GetDirectoryName($Ancestor)
    }

    return $Candidate
}

function Preserve-VerifiedBuildTarget {
    param([string]$ProjectRoot, [string]$TargetPath)
    $VerifiedTarget = Get-VerifiedChildPath -ProjectRoot $ProjectRoot -CandidatePath $TargetPath
    if (Test-Path -LiteralPath $VerifiedTarget) {
        $BackupRoot = Get-VerifiedChildPath -ProjectRoot $ProjectRoot -CandidatePath (
            Join-Path $ProjectRoot ("build\previous-output-" + [guid]::NewGuid().ToString("N"))
        )
        New-Item -ItemType Directory -Path $BackupRoot | Out-Null
        $BackupTarget = Get-VerifiedChildPath -ProjectRoot $ProjectRoot -CandidatePath (
            Join-Path $BackupRoot ([System.IO.Path]::GetFileName($VerifiedTarget))
        )
        Write-Host "Preserving previous generated output: $VerifiedTarget -> $BackupTarget"
        Move-Item -LiteralPath $VerifiedTarget -Destination $BackupTarget
    }
}

function Remove-VerifiedBuildTarget {
    param(
        [Parameter(Mandatory = $true)]
        [string]$ProjectRoot,

        [Parameter(Mandatory = $true)]
        [string]$TargetPath
    )

    $VerifiedTarget = Get-VerifiedChildPath -ProjectRoot $ProjectRoot -CandidatePath $TargetPath
    if (Test-Path -LiteralPath $VerifiedTarget) {
        Write-Host "Removing previous build target: $VerifiedTarget"
        Remove-Item -LiteralPath $VerifiedTarget -Recurse -Force
    }
}

function Assert-PackagedMetadata {
    param(
        [Parameter(Mandatory = $true)]
        [string]$FilePath,

        [Parameter(Mandatory = $true)]
        [string]$ExpectedVersion
    )

    $VersionInfo = [System.Diagnostics.FileVersionInfo]::GetVersionInfo($FilePath)
    if ($VersionInfo.FileVersion -ne $ExpectedVersion) {
        throw "Packaged FileVersion '$($VersionInfo.FileVersion)' does not match '$ExpectedVersion'."
    }
    if ($VersionInfo.ProductVersion -ne $ExpectedVersion) {
        throw "Packaged ProductVersion '$($VersionInfo.ProductVersion)' does not match '$ExpectedVersion'."
    }
    if ($VersionInfo.FileDescription -ne "J-V Curve Analyzer") {
        throw "Packaged FileDescription is unexpected: '$($VersionInfo.FileDescription)'."
    }
    if ($VersionInfo.ProductName -ne "J-V Curve Analyzer") {
        throw "Packaged ProductName is unexpected: '$($VersionInfo.ProductName)'."
    }
    Write-Host (
        "Validated package metadata: FileVersion=$($VersionInfo.FileVersion) " +
        "ProductVersion=$($VersionInfo.ProductVersion)"
    )
}

$ProjectRoot = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot ".."))
$ProjectRoot = (Resolve-Path -LiteralPath $ProjectRoot).Path
$PyProjectPath = Join-Path $ProjectRoot "pyproject.toml"
$LockPath = Join-Path $ProjectRoot "uv.lock"
$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
$SpecPath = Join-Path $ProjectRoot "packaging\JVCurveAnalyzer.spec"
$ReleaseReadme = Join-Path $ProjectRoot "packaging\README.txt"
$SmokeFixture = Join-Path $ProjectRoot "tests\fixtures\Synthetic Cell 1.csv"
$RunId = [guid]::NewGuid().ToString("N")
$PytestBaseTemp = Get-VerifiedChildPath `
    -ProjectRoot $ProjectRoot `
    -CandidatePath (Join-Path $ProjectRoot ".tmp_pytest_build_$PID-$RunId")
$ScientificPytestBaseTemp = Get-VerifiedChildPath `
    -ProjectRoot $ProjectRoot `
    -CandidatePath (Join-Path $ProjectRoot ".tmp_pytest_science_build_$PID-$RunId")
$ScientificTestPaths = @(
    (Join-Path $ProjectRoot "tests\test_csv_parser.py"),
    (Join-Path $ProjectRoot "tests\test_processing.py"),
    (Join-Path $ProjectRoot "tests\test_metrics.py"),
    (Join-Path $ProjectRoot "tests\test_qc.py"),
    (Join-Path $ProjectRoot "tests\test_qc_policy.py"),
    (Join-Path $ProjectRoot "tests\test_reference_curve.py"),
    (Join-Path $ProjectRoot "tests\test_release_smoke.py")
)

$RequiredPaths = @($PyProjectPath, $LockPath, $SpecPath, $ReleaseReadme, $SmokeFixture)
$RequiredPaths += $ScientificTestPaths
foreach ($RequiredPath in $RequiredPaths) {
    if (-not (Test-Path -LiteralPath $RequiredPath -PathType Leaf)) {
        throw "Required build input is missing: $RequiredPath"
    }
}

if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
    throw "Project Python was not found at '$Python'. Run 'uv sync --frozen --all-extras --python 3.14' first."
}

Push-Location $ProjectRoot
try {
    $PointerSizeOutput = & $Python -c "import struct; print(struct.calcsize('P'))"
    if ($LASTEXITCODE -ne 0) {
        throw "Unable to determine the project Python interpreter architecture."
    }
    $PointerSize = ([string]$PointerSizeOutput).Trim()
    if ($PointerSize -ne "8") {
        throw "The Windows-x64 package requires a 64-bit Python interpreter; detected pointer size $PointerSize byte(s)."
    }

    $VersionOutput = & $Python -c "from jv_curve_analyzer.version import __version__; print(__version__)"
    if ($LASTEXITCODE -ne 0) {
        throw "Unable to read the application version from the project environment."
    }
    $Version = ([string]$VersionOutput).Trim()
    if ($Version -cnotmatch '^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$') {
        throw "Application version '$Version' is not suitable for a release filename."
    }

    $WorkRoot = Get-VerifiedChildPath -ProjectRoot $ProjectRoot -CandidatePath (Join-Path $ProjectRoot "build\pyinstaller")
    $DistRoot = Get-VerifiedChildPath -ProjectRoot $ProjectRoot -CandidatePath (Join-Path $ProjectRoot "dist")
    $DistAppDir = Get-VerifiedChildPath -ProjectRoot $ProjectRoot -CandidatePath (Join-Path $DistRoot "JV Curve Analyzer")
    $ReleaseRoot = Get-VerifiedChildPath -ProjectRoot $ProjectRoot -CandidatePath (Join-Path $ProjectRoot "release")
    $ReleaseAppDir = Get-VerifiedChildPath -ProjectRoot $ProjectRoot -CandidatePath (Join-Path $ReleaseRoot "JV Curve Analyzer")
    $ZipName = "JV-Curve-Analyzer-v$Version-Windows-x64.zip"
    $ZipPath = Get-VerifiedChildPath -ProjectRoot $ProjectRoot -CandidatePath (Join-Path $ReleaseRoot $ZipName)
    $ChecksumPath = Get-VerifiedChildPath -ProjectRoot $ProjectRoot -CandidatePath "$ZipPath.sha256"

    if (-not $SkipTests) {
        $PreviousTestQtPlatform = [System.Environment]::GetEnvironmentVariable(
            "QT_QPA_PLATFORM",
            [System.EnvironmentVariableTarget]::Process
        )
        try {
            # The complete Qt suite uses the same deterministic platform locally and in CI.
            # Native behavior is validated separately against both packaged executables below.
            $env:QT_QPA_PLATFORM = "offscreen"
            Invoke-CheckedCommand -Description "Tests" -FilePath $Python -ArgumentList @(
                "-m", "pytest", "--basetemp", $PytestBaseTemp, "-q", "-p", "no:cacheprovider"
            )
            Invoke-CheckedCommand `
                -Description "Focused scientific regression tests" `
                -FilePath $Python `
                -ArgumentList (@(
                    "-m", "pytest",
                    "--basetemp", $ScientificPytestBaseTemp,
                    "-q", "-p", "no:cacheprovider"
                ) + $ScientificTestPaths)
        }
        finally {
            [System.Environment]::SetEnvironmentVariable(
                "QT_QPA_PLATFORM",
                $PreviousTestQtPlatform,
                [System.EnvironmentVariableTarget]::Process
            )
        }
    }
    else {
        Write-Warning "Skipping tests because -SkipTests was supplied."
    }

    if (-not $SkipQualityChecks) {
        Invoke-CheckedCommand -Description "Ruff" -FilePath $Python -ArgumentList @(
            "-m", "ruff", "check", "."
        )
        Invoke-CheckedCommand -Description "Black formatting check" -FilePath $Python -ArgumentList @(
            "-m", "black", "--check", "."
        )
        Invoke-CheckedCommand -Description "mypy" -FilePath $Python -ArgumentList @(
            "-m", "mypy", "src"
        )
    }
    else {
        Write-Warning "Skipping Ruff, Black, and mypy because -SkipQualityChecks was supplied."
    }

    Preserve-VerifiedBuildTarget -ProjectRoot $ProjectRoot -TargetPath $WorkRoot
    Preserve-VerifiedBuildTarget -ProjectRoot $ProjectRoot -TargetPath $DistAppDir
    Preserve-VerifiedBuildTarget -ProjectRoot $ProjectRoot -TargetPath $ReleaseAppDir
    Preserve-VerifiedBuildTarget -ProjectRoot $ProjectRoot -TargetPath $ZipPath
    Preserve-VerifiedBuildTarget -ProjectRoot $ProjectRoot -TargetPath $ChecksumPath

    New-Item -ItemType Directory -Path $WorkRoot -Force | Out-Null
    New-Item -ItemType Directory -Path $DistRoot -Force | Out-Null
    New-Item -ItemType Directory -Path $ReleaseRoot -Force | Out-Null

    Invoke-CheckedCommand -Description "PyInstaller portable build" -FilePath $Python -ArgumentList @(
        "-m", "PyInstaller",
        "--clean",
        "--noconfirm",
        "--workpath", $WorkRoot,
        "--distpath", $DistRoot,
        $SpecPath
    )

    $OutputExe = Join-Path $DistAppDir "JV Curve Analyzer.exe"
    $InternalDir = Join-Path $DistAppDir "_internal"
    if (-not (Test-Path -LiteralPath $OutputExe -PathType Leaf)) {
        throw "PyInstaller completed without the expected executable: $OutputExe"
    }
    if (-not (Test-Path -LiteralPath $InternalDir -PathType Container)) {
        throw "PyInstaller completed without the expected runtime directory: $InternalDir"
    }
    Assert-PackagedMetadata -FilePath $OutputExe -ExpectedVersion $Version

    if (-not $SkipReleaseSmoke) {
        Invoke-BoundedProcess `
            -Description "Packaged reference-curve smoke test" `
            -FilePath $OutputExe `
            -ArgumentList @("--release-smoke", ('"' + $SmokeFixture + '"'))

        $PreviousQtPlatform = [System.Environment]::GetEnvironmentVariable(
            "QT_QPA_PLATFORM",
            [System.EnvironmentVariableTarget]::Process
        )
        try {
            $env:QT_QPA_PLATFORM = "windows"
            Invoke-BoundedProcess `
                -Description "Native packaged splash, GUI, Details, folder-tree, and About smoke test" `
                -FilePath $OutputExe `
                -ArgumentList @("--gui-smoke")
        }
        finally {
            [System.Environment]::SetEnvironmentVariable(
                "QT_QPA_PLATFORM",
                $PreviousQtPlatform,
                [System.EnvironmentVariableTarget]::Process
            )
        }
    }
    else {
        Write-Warning "Skipping the packaged executable smoke tests because -SkipReleaseSmoke was supplied."
    }

    New-Item -ItemType Directory -Path $ReleaseAppDir -Force | Out-Null
    Copy-Item -Path (Join-Path $DistAppDir "*") -Destination $ReleaseAppDir -Recurse -Force
    Copy-Item -LiteralPath $ReleaseReadme -Destination (Join-Path $ReleaseAppDir "README.txt") -Force

    $ManifestScript = @'
import sys
from pathlib import Path
from jv_curve_analyzer.services.update_install import write_runtime_manifest
write_runtime_manifest(Path(sys.argv[1]))
'@
    Invoke-CheckedCommand -Description "Record managed runtime hashes" -FilePath $Python -ArgumentList @(
        "-c", $ManifestScript, $ReleaseAppDir
    )

    Write-Host "==> Creating $ZipName"
    Invoke-CompressArchiveWithRetry `
        -SourceDirectory $ReleaseAppDir `
        -DestinationPath $ZipPath
    if (-not (Test-Path -LiteralPath $ZipPath -PathType Leaf)) {
        throw "Archive creation did not produce the expected ZIP: $ZipPath"
    }

    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $Archive = [System.IO.Compression.ZipFile]::OpenRead($ZipPath)
    try {
        $EntryNames = @($Archive.Entries | ForEach-Object { $_.FullName.Replace('\', '/') })
        $ArchiveEntryCount = $Archive.Entries.Count
        $ArchiveUncompressedBytes = [int64](
            ($Archive.Entries | Measure-Object -Property Length -Sum).Sum
        )
        foreach ($RequiredEntry in @(
            "JV Curve Analyzer.exe",
            "README.txt",
            "_internal/jv-runtime.sha256",
            "_internal/python314.dll",
            "_internal/base_library.zip",
            "_internal/PySide6/QtCore.pyd",
            "_internal/PySide6/plugins/platforms/qwindows.dll",
            "_internal/jv_curve_analyzer/resources/author/viktor_github_avatar.png"
        )) {
            if ($EntryNames -notcontains $RequiredEntry) {
                throw "Release archive is missing required entry '$RequiredEntry'."
            }
        }
        if (-not ($EntryNames | Where-Object { $_.StartsWith("_internal/") })) {
            throw "Release archive is missing the _internal runtime directory."
        }
        $Unexpected = @($EntryNames | Where-Object {
            $_ -match '(?i)(^|/)(__pycache__|\.venv|\.git|\.pytest_cache)(/|$)|\.(csv|log|pyc|dmp|ini)$|/direct_url\.json$|/icuuc\.dll$'
        })
        if ($Unexpected.Count) {
            throw "Unexpected private, development or conflicting runtime files: $Unexpected"
        }
    }
    finally {
        $Archive.Dispose()
    }

    # A portable build must also satisfy the installed client's update checks.
    # Run them against the actual archive and Windows resources before publishing.
    $UpdateCheck = @'
import sys
import zipfile
from pathlib import Path
import pefile
from jv_curve_analyzer.services.update_install import _check_binary, _entries
with zipfile.ZipFile(sys.argv[1]) as archive:
    _entries(archive)
with pefile.PE(sys.argv[2], fast_load=True) as pe:
    if pe.FILE_HEADER.Machine != 0x8664 or pe.OPTIONAL_HEADER.Subsystem != 2:
        raise SystemExit("Expected an x64 Windows GUI executable")
_check_binary(Path(sys.argv[2]), sys.argv[3])
'@
    Invoke-CheckedCommand -Description "Update package compatibility" -FilePath $Python -ArgumentList @(
        "-c", $UpdateCheck, $ZipPath, $OutputExe, $Version
    )

    $ExtractionParent = [System.IO.Path]::GetTempPath()
    $ExtractionRoot = Get-VerifiedChildPath `
        -ProjectRoot $ExtractionParent `
        -CandidatePath (Join-Path $ExtractionParent ("jv-release-validation-" + [guid]::NewGuid().ToString("N")))
    New-Item -ItemType Directory -Path $ExtractionRoot -Force | Out-Null
    try {
        Write-Host "==> Validating freshly extracted portable ZIP"
        Expand-Archive -LiteralPath $ZipPath -DestinationPath $ExtractionRoot -Force
        $ExtractedExe = Join-Path $ExtractionRoot "JV Curve Analyzer.exe"
        $ExtractedAvatar = Join-Path `
            $ExtractionRoot `
            "_internal\jv_curve_analyzer\resources\author\viktor_github_avatar.png"
        if (-not (Test-Path -LiteralPath $ExtractedExe -PathType Leaf)) {
            throw "Fresh extraction is missing the executable: $ExtractedExe"
        }
        if (-not (Test-Path -LiteralPath $ExtractedAvatar -PathType Leaf)) {
            throw "Fresh extraction is missing the packaged author avatar: $ExtractedAvatar"
        }
        Assert-PackagedMetadata -FilePath $ExtractedExe -ExpectedVersion $Version
        $ManifestCheck = @'
import sys
from pathlib import Path
from jv_curve_analyzer.services.update_install import _verify_installation
_verify_installation(Path(sys.argv[1]))
'@
        Invoke-CheckedCommand -Description "Verify extracted runtime hashes" -FilePath $Python -ArgumentList @(
            "-c", $ManifestCheck, $ExtractionRoot
        )
        $ExtractedFixture = Join-Path $ExtractionRoot "reference.csv"
        Copy-Item -LiteralPath $SmokeFixture -Destination $ExtractedFixture

        if (-not $SkipReleaseSmoke) {
            Invoke-BoundedProcess `
                -Description "Freshly extracted reference-curve smoke test" `
                -FilePath $ExtractedExe `
                -ArgumentList @("--release-smoke", ('"' + $ExtractedFixture + '"')) `
                -WorkingDirectory $ExtractionRoot

            $PreviousExtractedQtPlatform = [System.Environment]::GetEnvironmentVariable(
                "QT_QPA_PLATFORM",
                [System.EnvironmentVariableTarget]::Process
            )
            try {
                # The offscreen platform provides a private clipboard for the copy checks.
                $env:QT_QPA_PLATFORM = "offscreen"
                Invoke-BoundedProcess -Description "Isolated Qt clipboard and settings smoke test" `
                    -FilePath $ExtractedExe -ArgumentList @("--gui-smoke") `
                    -WorkingDirectory $ExtractionRoot
                $PortableProfile = Join-Path $ExtractionRoot "JV Curve Analyzer.portable.ini"
                New-Item -ItemType File -Path $PortableProfile -ErrorAction Stop | Out-Null
                Invoke-BoundedProcess -Description "Normal start with isolated portable profile" `
                    -FilePath $ExtractedExe -ArgumentList @("--trace-idle", "3") `
                    -WorkingDirectory $ExtractionRoot
                if (-not (Select-String -LiteralPath $PortableProfile -SimpleMatch "geometry=" -Quiet)) {
                    throw "The normal launch did not save window geometry in the portable profile."
                }
                $env:QT_QPA_PLATFORM = "windows"
                Invoke-BoundedProcess `
                    -Description "Freshly extracted native splash, GUI, Details, folder-tree, and About smoke test" `
                    -FilePath $ExtractedExe `
                    -ArgumentList @("--gui-smoke") `
                    -WorkingDirectory $ExtractionRoot
            }
            finally {
                [System.Environment]::SetEnvironmentVariable(
                    "QT_QPA_PLATFORM",
                    $PreviousExtractedQtPlatform,
                    [System.EnvironmentVariableTarget]::Process
                )
            }
        }
    }
    finally {
        Remove-VerifiedBuildTarget -ProjectRoot $ExtractionParent -TargetPath $ExtractionRoot
    }

    $ExecutableBytes = (Get-Item -LiteralPath $OutputExe).Length
    $ZipBytes = (Get-Item -LiteralPath $ZipPath).Length
    $ExecutableSha256 = (Get-FileHash -Algorithm SHA256 -LiteralPath $OutputExe).Hash
    $ZipSha256 = (Get-FileHash -Algorithm SHA256 -LiteralPath $ZipPath).Hash
    if ($ExecutableSha256 -notmatch '^[0-9A-F]{64}$') {
        throw "Executable SHA-256 output is invalid: '$ExecutableSha256'."
    }
    if ($ZipSha256 -notmatch '^[0-9A-F]{64}$') {
        throw "ZIP SHA-256 output is invalid: '$ZipSha256'."
    }

    # Write a sha256sum-compatible sidecar only after all package validation has finished.
    $ChecksumLine = $ZipSha256.ToLowerInvariant() + "  " + $ZipName
    $ChecksumPath = Get-VerifiedChildPath -ProjectRoot $ProjectRoot -CandidatePath $ChecksumPath
    $ChecksumBytes = [System.Text.Encoding]::ASCII.GetBytes($ChecksumLine + [Environment]::NewLine)
    $ChecksumFile = [System.IO.File]::Open($ChecksumPath, [System.IO.FileMode]::CreateNew)
    try {
        $ChecksumFile.Write($ChecksumBytes, 0, $ChecksumBytes.Length)
    }
    finally {
        $ChecksumFile.Dispose()
    }

    Write-Host "Build complete: $OutputExe"
    Write-Host "Executable bytes: $ExecutableBytes"
    Write-Host "Executable SHA-256: $ExecutableSha256"
    Write-Host "Portable ZIP: $ZipPath"
    Write-Host "ZIP bytes: $ZipBytes"
    Write-Host "ZIP entries: $ArchiveEntryCount"
    Write-Host "ZIP uncompressed bytes: $ArchiveUncompressedBytes"
    Write-Host "ZIP SHA-256: $ZipSha256"
    Write-Host "Checksum file: $ChecksumPath"
}
finally {
    foreach ($TemporaryTestPath in @($PytestBaseTemp, $ScientificPytestBaseTemp)) {
        if (Test-Path -LiteralPath $TemporaryTestPath) {
            try {
                Remove-VerifiedBuildTarget -ProjectRoot $ProjectRoot -TargetPath $TemporaryTestPath
            }
            catch {
                Write-Warning "Could not remove temporary pytest directory '$TemporaryTestPath': $_"
            }
        }
    }
    Pop-Location
}
