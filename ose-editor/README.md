# OSE Model Editor

Use **`ose editor`** to design a component graph, run it in virtual time and
follow a message from its publisher to its readers. You can compare two runs,
jump to the first difference in their traces and inspect recorded SDL fields
side by side.

The graph, inspectors and source editors work on the same application files.
You can edit a subsystem, check port contracts and validate unsaved changes
before building anything. **Simulate** builds and runs the saved application
locally. For monitoring a deployed application or changing its live parameters,
open the [OSE Web Console](../ose-ws/README.md).

**Guided lab in French · [Découvrir la frise en cinq ateliers](docs/parcours-frise.md)**
— predict when a message is read, diagnose a changed value and turn a simulated
interruption into a [runnable regression test](docs/timeline-pause.json).

<a id="timeline-starter"></a>
## Try it with a timer and a receiver

The built-in example publishes a numbered `Tick` every 500 ms. It shows how
two components can execute at the same virtual instant and how to inspect the
message that connects them.

With the [installed OSE SDK](../docs/release.md#install) and `ose` on your
`PATH`, create a project in a new directory:

```bash
mkdir ose-ticks
ose editor --root ose-ticks --create
```

From a **source checkout**, run these commands from the repository root instead:

```bash
make setup
source vibration-watch/setenv.sh
mkdir -p build/ose-ticks
ose editor --root "$PWD/build/ose-ticks" --create
```

Open [the editor](http://127.0.0.1:8082) and try this walkthrough:

1. In **New project**, keep **Runnable example** and Python for both components.
   Choose **Preview project files**, review the changes, apply them and **Save**.
2. Select **Simulate** in the graph toolbar. Set the duration to `1.6` seconds,
   enter `producer.out` in **Record topics** and select **Start simulation**.
   Look for `Tick 1`, `Tick 2` and `Tick 3` in the log.
3. Choose **Open timeline**. At **500 ms**, select the producer's publication,
   then **Next observed read**. The receiver runs in a later wave at the same
   virtual time. **Inspect recorded values** shows `count = 1`.
4. Choose **Set as reference**. In the producer's Python handler, change
   `Tick(count=ctx.activation_index)` to `Tick(count=ctx.activation_index + 5)`. Apply the
   source change and save. Run again with the same duration and recording topic.
5. Open the new timeline and choose **Go to first difference**. Inspect the
   publication at **500 ms**. The reference shows `1` and the new run shows
   `6`. Both runs published three messages.

For a larger graph, open [Thermal Workshop](../thermal-workshop/README.md)
with `ose editor --root /path/to/thermal-workshop`. Double-click a cell to follow
its control loop, or record `cell_*.analyzer:analysis` to inspect all four cells.

## Open an existing project and configure the editor

The checkout requires Python 3.10+ in `PATH` (`python3` or a versioned command
such as `python3.12`, detected automatically).

`make setup` installs the Python dependencies for the application, editor, console
and backend tests into `build/python-deps`. The same PATH Python runs every tool.
The bundled frontend needs no Node.js build.

Alternatively, `ose editor setup` prepares just the editor dependencies, and
`ose editor` does this automatically if they are missing. Initial setup needs
pip/network access. Sourcing `setenv.sh`, `ose editor --help`, and
`ose editor --check` never install dependencies. For example, choose a port or open a project by path:

```sh
ose editor --port 8083
ose editor --root /path/to/application
```

Open `http://127.0.0.1:8082`: the workspace opens directly by default.
Use `ose editor --auth` to require an access token from the file printed by the
command, normally `<application>/.ose-editor/access.token`. The token is generated
only when authentication is requested, reused across launches, and never placed
in the URL. Existing token files are ignored without `--auth`. Both modes listen
only on loopback and retain browser-origin checks. One editor process owns a
project at a time.

`--model FILE`, repeated `--deployment FILE`, repeated `--source-root PATH`,
`--port PORT`, `--create` and `--check` customize project opening. Without
explicit deployment options the editor reopens registered profiles or discovers
`*deployment*.json` files. Missing remembered deployments are dropped; if none
remain, discovery runs again, so replacing split deployments with a single
`deployment.json` does not block startup. Explicit `--deployment` paths must
exist unless `--create` is supplied. `--create` starts model/deployment drafts in an
existing directory.

The **Blank project** preset creates a model, a local deployment and an SDL
schema. **Runnable example** also generates handlers. Choose Python, C, Rust,
Java or Ada independently for each handler and install the corresponding
toolchains before simulating. Open the generated handlers in **Sources**.

## Simulate a saved project

Select **Simulate** in the graph toolbar. Choose a
local deployment and a duration in simulated seconds. The editor runs
`ose build` and `ose run --mode simulated` in a separate process with the
application's toolchains. The panel shows the saved revision, build and runtime
output, and the final simulation result. **Stop** interrupts the current build
or simulation. Closing the panel keeps the session available on reopening.

Each run gets its own directory under `.ose-editor/simulations/` with its plan,
logs and trace. **Download trace** exports the JSONL file after the run. The
editor accepts draft changes during a run and resumes saves when it finishes.

### Explore virtual time

Choose **Simulate → Open timeline** once a trace is available. The **Timeline**
tab opens below the graph. The slider moves between recorded instants, spaced
by event order. Labels show exact virtual times. Click a component track, then
step through waves at one instant with **Next wave**. Components in the same
wave can execute concurrently. A wave takes zero virtual time.

Select a message activation and choose **Go to publication**. The message path
lists subscription decisions and observed reads for that publication, including
later Pull reads. **Next observed read** jumps to a reader and displays the
virtual age of the message. An admission can succeed even when no read follows.
Set **A** and move the cursor to **B** to measure elapsed time and count activations
and publications at all instants in the inclusive interval.

**Show in graph** locates the component in the saved model, including nested
instances. Graph navigation requires a matching revision and clean sources.
The timeline follows engine message identities in the logical trace. Select
**Record topics** before the run to inspect payloads alongside the events. The viewer accepts up to 16 MiB
and 100,000 lines. Larger traces remain available via **Download trace**.
See the [timeline design and evaluation plan](docs/frise-temporelle.md).

### Compare two simulations and inspect values

1. In **Simulate**, optionally enter comma-separated output names or topic globs
   in **Record topics**. Try `producer.out` in the starter application or
   `cell_*.analyzer:analysis` in Thermal Workshop. A blank selection records
   the logical trace alone. The recording service writes matching messages under
   `.ose-editor/simulations/<run-id>/capture.pcapng`. The capture can contain
   application data and remains on disk alongside the plan and trace.
2. Open the first timeline and choose **Set as reference**. Save a change,
   run again and open the new timeline. The reference stays selected in this
   browser session until you clear it, replace it or reload the page.
3. **Go to first difference** selects the first differing logical trace event
   in simulation order. Expand the comparison to see both records, including
   payload hashes. The editor flags different revisions, deployments, durations
   and incomplete runs. Admission counts compare observed decisions per
   subscription and result. An accepted delivery alone cannot establish
   queue depth, a later read or which older item was evicted.
4. Select a publication or one of its observed reads. **Inspect recorded values**
   decodes the captured message on demand. Click a field name to keep it at the
   top as you navigate. With a recorded reference the two previews appear side
   by side. **Align values on** sets the first publication of a common topic
   as the time origin for both previews. The reference cursor shows the
   corresponding absolute time. The logical comparison always uses the
   original simulation timestamps.

The inspector needs a unique record at the selected topic and virtual nanosecond
with consistent application ID metadata. It reports ambiguous, missing and
inconsistent records explicitly. A shared application ID alone cannot establish
a match. The preview uses the SDL inspector's array and string limits. Use
**Download PCAPNG** for the complete recording.

The existing compiled frontend is included. To rebuild it, use Node.js 22.12+
or 24 and `make frontend-editor`.

### Turn a timeline window into a regression test

Start with the Python tick example above. Simulate 2.2 seconds and open its
timeline. The logical trace alone is sufficient for these checks.

1. At 500 ms choose **Set A**. Move to 1 s. Open **Create test or variant**
   and select `producer.out`. A scenario uses the half-open interval **[A, B)**.
   The 500 ms tick counts and the 1 s tick belongs to the next interval.
2. Keep **Exact publication count** at zero and choose **Add check**.
   Choose `producer` and **Suspend A → B**. This suspends the producer before
   the 500 ms event and re-enables it at 1 s. The simulator preserves its timer
   state across the pause.
3. Clear A for the whole run. Choose **Read every message within**, select
   `receiver`, enter `0` ns and add the check. Reads in later waves at the same
   virtual time meet this deadline. Choose **Run from start**. The editor
   rebuilds the saved deployment, starts at time zero and sets the original run
   as the comparison reference.
4. Open the new timeline to see the verdicts. Remove the suspension, keep
   both checks and run again. The unexpected publication at 500 ms now fails
   the first check. **Show evidence** selects that publication. **Download JUnit**
   exports the results of the executed case.

Each check keeps the window selected when you added it. With no distinct A/B
markers, checks cover the full simulation. The A/B measurement in the header
counts both endpoints, whereas test windows exclude their upper boundary so that
adjacent windows never count the same publication twice. The editor supports
one suspension ending before the horizon and up to 32 checks per run.

- **Exact publication count** also supports absence with a count of zero.
- **Maximum silence** includes the initial and final gaps and requires a
  publication. The limit is expressed in virtual nanoseconds.
- **Read every message within** checks the first observed read by the named
  component using the engine message ID. The deadline is inclusive and may fall
  after B. A missing read or a window with no publications fails the check.
  This measures virtual delivery to the reader, independent of CPU latency.

#### Run the same case in CI

Choose **Export case.json** and **Download CLI runner**. Keep both files with
your application tests. Build the matching deployment, then run with Python
3.10+ and the installed `ose` command on PATH:

```sh
python3 timeline_case.py case.json --plan build/plan.json --junit junit.xml
```

The runner uses only the Python standard library and the public OSE CLI. It
returns 0 on success, 1 on an assertion failure, and 2 for an invalid case or
execution error. The case contains timing, an optional component suspension
and checks. Supply the same plan inputs, configuration and initial state to
reproduce the application. Each run starts from the beginning. Saving a case
does not copy the application, its executable code or its recordings.
[Case format and API](docs/api.md#timeline-cases)

## Editing workflow

Subsystem instances loaded from existing models appear as folded groups with
public input and output names, centered vertically in two columns. The header
identifies the card as a subsystem. Double-click unfolds the instance in the application
graph, including internal components, subscriptions and crossing links. Unfolding reveals the complete nested definition, including isolated components.
Each expanded definition has a visible frame naming its source file and public
inputs, outputs and parameter interface. Public aliases are also marked on the
corresponding internal ports. The graph
automatically fits the unfolded content. Nested instances can be folded independently. Drag an expanded frame to move
its components and nested frames together. The frames have a tinted background and
four corner handles for resizing. Components rearrange into rows as the frame
changes shape; nested frames move with their contents. Frame sizes and component positions
are saved in the workspace; **Auto layout** restores compact sizes. Double-click
the frame to fold it; the workspace retains the expansion state. **Open definition**
in a folded card’s header (↗) enters the shared source model; breadcrumbs return to the parent. A notice identifies shared-definition edits,
which affect every instance. Each model keeps its own graph layout.
**Instantiate subsystem**, **New subsystem**, **Expose public port** and
**Extract selection** prepare undoable diffs. Selecting a visual group enables
**Convert group to subsystem**, preserving its position and supporting undo.
**Add component** is available directly in the graph toolbar, including inside a
subsystem definition and when the explorer is hidden. Extraction moves selected local
components and internal subscriptions into new model/definition/deployment
drafts, preserving registered deployment variants, shared-parameter bindings,
existing handler paths and schema/project substitution contexts. Handler files
remain at their original locations. **Validate** resolves the entire unsaved
composition without running application code. Dependencies outside the project
must be configured with `--source-root`.

Select a connection that crosses a subsystem boundary, or click a public port
name, to see the sequence of interface aliases and the internal component port.
Click any step to open its instance or inspect the final input or output. The
subsystem breadcrumbs retain the instance path when definitions are shared.

Try this from `ose/examples/subsystems` with the checkout environment prepared:

```sh
ose editor --root .
```

See the [subsystem development guide](../docs/developpement-sous-systemes.md)
for CLI harnesses, extraction and hierarchical runtime observation.

Use **Project** and **Inspector** above the workspace to hide or restore the
side panels without losing the selection or unfinished property edits. Drag the
separators to resize panels, or focus a separator and use the arrow keys
(**Home**/**End** select its minimum/maximum size). Diagnostics starts as a
collapsed bar and opens when new diagnostics arrive; its tabs and **Expand** /
**Collapse** control the panel. **Display** in the graph toolbar contains link
labels, activation links, link style and dependency highlighting; **Groups**
contains grouping commands. Both menus close when focus moves outside, on an
outside click or with **Escape**. The inspector uses collapsible sections for
General, Execution, Reception and Contract where applicable, with removal
commands under the initially collapsed **Advanced** section.

Self-loops and links returning towards the left automatically take a short path
around component cards. Internal feedback first routes within its expanded
subsystem frame. External returns exit and approach their endpoint subsystems at
the frame boundaries, routing around the outside of those frames. Unrelated
subsystem frames are obstacles. Routes update while
moving or resizing cards and frames, with the selected link style retained.

**Auto layout** gives Push message links priority over passive Pull links when
choosing the direction of a cycle. This places a processing chain in execution
order (for thermal cells: plant → analyzer → controller → actuator), while keeping
feedback and policy links visible as secondary connections.

**Go to…** (**Ctrl+K** / **Cmd+K**) searches components, ports, subscription IDs,
parameters, external topics, SDL declarations and project files. Search terms
can include a filename or symbol kind. Use **Up/Down** then **Enter** to open a
result, **Shift+Enter** for its source, or **Escape** to close. Ports open in the
component editor; components hidden inside folded groups reveal their visible
ancestor without changing the saved layout. Stale projections are marked and
open as source. Search displays up to 80 results; refine the query for more.

Diagnostics retain the original validator message and add an explanation,
source/property links and, for recognized Pull timeout, latest reception and
retry/ACK errors, explicit **Preview** corrections. Corrections use the normal
diff, apply and undo workflow. No correction is inferred for an unknown error.
Source syntax diagnostics carry one-based line/column positions when available.
JSON paths resolve against the current source draft; coordinate-based and SDL
locations are withheld when unfinished source text may have shifted them.
Apply source drafts before preparing a diagnostic correction.

Tables uses the same visible projection as Graph, including expansion state,
folded visual groups and crossing subscriptions. The default **all** category
lists visible components, subsystem frames, groups, external topics and links.
Category filters also expose ports, activations and the relevant source settings.
Nested rows retain their definition file and local source path for inspection.

Select a component/link in Graph, an object in Tables or a declaration in the
explorer. Use the inspector to edit its properties, including explicit defaults,
SDL IDs/cardinalities, expressions, aliases, dimensions and wire clauses.
Subscriptions appear under their `id` in the explorer and inspector; the model
keeps its existing array format, with numeric paths used internally for edits.
New JSON objects and arrays are expanded across indented lines, following the
file's indentation and line endings while preserving exact scalar literals.
To duplicate a subscription, select it and choose **Duplicate**, then enter a
new ID and a destination input (`component.port`), including an already connected
input. New connections and duplicates inherit that input's shared reception
settings; duplicates preserve their source, ACK/retry and explicit deployment
settings. Selecting an input or subscription shows its incoming links and a
shared FIFO/latest reception editor. Applying it updates every incoming link in
one previewable, undoable operation. Incompatible policies (including UDP wait)
are rejected without partial changes. Graph ports show their link count and mode.

Model v2 component cards distinguish Push callbacks, inactivity timeouts,
periodic or one-shot timers, and passive Pull inputs. The badges describe the
model configuration. Click a callback, timeout or timer badge to open its
callback in **Sources**, or choose **Code** to open the handler for the selected
deployment. **Validate** warns when a callback or timer has no available handler
source in that deployment or when it cannot find the expected callback in that
source. **Add temporary callback** previews an implementation for Python, C,
Rust, Java or Ada handlers when the editor can locate the insertion point.
When a configured Python handler file is missing, **Create handler** previews
the file with temporary callbacks for its activating inputs. The generated
callbacks log a warning and return when called. Select an
input name to open **Input execution** in the inspector.
Choose message/Push/Pull or timer, edit inactivity or timer settings, and select
the allowed output activations for each event. **Message received** and
**Timeout** have independent output lists; both may select the same outputs.
An empty list authorizes no publication from that event. Pull inputs have no
activating callback or timeout, and timer inputs have no SDL message or incoming
subscription handles. FIFO/latest reception remains a separate input policy.

Use **Add input** in this panel to create a named input. **Preview input changes**
prepares one source-preserving, undoable operation, with component handlers listed
for review. Converting an input with incoming subscriptions to a timer is blocked
until those subscriptions are disconnected. Switching to Pull explicitly removes
its timeout and activation declarations in the preview. The authoritative OSE
validator rejects invalid events, outputs and callback names. Activation cycles
can be authored and compiled; execution requires simulated `--microsteps`.

The **Activation links** checkbox displays internal input-event → output arrows:
blue for received messages, amber dashed lines for timeouts. Display is optional
and does not alter the model. The **activations** table provides the same links
as selectable rows. Output renames update their activation references. Structured
editing supports application model v2 only. An old model remains accessible as
source for migration, with an explicit diagnostic; graph/table projections and
structured model commands do not apply v2 semantics to it. Save draft can preserve
that source. Deployment and scenario versions remain unchanged.

**Double-click a component** or choose its pencil button to enter component
editing. Inputs and timers appear on the left, outputs on the right. Select a
port to edit its declaration, rename, duplicate or remove it; the toolbar adds
new inputs, timers and outputs. Removal previews all affected subscriptions,
deployment overrides and activation permissions together. Duplicated ports do
not copy subscriptions; duplicating an output grants no activation permissions.
Drag a message or timeout anchor to an output to add an activation permission.
Alternatively, click or use Enter/Space on the event anchor, then the output
anchor. Select an arrow to change its endpoints/event or remove it. Pull inputs
have no activation anchor. Connected subscriptions remain accessible from the
port context. **Application** returns to the graph with its viewport and visual
groups retained. These edits use the normal preview, undo/redo and explicit save
workflow; application handler code still requires manual review.

In Graph, use **Shift**, **Ctrl**, or **Cmd + click** to add or remove components
from the selection, or **Shift**, **Ctrl**, or **Cmd + drag** on the empty canvas
to select an area. A plain drag on the canvas moves the view. The
caption shows the selected component and group counts. Choose **Group selection**
to create a named visual group containing the selected components and/or groups.
Select existing groups with **Shift**, **Ctrl**, or **Cmd + click** to combine
them into a parent group; multiple levels of grouping are supported. Group names
must be unique. Regrouping moves selected items out of their previous parent.
A collapsed group hides ports used only by internal links, while retaining
crossing connections and unused ports. **Double-click** a group to expand one
level: its subgroups keep their own collapsed state. **Collapse all groups**
restores the folded hierarchy. These groups are visual metadata; they do not
change the model's components or subscriptions.
Links are curved by default. Use **Link style** in the graph toolbar to switch
between curved, straight and right-angle links for the current view.
Dragging from an output or an input marks the opposite ports with **✓ Compatible**,
**? Contract unchecked** or **× Unavailable**. Hover a marked port for the reason:
different logical roots, conflicting shared reception settings,
or a directional SDL contract mismatch. Full **Validate** resolves candidate
contracts, including ports not yet connected, for the current applied revision.
Before validation, or after an edit, structural checks remain available and SDL
compatibility is explicitly unchecked. Unknown contracts may be connected and
checked later; known incompatible connections are blocked. A connection creating
an activation cycle remains available with a note requiring simulated `--microsteps`.
Use **Connect ports** for a keyboard-accessible publisher/destination selector,
including ports hidden inside groups and external topics. A completed drag opens
the same form. Enter a subscription ID and choose **Preview connection** to review
the source diff before applying the undoable change. Existing incoming connections
do not prevent another producer; the destination's shared reception is inherited.
**Auto layout** uses expanded subsystem frames as nested layout containers.
It places each definition's components together with compact spacing, then
arranges the frames using their crossing connections. Nested definitions retain
their own bounds, and isolated components participate in the layout.

Enable **Draft changes** in the graph toolbar to compare the applied draft with
the last save. Green marks additions, purple marks modifications and red dashes
mark removals. The review shows removed components, ports and subscriptions,
including changes inside folded visual groups. Click a colored item to see its
saved and draft values. Source text enters the comparison after it is applied
to the draft.

To move one end of a subscription, select the link and drag its round handle
to another port. The editor checks the SDL contract and opens an undoable
preview. The link keeps its ID and deployment settings. Moving to an input
with other publishers adopts that input's shared reception settings.

Select a subscription in the graph and choose **Insert component** to route it
through a new or existing component. Enter a component name to create ports
`in` and `out` with the publisher's SDL schema and a message activation between
them, or select an existing component and its ports. The form shows both links
and their reception policies. **Check SDL contracts** validates the current
revision when needed. **Preview insertion** prepares one undoable change.
The downstream link keeps the original ID, QoS and deployment settings. The
upstream link gets a new ID, inherits the selected input's reception policy
and uses the deployment defaults.
Presentation changes (groups, positions and auto layout) apply immediately
without a review dialog and remain undoable with **Undo**.
Every semantic change opens a concrete diff before application. Rename
references and compound component operations update indexed model/deployment
references together. Application handler code is listed for review. Authoring
and validation do not execute it; **Simulate** explicitly builds and runs the
saved application. Refactoring does not automatically rewrite handlers.

Sources uses CodeMirror and keeps unfinished text locally while navigating.
Choose **Preview source changes**, then **Apply changes** to update the shared
draft. Apply source drafts before saving. A syntax error leaves the source
editable and marks its structured projection stale.

**Validate** checks the unsaved revision using the selected deployment and the
matching OSE/SDL tools in temporary directories. It reports contract compatibility,
resolved catalogues and initial values after SDL encoding. **Save** writes the
draft after checking for external file changes; **Save draft** explicitly allows
known errors. Validation does not build or launch application handlers.

Graph positions/groups and profile registration are saved in
`.ose-editor/workspace.json`. An interrupted multi-file save is recovered on
the next opening using the visible Restore/Complete actions. Removing editor
metadata leaves normal OSE/SDL application sources. Applied unsaved drafts are
retained in a bounded server-side recovery file and can be restored or discarded
explicitly after reopening; incomplete text not yet applied from CodeMirror
remains a browser-local draft.

## Test and package

```sh
make test-editor PYTHON=/path/to/python-with-editor-dependencies
make frontend-editor
make -C ose-editor wheel PYTHON=/path/to/python-with-build
make test-release
make release
```

[API reference](docs/api.md) documents the local revisioned service. The
[validation record](docs/validation.md) separates executed checks from remaining
release qualification.

## Selected software stack

The UI uses PrimeVue 4.5.5 and compatible PrimeUIX themes under the MIT license.
The lockfile and frontend tests keep this dependency family on MIT packages;
the editor requires no PrimeUI license key.

| Responsibility | Technology |
| --- | --- |
| Browser application | Vue 3, TypeScript, Vite |
| Editable graph | Vue Flow |
| Automatic graph layout | ELK.js, initially ELK Layered |
| Forms, trees and tables | PrimeVue |
| Shared application state | Pinia, with application-owned command history |
| JSON and SDL source editors | CodeMirror 6, with SDL language support |
| Project and validation service | Python, FastAPI, Uvicorn |
| Authoritative language validation | Compatible OSE and SDL tools |

The reference workload is approximately thirty components, with explicit
qualification for port/link density and large SDL declaration sets. Model
sources remain ordinary OSE/SDL files; diagram layout and editor preferences
are stored separately.

## Implementation and qualification

The editor is an authoring milestone. It ships with the offline SDK and supports
model editing, local simulation, trace comparison and targeted message captures.
The [validation record](docs/validation.md) tracks remaining qualification work,
including mixed-format refactoring, complex XSD edits and desktop browser
performance. The specification's performance targets still require measurement.

- [Functional and technical specification](docs/specification.md): approved
  design baseline, architecture, workflows, persistence and acceptance criteria.
- [Language coverage inventory](docs/language-coverage.md): OSE/SDL constructs,
  their structured editing surfaces and required qualification evidence.
- [Shared terminology](../GLOSSARY.md): SDL, OSE, contracts and execution concepts.

## Framework release integration

The standard offline framework bundle produced by `make release` includes the
editor backend, compiled frontend, dependencies, runtime license notices and
installed `ose editor` launcher. The `editor` feature is independent of the
console's `web` feature and is included by default in the SDK profile.
Runtime-only `all` selections omit the editor; explicitly requesting it with
`--profile runtime` is rejected with instructions to select the SDK profile.

The [release requirements](docs/specification.md#17-framework-release-bundle)
identify packaging, installer, launcher, fallback and qualification changes.
The release smoke check exercises installed authoring against an external
application using the private bundled Python, without Node.js or a source
checkout.
