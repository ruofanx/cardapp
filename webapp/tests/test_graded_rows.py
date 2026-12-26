"""Grade -> PriceCharting row mapping must cover every grade the UI can pick."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

import pricecharting_lookup as pcl
from card_lookup import _PC_LABEL_TO_KEY


def test_special_tens_have_own_rows():
    # UI sentinel 10.5 = BGS Black Label / CGC Pristine
    assert pcl.GRADE_TO_PC_ROW[("BGS", 10.5)] == "BGS 10 Black"
    assert pcl.GRADE_TO_PC_ROW[("CGC", 10.5)] == "CGC 10 Pristine"


def test_grader_specific_tens_not_conflated():
    rows = {pcl.GRADE_TO_PC_ROW[(g, 10)] for g in ("PSA", "CGC", "BGS", "TAG", "ACE")}
    assert rows == {"PSA 10", "CGC 10", "BGS 10", "TAG 10", "ACE 10"}


def test_low_psa_grades_mapped():
    assert pcl.GRADE_TO_PC_ROW[("PSA", 6)] == "Grade 6"
    assert pcl.GRADE_TO_PC_ROW[("PSA", 5)] == "Grade 5"


def test_tag_ace_grade10_map_to_live_pricecharting_rows():
    assert pcl.GRADE_TO_PC_ROW[("TAG", 10)] == "TAG 10"
    assert pcl.GRADE_TO_PC_ROW[("ACE", 10)] == "ACE 10"
    # TAG Pristine has no PriceCharting row; fallback is the 10.5 multiplier.
    assert ("TAG", 10.5) not in pcl.GRADE_TO_PC_ROW
    assert pcl.GRADE_TO_PC_ROW[("TAG", 9)] == "Grade 9"
    assert pcl.GRADE_TO_PC_ROW[("ACE", 9)] == "Grade 9"
    assert pcl.GRADE_TO_PC_ROW[("ACE", 7)] == "Grade 7"
    assert pcl.GRADE_TO_PC_ROW[("TAG", 1)] == "Grade 1"


def test_tag_ace_10_exposed_in_live_prices():
    assert _PC_LABEL_TO_KEY["TAG 10"] == "tag_10"
    assert _PC_LABEL_TO_KEY["ACE 10"] == "ace_10"


def test_parse_price_table_extracts_tag_and_ace_10():
    html = """
    <table>
      <tr><td>Ungraded</td><td class="price js-price">$65.69</td></tr>
      <tr><td>Grade 9</td><td class="price js-price">$116.25</td></tr>
      <tr><td>TAG 10</td><td class="price js-price">$656.01</td></tr>
      <tr><td>ACE 10</td><td class="price js-price">$244.70</td></tr>
      <tr><td>PSA 10</td><td class="price js-price">$608.99</td></tr>
    </table>
    """
    prices = pcl._parse_price_table(html)
    assert prices["TAG 10"] == 656.01
    assert prices["ACE 10"] == 244.70
    assert prices[pcl.GRADE_TO_PC_ROW[("TAG", 10)]] == 656.01
    assert prices[pcl.GRADE_TO_PC_ROW[("ACE", 10)]] == 244.70


def test_leftover_sgc_10_still_maps_to_pricecharting():
    assert pcl.GRADE_TO_PC_ROW[("SGC", 10)] == "SGC 10"
