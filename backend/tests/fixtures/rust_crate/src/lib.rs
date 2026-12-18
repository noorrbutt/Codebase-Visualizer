mod foo;
mod a;
mod c;

use crate::a::b;
use crate::c::d;

pub fn run() {
    let _ = b::value();
    let _ = d::value();
}
