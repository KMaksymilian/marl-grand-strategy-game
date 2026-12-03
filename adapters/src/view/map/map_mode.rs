//! What the map shows, chosen with the number keys.
use macroquad::prelude::{KeyCode, is_key_pressed};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum MapMode {
    /// Biomes with relief shading.
    Terrain,
    /// Provinces in the colours of their nations.
    Political,
    /// Relations of the selected nation with every other.
    Diplomacy,
    /// A heat map of one settlement statistic.
    Economy,
    /// Height above the sea.
    Elevation,
}

impl MapMode {
    pub const ALL: [MapMode; 5] = [
        MapMode::Terrain,
        MapMode::Political,
        MapMode::Diplomacy,
        MapMode::Economy,
        MapMode::Elevation,
    ];

    /// The key that selects the mode: 1 to 5, in the order of `ALL`.
    pub fn key(self) -> u8 {
        match self {
            MapMode::Terrain => 1,
            MapMode::Political => 2,
            MapMode::Diplomacy => 3,
            MapMode::Economy => 4,
            MapMode::Elevation => 5,
        }
    }

    pub fn from_key(key: u8) -> Option<MapMode> {
        MapMode::ALL.into_iter().find(|mode| mode.key() == key)
    }

    pub fn label(self) -> &'static str {
        match self {
            MapMode::Terrain => "Terrain",
            MapMode::Political => "Political",
            MapMode::Diplomacy => "Diplomacy",
            MapMode::Economy => "Economy",
            MapMode::Elevation => "Elevation",
        }
    }

    /// Provinces are coloured over the terrain.
    pub fn colours_provinces(self) -> bool {
        matches!(
            self,
            MapMode::Political | MapMode::Diplomacy | MapMode::Economy
        )
    }

    /// The mode whose key was pressed in this frame, if any.
    pub fn pressed() -> Option<MapMode> {
        const KEYS: [(KeyCode, KeyCode, u8); 5] = [
            (KeyCode::Key1, KeyCode::Kp1, 1),
            (KeyCode::Key2, KeyCode::Kp2, 2),
            (KeyCode::Key3, KeyCode::Kp3, 3),
            (KeyCode::Key4, KeyCode::Kp4, 4),
            (KeyCode::Key5, KeyCode::Kp5, 5),
        ];
        KEYS.into_iter()
            .find(|&(key, keypad, _)| is_key_pressed(key) || is_key_pressed(keypad))
            .and_then(|(_, _, number)| MapMode::from_key(number))
    }
}

/// The settlement statistic of the economy map.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum EconomyMetric {
    Happiness,
    /// Share of the needs met in the last turn.
    Satisfaction,
    Population,
    Gold,
}

impl EconomyMetric {
    pub const ALL: [EconomyMetric; 4] = [
        EconomyMetric::Happiness,
        EconomyMetric::Satisfaction,
        EconomyMetric::Population,
        EconomyMetric::Gold,
    ];

    pub fn label(self) -> &'static str {
        match self {
            EconomyMetric::Happiness => "Happiness",
            EconomyMetric::Satisfaction => "Needs met",
            EconomyMetric::Population => "Population",
            EconomyMetric::Gold => "Gold",
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn every_mode_has_its_own_number_key() {
        for (index, mode) in MapMode::ALL.into_iter().enumerate() {
            assert_eq!(usize::from(mode.key()), index + 1);
            assert_eq!(MapMode::from_key(mode.key()), Some(mode));
        }
        assert_eq!(MapMode::from_key(0), None);
        assert_eq!(MapMode::from_key(6), None);
        assert!(!MapMode::Terrain.colours_provinces());
        assert!(!MapMode::Elevation.colours_provinces());
        assert!(MapMode::Diplomacy.colours_provinces());
    }
}
