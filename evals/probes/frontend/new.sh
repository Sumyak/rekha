#!/bin/bash
# new.sh <job> <folder>: a copy of the back end trial's shop for one screen job (find, take, refund), ready to start.
# The folder's name must be its own: the database is named after it.
set -e
here=$(cd "$(dirname "$0")" && pwd)
"$here/../backend/new.sh" list "$2"
dir=$(cd "$2" && pwd)
sed "s#__DIR__#$dir#g" "$here/../backend/prompts/common.txt" > "$dir.prompt"; cat "$here/prompts/$1.txt" >> "$dir.prompt"
echo "the agent's prompt for $1: $dir.prompt"
