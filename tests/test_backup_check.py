"""The daily backup check (.github/scripts/backup_check.py): what must raise an alert and what must not."""

import importlib.util
import io
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

_PATH = Path(__file__).resolve().parents[1] / ".github/scripts/backup_check.py"
_spec = importlib.util.spec_from_file_location("backup_check", _PATH)
backup_check = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(backup_check)

NOW = datetime(2027, 1, 6, 8, 23, tzinfo=UTC)  # a Wednesday
GB = 10**9


class FakeS3:
    def __init__(self, backups, wal_age=1, unfinished=0):
        """backups: (id, status, age in hours, size)"""
        self.info = {}
        self.objects = [
            self._object("pg-prod/helvex-pg/wals/0000000400000414/A.gz", wal_age, GB)
        ]
        # Another folder must never count as a fresh backup.
        self.objects.append(
            self._object("pg-prod/helvex-pg-old/base/20270106T020000/backup.info", 1, 1)
        )
        for name, status, age, size in backups:
            key = f"pg-prod/helvex-pg/base/{name}/"
            self.objects.append(self._object(key + "data.tar.gz", age, size))
            self.objects.append(self._object(key + "backup.info", age, 1))
            self.info[key + "backup.info"] = f"backup_name=x\nstatus={status}\n"
        self.parts = [{"Size": unfinished}]

    @staticmethod
    def _object(key, age, size):
        return {"Key": key, "Size": size, "LastModified": NOW - timedelta(hours=age)}

    def get_object(self, Bucket, Key):
        return {"Body": io.BytesIO(self.info[Key].encode())}

    def get_paginator(self, operation):
        pages = {
            "list_objects_v2": [{"Contents": [o]} for o in self.objects] + [{}],
            "list_multipart_uploads": [{"Uploads": [{"Key": "k", "UploadId": "u"}]}],
            "list_parts": [{"Parts": self.parts}],
        }[operation]
        return type("Paginator", (), {"paginate": staticmethod(lambda **_: pages)})


SATURDAY = ("20270102T020000", "DONE", 99, 40 * GB)
TUESDAY = ("20270105T020000", "DONE", 27, 40 * GB)


@pytest.mark.parametrize(
    ("s3", "expected"),
    [
        (FakeS3([SATURDAY, TUESDAY]), []),
        (FakeS3([SATURDAY]), ["newest full backup is 99 hours old"]),
        (FakeS3([]), ["newest full backup: none found"]),
        (
            FakeS3([TUESDAY, ("20270106T020000", "FAILED", 3, 0)]),
            ["the latest full backup failed"],
        ),
        (FakeS3([("20270104T020000", "FAILED", 51, 0), TUESDAY]), []),
        (FakeS3([TUESDAY], wal_age=27), ["newest saved change (WAL) is 27 hours old"]),
        (FakeS3([TUESDAY], unfinished=760 * GB), ["the bucket holds 801 GB"]),
    ],
)
def test_bucket(s3, expected):
    problems = backup_check.check_bucket(s3, "helvex-pg", NOW)
    assert len(problems) == len(expected)
    assert all(found.startswith(start) for found, start in zip(problems, expected))


@pytest.mark.parametrize(
    ("listing", "count"),
    [
        ("helvex-20261227T100001Z.dump\nhelvex-20270103T100002Z.dump\n", 0),
        ("./helvex-20270103T100002Z.dump\r\n", 0),
        ("helvex-20261227T100001Z.dump\n", 1),
        ("helvex-20270103T100002Z.dump.partial\n", 1),
        ("", 1),
    ],
)
def test_dump(listing, count):
    assert len(backup_check.check_dump(listing, NOW)) == count


def test_folder_comes_from_the_real_prod_yaml():
    assert backup_check.backup_folder(
        backup_check.PROD_YAML.read_text(encoding="utf-8")
    ).startswith("helvex-pg")
