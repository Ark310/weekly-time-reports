"""wtr/core/billable_review.py — internal hours that may be unbilled client work.

Pure logic, so every test here builds its own records. The thresholds under test are
the ones agreed: a single entry over 2.5h, over 50% of a person's TOTAL week on one
internal ticket, and tickets that are closed or stale.
"""
from __future__ import annotations

from datetime import date

import pytest

from wtr.core.billable_review import (
    Flag, TicketFacts, distinct_hours, review, summarise, ticket_facts,
)

WEEK = [date(2026, 8, 17) + __import__("datetime").timedelta(days=i) for i in range(6)]
MON = WEEK[0]


def entry(user="m.duarte", hours=1.0, day=MON, client="Contoso", ticket="47845",
          billable="NO", task="Coding", desc="internal work"):
    return {"UserName": user, "DURATION": str(hours), "TASK_DATE": f"{day}T00:00:00",
            "Client": client, "SupportId": ticket, "BILLABLE": billable,
            "TimeTask": task, "TimeDesc": desc}


def facts(ticket="47845", organization="Contoso ", status="Closed",
          days_since_update=5, last_updated=date(2026, 8, 10)):
    """`last_updated` defaults BEFORE the test week, so a closed ticket counts as
    "time logged after closure" unless a test says otherwise."""
    return {ticket: TicketFacts(ticket=ticket, organization=organization,
                                status=status, status_group="Completed",
                                days_since_reported=400,
                                days_since_update=days_since_update,
                                last_updated=last_updated)}


def kinds(flags):
    return sorted({f.kind for f in flags})


# --- parsing the All Tickets Report ---------------------------------------

def test_ticket_facts_reads_the_portals_own_column_names():
    """The report spells them with spaces: "status group", "days since update"."""
    index = ticket_facts([{
        "id": "78365", "organization": "Contoso ", "status": "Closed",
        "status group": "Completed", "days since reported": "412",
        "days since update": "97",
    }])
    got = index["78365"]
    assert got.status == "Closed"
    assert got.status_group == "Completed"
    assert got.days_since_reported == 412 and got.days_since_update == 97


def test_a_ticket_with_no_id_is_skipped_rather_than_keyed_on_blank():
    assert ticket_facts([{"id": "", "status": "Closed"}]) == {}


def test_missing_day_counts_are_none_not_zero():
    """Zero means "updated today", which is the opposite of "we do not know"."""
    got = ticket_facts([{"id": "1", "days since update": ""}])["1"]
    assert got.days_since_update is None


def test_the_internal_org_matches_despite_the_portals_trailing_space():
    """The ticket export spells it "Contoso " and the time ledger "Contoso". An
    exact match finds nothing, and this module would report all clear for ever."""
    assert TicketFacts("1", organization="Contoso ").is_internal
    assert TicketFacts("1", organization="contoso").is_internal
    assert not TicketFacts("1", organization="Fabrikam").is_internal


# --- the agreed rules ----------------------------------------------------

def test_a_single_entry_over_two_and_a_half_hours_is_flagged():
    flags = review([entry(hours=2.6)], facts(status="04 - Scoping"), WEEK)
    assert "large_entry" in kinds(flags)
    assert any("2.60" in f.detail for f in flags)


def test_an_entry_at_exactly_the_threshold_is_not_flagged():
    """"Over 2.5" means over. Flagging the boundary doubles the list for nothing."""
    flags = review([entry(hours=2.5)], facts(status="04 - Scoping"), WEEK)
    assert "large_entry" not in kinds(flags)


def test_a_billable_entry_is_never_flagged():
    """The whole point is finding NON-billable hours that should have been billed.

    Concentration included: somebody assigned to one internal project full time and
    billing every hour of it has missed no opportunity.
    """
    flags = review([entry(hours=8.0, billable="YES")],
                   facts(status="04 - Scoping"), WEEK)
    assert flags == []


def test_work_for_a_real_client_is_left_alone():
    """This module only ever comments on internal time."""
    flags = review([entry(hours=8.0, client="Northwind")], facts(), WEEK)
    assert flags == []


def test_concentration_is_measured_against_the_whole_week_not_just_internal_time():
    """Agreed as a share of TOTAL time. Against internal-only time, somebody with
    one small internal entry and a full week of client work reads as 100%."""
    records = [entry(hours=2.0, ticket="47845"),
               entry(hours=30.0, client="Northwind", ticket="900", billable="YES")]
    flags = review(records, facts(), WEEK)
    assert "single_ticket_concentration" not in kinds(flags)


