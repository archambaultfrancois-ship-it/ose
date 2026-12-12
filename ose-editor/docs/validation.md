# OSE Model Editor implementation and validation record

This record distinguishes the implemented authoring milestone from the complete
initial-release specification. It must not be read as a claim that all 79
language inventory rows or all desktop performance targets have been qualified.

## Executed workspace qualification

Subsystem extension checked on 2026-11-21 with CPython 3.13.13 and Node.js
24.17.0 on Android/Termux ARM64:

| Check | Result |
| --- | --- |
| Complete editor backend suite | 108 tests passed, including 15 subsystem regressions and the thirty-component workload |
| Complete editor frontend suite | 101 tests passed under Happy DOM |
| Production frontend | TypeScript/Vue checks and Vite build passed; source fingerprint and packaged asset hashes verified |
| Example opening | `ose editor --root ose/examples/subsystems --check`: 12 documents, no diagnostics |
| Extraction execution | Nested extraction saved, reopened, compiled and simulated; three `ALARM 90.0` outputs preserved |

Subsystem cases cover public interfaces, private-port rejection, shared source
edits, SDL renames across models, per-model deployment registration, multi-profile
extraction, internal transports, parameter bindings, relative handler paths,
`{project}`/`{generated}` contexts, undo, no-op saves and immutable validation
during a nested edit. Validation still reports syntax-invalid sources as failed
revisioned jobs. The pinned Starlette 1.10 TestClient uses `httpx2`; the test
extra and lockfile include it on Python 3.11+. These checks do not claim desktop
browser visual or accessibility qualification.

The following checks passed on Android/Termux ARM64 with CPython 3.13.13 and
Node.js 24.17.0 during this implementation session:

| Check | Result |
| --- | --- |
| Editor Python/source/API/CLI integration | 48 tests passed, including the thirty-component workload |
| Frontend components, command store and assembled Vue Flow workspace | 10 tests passed under Happy DOM |
| Vue/TypeScript production build | Passed; source fingerprint, asset hashes, layout worker and runtime license notices emitted |
| Framework release installer/private interpreter/self-extraction/assets | 30 tests passed |
| Python distribution | Source archive and wheel built; wheel backend/asset hashes and 79 coverage mappings verified |
| Real offline framework bundle | Built for Android ARM64 / CPython 3.13; `tools/release/check.py` passed outside the checkout with no usable system Python |
| Local service | HTTP frontend and authenticated project reads passed on loopback; token mode verified as owner-only |

The real bundle check included the installed editor's external application
rename, unsaved validation and save, then the existing independent C/Rust/Python
application, console and filtered-capture journeys. Its local artifact is
`build/editor-release/ose-android-30-arm64_v8a-cp313.sh`; detailed command logs
are retained under that build directory. The independently generated editor
wheel is under `ose-editor/dist/`. These generated outputs are not source files.

The local preview uses `http://127.0.0.1:8082` and the Vibration Watch source
directory. With `--auth`, authentication uses its private `.ose-editor/access.token` file.

## Implemented authoring path

The service opens OSE source projects and separate schema input scopes, exposes
source-preserving JSON and SDL syntax projections, prepares concrete compound
diffs, applies revision-checked commands, maintains undo/redo, validates immutable
unsaved snapshots through public SDL/OSE CLI tools, and saves with external-change
checks and an interrupted-save journal. The API returns detached validation job
snapshots so concurrent HTTP polling cannot serialize worker-owned dictionaries.

The bundled Vue frontend provides a component/port graph, ELK layout worker,
visual groups, explorer, recursive property controls, paged arrays, SDL
declaration/wire inspectors, configuration tables, CodeMirror source editing,
diff review and diagnostics. It displays directional compatibility and SDL codec
previews for initial parameters. JSON integers and decimals stay exact across
the source/API/property editing boundary.

Model/component/port/subscription/parameter refactorings cover registered
deployments. Textual SDL package/type/alias/constant refactorings use parsed
references. Exports invoke the matching SDL compiler, show the resulting source
diff and create a new maintained file outside active schema inputs; existing
sources are not overwritten or silently normalized.

The framework release includes an independent `editor` feature, SDK/all default
selection, runtime-profile diagnostics, installed/private-Python launch,
dependency collection, compiled local frontend/license notices and source/asset integrity manifests and fallback
launcher management. Release checks exercise an external application's
unsaved rename, validation and save through the installed HTTP service.

## Executable checks

Simulation integration is covered by `tests/test_simulation.py` through the
HTTP API and real OSE CLI subprocesses. Checks include a saved Python example,
reruns and archived trace downloads, build diagnostics, invalid launch inputs,
external source conflicts, draft edits during a run, blocked-callback
cancellation, save locking and editor shutdown during a build. Shutdown checks
also verify that the process exits and the project writer lock can be reopened.
`frontend/tests/simulation.test.ts` checks local deployment selection, unsaved
source blocking, duration submission, cancellation and continued polling after
closing and reopening the panel. These component tests do not qualify desktop
browser rendering or pointer interaction.

| Layer | Command | Scope |
| --- | --- | --- |
| Python service/source integration | `make test-editor` or `make -C ose-editor test-python` with prepared Python dependencies | Source fidelity, exact values, compound changes, undo/redo, disk conflicts/recovery, API auth/origins, unsaved CLI validation, exports and representative workload |
| Frontend component/domain tests | `npm test` in `ose-editor/frontend` | Graph endpoint/group projection, dependency highlighting, revisioned preview behavior, exact uint64 inputs and bounded array rendering |
| Frontend compilation | `make frontend-editor` | Strict Vue/TypeScript checking, bundled local frontend, layout worker and runtime license notices |
| Release installer | `make test-release` | Existing installer/private-Python/self-extraction regressions plus editor selection, launcher ownership, deselection and fallback |
| Real offline bundle | `python3 tools/release/check.py BUNDLE` | Install outside checkout without system Python; editor HTTP authoring, framework compilation and existing console/capture journeys |

