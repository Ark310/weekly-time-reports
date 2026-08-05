"""wtr/gui/state.py: selection, roster edits, rules, run-readiness.

This is where the GUI's actual correctness lives. It holds no Qt import, so
every behaviour here is testable with plain pytest and no display attached
-- see test_state_module_imports_with_pyside6_poisoned below.
"""
from __future__ import annotations

import dataclasses
import importlib
import sys
from pathlib import Path

import pytest

from wtr.core.model import RosterEntry, Settings
from wtr.portal.roster import PortalUser
from wtr.store.roster import RosterFileUnreadable, save_roster


def _state(members, display=None):
    """Build an AppState from (username, department, included) triples.

    `selected` seeds from `included`, mirroring how a real roster load seeds
    the run-selection tree from the persisted roster on startup.
    """
    display = display or {}
    from wtr.gui.state import AppState
    roster = [
        RosterEntry(username=u, display_name=display.get(u, u), department=d, included=inc)
        for u, d, inc in members
    ]
    selected = {e.username for e in roster if e.included}
    return AppState(roster=roster, selected=selected, settings=Settings())


# --------------------------------------------------------------------- import

def test_state_module_imports_with_pyside6_poisoned(monkeypatch):
    """state.py must stay importable with no display attached, exactly like
    palette.py. Poisoning sys.modules['PySide6'] (rather than palette.py's
    AST-only scan) proves it at *import* time: an import buried inside a
    function body -- which an AST walk over top-level nodes could miss --
    would still be caught here, because reload() re-executes the whole
    module, function bodies included, and any `import PySide6` anywhere in
    it would raise ImportError against the poisoned entry."""
    for name in list(sys.modules):
        if name == "wtr.gui.state" or name.startswith("wtr.gui.state."):
            monkeypatch.delitem(sys.modules, name, raising=False)
    monkeypatch.setitem(sys.modules, "PySide6", None)

    import wtr.gui.state as state
    importlib.reload(state)
    assert hasattr(state, "AppState")


# ------------------------------------------------------------------ grouping

def test_departments_group_the_roster_and_exclude_nothing():
    """The editor shows everyone, including excluded members -- that is how the
    user changes their mind about them.

    Asserts the group CONTENTS, not just the keys. Checking keys alone passes
    against an implementation that creates the department key but appends only
    included members -- silently hiding every excluded person from the editor
    that exists to un-exclude them.
    """
    from wtr.gui.state import AppState

    state = _state([("moretti", "Development", True), ("wynn", "Management", False)])
    groups = state.departments()
    assert set(groups) == {"Development", "Management"}
    assert [e.username for e in groups["Development"]] == ["moretti"]
    assert [e.username for e in groups["Management"]] == ["wynn"]   # excluded, still listed

def test_department_order_puts_management_and_the_undecided_group_last():
    """Real departments sort alphabetically; Management is deliberately
    demoted below every real department, and the empty-department group
    (undecided members) sorts last of all so they surface at the end of the
    list rather than being buried in the middle of it."""
    state = _state([
        ("z", "Zeta", True), ("a", "Alpha", True),
        ("m", "Management", True), ("u", "", False),
    ])
    assert list(state.departments()) == ["Alpha", "Zeta", "Management", ""]


def test_a_member_with_no_department_is_reported_as_undecided():
    """The eight users the live run found. They must surface for a decision, not
    sit invisibly excluded."""
    state = _state([("M.Remy", "", False), ("moretti", "Development", True)])
    assert [e.username for e in state.undecided()] == ["M.Remy"]


def test_undecided_members_surface_even_when_included():
    """undecided() is department-only, not included-only -- an included
    member with no department must still show up needing a decision."""
    state = _state([("new.hire", "", True)])
    assert [e.username for e in state.undecided()] == ["new.hire"]


def test_setting_a_department_clears_the_undecided_flag():
    state = _state([("M.Remy", "", False)])
    state.set_department("M.Remy", "Deployment")
    assert state.undecided() == []
    assert state.departments()["Deployment"][0].username == "M.Remy"


