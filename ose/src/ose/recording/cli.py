"""Command-line entry points for interactive recording and capture replay."""
import asyncio
import json
import os
from pathlib import Path
import signal

from ose.cli_help import add_command
from ose.recording import DEFAULT_LABEL, session_label


def add_execution_controls(command, *, replay=False):
    from ose.recording.control import control_help
    scope = "both realtime and simulated replay" if replay else "simulated run only"
    command.add_argument("--interactive", action="store_true",
                         help=f"open the control console ({scope}); starts paused; help or ? lists commands")
    script = command.add_mutually_exclusive_group()
    script.add_argument("--command", action="append", help=f"script a control command ({scope}); repeat; starts paused")
    script.add_argument("--command-file", help=f"UTF-8 control script ({scope}); starts paused; exclusive with --command")
    command.epilog += "\n\n" + control_help(replay=replay, mode=None if replay else "simulated")


def add_batch_recording_options(command):
    command.add_argument('--record', action='append', metavar='TOPIC_GLOB[, FILTER]',
                         help='capture matching topics, optionally filtered; repeat to union clauses; overwrites output')
    command.add_argument('--record-file', metavar='FILE',
                         help='capture destination .pcapng or .mcap (default with --record: capture.pcapng)')
    command.add_argument('--record-from', metavar='TIME',
                         help='inclusive capture start position (default: 0; seconds or ns/us/ms/s/min)')
    command.add_argument('--record-until', metavar='TIME',
                         help='exclusive capture end position (default: command end); requires --record')


def read_control_commands(args):
    return (Path(args.command_file).read_text(encoding="utf-8").splitlines()
            if args.command_file is not None else args.command)


def add_record_parser(commands):
    command = add_command(commands, "record", "discover and interactively record live application outputs",
        "Open the recorder console and discover outputs of the running application.\n"
        "Use list, show and select to choose outputs, then start and stop to capture.\n"
        "Type help in the console for commands, filters and output-file settings.\n"
        "Repeat --command to execute console commands in order.",
        ["ose record", "ose record --command list --command quit",
         "ose record --command 'select all' --command 'start capture.pcapng' --command 'wait 10' --command quit",
         "ose record --distributed --host 127.0.0.1 --port 7000 --insecure"])
    command.add_argument("-l", "--label", type=session_label, default=DEFAULT_LABEL,
                         help="informational session label (default: recorder)")
    command.add_argument("--endpoint", help="active application endpoint JSON (default: build/endpoint.json when present); exclusive with --host/--port")
    command.add_argument("--host", help="target broker or coordinator host")
    command.add_argument("--port", type=int, help="target broker or coordinator TCP port")
    command.add_argument("--distributed", action="store_true", help="discover remote workers (inferred from the endpoint by default)")
    command.add_argument("--tls-ca", help="trusted CA certificate file for distributed mutual TLS")
    command.add_argument("--tls-cert", help="distributed client certificate file")
    command.add_argument("--tls-key", help="private key file matching --tls-cert")
    command.add_argument("--insecure", action="store_true", help="distributed loopback-only development mode")
    command.add_argument("--sdl-root", default=os.environ.get("SDL_ROOT"), help="SDL checkout for recording support (default: SDL_ROOT or installed runtime)")
    command.add_argument("--capacity", type=int, default=256, help="capture queue message limit per endpoint (default: 256)")
    command.add_argument("--byte-budget", type=int, default=8 * 1024 * 1024, help="capture queue byte limit per endpoint (default: 8388608 / 8 MiB)")
    command.add_argument("--max-frame", type=int, default=1024 * 1024, help="maximum transport frame size in bytes (default: 1048576 / 1 MiB)")
    command.add_argument("--command", action="append", help="execute a console command; repeat to script a session")
    command.set_defaults(_handler=run_record)


