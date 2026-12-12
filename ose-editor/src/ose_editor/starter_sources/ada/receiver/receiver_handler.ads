with Ose_receiver;
package Receiver_Handler is
   type Object is new Ose_receiver.Handler with null record;
   overriding procedure On_input
     (Self : in out Object; Ctx : in out Ose_receiver.Context; Input : Ose_receiver.Input_input);
end Receiver_Handler;
