use super::BuildingCatalog;
use crate::domain::buildings::definition::{
    BuildingBehavior, BuildingDefinition, ProductionRecipe, valid_identifier,
};
use crate::domain::buildings::effects::StatType;
use crate::domain::buildings::passive::{BuildingUpgradeRule, PassiveBuildingRules};
use crate::domain::economy::{
    ResourceCatalog, ResourceType, cost::ProjectCost, material_units_from_display,
};
use crate::domain::spatial::site::{RawCondition, SiteFactKind, SiteRequirements};
use crate::domain::world::terrain::biome::Biome;
use serde::Deserialize;
use std::collections::{BTreeMap, HashMap};
use std::fmt;
use std::path::Path;

#[derive(Debug)]
pub enum BuildingCatalogError {
    Read(std::io::Error),
    Parse(toml::de::Error),
    Invalid(String),
}

impl fmt::Display for BuildingCatalogError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Read(error) => write!(f, "cannot read building catalog: {error}"),
            Self::Parse(error) => write!(f, "invalid building catalog TOML: {error}"),
            Self::Invalid(message) => f.write_str(message),
        }
    }
}

impl std::error::Error for BuildingCatalogError {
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
struct RawCatalog {
    buildings: Vec<RawBuilding>,
}

type RawMaterials = BTreeMap<String, u32>;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct RawBuilding {
    id: String,
    name: String,
    tier: u8,
    cost: RawMaterials,
    build_turns: u32,
    max_workers: u32,
    behaviors: Vec<RawBehavior>,
    #[serde(default)]
    rules: PassiveBuildingRules,
    #[serde(default)]
    requires_coast: bool,
    #[serde(default)]
    site_requirements: Vec<RawCondition>,
    biome_efficiencies: Option<BTreeMap<Biome, u8>>,
}

#[derive(Deserialize)]
#[serde(tag = "type", rename_all = "snake_case", deny_unknown_fields)]
enum RawBehavior {
    Production {
        recipes: Vec<RawRecipe>,
    },
    StatModifier {
        stat: StatType,
        base_amount: u32,
        per_worker_amount: u32,
    },
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct RawRecipe {
    id: String,
    #[serde(default)]
    inputs: RawMaterials,
    outputs: RawMaterials,
}

impl BuildingCatalog {
    pub fn load(
        path: impl AsRef<Path>,
        resources: &ResourceCatalog,
    ) -> Result<Self, BuildingCatalogError> {
        let text = std::fs::read_to_string(path).map_err(BuildingCatalogError::Read)?;
        Self::from_toml(&text, resources)
    }

    pub fn from_toml(
        text: &str,
        resources: &ResourceCatalog,
    ) -> Result<Self, BuildingCatalogError> {
        Self::from_toml_with_site_facts(text, resources, &HashMap::new())
    }

