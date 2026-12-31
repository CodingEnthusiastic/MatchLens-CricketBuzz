"""Load app/data/knowledge into the Qdrant collection named in backend/.env."""
import sys
from pathlib import Path

backend_dir = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(backend_dir))

from app.config import get_settings  # noqa: E402
from app.rag.ingestion import ingest_documents  # noqa: E402
from app.services.rag import CricketRetriever  # noqa: E402


def main() -> None:
    settings = get_settings()
    retriever = CricketRetriever(settings)
    try:
        count = ingest_documents(backend_dir / "app" / "data" / "knowledge", retriever)
    except RuntimeError as exc:
        raise SystemExit(f"Error: {exc}. Check QDRANT_URL and QDRANT_API_KEY in backend/.env.") from exc
    print(f"Indexed {count} documents in '{settings.qdrant_collection}'.")
    question = "What happens on a free hit after a no ball?"
    print(f"Test search: {question}")
    for hit in retriever.retrieve(question, limit=2):
        print(f"- {hit.title} ({hit.source_url})")


if __name__ == "__main__":
    main()
