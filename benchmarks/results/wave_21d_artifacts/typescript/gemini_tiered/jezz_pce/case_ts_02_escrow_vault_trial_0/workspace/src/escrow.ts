/**
 * Immutable escrow ledger state machine contracts.
 *
 * Invariants:
 * - heldCents + releasedCents + refundedCents === principalCents
 * - (state === 'closed') === (heldCents === 0n)
 * - Duplicate eventIds are idempotent across all ledger states.
 */

export type EscrowState = 'funded' | 'frozen' | 'closed';

export type ActionKind = 'release' | 'refund' | 'freeze' | 'unfreeze';

export interface EscrowEvent {
  readonly eventId: string;
  readonly action: ActionKind;
  readonly amountCents: bigint;
}

export interface EscrowLedger {
  readonly principalCents: bigint;
  readonly heldCents: bigint;
  readonly releasedCents: bigint;
  readonly refundedCents: bigint;
  readonly state: EscrowState;
  readonly appliedEventIds: readonly string[];
}

function validateLedger(ledger: EscrowLedger): void {
  if (typeof ledger.principalCents !== 'bigint' || ledger.principalCents <= 0n) {
    throw new RangeError('principalCents must be a positive bigint');
  }
  if (
    typeof ledger.heldCents !== 'bigint' ||
    typeof ledger.releasedCents !== 'bigint' ||
    typeof ledger.refundedCents !== 'bigint'
  ) {
    throw new TypeError('ledger balances must be bigints');
  }
  if (ledger.heldCents < 0n || ledger.releasedCents < 0n || ledger.refundedCents < 0n) {
    throw new RangeError('ledger balances must be non-negative');
  }
  const total: bigint = ledger.heldCents + ledger.releasedCents + ledger.refundedCents;
  if (total !== ledger.principalCents) {
    throw new RangeError('ledger balances must conserve principalCents');
  }
  if ((ledger.state === 'closed') !== (ledger.heldCents === 0n)) {
    throw new RangeError('ledger closed state must match zero heldCents');
  }
  if (!Array.isArray(ledger.appliedEventIds)) {
    throw new TypeError('appliedEventIds must be an array');
  }
}

function validateEvent(event: EscrowEvent): void {
  if (typeof event.eventId !== 'string' || event.eventId.trim().length === 0 || event.eventId.length > 128) {
    throw new RangeError('eventId must be 1..128 non-whitespace chars');
  }
  if (typeof event.amountCents !== 'bigint' || event.amountCents < 0n) {
    throw new RangeError('amountCents must be a non-negative bigint');
  }
}

function applyFreeze(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger {
  if (event.amountCents !== 0n) {
    throw new RangeError('freeze requires amountCents === 0n');
  }
  if (ledger.state !== 'funded') {
    throw new Error(`cannot freeze escrow in ${ledger.state} state`);
  }
  return {
    ...ledger,
    state: 'frozen',
    appliedEventIds: [...ledger.appliedEventIds, event.eventId],
  };
}

function applyUnfreeze(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger {
  if (event.amountCents !== 0n) {
    throw new RangeError('unfreeze requires amountCents === 0n');
  }
  if (ledger.state !== 'frozen') {
    throw new Error(`cannot unfreeze escrow in ${ledger.state} state`);
  }
  return {
    ...ledger,
    state: 'funded',
    appliedEventIds: [...ledger.appliedEventIds, event.eventId],
  };
}

function applyPayout(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger {
  if (ledger.state !== 'funded') {
    throw new Error(`cannot ${event.action} escrow in ${ledger.state} state`);
  }
  if (event.amountCents < 1n || event.amountCents > ledger.heldCents) {
    throw new RangeError('payout amountCents must be between 1n and heldCents');
  }
  const nextHeldCents: bigint = ledger.heldCents - event.amountCents;
  const nextState: EscrowState = nextHeldCents === 0n ? 'closed' : 'funded';
  const nextReleasedCents: bigint =
    event.action === 'release' ? ledger.releasedCents + event.amountCents : ledger.releasedCents;
  const nextRefundedCents: bigint =
    event.action === 'refund' ? ledger.refundedCents + event.amountCents : ledger.refundedCents;
  return {
    principalCents: ledger.principalCents,
    heldCents: nextHeldCents,
    releasedCents: nextReleasedCents,
    refundedCents: nextRefundedCents,
    state: nextState,
    appliedEventIds: [...ledger.appliedEventIds, event.eventId],
  };
}

/**
 * Opens a new immutable escrow ledger in the 'funded' state.
 */
export function openEscrow(principalCents: bigint): EscrowLedger {
  if (typeof principalCents !== 'bigint' || principalCents <= 0n) {
    throw new RangeError('principalCents must be a positive bigint');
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
 * Applies an escrow event to a ledger, returning a new immutable ledger.
 */
export function applyEscrowEvent(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger {
  validateLedger(ledger);
  validateEvent(event);
  if (ledger.appliedEventIds.includes(event.eventId)) {
    return ledger;
  }
  switch (event.action) {
    case 'freeze':
      return applyFreeze(ledger, event);
    case 'unfreeze':
      return applyUnfreeze(ledger, event);
    case 'release':
    case 'refund':
      return applyPayout(ledger, event);
    default: {
      const exhaustiveCheck: never = event.action;
      throw new RangeError(`Unsupported action: ${String(exhaustiveCheck)}`);
    }
  }
}
