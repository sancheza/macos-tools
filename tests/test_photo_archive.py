"""test_photo_archive.py

Tests for core.photo_archive. No real osxphotos, Photos or NAS is used.
"""

import json
import subprocess
from pathlib import Path

import pytest

from core import photo_archive as pa


class FakeResult:
    """Stands in for subprocess.CompletedProcess."""

    def __init__(self, stdout="", returncode=0, stderr=""):
        self.stdout = stdout
        self.returncode = returncode
        self.stderr = stderr


class FakePhotos:
    """Fake osxphotos: holds a library, exports by copying, keeps an album.

    Attributes:
        corrupt: UUIDs whose copy is written with wrong bytes.
        drop: UUIDs that are silently not exported.
        album: Set of UUIDs currently in the album.
        album_add_works: When False, add-to-album does nothing.
    """

    def __init__(self, records, dest):
        self.records = records
        self.dest = dest
        self.corrupt = set()
        self.drop = set()
        self.album = set()
        self.album_add_works = True
        self.exported = {}
        self.calls = []

    def __call__(self, args, capture=True, timeout=None):
        self.calls.append(list(args))
        cmd = args[0]
        if cmd == "query" and "--add-to-album" in args:
            if self.album_add_works:
                path = Path(args[args.index("--uuid-from-file") + 1])
                self.album |= set(path.read_text().split())
            return FakeResult()
        if cmd == "query" and "--album" in args:
            return FakeResult(json.dumps([{"uuid": u} for u in self.album]))
        if cmd == "query":
            return FakeResult(json.dumps(self.records))
        if cmd == "export":
            return self._export(args)
        if cmd == "exportdb":
            uuid = args[args.index("--uuid-files") + 1]
            return FakeResult("".join(f"./{n}\n"
                                      for n in self.exported.get(uuid, [])))
        raise AssertionError(args)

    def _export(self, args):
        path = Path(args[args.index("--uuid-from-file") + 1])
        for uuid in path.read_text().split():
            if uuid in self.drop:
                continue
            record = next(r for r in self.records if r["uuid"] == uuid)
            if record.get("ismissing"):
                if "--download-missing" not in args or not record.get("cloud"):
                    continue
                record.update(path=record["cloud"], ismissing=False)
            for key in ("path", "path_edited", "path_live_photo"):
                if record.get(key):
                    source = Path(record[key])
                    name = f"{uuid[:4]}_{source.name}"
                    data = source.read_bytes()
                    if uuid in self.corrupt:
                        data = data[:-1] + b"X"
                    (self.dest / name).write_bytes(data)
                    self.exported.setdefault(uuid, []).append(name)
        report = Path(args[args.index("--report") + 1])
        report.write_text("[]")
        return FakeResult()


def make_record(tmp_path, uuid, content=b"photo-bytes", **extra):
    src = tmp_path / "library" / f"{uuid}.heic"
    src.parent.mkdir(exist_ok=True)
    src.write_bytes(content + uuid.encode())
    record = {"uuid": uuid, "original_filename": f"{uuid}.HEIC",
              "date": "2025-05-03T10:00:00", "path": str(src),
              "ismissing": False, "intrash": False, "shared": False,
              "syndicated": False, "hasadjustments": False,
              "live_photo": False, "has_raw": False}
    record.update(extra)
    return record


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(pa, "_sleep", lambda seconds: None)


@pytest.fixture
def dest(tmp_path):
    folder = tmp_path / "nas"
    folder.mkdir()
    return folder


def run_with(tmp_path, dest, records, **config):
    fake = FakePhotos(records, dest)
    tool = pa.Osxphotos(runner=fake)
    cfg = pa.Config(dest=dest, from_date="2025-05-03", to_date="2025-05-04",
                    **config)
    return fake, pa.run(cfg, tool)


def test_classify_skips_each_unsafe_case(tmp_path):
    base = make_record(tmp_path, "AAAA")
    cases = {
        "intrash": "Recently Deleted",
        "shared": "shared-album",
        "syndicated": "shared-album",
        "ismissing": "not on this Mac",
    }
    for key, text in cases.items():
        photo = pa.classify({**base, key: True})
        assert text in photo.skip_reason
    assert "edited" in pa.classify(
        {**base, "hasadjustments": True, "path_edited": None}).skip_reason
    assert "Live Photo" in pa.classify(
        {**base, "live_photo": True, "path_live_photo": None}).skip_reason
    assert "RAW" in pa.classify(
        {**base, "has_raw": True, "path_raw": None}).skip_reason
    assert "not found" in pa.classify(
        {**base, "path": str(tmp_path / "gone.heic")}).skip_reason
    assert pa.classify(base).skip_reason is None


