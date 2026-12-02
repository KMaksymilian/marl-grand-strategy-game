use ::rand::RngExt;
use macroquad::prelude::*;
use simulation_core::{
    world::terrain::{biome::Biome, elevation::Elevation},
    world::{Map, Point, World},
};

pub struct MapTextureData {
    pub images: Vec<Image>,
    pub textures: Vec<Texture2D>,
}

impl MapTextureData {
    pub fn generate_from_world(world: &World) -> MapTextureData {
        let [image_geo, image_ele] = Self::render_images(world.map(), &mut ::rand::rng());
        let texture_geo: Texture2D = Texture2D::from_image(&image_geo);
        texture_geo.set_filter(FilterMode::Nearest);
        let texture_ele: Texture2D = Texture2D::from_image(&image_ele);
        texture_ele.set_filter(FilterMode::Nearest);

        MapTextureData {
            images: vec![image_geo, image_ele],
            textures: vec![texture_geo, texture_ele],
        }
    }

    fn render_images(map: &Map, rng: &mut impl RngExt) -> [Image; 2] {
        let (width, height) = map.dimensions();
        let mut image_geo: Image = Image::gen_image_color(width as u16, height as u16, BLANK);
        let mut image_ele: Image = image_geo.clone();
        let image_geo_data: &mut [[u8; 4]] = image_geo.get_image_data_mut();
        let image_ele_data: &mut [[u8; 4]] = image_ele.get_image_data_mut();
        let ocean_level: f32 = Elevation::OCEAN_LEVEL;

        for y in 0..height {
            for x in 0..width {
                let area = map.terrain_at(Point(x, y)).unwrap();
                let elevation_color = Self::determine_elevation_color(area.elevation_val);
                let base_color = Self::determine_biome_color(&area.determine_biome());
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
            }
        }

        MapTextureData::extract_map_borders(&mut image_geo, width, height);
        MapTextureData::extract_province_borders(map, &mut image_geo, width, height);

        [image_geo, image_ele]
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

    fn extract_map_borders(map_image: &mut Image, width: usize, height: usize) {
        for x in 0..width {
            map_image.set_pixel(x as u32, 0, BLACK);
            map_image.set_pixel(x as u32, height as u32 - 1, BLACK);
        }
        for y in 0..height {
            map_image.set_pixel(0, y as u32, BLACK);
            map_image.set_pixel(width as u32 - 1, y as u32, BLACK);
        }
    }

    fn extract_province_borders(map: &Map, map_image: &mut Image, width: usize, height: usize) {
        let province_at = |x, y| map.province_id_at(Point(x, y)).unwrap();
        for y in 1..height - 1 {
            for x in 1..width - 1 {
                let province_id = province_at(x, y);

                if province_id != province_at(x, y - 1)
                    || province_id != province_at(x - 1, y)
                    || province_id != province_at(x, y + 1)
                    || province_id != province_at(x + 1, y)
                {
                    map_image.set_pixel(x as u32, y as u32, BLACK);
                }
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use ::rand::{SeedableRng, rngs::StdRng};
    use simulation_core::world::terrain::area::Area;

    #[test]
    fn image_modes_keep_borders_and_elevation_separate() {
        let map = Map::new(
            5,
            5,
            vec![Area::new(0.5, 0.5); 25],
            (0..25).map(|index| usize::from(index % 5 >= 2)).collect(),
        );
        let [geography, elevation] =
            MapTextureData::render_images(&map, &mut StdRng::seed_from_u64(42));
        assert_eq!((geography.width, geography.height), (5, 5));
        assert_eq!((elevation.width, elevation.height), (5, 5));
        for at in [(0, 0), (1, 2), (2, 2), (4, 4)] {
            assert_eq!(geography.get_pixel(at.0, at.1), BLACK);
        }
        assert_ne!(geography.get_pixel(3, 2), BLACK);

        assert!(
            elevation
                .get_image_data()
                .iter()
                .all(|pixel| *pixel == [127, 204, 127, 255])
        );
    }
}
