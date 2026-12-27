# termbg - save and restore Terminal.app background colors
# Usage: termbg save NAME | load NAME | list | rm NAME | -h | -v
# Source this file from ~/.zshrc. Colors are saved in ~/.config/termbg/.
TERMBG_VERSION=1.0.0
termbg() {
  local dir=${TERMBG_DIR:-$HOME/.config/termbg} tab='selected tab of front window' color
  local usage='usage: termbg save NAME | load NAME | list | rm NAME | -h | -v'
  case $1 in
    -v|--version) print -r -- "termbg $TERMBG_VERSION"; return 0 ;;
    list) ls "$dir" 2>/dev/null; return 0 ;;
    save|load|rm) [[ -n $2 && $2 != */* && $2 != .* ]] || { print -r -- "$usage"; return 1; } ;;
    *) print -r -- "$usage"; [[ $1 == (-h|--help) ]]; return ;;
  esac
  local file=$dir/$2
  if [[ $1 != save && ! -f $file ]]; then
    print -r -- "termbg: no saved color named '$2'"; return 1
  fi
  case $1 in
    save)
      color=$(osascript -e "tell application \"Terminal\" to get background color of $tab") || return
      mkdir -p "$dir" && print -r -- "$color" >| "$file" && print -r -- "saved $2 ($color)" ;;
    load)
      color=$(<"$file")
      [[ $color == <->', '<->', '<-> ]] || { print -r -- "termbg: $file is not a color"; return 1; }
      osascript -e "tell application \"Terminal\" to set background color of $tab to {$color}" ;;
    rm) rm -- "$file" && print -r -- "removed $2" ;;
  esac
}

# Tab completion for the commands and saved names
_termbg() {
  if (( CURRENT == 2 )); then
    compadd save load list rm
  elif (( CURRENT == 3 )); then
    compadd -- ${TERMBG_DIR:-$HOME/.config/termbg}/*(N:t)
  fi
}
(( $+functions[compdef] )) && compdef _termbg termbg
