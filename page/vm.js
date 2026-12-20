// The downloadable virtual machine on the launch page: the paragraph that
// offers it, with a link to each of its files, and the closed section
// "Should I trust this VM?", which shows what the files are built from, how
// to build them again and how to check GitHub's attestation of each.
// Every value comes from site.json's vm, which build/pages.py writes from
// the files and the build's own pins; a site.json with no vm gives no
// offer.
//
// renderVm() builds the elements with the document it is given, so the
// tests run it under Node with a document of their own.

const DEMO_REPOSITORY = "https://github.com/vtium/vtium-demo";
const GUIDE = `${DEMO_REPOSITORY}/blob/main/BUILDING.md#reproduce-the-downloads`;

const megabytes = (bytes) => `${Math.round(bytes / 1e6)} MB`;

// The date of a snapshot.debian.org address, such as
// https://snapshot.debian.org/archive/debian/20261116T000000Z, as
// 2026-11-16, or the address itself when it holds no date.
export function snapshotDate(url) {
  const m = /\/(\d{4})(\d{2})(\d{2})T\d{6}Z\/?$/.exec(url);
  return m ? `${m[1]}-${m[2]}-${m[3]}` : url;
}

// What make vm builds the virtual machine from: the vtium tag a release's
// files were built from, or the commit of a run by hand, whose files are
// the preview prerelease's.
export function vtiumSource(site) {
  const vm = site.vm;
  return vm.release === "preview" ? `COMMIT=${vm.inputs.vtium.commit}` : `TAG=${vm.release}`;
}

// The commands that build the virtual machine's files again from the
// inputs site.json names, and print their SHA-256.
export function rebuildCommands(site) {
  const vm = site.vm;
  return [
    `git clone ${DEMO_REPOSITORY}.git`,
    "cd vtium-demo",
    `git checkout ${vm.inputs.demo.commit}`,
    `make vm ${vtiumSource(site)} OUT=out`,
    "make vm-files OUT=out",
    `sha256sum out/${vm.ova.name} out/${vm.qemu.name}`,
  ];
}

// The command that checks GitHub's attestation of a downloaded file.
export function verifyCommand(site, file) {
  return `gh attestation verify ${file.name} -R ${site.vm.repository}`;
}

// An element of doc: tag, its attributes, and its children, each an
// element or a text.
function h(doc, tag, attrs, ...children) {
  const e = doc.createElement(tag);
  for (const [k, v] of Object.entries(attrs ?? {})) e.setAttribute(k, v);
  for (const child of children) e.append(typeof child === "string" ? doc.createTextNode(child) : child);
  return e;
}

function link(doc, href, text) {
  return h(doc, "a", { href }, text);
}

function code(doc, text) {
  return h(doc, "code", {}, text);
}

// The offer, one paragraph with a link to each file and its size, and the
// content of the trust section, from site.json's vm: { offer, proof }, or
// null when site.json names no virtual machine.
export function renderVm(doc, site) {
  const vm = site?.vm;
  if (!vm?.ova || !vm?.qemu || !vm?.inputs) return null;
  const { base, snapshot, vtium, demo } = vm.inputs;

  const offer = h(doc, "p", {},
    "For offline use, download the x86-64 virtual machine. Choose the ",
    link(doc, vm.ova.url, "OVA for VirtualBox and VMware"), ` (${megabytes(vm.ova.bytes)}) or the `,
    link(doc, vm.qemu.url, "zip for QEMU"), ` (${megabytes(vm.qemu.bytes)}). `,
    "Log in as ", code(doc, "demo"), " without a password. The account has passwordless sudo inside the VM.");

  const vtiumName = site.vtium?.tag ? `vtium ${site.vtium.tag}` : "vtium";
  const proof = [
    h(doc, "p", {}, "You can verify the downloads for ", link(doc, vm.page, vm.release),
      " with GitHub or rebuild them from the same sources."),
    h(doc, "h3", {}, "What’s in the VM"),
    h(doc, "ul", {},
      h(doc, "li", {}, link(doc, base.source, "Debian’s amd64 base image"), " ",
        code(doc, "debian:trixie-slim"), " version ", base.version, ". SHA-256 ", code(doc, base.sha256), "."),
      h(doc, "li", {}, "Packages from ", link(doc, snapshot, `Debian’s snapshot of ${snapshotDate(snapshot)}`), "."),
      h(doc, "li", {}, `${vtiumName}, built from `, link(doc, vtium.source, `vtium's commit ${vtium.commit.slice(0, 12)}`), "."),
      h(doc, "li", {}, "The demo builder at ", link(doc, demo.source, `commit ${demo.commit.slice(0, 12)}`), ".")),
    h(doc, "h3", {}, "Rebuild the VM"),
    h(doc, "p", {}, "The release workflow builds the disk and both downloads twice and compares the results. ",
      "Use the same versions of mtools, qemu-img and zlib to reproduce the exact bytes. See the ",
      link(doc, GUIDE, "build instructions"), " for the Debian 13 environment and tools."),
    h(doc, "pre", {}, code(doc, rebuildCommands(site).join("\n"))),
    h(doc, "p", {}, "Compare your SHA-256 hashes with ", link(doc, vm.sums.url, vm.sums.name), "."),
    h(doc, "ul", {}, h(doc, "li", {}, "OVA ", code(doc, vm.ova.sha256)), h(doc, "li", {}, "QEMU zip ", code(doc, vm.qemu.sha256))),
    h(doc, "h3", {}, "Check GitHub’s attestation"),
    h(doc, "p", {}, "Run the command for your file with the GitHub CLI. It checks the file against a signed build record ",
      "that identifies the repository, commit and workflow run."),
    h(doc, "pre", {}, code(doc, [vm.ova, vm.qemu].map((f) => verifyCommand(site, f)).join("\n"))),
  ];
  return { offer, proof };
}
