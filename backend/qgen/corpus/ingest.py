"""Build the reference index: AQuA-RAT questions plus hand-written CAT concept notes.

AQuA-RAT (DeepMind, Apache-2.0) is ~100k GMAT/GRE-style multiple-choice quant
problems with worked rationales, which is the closest public match to CAT
Quant. It serves three jobs here:
  - style exemplars for the generator
  - a reference set to catch generated questions that copy a known problem
  - grounding for the blind solver, through the concept notes

Downloaded text is untrusted. Every record is validated and size-capped, and
the generator wraps it in delimiters as data, never as instructions.
"""

import json
import logging
import re
import urllib.request
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

from langchain_core.embeddings import Embeddings

log = logging.getLogger(__name__)

AQUA_BASE_URL = "https://raw.githubusercontent.com/google-deepmind/AQuA/master"
AQUA_SPLITS = ("test", "dev", "train")
CONCEPT_NOTES_DIR = Path(__file__).resolve().parents[2] / "data" / "concept_notes"

REFERENCE_COLLECTION = "reference"
BANK_COLLECTION = "bank"
COSINE = {"hnsw:space": "cosine"}

MAX_QUESTION_CHARS = 2_000
MAX_RATIONALE_CHARS = 3_000
MAX_LINE_BYTES = 20_000
DOWNLOAD_TIMEOUT_S = 60
_BATCH = 256
_OPTION = re.compile(r"^\s*([A-E])\s*\)\s*(?:\1\s*\)\s*)?(.*)$", re.DOTALL)


@dataclass(frozen=True)
class ReferenceItem:
    id: str
    question: str
    options: tuple[str, ...]
    correct: str
    rationale: str


@dataclass(frozen=True)
class ConceptNote:
    topic: str
    subtopic: str
    text: str


def parse_aqua_line(line: str, item_id: str) -> ReferenceItem | None:
    try:
        raw = json.loads(line)
    except json.JSONDecodeError:
        return None
    if not isinstance(raw, dict):
        return None

    question, options, rationale, correct = (
        raw.get(k) for k in ("question", "options", "rationale", "correct")
    )
    if not (isinstance(question, str) and 0 < len(question.strip()) <= MAX_QUESTION_CHARS):
        return None
    if not isinstance(rationale, str) or correct not in tuple("ABCDE"):
        return None
    if not (isinstance(options, list) and len(options) == 5):
        return None

    parsed = [_OPTION.match(o) if isinstance(o, str) else None for o in options]
    if not all(parsed):
        return None
    return ReferenceItem(
        id=item_id,
        question=question.strip(),
        options=tuple(m.group(2).strip() for m in parsed),
        correct=correct,
        rationale=rationale.strip()[:MAX_RATIONALE_CHARS],
    )


def read_aqua_records(path: Path, split: str, limit: int | None = None) -> list[ReferenceItem]:
    items: list[ReferenceItem] = []
    with path.open(encoding="utf-8") as handle:
        for line_no, line in enumerate(handle):
            if limit is not None and len(items) >= limit:
                break
            item = parse_aqua_line(line, f"aqua-{split}-{line_no}")
            if item:
                items.append(item)
    return items


def fetch_aqua_split(raw_dir: Path, split: str, max_lines: int | None) -> Path:
    """Download one split to raw_dir, streaming and stopping after max_lines.

    train.json is 47 MB; streaming means a 3k-record subset never downloads the rest.
    """
    if split not in AQUA_SPLITS:
        raise ValueError(f"unknown AQuA split {split!r}")
    # The limit is in the name so a larger --train-limit downloads again.
    dest = raw_dir / f"aqua_{split}_{max_lines or 'all'}.jsonl"
    if dest.exists():
        return dest

    raw_dir.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".part")
    written = 0
    url = f"{AQUA_BASE_URL}/{split}.json"
    with urllib.request.urlopen(url, timeout=DOWNLOAD_TIMEOUT_S) as response, tmp.open("wb") as out:
        for line in response:
            if len(line) > MAX_LINE_BYTES:
                continue
            out.write(line)
            written += 1
            if max_lines is not None and written >= max_lines:
                break
    tmp.replace(dest)
    log.info("Downloaded %d lines of AQuA %s", written, split)
    return dest


def load_concept_notes(directory: Path = CONCEPT_NOTES_DIR) -> list[ConceptNote]:
    notes: list[ConceptNote] = []
    for path in sorted(directory.glob("*.md")):
        text = path.read_text(encoding="utf-8")
        title = re.search(r"^# (.+)$", text, re.MULTILINE)
        topic = title.group(1).strip() if title else path.stem
        for section in re.split(r"^## ", text, flags=re.MULTILINE)[1:]:
            heading, _, body = section.partition("\n")
            notes.append(ConceptNote(topic, heading.strip(), body.strip()))
    return notes


def index_reference(
    chroma_dir: Path,
    embeddings: Embeddings,
    items: Sequence[ReferenceItem],
    notes: Sequence[ConceptNote],
) -> int:
    """(Re)build the reference collection. The bank of generated questions is untouched."""
    from langchain_chroma import Chroma

    store = Chroma(
        collection_name=REFERENCE_COLLECTION,
        embedding_function=embeddings,
        persist_directory=str(chroma_dir),
        collection_metadata=COSINE,
    )
    store.delete_collection()
    store = Chroma(
        collection_name=REFERENCE_COLLECTION,
        embedding_function=embeddings,
        persist_directory=str(chroma_dir),
        collection_metadata=COSINE,
    )

    records = [*_item_records(items), *_note_records(notes)]
    for start in range(0, len(records), _BATCH):
        batch = records[start : start + _BATCH]
        store.add_texts(
            texts=[text for _, text, _ in batch],
            metadatas=[meta for _, _, meta in batch],
            ids=[record_id for record_id, _, _ in batch],
        )
    return len(records)


def _item_records(items: Iterable[ReferenceItem]) -> list[tuple[str, str, dict]]:
    return [
        (
            item.id,
            item.question,
            {
                "source": "aqua_rat",
                "item_id": item.id,
                "options_json": json.dumps(item.options),
                "correct": item.correct,
                "rationale": item.rationale,
            },
        )
        for item in items
    ]


def _note_records(notes: Iterable[ConceptNote]) -> list[tuple[str, str, dict]]:
    return [
        (
            f"note-{i}",
            f"{note.subtopic}: {note.text}",
            {"source": "concept_note", "topic": note.topic, "subtopic": note.subtopic},
        )
        for i, note in enumerate(notes)
    ]
