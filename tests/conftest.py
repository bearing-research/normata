import shutil
from pathlib import Path

import pytest

from normata import sources


@pytest.fixture(scope="session")
def official() -> Path:
    """CICPA's official XSDs and examples, fetched once into the cache (NORMATA_CACHE, else the platform's)."""
    sources.fetch()
    return sources.cache_dir()


@pytest.fixture
def example(official, tmp_path):
    """A copy of an official example file, to change."""

    def copy(name: str) -> Path:
        dst = tmp_path / f"{name}.xml"
        shutil.copyfile(sources.path("example", name), dst)
        return dst

    return copy
