"""`just evals-sync` against MinIO (P0-16): copies both ways, never overwrites, never deletes."""

from pathlib import Path

from evals.sync import PREFIX, sync
from studypilot.storage.s3 import S3Storage


def test_sync_copies_missing_files_both_ways_and_reports_conflicts(
    minio: S3Storage, tmp_path: Path
) -> None:
    (tmp_path / "deadline_extraction").mkdir()
    (tmp_path / "deadline_extraction" / "outline.png").write_bytes(b"local")
    (tmp_path / "same.txt").write_bytes(b"same")
    (tmp_path / "differs.txt").write_bytes(b"mine")
    (tmp_path / ".DS_Store").write_bytes(b"junk")
    for name, body in [("remote/r.pdf", b"remote"), ("same.txt", b"same"), ("differs.txt", b"x")]:
        minio.client.put_object(Bucket=minio.bucket, Key=PREFIX + name, Body=body)

    result = sync(minio.client, minio.bucket, tmp_path)
    assert result == {
        "uploaded": ["deadline_extraction/outline.png"],
        "downloaded": ["remote/r.pdf"],
        "conflicts": ["differs.txt"],
    }
    assert (tmp_path / "remote" / "r.pdf").read_bytes() == b"remote"
    assert (tmp_path / "differs.txt").read_bytes() == b"mine"
    uploaded = minio.client.get_object(
        Bucket=minio.bucket, Key=PREFIX + "deadline_extraction/outline.png"
    )
    assert uploaded["Body"].read() == b"local"
    assert sync(minio.client, minio.bucket, tmp_path)["uploaded"] == []
