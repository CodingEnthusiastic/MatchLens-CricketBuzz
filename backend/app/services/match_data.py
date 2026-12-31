import json
import logging
from pathlib import Path

from app.models import BallEvent, Match, TeamInfo, Wicket
from app.services.cricket import BOWLER_WICKETS, ReplayData, overs_label
from app.services.sample_data import demo_matches

logger = logging.getLogger(__name__)

# Leaving the field through injury or illness is not a wicket.
NOT_OUT = {"retired hurt", "retired not out"}


class MatchRepository:
    def __init__(self, data_dir: Path):
        self._data: dict[str, dict[int, ReplayData]] = {
            match.match_id: {match.innings: match} for match in demo_matches()
        }
        self._metadata = {
            "demo-t20-northern-coastal": Match(
                match_id="demo-t20-northern-coastal", tournament="MatchLens Demo T20 Cup",
                match_number="Match 14 of 24", teams=(TeamInfo(name="Northern Strikers", code="NS"), TeamInfo(name="Coastal Kings", code="CK")),
                venue="Harbour Oval, Demo City", match_date="2026-10-18",
            )
        }
        self._load_cricsheet(data_dir)

    def _load_cricsheet(self, data_dir: Path) -> None:
        if not data_dir.exists():
            logger.warning("Match folder %s does not exist; only the demo match is available", data_dir)
            return
        for path in sorted(data_dir.glob("*.json")):
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
                innings = parse_match(payload, path.stem)
                metadata = metadata_from_cricsheet(payload, innings)
            except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError) as exc:
                logger.warning("Skipped match file %s: %s: %s", path.name, type(exc).__name__, exc)
                continue
            self._data[path.stem] = innings
            self._metadata[path.stem] = metadata

    def all(self) -> list[Match]:
        return list(self._metadata.values())

    def get(self, match_id: str, innings: int | None = None) -> ReplayData:
        """One innings of a match. Without a number, the latest one played."""
        available = self._data[match_id]
        return available[innings if innings is not None else max(available)]

    def metadata(self, match_id: str) -> Match:
        return self._metadata[match_id]


def _describe(bowler: str, striker: str, bat: int, extras: dict, wicket: Wicket | None, retired: str | None, boundary: bool) -> str:
    parts = []
    if wicket:
        credit = f" b {bowler}" if wicket.kind in BOWLER_WICKETS else ""
        parts.append(f"OUT! {wicket.batter}, {wicket.kind}{credit}")
    if bat and boundary:
        parts.append("FOUR" if bat == 4 else "SIX")
    elif bat:
        parts.append(f"{bat} run{'' if bat == 1 else 's'}")
    for key, name in (("wides", "wide"), ("noballs", "no-ball"), ("byes", "bye"), ("legbyes", "leg bye"), ("penalty", "penalty run")):
        count = extras.get(key, 0)
        if count:
            parts.append(name if count == 1 else f"{count} {name}s")
    if retired:
        parts.append(f"{retired} retires")
    return f"{bowler} to {striker}: {', '.join(parts) or 'no run'}."


def _outcome(bat: int, extras: dict, wicket: Wicket | None, boundary: bool) -> str:
    if wicket:
        return "wicket"
    for key, name in (("wides", "wide"), ("noballs", "no_ball"), ("byes", "bye"), ("legbyes", "leg_bye")):
        if extras.get(key):
            return name
    if boundary:
        return "four" if bat == 4 else "six"
    return "run" if bat else "dot"


def _deliveries(innings: dict) -> list[BallEvent]:
    events: list[BallEvent] = []
    for over_data in innings["overs"]:
        over = int(over_data["over"]) + 1  # Cricsheet counts overs from 0
        legal_in_over = 0
        for delivery in over_data["deliveries"]:
            runs = delivery["runs"]
            extras = delivery.get("extras", {})
            bat = runs["batter"]
            leaving = delivery.get("wickets", [])
            dismissed = next((item for item in leaving if item["kind"] not in NOT_OUT), None)
            wicket = Wicket(batter=dismissed["player_out"], kind=dismissed["kind"]) if dismissed else None
            retired = next((item["player_out"] for item in leaving if item["kind"] in NOT_OUT), None)
            non_boundary = bool(runs.get("non_boundary", False))
            boundary = bat in (4, 6) and not non_boundary
            is_legal = not (extras.get("wides") or extras.get("noballs"))
            # A wide or no-ball shares its number with the ball bowled again.
            ball = legal_in_over + 1
            legal_in_over += is_legal
            events.append(BallEvent(
                index=len(events) + 1, over=over, ball_in_over=ball, over_label=f"{over}.{ball}",
                bowler=delivery["bowler"], striker=delivery["batter"], non_striker=delivery["non_striker"],
                runs_off_bat=bat, extras=runs["extras"], total_runs=runs["total"], is_legal=is_legal,
                outcome=_outcome(bat, extras, wicket, boundary), wicket=wicket, retired=retired,
                commentary=_describe(delivery["bowler"], delivery["batter"], bat, extras, wicket, retired, boundary),
                non_boundary=non_boundary,
                **{key: extras.get(key, 0) for key in ("wides", "noballs", "byes", "legbyes")},
            ))
    return events


