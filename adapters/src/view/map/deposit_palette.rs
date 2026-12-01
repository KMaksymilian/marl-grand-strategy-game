//! Deposit layer colors and legend entries share the same presentation rules.
use macroquad::prelude::Color;
use serde::Deserialize;
use simulation_core::{economy::ResourceType, world::World};
use std::collections::BTreeMap;
use std::path::Path;

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct DepositPalette {
    colors: BTreeMap<String, [u8; 3]>,
}

pub(super) struct DepositStyle<'a> {
    pub name: &'a str,
    pub color: Color,
}

impl DepositPalette {
    pub fn load(path: impl AsRef<Path>) -> Result<Self, Box<dyn std::error::Error>> {
        let source = std::fs::read_to_string(path)?;
        Ok(Self::from_toml(&source)?)
    }

    fn from_toml(source: &str) -> Result<Self, toml::de::Error> {
        toml::from_str(source)
    }

    fn color_for(&self, id: &str) -> Color {
        let [r, g, b] = self.colors.get(id).copied().unwrap_or_else(|| {
            // Stable across processes and resource catalog ordering.
            let hash = id.bytes().fold(0x811c9dc5_u32, |hash, byte| {
                (hash ^ u32::from(byte)).wrapping_mul(0x01000193)
            });
            let [r, g, b, _] = hash.to_le_bytes();
            [64 + r / 2, 64 + g / 2, 64 + b / 2]
        });
        Color::from_rgba(r, g, b, 255)
    }

    /// Entries for every resource actually present in the map's deposit layer.
    pub(super) fn legend<'a>(
        &self,
        world: &'a World,
    ) -> BTreeMap<&'a ResourceType, DepositStyle<'a>> {
        let mut entries = BTreeMap::new();
        for (_, resource) in world.map().deposits() {
            entries.entry(resource).or_insert_with(|| {
                let definition = world
                    .resource_catalog()
                    .get(resource)
                    .expect("map deposits are registered materials");
                DepositStyle {
                    name: definition.name(),
                    color: self.color_for(definition.id()),
                }
            });
        }
        entries
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use simulation_core::economy::ResourceCatalog;
    use simulation_core::world::{Map, Position, Province, terrain::area::Area};
    use std::sync::Arc;

    #[test]
    fn legend_uses_catalog_names_and_palette_colors_for_custom_deposits() {
        let catalog = Arc::new(
            ResourceCatalog::from_toml(
                r#"
                [[resources]]
                id = "silver_ore"
                name = "Custom silver"
                tier = 1
                category = "metal"
                [[resources]]
                id = "zinc_ore"
                name = "Custom zinc"
                tier = 1
                category = "metal"
                "#,
            )
            .unwrap(),
        );
        let silver = catalog.resolve("silver_ore").unwrap();
        let zinc = catalog.resolve("zinc_ore").unwrap();
        let mut world = World::with_resource_catalog(
            Map::new(3, 1, vec![Area::new(0.3, 0.55); 3], vec![1; 3]),
            vec![Province::new(1)],
            catalog,
        );
        for (x, resource) in [(0, &silver), (1, &silver), (2, &zinc)] {
            world
                .place_deposit(Position { x, y: 0 }, resource.clone())
                .unwrap();
        }

        let palette = DepositPalette::from_toml("[colors]\nsilver_ore = [12, 34, 56]").unwrap();
        let entries = palette.legend(&world);
        assert_eq!(entries.len(), 2);
        assert_eq!(entries[&silver].name, "Custom silver");
        assert_eq!(entries[&silver].color, Color::from_rgba(12, 34, 56, 255));
        assert_eq!(entries[&zinc].name, "Custom zinc");
        assert_eq!(entries[&zinc].color, palette.color_for("zinc_ore"));
        assert_ne!(entries[&silver].color, entries[&zinc].color);
    }

    #[test]
    fn malformed_palette_is_rejected() {
        for source in [
            "[colors]\nsilver_ore = [256, 0, 0]",
            "[colors]\nsilver_ore = [1, 2]",
        ] {
            assert!(DepositPalette::from_toml(source).is_err());
        }
    }
}
