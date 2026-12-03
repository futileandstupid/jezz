/**
 * Lifecycle state of an immutable escrow ledger.
 */
export type EscrowState = 'funded' | 'frozen' | 'closed';

/**
 * Supported state-transition actions for an escrow ledger.
 */
export type ActionKind = 'release' | 'refund' | 'freeze' | 'unfreeze';

/**
 * Immutable event applied to an escrow ledger.
 */
export interface EscrowEvent {
  readonly eventId: string;
  readonly action: ActionKind;
  readonly amountCents: bigint;
}

/**
 * Immutable snapshot of an escrow ledger's balances and applied events.
 */
export interface EscrowLedger {
  readonly principalCents: bigint;
  readonly heldCents: bigint;
  readonly releasedCents: bigint;
  readonly refundedCents: bigint;
  readonly state: EscrowState;
  readonly appliedEventIds: readonly string[];
}

function validateEventInput(ledger: EscrowLedger, event: EscrowEvent): void {
  if (!Array.isArray(ledger.appliedEventIds)) {
    throw new TypeError('appliedEventIds must be an array');
  }
  if (typeof event.eventId !== 'string' || event.eventId.trim().length === 0 || event.eventId.length > 256) {
    throw new RangeError('eventId must be a non-empty string up to 256 chars');
  }
  if (typeof event.amountCents !== 'bigint') {
    throw new TypeError('amountCents must be a bigint');
  }
}

function applyPayout(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger {
  if (ledger.state !== 'funded') {
    throw new Error(`Cannot ${event.action} when escrow state is ${ledger.state}`);
  }
  if (event.amountCents < 1n || event.amountCents > ledger.heldCents) {
    throw new RangeError('Payout amountCents must satisfy 1n <= amountCents <= heldCents');
  }
  const nextHeld: bigint = ledger.heldCents - event.amountCents;
  const nextReleased: bigint =
    event.action === 'release' ? ledger.releasedCents + event.amountCents : ledger.releasedCents;
  const nextRefunded: bigint =
    event.action === 'refund' ? ledger.refundedCents + event.amountCents : ledger.refundedCents;
  const nextState: EscrowState = nextHeld === 0n ? 'closed' : 'funded';
  return {
    principalCents: ledger.principalCents,
    heldCents: nextHeld,
    releasedCents: nextReleased,
    refundedCents: nextRefunded,
    state: nextState,
    appliedEventIds: [...ledger.appliedEventIds, event.eventId],
  };
}

function applyFreezeTransition(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger {
  if (event.amountCents !== 0n) {
    throw new RangeError(`${event.action} requires amountCents === 0n`);
  }
  if (event.action === 'freeze') {
    if (ledger.state !== 'funded') {
      throw new Error(`Cannot freeze when escrow state is ${ledger.state}`);
    }
    return {
      ...ledger,
      state: 'frozen',
      appliedEventIds: [...ledger.appliedEventIds, event.eventId],
    };
  }
  if (ledger.state !== 'frozen') {
    throw new Error(`Cannot unfreeze when escrow state is ${ledger.state}`);
  }
  return {
    ...ledger,
    state: 'funded',
    appliedEventIds: [...ledger.appliedEventIds, event.eventId],
  };
}

/**
 * Opens a new funded immutable escrow ledger with a positive principal amount.
 */
export function openEscrow(principalCents: bigint): EscrowLedger {
  if (typeof principalCents !== 'bigint' || principalCents <= 0n) {
    throw new RangeError('principalCents must be a positive bigint (> 0n)');
  }
  return {
    principalCents,
    heldCents: principalCents,
    releasedCents: 0n,
    refundedCents: 0n,
    state: 'funded',
    appliedEventIds: [],
  };
}

/**
 * Applies an escrow event idempotently while enforcing state and balance invariants.
 */
export function applyEscrowEvent(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger {
  validateEventInput(ledger, event);
  if (ledger.appliedEventIds.includes(event.eventId)) {
    return ledger;
  }
  switch (event.action) {
    case 'release':
    case 'refund':
      return applyPayout(ledger, event);
    case 'freeze':
    case 'unfreeze':
      return applyFreezeTransition(ledger, event);
    default: {
      const exhaustive: never = event.action;
      throw new Error(`Unsupported action: ${String(exhaustive)}`);
    }
  }
}
