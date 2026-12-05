/** Lifecycle state of an escrow ledger. */
export type EscrowState = 'funded' | 'frozen' | 'closed';

/** Supported state-transition actions for an escrow event. */
export type ActionKind = 'release' | 'refund' | 'freeze' | 'unfreeze';

/** Immutable event applied to an escrow ledger. */
export interface EscrowEvent {
  readonly eventId: string;
  readonly action: ActionKind;
  readonly amountCents: bigint;
}

/** Immutable snapshot of an escrow ledger and its applied event history. */
export interface EscrowLedger {
  readonly principalCents: bigint;
  readonly heldCents: bigint;
  readonly releasedCents: bigint;
  readonly refundedCents: bigint;
  readonly state: EscrowState;
  readonly appliedEventIds: readonly string[];
}

const MAX_EVENT_ID_LENGTH: number = 128;

function validateEvent(event: EscrowEvent): void {
  if (typeof event.eventId !== 'string' || event.eventId.trim().length === 0 || event.eventId.length > MAX_EVENT_ID_LENGTH) {
    throw new RangeError('eventId must be 1..128 non-whitespace characters');
  }
  if (typeof event.amountCents !== 'bigint') {
    throw new RangeError('amountCents must be a bigint');
  }
}

function applyPayout(ledger: EscrowLedger, event: EscrowEvent, isRelease: boolean): EscrowLedger {
  if (ledger.state !== 'funded') {
    throw new Error(`cannot ${event.action} in ${ledger.state} state`);
  }
  if (event.amountCents < 1n || event.amountCents > ledger.heldCents) {
    throw new RangeError('amountCents must satisfy 1n <= amountCents <= heldCents');
  }
  const nextHeld: bigint = ledger.heldCents - event.amountCents;
  const nextState: EscrowState = nextHeld === 0n ? 'closed' : 'funded';
  return {
    principalCents: ledger.principalCents,
    heldCents: nextHeld,
    releasedCents: isRelease ? ledger.releasedCents + event.amountCents : ledger.releasedCents,
    refundedCents: isRelease ? ledger.refundedCents : ledger.refundedCents + event.amountCents,
    state: nextState,
    appliedEventIds: [...ledger.appliedEventIds, event.eventId],
  };
}

function applyFreezeToggle(ledger: EscrowLedger, event: EscrowEvent, freeze: boolean): EscrowLedger {
  if (event.amountCents !== 0n) {
    throw new RangeError(`${event.action} requires amountCents === 0n`);
  }
  const requiredState: EscrowState = freeze ? 'funded' : 'frozen';
  if (ledger.state !== requiredState) {
    throw new Error(`${event.action} requires ${requiredState} state`);
  }
  return {
    principalCents: ledger.principalCents,
    heldCents: ledger.heldCents,
    releasedCents: ledger.releasedCents,
    refundedCents: ledger.refundedCents,
    state: freeze ? 'frozen' : 'funded',
    appliedEventIds: [...ledger.appliedEventIds, event.eventId],
  };
}

/** Opens a new funded escrow ledger with a strictly positive principal. */
export function openEscrow(principalCents: bigint): EscrowLedger {
  if (typeof principalCents !== 'bigint' || principalCents <= 0n) {
    throw new RangeError('principalCents must be > 0n');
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

/** Applies an escrow event immutably with idempotent replay by eventId. */
export function applyEscrowEvent(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger {
  validateEvent(event);
  if (ledger.appliedEventIds.includes(event.eventId)) {
    return ledger;
  }
  switch (event.action) {
    case 'release':
      return applyPayout(ledger, event, true);
    case 'refund':
      return applyPayout(ledger, event, false);
    case 'freeze':
      return applyFreezeToggle(ledger, event, true);
    case 'unfreeze':
      return applyFreezeToggle(ledger, event, false);
    default:
      throw new RangeError('unsupported escrow action');
  }
}
