from collections import defaultdict
from dataclasses import dataclass

from app.models import BallEvent, BatterLine, BowlerLine, MatchState, Partnership, TimelineEntry

BALLS_PER_OVER = 6

# Dismissals credited to the bowler. Run-outs, retirements, obstruction and the
# like count as team wickets only.
BOWLER_WICKETS = {"bowled", "caught", "caught and bowled", "lbw", "stumped", "hit wicket"}


def overs_label(legal_balls: int) -> str:
    return f"{legal_balls // BALLS_PER_OVER}.{legal_balls % BALLS_PER_OVER}"


def run_rate(runs: int, legal_balls: int) -> float:
    return round(runs * BALLS_PER_OVER / legal_balls, 2) if legal_balls else 0.0


def is_boundary(event: BallEvent) -> bool:
    return event.runs_off_bat in (4, 6) and not event.non_boundary


def is_ball_faced(event: BallEvent) -> bool:
    """A no-ball is faced by the batter. A wide is not."""
    return not event.wides


def is_dot(event: BallEvent) -> bool:
    return event.is_legal and event.total_runs == 0


def runs_conceded(event: BallEvent) -> int:
    """Runs charged to the bowler: not byes, leg-byes or penalty runs."""
    return event.runs_off_bat + event.wides + event.noballs


def is_bowler_wicket(event: BallEvent) -> bool:
    return event.wicket is not None and event.wicket.kind in BOWLER_WICKETS


@dataclass(frozen=True)
class ReplayData:
    match_id: str
    batting_team: str
    bowling_team: str
    target: int | None
    deliveries: list[BallEvent]
    batting_order: list[str]
    result: str
    balls_per_innings: int = 120
    innings: int = 2
    # Penalty runs awarded outside any delivery, before and after the innings.
    penalty_before: int = 0
    penalty_after: int = 0
    # The other side's completed total, known only during a chase.
    first_innings_score: str | None = None


def clamp_index(data: ReplayData, ball_index: int) -> int:
    return max(0, min(ball_index, len(data.deliveries)))


def score_after(data: ReplayData, index: int) -> int:
    score = data.penalty_before + sum(event.total_runs for event in data.deliveries[:index])
    return score + (data.penalty_after if index == len(data.deliveries) else 0)


def last_overs(events: list[BallEvent], count: int) -> list[BallEvent]:
    """Every delivery in the last `count` overs, wides and no-balls included."""
    recent = sorted({event.over for event in events})[-count:]
    return [event for event in events if event.over in recent]


def batter_line(events: list[BallEvent], name: str, on_strike: bool = False) -> BatterLine:
    faced = [event for event in events if event.striker == name]
    runs = sum(event.runs_off_bat for event in faced)
    balls = sum(is_ball_faced(event) for event in faced)
    return BatterLine(
        name=name, runs=runs, balls=balls,
        fours=sum(is_boundary(event) and event.runs_off_bat == 4 for event in faced),
        sixes=sum(is_boundary(event) and event.runs_off_bat == 6 for event in faced),
        strike_rate=round(runs * 100 / balls, 2) if balls else 0.0,
        is_out=any(event.wicket and event.wicket.batter == name for event in events),
        is_on_strike=on_strike,
    )


def bowler_line(events: list[BallEvent], name: str) -> BowlerLine:
    bowled = [event for event in events if event.bowler == name]
    legal = sum(event.is_legal for event in bowled)
    runs = sum(runs_conceded(event) for event in bowled)
    overs: dict[int, list[BallEvent]] = defaultdict(list)
    for event in bowled:
        overs[event.over].append(event)
    maidens = sum(
        sum(event.is_legal for event in over) == BALLS_PER_OVER and not sum(runs_conceded(event) for event in over)
        for over in overs.values()
    )
    return BowlerLine(
        name=name, overs=overs_label(legal), maidens=maidens, runs=runs,
        wickets=sum(is_bowler_wicket(event) for event in bowled), economy=run_rate(runs, legal),
    )


def batting_card(events: list[BallEvent]) -> list[BatterLine]:
    names = dict.fromkeys(name for event in events for name in (event.striker, event.non_striker))
    return [batter_line(events, name) for name in names]


