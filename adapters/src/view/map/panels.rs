//! The egui panels around the map: turn controls and map modes on top, the
//! selected province on the right, the turn's events at the bottom.
use super::map_mode::{EconomyMetric, MapMode};
use super::map_texture::{BIOMES, biome_style};
use super::markers::{self, MarkerLayers};
use super::province_layer::{self, Rgba};
use super::static_map::StaticMap;
use crate::session::snapshot::{NationView, SettlementView, WorldSnapshot};
use egui_macroquad::egui::{self, Color32, RichText};
use simulation_core::ids::NationId;
use simulation_core::nation::diplomacy::Relation;

pub struct ViewSettings {
    pub mode: MapMode,
    pub metric: EconomyMetric,
    pub layers: MarkerLayers,
    pub deposits: bool,
    /// Turns follow one another without the button.
    pub auto_play: bool,
    pub turns_per_second: f32,
    /// The details panel on the right and the event log at the bottom.
    pub show_details: bool,
    pub show_events: bool,
}

impl Default for ViewSettings {
    fn default() -> Self {
        Self {
            mode: MapMode::Political,
            metric: EconomyMetric::Happiness,
            layers: MarkerLayers::default(),
            deposits: false,
            auto_play: false,
            turns_per_second: 2.0,
            show_details: true,
            show_events: true,
        }
    }
}

pub struct TurnStatus<'a> {
    pub turn: u64,
    pub busy: bool,
    pub agents: Option<&'a str>,
    /// The nations follow the demo script.
    pub scripted_nations: bool,
    pub error: Option<&'a str>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum UiAction {
    NextTurn,
    DisconnectAgents,
    /// Select a province (and with it its settlement and nation).
    Select(usize),
    ClearSelection,
}

fn colour32(colour: macroquad::prelude::Color) -> Color32 {
    let [r, g, b, _]: [u8; 4] = colour.into();
    Color32::from_rgb(r, g, b)
}

fn colour(rgba: Rgba) -> Color32 {
    Color32::from_rgb(rgba[0], rgba[1], rgba[2])
}

fn nation_label(nation: NationId) -> RichText {
    RichText::new(format!("■ Nation {nation}")).color(colour(province_layer::nation_colour(nation)))
}

fn relation_text(relation: Relation) -> String {
    match relation {
        Relation::Neutral => "neutral".to_owned(),
        Relation::Embargo { imposed_by } => format!("embargo (by nation {imposed_by})"),
        Relation::TradeAgreement => "trade agreement".to_owned(),
        Relation::Alliance => "alliance".to_owned(),
        Relation::War { aggressor } => format!("war (declared by nation {aggressor})"),
        Relation::Truce { turns_left } => format!("truce ({turns_left} turns left)"),
    }
}

pub fn top_bar(
    ctx: &egui::Context,
    settings: &mut ViewSettings,
    status: &TurnStatus,
    actions: &mut Vec<UiAction>,
) {
    egui::TopBottomPanel::top("turn_controls").show(ctx, |ui| {
        ui.horizontal_wrapped(|ui| {
            ui.heading(format!("Turn {}", status.turn));
            let next = ui.add_enabled(!status.busy, egui::Button::new("Next turn ▶  [Space]"));
            if next.clicked() {
                actions.push(UiAction::NextTurn);
            }
            ui.checkbox(&mut settings.auto_play, "Auto");
            ui.add(
                egui::Slider::new(&mut settings.turns_per_second, 0.2..=20.0)
                    .logarithmic(true)
                    .suffix(" turns/s"),
            );
            if status.busy {
                ui.spinner();
                ui.label(if status.agents.is_some() {
                    "agents are deciding…"
                } else {
                    "simulating…"
                });
            }
            ui.separator();
            match status.agents {
                Some(agents) => ui.label(format!("Agents: {agents}")),
                None => ui.label("Agents: none (settlements take no actions)"),
            };
            if status.scripted_nations {
                ui.label("· Nations: demo script");
            }
        });
        ui.horizontal_wrapped(|ui| {
            for mode in MapMode::ALL {
                ui.selectable_value(
                    &mut settings.mode,
                    mode,
                    format!("{} {}", mode.key(), mode.label()),
                );
            }
            if settings.mode == MapMode::Economy {
                egui::ComboBox::from_id_salt("economy_metric")
                    .selected_text(settings.metric.label())
                    .show_ui(ui, |ui| {
                        for metric in EconomyMetric::ALL {
                            ui.selectable_value(&mut settings.metric, metric, metric.label());
                        }
                    });
            }
            ui.separator();
            ui.checkbox(&mut settings.layers.settlements, "Settlements");
            ui.checkbox(&mut settings.layers.buildings, "Buildings");
            ui.checkbox(&mut settings.layers.armies, "Armies");
            ui.checkbox(&mut settings.layers.caravans, "Caravans");
            ui.checkbox(&mut settings.layers.battles, "Battles");
            ui.checkbox(&mut settings.deposits, "Deposits [O]");
            ui.separator();
            ui.checkbox(&mut settings.show_details, "Details [I]");
            ui.checkbox(&mut settings.show_events, "Events [L]");
        });
        if let Some(error) = status.error {
            ui.horizontal_wrapped(|ui| {
                ui.colored_label(Color32::LIGHT_RED, error);
                if status.agents.is_some() && ui.button("Continue without agents").clicked() {
                    actions.push(UiAction::DisconnectAgents);
                }
            });
        }
    });
}

