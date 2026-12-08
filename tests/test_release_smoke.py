from __future__ import annotations

from pathlib import Path

from jv_curve_analyzer.release_smoke import validate_reference_release_fixture

FIXTURE = Path(__file__).parent / "fixtures" / "Synthetic Cell 1.csv"


def test_release_smoke_pins_reference_scientific_behavior() -> None:
    record = validate_reference_release_fixture(FIXTURE)

    assert record.display_name == FIXTURE.name
    assert record.point_count == 91
