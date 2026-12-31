"""Who is credited and charged for each kind of delivery."""
import pytest
from conftest import chase_ball, delivery, match

from app.services.cricket import batter_line, bowler_line, state_at, timeline_at
from app.services.match_data import parse_match


def first(balls, **kwargs):
    return parse_match(match([balls], **kwargs))[1]


def test_a_no_ball_is_faced_but_is_not_legal():
    data = first([delivery(bat=4, noballs=1), delivery(bat=1)])
    batter, bowler = batter_line(data.deliveries, "A1"), bowler_line(data.deliveries, "B1")
    assert (batter.runs, batter.balls, batter.fours) == (5, 2, 1)
    assert (bowler.overs, bowler.runs) == ("0.1", 6)
    assert state_at(data, 2).partnership.balls == 2


def test_a_wide_is_neither_faced_nor_legal_and_is_charged_to_the_bowler():
    data = first([delivery(wides=5), delivery()])
    assert batter_line(data.deliveries, "A1").balls == 1
    assert (bowler_line(data.deliveries, "B1").overs, bowler_line(data.deliveries, "B1").runs) == ("0.1", 5)


@pytest.mark.parametrize("extra", ["byes", "legbyes"])
def test_byes_and_leg_byes_are_not_charged_to_the_bowler(extra):
    data = first([delivery(**{extra: 4})])
    assert bowler_line(data.deliveries, "B1").runs == 0
    assert (batter_line(data.deliveries, "A1").runs, batter_line(data.deliveries, "A1").balls) == (0, 1)
    assert state_at(data, 1).score == 4


@pytest.mark.parametrize("kind,credited", [
    ("bowled", 1), ("caught", 1), ("caught and bowled", 1), ("lbw", 1), ("stumped", 1), ("hit wicket", 1),
    ("run out", 0), ("obstructing the field", 0), ("retired out", 0)])
def test_only_some_dismissals_belong_to_the_bowler(kind, credited):
    data = first([delivery(out="A1", kind=kind)])
    assert bowler_line(data.deliveries, "B1").wickets == credited
    assert state_at(data, 1).wickets == 1


def test_retired_hurt_is_not_a_wicket_but_starts_a_new_stand():
    data = first([delivery(bat=6), delivery(out="A1", kind="retired hurt"), delivery(batter="A3", bat=2)])
    state = state_at(data, 3)
    assert (state.score, state.wickets, state.partnership.runs) == (8, 0, 2)
    assert not batter_line(data.deliveries, "A1").is_out


def test_run_fours_are_not_boundaries():
    event = first([delivery(bat=4, non_boundary=True)]).deliveries[0]
    assert (event.outcome, batter_line([event], "A1").fours, event.commentary) == ("run", 0, "B1 to A1: 4 runs.")


def test_maidens_need_six_legal_balls_and_nothing_charged():
    assert bowler_line(first([delivery()] * 5 + [delivery(legbyes=1)]).deliveries, "B1").maidens == 1
    assert bowler_line(first([delivery()] * 6 + [delivery(wides=1)]).deliveries, "B1").maidens == 0
    assert bowler_line(first([delivery()] * 5).deliveries, "B1").maidens == 0


def test_every_kind_of_ball_gets_its_own_outcome_and_label():
    balls = [delivery(), delivery(wides=1), delivery(noballs=1), delivery(byes=1), delivery(legbyes=1),
             delivery(bat=4), delivery(bat=6), delivery(bat=3), delivery(out="A1")]
    events = first(balls).deliveries
    assert [e.outcome for e in events] == ["dot", "wide", "no_ball", "bye", "leg_bye", "four", "six", "run", "wicket"]
    # A wide or no-ball shares its number with the ball bowled again.
    assert [e.over_label for e in events[:5]] == ["1.1", "1.2", "1.2", "1.2", "1.3"]


def test_the_next_ball_decides_who_is_on_strike():
    data = first([delivery(bat=1), delivery(batter="A2", partner="A1")])
    assert [b.name for b in state_at(data, 1).batting_pair] == ["A2", "A1"]
    assert state_at(data, 1).batting_pair[0].is_on_strike


def test_first_innings_has_no_chase():
    data = parse_match(match([[delivery(bat=6)] * 6], [[chase_ball(bat=1)]]))[1]
    state = state_at(data, 3)
    assert (state.innings, state.batting_team, state.target, state.remaining_runs, state.required_run_rate) == (1, "Reds", None, None, None)
    assert state_at(data, 6).result == "Innings complete"
    assert timeline_at(data, 6)[0].target_pace is None


def test_second_innings_tracks_the_target():
    data = parse_match(match([[delivery(bat=6)] * 6], [[chase_ball(bat=1)] * 6, [chase_ball(bat=6)] * 6], overs=2))[2]
    state = state_at(data, 6)
    assert (state.target, state.remaining_runs, state.remaining_balls, state.required_run_rate) == (37, 31, 6, 31.0)
    assert timeline_at(data, 12)[0].target_pace == 18.5
    assert data.first_innings_score == "Reds 36/0 in 1.0 overs"


def test_revised_target_and_overs_are_used():
    data = parse_match(match([[delivery(bat=6)] * 6], [[chase_ball(bat=1)]], target={"runs": 20, "overs": 10}))[2]
    assert (data.target, data.balls_per_innings) == (20, 60)


def test_penalty_runs_outside_a_delivery_count_towards_the_target():
    innings = parse_match(match([[delivery(bat=1)]], [[chase_ball()]], penalty={"pre": 5}))
    assert (state_at(innings[1], 0).score, innings[2].target) == (5, 7)


@pytest.mark.parametrize("outcome,text", [
    ({"winner": "Reds", "by": {"runs": 1}}, "Reds won by 1 run"),
    ({"winner": "Blues", "by": {"wickets": 1}}, "Blues won by 1 wicket"),
    ({"winner": "Reds", "by": {"runs": 9}, "method": "D/L"}, "Reds won by 9 runs (D/L)"),
    ({"result": "tie"}, "Match tied"),
    ({"result": "tie", "eliminator": "Reds"}, "Match tied, Reds won the tie-breaker"),
    ({"result": "no result"}, "No result")])
def test_results(outcome, text):
    assert parse_match(match([[delivery()]], [[chase_ball()]], outcome=outcome))[2].result == text


def test_super_overs_are_not_treated_as_an_innings():
    extra = [{"team": "Blues", "super_over": True, "overs": [{"over": 0, "deliveries": [chase_ball(bat=6)]}]}]
    assert sorted(parse_match(match([[delivery()]], [[chase_ball()]], extra_innings=extra))) == [1, 2]