def test_a_week_spent_on_one_internal_ticket_is_flagged():
    records = [entry(hours=30.0, ticket="47845"),
               entry(hours=4.0, client="Northwind", ticket="900", billable="YES")]
    flags = review(records, facts(), WEEK)
    concentration = [f for f in flags if f.kind == "single_ticket_concentration"]
    assert len(concentration) == 1
    assert concentration[0].ticket == "47845"
    assert "88%" in concentration[0].detail          # 30 of 34
    assert "non-billable" in concentration[0].detail


def test_concentration_reports_how_much_of_it_was_unbilled():
    """A person genuinely assigned to one internal project full time, billing it,
    is not the problem. The unbilled portion is what matters."""
    records = [entry(hours=20.0, billable="YES"), entry(hours=10.0, billable="NO")]
    flags = review(records, facts(), WEEK)
    concentration = next(f for f in flags if f.kind == "single_ticket_concentration")
    assert "30.00 h, of which 10.00 h non-billable" in concentration.detail


def test_hours_on_a_closed_ticket_are_flagged():
    flags = review([entry(hours=1.0)], facts(status="Closed"), WEEK)
    assert "closed_ticket" in kinds(flags)


def test_hours_on_an_open_ticket_are_not_flagged_as_closed():
    flags = review([entry(hours=1.0)], facts(status="10 - In TFS Queue"), WEEK)
    assert "closed_ticket" not in kinds(flags)


def test_hours_on_a_ticket_untouched_for_months_are_flagged():
    flags = review([entry(hours=1.0)],
                   facts(status="04 - Scoping", days_since_update=200), WEEK)
    stale = [f for f in flags if f.kind == "stale_ticket"]
    assert stale and "200 days" in stale[0].detail


def test_a_recently_updated_ticket_is_not_stale():
    flags = review([entry(hours=1.0)],
                   facts(status="04 - Scoping", days_since_update=3), WEEK)
    assert "stale_ticket" not in kinds(flags)


def test_a_ticket_of_unknown_age_is_not_guessed_at():
    """days_since_update=None means the report did not say. Treating that as 0 would
    hide stale tickets; treating it as huge would invent them."""
    index = {"47845": TicketFacts("47845", organization="Contoso ",
                                  status="04 - Scoping", days_since_update=None)}
    flags = review([entry(hours=1.0)], index, WEEK)
    assert "stale_ticket" not in kinds(flags)


def test_internal_time_on_a_ticket_owned_by_a_paying_client_is_flagged():
    """The strongest signal available: the ticket belongs to a client, but the time
    was booked internal and marked non-billable."""
    flags = review([entry(hours=4.0)],
                   facts(organization="Fabrikam", status="04 - Scoping"), WEEK)
    owned = [f for f in flags if f.kind == "client_owned_ticket"]
    assert owned and "Fabrikam" in owned[0].detail


def test_a_ticket_that_really_is_internal_is_not_flagged_as_client_owned():
    flags = review([entry(hours=1.0)],
                   facts(organization="Contoso ", status="04 - Scoping"), WEEK)
    assert "client_owned_ticket" not in kinds(flags)


def test_a_ticket_missing_from_the_report_produces_no_ticket_based_flags():
    """432 of 434 matched on real data. The two that did not must not be invented
    into closed, stale or client-owned."""
    flags = review([entry(hours=1.0, ticket="99999")], {}, WEEK)
    # Concentration needs no ticket facts, so it may still fire. The three that DO
    # depend on the report must not be invented out of nothing.
    assert "closed_ticket" not in kinds(flags)
    assert "stale_ticket" not in kinds(flags)
    assert "client_owned_ticket" not in kinds(flags)


# --- scope ---------------------------------------------------------------

def test_only_the_reported_week_is_reviewed():
    flags = review([entry(hours=8.0, day=date(2026, 7, 1))], facts(), WEEK)
    assert flags == []


def test_only_the_people_in_the_report_are_reviewed():
    """It must never comment on somebody the report does not cover."""
    records = [entry(user="in.report", hours=8.0),
               entry(user="not.in.report", hours=8.0)]
    flags = review(records, facts(), WEEK, users=["in.report"])
    assert {f.user for f in flags} == {"in.report"}


def test_usernames_match_regardless_of_case():
    flags = review([entry(user="M.Duarte", hours=8.0)], facts(), WEEK,
                   users=["m.duarte"])
    assert flags, "a case difference must not silently drop somebody"


