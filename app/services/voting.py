import hashlib
import json
import random
import re
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from sqlalchemy.orm.attributes import set_committed_value

from app.models.annotation import SourceSentence, VotingStatus
from app.models.project import CSICategory, Project
from app.models.voting import AnnotationCandidate, CandidateVote, VoteChoice
from app.schemas.voting import (
    CandidateImportRecord,
    CandidateImportSummary,
    CandidateOptionRead,
    CSIItemPayload,
)


def _normalize_csi_items(items: list[dict[str, Any]]) -> list[tuple[Any, ...]]:
    return sorted(
        (
            it.get("item", ""),
            it.get("category", ""),
            it.get("start"),
            it.get("end"),
        )
        for it in items
    )


def _sanitize_category_code(raw_code: str) -> str:
    cleaned = re.sub(r"[^a-z0-9_.-]+", "_", raw_code.strip().lower()).strip("_")
    return (cleaned or "uncategorized")[:64]


def _humanize_category_name(raw_code: str) -> str:
    label = re.sub(r"[_.-]+", " ", raw_code.strip()).strip().title()
    return (label or "Uncategorized")[:120]


def _build_record_metadata(record: CandidateImportRecord) -> dict[str, Any]:
    metadata = dict(record.metadata_json)
    for key in ("split", "index", "source", "domain"):
        val = getattr(record, key)
        if val is not None and key not in metadata:
            metadata[key] = val
    return metadata


def parse_jsonl_records(jsonl_content: str) -> list[CandidateImportRecord]:
    """Parse raw JSONL lines into validated CandidateImportRecord items."""
    records: list[CandidateImportRecord] = []
    for line_no, raw_line in enumerate(jsonl_content.splitlines(), start=1):
        stripped = raw_line.strip()
        if not stripped:
            continue
        try:
            data = json.loads(stripped)
        except json.JSONDecodeError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Invalid JSON on line {line_no}: {exc.msg}",
            ) from exc
        try:
            records.append(CandidateImportRecord.model_validate(data))
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Invalid candidate record on line {line_no}: {exc}",
            ) from exc

    if not records:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="JSONL payload contains no records.",
        )
    if len(records) > 5000:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="JSONL payload exceeds maximum batch size of 5000 records.",
        )
    return records


def _validate_candidate_spans(record: CandidateImportRecord, index: int) -> None:
    text_len = len(record.text)
    for item in record.csi_items:
        if item.end is not None and item.end > text_len:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=(
                    f"Record {index} ({record.external_id or 'no-id'}): "
                    f"span [{item.start}:{item.end}] exceeds text length {text_len}."
                ),
            )


async def _ensure_project_categories(
    db: AsyncSession,
    project_id: uuid.UUID,
    records: Sequence[CandidateImportRecord],
) -> int:
    codes_needed: dict[str, str] = {}
    for record in records:
        for item in record.csi_items:
            code = _sanitize_category_code(item.category)
            if code not in codes_needed:
                codes_needed[code] = item.category

    if not codes_needed:
        return 0

    existing_rows = list(
        (
            await db.execute(
                select(CSICategory).where(CSICategory.project_id == project_id)
            )
        )
        .scalars()
        .all()
    )
    existing_codes = {cat.code for cat in existing_rows}
    existing_names = {cat.name for cat in existing_rows}
    max_order = max((cat.display_order for cat in existing_rows), default=0)

    created = 0
    for code, raw_cat in codes_needed.items():
        if code in existing_codes:
            continue
        name = _humanize_category_name(raw_cat)
        if name in existing_names:
            name = f"{name} ({code})"[:120]
        max_order += 1
        db.add(
            CSICategory(
                project_id=project_id,
                name=name,
                code=code,
                display_order=max_order,
            )
        )
        existing_codes.add(code)
        existing_names.add(name)
        created += 1

    return created


