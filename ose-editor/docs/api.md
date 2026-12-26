# OSE Model Editor API

The local service serves one configured application project under `/api/v1`.
Local access is direct by default. Starting with `--auth` requires
`Authorization: Bearer <access-token>`; obtain the token from the file printed
by the CLI. `GET /api/v1/auth` is available without a token and reports
`auth_required`, allowing the frontend to open the workspace automatically.
Cross-origin browser API access is rejected in both modes.
The compiled English frontend is served from `/` without a CDN.

## Project and source reads

| Method/path | Response |
| --- | --- |
| `GET /project` | Revision, documents/projections, model/deployment selection, workspace state, diagnostics and current validation. |
| `GET /capabilities` | Editor/engine/source versions, formats and coverage qualification manifest. |
| `GET /document?file=ID` | Exact source text, format and project revision for a registered document. |
| `GET /changes` | Diffs between maintained sources on disk and the authoring draft. |
| `GET /usages?name=TEXT` | Bounded, explicitly labelled source occurrences; this search does not drive refactorings. |

File IDs identify registered sources, not arbitrary filesystem paths. A source
root can be added only through the CLI's `--source-root`. JSON projection values
outside JavaScript integer precision and exact decimal values use
`{"$number":"literal"}`; source/property operations pass numeric JSON literals
as strings. Syntax-invalid documents retain an explicitly stale last valid
projection where available.

Projects also expose `model_contexts` (definition/deployment IDs per model),
`definitions` (manifest IDs and their source model/default deployment),
`subsystems` (per-model instance interfaces with resolved public port contracts)
and `schema_contexts` (local schema spellings mapped to project input scopes).
Nested source documents use the same registered file IDs and revision protocol.

## Shared commands

`POST /commands/prepare` accepts `{revision, command}` and returns a prepared
operation `{id, revision, changes, handlers_to_review, external_consumers}`.
Changes contain file diffs and SDL field identity changes when detected.
Preparation does not apply the edit or change maintained files.

`POST /commands/apply` accepts `{revision, id}` and returns the updated project.
`POST /undo` and `/redo` accept `{revision}`. Stale revisions return HTTP 409;
invalid commands return 422 and missing objects/previews return 404.

| Command `action` | Other properties |
| --- | --- |
| `source` | `file`, exact `text` (incomplete syntax allowed) |
| `set` | `file`, `path` array, exact JSON `literal`; use `-` to append an array item |
| `delete` | `file`, `path` |
| `rename_key` | `file`, `path`, `name`; local property rename only |
| `rename` | `kind`, `old`, `name`; kinds `component`, `subsystem`, `port`, `subscription`, `parameter`; ports require `direction` |
| `instantiate_subsystem` | `name`, definition `source` relative to the edited model |
| `create_subsystem` | `name`, new relative `directory`; prepares empty definition/model/deployment drafts |
| `remove_subsystem` | Instance `name`; removes parent subscriptions and deployment selections, keeps definition sources |
| `expose_subsystem_port` | Loaded `definition` ID, `direction` (`inputs`/`outputs`/`parameters`), public `name`, internal `target` |
| `extract_subsystem` | Local `components` array, instance `name`, new relative `directory`; derives interfaces and migrates internal subscriptions/deployments |
| `rename` for SDL | `kind: "sdl"`, `file`, declaration `path`, `name`; scoped text-SDL references and roots |
| `add_component` | `name`, optional `copy` component; copied handlers/parameter references stay shared |
| `remove_component` | `name`; includes owned subscriptions and registered deployment entries |
| `configure_output` | `component`, `port`, `description` (logical `root`, optional `schema`); optional `create: true` rejects existing names |
| `duplicate_port` | `component`, `direction` (`inputs`/`outputs`), `source`, new `port`; copies the declaration without subscriptions or implicit output permissions |
| `remove_port` | `component`, `direction`, `port`; removes subscriptions, their deployment overrides and affected output activation references atomically |
| `configure_activation` | `component`, `input`, `event` (`message`/`timeout`), `output`, boolean `enabled`; optional `previous: {input, event, output}` replaces an existing permission atomically when enabled |
| `connect` | `name` (subscription ID), `from`, `to`, optional `external` |
| `sdl_edit` | `file`, declaration `path`, `property`, string `value` |
| `sdl_add` | `file`, parent `path` or empty string, `kind`, `name`, optional `value` |
| `sdl_delete` | `file`, declaration `path` |
| `sdl_stabilize_ids` | SDL `file`; make current implicit IDs explicit before structural edits |
| `comment` | SDL `file`, comment `index`, complete comment `value` |
| `workspace` | Any of `positions`, `groups`, `views`, `pinned` |
| `deployment` | New filename `name` relative to the edited model, optional `copy` deployment ID |
| `select_deployment` | Registered deployment `file` |
| `create_document` | New source filename `name`, optional exact `text` |
| `export_schema` | Registered schema `file`, `format` (`sdl`, `json`, `yaml`, `xsd`), new filename `name` outside active inputs; conversion is previewed and preserves the original |

