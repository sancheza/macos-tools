# termbg_completion.zsh - Tab completion for the termbg command (zsh).
#
# Usage: source this file from ~/.zshrc, after compinit.
# zsh is an exception to dev ADR 0006: see repo ADR 0001.

# Completes options, commands, and saved color names.
_termbg() {
  local dir=${TERMBG_DIR:-$HOME/.config/termbg}
  _arguments \
    '(-n --dry-run)'{-n,--dry-run}'[show what would change, change nothing]' \
    '(- *)'{-h,--help}'[show help]' \
    '(- *)'{-v,--version}'[show version]' \
    '1:command:(save load list rm)' \
    "2:saved color:compadd -- $dir/*(N:t)"
}
(( $+functions[compdef] )) && compdef _termbg termbg
