"""`just evals-sync` (AI.md 13): sync evals/data with `evals/data/` in the bucket that `SP_S3_*`
names. Point those at the private R2 bucket to back the files up. Missing files are copied both
ways; nothing is deleted, and a file that differs on the two sides is reported and left alone."""

import hashlib
import sys
from pathlib import Path
from typing import Any

from studypilot.core.config import get_settings
from studypilot.storage.base import check_key
from studypilot.storage.s3 import S3Storage

DATA = Path(__file__).parent / "data"
PREFIX = "evals/data/"


def _md5(path: Path) -> str:
    return hashlib.md5(path.read_bytes(), usedforsecurity=False).hexdigest()


def sync(client: Any, bucket: str, root: Path = DATA) -> dict[str, list[str]]:
    """Upload local-only files, download remote-only ones and list the ones that differ. The
    comparison uses the ETag, which is the MD5 for single-part uploads like these."""
    remote: dict[str, str] = {}
    for page in client.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=PREFIX):
        for obj in page.get("Contents", []):
            remote[check_key(obj["Key"]).removeprefix(PREFIX)] = obj["ETag"].strip('"')
    local = {
        p.relative_to(root).as_posix(): p
        for p in root.rglob("*")
        if p.is_file() and not any(part.startswith(".") for part in p.relative_to(root).parts)
    }
    result: dict[str, list[str]] = {"uploaded": [], "downloaded": [], "conflicts": []}
    for name, path in sorted(local.items()):
        if name not in remote:
            client.put_object(Bucket=bucket, Key=check_key(PREFIX + name), Body=path.read_bytes())
            result["uploaded"].append(name)
        elif _md5(path) != remote[name]:
            result["conflicts"].append(name)
    for name in sorted(remote.keys() - local.keys()):
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(client.get_object(Bucket=bucket, Key=PREFIX + name)["Body"].read())
        result["downloaded"].append(name)
    return result


def main() -> int:
    storage = S3Storage.from_settings(get_settings())
    DATA.mkdir(parents=True, exist_ok=True)
    result = sync(storage.client, storage.bucket)
    for action, names in result.items():
        for name in names:
            print(f"{action}: {name}")
    if result["conflicts"]:
        print("Conflicting files differ on the two sides. Keep one copy, then sync again.")
        return 1
    print(f"In sync with {PREFIX} in {storage.bucket}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