JSON paths address structured properties, including descriptor fields. Text-SDL
declaration paths identify the current projection's tree nodes and are revision
bound. The source syntax tree remains distinct from resolved SDL catalogues.

Commands may include a registered `model` ID to edit a nested definition.
Omission targets the application model. Scoped commands update that model's
registered deployments and public interface references together. Workspace
positions/groups for nested models are stored under `workspace.models`.
Definition edits affect every instance. All paths remain within configured
source roots. Extraction preserves original handler locations through relative
references and includes every new source in its preview, undo and save journal.

`configure_input` also accepts `create: true` to reject an existing port instead
of updating it. Port edits validate the resulting model and all registered
deployments, connected logical roots and any applicable current SDL contract
reports. Activation edits preserve independent message/timeout permissions;
Pull inputs cannot activate outputs and timers only expose timeout events.
Activation cycles remain editable and require simulated `--microsteps` at launch.
All component operations use the same revisioned preview/apply and undo protocol;
none write application sources to disk until an explicit save.

## Validation

`POST /validation` accepts `{revision, deployment?, schema?}`. Omitting `schema`
checks the whole application with the selected deployment; supplying a schema
input name checks that source set independently. The response contains a job ID.
`GET /validation/ID` returns status/progress, immutable snapshot revision,
diagnostics, resolved descriptors, SDL catalogues, directional subscription
reports and initial-value codec previews. `DELETE /validation/ID` cancels it.

Composed applications resolve all definition drafts through the engine resolver
before validation. `model_contracts` maps source model IDs to their subscription
reports; `contracts` retains application-level authored subscription IDs.

Full-application results also include `connection_contracts`: directional SDL
reports for distinct publisher/consumer schema-input pairs sharing a logical
root, including unconnected ports and external topics. Each item contains
`publisher_schema`, `consumer_schema`, `root`, `compatible`, `code`, `path` and
`message`. Candidate incompatibility does not itself fail application validation;
existing subscriptions are still checked independently. These reports apply only
to their exact project revision. The graph marks candidates unchecked when a
current report is unavailable. Preparing a connection rejects a known incompatible
pair from the current validation; it never reuses a stale report.

Jobs are serialized per project; a newer request cancels pending/active older
work. Subprocesses have bounded duration and cancellation terminates their
process group. Results for an older project revision are marked stale.
Temporary generation does not compile application handlers or run deployment
commands. It leaves application sources and ordinary build directories intact.

## Simulation

`POST /simulation` accepts `{revision, deployment, duration}` and returns HTTP
202 with the run state. It requires saved sources, a registered local deployment
and a positive duration in simulated seconds. A run builds and executes the
saved application in a dedicated directory under `.ose-editor/simulations/`.
One run can be active per project. Source saves resume after the run terminates.

`GET /simulation` returns the latest run or null. The response includes the
saved revision, phase, recent logs and any result or error.
`DELETE /simulation/ID` requests cancellation.
`GET /simulation/ID/trace` streams the JSONL trace once it is closed.