    pub fn from_toml_with_site_facts(
        text: &str,
        resources: &ResourceCatalog,
        site_fact_types: &HashMap<String, SiteFactKind>,
    ) -> Result<Self, BuildingCatalogError> {
        let raw: RawCatalog = toml::from_str(text).map_err(BuildingCatalogError::Parse)?;
        let mut catalog = Self::default();
        for building in raw.buildings {
            building.register(&mut catalog, resources, site_fact_types)?;
        }
        validate_special_rules(&catalog)?;
        Ok(catalog)
    }
}

fn validate_special_rules(catalog: &BuildingCatalog) -> Result<(), BuildingCatalogError> {
    let mut group_limits = BTreeMap::new();
    for id in catalog.ids() {
        let definition = catalog.get_blueprint(id).expect("registered building");
        if let Some(limit) = &definition.passive_rules().limit
            && group_limits
                .insert(limit.group.clone(), limit.maximum)
                .is_some_and(|previous| previous != limit.maximum)
        {
            return Err(BuildingCatalogError::Invalid(format!(
                "{id}: inconsistent placement cap for group {:?}",
                limit.group
            )));
        }
        let mut path = std::collections::HashSet::new();
        let mut current = definition;
        while let BuildingUpgradeRule::From(previous) = &current.passive_rules().upgrade {
            if !path.insert(current.id().to_owned()) {
                return Err(BuildingCatalogError::Invalid(format!(
                    "{id}: cyclic upgrade chain"
                )));
            }
            current = catalog.get_blueprint(previous).ok_or_else(|| {
                BuildingCatalogError::Invalid(format!("{id}: unknown upgrade source {previous:?}"))
            })?;
        }
    }
    Ok(())
}

impl RawBuilding {
    fn register(
        self,
        catalog: &mut BuildingCatalog,
        resources: &ResourceCatalog,
        site_fact_types: &HashMap<String, SiteFactKind>,
    ) -> Result<(), BuildingCatalogError> {
        let invalid =
            |reason: &str| BuildingCatalogError::Invalid(format!("{}: {reason}", self.id));
        if !valid_identifier(&self.id) || self.name.trim().is_empty() {
            return Err(invalid("requires a snake_case ID and a display name"));
        }
        if self.build_turns == 0 {
            return Err(invalid("requires a positive construction time"));
        }
        if self
            .rules
            .limit
            .as_ref()
            .is_some_and(|limit| limit.maximum == 0 || limit.group.trim().is_empty())
        {
            return Err(invalid("invalid placement limit"));
        }
        let cost = ProjectCost {
            needed_resources: materials(self.cost, resources, &self.id)?
                .into_iter()
                .collect(),
            turn_cost: self.build_turns,
        };
        let site =
            SiteRequirements::from_conditions(self.site_requirements, resources, site_fact_types)
                .map_err(|error| invalid(&error.to_string()))?;
        let behaviors = self
            .behaviors
            .into_iter()
            .map(|behavior| behavior.resolve(resources, &self.id))
            .collect::<Result<Vec<_>, BuildingCatalogError>>()?;
        let report = |error| invalid(&format!("{error:?}"));
        let mut definition = BuildingDefinition::new(
            self.id.clone(),
            self.name,
            self.tier,
            self.max_workers,
            behaviors,
            cost,
        )
        .map_err(report)?
        .with_site_requirements(site)
        .with_passive_rules(self.rules);
        if self.requires_coast {
            definition = definition.requiring_coast();
        }
        if let Some(efficiencies) = self.biome_efficiencies {
            definition = definition
                .with_biome_efficiencies(efficiencies)
                .map_err(report)?;
        }
        insert(catalog, definition)
    }
}

impl RawBehavior {
    fn resolve(
        self,
        resources: &ResourceCatalog,
        building: &str,
    ) -> Result<BuildingBehavior, BuildingCatalogError> {
        match self {
            Self::Production { recipes } => Ok(BuildingBehavior::Production {
                recipes: recipes
                    .into_iter()
                    .map(|recipe| {
                        Ok(ProductionRecipe {
                            id: recipe.id,
                            inputs: materials(recipe.inputs, resources, building)?
                                .into_iter()
                                .collect(),
                            outputs: materials(recipe.outputs, resources, building)?
                                .into_iter()
                                .collect(),
                        })
                    })
                    .collect::<Result<_, BuildingCatalogError>>()?,
            }),
            Self::StatModifier {
                stat,
                base_amount,
                per_worker_amount,
            } => {
                let (base_amount, per_worker_amount) = match stat {
                    StatType::InventoryCapacity
                    | StatType::CaravanCargo
                    | StatType::OpenOfferUnits => {
                        let convert = |amount| {
                            material_units_from_display(amount).ok_or_else(|| {
                                BuildingCatalogError::Invalid(format!(
                                    "{building}: {stat:?} exceeds the material unit limit"
                                ))
                            })
                        };
                        (convert(base_amount)?, convert(per_worker_amount)?)
                    }
                    _ => (base_amount, per_worker_amount),
                };
                Ok(BuildingBehavior::StatModifier {
                    stat,
                    base_amount,
                    per_worker_amount,
                })
            }
        }
    }
}

fn insert(
    catalog: &mut BuildingCatalog,
    definition: BuildingDefinition,
) -> Result<(), BuildingCatalogError> {
    if catalog.get_blueprint(definition.id()).is_some() {
        return Err(BuildingCatalogError::Invalid(format!(
            "duplicate building ID {:?}",
            definition.id()
        )));
    }
    catalog.register(definition);
    Ok(())
}

fn materials(
    raw: RawMaterials,
    resources: &ResourceCatalog,
    building: &str,
) -> Result<BTreeMap<ResourceType, u32>, BuildingCatalogError> {
    let mut result = BTreeMap::new();
    for (id, amount) in raw {
        let resource = resources.resolve(&id).ok_or_else(|| {
            BuildingCatalogError::Invalid(format!("{building}: unknown material {id:?}"))
        })?;
        let amount = material_units_from_display(amount).ok_or_else(|| {
            BuildingCatalogError::Invalid(format!(
                "{building}: quantity for {id:?} exceeds the material unit limit"
            ))
        })?;
        if amount == 0 || result.insert(resource, amount).is_some() {
            return Err(BuildingCatalogError::Invalid(format!(
                "{building}: zero quantity or repeated material {id:?}"
            )));
        }
    }
    Ok(result)
}
