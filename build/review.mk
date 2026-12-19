# From alpha.15 the review needs the test card. As a prerequisite of
# install-tree this build inherits its linker and pkg-config settings.
# config-release fetches the guest's sysroot even under make -j.
ifneq ($(wildcard tools/vt/card.map),)
install-tree: demo-review
DEMO_SPECIMENS := $(or $(CARGO_TARGET_DIR),target)/$(INSTALL_TARGET)/release/specimens
.PHONY: demo-review
demo-review: config-release
	cargo build --release -p vtium-specimens --bin specimens --target $(INSTALL_TARGET)
	$(call check-glibc,$(DEMO_SPECIMENS))
	install -Dm755 $(DEMO_SPECIMENS) $(DESTDIR)/usr/lib/vtium-demo/specimens
endif
