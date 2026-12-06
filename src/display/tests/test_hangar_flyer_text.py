from display.services.hangar_flyer_text import build_hangar_flyer_text


def _all_text(text):
    return " ".join([text.subtitle, text.welcome, *text.steps, text.notice])


def test_poker_run_keeps_the_card_deck_wording():
    text = build_hangar_flyer_text(is_poker=True, task_type_name="Poker run", has_zones=False)
    assert "card deck" in text.welcome
    assert "Extra Card Gate" in text.notice
    assert "Poker Run" in text.steps[3]


def test_precision_task_with_zones_mentions_zones_but_no_poker_wording():
    text = build_hangar_flyer_text(is_poker=False, task_type_name="1.A Precision flying", has_zones=True)
    everything = _all_text(text)
    assert "1.A Precision flying" in text.subtitle
    assert "1.A Precision flying" in text.welcome
    assert "zones" in text.notice
    assert "card" not in everything.lower()
    assert "Strategy" not in everything
    assert "Start Tracking" not in everything
    assert "play button" in text.steps[3]


def test_precision_task_without_zones_does_not_mention_zones():
    text = build_hangar_flyer_text(is_poker=False, task_type_name="1.A Precision flying", has_zones=False)
    assert "zone" not in _all_text(text).lower()
    assert "automatic" in text.notice
