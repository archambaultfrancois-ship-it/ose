from tick import Tick


def on_clock(ctx, input):
    ctx.publish_out(Tick(count=ctx.activation_index))
