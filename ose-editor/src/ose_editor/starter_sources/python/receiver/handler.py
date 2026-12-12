import sys


def on_input(ctx, input):
    print(f"Tick {input.message.count}", file=sys.stderr, flush=True)
