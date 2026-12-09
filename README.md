# Worldroom

**A local worldbuilding workspace for novels, games and campaigns.** Start with a passage, a sketch or an open question. Connect what you create to its sources, try alternatives in branches and decide what belongs in your world.

[Download for Windows x64](https://github.com/BlaaSwe/Worldroom/releases/download/v0.2.0/Worldroom-Windows-x64.zip) · [Release and checksum](https://github.com/BlaaSwe/Worldroom/releases/tag/v0.2.0) · [User guide](worldroom/README.md)

![Worldroom Notebook with a writing sheet, saved passages and open questions beside an illustration of Cairn Quay](worldroom/verification/notebook-0.2.0.png)

## Quick start

1. Extract the Windows ZIP into a writable folder and open `Start-Worldroom.cmd`.
2. The launcher opens the workspace and runs the server in the background. Worldroom creates `worlds/My World` beside the launcher.
3. Write in **Notebook** or choose **Load example world** to explore Tern Reach, the fictional world shown in these screenshots.

Close the browser whenever you like. Reopen from the launcher or use **Switch world** in another Worldroom window. Drag a project folder onto the launcher to register it. You can also [run Worldroom from source](worldroom/README.md#run-from-source).

## What you can do

- **Capture and trace ideas.** Keep original passages, translations, images and short conversation answers. Review proposed interpretations one at a time and trace each decision back to its evidence.
- **See how the world connects.** Link places, events, sketches and institutions. Use **Ctrl+K** to search the current branch and audience, then open a record in the side inspector.
- **Explore an alternative.** Change a rule, institution or location on an experiment branch. Compare it with the main world and adopt selected changes with their prerequisites.
- **Check what follows.** Run declared rules and conditional scenarios. Inspect the inputs, assumptions and unresolved questions behind a result.
- **Share a view of the world.** Export material for a book, campaign or game with the audience and reveal point you choose. Use an owner archive to back up the full project.

## Tour Tern Reach

**Follow a place.** Open **Atlas** and select East Loft. From its connections, follow **School venue** to see where the Night School meets in the current revision.

![Cairn Quay schematic showing a connection between the Night School and East Loft, with the current venue statement alongside](worldroom/verification/atlas-0.2.0.png)

**Try a change.** In **Experiments**, compare **Open Kiln** with **main**. Preview the school renewal circle on its own to see why it depends on a license change. Adopt those two changes to let the school operate the circle while keeping its current venue.

![Open Kiln branch review with the school renewal circle selected and a message asking for the renewal license prerequisite](worldroom/verification/experiment-adoption-0.2.0.png)

## Bring your own AI

AI is optional. In **AI connections**, grant an external client branch-scoped access through MCP, choose a local Ollama model or configure an OpenAI or Anthropic API key. Preview what the app will send to a model and review suggested changes before adopting them. [Connection setup](worldroom/README.md#connect-ai) · [Verified clients and models](worldroom/verification/INTEGRATIONS.md) · [Agent workflows and permissions](MCP-WORKFLOWS.md)

## Project data and development

Each world uses a local SQLite database and a folder of asset files. An owner archive includes private sources, drafts and branch history. Create an audience-scoped publication when sharing material with readers, players or collaborators. [Backup and restore](worldroom/README.md#back-up-and-restore) · [Publication guide](worldroom/README.md#publish-a-production)

The application source, dependency locks and compiled browser modules are in `worldroom/`. The current portable release targets Windows x64. [Build and run instructions](worldroom/README.md#run-from-source) · [Verification results](worldroom/VERIFICATION.md)

[Product plan](PRODUCT-PLAN.md) · [Technical design](TECHNICAL-DESIGN.md) · [Implementation plan](IMPLEMENTATION-PLAN.md) · [Build handoff](BUILD-HANDOFF.md)
