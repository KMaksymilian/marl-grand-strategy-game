//! Validated founding profile shared by newly created settlements.
use super::NeedRegistry;
use crate::economy::{ResourceCatalog, ResourceType};
use serde::Deserialize;
use std::collections::BTreeMap;
use std::path::Path;
use std::sync::Arc;

#[derive(Debug)]
pub struct SettlementStart {
    pub(crate) population: u32,
    pub(crate) gold: u32,
    pub(crate) capacity: u32,
    pub(crate) stock: BTreeMap<ResourceType, u32>,
    pub(crate) needs: Arc<NeedRegistry>,
}

#[derive(Debug)]
pub enum SettlementStartError {
    Read(std::io::Error),
    Parse(toml::de::Error),
    Invalid(String),
}

impl std::fmt::Display for SettlementStartError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::Read(error) => write!(f, "cannot read settlement start: {error}"),
            Self::Parse(error) => write!(f, "invalid settlement start TOML: {error}"),
            Self::Invalid(error) => f.write_str(error),
        }
    }
}

impl std::error::Error for SettlementStartError {}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct RawStart {
    population: u32,
    #[serde(default)]
    pub(crate) gold: u32,
    #[serde(alias = "warehouse_capacity_display_units")]
    warehouse_capacity: u32,
    #[serde(alias = "materials_display_units")]
    materials: BTreeMap<String, u32>,
}

impl SettlementStart {
    pub fn load(
        path: impl AsRef<Path>,
        resources: &ResourceCatalog,
        needs: Arc<NeedRegistry>,
    ) -> Result<Self, SettlementStartError> {
        let source = std::fs::read_to_string(path).map_err(SettlementStartError::Read)?;
        Self::from_toml(&source, resources, needs)
    }

    pub fn from_toml(
        source: &str,
        resources: &ResourceCatalog,
        needs: Arc<NeedRegistry>,
    ) -> Result<Self, SettlementStartError> {
        let raw = toml::from_str(source).map_err(SettlementStartError::Parse)?;
        Self::from_config(raw, resources, needs)
    }

    pub(crate) fn from_config(
        raw: RawStart,
        resources: &ResourceCatalog,
        needs: Arc<NeedRegistry>,
    ) -> Result<Self, SettlementStartError> {
        let invalid = |message: &str| SettlementStartError::Invalid(message.to_owned());
        let capacity = raw.warehouse_capacity;
        if capacity == 0 {
            return Err(invalid("invalid starting warehouse capacity"));
        }
        if raw.population == 0 {
            return Err(invalid("starting population must be positive"));
        }

        let mut stock = BTreeMap::new();
        for (name, amount) in raw.materials {
            let resource = resources
                .resolve(&name)
                .ok_or_else(|| invalid(&format!("unknown starting material {name:?}")))?;
            if amount == 0 {
                return Err(invalid(&format!("invalid starting quantity for {name:?}")));
            }
            if stock.insert(resource, amount).is_some() {
                return Err(invalid(&format!("duplicate starting material {name:?}")));
            }
        }
        if stock.values().map(|&units| u64::from(units)).sum::<u64>() > u64::from(capacity) {
            return Err(invalid("starting stock exceeds warehouse capacity"));
        }
        Ok(Self {
            population: raw.population,
            gold: raw.gold,
            capacity,
            stock,
            needs,
        })
    }
}
