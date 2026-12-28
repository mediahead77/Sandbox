"""Tests with made-up data only: no network, no browser, no credentials."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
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


class NotificationTest(FixedDateTestCase):
    def notification(self, *loans, error=None):
        return bc.build_notification([bc.AccountResult("Testkonto", KOHA, list(loans), error)])

    def test_silent_when_nothing_needs_attention(self):
        self.assertIsNone(self.notification())
        self.assertIsNone(self.notification(loan(15)))

    def test_due_within_two_weekly_runs(self):
        self.assertEqual(
            self.notification(loan(14), loan(13), loan(15)),
            ("Bücherei: 2 bald fällig", "Testkonto: 2 fällig ab 23.03."),
        )

    def test_overdue(self):
        self.assertEqual(
            self.notification(loan(-1), loan(5)),
            ("Bücherei: 1 überfällig", "Testkonto: 1 überfällig; Testkonto: 1 fällig ab 15.03."),
        )

    def test_failed_account(self):
        self.assertEqual(
            self.notification(error="Login fehlgeschlagen"),
            ("Bücherei: bitte prüfen", "Testkonto: nicht geprüft"),
        )

    def test_failed_account_next_to_due_loans(self):
        title, body = bc.build_notification([
            bc.AccountResult("A", KOHA, [loan(5)]),
            bc.AccountResult("B", KOHA, error="Fehler"),
        ])
        self.assertEqual(title, "Bücherei: 1 bald fällig, Prüfung unvollständig")
        self.assertEqual(body, "A: 1 fällig ab 15.03.; B: nicht geprüft")

    def test_unclear_due_date(self):
        title, body = self.notification(bc.Loan("Testbuch", None, True))
        self.assertEqual(title, "Bücherei: bitte prüfen")
        self.assertIn("1 mit unklarem Datum", body)

    def test_text_is_passed_as_arguments(self):
        with mock.patch.object(bc.subprocess, "run") as run:
            bc.send_notification('Titel "x"', "Text")
        self.assertEqual(run.call_args.args[0][-2:], ['Titel "x"', "Text"])


class SkipIfCompleteTest(FixedDateTestCase):
    def setUp(self):
        super().setUp()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for name in ("LAST_COMPLETE_FILE", "OVERVIEW_FILE"):
            patcher = mock.patch.object(bc, name, Path(tmp.name) / name)
            patcher.start()
            self.addCleanup(patcher.stop)

    def run_main(self, *args, error=None):
        """Run main() with one made-up account; return whether it was checked."""
        results = [bc.AccountResult("Testkonto", KOHA, error=error)]
        with mock.patch.object(bc, "run_checks", return_value=results) as run_checks, \
                mock.patch.object(sys, "argv", ["buecherei_check.py", *args]), \
                mock.patch("builtins.print"):
            self.assertEqual(bc.main(), 0)
        return run_checks.called

    def test_second_run_is_skipped_after_a_complete_one(self):
        self.assertTrue(self.run_main("--skip-if-complete"))
        self.assertFalse(self.run_main("--skip-if-complete"))

    def test_second_run_repeats_an_incomplete_one(self):
        self.assertTrue(self.run_main("--skip-if-complete", error="Fehler"))
        self.assertTrue(self.run_main("--skip-if-complete"))

    def test_complete_run_on_another_day_does_not_count(self):
        bc.LAST_COMPLETE_FILE.write_text("2026-03-09", encoding="utf-8")
        self.assertTrue(self.run_main("--skip-if-complete"))

    def test_manual_run_is_never_skipped(self):
        self.assertTrue(self.run_main())
        self.assertTrue(self.run_main())

    def test_dry_run_does_not_count_as_complete(self):
        self.run_main("--dry-run")
        self.assertFalse(bc.completed_today())


class RunScriptTest(unittest.TestCase):
    def run_script(self, exit_code):
        """Run run.sh with stand-ins for python3, osascript and caffeinate."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copy(Path(bc.__file__).with_name("run.sh"), root)
            (root / "bin").mkdir()
            for name, code in (("python3", exit_code), ("osascript", 0)):
                stub = root / "bin" / name
                stub.write_text(f'#!/bin/bash\necho "$@" > "{root}/{name}.args"\nexit {code}\n')
                stub.chmod(0o755)
            caffeinate = root / "bin" / "caffeinate"
            caffeinate.write_text('#!/bin/bash\nwhile [[ "$1" == -* ]]; do shift; done\nexec "$@"\n')
            caffeinate.chmod(0o755)
            env = {**os.environ, "PATH": f"{root / 'bin'}:{os.environ['PATH']}"}
            status = subprocess.run(["bash", str(root / "run.sh")], env=env).returncode
            return status, (root / "python3.args").read_text(), (root / "osascript.args").exists()

    def test_success_leaves_notifying_to_the_script(self):
        status, args, notified = self.run_script(0)
        self.assertEqual((status, notified), (0, False))
        self.assertIn("--notify", args)
        self.assertIn("--skip-if-complete", args)

    def test_crash_is_notified_and_keeps_exit_code(self):
        status, _, notified = self.run_script(3)
        self.assertEqual((status, notified), (3, True))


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