def test_an_unreadable_duration_counts_as_zero_rather_than_raising():
    """Blank DURATIONs are real -- 77 of them in a full year."""
    flags = review([entry(hours="")], facts(), WEEK)
    assert flags == [] or all(f.hours == 0 for f in flags)


# --- reporting -----------------------------------------------------------

def test_flags_are_ordered_worst_first():
    records = [entry(hours=3.0, ticket="1"), entry(hours=9.0, ticket="2")]
    index = {t: TicketFacts(t, organization="Contoso ", status="04 - Scoping")
             for t in ("1", "2")}
    flags = review(records, index, WEEK)
    assert flags[0].hours >= flags[-1].hours


def test_summarise_groups_by_kind_worst_first():
    flags = [Flag("closed_ticket", "a", "1", 10.0, ""),
             Flag("large_entry", "a", "1", 3.0, ""),
             Flag("closed_ticket", "b", "2", 5.0, "")]
    rows = summarise(flags)
    assert rows[0] == ("closed_ticket", 2, 15.0)
    assert rows[1] == ("large_entry", 1, 3.0)


def test_distinct_hours_does_not_double_count_one_entry_across_kinds():
    """A 6h entry on a closed, stale, client-owned ticket trips four flags. Adding
    the kind totals would report 24 hours of opportunity where there are 6."""
    flags = [Flag("large_entry", "a", "1", 6.0, ""),
             Flag("closed_ticket", "a", "1", 6.0, ""),
             Flag("stale_ticket", "a", "1", 6.0, ""),
             Flag("client_owned_ticket", "a", "1", 6.0, "")]
    assert distinct_hours(flags) == pytest.approx(6.0)


def test_distinct_hours_excludes_the_concentration_aggregate():
    """Concentration sums entries already counted individually, so including it
    would inflate the total again."""
    flags = [Flag("large_entry", "a", "1", 6.0, ""),
             Flag("single_ticket_concentration", "a", "1", 30.0, "")]
    assert distinct_hours(flags) == pytest.approx(6.0)


def test_two_different_people_on_the_same_ticket_both_count():
    flags = [Flag("closed_ticket", "a", "1", 4.0, ""),
             Flag("closed_ticket", "b", "1", 4.0, "")]
    assert distinct_hours(flags) == pytest.approx(8.0)


def test_every_flag_carries_the_hours_and_the_ticket():
    """A flag you cannot check in a few seconds is a flag nobody checks."""
    flags = review([entry(hours=4.0)], facts(organization="Fabrikam"), WEEK)
    assert flags
    for flag in flags:
        assert flag.ticket and flag.user
        assert flag.hours > 0
        assert f"{flag.hours:.2f}" in flag.detail or "%" in flag.detail


def test_client_owned_flags_lead_regardless_of_how_few_hours_they_carry():
    """On real data they were 6.92 of 285 hours, so sorting by hours alone put the
    most actionable rows near row 300 where nobody scrolls. They are the only signal
    that names a client who could have been billed."""
    records = [entry(user="small", hours=3.4, ticket="1"),
               entry(user="small", hours=20.0, client="Northwind", ticket="9",
                     billable="YES"),
               entry(user="big", hours=9.0, ticket="2"),
               entry(user="big", hours=40.0, client="Northwind", ticket="9",
                     billable="YES")]
    index = {"1": TicketFacts("1", organization="Fabrikam", status="04 - Scoping"),
             "2": TicketFacts("2", organization="Contoso ", status="04 - Scoping")}
    flags = review(records, index, WEEK)
    owned = [i for i, f in enumerate(flags) if f.kind == "client_owned_ticket"]
    others = [i for i, f in enumerate(flags)
              if f.kind not in ("client_owned_ticket", "internal_over_client")]
    assert owned, flags
    assert min(owned) < min(others), "the client-owned entry must lead the rest"
    assert flags[min(owned)].hours < flags[min(others)].hours


def test_within_a_priority_the_biggest_hours_still_lead():
    records = [entry(user="a", hours=3.0), entry(user="b", hours=9.0)]
    flags = review(records, facts(status="Closed"), WEEK)
    closed = [f for f in flags if f.kind == "closed_ticket"]
    assert len(closed) == 2, closed
    assert closed[0].hours > closed[-1].hours


# --- the rules reworked after reviewing real false positives --------------

