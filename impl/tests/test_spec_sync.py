"""The packaged schemas must stay byte-identical to the spec schemas."""

from pathlib import Path

import pytest

PKG = Path(__file__).resolve().parents[1] / "src" / "afdns" / "schemas"
SPEC = Path(__file__).resolve().parents[2] / "spec" / "schemas"


@pytest.mark.parametrize("name", ["manifest", "memo", "grant"])
def test_schema_copy_matches_spec(name: str) -> None:
    packaged = (PKG / f"{name}.schema.json").read_text(encoding="utf-8")
    source = (SPEC / f"{name}.schema.json").read_text(encoding="utf-8")
    assert packaged == source, f"{name} schema drifted from spec/schemas"
