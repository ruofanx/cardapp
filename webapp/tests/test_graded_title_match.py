import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from pricing_engine import graded_title_matches as m


def test_adjacent_grader_and_grade():
    assert m("TAG", 10, "2025 pokemon jp 764 pikachu ex tag 10 gem mint")
    assert m("TAG", 10, "tag 10 pikachu ex 764 mc star deck")
    assert m("TAG", 10, "pikachu ex tag grade 10")
    assert m("PSA", 9, "psa-9 charizard")
    assert m("PSA", 10, "psa10 charizard")


def test_raw_and_wrong_listings_rejected():
    # both words present but not a TAG 10 slab
    assert not m("TAG", 10, "pikachu ex 764/742 tag team style 10 mang raw nm")
    assert not m("TAG", 10, "pikachu ex tag 9 gem mint 10 point inspection")
    assert not m("TAG", 10, "pikachu ex psa 10")
    assert not m("ACE", 10, "pikachu ex space 10")
    assert not m("PSA", 9, "psa 9.5 charizard")
    assert not m("PSA", 10, "psa 100 charizard")


def test_pristine_sentinel():
    assert m("TAG", 10.5, "pikachu tag 10 pristine")
    assert m("CGC", 10.5, "cgc pristine 10 pikachu")
    assert m("BGS", 10.5, "bgs 10 black label")
    assert not m("TAG", 10.5, "pikachu tag 10 gem mint")