Starting with unsaved sources, an outdated revision, externally changed saved
files or an active run returns HTTP 409. Invalid durations and unregistered or
non-local deployments return HTTP 422. Draft edits remain available during a
run; saving and downloading its active trace return HTTP 409. Shutting down the
editor stops the build or simulation before releasing the project lock.

## Save and recovery

`POST /save` accepts `{revision, allow_invalid?: false}`. Known syntax/validation
errors require the explicit draft option. Saving verifies disk baselines and
returns HTTP 409 with `{message, conflicts}` on external changes. Each conflict
contains `file`, `baseline`, `draft` and `disk` for deliberate review.

Per-file atomic writes and a recovery journal protect compound saves. An
interrupted save blocks further mutations until `POST /recovery` receives
`{choice: "restore"}` or `{choice: "complete"}`. Recovery refuses to overwrite
files changed externally after the interruption. Successful save returns a new
project revision. No operation applies changes to a running OSE application.

Applied unsaved revisions are retained in a private server-side recovery file,
bounded to 64 MiB. When `/project` reports `draft_recovery`, use
`POST /draft-recovery` with `{revision, restore: true}` to restore it or
`{revision, restore: false}` to discard it. Restoration rechecks disk baselines
and changes the authoring draft only.


### Diagnostic source locations

Diagnostics retain `severity`, `origin`, `message` and an optional `file`.
Syntax diagnostics and validation failures may additionally include `line` and
`column` (one-based Unicode code-point coordinates) when the parser reports a
location, together with the applied `revision`. Clients must not assume a precise
location when these fields are absent, or reuse coordinates after the source has
changed. Validation maps reported temporary snapshot filenames back to registered
project document IDs. Suggested editor corrections are prepared through the
existing command-preview API and require explicit application.

### Optional simulation captures

`POST /api/v1/simulation` accepts an optional `topics` list (up to 32 topic
patterns, each at most 256 characters). Omit it or use an empty list for
trace-only runs. The snapshot reports `topics` and the boolean `capture`.

- `GET /api/v1/simulation/{identifier}/capture` downloads the run's PCAPNG.
- `GET /api/v1/simulation/{identifier}/publication/{line}` uses a one-based
  trace line to find the publication topic, virtual nanosecond and optional
  application ID. Returns `status` equal to `matched` with a decoded SDL
  `message`, or `unrecorded`, `unmatched` or `ambiguous` with no message.
  Only timelines within the viewer limits are eligible. Live artifacts return
  409, absent artifacts 404 and invalid selections 422.

### Timeline cases

`POST /api/v1/simulation` accepts an optional `case` object. Times in this
object and limits are unsigned decimal strings. Times use virtual nanoseconds.
The duration must equal the simulation duration after conversion.

```json
{
  "version": 1,
  "duration_ns": "2200000000",
  "pause": {"component": "producer", "from_ns": "500000000", "until_ns": "1000000000"},
  "checks": [
    {"topic": "producer.out", "kind": "count", "from_ns": "500000000", "until_ns": "1000000000", "limit": "0"},
    {"topic": "producer.out", "kind": "read", "reader": "receiver", "from_ns": "0", "until_ns": "2200000000", "limit": "0"}
  ]
}
```

`pause` can be null. Supply a suspension or at least one check. Each check
targets an exact topic within `[from_ns, until_ns)`. Kinds are `count` (exact
number), `silence` (longest gap including endpoints, in ns) and `read` (first
observed read by `reader` within the specified ns for every publication).
The latter two require at least one publication. A suspension uses the same
half-open convention and must resume before the horizon.

The simulation snapshot includes the case and, on completion, `result.checks`
in declaration order. Each item contains `passed`, `detail` and `line` (one-based
trace line, null when no single event witnesses a failure). A completed run can
have failing checks. An interrupted or incomplete simulation cannot pass a case.

- `GET /api/v1/simulation/{identifier}/junit` returns the executed JUnit suite.
- `GET /api/v1/simulation/runner` downloads the standalone Python CLI runner.
