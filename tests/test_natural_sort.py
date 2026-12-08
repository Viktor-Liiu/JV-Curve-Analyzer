from __future__ import annotations

from pathlib import Path

from jv_curve_analyzer.core.natural_sort import natural_sort_key


def test_superscripts_in_source_names_are_text() -> None:
    assert natural_sort_key("1²3.csv") < natural_sort_key("1²4.csv")


def test_natural_sort_orders_numeric_file_names() -> None:
    values = ["Pixel 10.csv", "Pixel 2.csv", "Pixel 1.csv"]

    assert sorted(values, key=natural_sort_key) == [
        "Pixel 1.csv",
        "Pixel 2.csv",
        "Pixel 10.csv",
    ]


def test_natural_sort_is_case_insensitive_and_normalizes_slashes() -> None:
    values = [
        Path("Sample 10") / "Pixel 1.csv",
        Path("sample 2") / "Pixel 10.csv",
        Path("Sample 2") / "pixel 2.csv",
    ]

    assert sorted(values, key=natural_sort_key) == [
        Path("Sample 2") / "pixel 2.csv",
        Path("sample 2") / "Pixel 10.csv",
        Path("Sample 10") / "Pixel 1.csv",
    ]
    assert natural_sort_key("Sample 2/Pixel 1.csv") == natural_sort_key(r"Sample 2\Pixel 1.csv")
