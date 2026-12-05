#!/bin/bash
# The weekly shortlist job, on the owner's Mac (issue #28: "run weekly on my mac"; GitHub Actions schedules are not
# reliable enough). Steps, each one safe to run again (a rerun on the same day asks nothing new):
#   1. recheck.py --shown <sample>: which published observations are now research grade, casual or gone;
#   2. recheck.py: the frozen queue sample, for the 30/60/90-day measure of the shortlist;
#   3. live.py prune <sample> <today>: a new run without the observations that are done, ranked from today's list;
#   4. held.py <today>: AI suggestions for the photos of the species the master list holds back;
#   5. publish_live.py <today>: upload the run to R2 (the pages read it from there: no site build is needed).
# The master list itself is built on GitHub Actions; step 4 reads its published review/held.json.
# Run by launchd (scripts/in.yellide.weekly.plist) or by hand: experiments/corpus_v0/weekly.sh [--no-publish]
set -euo pipefail
cd "$(dirname "$0")/../.."
PY=data/model_check/.venv/bin/python
TODAY=$(date +%F)
LOG=data/corpus_v0/weekly_${TODAY}.log
exec > >(tee -a "$LOG") 2>&1
echo "== weekly shortlist job ${TODAY}"
# The sample run: the run the newest published run was cut from.
NEWEST=$(ls -d data/shortlist/20*/ | sort | tail -1)
SAMPLE=$($PY -c "import json, sys; d = json.load(open(sys.argv[1] + 'latest.json')); print(d.get('sample', d['run']))" "$NEWEST")
echo "sample run: ${SAMPLE}"
$PY -u experiments/corpus_v0/recheck.py --shown "$SAMPLE"
$PY -u experiments/corpus_v0/recheck.py
$PY -u experiments/corpus_v0/live.py prune "$SAMPLE" "$TODAY"
# Not fatal: without suggestions (no held list yet, iNaturalist down) the refreshed run is still published.
$PY -u experiments/corpus_v0/held.py "$TODAY" || echo "held.py failed: the run goes out without AI suggestions"
if [[ "${1:-}" != "--no-publish" ]]; then
  $PY -u experiments/corpus_v0/publish_live.py "$TODAY"
fi
echo "== done ${TODAY}"
