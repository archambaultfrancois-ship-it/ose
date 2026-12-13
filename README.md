# OSE — Orchestration, Simulation, Exécution

<p align="center">
  <img src="docs/branding/ose-banner.svg" alt="OSE — Orchestration, Simulation, Exécution" width="960">
</p>

OSE lets you **simulate and deploy the same software components**. Define how
sensors, processing code, and controllers exchange messages with SDL contracts.
Run those components with a virtual clock to reproduce a scenario, then run them
in real time locally or across machines.

## Try it with Vibration Watch

Two simulated sensors in C generate vibration signals. Rust analyzers measure
their intensity, and a Python component raises an alarm when the threshold is
exceeded. The demo runs on your computer without sensor hardware.

```mermaid
flowchart LR
    S1[Sensor 1 · C] --> A1[Analyzer 1 · Rust]
    S2[Sensor 2 · C] --> A2[Analyzer 2 · Rust]
    A1 --> AL[Alarm · Python]
    A2 --> AL
    AL --> O[Display · Python]
```

Run the same scenario with one and four simulation workers and compare the
logical traces byte for byte. With the same model, inputs, executables,
parameters, and initial state, deterministic components produce identical traces
in a compatible environment. Then run the application in real time and change
the alarm threshold from the web console while it is running.

**[Run the demo](docs/quick-start.md)**

## What's in the repository

- **[SDL](sdl/README.md)** (Schema Design Language) generates message codecs
  for C99, Rust, Python, Java, Ada, and Matlab/Octave. It also provides catalogue filtering,
  recording/replay tools, and a Wireshark adapter.
- **[OSE](ose/README.md)** (Orchestration, Simulation, Exécution) orchestrates
  and executes component graphs with SDL message contracts, bounded RAM delivery, external clients,
  deterministic parallel simulation, and [distributed real-time deployment](ose/docs/distributed.md).
- **[OSE Web Console](ose-ws/README.md)** (`ose ws`) provides an independent
  English-language web interface for diagnostics, scalar measurements, message
  captures and typed parameter editing in a running OSE application.
- **[OSE Model Editor](ose-editor/README.md)** (`ose editor`) provides graphical
  authoring of OSE models, deployments and SDL schemas, with synchronized
  structured/source views, revisioned changes and offline validation. Its
  [validation record](ose-editor/docs/validation.md) tracks initial-release qualification.
- **[Vibration Watch](vibration-watch/README.md)** is a runnable SDL/OSE application
  with C sensors, Rust analyzers, Python alarms, and local, simulated or distributed execution.
- **[Thermal Workshop](thermal-workshop/README.md)** is an ose ws load application
  with 20 components, feedback control loops and variable nested SDL messages.

Pour créer une application depuis un dossier vide, suivez le
**[tutoriel en français : une calculatrice OSE en C](docs/tutoriel-application-c.md)**.
Il part d'une spécification simple et couvre les handlers Push, les lectures
Pull/get par identifiant, les timers, la compilation et les exécutions locales.

Pour développer des parties de l'application séparément, consultez le
[guide de développement et d'intégration avec sous-systèmes](docs/developpement-sous-systemes.md) :
interfaces publiques, tests autonomes, profils d'intégration et composition récursive.

OSE depends on SDL's public generator and runtime APIs. SDL builds and
runs independently of OSE. Each project owns its sources, tests,
examples, documentation, dependencies, and build outputs.

See the shared [technical glossary](GLOSSARY.md) for terminology used across
SDL, OSE and the Web Console.
The shared [project logo and visual assets](docs/branding/README.md) reuse the
OSE Web Console's mark.

Clone the repository and enter its root:

```sh
git clone git@github.com:archambaultfrancois-ship-it/ose.git
cd ose
```

Paths below are relative to this repository root. The engine project is in
`ose/` inside the checkout (for example, `~/ose/ose`); SDL is in `sdl/`
(`~/ose/sdl`).

```text
sdl/                    SDL project root
  sdlc/                 SDL compiler and binding generators
  runtime/              Language runtimes, filtering and recording services
  schemas/              Shared source schemas
  tests/                Tests, fixtures, and benchmarks
  examples/             Runnable SDL examples
  tools/                Filter, recording, and Wireshark tools
  docs/                 SDL documentation
ose/                    OSE project root
  src/                  Modeling and execution engine
  sdk/                  Component and external client SDKs
  tests/                Unit and integration tests
  examples/             Component graphs and client examples
  docs/                 OSE documentation
.github/workflows/      Repository CI
ose-ws/                 Standalone Python web server and bundled Vue frontend
ose-editor/             Independent model editor service, bundled Vue frontend and tests
vibration-watch/         Application sources, scenarios, tests and deployment tools
thermal-workshop/        20-component feedback and variable-message load application
```

A [local autonomous CI watchdog](docs/ci-watchdog.md) can monitor GitHub Actions
and use Codex to diagnose, test and publish bounded repairs.

Implemented projects have separate GitHub Actions workflows. Vibration Watch
uses this checkout's SDL/OSE framework directly and is also tested when its
framework or web console dependencies change. From the repository root, run
`make -C vibration-watch validate` and `make -C vibration-watch test`.

## Python requirement

The checkout automatically detects **Python 3.10 or later in `PATH`**. It prefers
a compatible `python3`, then accepts a versioned command such as `python3.12`.
The same interpreter is used for every checkout command:

```sh
make python-info
make setup
```

Dependencies are stored in `build/python-deps`; the application, console, editor
and Make commands all run with that same Python. Checkout commands do not create
or select virtual environments. See the [application environment reference](docs/application-environment.md).

Filtering (`sdl_filter`) and recording (`sdl_recording`) are required services.
`make`, `make setup` and backend test targets build them with the selected Python.
Source builds require Rust/Cargo 1.83+, a C compiler and Python development headers;
framework releases include the compiled services.

The [offline installation bundle](docs/release.md) carries its own compatible
Python runtime. Installing and running that bundle does not require Python on
the target machine; the PATH requirement above applies to checkout development.

## Local application environment

For Bash development, source the framework environment from your application
root in each terminal:

```sh
cd /path/to/application
source /path/to/ose/setenv.sh
ose app env
```

This selects the application, prepares source paths and enables CLI completion
in interactive Bash. The shortcuts are `app-cd`, `app-build` and `app-run`.
See the [application environment reference](docs/application-environment.md)
for Python requirements, working directories, recording commands and parameter
import/export. The [quick start](docs/quick-start.md) demonstrates these commands
with Vibration Watch.

For installation outside the checkout, use the
[offline framework release guide](docs/release.md).

## Build and test

From the repository root:

```sh
make check-sdl
make check-ose
make check             # Both projects, sequentially
make test              # Both projects, verbose output
```

The root Makefile also forwards other SDL targets, such as `make test-java`
and `make test-recording`. Project-specific commands remain available:

```sh
make -C sdl test-c
make -C sdl test-recording-native
make -C ose test-java
make -C ose demo
```

See each project's README for its toolchains and optional dependencies.
OSE uses `sdl/` by default. Set `SDL_ROOT` or pass `--sdl-root` to select
another SDL project directory containing `sdlc/` and `runtime/`.
The root Makefile also accepts `SDL_ROOT=/absolute/path/to/ose/sdl` for OSE targets.
