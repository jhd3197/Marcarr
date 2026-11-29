#!/usr/bin/env bash
# Resolve the Marcarr tools ref to check out, and fail if an explicit
# pipeline_ref does not match the reusable workflow's SHA.
#
# Env:
#   PIPELINE_REF          explicit input (may be empty)
#   JOB_WORKFLOW_SHA      github.job_workflow_sha (the reusable workflow commit)
#   WORKFLOW_SHA          github.workflow_sha (fallback)
#   CALLER_SHA            github.sha (fallback when the caller is this tools repo)
#   CALLER_REPO           github.repository
#   ALLOW_OVERRIDE        "true" to allow a mismatched explicit pipeline_ref
#   TOOLS_REPO            default jhd3197/marcarr
#
# Prints the resolved SHA to stdout.
set -euo pipefail

TOOLS_REPO=${TOOLS_REPO:-jhd3197/marcarr}
ALLOW_OVERRIDE=${ALLOW_OVERRIDE:-false}

# Prefer the called reusable workflow's SHA when GitHub provides it.
expected="${JOB_WORKFLOW_SHA:-}"
if [ -z "$expected" ]; then
  expected="${WORKFLOW_SHA:-}"
fi
if [ -z "$expected" ] && [ "${CALLER_REPO:-}" = "$TOOLS_REPO" ]; then
  expected="${CALLER_SHA:-}"
fi

resolve_to_sha() {
  local ref=$1 sha="" line=""
  if [[ "$ref" =~ ^[0-9a-fA-F]{40}$ ]]; then
    printf '%s\n' "$ref"
    return 0
  fi
  if command -v gh >/dev/null 2>&1; then
    sha=$(gh api "repos/${TOOLS_REPO}/commits/${ref}" --jq .sha 2>/dev/null || true)
  fi
  if [ -z "$sha" ]; then
    # Peel annotated tags (^{}) first so we get the commit, not the tag object.
    line=$(git ls-remote "https://github.com/${TOOLS_REPO}.git" \
      "refs/tags/${ref}^{}" "refs/tags/${ref}" "refs/heads/${ref}" "${ref}" \
      2>/dev/null | head -n1 || true)
    sha=${line%%$'\t'*}
    sha=${sha%% *}
  fi
  if [ -z "$sha" ] && [[ "$ref" =~ ^[0-9a-fA-F]{7,40}$ ]]; then
    printf '%s\n' "$ref"
    return 0
  fi
  printf '%s\n' "$sha"
}

same_commit() {
  local a=$1 b=$2
  [ -n "$a" ] && [ -n "$b" ] || return 1
  a=$(printf '%s' "$a" | tr 'A-F' 'a-f')
  b=$(printf '%s' "$b" | tr 'A-F' 'a-f')
  case "$a" in "$b"*) return 0 ;; esac
  case "$b" in "$a"*) return 0 ;; esac
  return 1
}

explicit=${PIPELINE_REF:-}

if [ -z "$explicit" ]; then
  if [ -z "$expected" ]; then
    echo "::error::pipeline_ref is empty and the reusable workflow SHA is unknown (github.job_workflow_sha). Pass pipeline_ref, matching the uses: pin." >&2
    exit 1
  fi
  echo "Using reusable workflow SHA $expected as pipeline_ref" >&2
  printf '%s\n' "$expected"
  exit 0
fi

resolved=$(resolve_to_sha "$explicit")
if [ -z "$resolved" ]; then
  echo "::error::Could not resolve pipeline_ref='$explicit' to a commit in ${TOOLS_REPO}." >&2
  exit 1
fi

if [ -n "$expected" ] && ! same_commit "$resolved" "$expected"; then
  if [ "$ALLOW_OVERRIDE" = "true" ]; then
    echo "::warning::pipeline_ref ($explicit -> $resolved) differs from the reusable workflow SHA ($expected). allow_pipeline_ref_override is set; continuing." >&2
  else
    echo "::error::pipeline_ref ($explicit -> $resolved) does not match the reusable workflow SHA ($expected). Pin uses: and pipeline_ref to the same commit, or set allow_pipeline_ref_override: true." >&2
    exit 1
  fi
fi

printf '%s\n' "$resolved"
