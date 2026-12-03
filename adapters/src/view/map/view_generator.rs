use crate::view::map::{
    deposit_palette::DepositPalette, game_screen::GameScreen, map_camera::MapCamera,
    map_texture::MapTextureData,
};
use simulation_core::world::World;

pub struct ViewGenerator;

impl ViewGenerator {
    pub fn generate(world: &World, deposit_palette: DepositPalette) -> GameScreen {
        let map_texture: MapTextureData = MapTextureData::generate_from_world(world);
        let (width, height) = world.map().dimensions();
        let map_camera = MapCamera::new(0.5, width as f32, height as f32);
        GameScreen::new(map_texture, map_camera, deposit_palette)
    }
}
