"""The bundled matches, the demo and the loader."""
import json
import logging

import pytest
from conftest import delivery, match

from app.config import Settings
from app.services.cricket import batting_card, bowling_card, state_at
from app.services.match_data import MatchRepository
from app.services.sample_data import demo_matches
from app.services.stories import build_match_stories

DATA = Settings(_env_file=None).resolved_data_dir
FILES = sorted(DATA.glob("*.json"))


@pytest.fixture(scope="module")
def repository():
    return MatchRepository(DATA)


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.stem)
def test_both_innings_add_up_and_agree_with_the_recorded_result(repository, path):
    info = json.loads(path.read_text(encoding="utf-8"))["info"]
    first, second = repository.get(path.stem, 1), repository.get(path.stem, 2)
    for data in (first, second):
        events = data.deliveries
        total = state_at(data, len(events)).score
        assert sum(b.runs for b in batting_card(events)) + sum(e.extras for e in events) == total
        assert sum(b.runs for b in bowling_card(events)) + sum(e.byes + e.legbyes for e in events) == total
        assert all(story.ball_index <= len(events) for story in build_match_stories(data))
    end = state_at(second, len(second.deliveries))
    unit, margin = next(iter(info["outcome"]["by"].items()))
    chasers_won = end.score >= second.target
    assert info["outcome"]["winner"] == (second.batting_team if chasers_won else first.batting_team)
    assert margin == (10 - end.wickets if unit == "wickets" else second.target - 1 - end.score)
    assert repository.metadata(path.stem).teams[0].name == first.batting_team


def test_the_latest_innings_is_the_default(repository):
    assert repository.get(FILES[0].stem) is repository.get(FILES[0].stem, 2)


def test_unreadable_files_are_reported(tmp_path, caplog):
    (tmp_path / "bad.json").write_text("{", encoding="utf-8")
    (tmp_path / "empty.json").write_text('{"info": {"teams": ["A", "B"]}, "innings": []}', encoding="utf-8")
    (tmp_path / "good.json").write_text(json.dumps(match([[delivery(bat=1)]])), encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        repository = MatchRepository(tmp_path)
    assert len(repository.all()) == 2  # the demo and the good file
    assert "bad.json" in caplog.text and "empty.json" in caplog.text


def test_a_match_with_one_innings_loads(tmp_path):
    (tmp_path / "one.json").write_text(json.dumps(match([[delivery(bat=1)]], outcome={"result": "no result"})), encoding="utf-8")
    repository = MatchRepository(tmp_path)
    assert (repository.metadata("one").available_innings, repository.metadata("one").current_innings) == ([1], 1)
    assert state_at(repository.get("one"), 1).result == "No result"


def test_demo_innings_is_consistent():
    events = demo_matches()[0].deliveries
    out = set()
    for event in events:
        assert event.striker != event.non_striker and not {event.striker, event.non_striker} & out
        if event.wicket:
            assert event.wicket.batter == event.striker
            out.add(event.striker)


def test_relative_data_dir_is_respected():
    assert Settings(_env_file=None, data_dir="app/data/knowledge").resolved_data_dir.name == "knowledge"
    assert DATA.is_dir()
