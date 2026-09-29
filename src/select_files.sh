#!/usr/bin/env bash

# Script to split the problems in a given folder depending on whether the algorithm solves them or not.

if [[ $# -ne 1 || ! -d "$1" ]]; then
    echo "Usage: $0 <folder>" >&2
    exit 1
fi

GREEN='\033[0;32m'
RED='\033[0;31m'
NC='\033[0m'

folder="$1"

find "$folder" \
    \( -type d -name pass -o -type d -name fail \) -prune \
    -o -type f -print0 |
while IFS= read -r -d '' file; do

    dir="$(dirname "$file")"
    
    echo "TESTING:" $file

    if systemd-run --user --wait --pipe --collect --same-dir --quiet \
        -p Type=exec \
        -p MemoryMax=8G \
        -p MemorySwapMax=0 \
        -p RuntimeMaxSec=30s \
        python -m ittr.ittr_example "$file" \
        >/dev/null 2>&1
    then
        dest="$dir/pass"
        result="${GREEN}PASS${NC}"
    else
        dest="$dir/fail"
        result="${RED}FAIL${NC}"
    fi

    mkdir -p "$dest"
    mv -- "$file" "$dest/"
    printf "$result: $file\n"
done
