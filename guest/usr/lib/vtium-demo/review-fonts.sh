#!/bin/bash
# shellcheck disable=SC2034 # the scripts that source this file read what it sets
# The review's font list and its path map, which vtium-review and the root
# service review-fonts-service both source, so that the copies of the
# review's font sets that each writes are the same bytes.
#
# review_fonts_read FILE
#     reads /usr/share/vtium-demo/review-fonts.tsv's rows into
#     review_fonts (the fonts' names), review_packages (an array),
#     review_download and review_installed (bytes) and review_map (an
#     associative array, Arch path -> Debian path)
# review_map_frit IN OUT [ROOT]
#     writes the font set IN to OUT with each font file that review_map
#     names on a source line given its Debian path, where ROOT's copy of the
#     Debian path is a file; every other line stays as it is. ROOT stands in
#     for / in that test, for the tests.
# review_mb BYTES
#     prints BYTES in megabytes of 1,000,000 bytes, rounded

review_fonts_read() {
	local kind a b
	review_fonts='' review_packages=() review_download=0 review_installed=0
	declare -gA review_map=()
	while IFS=$'\t' read -r kind a b || [ -n "$kind" ]; do
		case $kind in
		fonts) review_fonts=$a ;;
		package) review_packages+=("$a") ;;
		size) review_download=$a review_installed=$b ;;
		path) review_map[$a]=$b ;;
		esac
	done <"$1"
}

review_map_frit() {
	local line path to root=${3:-}
	while IFS= read -r line || [ -n "$line" ]; do
		# A source names its font as KIND:PATH after the key: source=,
		# script-source= and the like.
		if [[ $line =~ ^([a-z-]+=)(outline|file|bdf):(/.*)$ ]]; then
			path=${BASH_REMATCH[3]}
			to=${review_map[$path]:-}
			if [ -n "$to" ] && [ -f "$root$to" ]; then
				line=${BASH_REMATCH[1]}${BASH_REMATCH[2]}:$to
			fi
		fi
		printf '%s\n' "$line"
	done <"$1" >"$2"
}

review_mb() {
	printf '%d' $((($1 + 500000) / 1000000))
}
