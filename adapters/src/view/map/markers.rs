//! Settlements, buildings, armies, caravans and battles over the map, drawn in
//! screen space so that they keep a readable size at every zoom.
use super::province_layer::{Rgba, nation_colour};
use super::static_map::StaticMap;
use crate::session::snapshot::WorldSnapshot;
use macroquad::prelude::*;
use simulation_core::ids::NationId;
use std::collections::BTreeMap;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct MarkerLayers {
    pub settlements: bool,
    pub buildings: bool,
    pub armies: bool,
    pub caravans: bool,
    pub battles: bool,
}

impl Default for MarkerLayers {
    fn default() -> Self {
        Self {
            settlements: true,
            buildings: true,
            armies: true,
            caravans: true,
            battles: true,
        }
    }
}

fn solid(nation: Option<NationId>) -> Color {
    nation.map_or(GRAY, |nation| opaque(nation_colour(nation)))
}

/// Buildings are drawn once a tile is at least this many pixels wide, and
/// named from `BUILDING_NAMES_FROM`.
pub const BUILDINGS_FROM: f32 = 3.0;
const BUILDING_NAMES_FROM: f32 = 18.0;

/// Fill of a building by its tier.
pub fn tier_colour(tier: u8) -> Color {
    match tier {
        0 | 1 => Color::from_rgba(176, 124, 72, 255),
        2 => Color::from_rgba(90, 140, 200, 255),
        3 => Color::from_rgba(160, 90, 200, 255),
        _ => Color::from_rgba(235, 190, 40, 255),
    }
}

fn on_screen(position: Vec2) -> bool {
    position.x > -20.0
        && position.y > -20.0
        && position.x < screen_width() + 20.0
        && position.y < screen_height() + 20.0
}

fn arrow(from: Vec2, to: Vec2, colour: Color) {
    let direction = (to - from).normalize_or_zero();
    if direction == Vec2::ZERO {
        return;
    }
    draw_line(from.x, from.y, to.x, to.y, 2.5, BLACK);
    draw_line(from.x, from.y, to.x, to.y, 1.5, colour);
    let side = vec2(-direction.y, direction.x);
    let base = to - direction * 9.0;
    draw_triangle(to, base + side * 5.0, base - side * 5.0, colour);
}

fn opaque([r, g, b, _]: Rgba) -> Color {
    Color::from_rgba(r, g, b, 255)
}

