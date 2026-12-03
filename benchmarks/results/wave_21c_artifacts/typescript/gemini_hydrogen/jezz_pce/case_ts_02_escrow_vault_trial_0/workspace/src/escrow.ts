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
  if (ledger.principalCents <= 0n) {
    throw new RangeError('principalCents must be positive');
  }
  if (ledger.heldCents < 0n || ledger.releasedCents < 0n || ledger.refundedCents < 0n) {
    throw new RangeError('ledger balances must be non-negative');
  }
  if (ledger.heldCents + ledger.releasedCents + ledger.refundedCents !== ledger.principalCents) {
    throw new RangeError('ledger balances must conserve principalCents');
  }
}

function validateEvent(event: EscrowEvent): void {
  if (event.eventId.trim().length === 0 || event.eventId.length > 128) {
    throw new RangeError('eventId must be 1..128 non-whitespace chars');
  }
}

function applyFreezeOrUnfreeze(
  ledger: EscrowLedger,
  event: EscrowEvent,
  nextEventIds: readonly string[],
): EscrowLedger {
  if (event.amountCents !== 0n) {
    throw new RangeError(`${event.action} requires amountCents === 0n`);
  }
  const expectedState: EscrowState = event.action === 'freeze' ? 'funded' : 'frozen';
  const targetState: EscrowState = event.action === 'freeze' ? 'frozen' : 'funded';
  if (ledger.state !== expectedState) {
    throw new Error(`${event.action} requires ${expectedState} state`);
  }
  return {
    principalCents: ledger.principalCents,
    heldCents: ledger.heldCents,
    releasedCents: ledger.releasedCents,
    refundedCents: ledger.refundedCents,
    state: targetState,
    appliedEventIds: nextEventIds,
  };
}

function applyPayout(
  ledger: EscrowLedger,
  event: EscrowEvent,
  nextEventIds: readonly string[],
): EscrowLedger {
  if (ledger.state !== 'funded') {
    throw new Error(`${event.action} requires funded state`);
  }
  if (event.amountCents < 1n || event.amountCents > ledger.heldCents) {
    throw new RangeError('amountCents must satisfy 1n <= amountCents <= heldCents');
  }
  const nextHeld: bigint = ledger.heldCents - event.amountCents;
  const nextState: EscrowState = nextHeld === 0n ? 'closed' : 'funded';
  const nextReleased: bigint =
    event.action === 'release' ? ledger.releasedCents + event.amountCents : ledger.releasedCents;
  const nextRefunded: bigint =
    event.action === 'refund' ? ledger.refundedCents + event.amountCents : ledger.refundedCents;
  return {
    principalCents: ledger.principalCents,
    heldCents: nextHeld,
    releasedCents: nextReleased,
    refundedCents: nextRefunded,
    state: nextState,
    appliedEventIds: nextEventIds,
  };
}

export function openEscrow(principalCents: bigint): EscrowLedger {
  if (principalCents <= 0n) {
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

export function applyEscrowEvent(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger {
  validateLedger(ledger);
  validateEvent(event);
  if (ledger.appliedEventIds.includes(event.eventId)) {
    return ledger;
  }
  const nextEventIds: readonly string[] = [...ledger.appliedEventIds, event.eventId];
  if (event.action === 'freeze' || event.action === 'unfreeze') {
    return applyFreezeOrUnfreeze(ledger, event, nextEventIds);
  }
  return applyPayout(ledger, event, nextEventIds);
}
