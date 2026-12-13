#!/bin/sh
# Everything layout/rebuild.sh needs, on a fresh Ubuntu 26.04 machine, as root:
# KiCad 10 with its Python, Java 25 for Freerouting, uv, and the Freerouting
# jar in layout/work/. Safe to run again. It is the [build] step of the
# repository's .reaper.toml; layout/README.md has the same list for a desk.
set -eu
cd "$(dirname "$0")/.."

FR_URL=https://github.com/freerouting/freerouting/releases/download/v2.5.0/freerouting-2.5.0.jar
FR_SHA=f6f51bb02245e8e717f9359bd260cc9c5c0b1bc0acc8b7cb2cd5b8ffeb5de3c7
UV=0.13.7

# A machine with an IPv6 address and no IPv6 route: add-apt-repository asks
# Launchpad over IPv6 first and waits out the timeout. Prefer IPv4.
grep -q '^precedence ::ffff:0:0/96  100' /etc/gai.conf ||
    echo 'precedence ::ffff:0:0/96  100' >> /etc/gai.conf

export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -y -q --no-install-recommends software-properties-common ca-certificates curl
add-apt-repository -y ppa:kicad/kicad-10.0-releases
apt-get update -q
# xvfb is for guide/figures.py, which opens a display; the layout does not.
apt-get install -y -q --no-install-recommends kicad kicad-symbols kicad-footprints \
    openjdk-25-jre-headless xvfb

PATH="$HOME/.local/bin:$PATH"
[ "$(uv --version 2>/dev/null)" = "uv $UV" ] ||
    curl -LsSf "https://astral.sh/uv/$UV/install.sh" | sh

mkdir -p layout/work
jar=layout/work/freerouting-2.5.0.jar
echo "$FR_SHA  $jar" | sha256sum -c - >/dev/null 2>&1 || curl -LsSf -o "$jar" "$FR_URL"
echo "$FR_SHA  $jar" | sha256sum -c -

kicad-cli version
python3 -c 'import pcbnew; print("pcbnew", pcbnew.Version())'
java -version 2>&1 | head -n 1
uv --version
