use super::{World, WorldError};
use crate::ids::SettlementId;
use crate::settlement::turn_report::TurnReport;
use crate::settlement::{AllocatedTurn, ConsumedTurn, PreparedTurn, ProducedTurn};
use crate::world::pathfinding::path_finder::PathFinder;
use crate::world::settlement_environment::MapSettlementEnvironment;

impl World {
    pub(crate) fn allocate_settlement_turn(
        &mut self,
        id: SettlementId,
        prepared: PreparedTurn,
    ) -> AllocatedTurn {
        self.settlement_mut(id)
            .expect("registered settlement")
            .allocate_turn(prepared)
    }

    pub(crate) fn consume_settlement_turn(
        &mut self,
        id: SettlementId,
        allocated: AllocatedTurn,
    ) -> ConsumedTurn {
        self.settlement_mut(id)
            .expect("registered settlement")
            .consume_turn(allocated)
    }

    pub(crate) fn progress_settlement_construction(
        &mut self,
        id: SettlementId,
        consumed: &ConsumedTurn,
    ) {
        self.settlement_mut(id)
            .expect("registered settlement")
            .progress_construction(consumed);
    }

    pub(crate) fn produce_settlement_turn(
        &mut self,
        id: SettlementId,
        consumed: ConsumedTurn,
    ) -> ProducedTurn {
        self.settlement_mut(id)
            .expect("registered settlement")
            .produce_turn(consumed)
    }

    pub(crate) fn finish_settlement_turn(
        &mut self,
        id: SettlementId,
        produced: ProducedTurn,
        effective_tax_rate: f32,
        finder: &mut PathFinder,
    ) -> Result<TurnReport, WorldError> {
        let happiness = self.settlement_happiness(id)?;
        let settlement = self
            .settlements
            .get_mut(id)
            .ok_or(WorldError::MissingSettlement(id))?;
        let mut environment = MapSettlementEnvironment::new(&self.map, finder, &mut self.territory);
        let mut report = settlement.finish_turn(produced, &mut environment);
        self.finish_settlement_happiness(id, happiness, effective_tax_rate, &mut report);
        Ok(report)
    }
}
