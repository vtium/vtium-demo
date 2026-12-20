# VTium demo

[Start in your browser](https://vtium.github.io/vtium-demo/) · [Download the virtual machine](https://github.com/vtium/vtium-demo/releases) · [Build the demo](BUILDING.md)

[vtium](https://github.com/vtium/vtium) is a terminal for the Linux console. Both demos start Debian 13 and let you try vtium without changing your computer’s login screen.

## Your first login

1. Open the [browser demo](https://vtium.github.io/vtium-demo/) and choose **Start the demo**, or [start the VM](#the-virtual-machines-downloads).
2. Click the console, type `demo` at the login prompt, and press Enter. There’s no password.
3. The welcome screen shows Earth and greetings in twelve languages. Run `vtium-demo-help` at the shell prompt to bring it back.
4. Run `vtium-demo-boing --shell`. Try `ls -l /etc` and watch the text scroll below the bouncing ball. Type `exit` to return to the original shell.

## Try larger text

A *look* combines a font set, size, colors, and effects. You can try a look for one session without changing the system configuration.

1. Run `vtium-config tui` and press Alt+L to open **Looks**.
2. Highlight `cullet-large` and press `u` to preview the larger text.
3. Press `k` during the countdown to keep the look until logout, or wait for the previous look to return.
4. In the VM, you can save the look for future logins. Press Ctrl+S to review your changes, then Ctrl+S again to save. Follow the prompts on the console.
5. Press `q` to quit. If you have unsaved changes, press `q` again to discard them or Ctrl+C to keep the draft for later.

## More to try

| Run this at the shell prompt | What to look for |
|---|---|
| `vtium-gallery /usr/share/vtium-demo/pictures` | Two NASA photographs appear as thumbnails in the terminal. |
| `vtium-demo-video` | Watch a [ray-traced animation](assets/README.md). Press any key to stop. |
| `vtium-demo-boing` | The [Boing Ball](programs/boing/README.md) runs on its own. Press `q` to quit. |
| `vtium-config fonts` | See which font sets are available and which files they need. |
| `. /usr/share/vtium-demo/locale/ja.sh` | Press `k` to keep the Japanese font and set `LANG` in this shell. The keyboard layout stays the same. |
| `vtium-review` | Check the display page by page. Answer `y` or `n` on each page, or press `q` to stop. |

For another language, keep the leading dot and space and replace `ja.sh` with `ar.sh` (Arabic), `de.sh` (German), `he.sh` (Hebrew), or `hi.sh` (Hindi).

The review may offer to download extra fonts (81 MB). Press Enter to skip the download. The review substitutes fonts where possible and skips pages that still need missing files. Run `vtium-review guides` for guided checks or `vtium-review show` to see your last answers.

## In the browser

The page checks for JavaScript Promise Integration (JSPI) and lists compatible browsers if yours lacks it. The demo selects the [GPU image](https://vtium.github.io/vtium-demo/?gpu) when WebGL2 is available. Choose the [CPU image](https://vtium.github.io/vtium-demo/?gpu=0) for a smaller download. Check the estimated download size above the console before you start.

[unkernel](https://github.com/pithings/unkernel) emulates an ARM computer in WebAssembly. Even a keystroke goes through Linux and vtium before the browser displays the next frame. If typing feels slow, try the VM on a computer with x86-64 hardware virtualization.

- The **keyboard layout** follows your browser language for Arabic, German, Hebrew, Hindi, and Japanese. Other languages use US English.
- You get **one console** without sudo. The guest can fetch the review fonts from the site but has no general internet access.
- The page tells you whether the browser can **save changes**. Each image has its own storage. A new release starts with a clean disk. A second tab using the same image loses its changes when you close it. Clearing site data removes saved files.

## The virtual machine's downloads

Choose the [demo release](https://github.com/vtium/vtium-demo/releases) with the vtium version you want. For the same version as the browser demo, use the download links on the [launch page](https://vtium.github.io/vtium-demo/#vm).

| Your software | Download | How to start |
|---|---|---|
| VirtualBox or VMware | `vtium-demo-vm-x86_64.ova` | Import the appliance and start it. |
| QEMU on Linux or macOS | `vtium-demo-vm-x86_64-qemu.zip` | Unzip the archive and run `./run-qemu.sh start` in the extracted folder. |
| QEMU on Windows | The same QEMU zip | Open Command Prompt in the extracted folder and run `run-qemu.bat start`. |

The VM starts with a US keyboard layout. [Log in as `demo`](#your-first-login) to try the same commands as in the browser. The account has passwordless sudo inside the VM. With a network connection, try `sudo apt install htop` to install a process viewer from Debian’s package archive.

- For a **second login**, send Ctrl+Alt+F2 to the VM. Send Ctrl+Alt+F1 to return. Your host may intercept these shortcuts.
- To **resize the text**, hold Ctrl and turn the mouse wheel, or use `Ctrl+=` and `Ctrl+-`. The size lasts until you log out.
- If **QEMU’s 1920×1080 window** is too large, add `--size 1280x720` after `start`. See the [QEMU instructions](vm/README.txt) for acceleration and display options.
- The virtual disk keeps your changes. To **start over**, import a fresh copy of the OVA or unpack the zip into a new folder.

### Verify a download

Open **Should I trust this VM?** on the launch page to see the source commits, file hashes, and rebuild commands. To check GitHub’s build attestation, run the command for your file in the download folder.

```sh
gh attestation verify vtium-demo-vm-x86_64.ova -R vtium/vtium-demo
gh attestation verify vtium-demo-vm-x86_64-qemu.zip -R vtium/vtium-demo
```

If you downloaded both files and `SHA256SUMS-vm` from the same release, run `sha256sum -c SHA256SUMS-vm` to check both hashes. To reproduce the downloads, see the [build requirements](BUILDING.md#requirements) and [release tools](BUILDING.md#reproduce-the-downloads).

## Source and licenses

The [build guide](BUILDING.md) covers the browser images, VM, tests, and release workflow. The builder uses the [MIT License](LICENSE). The guest software, fonts, and data have their own [licenses and sources](https://vtium.github.io/vtium-demo/sources.html).