The reference workload generator is `tests/workload.py`: thirty components,
265 ports, 120 acyclic subscriptions with fan-out, three deployments, five
visual groups, fifty shared blocks, a 2,048-element sequence, fixed 3×4 arrays,
separate schema overrides and more than 2,000 SDL fields. OSE validates the
complete workload using the same compiler path as application projects.

## Assisted connection coverage

`frontend/tests/connections.test.ts` covers root and cycle rejection, multiple
producers, dotted external topics, scoped directional reports, stale revisions,
shared reception conflicts, drag feedback, reverse gestures, collapsed-group
endpoints and the native publisher/destination form. The HTTP integration case
`test_connection_guidance_checks_unconnected_scoped_contracts` validates real SDL
catalogues for an unconnected incompatible pair, confirms that valid application
validation still passes, rejects its connection preview without partial changes,
and verifies that an edit invalidates the report. These component checks do not
qualify actual desktop pointer/keyboard interaction or graph frame rates.

Automated checks for this change passed on Termux ARM64: 64 Python integration
tests and 54 frontend tests, including the representative thirty-component
workload. Frontend checks ran after reinstalling the exact lockfile dependencies.

## Model v2 execution authoring

The execution inspector edits message Push/Pull modes, schema references,
inactivity timeouts, periodic/one-shot timers and automatic/manual initial arming.
Per-event output checklists retain independent message/timeout declarations;
empty selections authorize no output. Pull has no activating event. A single
compound input command validates through OSE, preserves surrounding sources,
lists affected handlers for review and supports undo/redo. Connected inputs
cannot become timers until their subscriptions are disconnected.

Graph cards label input modes and omit subscription handles for timers. Internal
activation arrows are optional; message arrows are blue and timeout arrows amber
and dashed. The activation table selects the corresponding input inspector.
Connection guidance uses event-to-output dependencies for v2, accepting passive
feedback and silent Push calculations. Activating cycles remain editable with
a warning that execution requires simulated `--microsteps`.
Python remains the authoritative model/activation validator. The editor exposes
application model v2 only: old versions produce a migration diagnostic, no graph
or table projection, and no structured model changes. Source editing and explicit
Save draft remain available. Deployment and scenario versions are unchanged.

Executed qualification on Termux: 73 Python tests and 70 frontend tests passed
(143 distinct cases), and the production Vue/TypeScript build passed. Coverage
includes atomic/rejected input edits, source fidelity and undo/redo, real unsaved
SDL/OSE validation through HTTP, independent event permissions, Pull conversion,
invalid/connected timers, optional arrows and input selection. The frontend also
checks a 2,500-component activation chain without recursive stack overflow.
The rebuilt entry assets are served over HTTP; all five manifest file hashes
verify, including the layout worker and runtime notices. These checks do not
qualify real-browser pointer interaction, visual rendering or frame-rate targets.

## Graphical component editing

Pencil and double-click navigation open a dedicated component canvas while
retaining the overview instance, search, group state and viewport. Ports,
timers and independent event/output permissions use source-preserving compound
commands with diff review and undo/redo. Port removal cleans subscriptions and
registered deployment overrides; renaming outputs updates permissions. Existing
SDL incompatibility reports and connected logical roots constrain port edits.

`frontend/tests/component-editor.test.ts` exercises navigation, keyboard and
pointer gestures, cancellation, independent events, forms and applied rename
selection. `tests/test_component_commands.py` covers atomic replacement,
removal, reference cleanup, duplication, undo/redo, disk isolation, rejection
rollback, current contract reports and models without deployment profiles.
These automated checks do not establish real-browser visual qualification.

## Remaining full-release qualification

- Full row-specific creation/modification/boundary evidence is not complete.
  `src/ose_editor/coverage.json` maps all 79 inventory IDs to actual implementation
  surfaces and tests, with explicit partial/unqualified status.
- YAML scalar fidelity, strict scalar resolution and rejection cases are covered;
  broader block-collection insertion/deletion and comment-attachment fixtures
  remain to be qualified.
- Annotated XSD has source-preserving XML/metadata controls and coupled primitive
  field type/name/cardinality edits. Automatic complex-field regeneration and
  synchronized cross-unit dependency-copy refactorings are incomplete. The
  authoritative SDL profile validator diagnoses invalid combinations.
- Refactoring a text declaration through YAML/JSON/XSD dependencies currently
  returns an explicit unsupported-operation error rather than rewriting those
  formats incorrectly. Broad mixed-format refactorings remain incomplete.
- Browser navigation, actual pointer/keyboard interactions, accessibility and
  Chromium/Firefox frame-rate/latency targets need full desktop-browser runs.
  Component tests under Happy DOM and server workload checks do not establish
  those results. This Termux environment has no Chromium or Firefox executable.
- The project has one writer, source/metadata save recovery and bounded server-side
  recovery of unsaved semantic drafts. Persistent editor IDs across arbitrary
  source rewrites and shared cursor/semantic undo integration remain future
  qualification/implementation work.

The editor must remain labelled an authoring milestone until these requirements
are implemented and the complete specification's acceptance evidence is recorded.
