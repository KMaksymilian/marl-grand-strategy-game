use super::map_mode::MapMode;
use super::province_layer::Rgba;
use ::rand::RngExt;
use macroquad::prelude::*;
use simulation_core::{
    world::terrain::{biome::Biome, elevation::Elevation},
    world::{Map, Point, World},
};

pub(super) const BIOMES: [Biome; 9] = [
    Biome::Ocean,
    Biome::Desert,
    Biome::Grassland,
    Biome::Forest,
    Biome::Rainforest,
    Biome::Hills,
    Biome::Taiga,
    Biome::Tundra,
    Biome::Snow,
];

pub(super) fn biome_style(biome: Biome) -> (Rgba, &'static str) {
    match biome {
        Biome::Ocean => ([52, 93, 145, 255], "Ocean"),
        Biome::Desert => ([231, 174, 79, 255], "Desert"),
        Biome::Grassland => ([168, 196, 93, 255], "Grassland"),
        Biome::Forest => ([66, 139, 79, 255], "Forest"),
        Biome::Rainforest => ([27, 99, 91, 255], "Rainforest"),
        Biome::Hills => ([158, 108, 76, 255], "Hills"),
        Biome::Taiga => ([84, 152, 156, 255], "Taiga"),
        Biome::Tundra => ([168, 155, 182, 255], "Tundra"),
        Biome::Snow => ([238, 244, 249, 255], "Snow"),
    }
}

pub struct MapTextureData {
    terrain: Texture2D,
    elevation: Texture2D,
    biomes: Texture2D,
    borders: Vec<(Vec2, Vec2)>,
}

impl MapTextureData {
    pub fn generate_from_world(world: &World) -> MapTextureData {
        let [terrain, elevation, biomes] = Self::render_images(world.map(), &mut ::rand::rng())
            .map(|image| {
                let texture = Texture2D::from_image(&image);
                texture.set_filter(FilterMode::Nearest);
                texture
            });

        MapTextureData {
            terrain,
            elevation,
            biomes,
            borders: Self::border_edges(world.map()),
        }
    }

    pub fn draw_base(&self, mode: MapMode) {
        let texture = match mode {
            MapMode::Elevation => &self.elevation,
            MapMode::Biomes => &self.biomes,
            _ => &self.terrain,
        };
        draw_texture(texture, 0.0, 0.0, WHITE);
    }

    pub fn draw_borders(&self, camera: &Camera2D) {
        let origin = camera.world_to_screen(Vec2::ZERO);
        let tile_size = camera.world_to_screen(Vec2::ONE) - origin;
        let thickness = 1.25_f32.min(tile_size.abs().min_element() * 0.2);
        let half_stroke = Vec2::splat(thickness * 0.5);

        for &(from, to) in &self.borders {
            let from = origin + from * tile_size;
            let to = origin + to * tile_size;
            let corner = from.min(to) - half_stroke;
            let size = (to - from).abs() + Vec2::splat(thickness);
            draw_rectangle(corner.x, corner.y, size.x, size.y, BLACK);
        }
    }

    fn render_images(map: &Map, rng: &mut impl RngExt) -> [Image; 3] {
        let (width, height) = map.dimensions();
        let mut image_geo: Image = Image::gen_image_color(width as u16, height as u16, BLANK);
        let mut image_ele: Image = image_geo.clone();
        let mut image_biomes = image_geo.clone();
        let image_geo_data: &mut [[u8; 4]] = image_geo.get_image_data_mut();
        let image_ele_data: &mut [[u8; 4]] = image_ele.get_image_data_mut();
        let biome_pixels = image_biomes.get_image_data_mut();
        let ocean_level: f32 = Elevation::OCEAN_LEVEL;

        for y in 0..height {
            for x in 0..width {
                let area = map.terrain_at(Point(x, y)).unwrap();
                let elevation_color = Self::determine_elevation_color(area.elevation_val);
                let biome = area.determine_biome();
                let base_color = Self::determine_biome_color(&biome);
                let noise: f32 = rng.random_range(-0.04..=0.04);
                let lightning_multiplier = if area.elevation_val < ocean_level {
                    1.0
                } else {
                    Self::calculate_land_light(map, x, y, width, height)
                };
                let final_color: Color = Color::new(
                    (base_color.r * lightning_multiplier + noise).clamp(0.0, 1.0),
                    (base_color.g * lightning_multiplier + noise).clamp(0.0, 1.0),
                    (base_color.b * lightning_multiplier + noise).clamp(0.0, 1.0),
                    1.0,
                );
                image_geo_data[y * width + x] = final_color.into();
                image_ele_data[y * width + x] = elevation_color.into();
                biome_pixels[y * width + x] = biome_style(biome).0;
            }
        }

        [image_geo, image_ele, image_biomes]
    }

