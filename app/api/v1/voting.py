import json
import uuid
from collections.abc import Iterator
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy import exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import (
    get_current_user,
    get_or_404,
    require_admin,
    require_reviewer_or_admin,
    resolve_acting_user_id,
)
from app.db.session import get_db
from app.models.annotation import SentenceStatus, SourceSentence, VotingStatus
from app.models.project import Project
from app.models.user import User, UserRole
from app.models.voting import AnnotationCandidate, CandidateVote, VoteChoice
from app.schemas.voting import (
    CandidateBulkImportRequest,
    CandidateImportSummary,
    CandidateJsonlImportRequest,
    CandidateTallyRead,
    CandidateVoteRead,
    CastVoteRequest,
    CSIItemPayload,
    ProjectVotingStats,
    ResolveVotingWinnerRequest,
    SentenceVotingPrompt,
    SentenceVotingResults,
    SourceVotingStats,
)
from app.services.voting import (
    count_sentence_vote_choices,
    import_candidate_records,
    order_candidates_for_voting,
    parse_jsonl_records,
    recompute_sentence_voting_state,
)

router = APIRouter(tags=["Candidate Annotation Voting"])


async def _build_sentence_voting_results(
    db: AsyncSession,
    sentence_id: uuid.UUID,
) -> SentenceVotingResults:
    sentence = await get_or_404(
        db,
        SourceSentence,
        sentence_id,
        detail=f"SourceSentence {sentence_id} not found.",
        options=[
            selectinload(SourceSentence.candidates),
            selectinload(SourceSentence.votes),
        ],
    )
    candidates = sorted(sentence.candidates, key=lambda c: (c.created_at, c.source_name))
    votes = sorted(sentence.votes, key=lambda v: v.created_at)

    total_votes = len(votes)
    tie_votes = sum(1 for v in votes if v.choice == VoteChoice.TIE)
    neither_votes = sum(1 for v in votes if v.choice == VoteChoice.NEITHER)

    winning_source_name: str | None = None
    tallies: list[CandidateTallyRead] = []
    for cand in candidates:
        is_winner = sentence.winning_candidate_id == cand.id
        if is_winner:
            winning_source_name = cand.source_name
        tallies.append(
            CandidateTallyRead(
                candidate_id=cand.id,
                source_name=cand.source_name,
                csi_items=[CSIItemPayload.model_validate(it) for it in cand.csi_items],
                vote_count=cand.vote_count,
                is_winner=is_winner,
            )
        )

    return SentenceVotingResults(
        source_sentence_id=sentence.id,
        external_id=sentence.external_id,
        text=sentence.text,
        voting_status=sentence.voting_status,
        winning_candidate_id=sentence.winning_candidate_id,
        winning_source_name=winning_source_name,
        total_votes=total_votes,
        tie_votes=tie_votes,
        neither_votes=neither_votes,
        candidates=tallies,
        votes=[CandidateVoteRead.model_validate(v) for v in votes],
    )