def add_replay_parser(commands):
    command = add_command(commands, "replay", "replay a recording into simulated or live application topics",
        "Replay matching application topic names; use --map to select or rename topics.\n"
        "Real-time replay is the default and publishes into an already running application.\n"
        "Simulation starts an application with --mode simulated; no time limit by default.\n"
        "Interactive and scripted controls start paused in both modes.\n"
        "Connection options and --speed require --mode realtime.",
        ["ose replay capture.pcapng --interactive",
         "ose replay inputs.mcap --record 'analyzer_*.vibration' --record-file results.mcap",
         "ose replay capture.pcapng --map recorded.topic=external.topic --interactive",
         "ose replay capture.pcapng --map recorded.topic=external.topic --mode simulated --duration 30",
         "ose replay capture.pcapng --map recorded.topic=external.topic --command 'step 100ms' --command status"])
    command.add_argument("recording", help="SDL PCAPNG or MCAP capture")
    command.add_argument('--disable-component', action='append', default=[], metavar='NAME', help='leave this component inactive at startup (simulated replay only); repeat')
    command.add_argument("--plan", default="build/plan.json", help="target deployment plan (default: build/plan.json)")
    command.add_argument("--map", dest="mappings", action="append",
                         metavar="RECORDED_TOPIC=APPLICATION_TOPIC", help="select and map a topic; repeat; default: matching application topic names")
    command.add_argument("--mode", choices=("simulated", "realtime"), default="realtime", help="replay destination and clock (default: realtime)")
    command.add_argument("--schema-policy", choices=("exact", "compatible"), default="exact",
                         help="recorded schema policy (default: exact; compatible adapts messages to the target contract)")
    command.add_argument("--loops", type=int, default=1, help="total playback passes (default: 1; 0: infinite)")
    command.add_argument("--duration", type=float, help="exclusive replay time limit in seconds (default: no time limit in either mode)")
    command.add_argument("--workers", type=int, help="simulation worker count (default: 1; simulated mode only)")
    command.add_argument("--microsteps", action="store_true", help="use logical publication stages (simulated replay only)")
    command.add_argument("--max-microsteps", type=int, help="activation-stage limit per timestamp (default: 10000; requires --microsteps)")
    command.add_argument("--start-ns", type=int, help="inclusive source publication timestamp in nanoseconds")
    command.add_argument("--end-ns", type=int, help="exclusive source publication timestamp in nanoseconds")
    command.add_argument("--trace", help="output deterministic trace file (simulated mode only)")
    command.add_argument("--speed", type=float, help="real-time playback rate (default: 1; 0: maximum speed)")
    add_execution_controls(command, replay=True)
    add_batch_recording_options(command)
    command.add_argument("--endpoint", help="live endpoint JSON (default: plan's active endpoint.json); exclusive with --host/--port")
    command.add_argument("--host", help="target broker or coordinator host")
    command.add_argument("--port", type=int, help="target broker or coordinator TCP port")
    command.add_argument("--distributed", action="store_true", help="publish through the distributed coordinator")
    command.add_argument("--tls-ca", help="trusted CA certificate file for distributed mutual TLS")
    command.add_argument("--tls-cert", help="CA-signed distributed client certificate")
    command.add_argument("--tls-key", help="private key file matching --tls-cert")
    command.add_argument("--insecure", action="store_true", help="distributed loopback-only development mode")
    command.set_defaults(_handler=run_replay)


def run_record(args):
    from ose.recording.console import run

    async def recording():
        task = asyncio.create_task(run(args))
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, task.cancel)
        try:
            return await task
        except asyncio.CancelledError:
            return 130

    return asyncio.run(recording())


def run_replay(args):
    commands = read_control_commands(args)
    from ose.execution.simulation.options import microstep_limit
    microstep_limit(args.microsteps, args.max_microsteps)
    if args.mode == "simulated":
        from ose.recording.replay import run
        if (args.distributed or args.insecure or any(value is not None for value in
                (args.speed, args.endpoint, args.host, args.port, args.tls_ca, args.tls_cert, args.tls_key))):
            raise ValueError("speed and connection options require --mode realtime")
        summary = asyncio.run(run(args.recording, args.plan, args.duration, mappings=args.mappings,
            start_ns=args.start_ns, end_ns=args.end_ns,
            workers=1 if args.workers is None else args.workers, trace=args.trace, loops=args.loops,
            schema_policy=args.schema_policy, interactive=args.interactive, commands=commands,
            **({'disabled': args.disable_component} if args.disable_component else {}),
            record=args.record, record_file=args.record_file,
            record_from=args.record_from, record_until=args.record_until,
            **({"microsteps": True, "max_microsteps": args.max_microsteps} if args.microsteps else {})))
    else:
        from ose.recording.live_replay import run
        if args.disable_component:
            raise ValueError('--disable-component is a launch option; use ose component disable for live replay')
        if args.microsteps or args.workers is not None or args.trace is not None:
            raise ValueError("--workers, --trace and --microsteps require simulated replay")

        async def replay():
            task = asyncio.create_task(run(args.recording, args.plan, args.duration, mappings=args.mappings,
                start_ns=args.start_ns, end_ns=args.end_ns, speed=1 if args.speed is None else args.speed,
                endpoint=args.endpoint, host=args.host, port=args.port, distributed=args.distributed,
                tls_ca=args.tls_ca, tls_cert=args.tls_cert, tls_key=args.tls_key,
                insecure=args.insecure, interactive=args.interactive, commands=commands, loops=args.loops,
                schema_policy=args.schema_policy, record=args.record, record_file=args.record_file,
                record_from=args.record_from, record_until=args.record_until))
            loop = asyncio.get_running_loop()
            for sig in (signal.SIGINT, signal.SIGTERM):
                loop.add_signal_handler(sig, task.cancel)
            try:
                return await task
            except asyncio.CancelledError:
                return None
            finally:
                for sig in (signal.SIGINT, signal.SIGTERM):
                    loop.remove_signal_handler(sig)

        summary = asyncio.run(replay())
        if summary is None:
            return 130
    print(json.dumps(summary), flush=True)
    return 1 if summary.get("refused", 0) else 0
