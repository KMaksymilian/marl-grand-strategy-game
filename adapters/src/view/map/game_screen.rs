use super::deposit_palette::DepositPalette;
use super::map_camera::MapCamera;
use super::map_mode::{EconomyMetric, MapMode};
use super::map_texture::MapTextureData;
use super::markers;
use super::panels::{self, TurnStatus, UiAction, ViewSettings};
use super::province_layer::{self, Rgba};
use super::static_map::StaticMap;
use crate::session::agents::Agents;
use crate::session::runner::{NationScript, TurnRunner, Update};
use crate::session::snapshot::WorldSnapshot;
use macroquad::prelude::*;
use simulation_core::ids::NationId;
use simulation_core::simulation::Simulation;
use simulation_core::world::Point;
use std::collections::BTreeMap;

/// What the province layer was painted for; it is repainted when this changes.
#[derive(Debug, Clone, Copy, PartialEq)]
struct LayerState {
    turn: u64,
    mode: MapMode,
    metric: EconomyMetric,
    selected: Option<usize>,
    nation: Option<NationId>,
}

pub struct GameScreen {
    map: StaticMap,
    textures: MapTextureData,
    deposit_layer: Texture2D,
    deposit_legend: Vec<(String, Rgba)>,
    province_layer: Texture2D,
    province_image: Image,
    painted: Option<LayerState>,
    /// The province colours last painted, which the settlement markers take.
    province_colours: BTreeMap<usize, Rgba>,
    camera: MapCamera,
    settings: ViewSettings,
    runner: TurnRunner,
    snapshot: WorldSnapshot,
    error: Option<String>,
    selected: Option<usize>,
    last_turn_requested: f64,
    pointer_on_panels: bool,
    keyboard_on_panels: bool,
}

fn texture(image: &Image) -> Texture2D {
    let texture = Texture2D::from_image(image);
    texture.set_filter(FilterMode::Nearest);
    texture
}

impl GameScreen {
    /// Copies the map of `simulation`, then moves it to the turn thread, where
    /// `agents` (if any) decide for its settlements and `script` (if any) for
    /// its nations.
    pub fn new(
        simulation: Simulation,
        agents: Option<Box<dyn Agents>>,
        script: Option<Box<dyn NationScript>>,
        deposit_palette: &DepositPalette,
    ) -> GameScreen {
        let world = simulation.world();
        let map = StaticMap::capture(world);
        let (width, height) = (map.width as u16, map.height as u16);

        let legend = deposit_palette.legend(world);
        let mut deposits = Image::gen_image_color(width, height, BLANK);
        for (position, resource) in world.map().deposits() {
            deposits.set_pixel(position.x as u32, position.y as u32, legend[resource].color);
        }
        let deposit_legend = legend
            .values()
            .map(|style| {
                let [r, g, b, _]: [u8; 4] = style.color.into();
                (style.name.to_owned(), [r, g, b, 255])
            })
            .collect();

        let province_image = Image::gen_image_color(width, height, BLANK);
        let textures = MapTextureData::generate_from_world(world);
        let (runner, snapshot) = TurnRunner::start(simulation, agents, script);
        GameScreen {
            textures,
            deposit_layer: texture(&deposits),
            deposit_legend,
            province_layer: texture(&province_image),
            province_image,
            painted: None,
            province_colours: BTreeMap::new(),
            camera: MapCamera::new(0.5, map.width as f32, map.height as f32),
            map,
            settings: ViewSettings::default(),
            runner,
            snapshot,
            error: None,
            selected: None,
            last_turn_requested: 0.0,
            pointer_on_panels: false,
            keyboard_on_panels: false,
        }
    }

    pub fn run(&mut self) {
        self.receive_updates();

        let mut actions = Vec::new();
        let status = TurnStatus {
            turn: self.snapshot.turn,
            busy: self.runner.is_busy(),
            agents: self.runner.agents(),
            scripted_nations: self.runner.scripted_nations(),
            error: self.error.as_deref(),
        };
        let mut pointer_on_panels = false;
        let mut keyboard_on_panels = false;
        egui_macroquad::ui(|ctx| {
            panels::top_bar(ctx, &mut self.settings, &status, &mut actions);
            if self.settings.show_events {
                panels::event_log(ctx, &self.snapshot);
            }
            if self.settings.show_details {
                panels::details(ctx, &self.snapshot, &self.map, self.selected, &mut actions);
            }
            panels::legend(ctx, &self.settings, &self.deposit_legend);
            pointer_on_panels = ctx.wants_pointer_input() || ctx.is_pointer_over_area();
            keyboard_on_panels = ctx.wants_keyboard_input();
        });
        self.pointer_on_panels = pointer_on_panels;
        self.keyboard_on_panels = keyboard_on_panels;

        self.handle_input(&mut actions);
        for action in actions {
            self.apply(action);
        }
        self.auto_play();

        self.draw();
        egui_macroquad::draw();
    }

    fn receive_updates(&mut self) {
        while let Some(update) = self.runner.poll() {
            match update {
                Update::Turn(snapshot) => {
                    self.snapshot = *snapshot;
                    self.error = None;
                }
                Update::Failed(error) => {
                    self.error = Some(error);
                    self.settings.auto_play = false;
                }
                Update::AgentsDisconnected => self.error = None,
            }
        }
    }

