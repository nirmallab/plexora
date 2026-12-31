"""A hypothesis's kind never contradicts its word: "Mixed" is not "Assumed"."""

from plexora.plugins.scimap.server import words


def test_a_found_word_is_never_assumed():
    for shown in ("supported", "one_cohort", "mixed", "weak", "against"):
        assert words.kind(shown, {"status": "unsettled"}, "assumed") == "tested"
        assert words.kind(shown, {"status": "seen_first"}, "assumed") == "observed"
        assert words.kind(shown, {"status": "supported"}, None) == "tested"


def test_the_record_kind_stands_where_it_agrees():
    assert words.kind("supported", {"status": "supported"}, "repeated") == "repeated"
    assert words.kind("mixed", {"status": "unsettled"}, "observed") == "observed"
    assert words.kind("too_little", {"status": "unsettled"}, "tested") == "tested"
    assert words.kind("weak", {"status": "supported"}, "reading") == "reading"


def test_nothing_tested_is_assumed():
    assert words.kind("untested", {"status": "untested"}, None) == "assumed"
    assert words.kind("running", {"status": "untested"}, None) is None