def test_a_small_internal_entry_on_a_client_ticket_is_no_longer_flagged():
    """All six client-owned flags in one real week were 0.43-1.67h of ordinary
    practice -- knowledge transfer, internal scoping, config work -- each sitting
    beside correctly billed client entries on the same ticket. Six false positives
    out of six, which is how a signal trains people to ignore the whole list.
    """
    flags = review([entry(hours=1.67)],
                   facts(organization="Fabrikam", status="04 - Scoping"), WEEK)
    assert "client_owned_ticket" not in kinds(flags)


def test_a_substantial_internal_entry_on_a_client_ticket_still_is():
    flags = review([entry(hours=3.5)],
                   facts(organization="Fabrikam", status="04 - Scoping"), WEEK)
    assert "client_owned_ticket" in kinds(flags)


def test_the_client_owned_threshold_is_over_three_hours_not_at_it():
    for hours, expected in ((3.0, False), (3.01, True)):
        flags = review([entry(hours=hours)],
                       facts(organization="Fabrikam", status="04 - Scoping"), WEEK)
        assert ("client_owned_ticket" in kinds(flags)) is expected, hours


def test_hours_logged_before_a_ticket_closed_are_not_flagged():
    """Work done while the ticket was open, closed afterwards, is ordinary. On a
    real week this separated 25 legitimate entries (37.04 h) from 156 (214.90 h)
    that genuinely landed after the ticket's last update."""
    flags = review([entry(hours=1.0, day=WEEK[0])],
                   facts(status="Closed", last_updated=date(2026, 8, 20)), WEEK)
    assert "closed_ticket" not in kinds(flags)


def test_hours_logged_after_a_ticket_closed_are_flagged():
    flags = review([entry(hours=1.0, day=WEEK[4])],
                   facts(status="Closed", last_updated=date(2026, 8, 10)), WEEK)
    closed = [f for f in flags if f.kind == "closed_ticket"]
    assert closed and "2026-08-10" in closed[0].detail


def test_a_closed_ticket_with_no_update_date_is_not_guessed_at():
    """Without a cutoff there is no way to tell before from after, and inventing
    one either buries the real cases or manufactures them."""
    index = {"47845": TicketFacts("47845", organization="Contoso ",
                                  status="Closed", last_updated=None)}
    flags = review([entry(hours=1.0)], index, WEEK)
    assert "closed_ticket" not in kinds(flags)


def test_a_week_that_went_more_to_internal_work_than_clients_is_flagged():
    """The rule that replaces reading an aggregate as a single entry: the person is
    the unit and their internal tickets are the evidence."""
    records = [entry(user="someone", hours=8.09, ticket="71738"),
               entry(user="someone", hours=4.0, client="Northwind", ticket="9",
                     billable="YES")]
    flags = review(records, facts(ticket="71738", status="04 - Scoping"), WEEK)
    over = [f for f in flags if f.kind == "internal_over_client"]
    assert over and over[0].ticket == "71738"
    assert "8.09 h internal against 4.00 h client" in over[0].detail


def test_a_week_that_went_mostly_to_clients_is_not_flagged():
    """moretti's real week: 42.34 h total, 9.76 h internal against 32.58 h client,
    with 8.09 h across six entries on one internal ticket. He was reported as a
    wrong flag, and under this rule he is correctly silent."""
    records = [entry(user="moretti", hours=8.09, ticket="71738"),
               entry(user="moretti", hours=1.67, ticket="78343"),
               entry(user="moretti", hours=32.58, client="Fabrikam", ticket="9",
                     billable="YES")]
    flags = review(records, facts(ticket="71738", status="04 - Scoping"), WEEK)
    assert "internal_over_client" not in kinds(flags)


def test_a_fully_billed_internal_week_is_not_flagged_as_internal_over_client():
    """Internal work that was billed is not a missed opportunity."""
    records = [entry(user="a", hours=30.0, billable="YES"),
               entry(user="a", hours=2.0, client="Northwind", billable="YES")]
    flags = review(records, facts(status="04 - Scoping"), WEEK)
    assert "internal_over_client" not in kinds(flags)


def test_only_the_tickets_carrying_unbilled_time_are_listed_as_evidence():
    records = [entry(user="a", hours=10.0, ticket="billed", billable="YES"),
               entry(user="a", hours=9.0, ticket="unbilled", billable="NO"),
               entry(user="a", hours=1.0, client="Northwind", billable="YES")]
    index = {t: TicketFacts(t, organization="Contoso ", status="04 - Scoping")
             for t in ("billed", "unbilled")}
    flags = review(records, index, WEEK)
    over = [f.ticket for f in flags if f.kind == "internal_over_client"]
    assert over == ["unbilled"], over


