"""Scraping the Cold Temperature Airports PDF, and the gates that guard against a layout change."""

from datetime import date

import pdfplumber
import pytest

from cta_navdata import cold_temp, nasr
from cta_navdata.validate import ValidationError

from .conftest import FIXTURES


class TestScrape:
    def test_reads_the_published_validity_window(self, cold_temperature_list):
        assert cold_temperature_list.effective_from == date(2025, 10, 2)
        assert cold_temperature_list.effective_to == date(2026, 9, 3)
        assert cold_temperature_list.covers(date(2026, 7, 9))

    def test_reads_the_affected_segments_of_a_row(self, cold_temperature_list):
        juneau = cold_temperature_list.by_identifier()["PAJN"]

        assert juneau.affected_segments == ("Intermediate", "Final")

    def test_reads_a_temperature_above_freezing(self, cold_temperature_list):
        """Most limits are negative, so an unsigned one must not be mis-parsed."""
        assert cold_temperature_list.by_identifier()["PAJN"].restriction_temperature_c == 1

    def test_joins_an_airport_name_wrapped_across_lines(self, cold_temperature_list):
        anchorage = cold_temperature_list.by_identifier()["PANC"]

        assert anchorage.name == "Ted Stevens Anchorage Intl"
        assert anchorage.affected_segments == ("Initial",)

    def test_flags_the_military_table_on_the_last_page(self, cold_temperature_list):
        by_identifier = cold_temperature_list.by_identifier()

        assert by_identifier["PAEI"].military
        assert not by_identifier["PABT"].military

    def test_skips_the_state_group_headings(self, cold_temperature_list):
        identifiers = {airport.identifier for airport in cold_temperature_list.airports}

        assert "Alaska" not in identifiers


class TestScrapeOpenEndedEdition:
    def test_reads_an_effective_date_standing_until_superseded(self, open_ended_cold_temperature_list):
        assert open_ended_cold_temperature_list.effective_from == date(2026, 9, 4)
        assert open_ended_cold_temperature_list.effective_to is None
        assert open_ended_cold_temperature_list.covers(date(2027, 9, 30))
        assert not open_ended_cold_temperature_list.covers(date(2026, 9, 3))

    def test_reads_a_signed_temperature_above_freezing(self, open_ended_cold_temperature_list):
        assert open_ended_cold_temperature_list.by_identifier()["PAJN"].restriction_temperature_c == 1

    def test_reads_a_temperature_printed_without_its_unit(self, open_ended_cold_temperature_list):
        assert open_ended_cold_temperature_list.by_identifier()["KEFK"].restriction_temperature_c == -32

    def test_reattaches_a_mark_set_on_the_state_label_above_its_row(self, open_ended_cold_temperature_list):
        """D55's X is typeset on the North Dakota label line rather than its own."""
        robertson = open_ended_cold_temperature_list.by_identifier()["D55"]

        assert robertson.affected_segments == ("Final",)

    def test_flags_the_military_table_on_the_last_page(self, open_ended_cold_temperature_list):
        assert open_ended_cold_temperature_list.by_identifier()["PAEI"].military


class TestLayoutGates:
    """The scrape must fail rather than silently attribute X marks to the wrong segment."""

    def test_a_mark_between_columns_is_rejected(self):
        columns = dict(zip(cold_temp.SEGMENT_HEADINGS, (373.9, 428.0, 479.8, 522.4), strict=True))

        with pytest.raises(ValidationError, match="matches 0 of the segment columns"):
            cold_temp._column_at(400.0, columns, _page(), {"top": 100.0})

    def test_a_mark_matching_two_columns_is_rejected(self):
        """Columns closer together than the tolerance can no longer be told apart."""
        columns = dict(zip(cold_temp.SEGMENT_HEADINGS, (373.9, 380.0, 479.8, 522.4), strict=True))

        with pytest.raises(ValidationError, match="matches 2 of the segment columns"):
            cold_temp._column_at(377.0, columns, _page(), {"top": 100.0})

    def test_cells_disagreeing_with_the_marks_are_rejected(self):
        """Simulates extraction losing a segment that the page visibly marks."""
        with pdfplumber.open(FIXTURES / "Cold_Temp_Airports.pdf") as pdf:
            page = pdf.pages[0]
            table = page.find_tables()[0]
            columns = cold_temp._segment_columns(page, table)
            understated = [
                airport
                for airport in cold_temp._read_table(page, table, None)
                if airport.identifier != "PAJN"
            ]

            with pytest.raises(ValidationError, match="X marks disagree with the extracted table"):
                cold_temp._reject_mismatched_marks(page, table, columns, understated)

    def test_a_mark_on_a_state_label_over_a_marked_row_is_left_to_fail(self):
        """Only a row with no marks of its own can have been the one set a line low."""
        rows = [
            ["North Dakota", "", "", "", "", "X", ""],
            ["D55", "Robertson Field", "-35C", "", "X", "", ""],
        ]

        with pytest.raises(ValidationError, match="cannot read row"):
            cold_temp._reject_unreadable_rows(cold_temp._reattach_stray_marks(rows), _page())


class TestWithdrawn:
    """The list is reissued less often than the cycle, so it can name an airport the FAA has closed."""

    def test_an_airport_deleted_from_nasr_is_withdrawn(self):
        closed = _listed("3I2", -16)

        assert _list(closed, _listed("KMSO", -11)).withdrawn(_facilities(_facility("MSO", "KMSO", -11))) == (
            closed,
        )

    def test_an_airport_still_in_nasr_is_not_withdrawn(self):
        """One that only the CIFP dropped is an omission, whatever code the list names it by."""
        listed = _list(_listed("3I2", -16), _listed("KMSO", -11))

        assert not listed.withdrawn(_facilities(_facility("3I2", None, None), _facility("MSO", "KMSO", None)))

    def test_an_airport_that_may_have_been_reidentified_is_not_withdrawn(self):
        """A flagged facility the list does not name may be the missing airport under a new code."""
        assert not _list(_listed("3I2", -16)).withdrawn(_facilities(_facility("PPV", "KPPV", -16)))

    def test_a_flagged_facility_with_another_temperature_does_not_prevent_a_withdrawal(self):
        """NASR flags a few Alaskan airports the list never names."""
        assert _list(_listed("3I2", -16)).withdrawn(_facilities(_facility("HNS", "PAHN", -18)))

    def test_a_military_airport_is_never_withdrawn(self):
        """NASR publishes no restriction for most of them, so a new code would go unnoticed."""
        assert not _list(_listed("PASV", -21, military=True)).withdrawn({})


def _list(*airports):
    return cold_temp.ColdTemperatureList(date(2026, 9, 4), None, airports)


def _listed(identifier, temperature, *, military=False):
    return cold_temp.ColdTemperatureAirport(identifier, identifier, temperature, ("Final",), military)


def _facility(faa_identifier, icao_identifier, temperature):
    return nasr.AirportRecord("00001.A", faa_identifier, icao_identifier, None, None, None, temperature)


def _facilities(*records):
    return {record.faa_identifier: record for record in records}


def _page():
    """A stand-in page, used only for the page number in the error message."""
    return type("Page", (), {"page_number": 1})()
