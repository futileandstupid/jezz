#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum FeeTier {
    Retail,
    Plus,
    Prime,
    Sovereign,
    Internal,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SplitAllocation {
    pub fee_cents: i128,
    pub net_cents: i128,
    pub shares_cents: Vec<i128>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum SplitError {
    NegativeGrossCents,
    EmptyWeights,
    NonPositiveWeight,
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

pub fn allocate_bps_split(
    gross_cents: i128,
    tier: FeeTier,
    weights: &[i128],
) -> Result<SplitAllocation, SplitError> {
    if gross_cents < 0 {
        return Err(SplitError::NegativeGrossCents);
    }
    if weights.is_empty() {
        return Err(SplitError::EmptyWeights);
    }

    let mut total_weight: i128 = 0;
    for &w in weights {
        if w <= 0 {
            return Err(SplitError::NonPositiveWeight);
        }
        total_weight += w;
    }

    const BPS_DENOMINATOR: i128 = 10_000;
    let bps = tier_bps(tier);
    let fee_cents = (gross_cents * bps) / BPS_DENOMINATOR;
    let net_cents = gross_cents - fee_cents;

    let mut shares_cents = Vec::with_capacity(weights.len());
    let mut allocated_sum: i128 = 0;
    for &w in weights {
        let base = (net_cents * w) / total_weight;
        shares_cents.push(base);
        allocated_sum += base;
    }

    let rem = net_cents - allocated_sum;
    for share in shares_cents.iter_mut().take(rem as usize) {
        *share += 1;
    }

    Ok(SplitAllocation {
        fee_cents,
        net_cents,
        shares_cents,
    })
}