/// The key of the current map mode, top left over the map.
pub fn legend(ctx: &egui::Context, settings: &ViewSettings, deposits: &[(String, Rgba)]) {
    let entries: Vec<(Rgba, &str)> = match settings.mode {
        MapMode::Biomes => BIOMES.into_iter().map(biome_style).collect(),
        MapMode::Diplomacy => vec![
            (province_layer::SELECTED_NATION, "selected nation"),
            (province_layer::WAR, "war"),
            (province_layer::ALLIANCE, "alliance"),
            (province_layer::TRADE_AGREEMENT, "trade agreement"),
            (province_layer::EMBARGO, "embargo"),
            (province_layer::TRUCE, "truce"),
            (province_layer::NEUTRAL, "neutral"),
        ],
        MapMode::Economy => {
            let [low, middle, high] = settings.metric.scale_labels();
            vec![
                (province_layer::heat_colour(0.0), low),
                (province_layer::heat_colour(0.5), middle),
                (province_layer::heat_colour(1.0), high),
            ]
        }
        _ => Vec::new(),
    };
    if entries.is_empty() && !settings.deposits && !settings.layers.buildings {
        return;
    }
    egui::Window::new("Legend")
        // Top left of the map, just under the bar of map modes: an anchor
        // would count from the window's corner, over the bar.
        .fixed_pos(ctx.available_rect().min + egui::vec2(8.0, 8.0))
        .resizable(false)
        .collapsible(true)
        .show(ctx, |ui| {
            if settings.mode == MapMode::Diplomacy {
                ui.label("Relations of the selected province's nation");
            }
            if settings.mode == MapMode::Economy && settings.metric.needs_a_turn() {
                ui.label("Known after the first turn");
            }
            for (rgba, label) in entries {
                if settings.mode == MapMode::Biomes {
                    ui.horizontal(|ui| {
                        ui.label(RichText::new("■").color(colour(rgba)));
                        ui.label(label);
                    });
                } else {
                    ui.label(RichText::new(format!("■ {label}")).color(colour(rgba)));
                }
            }
            if settings.layers.buildings {
                egui::CollapsingHeader::new("Buildings").show(ui, |ui| {
                    ui.label(
                        "Zoom in to see them. Owner's colour outline; hollow: under construction; grey: inactive.",
                    );
                    for (tier, label) in [(1, "tier 1"), (2, "tier 2"), (3, "tier 3"), (4, "tier 4+")] {
                        ui.label(
                            RichText::new(format!("■ {label}"))
                                .color(colour32(markers::tier_colour(tier))),
                        );
                    }
                });
            }
            if settings.deposits {
                egui::CollapsingHeader::new("Deposits").show(ui, |ui| {
                    for (name, rgba) in deposits {
                        ui.label(RichText::new(format!("■ {name}")).color(colour(*rgba)));
                    }
                });
            }
        });
}