@router.post(
    "/projects/{project_id}/candidates/import",
    response_model=CandidateImportSummary,
    status_code=status.HTTP_201_CREATED,
)
async def import_candidates_bulk(
    project_id: uuid.UUID,
    payload: CandidateBulkImportRequest,
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> CandidateImportSummary:
    """Import candidate CSI annotations from a JSON batch for one model/source."""
    return await import_candidate_records(
        db=db,
        project_id=project_id,
        source_name=payload.source_name,
        records=payload.records,
        create_missing_categories=payload.create_missing_categories,
        auto_resolve_identical=payload.auto_resolve_identical,
    )


@router.post(
    "/projects/{project_id}/candidates/import-jsonl",
    response_model=CandidateImportSummary,
    status_code=status.HTTP_201_CREATED,
)
async def import_candidates_jsonl(
    project_id: uuid.UUID,
    payload: CandidateJsonlImportRequest,
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> CandidateImportSummary:
    """Import candidate CSI annotations from raw JSONL text for one model/source."""
    records = parse_jsonl_records(payload.jsonl_content)
    return await import_candidate_records(
        db=db,
        project_id=project_id,
        source_name=payload.source_name,
        records=records,
        create_missing_categories=payload.create_missing_categories,
        auto_resolve_identical=payload.auto_resolve_identical,
    )


@router.get(
    "/projects/{project_id}/voting/next",
    response_model=SentenceVotingPrompt | None,
)
async def get_next_voting_sentence(
    project_id: uuid.UUID,
    voter_id: uuid.UUID | None = Query(default=None),
    unresolved_only: bool = Query(default=True),
    include_tied: bool = Query(default=True),
    blind: bool = Query(default=True),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> SentenceVotingPrompt | None:
    """Return the next sentence with 2+ candidates that this voter has not voted on yet."""
    if not blind and current_user.role not in {UserRole.REVIEWER, UserRole.ADMIN}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only reviewers or admins can disable blind mode.",
        )
    await get_or_404(db, Project, project_id, detail=f"Project {project_id} not found.")
    effective_voter_id = await resolve_acting_user_id(
        db, current_user, voter_id, label="Voter user"
    )

    already_voted = exists(
        select(CandidateVote.id).where(
            CandidateVote.source_sentence_id == SourceSentence.id,
            CandidateVote.voter_id == effective_voter_id,
        )
    )
    multi_candidate_sentence_ids = (
        select(AnnotationCandidate.source_sentence_id)
        .group_by(AnnotationCandidate.source_sentence_id)
        .having(func.count(AnnotationCandidate.id) >= 2)
    )

    filters = [
        SourceSentence.project_id == project_id,
        SourceSentence.status != SentenceStatus.ARCHIVED,
        SourceSentence.id.in_(multi_candidate_sentence_ids),
        ~already_voted,
    ]
    if unresolved_only:
        allowed_statuses = [VotingStatus.PENDING]
        if include_tied:
            allowed_statuses.append(VotingStatus.TIED)
        filters.append(SourceSentence.voting_status.in_(allowed_statuses))
    elif not include_tied:
        filters.append(SourceSentence.voting_status != VotingStatus.TIED)

    stmt = (
        select(SourceSentence)
        .options(selectinload(SourceSentence.candidates))
        .where(*filters)
        .order_by(SourceSentence.created_at.asc(), SourceSentence.id.asc())
        .limit(1)
    )
    sentence = (await db.execute(stmt)).scalar_one_or_none()
    if sentence is None:
        return None

    options = order_candidates_for_voting(
        sentence.candidates,
        sentence_id=sentence.id,
        voter_id=effective_voter_id,
        blind=blind,
    )
    return SentenceVotingPrompt(
        source_sentence_id=sentence.id,
        project_id=sentence.project_id,
        external_id=sentence.external_id,
        text=sentence.text,
        source_culture=sentence.source_culture,
        metadata_json=sentence.metadata_json,
        voting_status=sentence.voting_status,
        winning_candidate_id=sentence.winning_candidate_id,
        blind=blind,
        candidates=options,
        existing_vote=None,
    )


@router.get("/projects/{project_id}/voting/stats", response_model=ProjectVotingStats)
async def get_project_voting_stats(
    project_id: uuid.UUID,
    _current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ProjectVotingStats:
    """Return aggregate voting progress and per-source comparison statistics for a project."""
    await get_or_404(db, Project, project_id, detail=f"Project {project_id} not found.")

    multi_candidate_sentence_ids = (
        select(AnnotationCandidate.source_sentence_id)
        .group_by(AnnotationCandidate.source_sentence_id)
        .having(func.count(AnnotationCandidate.id) >= 2)
    )
    status_rows = (
        await db.execute(
            select(SourceSentence.voting_status, func.count(SourceSentence.id))
            .where(
                SourceSentence.project_id == project_id,
                SourceSentence.id.in_(multi_candidate_sentence_ids),
            )
            .group_by(SourceSentence.voting_status)
        )
    ).all()
    status_counts = {st: cnt for st, cnt in status_rows}

    vote_rows = (
        await db.execute(
            select(CandidateVote.choice, func.count(CandidateVote.id))
            .join(SourceSentence, CandidateVote.source_sentence_id == SourceSentence.id)
            .where(SourceSentence.project_id == project_id)
            .group_by(CandidateVote.choice)
        )
    ).all()
    vote_counts = {choice: cnt for choice, cnt in vote_rows}

    source_rows = (
        await db.execute(
            select(
                AnnotationCandidate.source_name,
                func.count(AnnotationCandidate.id),
                func.coalesce(func.sum(AnnotationCandidate.vote_count), 0),
            )
            .join(SourceSentence, AnnotationCandidate.source_sentence_id == SourceSentence.id)
            .where(SourceSentence.project_id == project_id)
            .group_by(AnnotationCandidate.source_name)
            .order_by(AnnotationCandidate.source_name.asc())
        )
    ).all()

    win_rows = (
        await db.execute(
            select(AnnotationCandidate.source_name, func.count(SourceSentence.id))
            .join(
                SourceSentence,
                SourceSentence.winning_candidate_id == AnnotationCandidate.id,
            )
            .where(SourceSentence.project_id == project_id)
            .group_by(AnnotationCandidate.source_name)
        )
    ).all()
    win_by_source = {src: cnt for src, cnt in win_rows}

    sources = [
        SourceVotingStats(
            source_name=src_name,
            candidate_count=cand_count,
            total_votes=int(total_v),
            win_count=win_by_source.get(src_name, 0),
        )
        for src_name, cand_count, total_v in source_rows
    ]

    pending = status_counts.get(VotingStatus.PENDING, 0)
    tied = status_counts.get(VotingStatus.TIED, 0)
    resolved = status_counts.get(VotingStatus.RESOLVED, 0)
    return ProjectVotingStats(
        project_id=project_id,
        total_sentences_with_candidates=sum(status_counts.values()),
        pending_sentences=pending,
        tied_sentences=tied,
        resolved_sentences=resolved,
        total_votes=sum(vote_counts.values()),
        tie_votes=vote_counts.get(VoteChoice.TIE, 0),
        neither_votes=vote_counts.get(VoteChoice.NEITHER, 0),
        sources=sources,
    )


@router.get("/projects/{project_id}/voting/export")
async def export_winning_annotations(
    project_id: uuid.UUID,
    export_format: Literal["jsonl", "json"] = Query(default="jsonl", alias="format"),
    resolved_only: bool = Query(default=True),
    _caller: User = Depends(require_reviewer_or_admin),
    db: AsyncSession = Depends(get_db),
):
    """Export winning candidate CSI annotations for downstream stages."""
    project = await get_or_404(db, Project, project_id, detail=f"Project {project_id} not found.")

    filters = [SourceSentence.project_id == project_id]
    if resolved_only:
        filters.append(SourceSentence.winning_candidate_id.is_not(None))
    else:
        filters.append(SourceSentence.voting_status != VotingStatus.NOT_APPLICABLE)

    stmt = (
        select(SourceSentence)
        .options(selectinload(SourceSentence.winning_candidate))
        .where(*filters)
        .order_by(SourceSentence.created_at.asc(), SourceSentence.id.asc())
    )
    sentences = list((await db.execute(stmt)).scalars().all())

    records: list[dict[str, Any]] = []
    for sent in sentences:
        winner = sent.winning_candidate
        total_votes, tie_votes, neither_votes = await count_sentence_vote_choices(db, sent.id)
        records.append(
            {
                "id": sent.external_id or str(sent.id),
                "source_sentence_id": str(sent.id),
                "external_id": sent.external_id,
                "original_text": sent.text,
                "source_culture": sent.source_culture or project.source_culture,
                "voting_status": sent.voting_status.value,
                "winning_candidate_id": str(winner.id) if winner else None,
                "winning_source": winner.source_name if winner else None,
                "winning_vote_count": winner.vote_count if winner else None,
                "total_votes": total_votes,
                "tie_votes": tie_votes,
                "neither_votes": neither_votes,
                "csi_items": winner.csi_items if winner else [],
                "metadata": sent.metadata_json,
            }
        )

    if export_format == "json":
        return JSONResponse(content=records)

    def iter_jsonl() -> Iterator[str]:
        for record in records:
            yield json.dumps(record, ensure_ascii=False) + "\n"

    filename = f"project_{project_id}_winning_csi.jsonl"
    return StreamingResponse(
        iter_jsonl(),
        media_type="application/x-ndjson",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/sentences/{sentence_id}/voting", response_model=SentenceVotingPrompt)
async def get_sentence_voting_prompt(
    sentence_id: uuid.UUID,
    voter_id: uuid.UUID | None = Query(default=None),
    blind: bool = Query(default=True),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> SentenceVotingPrompt:
    """Retrieve a sentence and its candidate annotations for pairwise voting."""
    if not blind and current_user.role not in {UserRole.REVIEWER, UserRole.ADMIN}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only reviewers or admins can disable blind mode.",
        )
    sentence = await get_or_404(
        db,
        SourceSentence,
        sentence_id,
        detail=f"SourceSentence {sentence_id} not found.",
        options=[selectinload(SourceSentence.candidates)],
    )

    effective_voter_id = await resolve_acting_user_id(
        db, current_user, voter_id, label="Voter user"
    )
    existing_vote = (
        await db.execute(
            select(CandidateVote).where(
                CandidateVote.source_sentence_id == sentence_id,
                CandidateVote.voter_id == effective_voter_id,
            )
        )
    ).scalar_one_or_none()

    options = order_candidates_for_voting(
        sentence.candidates,
        sentence_id=sentence.id,
        voter_id=effective_voter_id,
        blind=blind,
    )
    return SentenceVotingPrompt(
        source_sentence_id=sentence.id,
        project_id=sentence.project_id,
        external_id=sentence.external_id,
        text=sentence.text,
        source_culture=sentence.source_culture,
        metadata_json=sentence.metadata_json,
        voting_status=sentence.voting_status,
        winning_candidate_id=sentence.winning_candidate_id,
        blind=blind,
        candidates=options,
        existing_vote=CandidateVoteRead.model_validate(existing_vote) if existing_vote else None,
    )


@router.post(
    "/sentences/{sentence_id}/votes",
    response_model=SentenceVotingResults,
    status_code=status.HTTP_200_OK,
)
async def cast_candidate_vote(
    sentence_id: uuid.UUID,
    payload: CastVoteRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> SentenceVotingResults:
    """Cast or update a user's vote on a sentence's candidate annotations."""
    sentence = await get_or_404(
        db,
        SourceSentence,
        sentence_id,
        detail=f"SourceSentence {sentence_id} not found.",
        options=[selectinload(SourceSentence.candidates)],
    )
    voter_id = await resolve_acting_user_id(
        db, current_user, payload.voter_id, label="Voter user"
    )

    if len(sentence.candidates) < 2:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Sentence must have at least 2 candidate annotations before voting.",
        )

    if payload.choice == VoteChoice.CANDIDATE:
        candidate_ids = {c.id for c in sentence.candidates}
        if payload.candidate_id not in candidate_ids:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=(
                    f"Candidate {payload.candidate_id} does not belong to "
                    f"SourceSentence {sentence_id}."
                ),
            )

    existing_vote = (
        await db.execute(
            select(CandidateVote).where(
                CandidateVote.source_sentence_id == sentence_id,
                CandidateVote.voter_id == voter_id,
            )
        )
    ).scalar_one_or_none()

    if existing_vote is None:
        vote = CandidateVote(
            source_sentence_id=sentence_id,
            voter_id=voter_id,
            choice=payload.choice,
            candidate_id=payload.candidate_id,
            comment=payload.comment,
        )
        db.add(vote)
    else:
        existing_vote.choice = payload.choice
        existing_vote.candidate_id = payload.candidate_id
        existing_vote.comment = payload.comment

    await db.flush()
    await recompute_sentence_voting_state(db, sentence, min_votes=payload.min_votes)
    await db.commit()
    return await _build_sentence_voting_results(db, sentence_id)


@router.get("/sentences/{sentence_id}/voting/results", response_model=SentenceVotingResults)
async def get_sentence_voting_results(
    sentence_id: uuid.UUID,
    _caller: User = Depends(require_reviewer_or_admin),
    db: AsyncSession = Depends(get_db),
) -> SentenceVotingResults:
    """Retrieve unblinded voting tallies and winning candidate for a sentence (reviewer or admin)."""
    return await _build_sentence_voting_results(db, sentence_id)


@router.post("/sentences/{sentence_id}/voting/resolve", response_model=SentenceVotingResults)
async def resolve_sentence_voting_winner(
    sentence_id: uuid.UUID,
    payload: ResolveVotingWinnerRequest,
    current_user: User = Depends(require_reviewer_or_admin),
    db: AsyncSession = Depends(get_db),
) -> SentenceVotingResults:
    """Manually select or override the winning candidate (reviewer or admin only)."""
    sentence = await get_or_404(
        db,
        SourceSentence,
        sentence_id,
        detail=f"SourceSentence {sentence_id} not found.",
        options=[selectinload(SourceSentence.candidates)],
    )
    await resolve_acting_user_id(
        db, current_user, payload.resolved_by_id, label="Resolver user"
    )

    candidate_ids = {c.id for c in sentence.candidates}
    if payload.winning_candidate_id not in candidate_ids:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                f"Candidate {payload.winning_candidate_id} does not belong to "
                f"SourceSentence {sentence_id}."
            ),
        )

    sentence.winning_candidate_id = payload.winning_candidate_id
    sentence.voting_status = VotingStatus.RESOLVED
    await db.commit()
    return await _build_sentence_voting_results(db, sentence_id)
