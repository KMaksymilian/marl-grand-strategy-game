use super::{NeedRegistry, NeedTier};
use crate::domain::economy::ResourceCatalog;
use serde::Deserialize;
use std::collections::{BTreeMap, HashMap};
use std::fmt;
use std::path::Path;

#[derive(Debug)]
pub enum NeedsConfigError {
    Read(std::io::Error),
    Parse(toml::de::Error),
    Invalid(String),
}

impl fmt::Display for NeedsConfigError {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Read(error) => write!(formatter, "cannot read settlement needs: {error}"),
            Self::Parse(error) => write!(formatter, "invalid settlement needs TOML: {error}"),
            Self::Invalid(message) => formatter.write_str(message),
        }
    }
}

impl std::error::Error for NeedsConfigError {
    fn source(&self) -> Option<&(dyn std::error::Error + 'static)> {
        match self {
            Self::Read(error) => Some(error),
            Self::Parse(error) => Some(error),
            Self::Invalid(_) => None,
        }
    }
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct RawNeeds {
    tiers: Vec<RawTier>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct RawTier {
    min_population: u32,
    inventory_units_per_resident_per_turn: BTreeMap<String, u32>,
}

impl NeedRegistry {
    pub fn load(
        path: impl AsRef<Path>,
        resources: &ResourceCatalog,
    ) -> Result<Self, NeedsConfigError> {
        let text = std::fs::read_to_string(path).map_err(NeedsConfigError::Read)?;
        Self::from_toml(&text, resources)
    }

    pub fn from_toml(text: &str, resources: &ResourceCatalog) -> Result<Self, NeedsConfigError> {
        let mut raw: RawNeeds = toml::from_str(text).map_err(NeedsConfigError::Parse)?;
        raw.tiers.sort_unstable_by_key(|tier| tier.min_population);
        if raw
            .tiers
            .windows(2)
            .any(|tiers| tiers[0].min_population == tiers[1].min_population)
        {
            return Err(invalid("settlement needs tier thresholds must be unique"));
        }

        let mut tiers = Vec::with_capacity(raw.tiers.len());
        let mut cumulative_materials = HashMap::new();
        for tier in raw.tiers {
            let mut needs_per_capita = HashMap::new();
            for (id, amount) in tier.inventory_units_per_resident_per_turn {
                let resource = resources
                    .resolve(&id)
                    .ok_or_else(|| invalid(format!("unknown need material {id:?}")))?;
                if amount == 0 || needs_per_capita.insert(resource.clone(), amount).is_some() {
                    return Err(invalid(format!(
                        "material need {id:?} must be unique and positive"
                    )));
                }
                let total = cumulative_materials.entry(resource).or_insert(0_u32);
                *total = total.checked_add(amount).ok_or_else(|| {
                    invalid(format!(
                        "per-person demand for material {id:?} exceeds u32 capacity"
                    ))
                })?;
            }
            tiers.push(NeedTier {
                min_population: tier.min_population,
                needs_per_capita,
            });
        }

        Ok(Self::new(tiers))
    }
}

fn invalid(message: impl Into<String>) -> NeedsConfigError {
    NeedsConfigError::Invalid(message.into())
}
