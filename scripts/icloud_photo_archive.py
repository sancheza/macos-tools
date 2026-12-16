#!/usr/bin/env python3
"""icloud_photo_archive.py

Copies photos from the Apple Photos library (iCloud Photos) to a folder on
the NAS, proves every copy is complete and identical, and puts only the
proven photos in a Photos album. You then delete the album's photos in
Photos by hand. The script never deletes anything.

Usage:
    icloud_photo_archive.py --dest /Volumes/vol1/pics/Photos \\
        --from-date 2025-05-03 --to-date 2025-05-04 --dry-run
    icloud_photo_archive.py --dest /Volumes/vol1/pics/Photos \\
        --from-date 2025-05-03 --to-date 2025-05-04
    icloud_photo_archive.py --audit MANIFEST_FILE

Exit status:
    0 all archived photos verified and staged; 1 error; 2 usage error;
    3 duplicates found (nothing staged); 4 some photos not verified (the
    verified ones were staged); 5 the album check failed (do not delete).
"""

import argparse
import sys
from pathlib import Path

VERSION = "1.0.0"


def build_parser() -> argparse.ArgumentParser:
    """Builds the command-line parser."""
    parser = argparse.ArgumentParser(
        description="Copy photos from Apple Photos to a folder, verify each "
                    "copy byte for byte, and stage the verified photos in a "
                    "Photos album for deletion by hand.",
        epilog="--to-date is exclusive: for the single day 2025-05-03 use "
               "--from-date 2025-05-03 --to-date 2025-05-04.")
    parser.add_argument("-v", "--version", action="version",
                        version=f"%(prog)s {VERSION}")
    parser.add_argument("--dest", type=Path,
                        help="Existing folder to copy into (must be mounted)")
    parser.add_argument("--from-date", help="First day to copy (ISO 8601)")
    parser.add_argument("--to-date", help="Day to stop before (ISO 8601)")
    parser.add_argument("--directory",
                        help="Folder template under --dest (osxphotos "
                             "syntax); default year/year-month-day")
    parser.add_argument("--album",
                        help="Photos album for the verified photos; "
                             "default 'Ready to Delete'")
    parser.add_argument("--library", help="Photos library path; default is "
                                          "the one Photos opened last")
    parser.add_argument("--dry-run", action="store_true",
                        help="Count what can be archived; copy nothing and "
                             "change no album")
    parser.add_argument("--no-stage", action="store_true",
                        help="Copy and verify, but do not fill the album")
    parser.add_argument("--no-download", action="store_true",
                        help="Do not download originals from iCloud; "
                             "archive only photos already on this Mac")
    parser.add_argument("--download-timeout", type=int, default=3600,
                        help="Seconds to wait for the download and copy "
                             "(default 3600)")
    parser.add_argument("--allow-duplicates", action="store_true",
                        help="Stage verified photos even when identical "
                             "files exist")
    parser.add_argument("--audit", type=Path, metavar="MANIFEST",
                        help="Re-check every copy listed in a manifest; "
                             "run before emptying Recently Deleted")
    return parser


def main(argv=None) -> int:
    """Runs the script."""
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        from core import photo_archive
    except ModuleNotFoundError as error:
        print(f"error: {error}. Install the repo: "
              "pip install -e . (dev ADR 0007).", file=sys.stderr)
        return 1
    if args.audit:
        if not args.audit.is_file():
            print(f"error: manifest not found: {args.audit}",
                  file=sys.stderr)
            return 1
        return photo_archive.audit(args.audit)
    if not (args.dest and args.from_date and args.to_date):
        parser.error("--dest, --from-date and --to-date are required")
    config = photo_archive.Config(
        dest=args.dest.expanduser(),
        from_date=args.from_date,
        to_date=args.to_date,
        directory=args.directory or photo_archive.DEFAULT_DIRECTORY,
        album=args.album or photo_archive.DEFAULT_ALBUM,
        library=args.library,
        dry_run=args.dry_run,
        stage=not args.no_stage,
        download=not args.no_download,
        download_timeout=args.download_timeout,
        allow_duplicates=args.allow_duplicates)
    try:
        return photo_archive.run(config,
                                 photo_archive.Osxphotos(args.library))
    except RuntimeError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
