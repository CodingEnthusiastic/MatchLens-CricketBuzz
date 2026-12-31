import logging

from app.ai.graph import build_workflow, summarise
from app.models import ChatResponse, ComputedFact, EvidenceItem
from app.services.cricket import ReplayData, state_at
from app.services.gemini import GeminiService
from app.services.intent import IntentClassifier, classify
from app.services.rag import CricketRetriever

logger = logging.getLogger(__name__)


def answer(
    data: ReplayData,
    question: str,
    ball_index: int,
    gemini: GeminiService,
    retriever: CricketRetriever,
    classifier: IntentClassifier,
) -> ChatResponse:
    try:
        graph = build_workflow(data, gemini, retriever, classifier)
        state = graph.invoke({
            "match_id": data.match_id,
            "ball_index": ball_index,
            "question": question,
            "conversation_id": None,
        })
    except Exception:
        logger.exception("The assistant workflow failed for match %s", data.match_id)
        current = state_at(data, ball_index)
        summary = summarise(current.model_dump())
        state = {
            "intent": classify(question).value,
            "computed_statistics": [
                ComputedFact(label="Score", value=f"{current.score}/{current.wickets}"),
                ComputedFact(label="Overs", value=current.overs),
                ComputedFact(label="Current run rate", value=f"{current.current_run_rate:.2f}"),
            ],
            "evidence": [EvidenceItem(kind="statistic", title="Verified replay state", detail=summary, ball_index=current.ball_index)],
            "confidence": "medium",
            "warnings": ["The full assistant is unavailable, so this is the match situation only."],
            "final_answer": summary,
        }
    return ChatResponse(
        answer=state["final_answer"],
        intent=state["intent"],
        computed_facts=state.get("computed_statistics", []),
        evidence=state.get("evidence", []),
        citations=state.get("citations", []),
        confidence=state.get("confidence", "high"),
        warnings=state.get("warnings", []),
        source="backend",
        last_processed_ball_index=ball_index,
        match_id=data.match_id,
    )
