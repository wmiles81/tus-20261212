#!/bin/bash
# Install only by default. Starting the service explicitly also enables login startup.
set -euo pipefail
umask 077
cd "$(dirname "$0")/../.."
root="$PWD"
python="$HOME/.venvs/tus/bin/python"
app="$HOME/Applications/TUS.app"
label=local.tus.service
domain="gui/$(id -u)"
job="$domain/$label"
agent="$HOME/Library/LaunchAgents/$label.plist"
state="$HOME/Library/Application Support/TUS"
fail() { echo "$*" >&2; exit 1; }
loaded() { launchctl print "$job" >/dev/null 2>&1; }

case "${1:-install}" in
install|--client-only)
    [[ ! -e "$app" && ! -L "$app" ]] || fail "Quit TUS and move the existing $app aside before installing."
    swift build -c release --package-path clients/mac
    bin=$(swift build -c release --package-path clients/mac --show-bin-path)
    mkdir -p "$HOME/Applications"
    stage=$(mktemp -d "$HOME/Applications/.tus.XXXXXXXX")
    trap 'rm -rf "$stage"' EXIT
    contents="$stage/TUS.app/Contents"
    mkdir -p "$contents/MacOS"
    install -m 700 "$bin/TUS" "$contents/MacOS/TUS"
    cp clients/mac/Info.plist "$contents/Info.plist"
    if [[ "${1:-install}" == --client-only ]]; then
        guide=docs/private-access.md
        plutil -replace CFBundleIdentifier -string local.tus.client "$contents/Info.plist"
        plutil -remove NSAppTransportSecurity "$contents/Info.plist"
    else
        guide=docs/first-release.md
        plutil -insert TUSCheckout -string "$root" "$contents/Info.plist"
    fi
    codesign --force --sign - "$stage/TUS.app"
    codesign --verify --strict "$stage/TUS.app"
    mv -n "$stage/TUS.app" "$app"
    echo "Installed $app. See $guide for setup and pairing."
    exit 0 ;;
status)
    if loaded; then
        launchctl print "$job" | awk '/^[[:space:]]*(state|pid|last exit code) =/ && !seen[$1]++'
    else
        echo "TUS LaunchAgent is unloaded."
    fi
    [[ ! -e "$agent" ]] || echo "Login service configured at $agent."
    exit 0 ;;
start|stop) ;;
*) fail "Usage: bash clients/mac/package.sh [install|--client-only|start|stop|status]" ;;
esac

# Only manage our own matching definition. Never replace another checkout's agent.
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
"$python" - "$label" "$root" "$python" "$state" > "$tmp/job" <<'PY'
import sys, plistlib
label, root, python, state = sys.argv[1:]
plistlib.dump(dict(Label=label, WorkingDirectory=root, RunAtLoad=True,
                   KeepAlive=dict(SuccessfulExit=False), ThrottleInterval=30,
                   Umask=0o077, ProgramArguments=[python, "-E", "-s", "-m", "tus",
                                                  "--home", state, "serve"]), sys.stdout.buffer)
PY
if [[ -e "$agent" || -L "$agent" ]]; then
    [[ -f "$agent" && ! -L "$agent" ]] && cmp -s "$agent" "$tmp/job" ||
        fail "Unrecognized LaunchAgent at $agent. Leaving it untouched."
elif loaded; then
    fail "An unrelated service is already loaded as $job."
fi
if [[ "$1" == stop ]]; then
    if loaded; then
        launchctl bootout "$job"
        for ((i=0; i<50; i++)); do
            if ! loaded; then break; fi
            sleep 0.2
        done
        if loaded; then fail "Service is still stopping. Check status before retrying stop."; fi
    fi
    rm -f "$agent"
    echo "Login startup disabled. Check for any manually started server before offline setup."
    exit 0
fi
if ! loaded; then
    if lsof -nP -iTCP:8765 -sTCP:LISTEN >/dev/null; then fail "Port 8765 is occupied."; fi
    mkdir -p "$(dirname "$agent")"
    if [[ ! -e "$agent" ]]; then (set -C; cat "$tmp/job" > "$agent"); fi
    launchctl bootstrap "$domain" "$agent"
fi
for ((i=0; i<50; i++)); do
    pid=$(launchctl print "$job" | awk '/^[[:space:]]*pid = / {print $3; exit}')
    if [[ -n "$pid" ]] && lsof -a -p "$pid" -iTCP:8765 -sTCP:LISTEN >/dev/null &&
        curl -q --noproxy '*' -fsS --max-time 1 http://127.0.0.1:8765/ >/dev/null 2>&1; then
        echo "TUS is ready at http://127.0.0.1:8765/ and enabled at login."
        exit 0
    fi
    sleep 0.2
done
fail "TUS did not start. Check status, run stop to disable retries, then try manual startup in docs/first-release.md."
