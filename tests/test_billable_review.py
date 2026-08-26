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
          days_since_update=5):
    return {ticket: TicketFacts(ticket=ticket, organization=organization,
                                status=status, status_group="Completed",
                                days_since_reported=400,
                                days_since_update=days_since_update)}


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
    flags = review([entry(hours=1.0)],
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
    records = [entry(user="small", hours=0.4, ticket="1"),
               entry(user="big", hours=9.0, ticket="2")]
    index = {"1": TicketFacts("1", organization="Fabrikam", status="04 - Scoping"),
             "2": TicketFacts("2", organization="Contoso ", status="Closed")}
    flags = review(records, index, WEEK)
    assert flags[0].kind == "client_owned_ticket"
    assert flags[0].hours < flags[1].hours, "it led despite carrying fewer hours"


def test_within_a_priority_the_biggest_hours_still_lead():
    records = [entry(user="a", hours=3.0), entry(user="b", hours=9.0)]
    flags = review(records, facts(status="Closed"), WEEK)
    closed = [f for f in flags if f.kind == "closed_ticket"]
    assert closed[0].hours > closed[-1].hours
