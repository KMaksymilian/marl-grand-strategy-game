//! Colours of the provinces in the political, diplomacy and economy modes,
//! painted as one transparent layer over the terrain.
use super::map_mode::{EconomyMetric, MapMode};
use super::static_map::StaticMap;
use crate::session::snapshot::{SettlementView, WorldSnapshot};
use simulation_core::ids::NationId;
use simulation_core::nation::diplomacy::Relation;
use std::collections::BTreeMap;

pub type Rgba = [u8; 4];

const OPACITY: u8 = 165;
pub const SELECTED_NATION: Rgba = [255, 215, 0, OPACITY];
pub const WAR: Rgba = [210, 30, 30, OPACITY];
pub const ALLIANCE: Rgba = [40, 170, 60, OPACITY];
pub const TRADE_AGREEMENT: Rgba = [40, 140, 210, OPACITY];
pub const EMBARGO: Rgba = [140, 50, 170, OPACITY];
pub const TRUCE: Rgba = [240, 240, 240, OPACITY];
pub const NEUTRAL: Rgba = [110, 110, 110, 110];

/// A distinct, stable colour for every nation (hues a golden angle apart).
pub fn nation_colour(nation: NationId) -> Rgba {
    let hue = (f64::from(nation.0) * 137.507_764) % 360.0;
    let saturation = if nation.0.is_multiple_of(2) {
        0.65
    } else {
        0.85
    };
    let value = if nation.0.is_multiple_of(3) {
        0.95
    } else {
        0.8
    };
    let [r, g, b] = hsv(hue, saturation, value);
    [r, g, b, OPACITY]
}

fn hsv(hue: f64, saturation: f64, value: f64) -> [u8; 3] {
    let chroma = value * saturation;
    let x = chroma * (1.0 - ((hue / 60.0) % 2.0 - 1.0).abs());
    let (r, g, b) = match (hue / 60.0) as u32 {
        0 => (chroma, x, 0.0),
        1 => (x, chroma, 0.0),
        2 => (0.0, chroma, x),
        3 => (0.0, x, chroma),
        4 => (x, 0.0, chroma),
        _ => (chroma, 0.0, x),
    };
    let m = value - chroma;
    [r, g, b].map(|channel| ((channel + m) * 255.0).round() as u8)
}

pub fn relation_colour(relation: Relation) -> Rgba {
    match relation {
        Relation::Neutral => NEUTRAL,
        Relation::Embargo { .. } => EMBARGO,
        Relation::TradeAgreement => TRADE_AGREEMENT,
        Relation::Alliance => ALLIANCE,
        Relation::War { .. } => WAR,
        Relation::Truce { .. } => TRUCE,
    }
}

/// From red (0) through yellow to green (1).
pub fn heat_colour(share: f64) -> Rgba {
    let share = share.clamp(0.0, 1.0);
    let [r, g, b] = hsv(share * 120.0, 0.85, 0.9);
    [r, g, b, OPACITY]
}

pub fn metric_value(settlement: &SettlementView, metric: EconomyMetric) -> Option<f64> {
    match metric {
        EconomyMetric::Happiness => settlement.happiness,
        EconomyMetric::Satisfaction => settlement.satisfaction.map(f64::from),
        EconomyMetric::Population => Some(f64::from(settlement.population)),
        EconomyMetric::Gold => Some(settlement.gold as f64),
    }
}

