pub(crate) const RATE_SCALE: u128 = 1_000_000;

/// Converts a configured nonnegative rate to six decimal places before settlement.
pub(crate) fn rate_millionths(rate: f32) -> u128 {
    (f64::from(rate) * RATE_SCALE as f64).round() as u128
}
