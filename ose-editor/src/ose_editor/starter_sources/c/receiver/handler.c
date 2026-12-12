#include "component.h"
#include <inttypes.h>
#include <stdio.h>

static int on_input(OseContext *ctx, const Input_input *input) {
    if (!input->message) return ose_fail(ctx, "missing tick message");
    fprintf(stderr, "Tick %" PRIu32 "\n", input->message->count);
    return 1;
}

const ComponentCallbacks component_callbacks = {.on_input = on_input};
