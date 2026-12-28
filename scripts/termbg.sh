#!/bin/bash
#
# termbg.sh - Saves and restores macOS Terminal.app colors and fonts.
#
# Usage:
#   termbg save NAME     Save the front window's colors and font
#   termbg load NAME     Apply a saved look to the front window
#   termbg list          Show saved names and settings
#   termbg rm NAME       Delete a saved look
#   termbg -h | -v       Help, version
#
# Storage:
#   ~/.config/termbg/NAME, one file per name ($TERMBG_DIR overrides the folder)
#
# Requirements:
#   macOS, Terminal.app, /bin/bash 3.2 or later, osascript

VERSION="1.2.0"
PROGRAM="termbg"
STORE_DIR="${TERMBG_DIR:-$HOME/.config/termbg}"
TAB="selected tab of front window"
COLOR_PATTERN='^[0-9]+, [0-9]+, [0-9]+$'
FONT_PATTERN='^[A-Za-z0-9 ._-]+$'
SIZE_PATTERN='^[0-9]+$'
PROFILE_PATTERN='^[^"\]+$'
# File keys and the Terminal property each one holds, in the order they are set.
KEYS=(profile background text bold font size)
PROPERTIES=("name of current settings" "background color" "normal text color" "bold text color" "font name" "font size")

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

Save the colors and font of a macOS Terminal window under a name, and apply
them again later. "Front window" means the selected tab of the front Terminal
window, which is the one you type the command in.

Commands:
  save NAME      Save the front window's colors and font. An existing NAME is
                 overwritten.
  load NAME      Apply the saved look to the front window.
  list           Show each saved name and its settings.
  rm NAME        Delete a saved name.

Options:
  -n, --dry-run  Show what save, load or rm would do, and change nothing.
  -h, --help     Show this help.
  -v, --version  Show the version.

NAME:
  Any text without "/" that does not start with "." or "-". Put quotes around a
  name that has spaces.

Where settings are saved:
  Folder:        ${STORE_DIR}
  Default:       ~/.config/termbg
  Override:      set the TERMBG_DIR environment variable
  Format:        one plain text file per name, named NAME, one setting per
                 line: profile, background, text, bold (three numbers from 0 to
                 65535 for red, green, blue), font and size
  Backup:        copy the folder

What is saved:
  The Terminal profile's name, background color, text color, bold text color,
  font and font size. Loading switches the window to that profile, which brings
  its cursor, ANSI colors and other settings, then applies the saved font and
  any saved color that differs from the profile's. Profiles are not edited, so
  a new window does not use the loaded look.
  A name saved by version 1.1.0 or earlier holds only the background color;
  save it again to add the rest.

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
# Checks that VALUE is safe to put in an AppleScript for KEY.
# Globals:
#   COLOR_PATTERN, FONT_PATTERN, SIZE_PATTERN, PROFILE_PATTERN
# Arguments:
#   KEY, VALUE
# Returns:
#   0 if valid, 1 if not.
#######################################
valid_value() {
  case "$1" in
    profile) [[ "$2" =~ ${PROFILE_PATTERN} ]] ;;
    background | text | bold) [[ "$2" =~ ${COLOR_PATTERN} ]] ;;
    font) [[ "$2" =~ ${FONT_PATTERN} ]] ;;
    size) [[ "$2" =~ ${SIZE_PATTERN} ]] ;;
    *) return 1 ;;
  esac
}

#######################################
# Reads a saved file. A line holding a bare color is a background color.
# Globals:
#   STORE_DIR
# Arguments:
#   NAME
# Outputs:
#   One checked "key=value" line per setting to stdout.
#######################################
read_settings() {
  local file="${STORE_DIR}/$1" line count=0
  [[ -f "${file}" ]] || die 1 "nothing saved as '$1'"
  while IFS= read -r line || [[ -n "${line}" ]]; do
    [[ "${line}" == *=* ]] || line="background=${line}"
    valid_value "${line%%=*}" "${line#*=}" || die 1 "${file} holds a bad line: ${line}"
    echo "${line}"
    count=$((count + 1))
  done <"${file}"
  ((count)) || die 1 "${file} is empty"
}

