"""Import candidate CSI JSONL files into an annotation project.

Example:
    uv run python scripts/import_candidates.py \
        --project-id <PROJECT_UUID> \
        --source gemma4_31b=../csi_gemma4_31b_results.jsonl \
        --source qwen36=../csi_qwen36_results.jsonl \
        --create-missing-categories
"""

import argparse
import asyncio
import sys
import uuid
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.db.session import AsyncSessionLocal
from app.services.voting import import_candidate_records, parse_jsonl_records


def _parse_source_arg(raw: str) -> tuple[str, Path]:
    if "=" not in raw:
        raise argparse.ArgumentTypeError(
            f"Invalid --source value {raw!r}. Expected format: NAME=PATH"
        )
    name, path_str = raw.split("=", 1)
    name = name.strip()
    path = Path(path_str).expanduser().resolve()
    if not name:
        raise argparse.ArgumentTypeError("Source name before '=' must not be empty.")
    if not path.is_file():
        raise argparse.ArgumentTypeError(f"JSONL file not found: {path}")
    return name, path


async def _run_import(
    project_id: uuid.UUID,
    sources: list[tuple[str, Path]],
    create_missing_categories: bool,
    auto_resolve_identical: bool,
) -> None:
    async with AsyncSessionLocal() as db:
        for source_name, file_path in sources:
            content = file_path.read_text(encoding="utf-8")
            records = parse_jsonl_records(content)
            summary = await import_candidate_records(
                db=db,
                project_id=project_id,
                source_name=source_name,
                records=records,
                create_missing_categories=create_missing_categories,
                auto_resolve_identical=auto_resolve_identical,
            )
            print(
                f"[{summary.source_name}] created={summary.sentences_created}, "
                f"matched={summary.sentences_matched}, "
                f"candidates_created={summary.candidates_created}, "
                f"candidates_updated={summary.candidates_updated}, "
                f"categories_created={summary.categories_created}, "
                f"auto_resolved={summary.auto_resolved_sentences}"
            )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Import paired CSI JSONL candidate files into Annotation_Backend."
    )
    parser.add_argument("--project-id", type=uuid.UUID, required=True, help="Target project UUID.")
    parser.add_argument(
        "--source",
        action="append",
        required=True,
        type=_parse_source_arg,
        help="Candidate source specification as NAME=PATH_TO_JSONL (repeatable).",
    )
    parser.add_argument(
        "--create-missing-categories",
        action="store_true",
        help="Auto-create CSICategory rows in the project for any unseen category codes.",
    )
    parser.add_argument(
        "--auto-resolve-identical",
        action="store_true",
        help="Automatically resolve sentences where all candidate csi_items are identical.",
    )
    args = parser.parse_args()
    asyncio.run(
        _run_import(
            project_id=args.project_id,
            sources=args.source,
            create_missing_categories=args.create_missing_categories,
            auto_resolve_identical=args.auto_resolve_identical,
        )
    )


if __name__ == "__main__":
    main()