/// `province_colours`: the colours of the current map mode, which the
/// settlements take (grey for a province the mode leaves clear); None: each
/// settlement in its nation's colour.
pub fn draw(
    snapshot: &WorldSnapshot,
    map: &StaticMap,
    layers: MarkerLayers,
    province_colours: Option<&BTreeMap<usize, Rgba>>,
    camera: &Camera2D,
) {
    let screen = |x: f32, y: f32| camera.world_to_screen(vec2(x, y));
    let centre = |province: usize| {
        map.centroids
            .get(&province)
            .map(|point| screen(point.0 as f32 + 0.5, point.1 as f32 + 0.5))
    };
    let nation_of_settlement = |id| {
        snapshot
            .settlements
            .get(&id)
            .and_then(|settlement| settlement.nation)
    };

    let tile = screen(1.0, 0.0).x - screen(0.0, 0.0).x;
    if layers.buildings && tile >= BUILDINGS_FROM {
        let size = (tile * 0.8).max(5.0);
        for settlement in snapshot.settlements.values() {
            let owner = solid(settlement.nation);
            let tiles = settlement
                .buildings
                .iter()
                .map(|building| {
                    (
                        building.position,
                        building.tier,
                        Some(building.active),
                        &building.name,
                    )
                })
                .chain(settlement.constructions.iter().map(|construction| {
                    (
                        construction.position,
                        construction.tier,
                        None,
                        &construction.name,
                    )
                }));
            for (position, tier, active, name) in tiles {
                let at = screen(position.x as f32 + 0.5, position.y as f32 + 0.5);
                if !on_screen(at) {
                    continue;
                }
                let corner = at - vec2(size, size) / 2.0;
                match active {
                    Some(active) => {
                        let fill = if active { tier_colour(tier) } else { GRAY };
                        draw_rectangle(corner.x, corner.y, size, size, fill);
                        draw_rectangle_lines(corner.x, corner.y, size, size, 2.0, owner);
                    }
                    // Under construction: an outline in the tier's colour.
                    None => {
                        draw_rectangle(
                            corner.x,
                            corner.y,
                            size,
                            size,
                            Color::new(0.0, 0.0, 0.0, 0.35),
                        );
                        draw_rectangle_lines(
                            corner.x,
                            corner.y,
                            size,
                            size,
                            2.0,
                            tier_colour(tier),
                        );
                    }
                }
                if tile >= BUILDING_NAMES_FROM {
                    let label = if active.is_some() {
                        name.clone()
                    } else {
                        format!("{name} (building)")
                    };
                    draw_text(&label, corner.x, corner.y + size + 12.0, 14.0, BLACK);
                }
            }
        }
    }

    if layers.settlements {
        // A nation of one settlement has nothing to single out.
        let capitals: Vec<_> = snapshot
            .nations
            .values()
            .filter(|nation| nation.settlements.len() > 1)
            .map(|nation| nation.capital)
            .collect();
        for settlement in snapshot.settlements.values() {
            let at = screen(
                settlement.capital.x as f32 + 0.5,
                settlement.capital.y as f32 + 0.5,
            );
            if !on_screen(at) {
                continue;
            }
            if settlement.under_attack {
                draw_circle_lines(at.x, at.y, 10.0, 2.5, RED);
            }
            let fill = match province_colours {
                Some(colours) => colours
                    .get(&settlement.province)
                    .map_or(GRAY, |&c| opaque(c)),
                None => solid(settlement.nation),
            };
            draw_circle(at.x, at.y, 5.5, fill);
            draw_circle_lines(at.x, at.y, 5.5, 1.5, BLACK);
            if capitals.contains(&settlement.id) {
                draw_circle_lines(at.x, at.y, 7.5, 1.5, GOLD);
            }
        }
    }

    // After the settlements: a caravan often stands on a settlement's centre
    // (it sets out from and trades at one), where it would be hidden.
    if layers.caravans {
        let capital_of = |id| {
            snapshot.settlements.get(&id).map(|settlement| {
                screen(
                    settlement.capital.x as f32 + 0.5,
                    settlement.capital.y as f32 + 0.5,
                )
            })
        };
        for caravan in &snapshot.caravans {
            let tile_at = screen(
                caravan.position.0 as f32 + 0.5,
                caravan.position.1 as f32 + 0.5,
            );
            // Beside the settlement circle rather than under it.
            let at = tile_at + vec2(8.0, 8.0);
            let colour = solid(nation_of_settlement(caravan.sender));
            // A thin line to where it is heading: the buyer, or home.
            let heading = if caravan.returning {
                caravan.sender
            } else {
                caravan.receiver
            };
            if let Some(target) = capital_of(heading)
                && target.distance(tile_at) > 1.0
            {
                draw_line(at.x, at.y, target.x, target.y, 1.0, colour);
            }
            if !on_screen(at) {
                continue;
            }
            let size = 5.5;
            let points = [
                at + vec2(0.0, -size),
                at + vec2(size, 0.0),
                at + vec2(0.0, size),
                at + vec2(-size, 0.0),
            ];
            draw_triangle(points[0], points[1], points[2], colour);
            draw_triangle(points[0], points[2], points[3], colour);
            let outline = if caravan.returning { WHITE } else { BLACK };
            for index in 0..4 {
                let (a, b) = (points[index], points[(index + 1) % 4]);
                draw_line(a.x, a.y, b.x, b.y, 1.5, outline);
            }
        }
    }

    if layers.armies {
        let mut by_province: BTreeMap<usize, Vec<_>> = BTreeMap::new();
        for army in &snapshot.armies {
            by_province.entry(army.province).or_default().push(army);
        }
        for (province, armies) in by_province {
            let Some(at) = centre(province) else { continue };
            for (index, army) in armies.into_iter().enumerate() {
                let box_at = at + vec2(8.0, -16.0 + 15.0 * index as f32);
                if let Some(target) = army.destination.and_then(centre) {
                    arrow(box_at + vec2(0.0, 6.0), target, solid(Some(army.nation)));
                }
                if !on_screen(box_at) {
                    continue;
                }
                let label = army.soldiers.to_string();
                let width = measure_text(&label, None, 14, 1.0).width + 8.0;
                draw_rectangle(box_at.x, box_at.y, width, 13.0, solid(Some(army.nation)));
                draw_rectangle_lines(box_at.x, box_at.y, width, 13.0, 1.5, BLACK);
                draw_text(&label, box_at.x + 4.0, box_at.y + 10.5, 14.0, BLACK);
            }
        }
    }

    if layers.battles {
        for &province in &snapshot.battles {
            let Some(at) = centre(province) else { continue };
            for (dx, dy) in [(1.0, 1.0), (1.0, -1.0)] {
                let offset = vec2(dx, dy) * 8.0;
                draw_line(
                    at.x - offset.x,
                    at.y - offset.y,
                    at.x + offset.x,
                    at.y + offset.y,
                    3.5,
                    BLACK,
                );
                draw_line(
                    at.x - offset.x,
                    at.y - offset.y,
                    at.x + offset.x,
                    at.y + offset.y,
                    2.0,
                    RED,
                );
            }
        }
    }
}
