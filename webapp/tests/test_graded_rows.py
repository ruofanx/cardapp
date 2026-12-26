"""Grade -> PriceCharting row mapping must cover every grade the UI can pick."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

import pricecharting_lookup as pcl


def test_special_tens_have_own_rows():
    # UI sentinel 10.5 = BGS Black Label / CGC Pristine
    assert pcl.GRADE_TO_PC_ROW[("BGS", 10.5)] == "BGS 10 Black"
    assert pcl.GRADE_TO_PC_ROW[("CGC", 10.5)] == "CGC 10 Pristine"


def test_grader_specific_tens_not_conflated():
    rows = {pcl.GRADE_TO_PC_ROW[(g, 10)] for g in ("PSA", "CGC", "BGS")}
    assert rows == {"PSA 10", "CGC 10", "BGS 10"}


def test_low_psa_grades_mapped():
    assert pcl.GRADE_TO_PC_ROW[("PSA", 6)] == "Grade 6"
    assert pcl.GRADE_TO_PC_ROW[("PSA", 5)] == "Grade 5"


def test_sgc_removed_and_tag_ace_have_no_grade10_rows():
    assert not any(g == "SGC" for g, _ in pcl.GRADE_TO_PC_ROW)
    # No PriceCharting grade-10 SKU for TAG/ACE -> multiplier estimate path.
    assert ("TAG", 10) not in pcl.GRADE_TO_PC_ROW
    assert ("ACE", 10) not in pcl.GRADE_TO_PC_ROW
    assert pcl.GRADE_TO_PC_ROW[("TAG", 9)] == "Grade 9"
    assert pcl.GRADE_TO_PC_ROW[("ACE", 9)] == "Grade 9"
