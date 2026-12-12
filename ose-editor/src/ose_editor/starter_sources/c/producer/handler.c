#include "component.h"

static int on_clock(OseContext *ctx, const Input_clock *input) {
    (void)input;
    Tick tick = {0};
    tick.count = (uint32_t)ose_tick_index(ctx);
    return publish_out(ctx, &tick);
}

const ComponentCallbacks component_callbacks = {.on_clock = on_clock};
