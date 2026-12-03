use crate::{
    economy::{
        gold_inventory::GoldInventory, inventory::ResourceInventory, resources::ResourceType,
    },
    trade::book::TradeBook,
};
use std::collections::HashMap;

/// Reserves materials and gold for a local trade book.
pub struct TradeAllocationEngine;
impl TradeAllocationEngine {
    pub(crate) fn reserve(
        book: &mut TradeBook,
        gold_inventory: &mut GoldInventory,
        inventory: &mut ResourceInventory,
    ) {
        let demands = book.calculate_demand();
        Self::execute(book, gold_inventory, inventory, demands);
    }

    pub fn execute(
        book: &mut TradeBook,
        gold_inventory: &mut GoldInventory,
        inventory: &mut ResourceInventory,
        demands: (HashMap<ResourceType, u32>, u64),
    ) {
        let (resource_demands, gold_demand) = demands;

        for (res_type, amount) in resource_demands {
            if !inventory.consume(res_type.clone(), amount) {
                let available_units = inventory.consume_available(res_type.clone());
                book.update_sell_resource_amount(res_type, available_units);
            }
        }

        Self::execute_gold_allocation(book, gold_inventory, gold_demand);
    }

    fn execute_gold_allocation(
        book: &mut TradeBook,
        gold_inventory: &mut GoldInventory,
        gold_demand: u64,
    ) {
        if !gold_inventory.consume(gold_demand) {
            let gold_amount: u64 = gold_inventory.consume_available();
            book.add_gold_amount(gold_amount);
        } else {
            book.add_gold_amount(gold_demand);
        }
    }
}