    fn calculate_land_light(map: &Map, x: usize, y: usize, width: usize, height: usize) -> f32 {
        let elevation_at = |x, y| map.terrain_at(Point(x, y)).unwrap().elevation_val;

        let x_left: usize = x.saturating_sub(1);
        let x_right: usize = (x + 1).min(width - 1);
        let y_up: usize = y.saturating_sub(1);
        let y_down: usize = (y + 1).min(height - 1);

        let h_left: f32 = elevation_at(x_left, y);
        let h_right: f32 = elevation_at(x_right, y);
        let h_up: f32 = elevation_at(x, y_up);
        let h_down: f32 = elevation_at(x, y_down);

        let scale: f32 = 25.0;
        let dz_dx: f32 = (h_right - h_left) * scale;
        let dz_dy: f32 = (h_down - h_up) * scale;

        let n_len: f32 = (dz_dx * dz_dx + dz_dy * dz_dy + 1.0).sqrt();
        let nx: f32 = -dz_dx / n_len;
        let ny: f32 = -dz_dy / n_len;
        let nz: f32 = 1.0 / n_len;

        let lx: f32 = 0.577;
        let ly: f32 = 0.577;
        let lz: f32 = 0.577;

        let dot: f32 = (nx * lx + ny * ly + nz * lz).max(0.0);

        let ambient: f32 = 0.4;
        let diffuse: f32 = 0.8;

        ambient + (diffuse * dot)
    }

    fn determine_biome_color(biome: &Biome) -> Color {
        match biome {
            Biome::Ocean => color_u8!(68, 75, 115, 255),
            Biome::Desert => color_u8!(198, 185, 155, 255),
            Biome::Grassland => color_u8!(148, 173, 110, 255),
            Biome::Forest => color_u8!(95, 140, 90, 255),
            Biome::Rainforest => color_u8!(55, 105, 75, 255),
            Biome::Hills => color_u8!(140, 130, 115, 255),
            Biome::Taiga => color_u8!(105, 135, 120, 255),
            Biome::Tundra => color_u8!(180, 180, 175, 255),
            Biome::Snow => color_u8!(240, 240, 245, 255),
        }
    }

    fn determine_elevation_color(elevation_val: f32) -> Color {
        Color::new(
            1.0 - elevation_val,
            1.0 - 0.4 * elevation_val,
            1.0 - elevation_val,
            1.0,
        )
    }

    fn border_edges(map: &Map) -> Vec<(Vec2, Vec2)> {
        let (width, height) = map.dimensions();
        let top_right = vec2(width as f32, 0.0);
        let bottom_left = vec2(0.0, height as f32);
        let bottom_right = vec2(width as f32, height as f32);
        let mut edges = vec![
            (Vec2::ZERO, top_right),
            (top_right, bottom_right),
            (bottom_left, bottom_right),
            (Vec2::ZERO, bottom_left),
        ];

        for y in 0..height {
            for x in 0..width {
                let province = map.province_id_at(Point(x, y));
                let corner = vec2(x as f32, y as f32);
                // Each shared edge is visited once, from the left or upper tile.
                if x + 1 < width && province != map.province_id_at(Point(x + 1, y)) {
                    edges.push((corner + Vec2::X, corner + Vec2::ONE));
                }
                if y + 1 < height && province != map.province_id_at(Point(x, y + 1)) {
                    edges.push((corner + Vec2::Y, corner + Vec2::ONE));
                }
            }
        }
        edges
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use ::rand::{SeedableRng, rngs::StdRng};
    use simulation_core::world::terrain::area::Area;

    #[test]
    fn biome_pixels_depend_only_on_the_tile_biome() {
        let map = Map::new(
            3,
            1,
            vec![
                Area::new(0.3, 0.2),
                Area::new(0.5, 0.3),
                Area::new(0.3, 0.55),
            ],
            vec![0, 1, 1],
        );
        let [_, _, biomes] = MapTextureData::render_images(&map, &mut StdRng::seed_from_u64(42));
        let [_, _, other_seed] =
            MapTextureData::render_images(&map, &mut StdRng::seed_from_u64(13));

        assert_eq!((biomes.width, biomes.height), (3, 1));
        assert_eq!(biomes.get_image_data(), other_seed.get_image_data());
        let desert = biome_style(Biome::Desert).0;
        let forest = biome_style(Biome::Forest).0;
        assert_ne!(desert, forest);
        assert_eq!(biomes.get_image_data(), &[desert, desert, forest]);
    }

    #[test]
    fn province_edges_leave_terrain_and_elevation_pixels_intact() {
        let map = Map::new(3, 2, vec![Area::new(0.5, 0.5); 6], vec![0, 0, 1, 0, 2, 1]);
        let [geography, elevation, _] =
            MapTextureData::render_images(&map, &mut StdRng::seed_from_u64(42));
        assert_eq!((geography.width, geography.height), (3, 2));
        assert_eq!((elevation.width, elevation.height), (3, 2));
        assert!(
            geography
                .get_image_data()
                .iter()
                .all(|pixel| *pixel != [0, 0, 0, 255])
        );
        assert_eq!(
            MapTextureData::border_edges(&map),
            vec![
                (vec2(0.0, 0.0), vec2(3.0, 0.0)),
                (vec2(3.0, 0.0), vec2(3.0, 2.0)),
                (vec2(0.0, 2.0), vec2(3.0, 2.0)),
                (vec2(0.0, 0.0), vec2(0.0, 2.0)),
                (vec2(2.0, 0.0), vec2(2.0, 1.0)),
                (vec2(1.0, 1.0), vec2(2.0, 1.0)),
                (vec2(1.0, 1.0), vec2(1.0, 2.0)),
                (vec2(2.0, 1.0), vec2(2.0, 2.0)),
            ]
        );

        assert!(
            elevation
                .get_image_data()
                .iter()
                .all(|pixel| *pixel == [127, 204, 127, 255])
        );
    }
}
