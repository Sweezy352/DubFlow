#!/bin/sh
set -eu

version=$(tr -d '[:space:]' < .nvmrc)
if [ "$(node --version 2>/dev/null || true)" = "v$version" ] \
    && [ "$(npm --version 2>/dev/null | cut -d. -f1)" -ge 11 ] 2>/dev/null; then
    dirname "$(command -v node)"
    exit 0
fi

system=$(uname -s)
machine=$(uname -m)
case "$system:$machine" in
    Linux:x86_64) platform=linux; arch=x64 ;;
    Linux:aarch64|Linux:arm64) platform=linux; arch=arm64 ;;
    Darwin:x86_64) platform=darwin; arch=x64 ;;
    Darwin:arm64) platform=darwin; arch=arm64 ;;
    *)
        printf 'No pinned Node.js runtime for %s/%s\n' "$system" "$machine" >&2
        exit 1
        ;;
esac

archive="node-v$version-$platform-$arch.tar.xz"
runtime="node-v$version-$platform-$arch"
cache=".local/tools/runtime-$runtime"
if [ ! -x "$cache/bin/node" ] || [ ! -x "$cache/bin/npm" ]; then
    mkdir -p .local/tools
    curl -fsSLo ".local/tools/$archive" "https://nodejs.org/dist/v$version/$archive"
    curl -fsSLo .local/tools/SHASUMS256.txt "https://nodejs.org/dist/v$version/SHASUMS256.txt"
    expected=$(awk -v name="$archive" '$2 == name { print $1; exit }' .local/tools/SHASUMS256.txt)
    if [ -z "$expected" ]; then
        printf 'Node.js checksum not found for %s\n' "$archive" >&2
        exit 1
    fi
    if command -v sha256sum >/dev/null 2>&1; then
        printf '%s  %s\n' "$expected" ".local/tools/$archive" | sha256sum -c - >/dev/null
    elif command -v shasum >/dev/null 2>&1; then
        printf '%s  %s\n' "$expected" ".local/tools/$archive" | shasum -a 256 -c - >/dev/null
    else
        printf '%s\n' "sha256sum or shasum is required to verify Node.js." >&2
        exit 1
    fi
    tar -xJf ".local/tools/$archive" -C .local/tools
    rm .local/tools/SHASUMS256.txt ".local/tools/$archive"
    mv ".local/tools/$runtime" "$cache"
fi

printf '%s\n' "$(pwd)/$cache/bin"
