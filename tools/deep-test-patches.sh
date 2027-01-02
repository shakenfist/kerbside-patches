#!/bin/bash

# Deep test each named series directory, one after another, in a shared
# workspace. Every project runs even after one fails.
#
# Dropping the destination branch first is what makes the second of two
# series sharing one it actually get tested; see
# docs/ci.md#which-series-are-deep-tested for why, and why the clone stays.
# The drop destroys the destination branch in src/<directory>, which is
# regenerated output but is lost when this is run by hand from a tree you are
# working in.
# The drop assumes no series with a depends_on shares its destination branch
# with the dependency, since that stacking relies on the branch surviving.

set -uo pipefail

cd "$(dirname "${0}")/.." || exit 1

if [ ${#} -eq 0 ]; then
    echo "Usage: ${0##*/} <series-directory>..."
    echo "Deletes each series' destination branch from src/ before testing it."
    exit 1
fi

failed=()

for project in "${@}"; do
    if [ ! -e "${project}/config.yaml" ]; then
        echo "::error::No such series directory: ${project}"
        failed+=("${project}")
        continue
    fi

    directory=$(yq -r .directory "${project}/config.yaml")
    destination_branch=$(yq -r .destination_branch "${project}/config.yaml")
    tree="src/${directory}"

    # An empty or null value would make the drop below skip silently and the
    # series be reported as a pass without ever being applied.
    if [ -z "${directory}" ] || [ "${directory}" == 'null' ] \
            || [ -z "${destination_branch}" ] || [ "${destination_branch}" == 'null' ]; then
        echo "::error::${project}/config.yaml has no directory or destination_branch"
        failed+=("${project}")
        continue
    fi

    if git -C "${tree}" show-ref --verify --quiet \
            "refs/heads/${destination_branch}"; then
        echo "Dropping ${destination_branch} from ${tree} so ${project} is really tested"
        git -C "${tree}" checkout --detach --quiet HEAD
        git -C "${tree}" branch -D "${destination_branch}"
        # A failed drop would let test-apply.sh take the reused-dependency
        # exit and report a pass for a series it never applied.
        if git -C "${tree}" show-ref --verify --quiet \
                "refs/heads/${destination_branch}" 2>/dev/null; then
            echo "::error::Could not drop ${destination_branch} from ${tree}"
            failed+=("${project}")
            continue
        fi
    fi

    echo "::group::Deep test ${project}"
    if ./_build/test-apply.sh "${project}"; then
        echo "::endgroup::"
        echo "PASS ${project}"
    else
        echo "::endgroup::"
        echo "::error::Deep test failed for ${project}"
        failed+=("${project}")
    fi
done

echo
if [ ${#failed[@]} -gt 0 ]; then
    echo "Deep tests failed for: ${failed[*]}"
    exit 1
fi

echo "Deep tests passed for: ${*}"
