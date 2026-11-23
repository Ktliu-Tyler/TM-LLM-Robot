import threading
from types import SimpleNamespace

import pytest
from project_a_llm.chat_node import ChatNode


def node():
    session = dict(actor='', bypass_speaker_identity=False, busy=False,
        groups=['old manual history'], speaker_groups={'U_A':['old speaker history']})
    return SimpleNamespace(sessions={'s':session}, lock=threading.RLock(),
        query=lambda *a: {'users':[{'user_id':'U_A','name':'小安'}]})


def test_override_clears_history_and_restores_mode():
    n = node()
    ChatNode.set_identity_override(n,'s',True,'U_A')
    s = n.sessions['s']
    assert s['actor']=='U_A' and s['bypass_speaker_identity']
    assert not s['groups'] and not s['speaker_groups']
    ChatNode.set_identity_override(n,'s',False,'')
    assert not s['bypass_speaker_identity']


def test_invalid_or_busy_override_is_atomic():
    n = node()
    for enabled,actor in [('true','U_A'),(True,'missing')]:
        with pytest.raises(ValueError):
            ChatNode.set_identity_override(n,'s',enabled,actor)
        assert not n.sessions['s']['bypass_speaker_identity']
        assert n.sessions['s']['groups']==['old manual history']
    n.sessions['s']['busy']=True
    with pytest.raises(ValueError):
        ChatNode.set_identity_override(n,'s',True,'U_A')
    assert n.sessions['s']['actor']==''
