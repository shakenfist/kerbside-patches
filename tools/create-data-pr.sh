#!/bin/bash

# Create the pull request for an automated branch, retrying a create that
# only looks as though it failed. Despite the "data" in this name and in
# data-pr-auto-merge.sh, it serves any automated branch.
#
# GitHub cuts the createPullRequest mutation off at ten seconds with a 502
# once the branch touches enough files, having already created the pull
# request, so a failed create is inconclusive. Every path here asks GitHub
# what exists for the head branch instead of trusting the client. See
# docs/ci-data.md, "Automated pull requests", for the measurements and for
# why a caller counts merged pull requests or not.
#
# Do not call this for a branch with no commits beyond its base: "gh pr
# create" rejects it, and there is nothing for the retry to find.
#
# --head-reused counts only an open pull request, for a head branch whose
# name outlives it (the daily rebase's is named for the date). --no-queue
# suppresses the hand-off to data-pr-auto-merge.sh, for a pull request that
# must reach a person; docs/ci.md, "Data pull requests and the queue", has
# the rest. That helper is looked up beside this script rather than in
# tools/, because the layer data job copies both to $RUNNER_TEMP and runs
# them there after switching the working tree to develop.
#
# Usage: tools/create-data-pr.sh --head BRANCH --title TITLE \
#            --body-file FILE [--assignee USER] [--reviewer USER]
#            [--no-queue] [--head-reused]
#
# Requires an authenticated gh with push access. Run from the repository
# root.

set -e

head_branch=
title=
body_file=
assignee=
reviewer=
queue_pr=1
pr_state=all

while [ $# -gt 0 ]; do
    case "$1" in
        --head) head_branch="$2"; shift 2 ;;
        --title) title="$2"; shift 2 ;;
        --body-file) body_file="$2"; shift 2 ;;
        --assignee) assignee="$2"; shift 2 ;;
        --reviewer) reviewer="$2"; shift 2 ;;
        --no-queue) queue_pr=0; shift ;;
        --head-reused) pr_state=open; shift ;;
        *) echo "Unknown argument: $1" >&2; exit 1 ;;
    esac
done

if [ -z "$head_branch" ] || [ -z "$title" ] || [ -z "$body_file" ]; then
    echo "Usage: $0 --head BRANCH --title TITLE --body-file FILE [--assignee USER] [--reviewer USER] [--no-queue] [--head-reused]" >&2
    exit 1
fi

if [ ! -f "$body_file" ]; then
    echo "Body file $body_file does not exist." >&2
    exit 1
fi

repo="${GITHUB_REPOSITORY:-shakenfist/kerbside-patches}"
auto_merge="$(dirname "$0")/data-pr-auto-merge.sh"

create_args=(--repo "$repo" --head "$head_branch" --title "$title" --body-file "$body_file")
if [ -n "$assignee" ]; then
    create_args+=(--assignee "$assignee")
fi
if [ -n "$reviewer" ]; then
    create_args+=(--reviewer "$reviewer")
fi

# Report the number of the pull request for the head branch, if there is one.
# With --head-reused only an open one counts, so a merged or closed one is
# not mistaken for the answer to a failed create.
existing_pr() {
    gh pr list --repo "$repo" --head "$head_branch" --state "$pr_state" \
        --json number --jq '.[0].number // empty' 2>/dev/null
}

# Queue the pull request if that is safe. The helper treats every refusal
# as a warning, and so does this: the pull request exists, which is what
# this script is for, so nothing here may fail it.
queue() {
    if [ "$queue_pr" -eq 0 ]; then
        echo "Not queueing PR #$1: --no-queue."
        return
    fi
    "$auto_merge" "$1" || echo "Warning: ${auto_merge} failed for #$1." >&2
}

# gh requests reviewers in a second call after the create mutation, so a
# pull request which exists despite an error, or from an earlier attempt, may
# lack them. Best effort, like queue().
request_people() {
    local args=()
    if [ -n "$reviewer" ]; then
        args+=(--add-reviewer "$reviewer")
    fi
    if [ -n "$assignee" ]; then
        args+=(--add-assignee "$assignee")
    fi
    if [ ${#args[@]} -gt 0 ]; then
        gh pr edit "$1" --repo "$repo" "${args[@]}" >/dev/null ||
            echo "Warning: could not set reviewer or assignee on #$1." >&2
    fi
}

# Check before creating anything: a re-run of the job for a branch that was
# pushed earlier must not fail on "already exists".
pr=$(existing_pr)
if [ -n "$pr" ]; then
    echo "Pull request #${pr} already exists for ${head_branch}."
    request_people "$pr"
    queue "$pr"
    exit 0
fi

attempts=3
for attempt in $(seq 1 "$attempts"); do
    if url=$(gh pr create "${create_args[@]}"); then
        echo "Pull request created: ${url}"
        # gh prints the new pull request's URL. Should that ever not end
        # in its number, ask GitHub instead.
        pr="${url##*/}"
        if ! [[ "$pr" =~ ^[0-9]+$ ]]; then
            pr=$(existing_pr || true)
        fi
        if [ -n "$pr" ]; then
            queue "$pr"
        else
            echo "Warning: could not find the number of the new pull request; not queueing it." >&2
        fi
        exit 0
    fi

    echo "gh pr create failed on attempt ${attempt} of ${attempts}." >&2

    # The mutation may well have succeeded server-side. Give GitHub a
    # moment to make the pull request visible to the list API before
    # concluding that it did not.
    for _ in 1 2 3; do
        sleep 5
        pr=$(existing_pr)
        if [ -n "$pr" ]; then
            echo "Pull request #${pr} exists despite the error; the create did take effect."
            request_people "$pr"
            queue "$pr"
            exit 0
        fi
    done

    echo "No pull request exists for ${head_branch} yet." >&2
done

echo "Could not create a pull request for ${head_branch} after ${attempts} attempts." >&2
exit 1
