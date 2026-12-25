#!/bin/sh
# Run the capability's checks inside its own image: the same Python and
# the same PDF renderer it runs with.  Nothing here talks to a real site:
# pictures are handed over as files, and addresses are stand-ins.
#
#   scripts/test.sh                 build the image and run every test
#   scripts/test.sh tests.test_pdf  run one module (arguments go to unittest)
set -eu

root="$(cd "$(dirname "$0")/.." && pwd)"
image="${PDF_TEST_IMAGE:-selu-cap-pdf:test}"

docker build -q -t "$image" "$root/capabilities/pdf/container" >/dev/null

if [ "$#" -eq 0 ]; then
    set -- discover -s tests -t .
fi

docker run --rm \
    -v "$root:/repo:ro" \
    -w /repo/capabilities/pdf/container \
    -e PYTHONPATH=/app \
    -e PYTHONDONTWRITEBYTECODE=1 \
    --entrypoint python \
    "$image" \
    -m unittest "$@"
