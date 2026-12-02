use crate::world::{coordinates::Point, map::Map, province::Province};
pub struct World {
    pub map: Map,
    pub provinces: Vec<Province>,
}
impl World {
    pub fn new(map: Map, provinces: Vec<Province>) -> World {
        World { map, provinces }
    }
    pub fn centroid(&self, id: usize) -> Point {
        self.provinces[id].centroid()
    }
}
