# ADR 0001: zsh for Tab completion

| | |
|---|---|
| **Status** | Accepted |
| **Date** | 2026-12-27 |
| **Scope** | This repo |

## 1. Context

Dev ADR 0006 requires Bash for shell scripts. The macOS interactive shell is zsh, and zsh loads Tab completion only from zsh code.

## 2. Decision

Exception to dev ADR 0006: a file that only provides Tab completion for zsh is written in zsh. It is named `<command>_completion.zsh`, is sourced, and is not executable. Commands themselves are Bash.

## 3. Consequences

- ShellCheck does not cover zsh. `zsh -n` checks the file's syntax.

## 4. Alternatives considered

| Alternative | Why not |
|---|---|
| Bash completion | zsh does not load it without a compatibility layer |
| No completion | Saved names have to be typed in full |
