from __future__ import annotations

import pytest

from wtr.core.model import RosterEntry
from wtr.portal.roster import CONTOSO, PortalUser
from wtr.store.roster import (
    SEED_DEPARTMENTS, SEED_EXCLUDED, load_roster, merge_portal_users, save_roster,
)


def test_the_seed_carries_the_departments_recon_derived():
    assert SEED_DEPARTMENTS["moretti"] == "Development"
    assert SEED_DEPARTMENTS["shaymilan"] == "Business Services"
    assert SEED_DEPARTMENTS["slena"] == "SQA"
    assert SEED_DEPARTMENTS["wynn"] == "Management"


def test_the_seed_has_exactly_the_57_known_mappings_with_no_duplicates():
    """56 from the Jan 25-31 / Feb 1-7 recon cross-check, plus eden.jamie, added
    on 2026-08-26 after he was found logging 18-43 h in every reported window while
    unrostered -- so every one of those hours counted nowhere."""
    assert len(SEED_DEPARTMENTS) == 57


def test_the_seed_excludes_the_people_every_published_sheet_omits():
    """Department alone does not predict exclusion -- shaymilan is a team lead
    and IS included, while these six are not: both of Management (gilmore AND
    wynn -- the design doc rules out the whole department, not just wynn)
    plus the four Business Services/CSQA people every published sheet omits."""
    assert {"Alambert", "mtalbot", "perry", "finley", "gilmore", "wynn"} <= SEED_EXCLUDED
    assert "shaymilan" not in SEED_EXCLUDED


def test_load_returns_the_seed_when_no_file_exists(tmp_path):
    entries = load_roster(tmp_path / "nope.json")
    assert len(entries) == 57
    assert len({e.username for e in entries}) == 57   # no duplicate usernames
    by_name = {e.username: e for e in entries}
    assert by_name["moretti"].department == "Development"
    assert by_name["wynn"].included is False
    assert by_name["gilmore"].included is False
    assert by_name["shaymilan"].included is True


def test_the_duarte_patel_rename_is_seeded_as_an_alias(tmp_path):
    """A.Patel is the same person as Duarte.Patel; without the alias their
    four-week history splits in two."""
    entries = load_roster(tmp_path / "nope.json")
    patel = next(e for e in entries if e.username == "A.Patel")
    assert "Duarte.Patel" in patel.aliases


def test_round_trip_preserves_aliases_and_the_include_flag(tmp_path):
    path = tmp_path / "wtr_roster.json"
    save_roster([RosterEntry("A.Patel", "Duarte Patel", "CSQA",
                             aliases=("Duarte.Patel",), included=True),
                 RosterEntry("wynn", "Wynn Riley", "Management",
                             included=False)], path)
    loaded = {e.username: e for e in load_roster(path)}
    assert loaded["A.Patel"].aliases == ("Duarte.Patel",)
    assert isinstance(loaded["A.Patel"].aliases, tuple)
    assert loaded["A.Patel"].department == "CSQA"
    assert loaded["wynn"].included is False


def test_merge_adds_a_new_portal_user_with_no_department_and_flags_it():
    """A joiner must appear for a decision, never be silently included with a
    guessed department."""
    existing = [RosterEntry("moretti", "Moretti Zion", "Development")]
    users = [PortalUser("moretti", "Moretti Zion", CONTOSO, True),
             PortalUser("newbie", "New Person", CONTOSO, True)]
    merged, devs = merge_portal_users(existing, users)
    assert len(merged) == 2
    newbie = next(e for e in merged if e.username == "newbie")
    assert newbie.department == ""
    assert newbie.included is False
    assert any(d.kind == "roster_department_unknown" and "newbie" in d.subject
               for d in devs)


def test_merge_never_overwrites_a_department_you_have_already_set():
    existing = [RosterEntry("moretti", "Moretti Zion", "Development")]
    users = [PortalUser("moretti", "Moretti Z.", CONTOSO, True)]
    merged, _ = merge_portal_users(existing, users)
    assert merged[0].department == "Development"
    # the whole stored entry is left alone on a match -- the portal's own
    # (possibly stale or differently-cased) display name is not synced in
    assert merged[0].display_name == "Moretti Zion"
    assert merged[0].included is True


