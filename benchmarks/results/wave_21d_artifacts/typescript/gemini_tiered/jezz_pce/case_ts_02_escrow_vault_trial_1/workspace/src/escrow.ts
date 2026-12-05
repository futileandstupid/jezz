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

function assertEventId(eventId: string): void {
  if (eventId.trim().length === 0 || eventId.length > 128) {
    throw new RangeError('eventId must be 1..128 non-whitespace chars');
  }
}

function assertLedgerInvariants(ledger: EscrowLedger): void {
  if (
    ledger.principalCents <= 0n ||
    ledger.heldCents < 0n ||
    ledger.releasedCents < 0n ||
    ledger.refundedCents < 0n
  ) {
    throw new RangeError('ledger amounts must be valid non-negative cents with positive principal');
  }
  if (ledger.heldCents + ledger.releasedCents + ledger.refundedCents !== ledger.principalCents) {
    throw new Error('ledger violates principal conservation');
  }
  if ((ledger.state === 'closed') !== (ledger.heldCents === 0n)) {
    throw new Error('ledger closed state must match zero heldCents');
  }
}

function applyControlEvent(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger {
  if (event.amountCents !== 0n) {
    throw new RangeError(`${event.action} requires amountCents === 0n`);
  }
  if (event.action === 'freeze') {
    if (ledger.state !== 'funded') {
      throw new Error(`cannot freeze escrow in ${ledger.state} state`);
    }
    return {
      ...ledger,
      state: 'frozen',
      appliedEventIds: [...ledger.appliedEventIds, event.eventId],
    };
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

function applyPayoutEvent(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger {
  if (ledger.state !== 'funded') {
    throw new Error(`cannot ${event.action} in ${ledger.state} state`);
  }
  if (event.amountCents < 1n || event.amountCents > ledger.heldCents) {
    throw new RangeError(`${event.action} amountCents must satisfy 1n <= amountCents <= heldCents`);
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
  assertEventId(event.eventId);
  assertLedgerInvariants(ledger);
  if (ledger.appliedEventIds.includes(event.eventId)) {
    return ledger;
  }
  if (event.action === 'freeze' || event.action === 'unfreeze') {
    return applyControlEvent(ledger, event);
  }
  return applyPayoutEvent(ledger, event);
}
