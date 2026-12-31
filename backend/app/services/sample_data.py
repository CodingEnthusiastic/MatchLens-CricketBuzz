from app.models import BallEvent, Wicket
from app.services.cricket import ReplayData

BATTING_ORDER = ["Rohan Kapoor", "Sameer Iyer", "Liam Carter", "Jordan Reyes", "Kabir Shah", "Vikram Rao", "Ethan D’Souza", "Noah Brooks"]
BOWLERS = ["Arjun Mehta", "Daniel Okafor", "Hassan Rahim", "Lewis Porter", "Sanjay Nair"]
TOKENS = "0 4 1 0 wd 2 1 1 1 0 6 0 2 0 1 W 4 1 0 2 0 4 nb 6 1 1 1 4 0 0 1 W 4 4 6 1 0 2 0 1 0 0 1 W 4 0 2 6 W 1 1 0 1 2 1 0 0 0 wd 0 W 1 1 4 0 1 6 1 0"


def _events() -> list[BallEvent]:
    """An invented chase. Batters change ends on odd runs and at the end of an over."""
    outcomes = {"wd": "wide", "nb": "no_ball", "W": "wicket", "0": "dot", "4": "four", "6": "six"}
    striker, partner, *waiting = BATTING_ORDER
    events: list[BallEvent] = []
    legal = 0
    for token in TOKENS.split():
        over, ball = legal // 6 + 1, legal % 6 + 1
        is_legal = token not in {"wd", "nb"}
        runs = int(token) if token.isdigit() else 0
        bowler = BOWLERS[(over - 1) % len(BOWLERS)]
        wicket = Wicket(batter=striker, kind="bowled") if token == "W" else None
        said = {"wd": "wide", "nb": "no-ball", "W": f"OUT! {striker}, bowled", "0": "no run", "1": "1 run", "4": "FOUR", "6": "SIX"}
        events.append(BallEvent(
            index=len(events) + 1, over=over, ball_in_over=ball, over_label=f"{over}.{ball}",
            bowler=bowler, striker=striker, non_striker=partner, runs_off_bat=runs,
            extras=int(not is_legal), total_runs=runs + int(not is_legal), is_legal=is_legal,
            wides=int(token == "wd"), noballs=int(token == "nb"), outcome=outcomes.get(token, "run"),
            wicket=wicket, commentary=f"{bowler} to {striker}: {said.get(token, f'{runs} runs')}.",
        ))
        if wicket:
            striker = waiting.pop(0)
        legal += is_legal
        if (runs % 2 == 1) != (is_legal and legal % 6 == 0):
            striker, partner = partner, striker
    return events


def demo_matches() -> list[ReplayData]:
    return [ReplayData(
        match_id="demo-t20-northern-coastal", batting_team="Coastal Kings",
        bowling_team="Northern Strikers", target=183, deliveries=_events(),
        batting_order=BATTING_ORDER, result="Demo replay ends here",
    )]
