//! Versioned, ordered parameter domains for the policy runner.

use super::{NationObservation, SettlementObservation};
use crate::ids::{BuildingTypeId, NationId, SettlementId};
use crate::world::World;
use serde::{Deserialize, Deserializer, Serialize, de};
use std::collections::BTreeMap;

const VERSION: u32 = 1;

fn default_command_limit() -> u32 {
    4
}

fn supported_version<'de, D: Deserializer<'de>>(input: D) -> Result<u32, D::Error> {
    let version = u32::deserialize(input)?;
    if version != VERSION {
        return Err(de::Error::custom(format!(
            "unsupported decision contract version {version}"
        )));
    }
    Ok(version)
}

#[derive(Debug, Clone, Copy, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct DecisionContractConfig {
    #[serde(deserialize_with = "supported_version")]
    version: u32,
    #[serde(default = "default_command_limit")]
    pub command_limit: u32,
}

#[derive(Debug, Serialize)]
pub struct DecisionCandidates {
    version: u32,
    command_limit: u32,
    settlements: BTreeMap<SettlementId, SettlementCandidates>,
    nations: BTreeMap<NationId, NationCandidates>,
}

#[derive(Default, Debug, Serialize)]
struct SettlementCandidates {
    construct: Vec<ConstructionOptions>,
    construction_limits: BTreeMap<String, u32>,
}

#[derive(Debug, Serialize)]
struct ConstructionOptions {
    building_type: BuildingTypeId,
    sites: Vec<usize>,
    limit_group: Option<String>,
}

#[derive(Debug, Serialize)]
struct NationCandidates {
    subsidize: Option<SubsidyOptions>,
}

#[derive(Debug, Serialize)]
struct SubsidyOptions {
    settlement_ids: Vec<SettlementId>,
    gold_max: u32,
}

impl DecisionCandidates {
    pub(super) fn observe(
        config: DecisionContractConfig,
        world: &World,
        settlements: &BTreeMap<SettlementId, SettlementObservation>,
        nations: &BTreeMap<NationId, NationObservation>,
    ) -> Self {
        Self {
            version: config.version,
            command_limit: config.command_limit,
            settlements: settlements
                .iter()
                .map(|(&id, observation)| (id, SettlementCandidates::observe(world, observation)))
                .collect(),
            nations: nations
                .iter()
                .map(|(&id, observation)| (id, NationCandidates::observe(observation)))
                .collect(),
        }
    }
}

impl SettlementCandidates {
    fn observe(world: &World, observation: &SettlementObservation) -> Self {
        let mut candidates = Self::default();
        let settlement = world
            .settlement(observation.settlement_id)
            .expect("observed settlement is registered");
        if observation.next_project_id.is_none() {
            return candidates;
        }
        for building in &observation.building_types {
            let definition = world
                .building_catalog()
                .get_blueprint(building.building_type.as_str())
                .expect("observed building type is registered");
            let Ok(capacity) =
                settlement.construction_capacity(&definition, definition.construction_cost())
            else {
                continue;
            };
            let sites: Vec<_> = observation
                .territory
                .iter()
                .enumerate()
                .filter(|(_, tile)| {
                    tile.buildable
                        && world
                            .map()
                            .evaluate_building_site(
                                tile.position,
                                Some(observation.province_id),
                                definition.site_requirements(),
                            )
                            .is_ok()
                })
                .map(|(index, _)| index)
                .collect();
            if sites.is_empty() {
                continue;
            }
            let limit_group = definition.passive_rules().limit.as_ref().map(|limit| {
                let capacity = capacity.expect("a limited blueprint has a free place count");
                candidates
                    .construction_limits
                    .insert(limit.group.clone(), capacity);
                limit.group.clone()
            });
            candidates.construct.push(ConstructionOptions {
                building_type: building.building_type.clone(),
                sites,
                limit_group,
            });
        }
        candidates
    }
}

impl NationCandidates {
    fn observe(observation: &NationObservation) -> Self {
        let subsidize =
            (observation.treasury > 0 && !observation.settlements.is_empty()).then(|| {
                SubsidyOptions {
                    settlement_ids: observation
                        .settlements
                        .iter()
                        .map(|settlement| settlement.settlement_id)
                        .collect(),
                    gold_max: u32::try_from(observation.treasury).unwrap_or(u32::MAX),
                }
            });
        Self { subsidize }
    }
}
