# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller specification for the Windows x64 one-folder release."""

import os
from pathlib import Path
import runpy
import sys

from PyInstaller.utils.hooks import collect_data_files
from PyInstaller.utils.win32 import versioninfo


# PyInstaller exposes SPECPATH as the directory containing this specification.
project_root = Path(SPECPATH).resolve().parent
src_root = project_root / "src"
package_root = src_root / "jv_curve_analyzer"
resource_root = package_root / "resources"

for required in (
    resource_root / "jv_curve_analyzer.svg",
    resource_root / "jv_curve_analyzer.ico",
    resource_root / "author" / "viktor_github_avatar.png",
):
    if not required.is_file():
        raise FileNotFoundError(f"Required release resource is missing: {required}")

release = runpy.run_path(str(package_root / "version.py"))
release_version = release["__version__"]
version_namespace = {
    **vars(versioninfo),
    "VERSION": release_version,
    "VERSION_TUPLE": (*map(int, release_version.split(".")), 0),
    "AUTHOR": release["AUTHOR_NAME"],
    "COPYRIGHT": f"Copyright {release['__release_date__'][-4:]} {release['AUTHOR_NAME']}",
}
windows_metadata = eval(
    (project_root / "packaging" / "windows_version_info.txt").read_text(encoding="utf-8"),
    version_namespace,
)

resource_datas = []
if resource_root.is_dir():
    resource_datas = [
        (
            str(path),
            str(Path("jv_curve_analyzer/resources") / path.relative_to(resource_root).parent),
        )
        for path in resource_root.rglob("*")
        if path.is_file() and path.suffix.lower() in {".svg", ".ico", ".png"}
    ]

# PyInstaller's Matplotlib hook normally supplies mpl-data. Keeping it explicit in
# the spec makes the portable build self-contained if hook behavior changes.
datas = [*resource_datas, *collect_data_files("matplotlib")]

icon_path = resource_root / "jv_curve_analyzer.ico"
icon = str(icon_path) if icon_path.is_file() else None

# Dependency analysis falls back to PATH. An unrelated application's ICU DLL can
# shadow the Windows ICU required by Qt, producing an EXE that builds but cannot
# import QtCore. Package hooks still supply their own explicit search directories.
# Apply this in the spec so direct PyInstaller calls have the same safe behavior.
inherited_path = os.environ.get("PATH")
try:
    if sys.platform == "win32":
        windows_root = Path(os.environ["SystemRoot"])
        os.environ["PATH"] = os.pathsep.join(
            map(
                str,
                (
                    windows_root / "System32",
                    windows_root,
                    Path(sys.executable).parent,
                    Path(sys.base_prefix),
                ),
            )
        )
    a = Analysis(
        [str(package_root / "__main__.py")],
        pathex=[str(src_root)],
        binaries=[],
        datas=datas,
        hiddenimports=[
            "PySide6.QtPrintSupport",
            "PySide6.QtSvg",
            "matplotlib.backends.backend_agg",
            "matplotlib.backends.backend_qtagg",
            "matplotlib.backends.backend_svg",
        ],
        hookspath=[],
        hooksconfig={},
        runtime_hooks=[],
        excludes=["black", "mypy", "pytest", "ruff", "tests"],
        noarchive=False,
        optimize=0,
    )
finally:
    if inherited_path is None:
        os.environ.pop("PATH", None)
    else:
        os.environ["PATH"] = inherited_path
# The analyzer never opens the upstream gallery datasets. Keep all examples,
# including unrelated CSVs, out of the portable distribution.
a.datas = [
    entry for entry in a.datas
    if not entry[0].replace("\\", "/").startswith("matplotlib/mpl-data/sample_data/")
]
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="JV Curve Analyzer",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    icon=icon,
    version=windows_metadata,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="JV Curve Analyzer",
)