def bowling_card(events: list[BallEvent]) -> list[BowlerLine]:
    return [bowler_line(events, name) for name in dict.fromkeys(event.bowler for event in events)]


def _current_pair(data: ReplayData, index: int) -> tuple[str, str]:
    """The batters at the crease, striker first."""
    if index < len(data.deliveries):
        # The next ball says who is in and who is on strike, after any wicket,
        # retirement, odd run or change of ends.
        upcoming = data.deliveries[index]
        return upcoming.striker, upcoming.non_striker
    if not data.deliveries:
        order = [*data.batting_order, "Unknown", ""]
        return order[0], order[1]
    last = data.deliveries[-1]
    pair = (last.striker, last.non_striker)
    out = {event.wicket.batter for event in data.deliveries if event.wicket}
    seen = {name for event in data.deliveries for name in (event.striker, event.non_striker)}
    waiting = [name for name in data.batting_order if name not in seen]
    # With nobody left to come in, the last batter out stays in the pair.
    return tuple(waiting.pop(0) if name in out and waiting else name for name in pair)


def _partnership(events: list[BallEvent], pair: tuple[str, str]) -> Partnership:
    start = max((position + 1 for position, event in enumerate(events) if event.wicket or event.retired), default=0)
    stand = events[start:]
    return Partnership(
        runs=sum(event.total_runs for event in stand),
        balls=sum(is_ball_faced(event) for event in stand),
        batters=pair,
    )


def state_at(data: ReplayData, ball_index: int) -> MatchState:
    index = clamp_index(data, ball_index)
    events = data.deliveries[:index]
    score = score_after(data, index)
    wickets = sum(1 for event in events if event.wicket)
    legal = sum(1 for event in events if event.is_legal)
    chasing = data.target is not None
    remaining_runs = max(data.target - score, 0) if chasing else None
    remaining_balls = max(data.balls_per_innings - legal, 0)
    is_finished = (
        (index == len(data.deliveries) and len(data.deliveries) > 0)
        or wickets >= 10
        or (chasing and score >= data.target)
        or remaining_balls == 0
    )
    required = None if is_finished or not chasing else run_rate(remaining_runs, remaining_balls)
    pair = _current_pair(data, index)
    current = events[-1] if events else None
    bowler = current.bowler if current else (data.deliveries[0].bowler if data.deliveries else "Unknown")
    return MatchState(
        match_id=data.match_id, ball_index=index, total_deliveries=len(data.deliveries),
        innings=data.innings, balls_per_innings=data.balls_per_innings,
        batting_team=data.batting_team, bowling_team=data.bowling_team,
        score=score, wickets=wickets, overs=overs_label(legal), legal_balls=legal,
        current_run_rate=run_rate(score, legal), required_run_rate=required,
        target=data.target, remaining_runs=remaining_runs, remaining_balls=remaining_balls,
        batting_pair=(batter_line(events, pair[0], True), batter_line(events, pair[1])),
        current_bowler=bowler_line(events, bowler),
        partnership=_partnership(events, pair),
        recent_events=events[-6:], last_ball=current, result=data.result if is_finished else None,
    )


def timeline_at(data: ReplayData, ball_index: int) -> list[TimelineEntry]:
    grouped: dict[int, list[BallEvent]] = defaultdict(list)
    for event in data.deliveries[:clamp_index(data, ball_index)]:
        grouped[event.over].append(event)
    result = []
    runs, wickets, legal = data.penalty_before, 0, 0
    for over, balls in grouped.items():
        over_runs = sum(ball.total_runs for ball in balls)
        over_wickets = sum(1 for ball in balls if ball.wicket)
        runs += over_runs
        wickets += over_wickets
        legal += sum(ball.is_legal for ball in balls)
        pace = None
        if data.target is not None:
            pace = round(min(data.target, data.target * over * BALLS_PER_OVER / data.balls_per_innings), 1)
        result.append(TimelineEntry(
            over=over, balls=balls, runs=over_runs, wickets=over_wickets,
            cumulative_runs=runs, cumulative_wickets=wickets, run_rate=run_rate(runs, legal), target_pace=pace,
        ))
    return result
