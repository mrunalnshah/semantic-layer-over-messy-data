"""A marker for tests that check a fact only the full dataset has.

CI runs `pytest eval` on the committed 500-row sample, which has no 'Fax' channel, no
company with 500 complaints and no rows behind some worked examples. On the sample these
tests are skipped, not failed; on the full dataset ($CFPB_DATASET unset or "full") they run.
"""

import pytest

from pipeline import datasets


def needs_full_data(reason: str) -> pytest.MarkDecorator:
    """Skip the test unless the current dataset is the full one; `reason` says what it needs."""
    return pytest.mark.skipif(datasets.get().name != "full", reason=f"needs the full dataset: {reason}")
