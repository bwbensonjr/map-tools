#!/bin/sh
# Download the scans for this example from Harvard Library's IIIF image
# server into scans/: the index map (drs:6592070) and plates 1-16
# (drs:6592071-6592086). About 50 MB. Existing files are kept.
set -eu
cd "$(dirname "$0")"
mkdir -p scans
n=6592070
while [ "$n" -le 6592086 ]; do
  f="scans/drs-$n.jpg"
  if [ -s "$f" ]; then
    echo "have $f"
  else
    echo "fetching $f"
    curl -fsSL "https://mps.lib.harvard.edu/assets/images/drs:$n/full/full/0/default.jpg?download=true" -o "$f.part"
    mv "$f.part" "$f"
  fi
  n=$((n + 1))
done
