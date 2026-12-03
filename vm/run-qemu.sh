#!/bin/sh
# run-qemu.sh starts the vtium demo's virtual machine in QEMU, on Linux or
# macOS, from the disk beside this script.
#
#   ./run-qemu.sh start [--size WIDTHxHEIGHT] [--gl] [QEMU option...]
#   ./run-qemu.sh --help
#
# Run with no arguments or with --help, it prints this help and starts
# nothing. Only start starts the machine.
#
# The machine is a PC of QEMU's q35 type with BIOS, 4 CPUs and 2 GiB of
# memory, the disk on virtio, the display virtio-vga, QEMU's VMware mouse
# (vmmouse) for the pointer, and QEMU's user networking, through which the
# machine reaches the network as a program on this computer does. The
# accelerator is KVM on Linux where /dev/kvm opens, HVF on an Intel Mac, and
# else TCG, which emulates each instruction and is much slower. Log in as
# demo, with no password. In the machine, Ctrl with the mouse wheel makes
# the text larger or smaller, and so do vtium's keys Ctrl+= and Ctrl+-.
#
# The options after start:
#
#   --size WIDTHxHEIGHT  the size of the machine's screen in pixels, which
#                        vtium fills. Without it the screen is 1920x1080.
#                        Common sizes:
#                          1024x768   1280x720   1366x768
#                          1920x1080  2560x1440
#                        Any size from 32x32 to 8192x8192 works too.
#                        QEMU's window is as large as the machine's
#                        screen, so where this computer's screen is
#                        smaller, give a smaller size, such as
#                        --size 1366x768 or --size 1280x720, or choose
#                        Zoom To Fit in the View menu of QEMU's window,
#                        which scales the screen to fit the window.
#   --gl                 give the machine a GPU through virgl
#                        (virtio-vga-gl), which vtium's GPU path draws
#                        with; on Linux, with a QEMU built with
#                        virglrenderer and its GTK display
#   QEMU option...       the options after these go to QEMU, such as
#                        -m 4096 for 4 GiB of memory
#
# For example:
#
#   ./run-qemu.sh start
#   ./run-qemu.sh start --size 1280x720
#   ./run-qemu.sh start --size 1366x768 -m 4096
#
# QEMU=PATH names the QEMU to run, by default qemu-system-x86_64:
#
#   QEMU=/opt/qemu/bin/qemu-system-x86_64 ./run-qemu.sh start

# vtium-demo's build/vm.py puts this script in the QEMU download. The help
# is the comment block above, from the second line to the first line that
# is not a comment, so the help and the script never differ.

set -eu

usage() {
	awk 'NR == 1 { next } !/^#/ { exit } { sub(/^# ?/, ""); print }' "$0"
}

# WIDTHxHEIGHT, each side from 32 to 8192, the sides the guest's virtio-gpu
# driver takes. Four digits at most keep each number inside the shell's
# arithmetic.
size_ok() {
	case $1 in *x*) ;; *) return 1 ;; esac
	for side in "${1%x*}" "${1#*x}"; do
		case $side in "" | 0* | *[!0-9]* | ?????*) return 1 ;; esac
		[ "$side" -ge 32 ] && [ "$side" -le 8192 ] || return 1
	done
}

[ $# -gt 0 ] || set -- --help
case $1 in
-h | --help)
	usage
	exit 0 ;;
start)
	shift ;;
*)
	usage >&2
	echo "run-qemu.sh: '$1' is not known; ./run-qemu.sh start starts the machine" >&2
	exit 2 ;;
esac

display=virtio-vga
gl=
size=1920x1080
while [ $# -gt 0 ]; do
	case $1 in
	--gl)
		gl=1
		shift ;;
	--size)
		size=${2-}
		shift $(($# < 2 ? 1 : 2)) ;;
	--size=*)
		size=${1#--size=}
		shift ;;
	*)
		break ;;
	esac
done

if [ "$gl" ]; then
	display=virtio-vga-gl
	set -- -display gtk,gl=on "$@"
fi
# virtio-vga offers xres by yres as its display's preferred mode, which
# vtium uses.
if ! size_ok "$size"; then
	echo "run-qemu.sh: --size takes WIDTHxHEIGHT from 32x32 to 8192x8192, such as 1280x720, not '$size'" >&2
	exit 2
fi
display=$display,xres=${size%x*},yres=${size#*x}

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
#
# The pointer reaches the machine through QEMU's VMware mouse, which q35
# has on its PS/2 port, and no USB tablet. vtium reads the input devices
# there are when it starts, and the machine has no udev to tell it of a
# device that comes later. A USB tablet comes about a second after vtium
# starts, and QEMU would send it the pointer, so the mouse would do nothing
# in vtium.
if [ "$accel" = tcg ]; then cpu=qemu64; else cpu=host; fi

echo "run-qemu.sh: starting the vtium demo with $accel; log in as demo, with no password" >&2
exec "${QEMU:-qemu-system-x86_64}" -name vtium-demo \
	-machine q35 -accel "$accel" -cpu "$cpu" -smp 4 -m 2048 \
	-drive "file=$disk,format=qcow2,if=virtio" \
	-device "$display" \
	-netdev user,id=net -device virtio-net-pci,netdev=net \
	"$@"
