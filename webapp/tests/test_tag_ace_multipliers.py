"""TAG / ACE graded-price fallback multipliers; SGC removed."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

import app


def test_tag_ace_have_multipliers():
    for key in [("TAG", 10.5), ("TAG", 10), ("TAG", 9), ("ACE", 10), ("ACE", 9)]:
        assert app._pick_multiplier(key[0], key[1], "Obsidian Flames", None) > 0
        assert app._pick_multiplier(key[0], key[1], "Base Set", None) > 0


def test_ace_has_no_pristine_and_sgc_gone():
    assert app._pick_multiplier("ACE", 10.5, "Obsidian Flames", None) is None
    assert app._pick_multiplier("SGC", 10, "Obsidian Flames", None) is None


def test_tag_pristine_above_tag_10_and_below_psa10():
    m = lambda g, n: app._pick_multiplier(g, n, "Obsidian Flames", None)
    assert m("TAG", 10.5) > m("TAG", 10) > m("ACE", 10)
    assert m("TAG", 10.5) <= m("PSA", 10)