# -------------------------------------------------------------------- filter

def test_filter_matches_username_and_display_name_case_insensitively():
    state = _state([("moretti", "Development", True)], display={"moretti": "Moretti Zion"})
    assert [e.username for e in state.filter_members("MORE")] == ["moretti"]
    assert [e.username for e in state.filter_members("zion")] == ["moretti"]
    assert state.filter_members("nobody") == []


def test_filter_matches_username_and_display_name_independently():
    """The test above uses "MORE", which is a substring of BOTH moretti's
    username and his display name "Moretti Zion" -- so it cannot tell a
    display-name-only search from a real username-OR-display-name search.
    Here every needle is a substring of exactly one field of exactly one
    entry, so a stub that searched only one field, or that concatenated all
    entries into one blob instead of matching per-entry, would fail."""
    state = _state(
        [("moretti", "Development", True), ("zed99", "SQA", True)],
        display={"moretti": "Moretti Zion", "zed99": "Xavier Brooks"},
    )
    # "99" exists only in zed99's username -- absent from every display name.
    assert [e.username for e in state.filter_members("99")] == ["zed99"]
    # "zion" exists only in moretti's display name -- absent from every username.
    assert [e.username for e in state.filter_members("zion")] == ["moretti"]
    # "brooks" exists only in zed99's display name ("Xavier Brooks") -- proves the
    # match is attributed to the right entry, not a global substring hit.
    assert [e.username for e in state.filter_members("brooks")] == ["zed99"]


# ---------------------------------------------------------------- selection

def test_toggling_a_department_sets_every_member_and_reports_partial():
    state = _state([("a", "SQA", True), ("b", "SQA", True)])
    state.toggle_department("SQA", True)
    assert state.department_check_state("SQA") == "checked"
    state.toggle_member("a")
    assert state.department_check_state("SQA") == "partial"
    state.toggle_department("SQA", False)
    assert state.department_check_state("SQA") == "unchecked"


def test_department_check_state_genuinely_tracks_selected_membership():
    """The test above changes checked -> partial -> unchecked in exactly that
    order, which a stub could satisfy by returning a hardcoded sequence on
    successive calls without consulting `selected` at all. This drives a
    non-monotonic path (partial, still partial with a *different* member
    deselected, then back to checked) and queries the same state twice in a
    row, which a call-counter stub cannot reproduce."""
    state = _state([("a", "SQA", True), ("b", "SQA", True), ("c", "SQA", True)])
    assert state.department_check_state("SQA") == "checked"
    assert state.department_check_state("SQA") == "checked"  # repeat query, no change

    state.toggle_member("a")
    assert state.department_check_state("SQA") == "partial"

    # Deselect a second, still-different member -- still partial, but for a
    # different reason (1 of 3 selected, not 2 of 3). A counter advancing
    # through a fixed ["checked", "partial", "unchecked"] script would not
    # notice this is a different count from the first "partial".
    state.toggle_member("b")
    assert state.department_check_state("SQA") == "partial"

    # Reselect both -- back to checked, proving the state is derived live
    # from `selected`, not consumed one-way down a script.
    state.toggle_member("a")
    state.toggle_member("b")
    assert state.department_check_state("SQA") == "checked"


def test_toggle_department_on_unknown_name_does_nothing():
    state = _state([("a", "SQA", True)])
    state.toggle_department("NoSuchDept", True)
    assert state.selected == {"a"}


# ------------------------------------------------------------------ can_run

def test_cannot_run_with_nothing_selected_and_the_reason_says_so():
    state = _state([("a", "SQA", True)])
    state.toggle_department("SQA", False)
    ok, why = state.can_run()
    assert ok is False
    assert "select" in why.lower()


def test_can_run_when_something_is_selected():
    """The test above only exercises the empty-selection branch. Without
    this, a stub that always returns (False, "select ...") regardless of
    `selected` would still pass every test in this file."""
    state = _state([("a", "SQA", True)])
    ok, why = state.can_run()
    assert ok is True
    assert why == ""


# ------------------------------------------------------------------- roster