/// The colour of every coloured province; provinces left out stay clear.
pub fn province_colours(
    snapshot: &WorldSnapshot,
    mode: MapMode,
    selected_nation: Option<NationId>,
    metric: EconomyMetric,
) -> BTreeMap<usize, Rgba> {
    let owned = snapshot
        .settlements
        .values()
        .filter_map(|settlement| Some((settlement.province, settlement.nation?, settlement)));
    match mode {
        MapMode::Political => owned
            .map(|(province, nation, _)| (province, nation_colour(nation)))
            .collect(),
        MapMode::Diplomacy => {
            let Some(selected) = selected_nation else {
                return BTreeMap::new();
            };
            owned
                .map(|(province, nation, _)| {
                    let colour = if nation == selected {
                        SELECTED_NATION
                    } else {
                        relation_colour(snapshot.relation(selected, nation))
                    };
                    (province, colour)
                })
                .collect()
        }
        MapMode::Economy => {
            let values: Vec<_> = snapshot
                .settlements
                .values()
                .filter_map(|settlement| {
                    Some((settlement.province, metric_value(settlement, metric)?))
                })
                .collect();
            let (low, high) = metric.fixed_scale().unwrap_or_else(|| {
                values
                    .iter()
                    .fold((f64::MAX, f64::MIN), |(low, high), &(_, value)| {
                        (low.min(value), high.max(value))
                    })
            });
            values
                .into_iter()
                .map(|(province, value)| {
                    let share = if high > low {
                        ((value - low) / (high - low)).clamp(0.0, 1.0)
                    } else {
                        1.0
                    };
                    (province, heat_colour(share))
                })
                .collect()
        }
        MapMode::Terrain | MapMode::Elevation | MapMode::Biomes => BTreeMap::new(),
    }
}