async def import_candidate_records(
    db: AsyncSession,
    project_id: uuid.UUID,
    source_name: str,
    records: Sequence[CandidateImportRecord],
    create_missing_categories: bool = False,
    auto_resolve_identical: bool = False,
) -> CandidateImportSummary:
    """Import or update candidate CSI annotations for a named model/source."""
    normalized_source = source_name.strip()
    if not normalized_source:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="source_name must not be blank.",
        )

    project = (
        await db.execute(select(Project).where(Project.id == project_id))
    ).scalar_one_or_none()
    if project is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project {project_id} not found.",
        )

    seen_external_ids: set[str] = set()
    for idx, record in enumerate(records):
        _validate_candidate_spans(record, idx)
        if record.external_id is not None:
            if record.external_id in seen_external_ids:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail=f"Duplicate external_id {record.external_id!r} in import batch.",
                )
            seen_external_ids.add(record.external_id)

    ext_ids = [r.external_id for r in records if r.external_id is not None]
    texts_without_ext = [r.text for r in records if r.external_id is None]

    by_ext_id: dict[str, SourceSentence] = {}
    if ext_ids:
        existing_ext = list(
            (
                await db.execute(
                    select(SourceSentence)
                    .options(selectinload(SourceSentence.candidates))
                    .where(
                        SourceSentence.project_id == project_id,
                        SourceSentence.external_id.in_(ext_ids),
                    )
                )
            )
            .scalars()
            .all()
        )
        for sent in existing_ext:
            if sent.external_id is not None:
                by_ext_id[sent.external_id] = sent

    by_text: dict[str, SourceSentence] = {}
    if texts_without_ext:
        existing_txt = list(
            (
                await db.execute(
                    select(SourceSentence)
                    .options(selectinload(SourceSentence.candidates))
                    .where(
                        SourceSentence.project_id == project_id,
                        SourceSentence.text.in_(texts_without_ext),
                    )
                )
            )
            .scalars()
            .all()
        )
        for sent in existing_txt:
            by_text.setdefault(sent.text, sent)

    categories_created = 0
    if create_missing_categories:
        categories_created = await _ensure_project_categories(db, project_id, records)

    base_time = datetime.now(UTC)
    sentences_created = 0
    sentences_matched = 0
    candidates_created = 0
    candidates_updated = 0
    affected_sentences: list[SourceSentence] = []

    for idx, record in enumerate(records):
        if record.external_id is not None:
            sentence = by_ext_id.get(record.external_id)
            if sentence is not None and sentence.text != record.text:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail=(
                        f"Text mismatch for external_id {record.external_id!r}: "
                        "existing sentence text differs from imported record."
                    ),
                )
        else:
            sentence = by_text.get(record.text)

        merged_metadata = _build_record_metadata(record)
        if sentence is None:
            timestamp = base_time + timedelta(microseconds=idx)
            sentence = SourceSentence(
                project_id=project_id,
                external_id=record.external_id,
                text=record.text,
                source_culture=record.source_culture,
                metadata_json=merged_metadata,
                voting_status=VotingStatus.NOT_APPLICABLE,
                created_at=timestamp,
                updated_at=timestamp,
            )
            db.add(sentence)
            await db.flush()
            set_committed_value(sentence, "candidates", [])
            if sentence.external_id is not None:
                by_ext_id[sentence.external_id] = sentence
            else:
                by_text[sentence.text] = sentence
            sentences_created += 1
            existing_candidates: dict[str, AnnotationCandidate] = {}
        else:
            sentences_matched += 1
            if merged_metadata:
                sentence.metadata_json = {**merged_metadata, **sentence.metadata_json}
            if record.source_culture is not None and sentence.source_culture is None:
                sentence.source_culture = record.source_culture
            existing_candidates = {c.source_name: c for c in sentence.candidates}

        serialized_items = [item.model_dump() for item in record.csi_items]
        candidate = existing_candidates.get(normalized_source)
        if candidate is None:
            candidate = AnnotationCandidate(
                source_sentence_id=sentence.id,
                source_name=normalized_source,
                csi_items=serialized_items,
            )
            db.add(candidate)
            sentence.candidates.append(candidate)
            candidates_created += 1
        else:
            candidate.csi_items = serialized_items
            candidates_updated += 1

        affected_sentences.append(sentence)

    await db.flush()

    auto_resolved = 0
    for sentence in affected_sentences:
        if len(sentence.candidates) < 2:
            continue
        if sentence.winning_candidate_id is not None:
            continue
        if auto_resolve_identical:
            first_norm = _normalize_csi_items(sentence.candidates[0].csi_items)
            if all(_normalize_csi_items(c.csi_items) == first_norm for c in sentence.candidates[1:]):
                sentence.winning_candidate_id = sentence.candidates[0].id
                sentence.voting_status = VotingStatus.RESOLVED
                auto_resolved += 1
                continue
        if sentence.voting_status == VotingStatus.NOT_APPLICABLE:
            sentence.voting_status = VotingStatus.PENDING

    await db.commit()
    return CandidateImportSummary(
        source_name=normalized_source,
        sentences_created=sentences_created,
        sentences_matched=sentences_matched,
        candidates_created=candidates_created,
        candidates_updated=candidates_updated,
        categories_created=categories_created,
        auto_resolved_sentences=auto_resolved,
    )


