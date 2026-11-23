import pytest

from project_a_llm.speaker_identity import IdentityCache, validate_identity
from project_a_llm.chat_core import run_turn


def observation(**kwargs):
    return dict(user_id="U_A", location="front", timestamp=100.0,
                azimuth_deg=30.0, source="mock", **kwargs)


def test_expiry_unknown_and_out_of_order():
    cache = IdentityCache()
    cache.update(observation())
    assert cache.snapshot(101)["user_id"] == "U_A"
    assert cache.snapshot(104)["user_id"] == ""
    assert cache.snapshot(99)["user_id"] == ""
    cache.update(dict(observation(), user_id="U_B", timestamp=99))
    assert cache.snapshot(101)["user_id"] == "U_A"
    cache.update(dict(observation(), user_id="UNKNOWN", timestamp=101))
    assert cache.snapshot(102)["user_id"] == ""


@pytest.mark.parametrize("key,value", [("azimuth_deg", float("nan")),
    ("azimuth_deg", 181), ("timestamp", True), ("user_id", 1), ("location", None)])
def test_invalid_observation(key, value):
    with pytest.raises(ValueError):
        validate_identity(dict(observation(), **{key: value}))


def test_model_receives_identity_and_direction():
    class Model:
        def stream(self, messages, *args):
            assert "U_A" in messages[0]["content"]
            assert '"azimuth_deg": 30.0' in messages[0]["content"]
            return {"role": "assistant", "content": "收到"}
    run_turn(Model(), [], "我的筆", "U_A", False, lambda *a: {},
             lambda *a, **k: None, speaker_context=observation())
