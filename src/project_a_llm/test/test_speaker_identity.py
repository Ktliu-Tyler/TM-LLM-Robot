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


def test_recognition_without_direction_and_late_transcript():
    cache = IdentityCache()
    cache.update_feature(dict(timestamp=100.0, source="voice_detect", status="recognized", user_id="U_A"))
    cache.update_feature(dict(timestamp=101.0, source="voice_detect", status="unusable_audio", user_id=""))
    assert cache.snapshot(103)["user_id"] == ""
    context = cache.snapshot(106, speech_ended_at=100.2)
    assert context["user_id"] == "U_A"
    assert context["azimuth_deg"] is None
    assert cache.snapshot(106)["status"] == "unavailable"


def test_combined_identity_and_diagnostics_remain_independent():
    cache = IdentityCache()
    cache.update_feature(dict(timestamp=100.0, source="voice_detect", status="recognized", user_id="U_A"))
    cache.update(dict(observation(), source="voice_detect", timestamp=101.0, user_id="U_B"))
    assert cache.snapshot(101)["user_id"] == 'U_B'
    assert cache.snapshot(101, diagnostic=True)["azimuth_deg"] is None
    cache.update_feature(dict(timestamp=101.0, source="voice_detect", status="unknown", user_id="U_B"))
    assert cache.snapshot(101, diagnostic=True)["user_id"] == ""
    assert cache.snapshot(101, diagnostic=True)["azimuth_deg"] == 30.0


def test_combined_null_direction_is_valid_and_empty_id_clears_current_actor():
    cache = IdentityCache()
    event = dict(observation(), source='voice_detect', azimuth_deg=None)
    cache.update(event)
    assert cache.snapshot(100.1)['user_id'] == 'U_A'
    cache.update_feature(dict(source='voice_detect', timestamp=100, status='recognized',
                              user_id='U_A', scores={'U_A': .9, 'U_B': .6}))
    assert cache.snapshot(100.1)['user_id'] == 'U_A'
    assert cache.snapshot(100.1)['azimuth_deg'] is None
    cache.update(dict(event, user_id='', timestamp=101))
    cache.update_feature(dict(source='voice_detect', timestamp=100, status='held', user_id='U_A'))
    assert cache.snapshot(101.1)['user_id'] == ''
    assert cache.snapshot(101.1)['timestamp'] == 101
    assert cache.snapshot(101.1, speech_ended_at=100.3)['user_id'] == 'U_A'
    assert cache.last_scored(101.1)['scores']['U_B'] == .6
    assert cache.snapshot(104.1)['status'] == 'unavailable'


def test_live_mode_never_uses_mock_identity():
    cache = IdentityCache()
    cache.update(observation())
    assert cache.snapshot(101, source='voice_detect')['status'] == 'unavailable'
    cache.update_feature(dict(source='voice_detect', timestamp=100.5, status='recognized', user_id='real-profile'))
    assert cache.snapshot(101, source='mock')['user_id'] == 'U_A'
    assert cache.snapshot(101, source='voice_detect')['user_id'] == 'real-profile'


def test_unknown_profile_scores_are_visible_and_expire():
    cache = IdentityCache()
    cache.update_feature(dict(source='voice_detect', timestamp=100, status='unknown', user_id='',
        threshold=.65, score=.6, score_gap=.02, scores={'first':.6, 'second':.58, 'bad':True}))
    sample = cache.snapshot(101, source='voice_detect')
    assert sample['user_id'] == ''
    assert sample['scores'] == {'first':.6, 'second':.58}
    cache.update_feature(dict(source='voice_detect', timestamp=102, status='unusable_audio',
                              user_id='', reason='Too short'))
    assert 'scores' not in cache.snapshot(102, source='voice_detect')
    assert cache.snapshot(106, source='voice_detect')['status'] == 'unavailable'
    assert cache.last_scored(106)['scores'] == {'first': .6, 'second': .58}
    assert cache.last_scored(161) is None


def test_pending_and_held_do_not_assign_or_refresh_previous_speaker():
    cache = IdentityCache()
    def put(timestamp, status, user_id='', **fields):
        cache.update_feature(dict(source='voice_detect', timestamp=timestamp, status=status, user_id=user_id, **fields))

    put(100, 'recognized', 'real-profile', scores={'real-profile': .8})
    put(100, 'held', 'real-profile', last_recognized_at=100)
    assert cache.snapshot(101, source='voice_detect')['user_id'] == ''
    assert cache.snapshot(101, source='voice_detect')['previous_profile_id'] == 'real-profile'
    assert cache.snapshot(102, speech_ended_at=100.2, source='voice_detect')['user_id'] == 'real-profile'
    assert cache.last_scored(102)['scores'] == {'real-profile': .8}
    assert cache.snapshot(104, source='voice_detect')['status'] == 'unavailable'
    put(105, 'pending', detected_speech_seconds=.54)
    put(100, 'held', 'real-profile', last_recognized_at=100)
    current = cache.snapshot(105.1, source='voice_detect')
    assert current['status'] == 'pending' and current['detected_speech_seconds'] == .54
    assert current['user_id'] == ''
    put(106, 'insufficient_speech')
    assert cache.snapshot(106.1, source='voice_detect')['status'] == 'insufficient_speech'
