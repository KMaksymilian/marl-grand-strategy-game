/// A balance of whole gold.
#[derive(Debug, Clone)]
pub struct GoldInventory {
    amount: u64,
}

impl GoldInventory {
    pub fn new(amount: u64) -> Self {
        GoldInventory { amount }
    }

    pub fn amount(&self) -> u64 {
        self.amount
    }

    /// Credits as much as fits in the balance and returns the credited amount.
    pub fn add(&mut self, amount: u64) -> u64 {
        self.credit(u128::from(amount))
    }

    pub(crate) fn credit(&mut self, amount: u128) -> u64 {
        let credited = amount.min(u128::from(u64::MAX - self.amount)) as u64;
        self.amount += credited;
        credited
    }

    pub fn consume(&mut self, amount: u64) -> bool {
        if self.amount < amount {
            return false;
        }
        self.amount -= amount;
        true
    }

    pub fn consume_available(&mut self) -> u64 {
        std::mem::take(&mut self.amount)
    }
}

impl Default for GoldInventory {
    fn default() -> Self {
        let amount: u64 = 0;
        GoldInventory::new(amount)
    }
}
