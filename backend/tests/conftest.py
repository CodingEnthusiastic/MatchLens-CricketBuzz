import pytest


def delivery(batter="A1", partner="A2", bowler="B1", bat=0, out=None, kind="bowled", non_boundary=False, **extras):
    item = {
        "batter": batter, "non_striker": partner, "bowler": bowler,
        "runs": {"batter": bat, "extras": sum(extras.values()), "total": bat + sum(extras.values())},
    }
    if non_boundary:
        item["runs"]["non_boundary"] = True
    if extras:
        item["extras"] = extras
    if out:
        item["wickets"] = [{"player_out": out, "kind": kind}]
    return item


def chase_ball(**kwargs):
    return delivery(**{"batter": "B1", "partner": "B2", "bowler": "A1", **kwargs})


def match(first, second=None, outcome=None, target=None, overs=20, extra_innings=(), penalty=None):
    """A Cricsheet-shaped match. Each innings is a list of overs, each a list of deliveries."""
    def innings(team, played):
        return {"team": team, "overs": [{"over": n, "deliveries": balls} for n, balls in enumerate(played)]}
    played = [innings("Reds", first)]
    if penalty:
        played[0]["penalty_runs"] = penalty
    if second is not None:
        played.append(innings("Blues", second))
        if target:
            played[1]["target"] = target
    return {
        "info": {"teams": ["Blues", "Reds"], "overs": overs, "balls_per_over": 6, "dates": ["2030-01-01"], "outcome": outcome or {}},
        "innings": [*played, *extra_innings],
    }


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    from app import main
    main._requests.clear()
    return TestClient(main.app, raise_server_exceptions=False)
