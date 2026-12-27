#!/bin/bash
#
# termbg.sh - Saves and restores macOS Terminal.app background colors.
#
# Usage:
#   termbg save NAME     Save the front window's background color
#   termbg load NAME     Apply a saved color to the front window
#   termbg list          Show saved names and colors
#   termbg rm NAME       Delete a saved color
#   termbg -h | -v       Help, version
#
# Storage:
#   ~/.config/termbg/NAME, one file per color ($TERMBG_DIR overrides the folder)
#
# Requirements:
#   macOS, Terminal.app, /bin/bash 3.2 or later, osascript

VERSION="1.1.0"
PROGRAM="termbg"
STORE_DIR="${TERMBG_DIR:-$HOME/.config/termbg}"
TAB="selected tab of front window"
COLOR_PATTERN='^[0-9]+, [0-9]+, [0-9]+$'

#######################################
# Prints the full help text.
# Globals:
#   PROGRAM, STORE_DIR
# Outputs:
#   Help text to stdout.
#######################################
show_help() {
  cat <<EOF
Usage: ${PROGRAM} [options] <command> [NAME]

Save the background color of a macOS Terminal window under a name, and apply
it again later. "Front window" means the selected tab of the front Terminal
window, which is the one you type the command in.

Commands:
  save NAME      Save the front window's background color. An existing NAME is
                 overwritten.
  load NAME      Apply the saved color to the front window.
  list           Show each saved name and its color.
  rm NAME        Delete a saved color.

Options:
  -n, --dry-run  Show what save, load or rm would do, and change nothing.
  -h, --help     Show this help.
  -v, --version  Show the version.

NAME:
  Any text without "/" that does not start with "." or "-". Put quotes around a
  name that has spaces.

Where colors are saved:
  Folder:        ${STORE_DIR}
  Default:       ~/.config/termbg
  Override:      set the TERMBG_DIR environment variable
  Format:        one plain text file per color, named NAME, holding three
                 numbers from 0 to 65535 (red, green, blue), for example
                 19643, 19611, 2314
  Backup:        copy the folder

What is saved:
  The background color only. Transparency, background pictures, fonts and text
  colors are not saved. Loading changes the window, not its Terminal profile,
  so a new window does not use the loaded color.

Examples:
  ${PROGRAM} save "dark olive"
  ${PROGRAM} list
  ${PROGRAM} load "dark olive"
  ${PROGRAM} --dry-run rm "dark olive"

Exit status:
  0  success
  1  the command failed (unknown name, Terminal not reachable)
  2  wrong usage

Permissions:
  macOS may ask once to let your terminal control Terminal. To change the
  answer: System Settings > Privacy & Security > Automation.
EOF
}

#######################################
# Reports a fatal error and ends the run.
# Arguments:
#   Exit status, then the message.
# Outputs:
#   The message to stderr.
#######################################
die() {
  local status=$1
  shift
  echo "${PROGRAM}: $*" >&2
  exit "${status}"
}

#######################################
# Ends the run unless NAME is usable as a file name in the store.
# Arguments:
#   NAME
#######################################
check_name() {
  case "$1" in
    "" | .* | -* | */* | *$'\n'*)
      die 2 "invalid or missing NAME (see ${PROGRAM} --help)"
      ;;
  esac
}

#######################################
# Reads a saved color.
# Globals:
#   STORE_DIR, COLOR_PATTERN
# Arguments:
#   NAME
# Outputs:
#   The color to stdout.
#######################################
read_color() {
  local file="${STORE_DIR}/$1" color
  [[ -f "${file}" ]] || die 1 "no saved color named '$1'"
  color="$(<"${file}")"
  [[ "${color}" =~ ${COLOR_PATTERN} ]] || die 1 "${file} does not hold a color"
  echo "${color}"
}

#######################################
# Saves the front window's background color.
# Globals:
#   STORE_DIR, TAB, COLOR_PATTERN
# Arguments:
#   NAME, then 1 for a dry run or 0.
#######################################
save_color() {
  local name=$1 dry_run=$2 color
  color="$(osascript -e "tell application \"Terminal\" to get background color of ${TAB}")" \
    || die 1 "could not read the color from Terminal"
  [[ "${color}" =~ ${COLOR_PATTERN} ]] || die 1 "Terminal returned no color"
  if ((dry_run)); then
    echo "would save ${name} (${color}) to ${STORE_DIR}/${name}"
    return 0
  fi
  mkdir -p "${STORE_DIR}" || die 1 "could not create ${STORE_DIR}"
  echo "${color}" >"${STORE_DIR}/${name}" || die 1 "could not write ${STORE_DIR}/${name}"
  echo "saved ${name} (${color})"
}

#######################################
# Applies a saved color to the front window.
# Globals:
#   TAB
# Arguments:
#   NAME, then 1 for a dry run or 0.
#######################################
load_color() {
  local name=$1 dry_run=$2 color
  color="$(read_color "${name}")" || exit
  if ((dry_run)); then
    echo "would set the front window to ${name} (${color})"
    return 0
  fi
  osascript -e "tell application \"Terminal\" to set background color of ${TAB} to {${color}}" \
    || die 1 "could not set the color in Terminal"
}

#######################################
# Deletes a saved color.
# Globals:
#   STORE_DIR
# Arguments:
#   NAME, then 1 for a dry run or 0.
#######################################
remove_color() {
  local name=$1 dry_run=$2
  [[ -f "${STORE_DIR}/${name}" ]] || die 1 "no saved color named '${name}'"
  if ((dry_run)); then
    echo "would remove ${STORE_DIR}/${name}"
    return 0
  fi
  rm -- "${STORE_DIR}/${name}" || die 1 "could not remove ${STORE_DIR}/${name}"
  echo "removed ${name}"
}

#######################################
# Prints every saved name with its color.
# Globals:
#   STORE_DIR
#######################################
list_colors() {
  local file found=0
  for file in "${STORE_DIR}"/*; do
    [[ -f "${file}" ]] || continue
    found=1
    printf '%-24s %s\n' "${file##*/}" "$(<"${file}")"
  done
  ((found)) || echo "no saved colors in ${STORE_DIR}"
}

#######################################
# Parses the command line and runs one command.
# Arguments:
#   The script's arguments.
#######################################
main() {
  local dry_run=0 command="" name="" count=0 arg
  for arg in "$@"; do
    case "${arg}" in
      -h | --help)
        show_help
        return 0
        ;;
      -v | --version)
        echo "${PROGRAM} ${VERSION}"
        return 0
        ;;
      -n | --dry-run) dry_run=1 ;;
      -*) die 2 "unknown option '${arg}' (see ${PROGRAM} --help)" ;;
      *)
        count=$((count + 1))
        case "${count}" in
          1) command="${arg}" ;;
          2) name="${arg}" ;;
          *) die 2 "too many arguments; quote a name that has spaces" ;;
        esac
        ;;
    esac
  done

  case "${command}" in
    save | load | rm) check_name "${name}" ;;
    list) ((count == 1)) || die 2 "list takes no NAME" ;;
    "") die 2 "missing command (see ${PROGRAM} --help)" ;;
    *) die 2 "unknown command '${command}' (see ${PROGRAM} --help)" ;;
  esac

  case "${command}" in
    save) save_color "${name}" "${dry_run}" ;;
    load) load_color "${name}" "${dry_run}" ;;
    rm) remove_color "${name}" "${dry_run}" ;;
    list) list_colors ;;
  esac
}

main "$@"