/// The layer's pixels, row by row: each tile takes the colour of its province;
/// the selected province is lightened so it stands out.
pub fn paint(
    map: &StaticMap,
    colours: &BTreeMap<usize, Rgba>,
    selected_province: Option<usize>,
) -> Vec<Rgba> {
    let largest = map.territory.iter().copied().max().unwrap_or(0);
    let mut by_province = vec![[0; 4]; largest + 1];
    for (&province, &colour) in colours {
        if province <= largest {
            by_province[province] = colour;
        }
    }
    if let Some(province) = selected_province.filter(|&province| province <= largest) {
        let [r, g, b, a] = by_province[province];
        let lighten = |channel: u8| channel / 2 + 128;
        by_province[province] = if a == 0 {
            [255, 255, 255, 90]
        } else {
            [lighten(r), lighten(g), lighten(b), a.max(190)]
        };
    }
    map.territory
        .iter()
        .map(|&province| by_province[province])
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::session::snapshot::NationView;
    use simulation_core::ids::SettlementId;
    use simulation_core::world::Position;
    use std::collections::HashMap;

    fn settlement(id: u32, province: usize, nation: u32, population: u32) -> SettlementView {
        SettlementView {
            id: SettlementId(id),
            province,
            nation: Some(NationId(nation)),
            capital: Position { x: 0, y: 0 },
            population,
            gold: 0,
            happiness: None,
            satisfaction: None,
            missing_needs: Vec::new(),
            stored: 0,
            capacity: 0,
            stock: Vec::new(),
            buildings: Vec::new(),
            constructions: Vec::new(),
            projects: 0,
            under_attack: false,
            garrison: 0,
        }
    }

    /// Nation 0 holds provinces 1 and 2, nation 1 province 3 and nation 2
    /// province 4; nations 0 and 1 are at war.
    fn snapshot() -> WorldSnapshot {
        let settlements: BTreeMap<_, _> = [
            settlement(1, 1, 0, 100),
            settlement(2, 2, 0, 300),
            settlement(3, 3, 1, 200),
            settlement(4, 4, 2, 500),
        ]
        .into_iter()
        .map(|settlement| (settlement.id, settlement))
        .collect();
        let nations = (0..3)
            .map(|id| {
                (
                    NationId(id),
                    NationView {
                        id: NationId(id),
                        capital: SettlementId(id + 1),
                        treasury: 0,
                        tax_rate: 0.1,
                        war_weariness: 0,
                        settlements: Vec::new(),
                        population: 0,
                        stock: 0,
                        active_decrees: Vec::new(),
                    },
                )
            })
            .collect();
        WorldSnapshot {
            turn: 0,
            nations,
            province_settlements: settlements
                .values()
                .map(|settlement| (settlement.province, settlement.id))
                .collect(),
            settlements,
            relations: BTreeMap::from([(
                (NationId(0), NationId(1)),
                Relation::War {
                    aggressor: NationId(0),
                },
            )]),
            armies: Vec::new(),
            caravans: Vec::new(),
            battles: Vec::new(),
            events: Vec::new(),
        }
    }

    #[test]
    fn the_political_map_colours_every_settled_province_by_its_nation() {
        let colours = province_colours(&snapshot(), MapMode::Political, None, EconomyMetric::Gold);
        assert_eq!(colours.len(), 4);
        assert_eq!(colours[&1], colours[&2]);
        assert_ne!(colours[&1], colours[&3]);
        let distinct: std::collections::BTreeSet<_> =
            (0..50).map(|id| nation_colour(NationId(id))).collect();
        assert_eq!(distinct.len(), 50);
    }

    #[test]
    fn the_diplomacy_map_shows_relations_of_the_selected_nation() {
        let snapshot = snapshot();
        let colours = province_colours(
            &snapshot,
            MapMode::Diplomacy,
            Some(NationId(1)),
            EconomyMetric::Gold,
        );
        assert_eq!(colours[&3], SELECTED_NATION);
        assert_eq!(colours[&1], WAR);
        assert_eq!(colours[&2], WAR);
        assert_eq!(colours[&4], NEUTRAL);
        assert_eq!(
            snapshot.relation(NationId(1), NationId(0)),
            snapshot.relation(NationId(0), NationId(1))
        );
        assert!(
            province_colours(&snapshot, MapMode::Diplomacy, None, EconomyMetric::Gold).is_empty()
        );
    }

    #[test]
    fn the_economy_map_scales_from_the_lowest_to_the_highest_settlement() {
        let colours = province_colours(
            &snapshot(),
            MapMode::Economy,
            None,
            EconomyMetric::Population,
        );
        assert_eq!(colours[&1], heat_colour(0.0));
        assert_eq!(colours[&2], heat_colour(0.5));
        assert_eq!(colours[&4], heat_colour(1.0));
        // Bounded statistics keep a fixed scale: needs met from 0 to 100%.
        let mut bounded = snapshot();
        for (settlement, share) in bounded.settlements.values_mut().zip([0.0, 0.25, 0.5, 1.0]) {
            settlement.satisfaction = Some(share);
        }
        let colours = province_colours(
            &bounded,
            MapMode::Economy,
            None,
            EconomyMetric::Satisfaction,
        );
        assert_eq!(colours[&1], heat_colour(0.0));
        assert_eq!(colours[&2], heat_colour(0.25));
        assert_eq!(colours[&4], heat_colour(1.0));
        // Settlements without a value (no happiness rules) are left clear.
        assert!(
            province_colours(
                &snapshot(),
                MapMode::Economy,
                None,
                EconomyMetric::Happiness
            )
            .is_empty()
        );
        assert!(
            province_colours(&snapshot(), MapMode::Terrain, None, EconomyMetric::Gold).is_empty()
        );
    }

    #[test]
    fn painting_colours_each_tile_by_its_province_and_lightens_the_selection() {
        let map = StaticMap {
            width: 3,
            height: 1,
            territory: vec![1, 2, 7],
            biomes: Vec::new(),
            centroids: BTreeMap::new(),
            deposits: HashMap::new(),
        };
        let colours = BTreeMap::from([(1, WAR), (2, ALLIANCE)]);
        let pixels = paint(&map, &colours, None);
        assert_eq!(pixels, vec![WAR, ALLIANCE, [0; 4]]);
        let pixels = paint(&map, &colours, Some(2));
        assert_eq!(pixels[0], WAR);
        assert!(pixels[1][0] > ALLIANCE[0] && pixels[1][3] >= 190);
        assert_eq!(paint(&map, &colours, Some(7))[2], [255, 255, 255, 90]);
    }
}
