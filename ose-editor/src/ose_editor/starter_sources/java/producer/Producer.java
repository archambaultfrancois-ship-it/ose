import org.sdlose.InputProtocol.Reference;
import org.sdlose.generated.producer.API;
import sdl.globaltypes.tick.Tick;

public final class Producer extends API.Handler {
    @Override public void on_clock(API.Context ctx, Reference<Void> input) throws Exception {
        Tick tick = new Tick();
        tick.count = ctx.activationIndex().intValue();
        ctx.publish_out(tick);
    }
}
