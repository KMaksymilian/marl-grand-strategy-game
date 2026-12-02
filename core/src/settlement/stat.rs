/// Compatibility path for the stat type defined in `buildings::definition`.
///
/// ```
/// use simulation_core::{buildings::definition, settlement::stat};
/// let _: definition::StatType = stat::StatType::HousingCapacity;
/// ```
pub use crate::buildings::definition::StatType;