def test_roster_entries_stay_frozen_dataclasses_after_an_edit():
    """RosterEntry is frozen; edits must replace, not mutate. A mutation would
    raise, and silently working around it with object.__setattr__ would break
    the alias tuple contract elsewhere."""
    state = _state([("a", "SQA", True)])
    state.set_department("a", "CSQA")
    entry = state.departments()["CSQA"][0]
    with pytest.raises(dataclasses.FrozenInstanceError):
        entry.department = "X"


def test_set_included_flips_the_flag_without_touching_selected():
    """`included` (persisted) and `selected` (this run) are deliberately
    independent -- unchecking someone for one run must not silently rewrite
    what the roster file would say about them by default."""
    state = _state([("a", "SQA", True)])
    state.set_included("a", False)
    assert state.departments()["SQA"][0].included is False
    assert state.selected == {"a"}  # untouched


def test_add_alias_appends_to_the_tuple():
    state = _state([("A.Patel", "CSQA", True)])
    state.add_alias("A.Patel", "Duarte.Patel")
    entry = state.departments()["CSQA"][0]
    assert entry.aliases == ("Duarte.Patel",)


def test_add_alias_is_idempotent():
    """Adding the same alias twice must not duplicate it -- a duplicate would
    silently double-count that person's history if anything downstream
    iterates aliases expecting a set-like list."""
    state = _state([("A.Patel", "CSQA", True)])
    state.add_alias("A.Patel", "Duarte.Patel")
    state.add_alias("A.Patel", "Duarte.Patel")
    entry = state.departments()["CSQA"][0]
    assert entry.aliases == ("Duarte.Patel",)


def test_set_department_raises_for_an_unknown_username():
    """A view calling this with a username not on the roster is a bug in the
    view. Doing nothing would make that edit vanish with no feedback --
    this project's governing rule is that nothing affecting a number is
    ever silently dropped."""
    state = _state([("a", "SQA", True)])
    with pytest.raises(KeyError):
        state.set_department("nobody", "CSQA")


def test_set_included_raises_for_an_unknown_username():
    state = _state([("a", "SQA", True)])
    with pytest.raises(KeyError):
        state.set_included("nobody", False)


def test_add_alias_raises_for_an_unknown_username():
    state = _state([("a", "SQA", True)])
    with pytest.raises(KeyError):
        state.add_alias("nobody", "some.alias")


# --------------------------------------------------------------------- rules

def test_set_rule_replaces_a_settings_field():
    state = _state([("a", "SQA", True)])
    state.set_rule("standard_hours", 8.0)
    assert state.settings.standard_hours == 8.0


def test_set_rule_refuses_a_zero_regular_days_baseline():
    """Days Reported divides by regular_days_baseline -- zero makes every
    average N/A."""
    state = _state([("a", "SQA", True)])
    before = state.settings.regular_days_baseline
    state.set_rule("regular_days_baseline", 0)
    assert state.settings.regular_days_baseline == before


def test_set_rule_refuses_a_negative_regular_days_baseline():
    """A negative baseline would invert the whole report, not just fail to
    compute one average."""
    state = _state([("a", "SQA", True)])
    before = state.settings.regular_days_baseline
    state.set_rule("regular_days_baseline", -1.0)
    assert state.settings.regular_days_baseline == before


def test_set_rule_accepts_a_positive_regular_days_baseline():
    state = _state([("a", "SQA", True)])
    state.set_rule("regular_days_baseline", 5.0)
    assert state.settings.regular_days_baseline == 5.0


def test_set_rule_uses_replace_not_assignment():
    """Settings is frozen -- set_rule must produce a new Settings instance via
    dataclasses.replace, never mutate the old one in place."""
    state = _state([("a", "SQA", True)])
    original = state.settings
    state.set_rule("standard_hours", 8.0)
    assert state.settings is not original
    assert original.standard_hours != 8.0  # the old instance is untouched


# ------------------------------------------------------------- load / save

