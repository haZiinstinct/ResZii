# ResZii Live Rescue Shell — haZii dotfiles (Catppuccin Mocha + Starship + Claude Code)
export STARSHIP_CONFIG="$HOME/.config/starship.toml"
export BAT_THEME="Catppuccin Mocha"
export AICILLA_CONFIG_DIR="/etc/aicilla/config"
export EDITOR="nano"
export PATH="/usr/local/bin:$HOME/.local/bin:$PATH"

# Nur für echte interaktive Sitzungen — innerhalb von Claude Code ($CLAUDECODE) früh abbrechen,
# damit Aliase niemals Claudes eigene Shell-Befehle verändern!
[[ $- == *i* ]] || return
[[ -n "${CLAUDECODE:-}" ]] && return

command -v starship >/dev/null 2>&1 && eval "$(starship init bash)"
command -v zoxide   >/dev/null 2>&1 && eval "$(zoxide init bash)"

if [ -f /usr/share/doc/fzf/examples/key-bindings.bash ]; then
    source /usr/share/doc/fzf/examples/key-bindings.bash
fi

if command -v eza >/dev/null 2>&1; then
    alias ls='eza --icons --group-directories-first'
    alias ll='eza -la --icons --git --group-directories-first'
    alias lt='eza --tree --level=2 --icons'
elif command -v exa >/dev/null 2>&1; then
    alias ls='exa --icons --group-directories-first'
    alias ll='exa -la --icons --git --group-directories-first'
    alias lt='exa --tree --level=2 --icons'
else
    alias ls='ls --color=auto'
    alias ll='ls -lah --color=auto'
fi

if command -v bat >/dev/null 2>&1; then
    alias cat='bat --paging=never'
elif command -v batcat >/dev/null 2>&1; then
    alias cat='batcat --paging=never'
fi

alias gs='git status -sb'
alias gl='git log --oneline --graph --decorate -20'
alias cc='claude'
alias ag='agy'
alias disks='lsblk -o NAME,MODEL,SERIAL,SIZE,FSTYPE,LABEL,MOUNTPOINT'
alias hilfe='reszii-help'
alias befehle='reszii-help'
alias cheatsheet='reszii-help'
alias reload='source ~/.bashrc'
