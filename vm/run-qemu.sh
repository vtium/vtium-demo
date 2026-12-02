#!/bin/sh
# Starts the vtium demo's virtual machine in QEMU, on Linux or macOS, from
# the disk beside this script. vtium-demo's build/vm.py puts this script in
# the QEMU download.
#
# The machine is a PC of QEMU's q35 type with BIOS, 4 CPUs and 2 GiB of
# memory, the disk on virtio, the display virtio-vga, a USB tablet for the
# mouse, and QEMU's user networking, through which the machine reaches the
# network as a program on this computer does. The accelerator is KVM on
# Linux where /dev/kvm opens, HVF on an Intel Mac, and else TCG, which
# emulates each instruction and is much slower.
#
#   ./run-qemu.sh            start the machine
#   ./run-qemu.sh --gl       on Linux, give it a GPU through virgl
#                            (virtio-vga-gl), which vtium's GPU path draws with
#   ./run-qemu.sh OPTION...  pass further options to QEMU
#
# QEMU=PATH names the QEMU to run, by default qemu-system-x86_64.

set -eu

here=$(cd "$(dirname "$0")" && pwd)
# QEMU reads a comma in a file name as two commas.
disk=$(printf '%s\n' "$here/vtium-demo-vm-x86_64.qcow2" | sed 's/,/,,/g')

case $(uname -s) in
Linux)
	if [ -r /dev/kvm ] && [ -w /dev/kvm ]; then accel=kvm; else accel=tcg; fi ;;
Darwin)
	if [ "$(uname -m)" = x86_64 ]; then accel=hvf; else accel=tcg; fi ;;
*)
	accel=tcg ;;
esac
# A hardware accelerator runs the host's own CPU; TCG emulates QEMU's
# default one.
if [ "$accel" = tcg ]; then cpu=qemu64; else cpu=host; fi

display=virtio-vga
if [ "${1:-}" = --gl ]; then
	shift
	display=virtio-vga-gl
	set -- -display gtk,gl=on "$@"
fi

echo "run-qemu.sh: starting the vtium demo with $accel; log in as demo, with no password" >&2
exec "${QEMU:-qemu-system-x86_64}" -name vtium-demo \
	-machine q35 -accel "$accel" -cpu "$cpu" -smp 4 -m 2048 \
	-drive "file=$disk,format=qcow2,if=virtio" \
	-device "$display" \
	-device qemu-xhci -device usb-tablet \
	-netdev user,id=net -device virtio-net-pci,netdev=net \
	"$@"
