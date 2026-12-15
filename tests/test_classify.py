import pytest

from jobwatch.classify import classify, location_group, phrase_pattern, preset_label
from conftest import make_config

CFG = make_config()


def track(title):
    t = classify(title, CFG.tracks)
    return t.name if t else None


@pytest.mark.parametrize("title,expected", [
    ("Partner Manager", "Partnerships"),
    ("Senior Partner Manager, ISV", "Partnerships"),
    ("Director, Technology Alliances", "Partnerships"),
    ("Channel Partner Manager, Accounting", "Partnerships"),
    ("Channel Partner Manager | Accounting", "Partnerships"),
    ("Partner Consultant, Accounting", "Partnerships"),
    ("Partner Account Director", "Partnerships"),
    ("Account Executive, Mid-Market", "Sales"),
    ("Enterprise Account Executive, West - Texas", "Sales"),
    ("Partner Sales Executive", "Sales"),
    ("Channel Account Executive", "Sales"),
    ("Strategic Account Director, Retail", "Sales"),
    # not wanted
    ("Accounting Manager, Revenue", None),
    ("Senior Accountant, Sales Tax", None),
    ("Partner Development Representative | Accounting", None),
    ("Account Executive, SMB", None),
    ("Federal Account Executive", None),
    ("Director, Mid-Market Sales", None),
    ("Solutions Engineer, Enterprise", None),
    ("Sales Development Representative", None),
    ("Partner Marketing Manager", None),
    ("Account Partner Director, Professional Services", None),
    ("Backend Engineer", None),
    ("Head of Sales", None),
])
def test_presets(title, expected):
    assert track(title) == expected


def test_presets_keep_their_meaning_when_only_one_is_on():
    """'Partner Account Director' is partnerships even if only the sales preset is enabled."""
    only_sales = make_config(tracks=["sales"])
    assert classify("Partner Account Director", only_sales.tracks) is None
    assert classify("Account Executive", only_sales.tracks).name == "Sales"


def test_preset_extra_excludes():
    cfg = make_config(tracks=[{"preset": "partnerships", "exclude": ["agency"]}])
    assert classify("Agency Partner Manager", cfg.tracks) is None
    assert classify("Technology Partner Manager", cfg.tracks).name == "Partnerships"


def test_preset_label_values():
    assert preset_label("Partner Manager") == "partnerships"
    assert preset_label("Account Executive") == "sales"
    assert preset_label("") is None


def test_phrases_match_whole_words():
    p = phrase_pattern(["ae", ", MA"])
    assert p.search("Founding AE")
    assert not p.search("Israel")
    assert p.search("Boston, MA")
    assert not p.search("Boston, Mass")


def test_regex_phrase():
    p = phrase_pattern(["re:product (manager|lead)"])
    assert p.search("Senior Product Lead") and not p.search("Product Designer")


def test_first_matching_track_wins():
    cfg = make_config(tracks=[{"name": "A", "include": ["manager"]}, {"name": "B", "include": ["product manager"]}])
    assert classify("Product Manager", cfg.tracks).name == "A"


HOME = phrase_pattern(["Boston", ", MA", "Massachusetts"])


@pytest.mark.parametrize("loc,remote,expected", [
    ("Boston, MA", None, "home"),
    ("Cambridge, MA; New York, NY", None, "home"),
    ("Remote - United States", None, "remote_us"),
    ("Remote", None, "remote_us"),
    ("United States", None, "remote_us"),
    ("US - Remote (United States)", None, "remote_us"),
    ("Austin, TX", None, "other_us"),
    ("San Francisco, CA", None, "other_us"),
    ("New York, NY", True, "remote_us"),
    ("London, UK", None, "outside_us"),
    ("Remote - UK", None, "outside_us"),
    ("Remote, India", None, "outside_us"),
    ("Toronto, Canada", None, "outside_us"),
    ("Remote - Remote", None, "unknown"),
    ("", None, "unknown"),
])
def test_location_groups(loc, remote, expected):
    assert location_group(loc, "", remote, HOME) == expected


def test_without_a_home_area_boston_is_just_other_us():
    assert location_group("Boston, MA", "", None, None) == "other_us"
    assert location_group("Massachusetts", "", None, None) == "other_us"


def test_home_in_title_counts():
    assert location_group("", "Partner Manager, Boston", None, HOME) == "home"
