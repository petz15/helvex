"""Daily check that the database backups are fresh and the bucket is not filling up.

Usage: backup_check.py bucket           (needs AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY)
       backup_check.py dump < listing   (file names in the Storage Box folder)

Exits 1 when something is wrong, so the scheduled workflow fails and GitHub sends an email.
The logs are public: print ages and sizes only, never file contents or host names.
"""

import re
import sys
from datetime import UTC, datetime
from pathlib import Path

BUCKET = "helvex-backups"
ENDPOINT = "https://nbg1.your-objectstorage.com"
PROD_YAML = Path(__file__).resolve().parents[2] / "infra/environments/prod.yaml"

MAX_BACKUP_HOURS = 98  # full backups finish about 05:00 UTC on Tuesday and Saturday
MAX_WAL_HOURS = 26  # nightly jobs change the database every day
MAX_BUCKET_GB = 800  # about 1 TB is included in Hetzner's price
MAX_DUMP_HOURS = 180  # the dump starts Sunday 10:00 UTC


def hours_since(moment: datetime, now: datetime) -> int:
    return int((now - moment).total_seconds() // 3600)


def check_age(
    label: str, newest: datetime | None, limit: int, now: datetime
) -> list[str]:
    if newest is None:
        return [f"{label}: none found"]
    age = hours_since(newest, now)
    print(f"{label}: {age} hours old (limit {limit})")
    return [f"{label} is {age} hours old, the limit is {limit}"] if age > limit else []


def check_bucket(s3, folder: str, now: datetime) -> list[str]:
    def pages(operation: str, **kwargs):
        return s3.get_paginator(operation).paginate(Bucket=BUCKET, **kwargs)

    total, newest_wal, infos = 0, None, {}
    base, wals = f"pg-prod/{folder}/base/", f"pg-prod/{folder}/wals/"
    for page in pages("list_objects_v2"):
        for item in page.get("Contents", []):
            key, modified = item["Key"], item["LastModified"]
            total += item["Size"]
            if key.startswith(wals):
                newest_wal = max(newest_wal or modified, modified)
            elif key.startswith(base) and key.endswith("/backup.info"):
                infos[key] = modified

    problems, newest_backup = [], None
    for attempt, key in enumerate(sorted(infos, reverse=True)):
        body = (
            s3.get_object(Bucket=BUCKET, Key=key)["Body"]
            .read()
            .decode("utf-8", "replace")
        )
        if "status=DONE" in body.splitlines():
            newest_backup = infos[key]
            break
        if attempt == 0:
            problems.append("the latest full backup failed")

    # Uploads that never finished use space but do not show up in a normal listing.
    hidden = 0
    for page in pages("list_multipart_uploads"):
        for upload in page.get("Uploads", []):
            parts = pages("list_parts", Key=upload["Key"], UploadId=upload["UploadId"])
            hidden += sum(part["Size"] for p in parts for part in p.get("Parts", []))

    size = (total + hidden) / 1e9
    print(
        f"bucket: {size:.0f} GB, {hidden / 1e9:.0f} GB of it unfinished uploads (limit {MAX_BUCKET_GB})"
    )
    if size > MAX_BUCKET_GB:
        problems.append(f"the bucket holds {size:.0f} GB, the limit is {MAX_BUCKET_GB}")
    problems += check_age("newest full backup", newest_backup, MAX_BACKUP_HOURS, now)
    problems += check_age("newest saved change (WAL)", newest_wal, MAX_WAL_HOURS, now)
    return problems


def check_dump(listing: str, now: datetime) -> list[str]:
    stamps = re.findall(r"helvex-(\d{8}T\d{6})Z\.dump\s*$", listing, re.MULTILINE)
    newest = (
        datetime.strptime(max(stamps), "%Y%m%dT%H%M%S").replace(tzinfo=UTC)
        if stamps
        else None
    )
    return check_age("newest weekly dump", newest, MAX_DUMP_HOURS, now)


def backup_folder(text: str) -> str:
    match = re.search(r'^  backupServerName: "([^"]+)"', text, re.MULTILINE)
    if not match:
        raise SystemExit("backupServerName not found in prod.yaml")
    return match.group(1)


def main(mode: str) -> int:
    now = datetime.now(UTC)
    if mode == "dump":
        problems = check_dump(sys.stdin.read(), now)
    else:
        import boto3

        s3 = boto3.client("s3", endpoint_url=ENDPOINT)
        problems = check_bucket(
            s3, backup_folder(PROD_YAML.read_text(encoding="utf-8")), now
        )
    for problem in problems:
        print(f"::error::{problem}. See RUNBOOK.md section 3.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
