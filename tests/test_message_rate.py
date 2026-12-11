from flexkit.api.websocket.message_rate import MessageRate


def test_blocks_past_limit_and_recovers():
    now = [0.0]
    rate = MessageRate(20, clock=lambda: now[0])
    assert all(rate.allow() for _ in range(20))
    assert not rate.allow()
    now[0] = 1.01
    assert rate.allow()


def test_instances_are_independent():
    a, b = MessageRate(1), MessageRate(1)
    assert a.allow() and not a.allow()
    assert b.allow()
