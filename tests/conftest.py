from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "samples" / "legacy-inventory"
FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def sample_source():
    def read(name: str) -> str:
        return (SAMPLE / "src/main/java/com/example/inventory" / name).read_text()
    return read
