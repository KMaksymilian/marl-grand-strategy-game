use crate::world::coordinates::Point;
use crate::world::terrain::area::Area;
pub struct Map {
    pub width: usize,
    pub height: usize,
    pub terrain: Vec<Area>,
    pub territory: Vec<usize>,
}
impl Map {
    pub fn new(width: usize, height: usize, terrain: Vec<Area>, territory: Vec<usize>) -> Map {
        Map {
            width,
            height,
            terrain,
            territory,
        }
    }

    pub fn dimensions(&self) -> (usize, usize) {
        (self.width, self.height)
    }

    #[inline]
    pub fn terrain_at(&self, point: Point) -> Option<&Area> {
        self.terrain.get(self.index_of(point)?)
    }

    pub(crate) fn terrain_at_mut(&mut self, point: Point) -> Option<&mut Area> {
        let index = self.index_of(point)?;
        self.terrain.get_mut(index)
    }

    /// Returns the stored raster ID, which is not necessarily a province list index.
    #[inline]
    pub fn province_id_at(&self, point: Point) -> Option<usize> {
        self.territory.get(self.index_of(point)?).copied()
    }

    fn index_of(&self, Point(x, y): Point) -> Option<usize> {
        if x >= self.width || y >= self.height {
            return None;
        }
        y.checked_mul(self.width)?.checked_add(x)
    }
}
