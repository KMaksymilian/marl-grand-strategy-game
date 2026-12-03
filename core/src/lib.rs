//! Simulation rules organized by functional area, independent of rendering.
pub mod application;
pub mod buildings;
pub mod configuration;
pub mod economy;
pub mod ids;
pub mod intelligence;
pub mod military;
pub mod nation;
pub mod settlement;
pub mod spatial;
pub mod trade;
pub mod world;

#[cfg(test)]
extern crate self as simulation_core;
#[cfg(test)]
mod test_support;

pub use application::simulation;
