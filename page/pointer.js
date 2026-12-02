// The mouse on the launch page's canvas, which the page forwards to the
// guest's absolute pointer: the tablet device of unkernel's input driver.
// vtium reads that device as a mouse whose position is absolute, as on a
// virtual machine. It has no access to the page beyond the canvas it is
// given, so a test runs it under Node with no browser (tests/test_page.py).
//
// The page sends the pointer's position on the canvas as a fraction of the
// canvas's width and height, which is the guest's whole display, and the
// left, middle and right buttons. While a button is down, the canvas
// captures the pointer, so a drag that leaves the canvas still reaches the
// guest, and its release too. A second button pressed during a drag
// arrives as a pointermove whose button field names it, as the Pointer
// Events specification has it.
//
// While the guest has the tablet open, the canvas keeps the browser's own
// uses of the mouse: the wheel does not scroll the page, the right button
// opens no context menu, and a press selects no text of the page and
// starts no middle-button scrolling. vtium uses the right button, and
// programs that read the mouse through vtium get all three. While the
// tablet is closed, as before the guest's kernel opens it, the browser
// keeps them. The wheel with Ctrl held stays with the browser, which zooms
// the page with it.

// How far the wheel turns for one click of the guest's wheel, by
// WheelEvent.deltaMode: 100 pixels, 3 lines or 1 page. A mouse's wheel
// turns 100 pixels a notch in Chrome, and 3 lines in Firefox, which reports
// lines when a page reads deltaMode before deltaY. A touchpad turns a few
// pixels at a time, which add up to a click.
export const WHEEL_STEP = [100, 3, 1];

// The MouseEvent.buttons bit of each MouseEvent.button: 0 is the left
// button, 1 the middle and 2 the right.
const BUTTON_BIT = [1, 4, 2];

// Forwards the pointer on canvas to the guest. evdev() gives unkernel's
// evdev, or nothing before the kernel has one; toLinux is the SDK's
// domButtonToLinux, which gives a DOM button's Linux code.
export function forwardPointer(canvas, evdev, toLinux) {
  // The Linux codes of the buttons the guest has been told are down.
  const held = new Set();
  // The wheel's turn that has not yet made a whole click, in clicks.
  let wheel = 0;

  const place = (dev, e) => {
    const r = canvas.getBoundingClientRect();
    if (r.width > 0 && r.height > 0) dev.moveTo((e.clientX - r.left) / r.width, (e.clientY - r.top) / r.height);
  };

  const release = () => {
    const dev = evdev();
    for (const code of held) dev?.tabletButton(code, false);
    held.clear();
  };

  // A pointerdown, a pointerup or a pointermove: the position, then the one
  // button whose state changed, if any. A pointermove with no change has
  // button -1.
  const pointer = (e) => {
    const dev = evdev();
    if (!dev) return;
    place(dev, e);
    const code = e.button >= 0 ? toLinux(e.button) : undefined;
    if (!code) return;
    const down = (e.buttons & BUTTON_BIT[e.button]) !== 0;
    if (down === held.has(code)) return;
    if (down) {
      held.add(code);
      try {
        canvas.setPointerCapture(e.pointerId);
      } catch {
        // The pointer is gone already; its pointercancel releases it.
      }
    } else {
      held.delete(code);
    }
    dev.tabletButton(code, down);
  };
  for (const type of ["pointerdown", "pointerup", "pointermove"]) canvas.addEventListener(type, pointer);
  for (const type of ["pointercancel", "lostpointercapture", "blur"]) canvas.addEventListener(type, release);

  // The browser's own uses of a press, which it keeps while the tablet is
  // closed.
  const takeFromBrowser = (e) => {
    if (evdev()?.tabletOpen) e.preventDefault();
  };
  canvas.addEventListener("mousedown", takeFromBrowser);
  canvas.addEventListener("contextmenu", takeFromBrowser);

  canvas.addEventListener("wheel", (e) => {
    const dev = evdev();
    if (e.ctrlKey || !dev?.tabletOpen) return;
    e.preventDefault();
    place(dev, e);
    // deltaMode first: Firefox then reports a mouse's wheel in lines.
    const step = WHEEL_STEP[e.deltaMode] ?? WHEEL_STEP[0];
    const turn = e.deltaY / step;
    if (turn * wheel < 0) wheel = 0;
    wheel += turn;
    const clicks = Math.trunc(wheel);
    if (!clicks) return;
    wheel -= clicks;
    // deltaY grows as the page would scroll down, which is the wheel
    // turned towards the user; the guest's wheel counts that as negative.
    dev.tabletWheel(-clicks);
  }, { passive: false });
}
