# Excalidraw embedding probe

This optional developer test runs the upstream React editor at version 0.18.1 with the same Content Security Policy as Worldroom. It draws a rectangle with real pointer input, performs keyboard undo and redo, pastes text, loads and serializes an embedded image and a custom binding, exercises SVG font subsetting, and checks how generic export treats author metadata. It serves packaged fonts from loopback and blocks external network requests. Run it in a scratch directory to keep the generated files separate.

Copy this directory into a scratch directory on a machine with Node, npm, Python, Playwright and its Chromium browser available. Run these commands there.

    npm ci --ignore-scripts --no-audit --no-fund
    node build.mjs
    python probe.py

The measured result and selection decision are in [the recorded browser probe](../../../verification/browser.excalidraw.json). Production uses the native diagram editor with versioned layers, stable element identities, world bindings and private original attachments. Its owner interchange reproduces editable rectangles, diamonds, ellipses, text, lines, arrows, freehand paths and local raster image bytes. It retains the original scene file separately. External embeds have no live rendering, and unsupported geometry and presentation details may differ in the regenerated interchange file.
