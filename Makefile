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
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*## "}; {printf "  %-8s %s\n", $$1, $$2}'

image: ## Build OUT/vtium-demo-aarch64.cpio.gz from VTIUM=DIR, TAG=TAG or COMMIT=SHA
	$(need-source)
	$(PY) build/demo.py image $(SOURCE) --out $(OUT)

test: ## Test the builder's format and safety code, with no network and no vtium build
	$(PY) -m unittest discover -s tests -p 'test_*.py'

check: ## Build the image twice from VTIUM=DIR, TAG=TAG or COMMIT=SHA, check that both are the same bytes, and check the image's licence list and texts, locale mode scripts, binaries, owners and modes
	$(need-source)
	tests/check $(OUT) $(VTIUM_SRC) $(SOURCE)
