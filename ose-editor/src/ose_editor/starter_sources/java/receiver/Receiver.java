import org.sdlose.InputProtocol.Reference;
import org.sdlose.generated.receiver.API;
import sdl.globaltypes.tick.Tick;

public final class Receiver extends API.Handler {
    @Override public void on_input(API.Context ctx, Reference<Tick> input) throws Exception {
        System.err.println("Tick " + (input.message.count & 0xFFFFFFFFL));
    }
}