def test_merge_flags_a_roster_member_the_portal_no_longer_lists():
    """m.peyton logged time but had no Contoso user record -- a real case.

    The portal list here is non-empty (moretti IS on it), so this exercises
    "the portal lacks THIS member" -- a different failure mode from "the
    portal list came back empty", which has its own test below and its own
    deviation kind.
    """
    existing = [RosterEntry("m.peyton", "M Peyton", "Deployment"),
                RosterEntry("moretti", "Moretti Zion", "Development")]
    users = [PortalUser("moretti", "Moretti Zion", CONTOSO, True)]
    merged, devs = merge_portal_users(existing, users)
    not_in_portal = [d for d in devs if d.kind == "roster_not_in_portal"]
    assert len(not_in_portal) == 1
    assert not_in_portal[0].subject == "m.peyton"
    assert {e.username for e in merged} == {"m.peyton", "moretti"}   # both kept


def test_merge_flags_a_wholly_empty_portal_list_as_one_signal_not_per_member():
    """An empty portal list is a FETCH failure (the Task 12 harvest went
    wrong), not every roster member leaving the company overnight. It must
    produce exactly one roster_portal_list_empty deviation -- never a
    roster_not_in_portal per member -- and every existing member must still
    be kept."""
    existing = [RosterEntry("m.peyton", "M Peyton", "Deployment"),
                RosterEntry("moretti", "Moretti Zion", "Development")]
    merged, devs = merge_portal_users(existing, [])
    assert len(devs) == 1
    assert devs[0].kind == "roster_portal_list_empty"
    assert not any(d.kind == "roster_not_in_portal" for d in devs)
    assert {e.username for e in merged} == {"m.peyton", "moretti"}


def test_merge_flags_a_missing_member_even_when_other_users_are_present():
    """The empty-list case above is the boundary; this is the mainline shape --
    most of the roster IS on the portal and one specific person is not."""
    existing = [RosterEntry("moretti", "Moretti Zion", "Development"),
                RosterEntry("m.peyton", "M Peyton", "Deployment")]
    users = [PortalUser("moretti", "Moretti Zion", CONTOSO, True)]
    merged, devs = merge_portal_users(existing, users)
    assert any(d.kind == "roster_not_in_portal" and d.subject == "m.peyton"
               for d in devs)
    assert {e.username for e in merged} == {"moretti", "m.peyton"}


def test_merge_treats_usernames_as_case_sensitively_distinct():
    """Real usernames on this portal differ only by case (A.Patel vs
    a.kendall-style casing is deliberate) -- merge must never fold them."""
    existing = [RosterEntry("moretti", "Moretti Zion", "Development")]
    users = [PortalUser("Moretti", "Moretti Zion", CONTOSO, True)]
    merged, devs = merge_portal_users(existing, users)
    assert {e.username for e in merged} == {"moretti", "Moretti"}
    assert any(d.kind == "roster_department_unknown" and d.subject == "Moretti"
               for d in devs)


def test_an_unreadable_roster_file_raises_instead_of_reverting_to_the_seed(tmp_path):
    """cli.run saves the roster every run, so returning the seed here destroyed
    the file on the next save.

    Months of curation -- departments assigned to joiners, leavers excluded,
    aliases added for renames -- replaced by the 57-entry seed, unrecoverably,
    from one stray comma. Excluded leavers reappeared at 0 hours and hand-set
    departments reverted with no deviation at all.
    """
    from wtr.store.roster import RosterFileUnreadable

    path = tmp_path / "wtr_roster.json"
    path.write_text('{"members": [{"username": "moretti"},]}', encoding="utf-8")
    with pytest.raises(RosterFileUnreadable, match="could not be read"):
        load_roster(path)


def test_an_absent_roster_file_still_falls_back_to_the_seed(tmp_path):
    """Absent and corrupt must stay distinct: a first run has no file yet."""
    entries = load_roster(tmp_path / "does-not-exist.json")
    assert len(entries) == 57