    fn handle_input(&mut self, actions: &mut Vec<UiAction>) {
        self.camera
            .update(!self.keyboard_on_panels, !self.pointer_on_panels);
        if !self.keyboard_on_panels {
            if let Some(mode) = MapMode::pressed() {
                self.settings.mode = mode;
            }
            if is_key_pressed(KeyCode::Space) {
                actions.push(UiAction::NextTurn);
            }
            if is_key_pressed(KeyCode::I) {
                self.settings.show_details = !self.settings.show_details;
            }
            if is_key_pressed(KeyCode::L) {
                self.settings.show_events = !self.settings.show_events;
            }
            if is_key_pressed(KeyCode::O) {
                self.settings.deposits = !self.settings.deposits;
            }
            if is_key_pressed(KeyCode::Escape) {
                actions.push(UiAction::ClearSelection);
            }
        }
        if !self.pointer_on_panels
            && is_mouse_button_pressed(MouseButton::Left)
            && let Some(province) = self
                .cursor_tile()
                .and_then(|point| self.map.province_at(point))
        {
            actions.push(UiAction::Select(province));
        }
    }

    fn apply(&mut self, action: UiAction) {
        match action {
            UiAction::NextTurn => {
                if self.runner.request_turn() {
                    self.last_turn_requested = get_time();
                }
            }
            UiAction::DisconnectAgents => self.runner.disconnect_agents(),
            UiAction::Select(province) => self.selected = Some(province),
            UiAction::ClearSelection => self.selected = None,
        }
    }

    fn auto_play(&mut self) {
        let interval = 1.0 / f64::from(self.settings.turns_per_second.max(0.01));
        if self.settings.auto_play
            && self.error.is_none()
            && !self.runner.is_busy()
            && get_time() - self.last_turn_requested >= interval
            && self.runner.request_turn()
        {
            self.last_turn_requested = get_time();
        }
    }

    fn cursor_tile(&self) -> Option<Point> {
        let position = self
            .camera
            .camera
            .screen_to_world(Vec2::from(mouse_position()));
        if !(position.x >= 0.0 && position.y >= 0.0) {
            return None;
        }
        let point = Point(position.x.floor() as usize, position.y.floor() as usize);
        (point.0 < self.map.width && point.1 < self.map.height).then_some(point)
    }

    /// The nation whose relations the diplomacy map shows: the owner of the
    /// selected province.
    fn selected_nation(&self) -> Option<NationId> {
        self.snapshot.province_owner(self.selected?)
    }

    fn repaint_provinces(&mut self) {
        let state = LayerState {
            turn: self.snapshot.turn,
            mode: self.settings.mode,
            metric: self.settings.metric,
            selected: self.selected,
            nation: self.selected_nation(),
        };
        if self.painted == Some(state) {
            return;
        }
        let colours = province_layer::province_colours(
            &self.snapshot,
            state.mode,
            state.nation,
            state.metric,
        );
        let pixels = province_layer::paint(&self.map, &colours, state.selected);
        self.province_image
            .get_image_data_mut()
            .copy_from_slice(&pixels);
        self.province_layer.update(&self.province_image);
        self.province_colours = colours;
        self.painted = Some(state);
    }

    fn draw(&mut self) {
        let mode = self.settings.mode;
        if mode.colours_provinces() || self.selected.is_some() {
            self.repaint_provinces();
        }

        self.camera.begin();
        let base = if mode == MapMode::Elevation { 1 } else { 0 };
        draw_texture(&self.textures.textures[base], 0.0, 0.0, WHITE);
        if mode.colours_provinces() || self.selected.is_some() {
            draw_texture(&self.province_layer, 0.0, 0.0, WHITE);
        }
        if self.settings.deposits {
            draw_texture(&self.deposit_layer, 0.0, 0.0, WHITE);
        }
        self.camera.end();
        if mode != MapMode::Elevation {
            self.textures.draw_borders(&self.camera.camera);
        }

        // In the political, diplomacy and economy modes a settlement takes
        // the colour of its province; otherwise that of its nation.
        let colours = mode
            .colours_provinces()
            .then_some(&self.province_colours)
            .filter(|colours| !colours.is_empty());
        markers::draw(
            &self.snapshot,
            &self.map,
            self.settings.layers,
            colours,
            &self.camera.camera,
        );
        if !self.pointer_on_panels {
            self.draw_cursor_info();
        }
    }

    fn draw_cursor_info(&self) {
        let Some(point) = self.cursor_tile() else {
            return;
        };
        let mut text = format!("({}, {})", point.0, point.1);
        if let Some(province) = self.map.province_at(point) {
            text += &format!("  province {province}");
            if let Some(nation) = self.snapshot.province_owner(province) {
                text += &format!("  nation {nation}");
            }
        }
        if let Some(biome) = self.map.biome_at(point) {
            text += &format!("  {biome:?}");
        }
        if let Some(deposit) = self.map.deposits.get(&(point.0, point.1)) {
            text += &format!("  {deposit}");
        }
        let (x, y) = mouse_position();
        let size = measure_text(&text, None, 18, 1.0);
        draw_rectangle(
            x + 14.0,
            y + 10.0,
            size.width + 10.0,
            24.0,
            Color::new(0.0, 0.0, 0.0, 0.75),
        );
        draw_text(&text, x + 19.0, y + 27.0, 18.0, WHITE);
    }
}
