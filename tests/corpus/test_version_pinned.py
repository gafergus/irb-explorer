from __future__ import annotations

import re

from corpus.loader import current_corpus_version


def test_version_file_is_semver() -> None:
    version = current_corpus_version()
    assert re.match(r"^\d+\.\d+\.\d+$", version), f"corpus/VERSION is not semver: {version!r}"
