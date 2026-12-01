"""The checks release.yml makes of the vtium it builds and of the vtium the
live site runs.

    versions.py commit SHA          prints SHA, and exits 1 unless it is a
                                    full commit SHA
    versions.py newer RELEASE LIVE  prints true when vtium's release tag
                                    RELEASE is newer than LIVE, the vtium the
                                    live site runs, and false when it is not
    versions.py live SITE_JSON      prints the vtium that a site's site.json
                                    names, or nothing

A run by hand may build a vtium commit that no release holds yet, and the
site then names that commit by its git describe, such as
v0.1.0-alpha.13-322-g9318fef4b: 322 commits past alpha.13. The daily run
builds vtium's newest release, and deploys it only when that release is
newer than the vtium the live site runs, so it never replaces a newer
commit's site with an older release. A release is newer than a describe
when it is newer than the describe's tag: alpha.13 is not newer than
alpha.13-322-g9318fef4b, and alpha.14 is.

Versions compare as semantic versions do: major, minor and patch as
numbers, then a release above its prereleases, then the prerelease's
dot-separated parts, numbers as numbers and below words. A version this
script cannot read stops it with exit status 2, so the workflow never
guesses.
"""

import json
import re
import sys

COMMIT = re.compile(r"[0-9a-f]{40}")
# vMAJOR.MINOR.PATCH, a prerelease, and git describe's -N-gHASH after a tag.
VERSION = re.compile(
    r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
    r"(?:-([0-9A-Za-z]+(?:\.[0-9A-Za-z]+)*))?"
    r"(?:-([0-9]+)-g([0-9a-f]{4,40}))?")


def is_commit(text):
    """Whether text is a full commit SHA: 40 lowercase hex digits and
    nothing else."""
    return COMMIT.fullmatch(text) is not None


def parse(text):
    """(key, describe): a key that orders versions by precedence, and
    whether text is a git describe past a tag. Raises ValueError on text
    that is not a version."""
    m = VERSION.fullmatch(text)
    if m is None:
        raise ValueError(f"{text!r} is not a vtium version, which reads vMAJOR.MINOR.PATCH, "
                         "with a prerelease such as -alpha.13 and git describe's -N-gHASH after it")
    major, minor, patch, pre, distance, _ = m.groups()
    if pre is None:
        # A release sorts above each of its prereleases.
        pre_key = (1,)
    else:
        # A number sorts below a word, and numbers sort as numbers.
        pre_key = (0, tuple((0, int(p), "") if p.isdigit() else (1, 0, p) for p in pre.split(".")))
    return (int(major), int(minor), int(patch), pre_key), distance is not None


def newer(release, live):
    """Whether vtium's release tag release is newer than live, the vtium
    the live site runs: a release tag, a commit's git describe, or "" for
    a site that names none, which any release is newer than."""
    key, describe = parse(release)
    if describe:
        raise ValueError(f"{release!r} is a git describe, and the release must be a tag")
    if live == "":
        return True
    live_key, _ = parse(live)
    # A describe is its tag and commits past it, so a release is newer only
    # when it is newer than that tag.
    return key > live_key


def live(path):
    """The vtium that the site.json at path names: its vtium.tag, which make
    site writes from VTIUM_TAG, or "" when it names none."""
    with open(path, encoding="utf-8") as f:
        manifest = json.load(f)
    return (manifest.get("vtium") or {}).get("tag") or ""


def main(argv):
    usage = "usage: versions.py commit SHA | newer RELEASE LIVE | live SITE_JSON"
    if len(argv) == 2 and argv[0] == "commit":
        print(argv[1])
        return 0 if is_commit(argv[1]) else 1
    try:
        if len(argv) == 3 and argv[0] == "newer":
            print("true" if newer(argv[1], argv[2]) else "false")
            return 0
        if len(argv) == 2 and argv[0] == "live":
            print(live(argv[1]))
            return 0
    except (ValueError, OSError) as err:
        print(f"versions: {err}", file=sys.stderr)
        return 2
    print(usage, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
