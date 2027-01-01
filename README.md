# macos-tools

Every script, grouped by topic: open [`tools.html`](tools.html) (built from
[`tools_catalog.toml`](tools_catalog.toml); the command to rebuild it is at the top of that file).


# Restore Minimized Windows (macOS)

A tiny macOS shell script that restores all minimized application windows with a single command.

To restore windows for a specific application, use restore_minimized.sh instead.

---

## Features

- Restores minimized windows for **all visible apps**
- Simple, safe, and pure AppleScript via `osascript`
- Works on **macOS Monterey, Ventura, Sonoma** (and likely earlier)
- Includes `-h` and `-v` options for help/version
- Great for full-screen productivity setups, window tiling, and automation

---

## Usage

```bash
./restore_minimized_all.sh
```

You can also run:

```bash
./restore_minimized_all.sh -v     # Show version
```
```bash
./restore_minimized_all.sh -h     # Show help message
```

## Installation (Optional)
You can add it to your ~/bin or PATH:
```bash
chmod +x restore_minimized_all.sh

mv restore_minimized_all.sh /usr/local/bin/restore_minimized_all.sh
```

Then simply run:
restore_minimized_all.sh

## Permissions
This script uses AppleScript via osascript, which may require Accessibility permissions the first time it runs. If prompted:

System Preferences → Security & Privacy → Accessibility → Add your terminal app (e.g. Terminal, iTerm)

## Why Use This?
Ever opened dozens of apps, minimized a bunch of windows, and forgot what’s where?
This script brings all your stuff back into view — instantly.

Great for:
- Full-screen coders who use Cmd+M a lot
- Multitaskers with hidden Slack, Chrome, Notion windows
- Anyone who hates clicking through the Dock

## Compatibility
macOS 11+ (Big Sur, Monterey, Ventura, Sonoma)

Works with both Intel and Apple Silicon Macs

## Credits
Made by @sancheza

## Feedback & Contributions
Found a bug or want to improve it?
Open an issue or submit a PR — contributions are welcome!

## License

[PolyForm Noncommercial License 1.0.0](LICENSE). Personal, educational, and other noncommercial use is allowed. Commercial use requires a separate license: open an issue titled "Commercial license" at <https://github.com/sancheza/macos-tools/issues>.

---

# iCloud Photo Archive

`scripts/icloud_photo_archive.py` downloads photos from iCloud through Photos, copies them to a folder on the NAS, checks that every copy is byte-identical to its source, and puts only the verified photos in a Photos album (`Ready to Delete`) so you can delete them in Photos. It never deletes anything.

## Setup

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/pip install -e .
```

Requires `osxphotos` on the PATH.

## Usage

```bash
.venv/bin/python scripts/icloud_photo_archive.py --dest /Volumes/vol1/pics/Photos --from-date 2025-05-03 --to-date 2025-05-04 --dry-run
.venv/bin/python scripts/icloud_photo_archive.py --dest /Volumes/vol1/pics/Photos --from-date 2025-05-03 --to-date 2025-05-04
.venv/bin/python scripts/icloud_photo_archive.py --audit /Volumes/vol1/pics/Photos/.icloud_photo_archive/manifest-<time>.json
```

Full procedure and exit codes: the "iCloud Photos Sync" book in the homelab wiki. Tests: `.venv/bin/python -m pytest`.

# termbg: save Terminal.app colors and fonts

Saves a Terminal window's profile name, background color, text colors, font and font size under a name and applies them later.
Loading switches the window to the saved profile, then applies the saved font and any color that differs from the profile's.
The cursor color and ANSI colors come from the profile.

## Setup

```bash
ln -s ~/dev/macos-tools/scripts/termbg.sh ~/.local/bin/termbg
echo 'source ~/dev/macos-tools/scripts/termbg_completion.zsh' >> ~/.zshrc   # Tab completion
```

`~/.local/bin` must be on `PATH`, and the `source` line must come after `compinit`.

## Usage

| Command | Action |
| --- | --- |
| `termbg save "dark olive"` | Save the front window's colors and font (overwrites the same name) |
| `termbg load "dark olive"` | Apply it to the front window |
| `termbg list` | Show saved names and settings |
| `termbg rm "dark olive"` | Delete one |
| `termbg --dry-run <command>` | Show what would change |
| `termbg --help` | Full help |

Settings are saved in `~/.config/termbg/`, one file per name. `TERMBG_DIR` overrides the folder.
