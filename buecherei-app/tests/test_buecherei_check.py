"""Tests with made-up data only: no network, no browser, no credentials."""

from __future__ import annotations

import sys
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import buecherei_check as bc  # noqa: E402


class FixedDate(date):
    @classmethod
    def today(cls):
        return cls(2026, 3, 10)


TODAY = FixedDate.today()
KOHA = "Korntal-Muenchingen (Koha)"
STUTTGART = "Stadtbibliothek Stuttgart (aDISWeb)"


def loan(days, renewable=True, **kwargs):
    return bc.Loan(
        title="Testbuch", due_date=TODAY + timedelta(days=days),
        renewable=renewable, overdue=days < 0, **kwargs,
    )


class FixedDateTestCase(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(bc, "date", FixedDate)
        patcher.start()
        self.addCleanup(patcher.stop)


class ReportTest(FixedDateTestCase):
    def report(self, *loans, portal=KOHA, error=None):
        return bc.build_report([bc.AccountResult("Testkonto", portal, list(loans), error)])

    def test_overdue(self):
        report = self.report(loan(-2))
        self.assertIn("MINDESTENS EIN BUCH IST UEBERFAELLIG", report)
        self.assertIn("UEBERFAELLIG Testbuch -- seit 2 Tag(en) (faellig war am 08.03.2026)", report)

    def test_urgent_up_to_three_days(self):
        report = self.report(loan(3))
        self.assertIn("Mindestens ein Buch ist in \u2264 3 Tagen faellig", report)
        self.assertIn("DRINGEND Testbuch -- faellig am 13.03.2026 (in 3 Tag(en))", report)

    def test_due_soon_from_four_to_seven_days(self):
        for days in (4, 7):
            with self.subTest(days=days):
                report = self.report(loan(days))
                self.assertIn("bald faellig Testbuch", report)
                self.assertNotIn("DRINGEND", report)

    def test_not_due_soon(self):
        report = self.report(loan(8))
        self.assertIn("\u2705 Testbuch", report)
        self.assertIn("Kein Buch ist ueberfaellig oder dringend faellig.", report)

    def test_unknown_renewability(self):
        report = self.report(loan(10, renewable=None), portal=STUTTGART)
        self.assertIn("(in 10 Tag(en)), Verlaengerbarkeit unbekannt, bitte pruefen", report)
        self.assertNotIn("verlaengerbar", report)

    def test_koha_renewability_wording(self):
        self.assertTrue(self.line(loan(10)).endswith(", verlaengerbar"))
        self.assertTrue(self.line(loan(10, renewable=False)).endswith(", NICHT verlaengerbar"))
        self.assertTrue(
            self.line(loan(10, renewable=False, renew_note="vorgemerkt"))
            .endswith(", NICHT verlaengerbar (vorgemerkt)")
        )

    def line(self, item):
        return next(ln for ln in self.report(item).splitlines() if "Testbuch" in ln)

    def test_no_loans(self):
        report = self.report()
        self.assertIn("Keine ausgeliehenen Medien.", report)
        self.assertIn("Kein Buch ist ueberfaellig oder dringend faellig.", report)

    def test_failed_check_is_not_reported_as_all_clear(self):
        report = self.report(error="Login fehlgeschlagen")
        self.assertIn("FEHLER: Login fehlgeschlagen", report)
        self.assertIn("Nicht alle Konten konnten geprueft werden", report)
        self.assertNotIn("Kein Buch ist ueberfaellig", report)
        self.assertNotIn("Keine ausgeliehenen Medien", report)


class StuttgartParserTest(FixedDateTestCase):
    def test_renewability_is_unknown(self):
        row = mock.Mock()
        row.inner_text.return_value = "Markieren\nEin erfundener Buchtitel\n09.03.2026"
        page = mock.MagicMock()
        page.locator.return_value.count.return_value = 1
        page.locator.return_value.nth.return_value = row
        page.get_by_text.side_effect = lambda text, **_: mock.Mock(
            **{"count.return_value": 0 if text == "Keine Ausleihen" else 1}
        )
        for getter in (page.get_by_role, page.get_by_label):
            getter.return_value.count.return_value = 1
        account = {"name": "Testkonto", "portal_url": "https://example.invalid",
                   "username": "test", "password": "test"}

        result = bc.check_stuttgart(page, account, debug=False)

        self.assertIsNone(result.error)
        self.assertEqual(len(result.loans), 1)
        self.assertEqual(result.loans[0].title, "Ein erfundener Buchtitel")
        self.assertTrue(result.loans[0].overdue)
        self.assertIsNone(result.loans[0].renewable)


if __name__ == "__main__":
    unittest.main()
