from codesherpa.retrieval.hybrid import _rrf_merge


def test_rrf_merge_orders():
    v = [(10, 0.9), (20, 0.8)]
    t = [(20, 3.0), (30, 1.0)]
    m = _rrf_merge(v, t, k=60)
    assert m[20] > m[10]
    assert 30 in m


def test_rrf_k_affects_weight():
    v = [(1, 0.5), (2, 0.4)]
    t = [(2, 1.0)]
    m_wide = _rrf_merge(v, t, k=60)
    m_tight = _rrf_merge(v, t, k=1)
    assert m_wide[2] != m_tight[2]
