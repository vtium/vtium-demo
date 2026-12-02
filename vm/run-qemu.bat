@echo off
rem Starts the vtium demo's virtual machine in QEMU on Windows, from the
rem disk beside this file. vtium-demo's build/vm.py puts this file in the
rem QEMU download.
rem
rem The machine is a PC of QEMU's q35 type with BIOS, 4 CPUs and 2 GiB of
rem memory, the disk on virtio, the display virtio-vga, a USB tablet for the
rem mouse, and QEMU's user networking. The accelerator is the Windows
rem Hypervisor Platform (WHPX) where Windows has it turned on, and else
rem TCG, which emulates each instruction and is much slower.
rem
rem Options after the file's name are passed to QEMU. QEMU is the
rem qemu-system-x86_64.exe on the PATH, or else the one QEMU's installer
rem puts in Program Files.

setlocal
set "HERE=%~dp0"
set "QEMU=qemu-system-x86_64.exe"
where /q "%QEMU%" && goto run
set "QEMU=%ProgramFiles%\qemu\qemu-system-x86_64.exe"
if exist "%QEMU%" goto run
echo run-qemu.bat: QEMU is not installed. Install it from https://www.qemu.org/download/#windows and run this file again.
pause
exit /b 1

:run
echo run-qemu.bat: starting the vtium demo; log in as demo, with no password
"%QEMU%" -name vtium-demo -machine q35 -accel whpx,kernel-irqchip=off -accel tcg -smp 4 -m 2048 -drive "file=%HERE%vtium-demo-vm-x86_64.qcow2,format=qcow2,if=virtio" -device virtio-vga -device qemu-xhci -device usb-tablet -netdev user,id=net -device virtio-net-pci,netdev=net %*
if errorlevel 1 pause
