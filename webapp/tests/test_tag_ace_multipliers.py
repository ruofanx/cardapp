"""TAG / ACE graded-price fallback multipliers and leftover SGC support."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

import app

# Grades offered by Detail.jsx / Scan.jsx after the scale alignment.
UI_GRADES = {
    "PSA": [10, 9, 8, 7, 6, 5],
    "CGC": [10.5, 10, 9.5, 9, 8.5, 8, 7],
    "BGS": [10.5, 10, 9.5, 9, 8.5, 8],
    "TAG": [10.5, 10, 9, 8, 7, 6, 5, 4, 3, 2, 1],
    "ACE": [10, 9, 8, 7, 6, 5, 4, 3, 2, 1],
    "SGC": [10.5, 10, 9.5, 9, 8.5, 8],  # leftover cards only
}


def test_tag_ace_have_multipliers():
    for key in [("TAG", 10.5), ("TAG", 10), ("TAG", 9), ("ACE", 10), ("ACE", 9), ("ACE", 7)]:
        assert app._pick_multiplier(key[0], key[1], "Obsidian Flames", None) > 0
        assert app._pick_multiplier(key[0], key[1], "Base Set", None) > 0


def test_tag_10_and_ace_10_fallback_multipliers_unchanged():
    assert app._pick_multiplier("TAG", 10, "Obsidian Flames", None) == 3.00
    assert app._pick_multiplier("ACE", 10, "Obsidian Flames", None) == 2.60


def test_ace_has_no_pristine_and_tag_has_no_9_5():
    assert app._pick_multiplier("ACE", 10.5, "Obsidian Flames", None) is None
    assert app._pick_multiplier("TAG", 9.5, "Obsidian Flames", None) is None
    assert app._pick_multiplier("ACE", 9.5, "Obsidian Flames", None) is None


def test_leftover_sgc_still_has_fallback_multipliers():
    assert app._pick_multiplier("SGC", 10, "Obsidian Flames", None) == 3.40
    assert app._pick_multiplier("SGC", 10.5, "Obsidian Flames", None) == 4.20
    assert app._pick_multiplier("sgc", 9, "Base Set", None) == 2.00


def test_tag_pristine_above_tag_10_and_below_psa10():
    m = lambda g, n: app._pick_multiplier(g, n, "Obsidian Flames", None)
    assert m("TAG", 10.5) > m("TAG", 10) > m("ACE", 10)
    assert m("TAG", 10.5) <= m("PSA", 10)


def test_every_ui_selectable_grade_has_a_multiplier():
    for grader, grades in UI_GRADES.items():
        for grade in grades:
            modern = app._pick_multiplier(grader, grade, "Obsidian Flames", None)
            vintage = app._pick_multiplier(grader, grade, "Base Set", None)
            assert modern is not None and modern > 0, f"missing modern {grader} {grade}"
            assert vintage is not None and vintage > 0, f"missing vintage {grader} {grade}"


def test_lowercase_grader_still_picks_multiplier():
    assert app._pick_multiplier("tag", 10, "Obsidian Flames", None) == 3.00
    assert app._pick_multiplier("ace", 10, "Obsidian Flames", None) == 2.60
