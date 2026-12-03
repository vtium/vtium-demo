@echo off
rem run-qemu.bat starts the vtium demo's virtual machine in QEMU on
rem Windows, from the disk beside this file.
rem
rem   run-qemu.bat start [--size WIDTHxHEIGHT] [QEMU option...]
rem   run-qemu.bat --help
rem
rem Run with no arguments or with --help, it prints this help and starts
rem nothing. Only start starts the machine, so open a Command Prompt in
rem this folder and type run-qemu.bat start there.
rem
rem The machine is a PC of QEMU's q35 type with BIOS, 4 CPUs and 2 GiB of
rem memory, the disk on virtio, the display virtio-vga, QEMU's VMware mouse
rem (vmmouse) for the pointer, and QEMU's user networking. The accelerator
rem is the Windows Hypervisor Platform (WHPX) where Windows has it turned
rem on, and else TCG, which emulates each instruction and is much slower.
rem Log in as demo, with no password. In the machine, Ctrl with the mouse
rem wheel makes the text larger or smaller, and so do vtium's keys Ctrl+=
rem and Ctrl+-.
rem
rem The options after start:
rem
rem   --size WIDTHxHEIGHT  the size of the machine's screen in pixels, which
rem                        vtium fills. Without it the screen is 1920x1080.
rem                        Common sizes:
rem                          1024x768   1280x720   1366x768
rem                          1920x1080  2560x1440
rem                        Any size from 32x32 to 8192x8192 works too.
rem                        QEMU's window is as large as the machine's
rem                        screen, so where this computer's screen is
rem                        smaller, give a smaller size, such as
rem                        --size 1366x768 or --size 1280x720, or choose
rem                        Zoom To Fit in the View menu of QEMU's window,
rem                        which scales the screen to fit the window.
rem   QEMU option...       the options after it go to QEMU, such as
rem                        -m 4096 for 4 GiB of memory
rem
rem For example:
rem
rem   run-qemu.bat start
rem   run-qemu.bat start --size 1280x720
rem   run-qemu.bat start --size 1366x768 -m 4096
rem
rem QEMU is the qemu-system-x86_64.exe on the PATH, or else the one QEMU's
rem installer puts in Program Files.
setlocal

rem vtium-demo's build/vm.py puts this file in the QEMU download, with
rem Windows' line ends. The help is the rem block above, from the second
rem line to setlocal, so the help and the file never differ. for /f skips
rem empty lines, so the line after the block is setlocal and not empty.
goto main

:usage
for /f "usebackq skip=1 delims=" %%l in ("%~f0") do (
	set "LINE=%%l"
	setlocal EnableDelayedExpansion
	if /i not "!LINE:~0,3!"=="rem" (endlocal & goto :eof)
	echo(!LINE:~4!
	endlocal
)
goto :eof

rem Pauses where Explorer opened this file, whose window closes when it
rem exits, so that the window stays until a key is pressed.
:pause
setlocal EnableDelayedExpansion
if /i not "!cmdcmdline:/c =!"=="!cmdcmdline!" pause
endlocal
goto :eof

:main
if "%~1"=="" goto help
if "%~1"=="-h" goto help
if "%~1"=="--help" goto help
if "%~1"=="/?" goto help
if "%~1"=="start" goto start
>&2 call :usage
>&2 echo run-qemu.bat: '%~1' is not known; run-qemu.bat start starts the machine
call :pause
exit /b 2

:help
call :usage
call :pause
exit /b 0

:badsize
>&2 echo run-qemu.bat: --size takes WIDTHxHEIGHT from 32x32 to 8192x8192, such as 1280x720, not '%SIZE%'
exit /b 2

rem The arguments after start go to QEMU. The command interpreter splits
rem arguments at commas and equals signs too, so ARGS is the command line
rem after start as it was typed, rather than the arguments joined again.
:start
set "ARGS=%*"
set "ARGS=%ARGS:*start=%"
set "VGA=virtio-vga,xres=1920,yres=1080"
if not "%~2"=="--size" goto run
rem --size WIDTHxHEIGHT, or --size=WIDTHxHEIGHT, which the interpreter
rem splits the same way. virtio-vga offers xres by yres as its display's
rem preferred mode, which vtium uses; the guest's virtio-gpu driver takes
rem 32 to 8192 on each side. The checks are the interpreter's own, without
rem findstr: each side is digits alone, with no leading zero, and at most
rem four of them, which keeps it inside the interpreter's numbers. ARGS
rem loses all up to the size.
set "SIZE=%~3"
set "XRES="
set "YRES="
for /f "tokens=1,2 delims=x" %%a in ("%SIZE%") do (
	set "XRES=%%a"
	set "YRES=%%b"
)
if not "%XRES%x%YRES%"=="%SIZE%" goto badsize
for /f "delims=0123456789" %%c in ("%XRES%%YRES%") do goto badsize
if "%XRES:~0,1%"=="0" goto badsize
if "%YRES:~0,1%"=="0" goto badsize
if not "%XRES:~4%"=="" goto badsize
if not "%YRES:~4%"=="" goto badsize
if %XRES% LSS 32 goto badsize
if %XRES% GTR 8192 goto badsize
if %YRES% LSS 32 goto badsize
if %YRES% GTR 8192 goto badsize
set "VGA=virtio-vga,xres=%XRES%,yres=%YRES%"
call set "ARGS=%%ARGS:*%SIZE%=%%"

:run
set "HERE=%~dp0"
set "QEMU=qemu-system-x86_64.exe"
where /q "%QEMU%" && goto found
set "QEMU=%ProgramFiles%\qemu\qemu-system-x86_64.exe"
if exist "%QEMU%" goto found
echo run-qemu.bat: QEMU is not installed. Install it from https://www.qemu.org/download/#windows and run this file again.
pause
exit /b 1

rem The pointer reaches the machine through QEMU's VMware mouse, which q35
rem has on its PS/2 port, and no USB tablet: vtium reads the input devices
rem there are when it starts, and a USB tablet comes later, as run-qemu.sh
rem says.
:found
echo run-qemu.bat: starting the vtium demo; log in as demo, with no password
"%QEMU%" -name vtium-demo -machine q35 -accel whpx,kernel-irqchip=off -accel tcg -smp 4 -m 2048 -drive "file=%HERE%vtium-demo-vm-x86_64.qcow2,format=qcow2,if=virtio" -device "%VGA%" -netdev user,id=net -device virtio-net-pci,netdev=net %ARGS%
if errorlevel 1 pause
