with Interfaces;
with SDL_Tick;
package body Producer_Handler is
   overriding procedure On_clock
     (Self : in out Object; Ctx : in out Ose_producer.Context; Input : Ose_producer.Input_clock) is
      pragma Unreferenced (Self, Input);
      Tick : SDL_Tick.T_Tick;
   begin
      Tick.F_count := Interfaces.Unsigned_32 (Ose_producer.Activation_Index (Ctx));
      Ose_producer.Publish_out (Ctx, Tick);
   end On_clock;
end Producer_Handler;
