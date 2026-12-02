#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."
version="$(git describe --tags --always --dirty)"
version="${version//\//-}"
arch="$(GOTOOLCHAIN=local go env GOARCH)"
bundle="jarvis-linux-${arch}-${version}"
mkdir -p bin
build_dir="$(mktemp -d bin/.bundle.XXXXXX)"
trap 'rm -rf -- "$build_dir"' EXIT
staging="$(realpath "$build_dir")/$bundle"
mkdir -p "$staging/bin"

for client in setup chat; do
    binary=jarvis
    if [[ "$client" == chat ]]; then
        binary=jarvis-chat
    fi
    (
        cd "clients/jarvis-$client"
        CGO_ENABLED=0 GOOS=linux GOTOOLCHAIN=local go build -trimpath -o "$staging/bin/$binary" .
    )
done

# Include only application sources and assets. Local profiles, logs, virtual
# environments, and development dependencies are outside the bundle.
git ls-files -z --cached --others --exclude-standard -- \
    'README.md' 'TECHNICAL.md' 'INFERENCE_STRATEGY.md' 'KNOWN_LIMITATIONS.md' 'docs/*.md' \
    'makefile' 'jarvis.py' 'jarvis_profile.py' 'config.py' 'commands.py' 'utils.py' \
    'agents/*.py' 'computer/*.py' 'features/*.py' 'features/ui/static/*' \
    'jarvis_cli/*.py' 'state/*.py' 'scheduling/*.py' 'system/*.py' 'tools/*.py' \
    'prompts/*' 'requirements/*.txt' 'requirements.txt' 'scripts/wait_core.py' 'LICENSE' \
    ':!clients' ':!tests' ':!.github' ':!.cursor' > "$build_dir/sources"
tar -cf - --no-recursion --null -T "$build_dir/sources" | tar -xf - -C "$staging"
touch "$staging/.jarvis-bundle"
tar -czf "$build_dir/$bundle.tar.gz" -C "$build_dir" "$bundle"
mv -- "$build_dir/$bundle.tar.gz" "bin/$bundle.tar.gz"
(cd bin && sha256sum "$bundle.tar.gz" > "$bundle.tar.gz.sha256")
printf 'Created bin/%s.tar.gz and checksum\n' "$bundle"