#######################################
# Saves the front window's colors and font.
# Globals:
#   STORE_DIR, TAB, KEYS, PROPERTIES
# Arguments:
#   NAME, then 1 for a dry run or 0.
#######################################
save_settings() {
  local name=$1 dry_run=$2 i value settings=""
  for i in "${!KEYS[@]}"; do
    value="$(osascript -e "tell application \"Terminal\" to get ${PROPERTIES[i]} of ${TAB}")" \
      || die 1 "could not read the ${PROPERTIES[i]} from Terminal"
    valid_value "${KEYS[i]}" "${value}" || die 1 "Terminal returned no usable ${PROPERTIES[i]}"
    settings+="${KEYS[i]}=${value}"$'\n'
  done
  if ((dry_run)); then
    printf 'would save %s to %s\n%s' "${name}" "${STORE_DIR}/${name}" "${settings}"
    return 0
  fi
  mkdir -p "${STORE_DIR}" || die 1 "could not create ${STORE_DIR}"
  printf '%s' "${settings}" >"${STORE_DIR}/${name}" || die 1 "could not write ${STORE_DIR}/${name}"
  printf 'saved %s\n%s' "${name}" "${settings}"
}

#######################################
# Applies a saved look to the front window.
# Globals:
#   TAB, KEYS, PROPERTIES
# Arguments:
#   NAME, then 1 for a dry run or 0.
#######################################
load_settings() {
  local name=$1 dry_run=$2 settings line i value property current
  settings="$(read_settings "${name}")" || exit
  if ((dry_run)); then
    printf 'would set the front window to %s\n%s\n' "${name}" "${settings}"
    return 0
  fi
  for i in "${!KEYS[@]}"; do
    while IFS= read -r line; do
      [[ "${line%%=*}" == "${KEYS[i]}" ]] || continue
      value=${line#*=}
      property=${PROPERTIES[i]}
      case "${KEYS[i]}" in
        profile)
          property="current settings"
          value="settings set \"${value}\""
          ;;
        background | text | bold)
          # A color set by a script is fully opaque. Leave a matching color
          # alone so that it keeps the profile's opacity.
          current="$(osascript -e "tell application \"Terminal\" to get ${property} of ${TAB}")" \
            || die 1 "could not read the ${property} from Terminal"
          [[ "${current}" != "${value}" ]] || continue
          value="{${value}}"
          ;;
        font) value="\"${value}\"" ;;
      esac
      osascript -e "tell application \"Terminal\" to set ${property} of ${TAB} to ${value}" \
        || die 1 "could not change the window in Terminal"
    done <<<"${settings}"
  done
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
  [[ -f "${STORE_DIR}/${name}" ]] || die 1 "nothing saved as '${name}'"
  if ((dry_run)); then
    echo "would remove ${STORE_DIR}/${name}"
    return 0
  fi
  rm -- "${STORE_DIR}/${name}" || die 1 "could not remove ${STORE_DIR}/${name}"
  echo "removed ${name}"
}

#######################################
# Prints every saved name with its settings.
# Globals:
#   STORE_DIR
#######################################
list_settings() {
  local file line found=0
  for file in "${STORE_DIR}"/*; do
    [[ -f "${file}" ]] || continue
    found=1
    echo "${file##*/}"
    while IFS= read -r line || [[ -n "${line}" ]]; do
      [[ "${line}" == *=* ]] || line="background=${line}"
      echo "  ${line}"
    done <"${file}"
  done
  ((found)) || echo "nothing saved in ${STORE_DIR}"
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
    save) save_settings "${name}" "${dry_run}" ;;
    load) load_settings "${name}" "${dry_run}" ;;
    rm) remove_color "${name}" "${dry_run}" ;;
    list) list_settings ;;
  esac
}

main "$@"
