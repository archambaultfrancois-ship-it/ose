use crate::container::{Callbacks, Context, InputReference, Result};
use crate::types::tick::Tick;

#[derive(Default)]
pub struct Handler;

impl Callbacks for Handler {
    fn on_clock(&mut self, ctx: &mut Context, _input: &InputReference<()>) -> Result {
        ctx.publish_out(&Tick { count: ctx.activation_index() as u32 })
    }
}
