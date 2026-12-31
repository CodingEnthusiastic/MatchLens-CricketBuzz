"""Questions, retrieval and ingestion, with no network or API key."""
import pytest

from app.ai.graph import match_brief
from app.config import Settings
from app.models import Citation
from app.rag.ingestion import ingest_documents
from app.services import workflow
from app.services.intent import Intent, IntentClassifier, classify
from app.services.match_data import MatchRepository
from app.services.rag import CricketRetriever, RetrievedDocument

SETTINGS = Settings(_env_file=None)
DATA = MatchRepository(SETTINGS.resolved_data_dir)
MATCH = "1082591"


class Gemini:
    status, error_kind = "configured", None

    def __init__(self, reply="An answer"):
        self.reply, self.prompt = reply, None

    def explain(self, prompt):
        self.prompt = prompt
        return self.reply


class Retriever:
    def retrieve(self, question, limit=3):
        return [RetrievedDocument(title="Law 22", content="Wide ball", source_url="MCC Law 22")]


def ask(innings, ball_index, gemini, retriever=None):
    return workflow.answer(DATA.get(MATCH, innings), "Why?", ball_index, gemini, retriever or Retriever(), IntentClassifier(SETTINGS))


@pytest.mark.parametrize("innings", [1, 2])
@pytest.mark.parametrize("where", ["start", "middle", "end"])
def test_answers_without_gemini_anywhere_in_either_innings(innings, where):
    """The end of a chase has no required rate, which used to crash the fallback."""
    size = len(DATA.get(MATCH, innings).deliveries)
    response = ask(innings, {"start": 0, "middle": size // 2, "end": size}[where], Gemini(reply=None))
    assert response.warnings == ["Gemini unavailable (configured); deterministic match analysis returned."]
    assert DATA.get(MATCH, innings).batting_team in response.answer
    assert "None" not in response.answer


def test_the_model_is_given_real_figures_up_to_the_replay_position():
    gemini = Gemini()
    ask(2, 40, gemini)
    brief = match_brief(DATA.get(MATCH, 2), 40)
    assert brief in gemini.prompt
    assert "First innings: Sunrisers Hyderabad 207/4 in 20.0 overs" in brief
    assert "won by" not in brief
    later = {e.striker for e in DATA.get(MATCH, 2).deliveries} - {n for e in DATA.get(MATCH, 2).deliveries[:41] for n in (e.striker, e.non_striker)}
    assert later and not any(name in brief for name in later)


def test_a_source_name_is_not_offered_as_a_link():
    assert ask(1, 10, Gemini()).citations == [Citation(title="Law 22", source="MCC Law 22", excerpt="Wide ball", url=None)]


def test_internal_errors_are_not_shown_to_the_user():
    class Broken:
        def retrieve(self, *args, **kwargs):
            raise RuntimeError("secret detail")
    response = ask(2, 40, Gemini(), Broken())
    assert "secret" not in response.model_dump_json()
    assert response.confidence == "medium"


@pytest.mark.parametrize("question,intent", [
    ("How many wides were bowled?", Intent.MATCH_STATISTICS),
    ("Is that a wide?", Intent.CRICKET_RULES),
    ("What happens on a free hit?", Intent.CRICKET_RULES),
    ("Compare the two openers", Intent.PLAYER_COMPARISON),
    ("Which partnership changed the match?", Intent.MOMENTUM_ANALYSIS),
    ("Why has the scoring slowed?", Intent.MOMENTUM_ANALYSIS),
    ("What happened in the last three overs?", Intent.MATCH_RECAP),
    ("Who hit the biggest blast?", Intent.GENERAL_MATCH_QUERY),
    ("How did the powerplay go?", Intent.GENERAL_MATCH_QUERY)])
def test_intents(question, intent):
    assert classify(question) is intent


def test_model_is_not_loaded_when_there_is_no_database(monkeypatch):
    retriever = CricketRetriever(SETTINGS)
    monkeypatch.setattr(retriever, "_get_encoder", lambda: pytest.fail("loaded the embedding model"))
    assert retriever.retrieve("anything") == []


class Vector(list):
    def tolist(self):
        return list(self)


class Encoder:
    def get_sentence_embedding_dimension(self):
        return 2

    def encode(self, text):
        return Vector([1.0, 0.5]) if isinstance(text, str) else Vector([[1.0, 0.5]] * len(text))


def test_ingestion_connects_and_can_be_repeated(monkeypatch):
    from qdrant_client import QdrantClient
    client = QdrantClient(":memory:")
    retriever = CricketRetriever(SETTINGS)
    monkeypatch.setattr(retriever, "_get_client", lambda: client)
    monkeypatch.setattr(retriever, "_get_encoder", Encoder)
    folder = SETTINGS.resolved_data_dir.parent / "knowledge"
    assert [ingest_documents(folder, retriever) for _ in range(2)] == [5, 5]
    assert client.count(retriever.collection).count == 5
    hit = retriever.retrieve("free hit", limit=1)[0]
    assert hit.title and hit.source_url and "Title:" not in hit.content
