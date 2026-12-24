"""The word index behind the suggestions gives exactly what comparing every pair would."""

from __future__ import annotations

import random

import pytest
from context_core.curation import SIM_CONFLICT, SIM_CORROBORATE, SIM_COVERED, SimilarTexts, similarity

WORDS = "always never quote report irr fund fee desk close friday monday one two 0.5 10 bps loan the a of".split()


@pytest.mark.parametrize("threshold", [SIM_CONFLICT, SIM_CORROBORATE, SIM_COVERED, 1.0])
def test_the_index_agrees_with_comparing_every_pair(threshold):
    rnd = random.Random(7)
    texts = [" ".join(rnd.choices(WORDS, k=rnd.randint(0, 9))) for _ in range(300)]
    probes = texts[:100] + ["", "the of a", "words nobody wrote", *(t + " extra" for t in texts[:50])]
    index = SimilarTexts(texts, threshold)
    found = 0
    for probe in probes:
        expected = [i for i, t in enumerate(texts) if similarity(probe, t) >= threshold]
        assert index.find(probe) == expected
        found += len(expected)
    assert found > 100  # the check is only worth something when there are matches
