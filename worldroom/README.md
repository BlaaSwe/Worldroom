# Worldroom

Worldroom is a local worldbuilding workroom for notes, sources, institutions, maps, drawings, timelines and experiments. You can begin with one unfinished sentence. Saving it preserves its wording. Reviewing an interpretation decides what it means in the world.

**Worldroom 0.2.0** introduces a writing-first Notebook, searchable records in a side inspector and an Atlas with map controls next to the connected places and claims. Use **Search world** or **Ctrl+K** from any workroom surface. Search follows the current branch and audience.

The [0.1.1 plan audit](PLAN-AUDIT.md) maps all four original plans to the implemented workflows. The [release gates](RELEASE-GATES.md) list the accounts, human observations and test conditions still needed for sign-off.

## Open a world

On Windows x64, extract the portable distribution to a writable folder and double-click **Start-Worldroom.cmd**. The launcher opens your browser and creates **worlds/My World** alongside the launcher. The local server keeps running when you close the browser or launcher. Open the launcher again to return to the same running world without restarting it. Choose **Switch world** to open any previously launched project. To register another existing world, drop its project folder on the launcher or pass its path as the launcher's first argument.

Write a passage in **Notebook**, or choose **Load example world** in an empty project. Tern Reach is fictional sample material. To try the worked example, open **Experiments**, compare **Open Kiln** against **main**, select the school renewal circle and preview the selection. Add its licensing prerequisite to adopt both. The school remains in East Loft. Open **Review** to see how that move affected the two agents' proposals.

The archive [tern-reach.owner.zip](examples/tern-reach.owner.zip) contains the same synthetic opening and two branches. It can be restored using the import command below. You can rename a project in the workroom. Its history and original folder keep their identities.

To try a newer portable build with an existing world, extract it to a new folder, close the previous service and open the existing project folder using the new launcher. The launcher accepts the project folder as its argument or drag-and-drop target.

## Create and share

- **World index** links prose and structured records. Inspect a detail to find its original wording, relationships, change history and dependent material. Project types can overlap. A claimed cause may belong to a particular witness.
- **Research desk** retains the original source separately from your transformed design. Importing a source makes its candidate interpretations available for review.
- **Atlas**, **Sketchbook** and **Timeline** share world records. Schematic placement has no physical scale. You can keep a drawing, record an observation and adopt a selected trait as separate actions.
- **World systems** checks declared constraints and runs scenarios with named assumptions. Store reports without committing their conclusions as fictional facts.
- **Publish & recover** exports an audience view or a full owner archive. A player publication filters its history, links and media. An owner archive includes private sources, both sides of branches, drafts and decisions. Store it privately. Use the same publication controls to preview book, campaign and game presentations.
- **Experiments** compares branches, restores earlier states and exchanges a change bundle with another copy of the same project. Never synchronize a live SQLite project folder between operating services.

## Connect AI

In **AI connections**, choose a branch, viewpoint, reveal and allowed actions. For an external client, create a restricted grant. Pair it privately using the command below while the service is open. Replace PORT with the number in the launcher. Pairing stores the secret in the operating system's credential vault. The profile follows the same project when its local port changes.

```powershell
.\runtime\python.exe -m world.integrations.bridge --url http://127.0.0.1:PORT --profile my-world --pair
```

In the external client's MCP settings, set the command to the **absolute path** of the extracted runtime's `python.exe`. Set the four arguments to `-m`, `world.integrations.bridge`, `--profile`, and `my-world`. Start the service before using the client. The client authenticates to its own model. Revoking the grant in Worldroom removes its service access.

For app-run inference, choose an Ollama endpoint and a downloaded model, or configure a provider credential using the connection controls. Preview the actual context and destination before sending. Developer API billing and external-agent accounts are separate. A local endpoint may forward requests upstream. Choose a local model and configure the runtime's network policy for offline use. Files accessible to an external agent through its own OS account lie outside a Worldroom grant.

## Back up and restore

The project database lives in **project.sqlite** and immutable asset bytes in **blobs/sha256/**. An owner archive round-trips the logical project. The following commands create a physical backup or restore a portable archive. Choose a new destination directory. Reopen the restored directory through the launcher. Credentials and positive grants are machine-local.

```powershell
.\runtime\python.exe -m world backup ".\worlds\My World" ".\backups\My World snapshot"
.\runtime\python.exe -m world import ".\worldroom-owner.zip" ".\worlds\Restored world"
```

## Publish a production

In **Publish & recover**, select **Create adaptation** to pin a book, campaign or game override to its source. After editing the world, inspect **Source changed** and compare the prior and current source. Choose whether to keep the edition pinned or repin after review. A player, reader, GM, collaborator or developer export applies the selected audience and reveal point. You can withdraw a record from future historical exports. People who already received an export retain their copy.

Choose the **portable ZIP** format for a standalone publication with a readable HTML dossier, Markdown, JSON, asset inventory and approved PNGs. The developer view requires explicit redistribution approval for images. The owner archive in the recovery controls contains the private project history.

## Run a custom view

Create a declarative extension in the World index to display selected fields from a record kind. An executable read-only view or check can use a locally installed Docker Engine with Linux containers. Build the [sample service-list view](examples/service-list/view.py) from the distribution directory, then copy its full local image ID.

```powershell
docker build -t worldroom-service-list .\examples\service-list
docker image inspect --format "{{.Id}}" worldroom-service-list
```

In **World index**, create an executable view descriptor with that image ID. Choose the visible fields, audience and maximum record count and approve the grant. Running it sends only the selected rows into a capped container with a read-only filesystem, no network and no project mount. The view returns a table. Its authorization expires after one day and can be revoked early. Building the sample can fetch the base image if it is absent locally.

## Run from source

Use CPython 3.14 with SQLite supporting WAL, FTS5 and the online backup API. The Windows portable build carries the versions and linked engine specified in the technical design. For a source checkout, install the pinned runtime dependencies into a dedicated environment, then install the project. The static browser modules are included.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --require-hashes -r requirements-windows.lock
.\.venv\Scripts\python.exe -m pip install --no-deps .
.\.venv\Scripts\worldroom.exe open ".\worlds\My World"
```

The tests use pytest. The browser workflow test uses Playwright and a locally installed Chromium browser. Live client and provider checks require their own configuration. The source distribution includes the tests and measurement scripts. The [verification report](VERIFICATION.md) records which gates have run.

To change the browser code, run `npm ci` and `npm run build` inside **ui**. It compiles TypeScript 5.9.3 to native browser modules. The service and portable launcher use the compiled files under **ui/dist**. Production use requires no Node server.

To verify a downloaded Windows ZIP, run the following from the source directory. Use an absolute path for the interpreter with Playwright and its installed Chromium. That interpreter drives the browser. The service runs from the ZIP’s own Python and creates disposable projects.

```powershell
python tools/verify_portable.py PATH_TO_ZIP --browser-python PATH_TO_PLAYWRIGHT_PYTHON --receipt release-result.json
```

In the extracted application, `.\runtime\python.exe .\tools\creator_gates.py catalog` prints the synthetic fixture catalogue used for independent labelling. The [creator study instructions](RELEASE-GATES.md) include the task cards, expected outcomes and the CSV and JSON scoring commands.
