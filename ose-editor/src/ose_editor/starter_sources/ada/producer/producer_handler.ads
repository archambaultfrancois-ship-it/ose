with Ose_producer;
package Producer_Handler is
   type Object is new Ose_producer.Handler with null record;
   overriding procedure On_clock
     (Self : in out Object; Ctx : in out Ose_producer.Context; Input : Ose_producer.Input_clock);
end Producer_Handler;
