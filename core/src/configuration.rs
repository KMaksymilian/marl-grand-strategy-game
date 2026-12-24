use crate::buildings::passive::TradeLimitBonuses;
use crate::buildings::productivity::{InvalidTravelCosts, TravelCostEfficiencyPolicy};
use serde::Deserialize;
use std::fmt;
use std::path::Path;

#[derive(Debug, Clone, Copy)]
pub struct Configuration {
    pub economy: EconomyConfiguration,
}

#[derive(Debug, Clone, Copy)]
pub struct EconomyConfiguration {
    pub building_productivity: TravelCostEfficiencyPolicy,
    pub trade_limits: Option<TradeLimitBonuses>,
    pub national_stock_capacity_per_settlement: Option<u32>,
    /// Tiles a caravan moves per turn before decrees.
    pub caravan_speed: Option<u32>,
}

#[derive(Debug)]
pub enum ConfigurationError {
    Read(std::io::Error),
    Parse(toml::de::Error),
    InvalidTravelCosts(InvalidTravelCosts),
    ZeroCaravanSpeed,
}

impl fmt::Display for ConfigurationError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Read(error) => write!(f, "cannot read configuration: {error}"),
            Self::Parse(error) => write!(f, "invalid configuration TOML: {error}"),
            Self::InvalidTravelCosts(_) => write!(
                f,
                "economy.building_productivity.full_productivity_cost must be smaller than zero_productivity_cost"
            ),
            Self::ZeroCaravanSpeed => write!(f, "economy.caravan_speed must be positive"),
        }
    }
}

impl std::error::Error for ConfigurationError {
    fn source(&self) -> Option<&(dyn std::error::Error + 'static)> {
        match self {
            Self::Read(error) => Some(error),
            Self::Parse(error) => Some(error),
            Self::InvalidTravelCosts(_) | Self::ZeroCaravanSpeed => None,
        }
    }
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct RawConfiguration {
    economy: RawEconomy,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct RawEconomy {
    building_productivity: RawBuildingProductivity,
    trade_limits: Option<TradeLimitBonuses>,
    national_stock_capacity_per_settlement: Option<u32>,
    caravan_speed: Option<u32>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct RawBuildingProductivity {
    full_productivity_cost: u32,
    zero_productivity_cost: u32,
}

impl Configuration {
    pub fn load(path: impl AsRef<Path>) -> Result<Self, ConfigurationError> {
        let source = std::fs::read_to_string(path).map_err(ConfigurationError::Read)?;
        Self::from_toml(&source)
    }

    pub fn from_toml(source: &str) -> Result<Self, ConfigurationError> {
        let raw: RawConfiguration = toml::from_str(source).map_err(ConfigurationError::Parse)?;
        let settings = raw.economy.building_productivity;
        let policy = TravelCostEfficiencyPolicy::new(
            settings.full_productivity_cost,
            settings.zero_productivity_cost,
        )
        .map_err(ConfigurationError::InvalidTravelCosts)?;
        if raw.economy.caravan_speed == Some(0) {
            return Err(ConfigurationError::ZeroCaravanSpeed);
        }
        Ok(Self {
            economy: EconomyConfiguration {
                building_productivity: policy,
                trade_limits: raw.economy.trade_limits,
                national_stock_capacity_per_settlement: raw
                    .economy
                    .national_stock_capacity_per_settlement,
                caravan_speed: raw.economy.caravan_speed,
            },
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn repository_configuration_is_valid() {
        let config = Configuration::from_toml(include_str!("../../configuration.toml")).unwrap();
        let policy = config.economy.building_productivity;
        assert!(policy.full_productivity_cost() < policy.zero_productivity_cost());
        let limits = config.economy.trade_limits.unwrap();
        assert_eq!((limits.caravan_slots, limits.offer_slots), (2, 4));
        assert_eq!((limits.caravan_cargo, limits.open_offer_units), (400, 800));
        assert_eq!(
            config.economy.national_stock_capacity_per_settlement,
            Some(500)
        );
        assert_eq!(config.economy.caravan_speed, Some(10));
    }

    #[test]
    fn caravan_speed_is_optional_and_positive() {
        let source = include_str!("../../configuration.toml");
        let without = Configuration::from_toml(&source.replace("caravan_speed = 10", "")).unwrap();
        assert_eq!(without.economy.caravan_speed, None);
        assert!(matches!(
            Configuration::from_toml(&source.replace("caravan_speed = 10", "caravan_speed = 0")),
            Err(ConfigurationError::ZeroCaravanSpeed)
        ));
    }

    #[test]
    fn trade_and_stock_capacities_can_use_the_full_inventory_quantity_range() {
        let source = include_str!("../../configuration.toml");
        let source = source
            .replace("caravan_cargo = 400", "caravan_cargo = 4294967295")
            .replace("open_offer_units = 800", "open_offer_units = 4294967295")
            .replace(
                "national_stock_capacity_per_settlement = 500",
                "national_stock_capacity_per_settlement = 4294967295",
            );
        let config = Configuration::from_toml(&source).unwrap();
        let limits = config.economy.trade_limits.unwrap();
        assert_eq!(limits.caravan_cargo, u32::MAX);
        assert_eq!(limits.open_offer_units, u32::MAX);
        assert_eq!(
            config.economy.national_stock_capacity_per_settlement,
            Some(u32::MAX)
        );
    }

    #[test]
    fn thresholds_come_from_toml_without_hidden_defaults() {
        let config = Configuration::from_toml(
            "[economy.building_productivity]\nfull_productivity_cost = 17\nzero_productivity_cost = 81",
        ).unwrap();
        assert_eq!(
            config
                .economy
                .building_productivity
                .full_productivity_cost(),
            17
        );
        assert_eq!(
            config
                .economy
                .building_productivity
                .zero_productivity_cost(),
            81
        );
        for source in [
            "",
            "[economy.building_productivity]\nfull_productivity_cost = 17",
            "[economy.building_productivity]\nfull_productivity_cost = -1\nzero_productivity_cost = 81",
            "[economy.building_productivity]\nfull_productivity_cost = 17\nzero_productivity_cost = 81\nunknown = 1",
        ] {
            assert!(Configuration::from_toml(source).is_err());
        }
    }

    #[test]
    fn equal_or_inverted_thresholds_are_rejected() {
        for full in [20, 30] {
            let source = format!(
                "[economy.building_productivity]\nfull_productivity_cost = {full}\nzero_productivity_cost = 20"
            );
            assert!(matches!(
                Configuration::from_toml(&source),
                Err(ConfigurationError::InvalidTravelCosts(_))
            ));
        }
    }

    #[test]
    fn missing_configuration_file_is_reported() {
        let path =
            Path::new(env!("CARGO_MANIFEST_DIR")).join("missing-configuration-for-test.toml");
        assert!(matches!(
            Configuration::load(path),
            Err(ConfigurationError::Read(_))
        ));
    }
}