def _result(outcome: dict) -> str:
    winner = outcome.get("winner")
    margin = outcome.get("by", {})
    method = f" ({outcome['method']})" if outcome.get("method") else ""
    if winner:
        for unit in ("runs", "wickets"):
            if unit in margin:
                count = margin[unit]
                return f"{winner} won by {count} {unit[:-1] if count == 1 else unit}{method}"
        return f"{winner} won{method}"
    if outcome.get("result") == "tie":
        decider = outcome.get("eliminator") or outcome.get("bowl_out")
        return f"Match tied, {decider} won the tie-breaker" if decider else f"Match tied{method}"
    return "No result" if outcome.get("result") == "no result" else "Match completed"


def _balls(overs: float | int | str) -> int:
    """Balls in an overs figure, where 12.3 means 12 overs and 3 balls."""
    whole, _, part = str(overs).partition(".")
    return int(whole) * 6 + int(part or 0)


def parse_match(payload: dict, match_id: str = "cricsheet-match") -> dict[int, ReplayData]:
    """Both innings of a Cricsheet T20 match, keyed 1 and 2. Super overs are left out."""
    info = payload["info"]
    teams = info["teams"]
    if int(info.get("balls_per_over", 6)) != 6:
        raise ValueError("only matches with six-ball overs are supported")
    played = [item for item in payload["innings"] if not item.get("super_over")][:2]
    if not played:
        raise ValueError("the file has no innings")
    result = _result(info.get("outcome", {}))
    parsed: dict[int, ReplayData] = {}
    first_total = None
    for number, innings in enumerate(played, 1):
        deliveries = _deliveries(innings)
        penalty = innings.get("penalty_runs", {})
        before, after = penalty.get("pre", 0), penalty.get("post", 0)
        total = before + after + sum(event.total_runs for event in deliveries)
        revised = innings.get("target", {})
        balls = _balls(revised.get("overs") or info.get("overs", 20))
        target = int(revised.get("runs") or first_total + 1) if number == 2 else None
        order = dict.fromkeys(name for event in deliveries for name in (event.striker, event.non_striker))
        parsed[number] = ReplayData(
            match_id=match_id, innings=number, batting_team=innings["team"],
            bowling_team=next(team for team in teams if team != innings["team"]),
            target=target, deliveries=deliveries, batting_order=list(order),
            result=result if number == len(played) else "Innings complete",
            balls_per_innings=balls, penalty_before=before, penalty_after=after,
            first_innings_score=_scoreline(parsed[1]) if number == 2 else None,
        )
        first_total = total
    return parsed


def _scoreline(data: ReplayData) -> str:
    runs = data.penalty_before + data.penalty_after + sum(event.total_runs for event in data.deliveries)
    wickets = sum(1 for event in data.deliveries if event.wicket)
    legal = sum(event.is_legal for event in data.deliveries)
    return f"{data.batting_team} {runs}/{wickets} in {overs_label(legal)} overs"


def metadata_from_cricsheet(payload: dict, innings: dict[int, ReplayData]) -> Match:
    info = payload["info"]
    # The interface shows the side batting first on the left.
    teams = (innings[1].batting_team, innings[1].bowling_team)
    return Match(
        match_id=innings[1].match_id, tournament=str(info.get("event", {}).get("name", "Cricket match")),
        match_number=str(info.get("event", {}).get("match_number", "")),
        teams=tuple(TeamInfo(name=team, code=team[:3].upper()) for team in teams),
        venue=str(info.get("venue", "Unknown venue")), match_date=str(info.get("dates", [""])[0]),
        current_innings=max(innings), available_innings=sorted(innings),
        total_balls_per_innings=innings[1].balls_per_innings, is_demo=False,
    )
