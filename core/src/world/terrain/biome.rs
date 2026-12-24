use crate::world::terrain::elevation::*;
use crate::world::terrain::moisture::*;
use serde::{Deserialize, Serialize};

#[derive(Debug, Copy, Clone, PartialEq, Eq, PartialOrd, Ord, Hash, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Biome {
    Ocean,
    Desert,
    Grassland,
    Forest,
    Rainforest,
    Hills,
    Taiga,
    Tundra,
    Snow,
}
/// Land biomes in a fixed order; ties between equally common biomes go to the
/// earlier one.
pub const LAND_BIOMES: [Biome; 8] = [
    Biome::Desert,
    Biome::Grassland,
    Biome::Forest,
    Biome::Rainforest,
    Biome::Hills,
    Biome::Taiga,
    Biome::Tundra,
    Biome::Snow,
];

/// The most common land biome among the tiles; ties go to the earlier biome
/// of `LAND_BIOMES`. None without land tiles.
pub fn most_common_land_biome(biomes: impl IntoIterator<Item = Biome>) -> Option<Biome> {
    let mut counts = [0_usize; LAND_BIOMES.len()];
    for biome in biomes {
        if let Some(index) = LAND_BIOMES.iter().position(|&land| land == biome) {
            counts[index] += 1;
        }
    }
    let mut most_common = 0;
    for index in 1..LAND_BIOMES.len() {
        if counts[index] > counts[most_common] {
            most_common = index;
        }
    }
    (counts[most_common] > 0).then_some(LAND_BIOMES[most_common])
}

impl Biome {
    pub fn determine(elevation: &Elevation, moisture: &Moisture) -> Biome {
        match (elevation, moisture) {
            (Elevation::Ocean, _) => Biome::Ocean,

            (Elevation::Lowland, Moisture::Dry) => Biome::Desert,
            (Elevation::Lowland, Moisture::Normal) => Biome::Grassland,
            (Elevation::Lowland, Moisture::Humid) => Biome::Forest,
            (Elevation::Lowland, Moisture::Wet) => Biome::Rainforest,

            (Elevation::Plains, Moisture::Dry) => Biome::Desert,
            (Elevation::Plains, Moisture::Normal) => Biome::Grassland,
            (Elevation::Plains, Moisture::Humid) => Biome::Forest,
            (Elevation::Plains, Moisture::Wet) => Biome::Forest,

            (Elevation::Highland, Moisture::Dry) => Biome::Hills,
            (Elevation::Highland, Moisture::Normal) => Biome::Hills,
            (Elevation::Highland, Moisture::Humid) => Biome::Taiga,
            (Elevation::Highland, Moisture::Wet) => Biome::Taiga,

            (Elevation::Mountain, Moisture::Dry) => Biome::Tundra,
            (Elevation::Mountain, Moisture::Normal) => Biome::Tundra,
            (Elevation::Mountain, Moisture::Humid) => Biome::Snow,
            (Elevation::Mountain, Moisture::Wet) => Biome::Snow,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_most_common_land_biome_ignores_the_sea_and_breaks_ties_by_order() {
        use Biome::*;
        assert_eq!(most_common_land_biome([Ocean, Ocean, Hills]), Some(Hills));
        assert_eq!(most_common_land_biome([Snow, Forest]), Some(Forest));
        assert_eq!(
            most_common_land_biome([Snow, Snow, Forest, Grassland]),
            Some(Snow)
        );
        assert_eq!(most_common_land_biome([Ocean]), None);
        assert_eq!(most_common_land_biome([]), None);
    }
}
