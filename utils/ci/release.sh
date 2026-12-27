#!/bin/sh
# Create or update the GitHub release of TAG and upload FILES to it,
# replacing assets of the same name. Needs GITHUB_TOKEN, curl and jq.
#
#   utils/ci/release.sh TAG FILE...
set -eu

tag=${1:?usage: release.sh TAG FILE...}
shift
repo="$CIRCLE_PROJECT_USERNAME/$CIRCLE_PROJECT_REPONAME"
api="https://api.github.com/repos/$repo"
auth="Authorization: Bearer $GITHUB_TOKEN"

get() { curl -fsS -H "$auth" "$api/releases/tags/$tag" 2>/dev/null; }
# The modules' jobs release at the same time: one creates the release, and the
# others get it.
release=$(get ||
    curl -fsS -H "$auth" -X POST "$api/releases" \
        -d "$(jq -n --arg t "$tag" '{tag_name: $t, name: $t, generate_release_notes: true}')" ||
    get)
id=$(printf '%s' "$release" | jq -r .id)

for file in "$@"; do
    name=$(basename "$file")
    old=$(printf '%s' "$release" | jq -r --arg n "$name" '.assets[] | select(.name == $n) | .id')
    [ -z "$old" ] || curl -fsS -H "$auth" -X DELETE "$api/releases/assets/$old"
    # -T streams the file: --data-binary would read an image into memory.
    curl -fsS -H "$auth" -H "Content-Type: application/octet-stream" -X POST -T "$file" \
        "https://uploads.github.com/repos/$repo/releases/$id/assets?name=$name" > /dev/null
    echo "uploaded $name"
done
