use super::BuildingCatalog;
use crate::domain::buildings::definition::{
    BuildingDefinition, ProductionRecipe, valid_identifier,
};
use crate::domain::economy::{ResourceCatalog, ResourceType, cost::ProjectCost};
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
    recipes: Vec<RawRecipe>,
    #[serde(default)]
    requires_coast: bool,
    #[serde(default)]
    site_requirements: Vec<RawCondition>,
    biome_efficiencies: Option<BTreeMap<Biome, u8>>,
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
        Ok(catalog)
    }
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
        let cost = ProjectCost {
            needed_resources: materials(self.cost, resources, &self.id)?
                .into_iter()
                .collect(),
            turn_cost: self.build_turns,
        };
        let site =
            SiteRequirements::from_conditions(self.site_requirements, resources, site_fact_types)
                .map_err(|error| invalid(&error.to_string()))?;
        let recipes = self
            .recipes
            .into_iter()
            .map(|recipe| {
                Ok(ProductionRecipe {
                    id: recipe.id,
                    inputs: materials(recipe.inputs, resources, &self.id)?
                        .into_iter()
                        .collect(),
                    outputs: materials(recipe.outputs, resources, &self.id)?
                        .into_iter()
                        .collect(),
                })
            })
            .collect::<Result<Vec<_>, BuildingCatalogError>>()?;
        let report = |error| invalid(&format!("{error:?}"));
        let mut definition = BuildingDefinition::new(
            self.id.clone(),
            self.name,
            self.tier,
            self.max_workers,
            vec![],
            cost,
        )
        .map_err(report)?
        .with_site_requirements(site)
        .with_recipes(recipes)
        .map_err(report)?;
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
        if amount == 0 || result.insert(resource, amount).is_some() {
            return Err(BuildingCatalogError::Invalid(format!(
                "{building}: zero quantity or repeated material {id:?}"
            )));
        }
    }
    Ok(result)
}