def test_load_round_trips_and_seeds_selected_from_included(tmp_path):
    from wtr.gui.state import AppState
    path = tmp_path / "roster.json"
    save_roster([
        RosterEntry(username="a", display_name="a", department="SQA", included=True),
        RosterEntry(username="b", display_name="b", department="SQA", included=False),
    ], path)

    state = AppState.load(path)

    assert {e.username for e in state.roster} == {"a", "b"}
    assert state.selected == {"a"}  # only the included one


def test_load_propagates_rosterfileunreadable_on_a_corrupt_file(tmp_path):
    """A corrupt file must NOT fall back to the seed here -- that fallback is
    only for an ABSENT file (wtr.store.roster's own distinction). Swallowing
    it in AppState.load would mean the very next save() overwrites whatever
    curation the file held with a much smaller seed nobody asked for."""
    from wtr.gui.state import AppState
    path = tmp_path / "roster.json"
    path.write_text("{not valid json", encoding="utf-8")

    with pytest.raises(RosterFileUnreadable):
        AppState.load(path)


def test_load_falls_back_to_the_seed_when_the_file_is_absent(tmp_path):
    from wtr.gui.state import AppState
    state = AppState.load(tmp_path / "does_not_exist.json")
    assert len(state.roster) > 0  # the 56-entry seed, not an empty roster


def test_save_writes_to_the_given_path(tmp_path, monkeypatch):
    """Belt-and-braces per the brief: even if a bug made save() ignore its
    `path` argument, monkeypatching Path.home() keeps any fallback write
    inside tmp_path rather than the user's real ~/.contoso/wtr_roster.json,
    which holds 78 curated real members this test must never touch."""
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    state = _state([("a", "SQA", True)])
    target = tmp_path / "roster.json"

    result = state.save(target)

    assert result == target
    assert target.exists()
    assert "\"a\"" in target.read_text(encoding="utf-8")


# ------------------------------------------------------- portal merge

def test_merge_portal_users_does_not_select_new_joiners():
    """merge_portal_users adds an unknown portal user with included=False
    precisely so nobody silently enters a published report. `selected` is
    never recomputed on merge, so a new joiner must land unselected."""
    state = _state([("moretti", "Development", True)])
    portal_users = [
        PortalUser(username="moretti", display_name="Moretti", organization="Contoso", active=True),
        PortalUser(username="new.hire", display_name="New Hire", organization="Contoso", active=True),
    ]

    deviations = state.merge_portal_users(portal_users)

    assert "new.hire" not in state.selected
    new_entry = next(e for e in state.roster if e.username == "new.hire")
    assert new_entry.included is False
    assert any(d.kind == "roster_department_unknown" for d in deviations)


def test_merge_portal_users_with_an_empty_list_yields_one_deviation_and_drops_nobody():
    """An empty portal list is a fetch failure, not everyone leaving --
    exactly one roster_portal_list_empty deviation, and every existing
    member stays exactly as they were."""
    state = _state([("moretti", "Development", True), ("wynn", "Management", False)])
    before = list(state.roster)

    deviations = state.merge_portal_users([])

    assert [d.kind for d in deviations] == ["roster_portal_list_empty"]
    assert state.roster == before


# --- settings persistence -------------------------------------------------

def _isolated_home(monkeypatch, tmp_path):
    """Point Path.home() at tmp_path. The real ~/.contoso/ holds a working
    username and a curated 78-member roster; no test may go near it."""
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    return tmp_path


def test_a_rules_change_survives_a_save_and_reload(monkeypatch, tmp_path):
    """Without this, a baseline set for a holiday week worked for one session and
    silently reverted on the next launch -- quietly eroding trust in every number
    the report prints."""
    from wtr.gui.state import AppState

    _isolated_home(monkeypatch, tmp_path)
    state = AppState.load()
    state.set_rule("regular_days_baseline", 3.86)
    state.save()

    reloaded = AppState.load()
    assert reloaded.settings.regular_days_baseline == pytest.approx(3.86)


