from __future__ import annotations

from pathlib import Path

from jv_curve_analyzer.services.folder_scanner import resolve_display_names


def test_nonrecursive_and_unique_recursive_files_use_base_names() -> None:
    paths = [Path("Sample 1") / "Pixel 1.csv", Path("Sample 2") / "Pixel 2.csv"]

    nonrecursive = resolve_display_names(paths, include_subfolders=False)
    recursive = resolve_display_names(paths, include_subfolders=True)

    assert nonrecursive == {
        paths[0]: "Pixel 1.csv",
        paths[1]: "Pixel 2.csv",
    }
    assert recursive == nonrecursive


def test_duplicate_base_names_use_shortest_unique_windows_suffix() -> None:
    first = Path("Sample 01") / "Pixel 1.csv"
    second = Path("Sample 02") / "Pixel 1.csv"

    labels = resolve_display_names([first, second], include_subfolders=True)

    assert labels[first] == r"Sample 01\Pixel 1.csv"
    assert labels[second] == r"Sample 02\Pixel 1.csv"


def test_each_duplicate_gets_its_own_shortest_case_insensitive_suffix() -> None:
    first = Path("Batch A") / "Run 1" / "Pixel.csv"
    second = Path("Batch B") / "Run 1" / "pixel.CSV"
    third = Path("Batch A") / "Run 2" / "Pixel.csv"

    labels = resolve_display_names([first, second, third], include_subfolders=True)

    assert labels[first] == r"Batch A\Run 1\Pixel.csv"
    assert labels[second] == r"Batch B\Run 1\pixel.CSV"
    assert labels[third] == r"Run 2\Pixel.csv"


def test_large_duplicate_group_retains_shortest_suffix_at_each_depth() -> None:
    paths = [Path(f"Batch {i}/Device 1/Pixel.csv") for i in range(1050)]
    short = Path("Device 1/Pixel.csv")
    other = Path("Batch 0/Device 2/pixel.CSV")
    labels = resolve_display_names([*paths, short, other], include_subfolders=True)
    assert len(set(labels.values())) == len(paths) + 2
    assert labels[short] == r"Device 1\Pixel.csv"
    assert labels[other] == r"Device 2\pixel.CSV"
    for index, path in enumerate(paths):
        assert labels[path] == rf"Batch {index}\Device 1\Pixel.csv"
