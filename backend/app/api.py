from fastapi import APIRouter, HTTPException, Query

from app.config import get_settings
from app.models import (
    BallEvent, CatchUpRequest, CatchUpResponse, CatchUpStatistic, ChatRequest, ChatResponse, EvidenceItem, KeyMoment, Match, MatchState,
    ReplayAdvanceRequest, StoryItem, TimelineEntry,
)
from app.services.cricket import (
    ReplayData, batter_line, clamp_index, is_boundary, is_dot, last_overs, run_rate, state_at, timeline_at,
)
from app.services.gemini import GeminiService
from app.services.intent import IntentClassifier
from app.services.match_data import MatchRepository
from app.services.rag import CricketRetriever
from app.services.stories import build_match_stories
from app.services.workflow import answer

settings = get_settings()
repository = MatchRepository(settings.resolved_data_dir)
gemini = GeminiService(settings)
retriever = CricketRetriever(settings)
classifier = IntentClassifier(settings)
router = APIRouter(prefix="/api")

InningsQuery = Query(default=None, ge=1, le=2, description="Innings to use. Leave out for the latest one played.")


def get_data(match_id: str, innings: int | None = None) -> ReplayData:
    try:
        return repository.get(match_id, innings)
    except KeyError as exc:
        missing = f"Innings {innings} of match {match_id}" if exc.args == (innings,) else f"Match {match_id}"
        raise HTTPException(status_code=404, detail=f"{missing} was not found") from exc


def _plural(count: int, one: str, many: str | None = None) -> str:
    return f"{count} {one if count == 1 else many or one + 's'}"


@router.get("/health")
def health() -> dict[str, str | None]:
    return {
        "status": "ok",
        "mode": "historical_replay",
        "gemini": gemini.status,
        "gemini_model": gemini.model,
        "gemini_error": gemini.error_kind,
        "gemini_error_summary": gemini.error_summary,
        "qdrant": retriever.status,
        "intent_classifier": classifier.source,
    }


@router.get("/matches")
def matches() -> list[Match]:
    return repository.all()


