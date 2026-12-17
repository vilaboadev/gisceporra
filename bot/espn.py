"""Calendari regular d'Hypermotion: RFEF identifica la jornada, ESPN informa de dates i marcadors."""
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
import json

MADRID = ZoneInfo("Europe/Madrid")
SCOREBOARD = "https://site.api.espn.com/apis/site/v2/sports/soccer/esp.2/scoreboard"
DATA = Path(__file__).resolve().parents[1] / "src" / "data"


def months(start: date, end: date):
    # ESPN uses UTC; a local Madrid day can start the previous UTC day.
    cursor = (start - timedelta(days=1)).replace(day=1)
    while cursor <= end:
        yield cursor.strftime("%Y%m")
        cursor = (cursor + timedelta(days=32)).replace(day=1)


def load_fixtures():
    rounds = json.loads((DATA / "hyper-fixtures.json").read_text())["rounds"]
    schedule = json.loads((DATA / "schedule.json").read_text())
    refs = {r["jornada"]: date.fromisoformat(r["dateRef"]) for r in schedule}
    pairs = {pair: int(r) for r, fixtures in rounds.items() for pair in fixtures}
    if set(refs) != {int(r) for r in rounds} or len(pairs) != 462 or any(
        len(fixtures) != 11 or len(set("-".join(fixtures).split("-"))) != 22
        for fixtures in rounds.values()
    ):
        raise ValueError("Calendari RFEF incomplet o duplicat")
    return pairs, refs


def parse_event(event, pairs):
    competitors = {
        row["homeAway"]: row for row in event["competitions"][0]["competitors"]
    }
    home, away = competitors["home"], competitors["away"]
    pair = str(home["team"]["id"]) + "-" + str(away["team"]["id"])
    if pair not in pairs:
        return None  # e.g. promotion playoffs, not regular-season fixtures

    kickoff = datetime.fromisoformat(event["date"].replace("Z", "+00:00"))
    if kickoff.tzinfo is None or not event["id"]:
        raise ValueError("Partit ESPN sense identificador o zona horària")
    status = event["status"]["type"]
    final = status.get("completed") is True and status.get("name") == "STATUS_FULL_TIME"
    # Direct indexing for finals: a missing score is not a 0.
    scores = (int(home["score"]), int(away["score"])) if final else (None, None)
    if final and min(scores) < 0:
        raise ValueError("Marcador ESPN no vàlid")
    row = {
        "match_key": str(event["id"]),
        "home_team": home["team"].get("name") or home["team"]["displayName"],
        "away_team": away["team"].get("name") or away["team"]["displayName"],
        "home_goals": scores[0],
        "away_goals": scores[1],
        "match_date": kickoff.astimezone(MADRID).date().isoformat(),
        "jornada": pairs[pair],
    }
    return pair, row


def fetch_notice_rows(get, today):
    pairs, refs = load_fixtures()
    monday = today - timedelta(days=today.weekday())
    start = min(monday, today - timedelta(days=3))
    end = max(monday + timedelta(days=7), today + timedelta(days=3))
    loaded = set()
    rows_by_pair = {}
    seen_ids = {}

    def fetch(month):
        if month in loaded:
            return
        response = get(SCOREBOARD, params={"dates": month, "limit": 200}, timeout=15)
        response.raise_for_status()
        events = response.json()["events"]
        if not isinstance(events, list) or len(events) >= 200:
            raise ValueError("Resposta mensual d’ESPN incompleta")
        for event in events:
            parsed = parse_event(event, pairs)
            if parsed is None:
                continue
            pair, row = parsed
            existing = rows_by_pair.get(pair)
            event_id = row["match_key"]
            if (existing and existing != row) or seen_ids.get(event_id, pair) != pair:
                raise ValueError("ESPN retorna dades incompatibles per al mateix partit")
            rows_by_pair[pair] = row
            seen_ids[event_id] = pair
        loaded.add(month)

    for month in months(start, end):
        fetch(month)
    active_rounds = {
        row["jornada"] for row in rows_by_pair.values()
        if start.isoformat() <= row["match_date"] <= end.isoformat()
    }

    # An isolated rescheduled fixture can belong to a much older matchday.
    # Recover its original weekend, but never invent the missing fixtures.
    for number in sorted(active_rounds):
        if sum(row["jornada"] == number for row in rows_by_pair.values()) < 11:
            ref = refs[number]
            for month in months(ref - timedelta(days=6), ref + timedelta(days=1)):
                fetch(month)

    return sorted(
        (row for row in rows_by_pair.values() if row["jornada"] in active_rounds),
        key=lambda row: (row["match_date"], row["match_key"]),
    )
