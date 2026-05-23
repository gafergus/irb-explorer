from pathlib import Path

from config import get_settings


def originals_dir(submission_id: str) -> Path:
    base = get_settings().storage_dir / "originals" / submission_id
    base.mkdir(parents=True, exist_ok=True)
    return base


def parsed_dir(submission_id: str) -> Path:
    base = get_settings().storage_dir / "parsed" / submission_id
    base.mkdir(parents=True, exist_ok=True)
    return base


def write_original(submission_id: str, filename: str, data: bytes) -> Path:
    """Persist uploaded bytes. Phase 1: plain on-disk. Phase 10 swap point for
    encrypted-at-rest + S3."""
    target = originals_dir(submission_id) / filename
    target.write_bytes(data)
    return target


def parsed_path_for(submission_id: str, document_id: str) -> Path:
    return parsed_dir(submission_id) / f"{document_id}.json"


def deidentified_dir(submission_id: str) -> Path:
    base = get_settings().storage_dir / "deidentified" / submission_id
    base.mkdir(parents=True, exist_ok=True)
    return base


def deidentified_path_for(submission_id: str, document_id: str) -> Path:
    return deidentified_dir(submission_id) / f"{document_id}.json"
