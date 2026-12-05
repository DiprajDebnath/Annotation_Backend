import uuid

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.schemas.submission import AdaptationSubmissionCreate, CSIAnnotationInput
from app.services.validation import resolve_and_validate_source_span, validate_target_span


def test_resolve_and_validate_source_span_auto_slice() -> None:
    text = "During Thanksgiving, families gather for turkey dinner."
    span = resolve_and_validate_source_span(text, 7, 19)
    assert span == "Thanksgiving"


def test_resolve_and_validate_source_span_mismatch_raises() -> None:
    text = "During Thanksgiving, families gather for turkey dinner."
    with pytest.raises(HTTPException) as exc_info:
        resolve_and_validate_source_span(text, 7, 19, expected_span_text="Diwali")
    assert exc_info.value.status_code == 422


def test_resolve_and_validate_source_span_out_of_bounds_raises() -> None:
    with pytest.raises(HTTPException) as exc_info:
        resolve_and_validate_source_span("short", 0, 20)
    assert exc_info.value.status_code == 422


def test_validate_target_span_cases() -> None:
    validate_target_span(None, None, None)
    validate_target_span("During Diwali, families celebrate.", 7, 13)

    with pytest.raises(HTTPException):
        validate_target_span(None, 0, 4)

    with pytest.raises(HTTPException):
        validate_target_span("abc", 1, 10)


def test_schema_validators_reject_invalid_payloads() -> None:
    with pytest.raises(ValidationError):
        CSIAnnotationInput(
            category_id=uuid.uuid4(),
            source_start_char=10,
            source_end_char=5,
            equivalent_csi="Diwali",
        )

    with pytest.raises(ValidationError):
        CSIAnnotationInput(
            category_id=uuid.uuid4(),
            source_start_char=0,
            source_end_char=4,
            equivalent_csi="Diwali",
            target_start_char=0,
            target_end_char=None,
        )

    with pytest.raises(ValidationError):
        AdaptationSubmissionCreate(
            source_sentence_id=uuid.uuid4(),
            annotator_id=uuid.uuid4(),
            target_culture="Indian",
            adapted_text="   ",
            submit=True,
        )
