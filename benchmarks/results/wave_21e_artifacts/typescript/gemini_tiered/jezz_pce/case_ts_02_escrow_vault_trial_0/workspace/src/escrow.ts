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

function assertValidLedger(ledger: EscrowLedger): void {
  if (ledger.principalCents <= 0n) {
    throw new RangeError('principalCents must be a positive bigint');
  }
  if (ledger.heldCents < 0n || ledger.releasedCents < 0n || ledger.refundedCents < 0n) {
    throw new RangeError('ledger balances must be non-negative');
  }
  const total: bigint = ledger.heldCents + ledger.releasedCents + ledger.refundedCents;
  if (total !== ledger.principalCents) {
    throw new Error('ledger does not conserve principalCents');
  }
  if ((ledger.state === 'closed') !== (ledger.heldCents === 0n)) {
    throw new Error('ledger closed state invariant violated');
  }
}

function assertValidEvent(event: EscrowEvent): void {
  if (event.eventId.trim().length === 0 || event.eventId.length > 128) {
    throw new RangeError('eventId must be 1..128 chars');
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
    throw new Error('freeze requires funded state');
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
    throw new Error('unfreeze requires frozen state');
  }
  return {
    ...ledger,
    state: 'funded',
    appliedEventIds: [...ledger.appliedEventIds, event.eventId],
  };
}

function applyPayout(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger {
  if (ledger.state !== 'funded') {
    throw new Error(`${event.action} requires funded state`);
  }
  if (event.amountCents < 1n || event.amountCents > ledger.heldCents) {
    throw new RangeError('payout amountCents must be between 1n and heldCents');
  }
  const nextHeld: bigint = ledger.heldCents - event.amountCents;
  const nextState: EscrowState = nextHeld === 0n ? 'closed' : 'funded';
  const releasedCents: bigint =
    event.action === 'release' ? ledger.releasedCents + event.amountCents : ledger.releasedCents;
  const refundedCents: bigint =
    event.action === 'refund' ? ledger.refundedCents + event.amountCents : ledger.refundedCents;
  return {
    principalCents: ledger.principalCents,
    heldCents: nextHeld,
    releasedCents,
    refundedCents,
    state: nextState,
    appliedEventIds: [...ledger.appliedEventIds, event.eventId],
  };
}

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

export function applyEscrowEvent(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger {
  assertValidLedger(ledger);
  assertValidEvent(event);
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
  }
}
