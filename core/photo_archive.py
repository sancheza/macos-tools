"""photo_archive.py

Copies photos from an Apple Photos library (iCloud Photos) to a folder,
proves each copy is complete, and puts only the proven photos in a Photos
album so they can be deleted by hand.

The module never deletes anything. Deleting is done by the user in Photos.

Originals that are only in iCloud are downloaded automatically (through
Photos, using PhotoKit) as part of the copy.

A photo is "verified" only when all of the following hold:
    * every file Photos holds for it (original, edited version, Live Photo
      video, RAW) is on this Mac after the download and was copied;
    * every copied file exists, is not empty, and has the same SHA-256 as
      its source file in the Photos library;
    * osxphotos reported no error for it.

Photos that are shared or are in Recently Deleted are skipped and never put
in the album, as is any photo whose original could not be downloaded.
"""

import collections
import dataclasses
import datetime
import hashlib
import json
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Callable, Optional

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_DUPLICATES = 3
EXIT_UNVERIFIED = 4
EXIT_STAGING = 5

DEFAULT_DIRECTORY = "{created.year}/{created.year}-{created.mm}-{created.dd}"
DEFAULT_ALBUM = "Ready to Delete"
MANIFEST_DIR = ".icloud_photo_archive"
EXPORT_DB = ".osxphotos_export.db"
_CHUNK = 1024 * 1024
SPACE_MARGIN = 1.2
_disk_usage = shutil.disk_usage
STAGE_CHECKS = 10
STAGE_WAIT = 3
_sleep = time.sleep


