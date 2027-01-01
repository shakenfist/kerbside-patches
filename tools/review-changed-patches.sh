#!/bin/bash

# Open for review the patches of active series which changed recently.
#
# A repush uploads each patch as it stands now, not as it stood when it was
# last read, so anything that moved since then has to be re-read before it
# goes to Gerrit. This walks the active series in series.yaml, finds the
# patches their ORDER files list which git says changed inside the window,
# and opens each one in VS Code with its commit message and review
# commentary beside it.
#
# The window is a blunt instrument: on a busy fortnight it selects nearly
# every active patch, most of them changed by hand and already read.
# --machine-only narrows it to the patches a machine-assisted commit
# touched, which is the set a repush actually needs certified.
#
# Usage: tools/review-changed-patches.sh [options] [series...]
#
#   --since <when>   git date for the window (default: 14 days ago)
#   --status <s>     series statuses to walk, repeatable or comma separated
#                    (default: push, which is what repush-openstack.sh uploads)
#   --machine-only   only patches touched by shakenfist-bot or by a commit
#                    carrying a Claude Co-Authored-By or Assisted-By trailer
#   --no-open        report the patches without opening anything
#
# Named series are walked whatever their status, so a carried or held series
# can be reviewed without changing series.yaml.

set -o pipefail

cd "$(dirname "$0")/.." || exit 1

since='14 days ago'
statuses=()
machine_only=false
open_them=true
named=()

usage() {
    sed -n '3,27p' "$0" | sed 's/^# \?//'
    exit "${1:-1}"
}

while [ $# -gt 0 ]; do
    case "$1" in
        --since)
            [ $# -ge 2 ] || { echo "--since needs a value" >&2; usage; }
            since="$2"
            shift 2
            ;;
        --status)
            [ $# -ge 2 ] || { echo "--status needs a value" >&2; usage; }
            statuses+=("$2")
            shift 2
            ;;
        --machine-only)
            machine_only=true
            shift
            ;;
        --no-open|--list)
            open_them=false
            shift
            ;;
        -h|--help)
            usage 0
            ;;
        -*)
            echo "Unknown option $1" >&2
            usage
            ;;
        *)
            named+=("${1%/}")
            shift
            ;;
    esac
done

# The series to walk: those named on the command line, else every series with
# one of the wanted statuses, in push order so the report reads the way the
# repush will run.
if [ ${#named[@]} -gt 0 ]; then
    series=("${named[@]}")
else
    status_args=()
    if [ ${#statuses[@]} -eq 0 ]; then
        statuses=(push)
    fi
    for status in "${statuses[@]}"; do
        status_args+=(--status "${status}")
    done
    listed=$(tools/series.py list "${status_args[@]}" --ordered) || exit 2
    mapfile -t series <<<"${listed}"
    [ -n "${listed}" ] || series=()
fi

if [ ${#series[@]} -eq 0 ]; then
    echo "No series to walk."
    exit 0
fi

# Commits in the window which a machine made: the unattended rebase bot, and
# any session that left a Claude Co-Authored-By trailer. Collected once,
# because the same handful of commits accounts for every patch.
machine_commits=()

# Author or trailer marking a machine: the rebase bot, a Co-Authored-By
# Claude trailer, and the lint fixer, which commits as "Shakenfist Bot
# <bot@shakenfist.com>" with an Assisted-By trailer.
is_machine_text() {
    grep -q -i -E 'shakenfist-bot|bot@shakenfist\.com|^(Co-Authored|Assisted)-By: Claude' <<<"$1"
}

if [ "${machine_only}" == "true" ]; then
    while read -r sha; do
        [ -n "${sha}" ] || continue
        if is_machine_text "$(git show -s --format='%an <%ae>%n%B' "${sha}")"; then
            machine_commits+=("${sha}")
        fi
    done < <(git log --since="${since}" --format='%H' -- _patches/)

    if [ ${#machine_commits[@]} -eq 0 ]; then
        echo "No machine-assisted commit touched _patches/ since ${since}."
        exit 0
    fi
fi

is_machine_commit() {
    local sha
    for sha in "${machine_commits[@]}"; do
        [ "${sha}" == "$1" ] && return 0
    done
    return 1
}

# The commits in the window which touched a patch, filtered to machine ones
# when asked. Printed as "<short sha> <date> <tag> <subject>".
changing_commits() {
    local path="$1" sha tag
    while read -r sha; do
        [ -n "${sha}" ] || continue
        if [ "${machine_only}" == "true" ] && ! is_machine_commit "${sha}"; then
            continue
        fi
        if is_machine_commit "${sha}" ||
                grep -q -i -E 'shakenfist-bot|^Co-Authored-By: Claude' \
                    <<<"$(git show -s --format='%an <%ae>%n%B' "${sha}")"; then
            tag=MACHINE
        else
            tag=HAND
        fi
        git show -s --format="%h %ad ${tag} %s" --date=short "${sha}"
    done < <(git log --since="${since}" --format='%H' -- "${path}")
}

total=0
opened=0
for s in "${series[@]}"; do
    # A named series without an ORDER is a typo, and reporting "nothing
    # changed" for it would read as reassurance. One from series.yaml is
    # check-series-index.py's problem, so only warn about that.
    if [ ! -f "${s}/ORDER" ]; then
        if [ ${#named[@]} -gt 0 ]; then
            echo "No ${s}/ORDER: is ${s} a series?" >&2
            exit 2
        fi
        echo "No ${s}/ORDER, skipping ${s}." >&2
        continue
    fi

    # The patches the series will actually push, so held ones are left out:
    # a repush does not upload them, so a repush does not need them re-read.
    listed=$(tools/series.py patches "${s}") || exit 2
    mapfile -t patches <<<"${listed}"
    [ -n "${listed}" ] || patches=()

    printed_series=false
    for patch in "${patches[@]}"; do
        if [ ! -f "${patch}" ]; then
            echo "${s}: ORDER names a missing ${patch}" >&2
            continue
        fi

        mapfile -t commits < <(changing_commits "${patch}")
        [ ${#commits[@]} -gt 0 ] || continue

        if [ "${printed_series}" == "false" ]; then
            printf '\n%s\n' "${s}"
            printed_series=true
        fi
        total=$(( total + 1 ))

        printf '  %s\n' "${patch#_patches/}"
        printf '      %s\n' "${commits[@]}"
        printf "      git log -p --since='%s' -- %s\n" "${since}" "${patch}"

        if [ "${open_them}" == "true" ]; then
            code "${patch}"
            opened=$(( opened + 1 ))
            for beside in "${patch}-message" "${patch%.patch}.md"; do
                if [ -f "${beside}" ]; then
                    code "${beside}"
                    opened=$(( opened + 1 ))
                fi
            done
        fi
    done
done

echo
if [ ${total} -eq 0 ]; then
    echo "No patch in those series changed since ${since}."
    exit 0
fi

if [ "${machine_only}" == "true" ]; then
    echo "${total} patch(es) touched by a machine-assisted commit since ${since}."
else
    echo "${total} patch(es) changed since ${since}; --machine-only narrows this"
    echo "to the ones a repush needs certified."
fi
if [ "${open_them}" == "true" ]; then
    echo "Opened ${opened} file(s) in VS Code."
fi
