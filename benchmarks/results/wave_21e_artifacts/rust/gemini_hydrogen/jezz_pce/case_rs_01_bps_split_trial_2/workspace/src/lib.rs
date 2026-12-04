//! Basis-point fee deduction and pro-rata split domain contracts.

const BPS_DENOMINATOR: i128 = 10_000;

/// Fee schedule tier expressed in basis points (1 bps = 0.01%).
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum FeeTier {
    /// Retail tier (35 bps).
    Retail,
    /// Plus tier (20 bps).
    Plus,
    /// Prime tier (10 bps).
    Prime,
    /// Sovereign tier (3 bps).
    Sovereign,
    /// Internal tier (0 bps).
    Internal,
}

/// Resulting fee deduction, net amount, and pro-rata share allocations in cents.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SplitAllocation {
    /// Deducted fee in cents.
    pub fee_cents: i128,
    /// Remaining net amount after fee deduction in cents.
    pub net_cents: i128,
    /// Pro-rata share allocations in cents summing to `net_cents`.
    pub shares_cents: Vec<i128>,
}

/// Domain errors returned by basis-point split allocation.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum SplitError {
    /// Gross amount is negative.
    NegativeGross(i128),
    /// Weight slice is empty.
    EmptyWeights,
    /// A weight entry is zero or negative.
    NonPositiveWeight {
        /// Zero-based index of the invalid weight.
        index: usize,
        /// Invalid weight value.
        weight: i128,
    },
    /// Intermediate integer arithmetic overflowed `i128`.
    ArithmeticOverflow,
}

fn tier_bps(tier: FeeTier) -> i128 {
    match tier {
        FeeTier::Retail => 35,
        FeeTier::Plus => 20,
        FeeTier::Prime => 10,
        FeeTier::Sovereign => 3,
        FeeTier::Internal => 0,
    }
}

fn sum_positive_weights(weights: &[i128]) -> Result<i128, SplitError> {
    let mut total_weight: i128 = 0;
    for (index, &weight) in weights.iter().enumerate() {
        if weight <= 0 {
            return Err(SplitError::NonPositiveWeight { index, weight });
        }
        total_weight = total_weight
            .checked_add(weight)
            .ok_or(SplitError::ArithmeticOverflow)?;
    }
    if total_weight == 0 {
        return Err(SplitError::ArithmeticOverflow);
    }
    Ok(total_weight)
}

fn compute_fee_cents(gross_cents: i128, bps: i128) -> Result<i128, SplitError> {
    let fee_numerator = gross_cents
        .checked_mul(bps)
        .ok_or(SplitError::ArithmeticOverflow)?;
    fee_numerator
        .checked_div(BPS_DENOMINATOR)
        .ok_or(SplitError::ArithmeticOverflow)
}

fn distribute_net_cents(
    net_cents: i128,
    weights: &[i128],
    total_weight: i128,
) -> Result<Vec<i128>, SplitError> {
    if total_weight == 0 {
        return Err(SplitError::ArithmeticOverflow);
    }
    let mut shares_cents = Vec::with_capacity(weights.len());
    let mut allocated_sum: i128 = 0;
    for &weight in weights {
        let weighted_net = net_cents
            .checked_mul(weight)
            .ok_or(SplitError::ArithmeticOverflow)?;
        let base = weighted_net
            .checked_div(total_weight)
            .ok_or(SplitError::ArithmeticOverflow)?;
        shares_cents.push(base);
        allocated_sum = allocated_sum
            .checked_add(base)
            .ok_or(SplitError::ArithmeticOverflow)?;
    }
    let mut remaining = net_cents
        .checked_sub(allocated_sum)
        .ok_or(SplitError::ArithmeticOverflow)?;
    for share in &mut shares_cents {
        if remaining <= 0 {
            break;
        }
        *share = share
            .checked_add(1)
            .ok_or(SplitError::ArithmeticOverflow)?;
        remaining -= 1;
    }
    Ok(shares_cents)
}

/// Deducts a basis-point fee from `gross_cents` and allocates the net amount pro-rata across `weights`.
pub fn allocate_bps_split(
    gross_cents: i128,
    tier: FeeTier,
    weights: &[i128],
) -> Result<SplitAllocation, SplitError> {
    if gross_cents < 0 {
        return Err(SplitError::NegativeGross(gross_cents));
    }
    if weights.is_empty() {
        return Err(SplitError::EmptyWeights);
    }
    let bps = tier_bps(tier);
    let total_weight = sum_positive_weights(weights)?;
    let fee_cents = compute_fee_cents(gross_cents, bps)?;
    let net_cents = gross_cents
        .checked_sub(fee_cents)
        .ok_or(SplitError::ArithmeticOverflow)?;
    let shares_cents = distribute_net_cents(net_cents, weights, total_weight)?;
    Ok(SplitAllocation {
        fee_cents,
        net_cents,
        shares_cents,
    })
}
