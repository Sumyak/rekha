#!/bin/bash
# hidden.sh <run name>: the hidden tests of a build job, on a second copy of that run's code kept in /srv/light/check
. /srv/demo/venv/bin/activate
get(){ python -c "import json,sys;print(json.load(open('/srv/light/results/$1.json'))['$2'])"; }
F=$(get $1 folder); J=$(get $1 job); C=/srv/light/check/$1; mkdir -p $C; cp -r $F/src $C/
cp /home/user/rekha/evals/probes/light/shop/hidden/test_$J.py $C/src/tests/api/ && cd $C/src && python -m pytest -q -p no:sugar -p no:cacheprovider tests/api/test_$J.py 2>&1 | grep -E "^(FAILED|ERROR|E  )|passed|failed|error" | cut -c1-220