def test_the_person_level_view_leads_the_list():
    """It is the question being asked -- whose week went to internal work instead
    of clients -- and its rows carry the most hours."""
    records = [entry(user="a", hours=9.0, ticket="1"),
               entry(user="a", hours=1.0, client="Northwind", billable="YES")]
    flags = review(records, facts(ticket="1", status="04 - Scoping"), WEEK)
    assert flags[0].kind == "internal_over_client"


# --- merging rows that describe the same entry ----------------------------

def test_two_reasons_about_one_entry_become_one_row():
    """emerson.bailey's case: the same 1.37h entry was both on a closed ticket and on
    a long-untouched one, and appeared as two near-identical rows."""
    from wtr.core.billable_review import merge_flags

    flags = [Flag("closed_ticket", "emerson.bailey", "74517", 1.37, "closed", "523690"),
             Flag("stale_ticket", "emerson.bailey", "74517", 1.37, "stale", "523690")]
    merged = merge_flags(flags)
    assert len(merged) == 1
    assert merged[0].kinds == ("closed_ticket", "stale_ticket")
    assert merged[0].details == ("closed", "stale")
    assert merged[0].hours == pytest.approx(1.37)


def test_two_different_entries_are_never_merged_even_when_identical_otherwise():
    """The trap this avoids: emerson.bailey logged two separate 0.47h entries against
    ticket 74517 on consecutive days. Merging on person+ticket+hours would have
    collapsed them and lost real work -- one real group would have merged 34."""
    from wtr.core.billable_review import merge_flags

    flags = [Flag("closed_ticket", "emerson.bailey", "74517", 0.47, "18th", "522678"),
             Flag("closed_ticket", "emerson.bailey", "74517", 0.47, "19th", "522993")]
    merged = merge_flags(flags)
    assert len(merged) == 2, "two distinct entries were merged into one"


def test_the_two_person_level_signals_merge_with_each_other():
    """They carry no entry id -- they are about a person and a ticket -- and they
    are two ways of saying the same thing."""
    from wtr.core.billable_review import merge_flags

    flags = [Flag("internal_over_client", "m.duarte", "47845", 33.5, "a"),
             Flag("single_ticket_concentration", "m.duarte", "47845", 33.5, "b")]
    merged = merge_flags(flags)
    assert len(merged) == 1
    assert set(merged[0].kinds) == {"internal_over_client",
                                    "single_ticket_concentration"}


def test_a_person_level_signal_never_merges_into_a_single_entry_row():
    """They mean different things: one is a whole week, the other is one entry."""
    from wtr.core.billable_review import merge_flags

    flags = [Flag("internal_over_client", "a", "1", 30.0, "week"),
             Flag("closed_ticket", "a", "1", 1.5, "entry", "999")]
    assert len(merge_flags(flags)) == 2


def test_a_flag_with_no_entry_id_stays_its_own_row():
    """Guessing that two id-less flags are the same entry would merge real work."""
    from wtr.core.billable_review import merge_flags

    flags = [Flag("large_entry", "a", "1", 3.0, "x"),
             Flag("large_entry", "a", "1", 3.0, "y")]
    assert len(merge_flags(flags)) == 2


def test_merging_preserves_the_worst_first_order():
    from wtr.core.billable_review import merge_flags

    flags = [Flag("closed_ticket", "a", "1", 9.0, "big", "1"),
             Flag("closed_ticket", "b", "2", 2.0, "small", "2")]
    merged = merge_flags(flags)
    assert [m.hours for m in merged] == [9.0, 2.0]


def test_review_stamps_the_entry_id_on_per_entry_flags():
    from wtr.core.billable_review import _AGGREGATE_KINDS

    records = [dict(entry(hours=4.0), ID="500123")]
    flags = review(records, facts(organization="Fabrikam", status="04 - Scoping"), WEEK)
    per_entry = [f for f in flags if f.kind not in _AGGREGATE_KINDS]
    assert per_entry and all(f.entry_id == "500123" for f in per_entry), per_entry
    # The person-level signals are about a week, not an entry, so they carry none.
    assert all(f.entry_id == "" for f in flags if f.kind in _AGGREGATE_KINDS)