def test_classify_collects_every_source(tmp_path):
    edited = tmp_path / "edited.jpg"
    edited.write_bytes(b"e")
    live = tmp_path / "live.mov"
    live.write_bytes(b"l")
    record = make_record(tmp_path, "BBBB", hasadjustments=True,
                         path_edited=str(edited), live_photo=True,
                         path_live_photo=str(live))
    assert len(pa.classify(record).sources) == 3


def test_success_copies_verifies_and_stages(tmp_path, dest):
    records = [make_record(tmp_path, "AAAA"), make_record(tmp_path, "BBBB")]
    fake, code = run_with(tmp_path, dest, records)
    assert code == pa.EXIT_OK
    assert fake.album == {"AAAA", "BBBB"}
    manifests = list((dest / pa.MANIFEST_DIR).glob("manifest-*.json"))
    assert len(manifests) == 1
    assert pa.audit(manifests[0]) == pa.EXIT_OK


def test_export_never_skips_edited_live_or_bursts(tmp_path, dest):
    fake, _ = run_with(tmp_path, dest, [make_record(tmp_path, "AAAA")])
    export = next(c for c in fake.calls if c[0] == "export")
    assert "--update" in export
    for flag in ("--skip-edited", "--skip-live", "--skip-bursts",
                 "--cleanup", "--exiftool", "--convert-to-jpeg"):
        assert flag not in export


def test_edited_and_live_components_must_all_be_copied(tmp_path, dest):
    edited = tmp_path / "library" / "e.jpg"
    edited.parent.mkdir(exist_ok=True)
    edited.write_bytes(b"edited")
    record = make_record(tmp_path, "AAAA", hasadjustments=True,
                         path_edited=str(edited))
    fake = FakePhotos([record], dest)
    original_export = fake._export

    def drop_edited(args):
        result = original_export(args)
        fake.exported["AAAA"] = fake.exported["AAAA"][:1]
        return result

    fake._export = drop_edited
    cfg = pa.Config(dest=dest, from_date="2025-05-03", to_date="2025-05-04")
    code = pa.run(cfg, pa.Osxphotos(runner=fake))
    assert code == pa.EXIT_UNVERIFIED
    assert fake.album == set()


def test_corrupt_copy_is_not_staged(tmp_path, dest):
    records = [make_record(tmp_path, "AAAA"), make_record(tmp_path, "BBBB")]
    fake = FakePhotos(records, dest)
    fake.corrupt.add("AAAA")
    cfg = pa.Config(dest=dest, from_date="2025-05-03", to_date="2025-05-04")
    code = pa.run(cfg, pa.Osxphotos(runner=fake))
    assert code == pa.EXIT_UNVERIFIED
    assert fake.album == {"BBBB"}


def test_silently_dropped_photo_is_not_staged(tmp_path, dest):
    records = [make_record(tmp_path, "AAAA"), make_record(tmp_path, "BBBB")]
    fake = FakePhotos(records, dest)
    fake.drop.add("BBBB")
    cfg = pa.Config(dest=dest, from_date="2025-05-03", to_date="2025-05-04")
    assert pa.run(cfg, pa.Osxphotos(runner=fake)) == pa.EXIT_UNVERIFIED
    assert fake.album == {"AAAA"}


def test_empty_copy_is_not_verified(tmp_path, dest):
    photo = pa.classify(make_record(tmp_path, "AAAA"))
    empty = dest / "empty.heic"
    empty.write_bytes(b"")
    verdict = pa.verify_photo(photo, [empty], [])
    assert not verdict.ok
    assert "empty" in verdict.problems[0]


def test_osxphotos_error_blocks_verification(tmp_path, dest):
    photo = pa.classify(make_record(tmp_path, "AAAA"))
    copy = dest / "a.heic"
    copy.write_bytes(photo.sources[0].read_bytes())
    assert pa.verify_photo(photo, [copy], []).ok
    assert not pa.verify_photo(photo, [copy], ["disk full"]).ok


