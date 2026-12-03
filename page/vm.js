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
const README = `${DEMO_REPOSITORY}#the-virtual-machines-downloads`;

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
    "You can also try the demo offline, as a virtual machine on your own computer. "
    + "It runs far faster than in the browser, because it runs on your computer's own processor. "
    + "It is more like a typical Linux distribution, where you can install other packages and applications with apt. "
    + "Download the ",
    link(doc, vm.ova.url, "OVA for VirtualBox and VMware"), ` (${megabytes(vm.ova.bytes)}) or the `,
    link(doc, vm.qemu.url, "zip for QEMU"), ` (${megabytes(vm.qemu.bytes)}).`);

  const vtiumName = site.vtium?.tag ? `vtium ${site.vtium.tag}` : "vtium";
  const proof = [
    h(doc, "p", {}, "Every input of the virtual machine is pinned, so anyone can build it again and compare the result. "
      + "The files are published as the vtium-demo release ", link(doc, vm.page, vm.release), "."),
    h(doc, "h3", {}, "What it is built from"),
    h(doc, "ul", {},
      h(doc, "li", {}, "Debian's own trixie-slim root for amd64, version ", base.version,
        ", which Debian builds for its official ", code(doc, "debian:trixie-slim"), " image. Its SHA-256 is ",
        code(doc, base.sha256), ". ", link(doc, base.source, "Debian's build of it"), " is on GitHub."),
      h(doc, "li", {}, "Debian 13's packages from ", link(doc, snapshot, `Debian's snapshot of ${snapshotDate(snapshot)}`),
        ", each pinned by its SHA-256."),
      h(doc, "li", {}, `${vtiumName}, built from `, link(doc, vtium.source, `vtium's commit ${vtium.commit.slice(0, 12)}`), "."),
      h(doc, "li", {}, "vtium-demo's builder at ", link(doc, demo.source, `commit ${demo.commit.slice(0, 12)}`), ".")),
    h(doc, "h3", {}, "Build it again"),
    h(doc, "p", {}, "The build fixes every time and every random value, so two builds from these inputs with the same tools "
      + "give the same bytes. The release's run built the disk and both files twice and compared them. "
      + "These commands build the files again and print their SHA-256:"),
    h(doc, "pre", {}, code(doc, rebuildCommands(site).join("\n"))),
    h(doc, "p", {}, "Compare them with the files' own: ",
      code(doc, vm.ova.sha256), " for the OVA, and ", code(doc, vm.qemu.sha256), " for the zip, as ",
      link(doc, vm.sums.url, vm.sums.name), " lists them. "
      + "Other versions of mtools, qemu-img or zlib write other bytes for the same disk, "
      + "so the release's run writes the disk and the files in Debian 13's container image, with tools from the same snapshot. ",
      link(doc, README, "vtium-demo's README"), " says how, and lists the tools the build needs."),
    h(doc, "h3", {}, "Check GitHub's attestation"),
    h(doc, "p", {}, "When vtium-demo's workflow on GitHub built the files, GitHub signed a build provenance attestation of each. "
      + "It records the file's SHA-256 and the repository, commit and workflow run that built it. "
      + "Check a downloaded file with GitHub's command-line tool:"),
    h(doc, "pre", {}, code(doc, [vm.ova, vm.qemu].map((f) => verifyCommand(site, f)).join("\n"))),
    h(doc, "p", {}, "The check passes only for a file with exactly the bytes that vtium-demo's own workflow built."),
  ];
  return { offer, proof };
}
