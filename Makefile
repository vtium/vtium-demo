# vtium-demo's task runner; `make help` lists the targets.
#
# The image is built from a vtium checkout, VTIUM=DIR, from a vtium tag,
# TAG=TAG, or from a vtium commit named by its full SHA, COMMIT=SHA. The
# builder clones a tag or a commit once into OUT/src. OUT holds the
# downloads, the Rust builds and the image: on a machine with the build
# volume /data/1/cargo, OUT is /data/1/cargo/vtium/vtium-demo, and elsewhere
# out/ beside this file.

.DEFAULT_GOAL := help

BUILD_VOLUME := /data/1/cargo
OUT ?= $(if $(wildcard $(BUILD_VOLUME)/.),$(BUILD_VOLUME)/vtium/vtium-demo,$(CURDIR)/out)
VTIUM ?=
TAG ?=
COMMIT ?=
# The image make image builds: cpu, the image that draws with vtium's CPU
# path, gpu, the image that draws with its GPU path, with its Mesa disk, or
# debian, Debian 13's root with vtium on an EROFS disk labelled kwroot
# (build/flavours.py, build/root.py). make check builds and checks each of
# FLAVOURS.
FLAVOUR ?= cpu
FLAVOURS ?= cpu gpu
PY := python3 -E -s

ifneq ($(TAG),)
ifneq ($(COMMIT),)
$(error name one vtium to build: TAG=$(TAG) or COMMIT=$(COMMIT), not both)
endif
SOURCE := --tag $(TAG)
VTIUM_SRC := $(OUT)/src/vtium-$(TAG)
else ifneq ($(COMMIT),)
SOURCE := --commit $(COMMIT)
VTIUM_SRC := $(OUT)/src/vtium-$(COMMIT)
else
SOURCE := --vtium $(VTIUM)
VTIUM_SRC := $(VTIUM)
endif

define need-source
@[ -n '$(VTIUM)$(TAG)$(COMMIT)' ] || { echo "name the vtium to build: make $@ VTIUM=DIR, make $@ TAG=TAG or make $@ COMMIT=SHA" >&2; exit 1; }
endef

.PHONY: help image test check
help: ## List the targets
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*## "}; {printf "  %-13s %s\n", $$1, $$2}'

image: ## Build OUT/vtium-demo-aarch64.cpio.gz from VTIUM=DIR, TAG=TAG or COMMIT=SHA, with FLAVOUR=gpu the GPU image OUT/vtium-demo-gpu-aarch64.cpio.gz and its disk OUT/vtium-demo-gpu-mesa.erofs, or with FLAVOUR=debian the Debian root OUT/vtium-demo-debian-aarch64.erofs (both need mkfs.erofs)
	$(need-source)
	$(PY) build/demo.py image $(SOURCE) --out $(OUT) --flavour $(FLAVOUR)

test: ## Test the builder's format and safety code, with no network and no vtium build
	$(PY) -m unittest discover -s tests -p 'test_*.py'

check: ## Build each image of FLAVOURS (cpu gpu, or add debian) twice from VTIUM=DIR, TAG=TAG or COMMIT=SHA, check that both builds are the same bytes, and check each image's licence list and texts, locale mode scripts, binaries, owners and modes
	$(need-source)
	tests/check $(OUT) $(VTIUM_SRC) '$(FLAVOURS)' $(SOURCE)

# The launch page's site. IMAGE is a folder that holds the files of a
# vtium-demo release: the CPU image and licences.tsv, the GPU image, its disk
# and licences-gpu.tsv, and the Debian root and licences-debian.tsv when the
# release has them, and SHA256SUMS. SITE is the
# folder the site is written to, which actions/upload-pages-artifact uploads.
# VTIUM_TAG names the vtium the images were built from, which the page
# shows: a release tag, or a commit's git describe, such as
# v0.1.0-alpha.13-322-g9318fef4b.
IMAGE ?= $(OUT)/release
SITE ?= $(OUT)/site
VTIUM_TAG ?=
# Where the page fetches the large files from, the Debian root and the
# site's copy of Debian: ./, the site itself, or an https address ending in
# / that serves the same files at the same paths, such as a Cloudflare R2
# bucket.
LARGE_FILES ?= ./
PORT ?= 8000

.PHONY: release-files site serve
release-files: ## Write OUT/release from OUT's last make image of each flavour: the CPU image and licences.tsv, the GPU image, its disk and licences-gpu.tsv, and the Debian root and licences-debian.tsv when OUT holds them, and SHA256SUMS, as a release carries them
	rm -rf $(OUT)/release && mkdir -p $(OUT)/release
	cp $(OUT)/vtium-demo-aarch64.cpio.gz $(OUT)/work/root/usr/share/vtium-demo/licences.tsv $(OUT)/release/
	if [ -f $(OUT)/vtium-demo-gpu-aarch64.cpio.gz ]; then \
		cp $(OUT)/vtium-demo-gpu-aarch64.cpio.gz $(OUT)/vtium-demo-gpu-mesa.erofs $(OUT)/release/ && \
		cp $(OUT)/work-gpu/root/usr/share/vtium-demo/licences.tsv $(OUT)/release/licences-gpu.tsv; fi
	if [ -f $(OUT)/vtium-demo-debian-aarch64.erofs ]; then \
		cp $(OUT)/vtium-demo-debian-aarch64.erofs $(OUT)/release/ && \
		cp $(OUT)/work-debian/root/usr/share/vtium-demo/licences.tsv $(OUT)/release/licences-debian.tsv; fi
	cd $(OUT)/release && sha256sum * > SHA256SUMS

site: ## Assemble the launch page's site in SITE from page/, the pinned unkernel files and the release files in IMAGE, with the site's copy of Debian when IMAGE holds the Debian root, and the large files' address LARGE_FILES
	$(PY) build/pages.py --image $(IMAGE) --site $(SITE) --out $(OUT) --tag '$(VTIUM_TAG)' --large-files '$(LARGE_FILES)'

serve: ## Serve SITE at http://localhost:PORT/ (8000), answering Range requests as GitHub Pages does, with the COOP and COEP headers that make the page cross-origin isolated
	$(PY) build/serve.py --port $(PORT) --directory $(SITE)