def missing_record(tmp_path, uuid, downloadable=True):
    record = make_record(tmp_path, uuid)
    record.update(ismissing=True, original_filesize=100)
    if downloadable:
        record["cloud"] = record["path"]
    record["path"] = None
    return record


def test_missing_original_is_downloaded_then_archived(tmp_path, dest):
    records = [missing_record(tmp_path, "AAAA"), make_record(tmp_path, "BBBB")]
    fake, code = run_with(tmp_path, dest, records)
    assert code == pa.EXIT_OK
    assert fake.album == {"AAAA", "BBBB"}
    export = next(c for c in fake.calls if c[0] == "export")
    assert "--download-missing" in export and "--use-photokit" in export


def test_no_download_flag_skips_missing_photos(tmp_path, dest):
    records = [missing_record(tmp_path, "AAAA"), make_record(tmp_path, "BBBB")]
    fake, code = run_with(tmp_path, dest, records, download=False)
    assert code == pa.EXIT_OK
    assert fake.album == {"BBBB"}
    export = next(c for c in fake.calls if c[0] == "export")
    assert "--download-missing" not in export


def test_download_flags_absent_when_nothing_to_download(tmp_path, dest):
    fake, _ = run_with(tmp_path, dest, [make_record(tmp_path, "AAAA")])
    export = next(c for c in fake.calls if c[0] == "export")
    assert "--download-missing" not in export


def test_photo_that_cannot_be_downloaded_is_not_staged(tmp_path, dest):
    records = [missing_record(tmp_path, "AAAA", downloadable=False),
               make_record(tmp_path, "BBBB")]
    fake, code = run_with(tmp_path, dest, records)
    assert code == pa.EXIT_UNVERIFIED
    assert fake.album == {"BBBB"}


def test_shared_and_deleted_photos_are_never_staged(tmp_path, dest):
    records = [make_record(tmp_path, "AAAA", shared=True),
               make_record(tmp_path, "BBBB", intrash=True),
               make_record(tmp_path, "CCCC")]
    fake, code = run_with(tmp_path, dest, records)
    assert code == pa.EXIT_OK
    assert fake.album == {"CCCC"}


def test_not_enough_space_stops_before_copying(tmp_path, dest, monkeypatch):
    class Usage:
        free = 10
    monkeypatch.setattr(pa, "_disk_usage", lambda path: Usage())
    fake, code = run_with(tmp_path, dest, [missing_record(tmp_path, "AAAA")])
    assert code == pa.EXIT_ERROR
    assert not any(c[0] == "export" for c in fake.calls)


def test_empty_range_explains_and_suggests_dates(tmp_path, dest, capsys):
    other = make_record(tmp_path, "AAAA", date="2025-06-01T10:00:00")
    other["date"] = "2025-06-01T10:00:00"

    class Fake(FakePhotos):
        def __call__(self, args, capture=True, timeout=None):
            if args[0] == "query" and "--from-date" in args:
                return FakeResult("[]")
            return super().__call__(args, capture, timeout)

    fake = Fake([other], dest)
    cfg = pa.Config(dest=dest, from_date="2025-05-03", to_date="2025-05-04")
    assert pa.run(cfg, pa.Osxphotos(runner=fake)) == pa.EXIT_OK
    text = capsys.readouterr().out
    assert "No photos found" in text
    assert "2025-06-01" in text


def test_duplicate_content_blocks_staging(tmp_path, dest):
    a = make_record(tmp_path, "AAAA")
    b = make_record(tmp_path, "BBBB")
    Path(b["path"]).write_bytes(Path(a["path"]).read_bytes())
    fake, code = run_with(tmp_path, dest, [a, b])
    assert code == pa.EXIT_DUPLICATES
    assert fake.album == set()
    fake2, code2 = run_with(tmp_path, dest, [a, b], allow_duplicates=True)
    assert code2 == pa.EXIT_OK
    assert fake2.album == {"AAAA", "BBBB"}


def test_existing_identical_file_in_folder_is_a_duplicate(tmp_path, dest):
    a = make_record(tmp_path, "AAAA")
    (dest / "old_copy.heic").write_bytes(Path(a["path"]).read_bytes())
    fake, code = run_with(tmp_path, dest, [a])
    assert code == pa.EXIT_DUPLICATES
    assert fake.album == set()


