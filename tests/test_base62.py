import pytest
from app.base62 import encode, decode

def test_known_values():
    assert encode(0) == "0"
    assert encode(61) == "Z"
    assert encode(62) == "10"

def test_roundtrip():
    for n in [0, 1, 61, 62, 3843, 3844, 10**9, 2**63 - 1]:
        assert decode(encode(n)) == n

def test_negative_rejected():
    with pytest.raises(ValueError):
        encode(-1)