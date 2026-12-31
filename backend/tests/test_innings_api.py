import pytest

MATCH = "/api/matches/1082591"


@pytest.mark.parametrize("innings,team,target", [(1, "Sunrisers Hyderabad", None), (2, "Royal Challengers Bangalore", 208), (None, "Royal Challengers Bangalore", 208)])
def test_every_route_serves_the_chosen_innings(client, innings, team, target):
    query = {"ball_index": 60, **({"innings": innings} if innings else {})}
    state = client.get(f"{MATCH}/state", params=query).json()
    assert (state["batting_team"], state["target"]) == (team, target)
    timeline = client.get(f"{MATCH}/timeline", params=query).json()
    assert (timeline[0]["over"], timeline[-1]["cumulative_runs"]) == (1, state["score"])
    assert (timeline[0]["target_pace"] is None) == (target is None)
    insights = client.get(f"{MATCH}/insights", params=query).json()
    assert any("need" in line for line in insights) == (target is not None)
    assert client.get(f"{MATCH}/stories", params=query).json()
    body = {"match_id": "1082591", "ball_index": 60, "innings": innings}
    recap = client.post(f"{MATCH}/catch-up", json=body).json()
    assert recap["summary"].startswith(team)
    chat = client.post("/api/chat", json={**body, "question": "What is the score?"}).json()
    assert team in chat["evidence"][0]["detail"]


def test_match_lists_its_innings(client):
    assert client.get(MATCH).json()["available_innings"] == [1, 2]


def test_catch_up_covers_whole_overs(client):
    """Extras must not shorten the window: three overs means three overs."""
    end = client.get(f"{MATCH}/state", params={"ball_index": 999}).json()["ball_index"]
    recap = client.post(f"{MATCH}/catch-up", json={"match_id": "1082591", "ball_index": end, "overs": 3}).json()
    timeline = client.get(f"{MATCH}/timeline", params={"ball_index": end}).json()[-3:]
    assert recap["statistics"][0]["value"] == str(sum(over["runs"] for over in timeline))
    assert recap["key_players"] and len(recap["evidence"]) == 3


def test_catch_up_before_the_first_ball(client):
    assert client.post(f"{MATCH}/catch-up", json={"match_id": "1082591", "ball_index": 0}).json()["from_over"] == "-"


def test_ask_uses_the_match_in_the_address(client):
    body = {"match_id": "something-else", "question": "Score?", "ball_index": 5}
    assert client.post(f"{MATCH}/ask", json=body).json()["match_id"] == "1082591"


def test_missing_match_and_innings(client):
    assert client.get("/api/matches/nope/state", params={"ball_index": 0}).json()["detail"] == "Match nope was not found"
    response = client.get("/api/matches/demo-t20-northern-coastal/state", params={"ball_index": 0, "innings": 1})
    assert (response.status_code, response.json()["detail"]) == (404, "Innings 1 of match demo-t20-northern-coastal was not found")
    assert client.get(f"{MATCH}/state", params={"ball_index": 0, "innings": 3}).status_code == 422


def test_server_errors_do_not_leak(client, monkeypatch):
    def broken(*args):
        raise RuntimeError("secret detail")
    monkeypatch.setattr("app.api.state_at", broken)
    response = client.get(f"{MATCH}/state", params={"ball_index": 0})
    assert (response.status_code, response.json()) == (500, {"detail": "Internal server error"})


def test_bad_content_length_is_rejected(client):
    assert client.post("/api/chat", content=b"{}", headers={"content-length": "x"}).status_code == 400
