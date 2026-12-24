pub(crate) const RATE_SCALE: u128 = 1_000_000;

/// A configured decimal, positive or negative, as an exact fraction rounded
/// to six decimal places (the precision of `rate_millionths`).
pub(crate) fn exact_fraction(value: f32) -> num_rational::BigRational {
    let millionths = (f64::from(value) * RATE_SCALE as f64).round() as i64;
    num_rational::BigRational::new(millionths.into(), (RATE_SCALE as i64).into())
}

/// The multiplier `max(0, 1 + change)` of a configured change (e.g. −0.25)
/// in millionths.
pub(crate) fn change_factor_millionths(change: f32) -> u128 {
    let scale = RATE_SCALE as i128;
    (scale + (f64::from(change) * RATE_SCALE as f64).round() as i128).max(0) as u128
}

/// Converts a configured nonnegative rate to six decimal places before settlement.
pub(crate) fn rate_millionths(rate: f32) -> u128 {
    (f64::from(rate) * RATE_SCALE as f64).round() as u128
}