def sha256_file(path: Path) -> str:
    """Returns the SHA-256 hex digest of a file, read in chunks."""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(_CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


@dataclasses.dataclass
class Photo:
    """One photo from the Photos library.

    Attributes:
        uuid: Photos identifier.
        name: Original file name.
        date: Date the photo was taken, as text.
        sources: Local files Photos holds for the photo that must be copied.
        skip_reason: Why the photo cannot be archived now; None if it can.
        needs_download: True when only a file missing from this Mac stops
            the photo; Photos can download it from iCloud.
        size: Size of the original in bytes, as Photos records it.
    """

    uuid: str
    name: str
    date: str
    sources: list = dataclasses.field(default_factory=list)
    skip_reason: Optional[str] = None
    needs_download: bool = False
    size: int = 0


def classify(record: dict) -> Photo:
    """Decides whether a photo can be archived, from an osxphotos record.

    Args:
        record: One item of `osxphotos query --json`.

    Returns:
        A Photo; skip_reason is set when it cannot be archived.
    """
    photo = Photo(uuid=record["uuid"],
                  name=record.get("original_filename") or "",
                  date=str(record.get("date") or ""),
                  size=int(record.get("original_filesize") or 0))
    if record.get("intrash"):
        photo.skip_reason = "in Recently Deleted"
        return photo
    if record.get("shared") or record.get("syndicated"):
        photo.skip_reason = ("shared-album or Shared with You item, not a "
                             "library original")
        return photo
    if record.get("ismissing") or not record.get("path"):
        photo.skip_reason = "original is not on this Mac"
        photo.needs_download = True
        return photo
    if record.get("hasadjustments") and not record.get("path_edited"):
        photo.skip_reason = "edited version is not on this Mac"
        photo.needs_download = True
        return photo
    if record.get("live_photo") and not record.get("path_live_photo"):
        photo.skip_reason = "Live Photo video is not on this Mac"
        photo.needs_download = True
        return photo
    if record.get("has_raw") and not record.get("path_raw"):
        photo.skip_reason = "RAW file is not on this Mac"
        photo.needs_download = True
        return photo
    for key in ("path", "path_edited", "path_live_photo",
                "path_edited_live_photo", "path_raw"):
        value = record.get(key)
        if value:
            photo.sources.append(Path(value))
    for source in photo.sources:
        if not source.is_file():
            photo.skip_reason = f"source file not found: {source}"
            photo.needs_download = True
            break
    return photo


class Osxphotos:
    """Runs the osxphotos command-line tool.

    Tests replace `runner` with a fake.
    """

    def __init__(self, library: Optional[str] = None,
                 runner: Optional[Callable] = None) -> None:
        self.library = library
        self.runner = runner or self._run

    @staticmethod
    def _run(args: list, capture: bool = True,
             timeout: Optional[int] = None):
        return subprocess.run(["osxphotos", *args], capture_output=capture,
                              text=True, check=False, timeout=timeout)

    def _lib(self) -> list:
        return ["--library", self.library] if self.library else []

    def query(self, args: list) -> list:
        """Returns the records of `osxphotos query --json` as a list."""
        result = self.runner(["query", "--json", *self._lib(), *args])
        if result.returncode != 0:
            raise RuntimeError(f"osxphotos query failed: {result.stderr}")
        text = result.stdout
        start = text.find("[")
        if start < 0:
            return []
        return json.loads(text[start:])

    def export(self, args: list, timeout: Optional[int] = None) -> int:
        """Runs `osxphotos export`, showing its progress; returns its status.

        A timeout stops osxphotos and returns -1.
        """
        try:
            result = self.runner(["export", *self._lib(), *args],
                                 capture=False, timeout=timeout)
        except subprocess.TimeoutExpired:
            return -1
        return result.returncode

    def uuid_files(self, dest: Path, uuid: str) -> list:
        """Returns the files the export database lists for a photo."""
        db_path = dest / EXPORT_DB
        result = self.runner(["exportdb", str(db_path), "--uuid-files", uuid])
        if result.returncode != 0:
            return []
        files = []
        for line in result.stdout.splitlines():
            line = line.strip()
            if line.startswith("./") or line.startswith("/"):
                files.append((dest / line).resolve())
        return files

    def album_uuids(self, album: str) -> set:
        """Returns the UUIDs of the photos in an album (empty if none)."""
        return {item["uuid"] for item in self.query(["--album", album])}

    def add_to_album(self, uuids_file: Path, album: str) -> None:
        """Adds the photos listed in a UUID file to an album in Photos."""
        result = self.runner(["query", *self._lib(),
                              "--uuid-from-file", str(uuids_file),
                              "--add-to-album", album, "--quiet"])
        if result.returncode != 0:
            raise RuntimeError(f"adding to album failed: {result.stderr}")


@dataclasses.dataclass
class Verdict:
    """Result of checking one photo's copies.

    Attributes:
        ok: True when every source file has a matching copy.
        problems: Reasons the check failed.
        files: Copies as dicts with path, size and sha256.
    """

    ok: bool
    problems: list
    files: list


def verify_photo(photo: Photo, dest_files: list,
                 report_errors: list) -> Verdict:
    """Checks that every source file of a photo has a byte-identical copy.

    Args:
        photo: The photo, with its source files.
        dest_files: Files the export database lists for the photo.
        report_errors: Error messages osxphotos reported for the photo.

    Returns:
        A Verdict.
    """
    problems = [f"osxphotos error: {text}" for text in report_errors]
    files = []
    for path in dest_files:
        if not path.is_file():
            problems.append(f"copy not found: {path}")
            continue
        size = path.stat().st_size
        if size == 0:
            problems.append(f"copy is empty: {path}")
            continue
        files.append({"path": str(path), "size": size,
                      "sha256": sha256_file(path)})
    if not dest_files:
        problems.append("no copy recorded in the export database")
    available = collections.Counter(item["sha256"] for item in files)
    for source in photo.sources:
        digest = sha256_file(source)
        if available[digest] > 0:
            available[digest] -= 1
        else:
            problems.append(f"no identical copy of {source.name}")
    return Verdict(ok=not problems, problems=problems, files=files)


def find_duplicates(verified: dict) -> list:
    """Finds byte-identical copies in different files.

    Args:
        verified: Maps UUID to Verdict, for the photos of this run.

    Returns:
        A list of groups; each group lists paths with identical content.
    """
    by_hash = collections.defaultdict(set)
    for verdict in verified.values():
        for item in verdict.files:
            by_hash[item["sha256"]].add(item["path"])
    return [sorted(paths) for paths in by_hash.values() if len(paths) > 1]


def find_neighbour_duplicates(verified: dict) -> list:
    """Finds files already in the destination folders that match new copies.

    Only files with the same size as a new copy are read.

    Args:
        verified: Maps UUID to Verdict, for the photos of this run.

    Returns:
        A list of groups: the new copy first, then the existing file.
    """
    new_paths = {item["path"]: item for v in verified.values()
                 for item in v.files}
    sizes = {item["size"] for item in new_paths.values()}
    folders = {Path(path).parent for path in new_paths}
    groups = []
    for folder in sorted(folders):
        for other in sorted(folder.iterdir()):
            if (not other.is_file() or other.name.startswith(".")
                    or str(other.resolve()) in new_paths
                    or other.stat().st_size not in sizes):
                continue
            digest = sha256_file(other)
            for path, item in new_paths.items():
                if item["sha256"] == digest and Path(path).parent == folder:
                    groups.append([path, str(other)])
    return groups


@dataclasses.dataclass
class Config:
    """Settings for one run."""

    dest: Path
    from_date: str
    to_date: str
    directory: str = DEFAULT_DIRECTORY
    album: str = DEFAULT_ALBUM
    library: Optional[str] = None
    dry_run: bool = False
    stage: bool = True
    download: bool = True
    download_timeout: int = 3600
    allow_duplicates: bool = False


def _say(text: str = "") -> None:
    print(text, flush=True)


def _write_lines(path: Path, lines: list) -> None:
    path.write_text("".join(f"{line}\n" for line in lines))


def _report_errors(report_path: Path) -> dict:
    """Returns UUID -> list of error messages from an osxphotos JSON report."""
    errors = collections.defaultdict(list)
    if not report_path.is_file() or report_path.stat().st_size == 0:
        return errors
    for entry in json.loads(report_path.read_text()):
        if entry.get("error"):
            errors[entry.get("uuid", "")].append(str(entry["error"]))
        elif entry.get("missing"):
            errors[entry.get("uuid", "")].append("source reported missing")
    return errors


def _query_args(config: Config) -> list:
    return ["--from-date", config.from_date, "--to-date", config.to_date]


def _export_args(config: Config, uuid_file: Path, report: Path,
                 download: bool) -> list:
    args = [str(config.dest), "--uuid-from-file", str(uuid_file),
            "--directory", config.directory, "--update",
            "--report", str(report)]
    if download:
        args += ["--download-missing", "--use-photokit"]
    return args


def run(config: Config, tool: Osxphotos) -> int:
    """Copies, verifies and stages photos for one date range.

    Args:
        config: Settings for the run.
        tool: The osxphotos wrapper.

    Returns:
        An exit status (EXIT_* constants).
    """
    with tempfile.TemporaryDirectory(prefix="photo_archive_") as folder:
        return _run(config, tool, Path(folder))


def _run(config: Config, tool: Osxphotos, work: Path) -> int:
    if not config.dest.is_dir():
        _say(f"error: destination folder not found: {config.dest}. "
             "Mount the share first; the folder is not created.")
        return EXIT_ERROR
    photos = [classify(record) for record in tool.query(_query_args(config))]
    if not photos:
        _explain_empty_range(config, tool)
        return EXIT_OK
    ready = [p for p in photos if p.skip_reason is None]
    to_download = [p for p in photos if p.needs_download and config.download]
    candidates = ready + to_download
    skipped = [p for p in photos if p not in candidates]
    _summary_before(photos, ready, to_download, skipped)
    if config.dry_run:
        _say("Dry run: nothing was copied and no album was changed.")
        return EXIT_OK
    if not candidates:
        _say("Nothing to archive.")
        return EXIT_OK
    problem = _check_space(config, candidates, to_download)
    if problem:
        _say(f"error: {problem}")
        return EXIT_ERROR

    uuid_file = work / "uuids.txt"
    _write_lines(uuid_file, [p.uuid for p in candidates])
    report = work / "report.json"
    if to_download:
        _say(f"Copying {len(candidates)} photos; downloading "
             f"{len(to_download)} from iCloud first (stops after "
             f"{config.download_timeout} seconds)...")
    status = tool.export(
        _export_args(config, uuid_file, report, bool(to_download)),
        timeout=config.download_timeout if to_download else None)
    if status != 0:
        _say(f"warning: osxphotos export ended with status {status}; "
             "every photo is still checked below.")
    errors = _report_errors(report)

    fresh = {p.uuid: p for p in
             (classify(r) for r in tool.query(_query_args(config)))}
    verified, failed = {}, {}
    for photo in candidates:
        current = fresh.get(photo.uuid, photo)
        if current.skip_reason is not None:
            verdict = Verdict(ok=False, files=[], problems=[
                f"the original could not be read: {current.skip_reason}"])
        else:
            files = tool.uuid_files(config.dest, photo.uuid)
            verdict = verify_photo(current, files,
                                   errors.get(photo.uuid, []))
        (verified if verdict.ok else failed)[photo.uuid] = verdict
    names = {p.uuid: p for p in candidates}
    _say(f"Verified byte-for-byte: {len(verified)} of {len(candidates)}.")
    for uuid, verdict in failed.items():
        _say(f"  NOT VERIFIED {names[uuid].name} ({uuid}): "
             + "; ".join(verdict.problems))

    duplicates = find_duplicates(verified)
    duplicates += find_neighbour_duplicates(verified)
    manifest = _write_manifest(config, names, verified, failed, skipped,
                               duplicates)
    _say(f"Manifest: {manifest}")
    if duplicates:
        _say(f"Duplicate files found: {len(duplicates)} groups.")
        for group in duplicates:
            _say("  identical: " + " | ".join(group))

    exit_code = EXIT_UNVERIFIED if failed else EXIT_OK
    if duplicates and not config.allow_duplicates:
        _say("Not staged: duplicates found. Review them, then rerun with "
             "--allow-duplicates to stage the verified photos anyway.")
        return EXIT_DUPLICATES
    if not config.stage or not verified:
        _say("Nothing staged." if verified else "No photo was verified.")
        return exit_code
    if not _stage(config, tool, set(verified), work):
        return EXIT_STAGING
    _say(f"Staged {len(verified)} photos in the album '{config.album}'.")
    _say("Next: in Photos, open the album, check it, press Cmd+A then "
         "Cmd+Delete. Keep Recently Deleted until the audit passes.")
    return exit_code


def _gb(size: float) -> str:
    """Formats a byte count as MB or GB."""
    if size < 1e9:
        return f"{size / 1e6:.1f} MB"
    return f"{size / 1e9:.1f} GB"


def _summary_before(photos: list, ready: list, to_download: list,
                    skipped: list) -> None:
    _say(f"Photos in range: {len(photos)}.")
    _say(f"  {len(ready)} ready to copy (originals are on this Mac)")
    if to_download:
        _say(f"  {len(to_download)} will be downloaded from iCloud first "
             f"(about {_gb(sum(p.size for p in to_download))})")
    reasons = collections.Counter(p.skip_reason for p in skipped)
    for reason, count in reasons.most_common():
        _say(f"  {count} will be skipped: {reason}")


def _check_space(config: Config, candidates: list,
                 to_download: list) -> Optional[str]:
    """Returns a problem text when a disk is too small, else None."""
    need_mac = sum(p.size for p in to_download) * SPACE_MARGIN
    need_nas = sum(p.size for p in candidates) * SPACE_MARGIN
    free_mac = _disk_usage(Path.home()).free
    free_nas = _disk_usage(config.dest).free
    if need_mac > free_mac:
        return (f"the downloads need about {_gb(need_mac)} on this Mac but "
                f"only {_gb(free_mac)} is free. Use a shorter date range.")
    if need_nas > free_nas:
        return (f"the copies need about {_gb(need_nas)} on the NAS but "
                f"only {_gb(free_nas)} is free.")
    return None


def _explain_empty_range(config: Config, tool: Osxphotos) -> None:
    _say(f"No photos found from {config.from_date} up to (not including) "
         f"{config.to_date}.")
    _say("Photos already deleted from Photos are not listed. Check the dates.")
    days = sorted({str(r.get("date", ""))[:10] for r in
                   tool.query([]) if r.get("date")})
    if not days:
        _say("The library holds no photos.")
        return
    _say(f"The library holds photos from {days[0]} to {days[-1]}.")
    try:
        target = datetime.date.fromisoformat(config.from_date[:10])
    except ValueError:
        return
    near = sorted(days, key=lambda d: abs(
        (datetime.date.fromisoformat(d) - target).days))[:5]
    _say("Nearest dates with photos: " + ", ".join(sorted(near)))


def _stage(config: Config, tool: Osxphotos, verified: set,
           work: Path) -> bool:
    leftovers = tool.album_uuids(config.album) - verified
    if leftovers:
        _say(f"Not staged: the album '{config.album}' already holds "
             f"{len(leftovers)} photos that were not verified in this run. "
             "Empty it or use --album with another name.")
        return False
    uuid_file = work / "stage_uuids.txt"
    _write_lines(uuid_file, sorted(verified))
    tool.add_to_album(uuid_file, config.album)
    now_in_album = set()
    for _ in range(STAGE_CHECKS):
        now_in_album = tool.album_uuids(config.album)
        if now_in_album == verified:
            break
        _sleep(STAGE_WAIT)
    if now_in_album != verified:
        _say("Staging check FAILED: the album does not hold exactly the "
             "verified photos. Do not delete from it.")
        return False
    return True


def _write_manifest(config: Config, names: dict, verified: dict,
                    failed: dict, skipped: list, duplicates: list) -> Path:
    folder = config.dest / MANIFEST_DIR
    folder.mkdir(exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    path = folder / f"manifest-{stamp}.json"
    data = {
        "created": datetime.datetime.now().isoformat(timespec="seconds"),
        "from_date": config.from_date,
        "to_date": config.to_date,
        "photos": [
            {"uuid": uuid, "name": names[uuid].name,
             "date": names[uuid].date, "files": verdict.files}
            for uuid, verdict in verified.items()],
        "not_verified": [
            {"uuid": uuid, "name": names[uuid].name,
             "problems": verdict.problems}
            for uuid, verdict in failed.items()],
        "skipped": [{"uuid": p.uuid, "name": p.name,
                     "reason": p.skip_reason} for p in skipped],
        "duplicates": duplicates,
    }
    path.write_text(json.dumps(data, indent=2))
    return path


def audit(manifest: Path) -> int:
    """Checks that every file in a manifest is still intact on the NAS.

    Args:
        manifest: Path of a manifest written by `run`.

    Returns:
        EXIT_OK when every file exists with its recorded SHA-256, else
        EXIT_ERROR.
    """
    data = json.loads(manifest.read_text())
    total, bad = 0, 0
    for photo in data["photos"]:
        for item in photo["files"]:
            total += 1
            path = Path(item["path"])
            if not path.is_file():
                _say(f"MISSING {path}")
                bad += 1
            elif sha256_file(path) != item["sha256"]:
                _say(f"CHANGED {path}")
                bad += 1
    _say(f"Audited {total} files from {len(data['photos'])} photos: "
         f"{bad} problems.")
    if not bad:
        _say("All copies are intact. It is safe to empty Recently Deleted.")
    return EXIT_ERROR if bad else EXIT_OK
