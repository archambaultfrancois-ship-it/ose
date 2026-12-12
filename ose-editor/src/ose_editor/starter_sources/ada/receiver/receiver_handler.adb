with Ada.Text_IO;
with Interfaces;
package body Receiver_Handler is
   overriding procedure On_input
     (Self : in out Object; Ctx : in out Ose_receiver.Context; Input : Ose_receiver.Input_input) is
      pragma Unreferenced (Self, Ctx);
   begin
      if Input.Present then
         Ada.Text_IO.Put_Line (Ada.Text_IO.Standard_Error, "Tick" & Interfaces.Unsigned_32'Image (Input.Message.F_count));
      end if;
   end On_input;
end Receiver_Handler;
