The vtium demo's virtual machine, for QEMU
==========================================

This folder holds the vtium demo as a virtual machine for QEMU. vtium is a
terminal that runs on a Linux virtual terminal (VT) in place of the login
prompt. The machine runs Debian 13 (trixie), and vtium starts on its first
two VTs. https://github.com/vtium/vtium-demo builds it, and
https://github.com/vtium/vtium is vtium itself.

The files:

  vtium-demo-vm-x86_64.qcow2   the machine's disk, which holds 2 GiB and
                               keeps every change you make
  run-qemu.sh                  starts the machine on Linux and macOS
  run-qemu.bat                 starts the machine on Windows
  licences.tsv                 the licence and source of each file on the
                               disk's root, which the machine also holds at
                               /usr/share/vtium-demo/licences.tsv
  licences-boot.tsv            the same for the disk's boot partition: the
                               boot loader, the kernel and the initramfs
  README.txt                   this file


Starting it
-----------

The scripts start QEMU's qemu-system-x86_64 as a PC with BIOS, 4 CPUs and
2 GiB of memory. Run with no arguments, each prints its help and starts
nothing; the word start starts the machine.

On Linux, install QEMU, such as Debian's and Ubuntu's qemu-system-x86, and
run ./run-qemu.sh start in this folder. It uses KVM where you may open
/dev/kvm, which on most distributions means being in the kvm group.

On macOS, install QEMU, for example with Homebrew's "brew install qemu", and
run ./run-qemu.sh start. An Intel Mac runs the machine with its hypervisor
(HVF). A Mac with Apple silicon emulates the PC, so the machine is much
slower there.

On Windows, install QEMU from https://www.qemu.org/download/#windows, open
a Command Prompt in this folder and run run-qemu.bat start. It uses the
Windows Hypervisor Platform where that Windows feature is turned on, and
else emulates the PC, which is much slower.

The machine's screen is 1920x1080, and QEMU's window is as large. Where
your screen is smaller, --size after start sets a smaller size, in pixels,
and vtium fills it:

  ./run-qemu.sh start --size 1366x768
  run-qemu.bat start --size 1280x720

The common sizes are 1024x768, 1280x720, 1366x768, 1920x1080 and
2560x1440, and any size from 32x32 to 8192x8192 works too. Zoom To Fit, in
the View menu of QEMU's window, scales the screen to fit the window
instead.

Options after these go to QEMU, such as "-m 4096" for 4 GiB of memory:
./run-qemu.sh start -m 4096. QEMU=PATH before ./run-qemu.sh names another
QEMU.


Using it
--------

vtium shows its login prompt on the first VT. Log in as demo, with no
password, and the welcome says what to try. demo has passwordless sudo:
sudo runs a command as root without asking for a password, such as
"sudo apt install htop". The second VT has a vtium of its own, which
Ctrl+Alt+F2 shows where QEMU's window passes the keys on to the machine.
The keyboard layout is English (US).

Ctrl with the mouse wheel makes the text larger or smaller, and so do
vtium's keys Ctrl+= and Ctrl+-. The size lasts until you log out.

The machine reaches the network through QEMU's user networking, as a program
on your computer does, and nothing outside reaches into it. apt installs
Debian's packages from Debian's snapshot of the date the root was built.

The disk keeps what you change. To start again from the beginning, unpack
this download again.


vtium's GPU path
----------------

The scripts give the machine virtio-vga, a display with no GPU, and vtium
draws with its CPU path. vtium is built with its GPU path too, which it
uses where the machine has a GPU. On Linux, with a QEMU built with
virglrenderer and its GTK display, ./run-qemu.sh start --gl gives the
machine virtio-vga-gl, which runs the guest's OpenGL on your computer's
GPU, and vtium then draws with its GPU path.
