use crate::container::{Callbacks, Context, InputReference, Result};
use crate::types::tick::Tick;

#[derive(Default)]
pub struct Handler;

impl Callbacks for Handler {
    fn on_input(&mut self, _ctx: &mut Context, input: &InputReference<Tick>) -> Result {
        let tick = input.message.as_ref().ok_or("missing tick message")?;
        eprintln!("Tick {}", tick.count);
        Ok(())
    }
}
