# vtium-demo

vtium-demo builds the demo of [vtium](https://github.com/vtium/vtium), a terminal that runs on a Linux virtual terminal in place of the login prompt. The demo is a small Linux system that boots straight into vtium, so you can try vtium without installing it.

The demo runs in your browser on [unkernel](https://github.com/pithings/unkernel), a tool that runs Linux compiled to WebAssembly. vtium-demo uses unkernel as that tool, and vtium does not depend on it.

vtium's decision record [ADR-1511](https://github.com/vtium/vtium/tree/main/docs/architecture/project) describes the demo: what the image carries, how each vtium release rebuilds it, and how the page runs it.

## License

vtium-demo is under the MIT License; see [LICENSE](LICENSE). The image it builds holds programs, fonts and data under their own licenses, which the image lists.
