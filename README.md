# Worldroom

Worldroom is a local worldbuilding application for writing, research, maps, timelines and experiments. Bring an external agent through MCP or configure a local or hosted model.

The [application source and Windows launcher](worldroom/README.md) are in `worldroom/`. The compiled browser modules are included so the local service can serve the interface as shipped.

- [Product plan](PRODUCT-PLAN.md)
- [Technical design](TECHNICAL-DESIGN.md)
- [Implementation plan](IMPLEMENTATION-PLAN.md)
- [Build handoff](BUILD-HANDOFF.md)
- [Verification](worldroom/VERIFICATION.md)

Attach the portable Windows ZIP and checksum to the corresponding GitHub Release. Use `worldroom/tools/build_portable.py` to create the distribution and `worldroom/tools/verify_portable.py` to test it.
