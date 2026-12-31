from typing import TypedDict

from app.models import Citation, ComputedFact, EvidenceItem
from app.services.cricket import ReplayData, batting_card, bowling_card, state_at, timeline_at
from app.services.intent import IntentClassifier
from app.services.gemini import GeminiService
from app.services.rag import CricketRetriever


class MatchLensState(TypedDict, total=False):
    match_id: str
    ball_index: int
    question: str
    conversation_id: str | None
    intent: str
    match_context: dict
    computed_statistics: list[ComputedFact]
    retrieved_documents: list
    evidence: list[EvidenceItem]
    final_answer: str
    citations: list[dict]
    confidence: str | None
    warnings: list[str]


def match_brief(data: ReplayData, ball_index: int) -> str:
    """Everything the model may quote: score, cards, wickets and overs up to this ball."""
    current = state_at(data, ball_index)
    events = data.deliveries[:current.ball_index]
    lines = [summarise(current.model_dump())]
    if data.first_innings_score:
        lines.append(f"First innings: {data.first_innings_score}")
    lines.append(f"At the crease: {' and '.join(current.partnership.batters)}, {current.partnership.runs} off {current.partnership.balls} balls together")
    lines.append("Batting:")
    lines += [f"- {b.name} {b.runs} off {b.balls}, {b.fours} fours, {b.sixes} sixes{', out' if b.is_out else ''}" for b in batting_card(events)]
    lines.append("Bowling (overs-maidens-runs-wickets):")
    lines += [f"- {b.name} {b.overs}-{b.maidens}-{b.runs}-{b.wickets}" for b in bowling_card(events)]
    lines.append("Wickets:")
    lines += [f"- {e.over_label}: {e.commentary}" for e in events if e.wicket] or ["- none"]
    lines.append("Overs (runs, total after):")
    lines += [f"- {o.over}: {o.runs}, {o.cumulative_runs}/{o.cumulative_wickets}" for o in timeline_at(data, ball_index)]
    return "\n".join(lines)


def summarise(context: dict) -> str:
    """The match situation in a sentence or two, in either innings."""
    text = (
        f"{context['batting_team']} are {context['score']}/{context['wickets']} after {context['overs']} overs "
        f"against {context['bowling_team']} (run rate {context['current_run_rate']:.2f})."
    )
    if context.get("result"):
        return f"{text} {context['result']}."
    if context.get("target") is None:
        return f"{text} They are batting first."
    rate = context.get("required_run_rate")
    required = f" (required rate {rate:.2f})" if rate is not None else ""
    return f"{text} Chasing {context['target']}, they need {context['remaining_runs']} from {context['remaining_balls']} balls{required}."


