import mimetypes
import os
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import boto3
from botocore.config import Config
from dotenv import load_dotenv

import hashlib
from botocore.exceptions import ClientError

load_dotenv()

ACCOUNT_ID = os.environ["R2_ACCOUNT_ID"]
ACCESS_KEY_ID = os.environ["R2_ACCESS_KEY_ID"]
SECRET_ACCESS_KEY = os.environ["R2_SECRET_ACCESS_KEY"]
BUCKET_NAME = "vocab-data"
BUCKET_FOLDER = "chinese/no7z"
LOCAL_DIR = Path("./etl/chinese/no7z/data/output")
WORKERS = 32
HASH_WORKERS = 16
AUDIO_FOLDER = "audio"

CACHE_IMMUTABLE = "public, max-age=31536000, immutable"
CACHE_SHORT = "public, max-age=60"
HASHED_NAME = re.compile(r"^[0-9a-f]{64}\.[a-z0-9]+$")


def is_hashed_name(name: str) -> bool:
    return bool(HASHED_NAME.match(name))


def cache_control_for(name: str) -> str:
    return CACHE_IMMUTABLE if is_hashed_name(name) else CACHE_SHORT


def content_type_for(name: str) -> str:
    return mimetypes.guess_type(name)[0] or "application/octet-stream"

def sha256_file(file_path: Path) -> str:
    """Calculate SHA-256 without loading the entire file into memory."""
    digest = hashlib.sha256()

    with file_path.open("rb") as f:
        for chunk in iter(lambda: f.read(8 * 1024 * 1024), b""):
            digest.update(chunk)

    return digest.hexdigest()


def get_remote_sha256(s3, key: str) -> str | None:
    """Read the SHA-256 fingerprint stored in the remote object's metadata."""
    try:
        response = s3.head_object(
            Bucket=BUCKET_NAME,
            Key=key,
        )
        return response.get("Metadata", {}).get("source-sha256")

    except ClientError as exc:
        error = exc.response.get("Error", {}).get("Code", "")
        status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode")

        if error in ("404", "NoSuchKey", "NotFound") or status == 404:
            return None

        raise


def check_audio_file(s3, file_path: Path, key: str, remote_exists: bool):
    """Hash a local audio file and compare it with R2 metadata."""

    local_hash = sha256_file(file_path)

    remote_hash = (
        get_remote_sha256(s3, key)
        if remote_exists
        else None
    )

    if remote_hash == local_hash:
        return None

    return (
        file_path,
        key,
        {"source-sha256": local_hash},
    )


def list_existing(s3) -> set[str]:
    existing = set()
    paginator = s3.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=BUCKET_NAME, Prefix=f"{BUCKET_FOLDER}/"):
        for obj in page.get("Contents", []):
            existing.add(obj["Key"])
    return existing


def upload_one(s3, file_path: Path, key: str, metadata=None):
    extra_args = {
        "CacheControl": cache_control_for(file_path.name),
        "ContentType": content_type_for(file_path.name),
    }

    if metadata:
        extra_args["Metadata"] = metadata

    s3.upload_file(
        str(file_path), 
        BUCKET_NAME, 
        key,
        ExtraArgs=extra_args,
    )
    return key


def delete_leftovers(s3, existing: set[str], keep_keys: set[str]):
    if not keep_keys:
        print("Nothing was uploaded or kept, refusing to delete anything.")
        return
    to_delete = sorted(existing - keep_keys)
    for i in range(0, len(to_delete), 1000):
        batch = to_delete[i:i + 1000]
        s3.delete_objects(
            Bucket=BUCKET_NAME,
            Delete={"Objects": [{"Key": k} for k in batch], "Quiet": True},
        )
    print(f"Deleted {len(to_delete)} leftover object(s).")


def upload_to_cloudflare():
    s3 = boto3.client(
        "s3",
        endpoint_url=f"https://{ACCOUNT_ID}.r2.cloudflarestorage.com",
        aws_access_key_id=ACCESS_KEY_ID,
        aws_secret_access_key=SECRET_ACCESS_KEY,
        region_name="auto",
        config=Config(
            request_checksum_calculation="when_required",
            response_checksum_validation="when_required",
            max_pool_connections=max(WORKERS, HASH_WORKERS),
            retries={"max_attempts": 5, "mode": "adaptive"},
        ),
    )

    existing = list_existing(s3)  # ~10 requests instead of 10,000
    keep_keys: set[str] = set()
    jobs = []
    audio_checks = []

    for i, file_path in enumerate(LOCAL_DIR.rglob("*")):
        if not file_path.is_file():
            continue

        relative_path = file_path.relative_to(LOCAL_DIR)
        key = f"{BUCKET_FOLDER}/{relative_path.as_posix()}"

        keep_keys.add(key)

        # Rule 1: Hashed files are immutable.
        if is_hashed_name(file_path.name):
            if key not in existing:
                jobs.append((file_path, key, None))
            continue

        # Rule 2: Non-hashed files inside audio/.
        is_audio = relative_path.parts[0] == AUDIO_FOLDER

        if is_audio:
            audio_checks.append((
                file_path,
                key,
                key in existing,
            ))
            continue
        
        # Metadata files always get re-uploaded; hashed files only if missing.
        jobs.append((file_path, key, None))

    # Hash and check audio files in parallel.
    with ThreadPoolExecutor(max_workers=HASH_WORKERS) as pool:
        futures = [
            pool.submit(check_audio_file, s3, path, key, remote_exists)
            for path, key, remote_exists in audio_checks
        ]

        for n, future in enumerate(as_completed(futures), 1):
            result = future.result()

            if result is not None:
                jobs.append(result)

            if n % 500 == 0:
                print(f"Checked {n}/{len(audio_checks)} audio files")

    print(f"{len(keep_keys)} local files, {len(jobs)} to upload, "
          f"{len(keep_keys) - len(jobs)} skipped.")

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        futures = [
            pool.submit(upload_one, s3, p, k, metadata)
            for p, k, metadata in jobs
        ]
        for n, fut in enumerate(as_completed(futures), 1):
            fut.result()  # re-raises any upload error
            if n % 100 == 0:
                print(f"Uploaded {n}/{len(jobs)}")

    delete_leftovers(s3, existing, keep_keys)


if __name__ == "__main__":
    upload_to_cloudflare()