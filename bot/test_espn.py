"""Offline regression tests: python -m unittest discover -s bot."""
from collections import Counter
from datetime import date
import unittest

from espn import fetch_notice_rows, load_fixtures, parse_event


def event(pair, kickoff, status="STATUS_SCHEDULED"):
    home, away = pair.split("-")
    return {
        "id": pair, "date": kickoff,
        "status": {"type": {"name": status, "completed": status == "STATUS_FULL_TIME"}},
        "competitions": [{"competitors": [
            {"homeAway": side, "team": {"id": team, "name": team}, "score": "1"}
            for side, team in (("home", home), ("away", away))
        ]}],
    }


class ScoreboardTests(unittest.TestCase):
    def setUp(self):
        self.pairs, _ = load_fixtures()

    def round_pairs(self, number):
        return [pair for pair, r in self.pairs.items() if r == number]

    def scoreboard(self, responses):
        calls = []

        def get(url, *, params, timeout):
            month = params["dates"]
            calls.append(month)
            self.assertRegex(month, r"^\d{6}$")
            data = responses[month]

            class Response:
                def raise_for_status(self):
                    if isinstance(data, Exception):
                        raise data

                def json(self):
                    return {"events": data}

            return Response()

        return get, calls

    def test_saturday_sunday_and_following_monday(self):
        kickoff = ["2026-12-19T13:00Z"] * 5 + ["2026-12-20T13:00Z"] * 5 + ["2026-12-21T19:30Z"]
        games = [event(pair, day) for pair, day in zip(self.round_pairs(19), kickoff)]
        get, calls = self.scoreboard({"202612": games})
        rows = fetch_notice_rows(get, date(2026, 12, 17))
        self.assertEqual(Counter(row["jornada"] for row in rows), {19: 11})
        self.assertEqual(rows[-1]["match_date"], "2026-12-21")
        self.assertEqual(calls, ["202612"])

    def test_postponement_fetches_original_round_across_months(self):
        fixtures = self.round_pairs(13)
        original = [event(p, "2026-11-08T15:00Z", "STATUS_FULL_TIME") for p in fixtures[:-1]]
        delayed = event(fixtures[-1], "2026-12-09T19:00Z", "STATUS_FULL_TIME")
        get, calls = self.scoreboard({"202612": [delayed], "202611": original})
        rows = fetch_notice_rows(get, date(2026, 12, 10))
        self.assertEqual(Counter(row["jornada"] for row in rows), {13: 11})
        self.assertEqual(rows[-1]["match_date"], "2026-12-09")
        self.assertEqual(calls, ["202612", "202611"])

    def test_madrid_day_and_ignore_live_score(self):
        game = event(self.round_pairs(24)[0], "2027-01-31T23:30Z", "STATUS_IN_PROGRESS")
        _, row = parse_event(game, self.pairs)
        self.assertEqual(row["match_date"], "2027-02-01")
        self.assertIsNone(row["home_goals"])

    def test_missing_final_score_is_not_zero(self):
        game = event(self.round_pairs(24)[0], "2027-01-30T15:00Z", "STATUS_FULL_TIME")
        del game["competitions"][0]["competitors"][0]["score"]
        with self.assertRaises(KeyError):
            parse_event(game, self.pairs)

    def test_provider_failure_propagates(self):
        get, _ = self.scoreboard({"202612": TimeoutError()})
        with self.assertRaises(TimeoutError):
            fetch_notice_rows(get, date(2026, 12, 17))


if __name__ == "__main__":
    unittest.main()