fn settlement_section(ui: &mut egui::Ui, settlement: &SettlementView) {
    ui.heading(format!("Settlement {}", settlement.id));
    egui::Grid::new("settlement_grid")
        .striped(true)
        .show(ui, |ui| {
            let mut row = |name: &str, value: String| {
                ui.label(name);
                ui.label(value);
                ui.end_row();
            };
            row("Population", settlement.population.to_string());
            row(
                "Happiness",
                settlement.happiness.map_or("—".to_owned(), |happiness| {
                    format!("{happiness:.0} / 100")
                }),
            );
            row(
                "Needs met",
                settlement
                    .satisfaction
                    // A share from 0 to 1, known after the first turn.
                    .map_or("—".to_owned(), |share| format!("{:.0}%", share * 100.0)),
            );
            if !settlement.missing_needs.is_empty() {
                row("Missing", settlement.missing_needs.join(", "));
            }
            row("Gold", settlement.gold.to_string());
            row(
                "Warehouse",
                format!("{} / {}", settlement.stored, settlement.capacity),
            );
            row("Garrison", settlement.garrison.to_string());
            row("Projects", settlement.projects.to_string());
            if settlement.under_attack {
                row("Status", "UNDER ATTACK".to_owned());
            }
        });
    egui::CollapsingHeader::new(format!("Stock ({} materials)", settlement.stock.len()))
        .id_salt("stock")
        .show(ui, |ui| {
            egui::Grid::new("stock_grid").striped(true).show(ui, |ui| {
                for (name, amount) in &settlement.stock {
                    ui.label(name);
                    ui.label(amount.to_string());
                    ui.end_row();
                }
            });
        });
    egui::CollapsingHeader::new(format!(
        "Buildings ({}, {} under construction)",
        settlement.buildings.len(),
        settlement.constructions.len()
    ))
    .id_salt("buildings")
    .default_open(true)
    .show(ui, |ui| {
        if settlement.buildings.is_empty() && settlement.constructions.is_empty() {
            ui.label("None yet");
        }
        egui::Grid::new("building_grid")
            .striped(true)
            .show(ui, |ui| {
                for building in &settlement.buildings {
                    let tier = colour32(markers::tier_colour(building.tier));
                    ui.label(RichText::new(format!("■ {}", building.name)).color(tier));
                    ui.label(format!(
                        "({}, {})",
                        building.position.x, building.position.y
                    ));
                    ui.label(if building.active {
                        format!("{} workers", building.workers)
                    } else {
                        "inactive".to_owned()
                    });
                    ui.end_row();
                }
                for construction in &settlement.constructions {
                    let tier = colour32(markers::tier_colour(construction.tier));
                    ui.label(RichText::new(format!("□ {}", construction.name)).color(tier));
                    ui.label(format!(
                        "({}, {})",
                        construction.position.x, construction.position.y
                    ));
                    ui.label(format!("building, {} turns left", construction.turns_left));
                    ui.end_row();
                }
            });
    });
}

fn nation_section(
    ui: &mut egui::Ui,
    snapshot: &WorldSnapshot,
    nation: &NationView,
    actions: &mut Vec<UiAction>,
) {
    ui.heading(nation_label(nation.id));
    egui::Grid::new("nation_grid").striped(true).show(ui, |ui| {
        let mut row = |name: &str, value: String| {
            ui.label(name);
            ui.label(value);
            ui.end_row();
        };
        row("Capital", format!("settlement {}", nation.capital));
        row("Settlements", nation.settlements.len().to_string());
        row("Population", nation.population.to_string());
        row("Treasury", nation.treasury.to_string());
        row("Tax rate", format!("{:.0}%", nation.tax_rate * 100.0));
        row("National stock", nation.stock.to_string());
        row("War weariness", nation.war_weariness.to_string());
        row(
            "Decrees",
            if nation.active_decrees.is_empty() {
                "—".to_owned()
            } else {
                nation.active_decrees.join(", ")
            },
        );
    });
    let relations: Vec<_> = snapshot
        .relations
        .iter()
        .filter_map(|(&(a, b), &relation)| match nation.id {
            id if id == a => Some((b, relation)),
            id if id == b => Some((a, relation)),
            _ => None,
        })
        .collect();
    egui::CollapsingHeader::new(format!("Relations ({})", relations.len()))
        .id_salt("relations")
        .default_open(true)
        .show(ui, |ui| {
            if relations.is_empty() {
                ui.label("Neutral towards everyone");
            }
            for (other, relation) in relations {
                ui.horizontal(|ui| {
                    let text =
                        RichText::new(format!("Nation {other}: {}", relation_text(relation)))
                            .color(colour(province_layer::relation_colour(relation)));
                    if ui.link(text).clicked()
                        && let Some(province) = capital_province(snapshot, other)
                    {
                        actions.push(UiAction::Select(province));
                    }
                });
            }
        });
    egui::CollapsingHeader::new("Members")
        .id_salt("members")
        .show(ui, |ui| {
            for member in &nation.settlements {
                if let Some(settlement) = snapshot.settlements.get(member)
                    && ui
                        .link(format!(
                            "Settlement {member} — province {}, {} people",
                            settlement.province, settlement.population
                        ))
                        .clicked()
                {
                    actions.push(UiAction::Select(settlement.province));
                }
            }
        });
}

fn capital_province(snapshot: &WorldSnapshot, nation: NationId) -> Option<usize> {
    let capital = snapshot.nations.get(&nation)?.capital;
    Some(snapshot.settlements.get(&capital)?.province)
}

