from project_a_llm.chat_identity import declaration, resolve
from project_a_llm.chat_core import run_turn


def test_exact_self_declaration():
    users = [dict(user_id='U_A', name='小安'), dict(user_id='U_B', name='小林')]
    assert resolve(declaration('我是小安。'), users) == 'U_A'
    assert resolve(declaration('我是 U_A'), users) == 'U_A'
    assert resolve(declaration('我是小龍。'), users) is None
    assert resolve('方小安', users) is None
    assert declaration('小安的筆在哪') is None
    assert declaration('如果我是小安') is None
    assert declaration('我是小安，幫我搬筆') is None
    assert resolve('小安', users + [dict(user_id='U_C', name='小安')]) is None


def test_missing_actor_stops_without_retries_or_dispatch():
    class Model:
        def stream(self, *args):
            return dict(role='assistant', content='', tool_calls=[dict(function=dict(
                name='workbench_action', arguments=dict(action='pick', item='筆')))])
    def tool(*args):
        raise AssertionError('Must not dispatch')
    for context in (None, {'user_id': ''}):
        events = []
        result = run_turn(Model(), [], '拿筆', '', False, tool,
            lambda kind, **kw: events.append(kind), speaker_context=context)
        assert events.count('model_start') == 1
        assert 'identity_required' in events
        assert not any('tool_calls' in m for m in result)
        assert '尚未執行' in result[-1]['content']
