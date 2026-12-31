"""Load cricket-rule documents into Qdrant. Safe to run again: each document keeps its id."""
import re
from pathlib import Path

from app.services.rag import CricketRetriever, RetrievedDocument


def parse_knowledge_file(path: Path) -> list[RetrievedDocument]:
    """Split a knowledge file into documents. A line of three dashes separates them."""
    documents = []
    for number, section in enumerate(re.split(r"^---\s*$", path.read_text(encoding="utf-8"), flags=re.M), 1):
        fields = {"Title": f"{path.stem.replace('_', ' ').title()} - Section {number}", "Section": "General", "Source": "MCC / ICC Rules"}
        document_id = f"{path.stem}_{number}"
        content = []
        for line in section.strip().splitlines():
            text = line.strip()
            name, _, value = text.partition(":")
            if text.startswith("[DOCUMENT:") and text.endswith("]"):
                document_id = text[10:-1].strip()
            elif name in fields and value and not content:
                fields[name] = value.strip()
            elif text or content:
                content.append(line)
        if content:
            documents.append(RetrievedDocument(
                document_id=document_id, title=fields["Title"], section=fields["Section"],
                source_url=fields["Source"], content="\n".join(content).strip(),
            ))
    return documents


def ingest_documents(directory: Path, retriever: CricketRetriever) -> int:
    """Index every .txt file in a folder and return the number of documents."""
    documents = [document for path in sorted(directory.glob("*.txt")) for document in parse_knowledge_file(path)]
    return retriever.index(documents) if documents else 0