pub fn details(
    ctx: &egui::Context,
    snapshot: &WorldSnapshot,
    map: &StaticMap,
    selected: Option<usize>,
    actions: &mut Vec<UiAction>,
) {
    // A bounded width; long lines scroll instead of widening the panel.
    egui::SidePanel::right("details")
        .resizable(true)
        .default_width(320.0)
        .width_range(160.0..=560.0)
        .show(ctx, |ui| {
            egui::ScrollArea::both().show(ui, |ui| {
                let Some(province) = selected else {
                    ui.label("Click a province to see it.");
                    ui.separator();
                    nation_list(ui, snapshot, actions);
                    return;
                };
                ui.horizontal(|ui| {
                    ui.heading(format!("Province {province}"));
                    if ui.small_button("✖").clicked() {
                        actions.push(UiAction::ClearSelection);
                    }
                });
                if let Some(centre) = map.centroids.get(&province)
                    && let Some(biome) = map.biome_at(*centre)
                {
                    ui.label(format!("{biome:?} around ({}, {})", centre.0, centre.1));
                }
                ui.separator();
                let settlement = snapshot
                    .province_settlements
                    .get(&province)
                    .and_then(|id| snapshot.settlements.get(id));
                match settlement {
                    Some(settlement) => {
                        settlement_section(ui, settlement);
                        if let Some(nation) =
                            settlement.nation.and_then(|id| snapshot.nations.get(&id))
                        {
                            ui.separator();
                            nation_section(ui, snapshot, nation, actions);
                        }
                    }
                    None => {
                        ui.label("No settlement");
                    }
                }
                let armies: Vec<_> = snapshot
                    .armies
                    .iter()
                    .filter(|army| army.province == province)
                    .collect();
                if !armies.is_empty() {
                    ui.separator();
                    ui.heading(format!("Armies ({})", armies.len()));
                    for army in armies {
                        egui::CollapsingHeader::new(
                            RichText::new(format!(
                                "■ Nation {} — army {}, {} soldiers",
                                army.nation, army.id.0, army.soldiers
                            ))
                            .color(colour(province_layer::nation_colour(army.nation))),
                        )
                        .id_salt(("army", army.id.0))
                        .default_open(true)
                        .show(ui, |ui| {
                            if let Some(destination) = army.destination {
                                ui.label(format!("Marching to province {destination}"));
                            }
                            egui::Grid::new(("units", army.id.0))
                                .striped(true)
                                .show(ui, |ui| {
                                    ui.strong("Unit");
                                    ui.strong("Soldiers");
                                    ui.strong("Morale");
                                    ui.end_row();
                                    for unit in &army.units {
                                        ui.label(&unit.unit);
                                        ui.label(unit.soldiers.to_string());
                                        ui.label(unit.morale.to_string());
                                        ui.end_row();
                                    }
                                });
                        });
                    }
                }
                let caravans = snapshot
                    .caravans
                    .iter()
                    .filter(|caravan| map.province_at(caravan.position) == Some(province))
                    .count();
                if caravans > 0 {
                    ui.separator();
                    ui.label(format!("Caravans passing through: {caravans}"));
                }
            });
        });
}

fn nation_list(ui: &mut egui::Ui, snapshot: &WorldSnapshot, actions: &mut Vec<UiAction>) {
    let mut nations: Vec<_> = snapshot.nations.values().collect();
    nations.sort_by(|a, b| b.population.cmp(&a.population).then(a.id.cmp(&b.id)));
    ui.heading(format!("Nations ({})", nations.len()));
    egui::Grid::new("nation_list").striped(true).show(ui, |ui| {
        ui.strong("Nation");
        ui.strong("Settl.");
        ui.strong("People");
        ui.strong("Treasury");
        ui.end_row();
        for nation in nations {
            if ui.link(nation_label(nation.id)).clicked()
                && let Some(province) = capital_province(snapshot, nation.id)
            {
                actions.push(UiAction::Select(province));
            }
            ui.label(nation.settlements.len().to_string());
            ui.label(nation.population.to_string());
            ui.label(nation.treasury.to_string());
            ui.end_row();
        }
    });
}

pub fn event_log(ctx: &egui::Context, snapshot: &WorldSnapshot) {
    // A bounded height however many events there are; the rest scrolls.
    egui::TopBottomPanel::bottom("events")
        .resizable(true)
        .default_height(110.0)
        .height_range(28.0..=360.0)
        .show(ctx, |ui| {
            ui.strong(format!(
                "Events of turn {} ({})",
                snapshot.turn,
                snapshot.events.len()
            ));
            // No minimum height of its own (64 points by default), so the
            // panel can be dragged down to its title.
            egui::ScrollArea::both()
                .auto_shrink([false, false])
                .min_scrolled_height(0.0)
                .show(ui, |ui| {
                    if snapshot.events.is_empty() {
                        ui.label("Nothing happened.");
                    }
                    for event in &snapshot.events {
                        ui.label(event);
                    }
                });
        });
}
