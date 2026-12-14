#!/bin/sh
set -eu

project_dir=$(CDPATH= cd "$(dirname "$0")" && pwd -P)
if [ "$#" -eq 0 ] && [ -t 0 ] && [ -t 1 ]; then
    set -- --step
fi
exec "$project_dir/demo.sh" "$@"