@router.get("/matches/{match_id}")
def match(match_id: str) -> Match:
    try:
        return repository.metadata(match_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Match was not found") from exc


@router.get("/matches/{match_id}/state")
def state(match_id: str, ball_index: int = Query(ge=0), innings: int | None = InningsQuery) -> MatchState:
    return state_at(get_data(match_id, innings), ball_index)


@router.get("/matches/{match_id}/timeline")
def timeline(match_id: str, ball_index: int = Query(ge=0), innings: int | None = InningsQuery) -> list[TimelineEntry]:
    return timeline_at(get_data(match_id, innings), ball_index)


@router.post("/matches/{match_id}/replay/advance")
def advance(match_id: str, request: ReplayAdvanceRequest, innings: int | None = InningsQuery):
    data = get_data(match_id, innings)
    return {
        "match_id": match_id,
        "ball_index": clamp_index(data, request.from_index + request.steps),
        "total_deliveries": len(data.deliveries),
    }


def _key_moment(event: BallEvent) -> KeyMoment | None:
    if event.wicket:
        return KeyMoment(title=f"Wicket: {event.wicket.batter}", detail=event.commentary, over_label=event.over_label, tone="wicket")
    if is_boundary(event):
        return KeyMoment(title="Boundary", detail=event.commentary, over_label=event.over_label, tone="boundary")
    return None


def _over_evidence(events: list[BallEvent]) -> list[EvidenceItem]:
    items = []
    for over in dict.fromkeys(event.over for event in events):
        balls = [event for event in events if event.over == over]
        wickets = sum(1 for event in balls if event.wicket)
        items.append(EvidenceItem(
            kind="over", title=f"Over {over}",
            detail=f"{balls[0].bowler} bowling: {_plural(sum(b.total_runs for b in balls), 'run')} and {_plural(wickets, 'wicket')}.",
            over_range=f"{balls[0].over_label} to {balls[-1].over_label}", ball_index=balls[-1].index,
        ))
    return items


@router.post("/matches/{match_id}/catch-up")
def catch_up(match_id: str, request: CatchUpRequest) -> CatchUpResponse:
    data = get_data(match_id, request.innings)
    end = clamp_index(data, request.ball_index)
    processed = data.deliveries[:end]
    events = last_overs(processed, request.overs)
    if not events:
        return CatchUpResponse(
            match_id=match_id, from_over="-", to_over="-", headline="Nothing to recap yet",
            summary="Move the replay forward to build a recap of the most recent overs.",
            key_moments=[], important_events=[], statistics=[], key_players=[], evidence=[], last_processed_ball_index=end,
        )
    runs = sum(event.total_runs for event in events)
    wickets = sum(1 for event in events if event.wicket)
    legal = sum(event.is_legal for event in events)
    boundaries = sum(is_boundary(event) for event in events)
    dots = sum(is_dot(event) for event in events)
    overs = len({event.over for event in events})
    moments = [moment for event in events if (moment := _key_moment(event))]
    # Wickets come first when there is not room for everything.
    kept = sorted(range(len(moments)), key=lambda i: (moments[i].tone != "wicket", -i))[:6]
    scored = {name: sum(event.runs_off_bat for event in events if event.striker == name) for name in {event.striker for event in events}}
    top = sorted((name for name in scored if scored[name]), key=lambda name: (-scored[name], name))[:2]
    on_strike = state_at(data, end).batting_pair[0].name
    rate = f"{run_rate(runs, legal):.2f}"
    return CatchUpResponse(
        match_id=match_id, from_over=events[0].over_label, to_over=events[-1].over_label,
        headline=f"{_plural(runs, 'run')} from the last {_plural(overs, 'over')}",
        summary=(
            f"{data.batting_team} scored {_plural(runs, 'run')} from {_plural(legal, 'legal ball')} at {rate} an over. "
            f"They lost {_plural(wickets, 'wicket')} and hit {_plural(boundaries, 'boundary', 'boundaries')}, with {_plural(dots, 'dot ball')}."
        ),
        key_moments=[moments[i] for i in sorted(kept)],
        important_events=[event for event in events if event.wicket or is_boundary(event)],
        statistics=[
            CatchUpStatistic(label="Runs", value=str(runs)),
            CatchUpStatistic(label="Wickets", value=str(wickets)),
            CatchUpStatistic(label="Boundaries", value=str(boundaries)),
            CatchUpStatistic(label="Dot balls", value=str(dots)),
            CatchUpStatistic(label="Scoring rate", value=rate),
        ],
        key_players=[batter_line(processed, name, name == on_strike) for name in top],
        evidence=_over_evidence(events), last_processed_ball_index=end,
    )


@router.post("/chat")
def chat(request: ChatRequest) -> ChatResponse:
    data = get_data(request.match_id, request.innings)
    return answer(data, request.question, clamp_index(data, request.ball_index), gemini, retriever, classifier)


@router.post("/matches/{match_id}/ask")
def ask(match_id: str, request: ChatRequest) -> ChatResponse:
    return chat(request.model_copy(update={"match_id": match_id}))


@router.get("/matches/{match_id}/insights")
def insights(match_id: str, ball_index: int = Query(ge=0), innings: int | None = InningsQuery) -> list[str]:
    data = get_data(match_id, innings)
    current = state_at(data, ball_index)
    events = data.deliveries[:current.ball_index]
    if not events:
        return ["The replay has not started. Move forward to see insights build up."]
    recent = last_overs(events, 3)
    overs = len({event.over for event in recent})
    lines = [
        f"Scoring at {current.current_run_rate:.2f} runs per over.",
        f"The last {_plural(overs, 'over')} brought {_plural(sum(e.total_runs for e in recent), 'run')} "
        f"and {_plural(sum(1 for e in recent if e.wicket), 'wicket')}.",
    ]
    if current.required_run_rate is not None:
        lines.append(
            f"{current.batting_team} need {_plural(current.remaining_runs, 'run')} from {_plural(current.remaining_balls, 'ball')}, "
            f"at {current.required_run_rate:.2f} an over."
        )
    if current.result:
        lines.append(f"{current.result}.")
    return lines


@router.get("/matches/{match_id}/stories")
def stories(match_id: str, innings: int | None = InningsQuery) -> list[StoryItem]:
    return build_match_stories(get_data(match_id, innings))