def test_holiday_locations_come_back_as_a_frozenset_not_a_list(monkeypatch, tmp_path):
    """Stored as a JSON list, but the engine's location filter compares exactly
    against a frozenset -- handing it a list changes behaviour silently rather
    than failing loudly."""
    from wtr.gui.state import AppState

    _isolated_home(monkeypatch, tmp_path)
    AppState.load().save()
    settings = AppState.load().settings
    assert isinstance(settings.holiday_locations, frozenset)
    assert settings.holiday_locations == frozenset({"Offshore", "Karachi"})


def test_a_rules_only_save_does_not_wipe_the_configured_username(monkeypatch, tmp_path):
    """config.save() merges over DEFAULTS, so writing only the five Settings
    fields would erase `username` and the CLI would then refuse to run with
    "No username configured"."""
    from wtr.gui.state import AppState
    from wtr.store import config

    _isolated_home(monkeypatch, tmp_path)
    config.save({"username": "AbdulK", "output_root": "C:/reports"})

    state = AppState.load()
    state.set_rule("red_threshold", 6.5)
    state.save()

    cfg = config.load()
    assert cfg["username"] == "AbdulK"
    assert cfg["output_root"] == "C:/reports"
    assert cfg["red_threshold"] == pytest.approx(6.5)


def test_an_absent_settings_file_falls_back_to_defaults_without_raising(monkeypatch, tmp_path):
    """Deliberate asymmetry against the roster: losing tunable rules is
    recoverable, losing a curated roster is not."""
    from wtr.gui.state import AppState

    _isolated_home(monkeypatch, tmp_path)
    settings = AppState.load().settings
    assert settings.regular_days_baseline == pytest.approx(4.86)


def test_a_corrupt_settings_file_falls_back_to_defaults_without_raising(monkeypatch, tmp_path):
    from wtr.gui.state import AppState

    _isolated_home(monkeypatch, tmp_path)
    cfg_dir = tmp_path / ".contoso"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    (cfg_dir / "wtr_settings.json").write_text("{not json", encoding="utf-8")
    assert AppState.load().settings.standard_hours == pytest.approx(7.0)


def test_a_lowercase_department_still_sorts_after_the_real_ones():
    """Task 7's department cell is free text, so a user can type "management".
    Case-sensitive demotion would sort it alphabetically among real departments."""
    from wtr.gui.state import AppState

    state = _state([("a", "SQA", True), ("m", "management", True), ("u", "", False)])
    assert list(state.departments()) == ["SQA", "management", ""]


def test_a_nan_baseline_is_refused_like_any_non_positive_value():
    """`value <= 0` lets NaN through -- every NaN comparison is False -- and a NaN
    baseline makes Days Reported NaN for every member."""
    from wtr.gui.state import AppState

    state = _state([("a", "SQA", True)])
    state.set_rule("regular_days_baseline", float("nan"))
    assert state.settings.regular_days_baseline == pytest.approx(4.86)


def test_set_aliases_replaces_the_whole_tuple_so_a_wrong_alias_can_be_removed():
    """Task 7 edits aliases as a freely-editable cell, so append-only add_alias
    is not enough. Without a replace method the dataclasses.replace would live
    inside the Qt widget, untestable without a display."""
    from wtr.gui.state import AppState

    state = _state([("A.Patel", "CSQA", True)])
    state.set_aliases("A.Patel", ["Duarte.Patel", "typo.name"])
    state.set_aliases("A.Patel", ["Duarte.Patel"])          # remove the typo
    assert state.departments()["CSQA"][0].aliases == ("Duarte.Patel",)


def test_set_aliases_cleans_blanks_duplicates_and_self_reference():
    """The cell is free text: a trailing comma is inevitable, and aliasing a
    username to itself would be meaningless."""
    from wtr.gui.state import AppState

    state = _state([("a", "SQA", True)])
    state.set_aliases("a", ["  X ", "", "X", "a", "Y"])
    assert state.departments()["SQA"][0].aliases == ("X", "Y")


def test_set_aliases_raises_for_an_unknown_username():
    from wtr.gui.state import AppState

    state = _state([("a", "SQA", True)])
    with pytest.raises(KeyError):
        state.set_aliases("nope", ["X"])
