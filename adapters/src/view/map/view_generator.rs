use crate::view::map::{
    deposit_palette::DepositPalette, game_screen::GameScreen, map_camera::MapCamera,
    map_texture::MapTextureData,
};
use simulation_core::world::World;

pub struct ViewGenerator;

impl ViewGenerator {
    pub fn generate(world: &World, deposit_palette: DepositPalette) -> GameScreen {
        let map_texture: MapTextureData = MapTextureData::generate_from_world(world);
        let map_camera: MapCamera =
            MapCamera::new(0.5, world.map().width as f32, world.map().height as f32);
        GameScreen::new(map_texture, map_camera, deposit_palette)
    }
}