def test_leftover_photos_in_album_stop_staging(tmp_path, dest):
    fake = FakePhotos([make_record(tmp_path, "AAAA")], dest)
    fake.album = {"OLD1"}
    cfg = pa.Config(dest=dest, from_date="2025-05-03", to_date="2025-05-04")
    assert pa.run(cfg, pa.Osxphotos(runner=fake)) == pa.EXIT_STAGING
    assert fake.album == {"OLD1"}


def test_failed_album_add_is_detected(tmp_path, dest):
    fake = FakePhotos([make_record(tmp_path, "AAAA")], dest)
    fake.album_add_works = False
    cfg = pa.Config(dest=dest, from_date="2025-05-03", to_date="2025-05-04")
    assert pa.run(cfg, pa.Osxphotos(runner=fake)) == pa.EXIT_STAGING


def test_dry_run_copies_and_changes_nothing(tmp_path, dest):
    fake, code = run_with(tmp_path, dest, [make_record(tmp_path, "AAAA")],
                          dry_run=True)
    assert code == pa.EXIT_OK
    assert not any(c[0] == "export" for c in fake.calls)
    assert fake.album == set()
    assert list(dest.iterdir()) == []


def test_no_stage_leaves_album_alone(tmp_path, dest):
    fake, code = run_with(tmp_path, dest, [make_record(tmp_path, "AAAA")],
                          stage=False)
    assert code == pa.EXIT_OK
    assert fake.album == set()


def test_missing_destination_is_an_error_and_not_created(tmp_path):
    missing = tmp_path / "not_mounted"
    fake = FakePhotos([], missing)
    cfg = pa.Config(dest=missing, from_date="a", to_date="b")
    assert pa.run(cfg, pa.Osxphotos(runner=fake)) == pa.EXIT_ERROR
    assert not missing.exists()


def test_audit_detects_changed_and_missing_files(tmp_path, dest):
    fake, _ = run_with(tmp_path, dest, [make_record(tmp_path, "AAAA"),
                                        make_record(tmp_path, "BBBB")])
    manifest = next((dest / pa.MANIFEST_DIR).glob("manifest-*.json"))
    files = sorted(p for p in dest.iterdir() if p.is_file()
                   and not p.name.startswith("."))
    files[0].write_bytes(b"changed")
    files[1].unlink()
    assert pa.audit(manifest) == pa.EXIT_ERROR


def test_download_timeout_is_bounded_and_not_fatal(tmp_path, dest):
    records = [missing_record(tmp_path, "AAAA"), make_record(tmp_path, "BBBB")]
    fake = FakePhotos(records, dest)
    original = fake.__call__

    def timing_out(args, capture=True, timeout=None):
        if args[0] == "export":
            assert timeout == 5
            raise subprocess.TimeoutExpired("osxphotos", timeout)
        return original(args, capture=capture, timeout=timeout)

    cfg = pa.Config(dest=dest, from_date="2025-05-03", to_date="2025-05-04",
                    download_timeout=5)
    code = pa.run(cfg, pa.Osxphotos(runner=timing_out))
    assert code == pa.EXIT_UNVERIFIED
    assert fake.album == set()


def test_query_failure_raises(tmp_path):
    def failing(args, capture=True, timeout=None):
        return FakeResult(returncode=1, stderr="boom")

    with pytest.raises(RuntimeError):
        pa.Osxphotos(runner=failing).query([])


def test_add_to_album_uses_quiet_and_never_count(tmp_path):
    seen = []

    def runner(args, capture=True, timeout=None):
        seen.append(args)
        return FakeResult()

    pa.Osxphotos(runner=runner).add_to_album(tmp_path / "u.txt", "A")
    assert "--add-to-album" in seen[0] and "--quiet" in seen[0]
    assert "--count" not in seen[0]


def test_uuid_files_ignores_not_found_message(tmp_path):
    def runner(args, capture=True, timeout=None):
        return FakeResult("UUID 'X' not found in export database\n")

    assert pa.Osxphotos(runner=runner).uuid_files(tmp_path, "X") == []


def test_uuid_files_resolves_relative_paths(tmp_path):
    def runner(args, capture=True, timeout=None):
        return FakeResult("./2025/2025-05-03/IMG_1.HEIC\n")

    files = pa.Osxphotos(runner=runner).uuid_files(tmp_path, "X")
    assert files == [(tmp_path / "2025/2025-05-03/IMG_1.HEIC").resolve()]
