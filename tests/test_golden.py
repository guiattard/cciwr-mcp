"""Without a member filter, results are exactly those of 0.1.3 (see golden_cases.py)."""

import json

import pytest

from golden_cases import GOLDEN, outputs

CURRENT = outputs()
REFERENCE = json.loads(GOLDEN.read_text())


def test_same_cases():
    assert set(CURRENT) == set(REFERENCE)


@pytest.mark.parametrize("case", sorted(REFERENCE))
def test_full_ensemble_unchanged_since_0_1_3(case):
    assert CURRENT[case]["result"] == REFERENCE[case]["result"]
    assert CURRENT[case]["markdown"] == REFERENCE[case]["markdown"]
    assert CURRENT[case].get("maps") == REFERENCE[case].get("maps")