def build_workflow(data: ReplayData, gemini: GeminiService, retriever: CricketRetriever, classifier: IntentClassifier):
    from langgraph.graph import END, START, StateGraph

    graph = StateGraph(MatchLensState)

    def load_match_context(state: MatchLensState) -> MatchLensState:
        current = state_at(data, state["ball_index"])
        ctx = current.model_dump()
        computed = [
            ComputedFact(label="Score", value=f"{current.score}/{current.wickets}"),
            ComputedFact(label="Overs", value=current.overs),
            ComputedFact(label="Current run rate", value=f"{current.current_run_rate:.2f}"),
        ]
        if current.target is not None:
            computed.append(ComputedFact(label="Target", value=str(current.target)))
        if current.required_run_rate is not None:
            computed.append(ComputedFact(label="Required run rate", value=f"{current.required_run_rate:.2f}"))
        if current.remaining_runs is not None and current.result is None:
            computed.append(ComputedFact(label="Equation", value=f"{current.remaining_runs} runs from {current.remaining_balls} balls"))
        if current.partnership:
            computed.append(ComputedFact(label="Partnership", value=f"{current.partnership.runs} off {current.partnership.balls}b"))
        return {
            "match_context": ctx,
            "computed_statistics": computed,
        }

    def classify_intent(state: MatchLensState) -> MatchLensState:
        return {"intent": classifier.predict(state["question"]).value}

    def retrieve_statistics(state: MatchLensState) -> MatchLensState:
        context = state["match_context"]
        evidence_items = [
            EvidenceItem(
                kind="statistic",
                title="Verified replay state",
                detail=f"{context.get('batting_team', 'Batting team')} {context['score']}/{context['wickets']} after {context['overs']} ov (CRR {context['current_run_rate']:.2f})",
                ball_index=state["ball_index"],
            )
        ]
        if context.get("target"):
            req_rate = context.get("required_run_rate")
            req_str = f"{req_rate:.2f}" if req_rate is not None else "N/A"
            evidence_items.append(
                EvidenceItem(
                    kind="statistic",
                    title="Target & run chase equation",
                    detail=f"Target {context['target']}, needing {context.get('remaining_runs')} from {context.get('remaining_balls')} balls. Required rate: {req_str} RPO",
                    ball_index=state["ball_index"],
                )
            )
        if context.get("partnership"):
            p = context["partnership"]
            evidence_items.append(
                EvidenceItem(
                    kind="statistic",
                    title=f"Active partnership ({p['batters'][0]} & {p['batters'][1]})",
                    detail=f"{p['runs']} runs off {p['balls']} balls",
                    ball_index=state["ball_index"],
                )
            )
        if context.get("last_ball"):
            lb = context["last_ball"]
            evidence_items.append(
                EvidenceItem(
                    kind="ball",
                    title=f"Delivery {lb.get('over_label', '')} ({lb.get('bowler', '')} to {lb.get('striker', '')})",
                    detail=lb.get("commentary", "Ball completed"),
                    ball_index=state["ball_index"],
                )
            )
        return {"evidence": evidence_items}

    def retrieve_knowledge(state: MatchLensState) -> MatchLensState:
        docs = retriever.retrieve(state["question"], limit=3)
        return {"retrieved_documents": docs}

    def generate_explanation(state: MatchLensState) -> MatchLensState:
        documents = state.get("retrieved_documents", [])
        context = state["match_context"]
        question = state["question"]

        citations = [
            Citation(title=doc.title, source=doc.source_url or "Qdrant knowledge base", excerpt=doc.content, url=doc.source_url if (doc.source_url or "").startswith("http") else None)
            for doc in documents
        ]

        # Add rule evidence items to evidence list for the UI
        existing_evidence = list(state.get("evidence", []))
        for doc in documents:
            existing_evidence.append(
                EvidenceItem(
                    kind="rule",
                    title=doc.title,
                    detail=doc.content[:160] + ("..." if len(doc.content) > 160 else ""),
                    ball_index=state["ball_index"],
                )
            )

        doc_texts = "\n\n".join(f"Source: {doc.title} ({doc.source_url})\n{doc.content}" for doc in documents)
        prompt = f"""You are MatchLens, an expert cricket analytics companion.
Answer the user's question with precise cricketing insight.

MATCH SO FAR (calculated from the ball-by-ball data, up to the replay position):
{match_brief(data, state["ball_index"])}

RELEVANT CRICKET KNOWLEDGE & RULES RETRIEVED FROM KNOWLEDGE BASE:
{doc_texts or "No specific external rule clause matched."}

QUESTION:
{question}

INSTRUCTIONS:
1. Answer directly, and explain the reasoning.
2. Take every number from the match data above. If it does not hold the answer, say so. Never estimate or invent a figure.
3. Do not mention anything after the replay position, even if you recognise the match.
4. If the question is about rules, decisions, DRS, LBW, free hits or tactics, explain the rule and cite the retrieved knowledge source.
5. If asked about win probability, discuss wickets in hand, required rate and overs left. Do not state a percentage.
6. Use markdown bullet points where they help. Keep it to 2 to 4 short paragraphs or bullets.
"""

        generated = gemini.explain(prompt)
        warnings = []
        if not generated:
            warnings.append(f"Gemini unavailable ({gemini.error_kind or gemini.status}); deterministic match analysis returned.")
            generated = summarise(context)

        return {
            "final_answer": generated,
            "citations": citations,
            "evidence": existing_evidence,
            "warnings": warnings,
        }

    def validate_grounding(state: MatchLensState) -> MatchLensState:
        return {"confidence": "high" if not state.get("warnings") else "medium"}

    def format_response(state: MatchLensState) -> MatchLensState:
        return state

    graph.add_node("load_match_context", load_match_context)
    graph.add_node("classify_intent", classify_intent)
    graph.add_node("retrieve_statistics", retrieve_statistics)
    graph.add_node("retrieve_knowledge", retrieve_knowledge)
    graph.add_node("generate_explanation", generate_explanation)
    graph.add_node("validate_grounding", validate_grounding)
    graph.add_node("format_response", format_response)

    graph.add_edge(START, "load_match_context")
    graph.add_edge("load_match_context", "classify_intent")
    graph.add_edge("classify_intent", "retrieve_statistics")
    graph.add_edge("retrieve_statistics", "retrieve_knowledge")
    graph.add_edge("retrieve_knowledge", "generate_explanation")
    graph.add_edge("generate_explanation", "validate_grounding")
    graph.add_edge("validate_grounding", "format_response")
    graph.add_edge("format_response", END)

    return graph.compile()