def order_candidates_for_voting(
    candidates: Sequence[AnnotationCandidate],
    sentence_id: uuid.UUID,
    voter_id: uuid.UUID | None = None,
    blind: bool = True,
) -> list[CandidateOptionRead]:
    """Return candidates ordered (shuffled per sentence+voter when blind) with optional blinding."""
    ordered = list(candidates)
    if blind:
        seed_input = f"{sentence_id}:{voter_id}" if voter_id is not None else str(sentence_id)
        seed = hashlib.sha256(seed_input.encode("utf-8")).digest()
        rng = random.Random(seed)
        rng.shuffle(ordered)
    else:
        ordered.sort(key=lambda c: (c.created_at, c.source_name))

    options: list[CandidateOptionRead] = []
    for idx, cand in enumerate(ordered):
        label = f"Option {chr(ord('A') + idx)}" if idx < 26 else f"Option {idx + 1}"
        options.append(
            CandidateOptionRead(
                candidate_id=cand.id,
                label=label,
                source_name=None if blind else cand.source_name,
                csi_items=[CSIItemPayload.model_validate(it) for it in cand.csi_items],
                vote_count=None if blind else cand.vote_count,
            )
        )
    return options


async def recompute_sentence_voting_state(
    db: AsyncSession,
    sentence: SourceSentence,
    min_votes: int = 1,
) -> None:
    """Recompute vote_count for each candidate and resolve winner/status on sentence."""
    candidates = list(
        (
            await db.execute(
                select(AnnotationCandidate)
                .where(AnnotationCandidate.source_sentence_id == sentence.id)
                .order_by(AnnotationCandidate.created_at.asc(), AnnotationCandidate.id.asc())
            )
        )
        .scalars()
        .all()
    )
    votes = list(
        (
            await db.execute(
                select(CandidateVote).where(CandidateVote.source_sentence_id == sentence.id)
            )
        )
        .scalars()
        .all()
    )

    counts_by_candidate: dict[uuid.UUID, int] = {c.id: 0 for c in candidates}
    tie_votes = 0
    for vote in votes:
        if vote.choice == VoteChoice.CANDIDATE and vote.candidate_id in counts_by_candidate:
            counts_by_candidate[vote.candidate_id] += 1
        elif vote.choice == VoteChoice.TIE:
            tie_votes += 1

    for cand in candidates:
        cand.vote_count = counts_by_candidate[cand.id]

    if len(candidates) < 2:
        sentence.winning_candidate_id = None
        sentence.voting_status = VotingStatus.NOT_APPLICABLE
        return

    max_votes = max((c.vote_count for c in candidates), default=0)
    leaders = [c for c in candidates if c.vote_count == max_votes and max_votes > 0]

    if len(leaders) == 1 and max_votes >= min_votes:
        sentence.winning_candidate_id = leaders[0].id
        sentence.voting_status = VotingStatus.RESOLVED
    elif len(leaders) > 1 or (max_votes == 0 and tie_votes > 0):
        sentence.winning_candidate_id = None
        sentence.voting_status = VotingStatus.TIED
    else:
        sentence.winning_candidate_id = None
        sentence.voting_status = VotingStatus.PENDING


async def count_sentence_vote_choices(
    db: AsyncSession,
    sentence_id: uuid.UUID,
) -> tuple[int, int, int]:
    """Return (total_votes, tie_votes, neither_votes) for a sentence."""
    rows = (
        await db.execute(
            select(CandidateVote.choice, func.count(CandidateVote.id))
            .where(CandidateVote.source_sentence_id == sentence_id)
            .group_by(CandidateVote.choice)
        )
    ).all()
    counts = {choice: cnt for choice, cnt in rows}
    total = sum(counts.values())
    return total, counts.get(VoteChoice.TIE, 0), counts.get(VoteChoice.NEITHER, 0)
