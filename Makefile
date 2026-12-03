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
# The image make image builds: debian, Debian 13's root with a vtium that
# draws with its CPU path, on an EROFS disk labelled kwroot, gpu, the same
# root with trixie's Mesa and a vtium that draws with its GPU path, or vm,
# the GPU root for x86_64 as a tar archive, the root of the downloadable
# virtual machine (build/flavours.py, build/root.py). make check builds and
# checks each of FLAVOURS, by default the two a release carries.
FLAVOUR ?= debian
FLAVOURS ?= debian gpu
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

image: ## Build the Debian root OUT/vtium-demo-debian-aarch64.erofs from VTIUM=DIR, TAG=TAG or COMMIT=SHA, with FLAVOUR=gpu the GPU root OUT/vtium-demo-gpu-aarch64.erofs (both need mkfs.erofs), or with FLAVOUR=vm the virtual machine's root OUT/vtium-demo-vm-x86_64.tar
	$(need-source)
	$(PY) build/demo.py image $(SOURCE) --out $(OUT) --flavour $(FLAVOUR)

test: ## Test the builder's format and safety code, with no network and no vtium build
	$(PY) -m unittest discover -s tests -p 'test_*.py'

check: ## Build each image of FLAVOURS (debian gpu, or vm) twice from VTIUM=DIR, TAG=TAG or COMMIT=SHA, check that both builds are the same bytes, and check each image's licence list and texts, locale mode scripts, binaries, owners and modes
	$(need-source)
	tests/check $(OUT) $(VTIUM_SRC) '$(FLAVOURS)' $(SOURCE)

# The downloadable virtual machine's disk, which build/vm.py writes from the
# VM flavour's root, its two downloads, which build/vm.py writes from the
# disk, and the folders of the boot checks' serial logs and screens.
# ACCEL=kvm or ACCEL=tcg names QEMU's accelerator; by default the checks use
# KVM where /dev/kvm opens and TCG elsewhere.
DISK := $(OUT)/vtium-demo-vm-x86_64.img
OVA := $(OUT)/vtium-demo-vm-x86_64.ova
QEMU_ZIP := $(OUT)/vtium-demo-vm-x86_64-qemu.zip
ACCEL ?=

.PHONY: vm vm-boot vm-files vm-boot-files
vm: ## Build the virtual machine's disk OUT/vtium-demo-vm-x86_64.img from VTIUM=DIR, TAG=TAG or COMMIT=SHA: the VM flavour's root, Debian's kernel, a busybox initramfs and syslinux on a 2 GiB raw disk that boots with BIOS (needs mtools and mkfs.ext4 from e2fsprogs 1.47.1 or later)
	$(need-source)
	$(PY) build/demo.py image $(SOURCE) --out $(OUT) --flavour vm
	$(PY) build/vm.py --out $(OUT)

vm-boot: ## Boot OUT/vtium-demo-vm-x86_64.img in QEMU, log in as demo through QMP, and check the login prompt, the welcome and tty2's vtium; the serial log and screens go to OUT/vm-boot
	ACCEL='$(ACCEL)' $(PY) tests/boot_vm.py $(DISK) $(OUT)/vm-boot

vm-files: ## Write the downloads from make vm's disk: OUT/vtium-demo-vm-x86_64.ova for VirtualBox and VMware, and OUT/vtium-demo-vm-x86_64-qemu.zip for QEMU (needs qemu-img, mtools and debugfs from e2fsprogs)
	$(PY) build/vm.py files --out $(OUT)

vm-boot-files: ## Boot the VMDK out of OUT's OVA and, with the zip's own run-qemu.sh, the qcow2 out of OUT's zip, each checked as make vm-boot checks the disk, into OUT/vm-boot-ova and OUT/vm-boot-zip
	ACCEL='$(ACCEL)' $(PY) tests/boot_vm.py --ova $(OVA) $(OUT)/vm-boot-ova
	$(PY) tests/boot_vm.py --zip $(QEMU_ZIP) $(OUT)/vm-boot-zip

# The launch page's site. IMAGE is a folder that holds the files of a
# vtium-demo release: the Debian root and licences-debian.tsv, the GPU root
# and licences-gpu.tsv, and SHA256SUMS. SITE is the folder the site is
# written to, which actions/upload-pages-artifact uploads.
# VTIUM_TAG names the vtium the images were built from, which the page
# shows: a release tag, or a commit's git describe, such as
# v0.1.0-alpha.13-322-g9318fef4b.
IMAGE ?= $(OUT)/release
SITE ?= $(OUT)/site
VTIUM_TAG ?=
# Where the page fetches the large files from, the Debian and GPU roots and
# the site's copy of Debian: ./, the site itself, or an https address ending in
# / that serves the same files at the same paths, such as a Cloudflare R2
# bucket.
LARGE_FILES ?= ./
# The virtual machine's files that the page links: VM is a folder that holds
# the OVA, the QEMU zip and SHA256SUMS-vm, and VM_RELEASE the vtium-demo
# release they are published as, vtium's tag, or preview, the rolling
# prerelease of a run by hand that builds a vtium commit. With no VM, the
# page links no virtual machine.
VM ?=
VM_RELEASE ?=
PORT ?= 8000

.PHONY: release-files site serve
release-files: ## Write OUT/release from OUT's last make image of each flavour: the Debian root and licences-debian.tsv, the GPU root and licences-gpu.tsv, and SHA256SUMS, as a release carries them
	rm -rf $(OUT)/release && mkdir -p $(OUT)/release
	cp $(OUT)/vtium-demo-debian-aarch64.erofs $(OUT)/release/
	cp $(OUT)/work-debian/root/usr/share/vtium-demo/licences.tsv $(OUT)/release/licences-debian.tsv
	cp $(OUT)/vtium-demo-gpu-aarch64.erofs $(OUT)/release/
	cp $(OUT)/work-gpu/root/usr/share/vtium-demo/licences.tsv $(OUT)/release/licences-gpu.tsv
	cd $(OUT)/release && sha256sum * > SHA256SUMS

site: ## Assemble the launch page's site in SITE from page/, the pinned unkernel files, the release files in IMAGE and the site's copy of Debian, with the large files' address LARGE_FILES, and with VM=DIR VM_RELEASE=NAME the links to the virtual machine's files
	$(PY) build/pages.py --image $(IMAGE) --site $(SITE) --out $(OUT) --tag '$(VTIUM_TAG)' --large-files '$(LARGE_FILES)' --vm '$(VM)' --vm-release '$(VM_RELEASE)'

serve: ## Serve SITE at http://localhost:PORT/ (8000), answering Range requests as GitHub Pages does, with the COOP and COEP headers that make the page cross-origin isolated
	$(PY) build/serve.py --port $(PORT) --directory $(SITE)
