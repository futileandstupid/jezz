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

function validateEventInput(event: EscrowEvent): void {
  if (typeof event.eventId !== 'string' || event.eventId.trim().length === 0 || event.eventId.length > 128) {
    throw new RangeError('eventId must be 1..128 non-whitespace chars');
  }
  if (typeof event.amountCents !== 'bigint' || event.amountCents < 0n) {
    throw new RangeError('amountCents must be a non-negative bigint');
  }
}

function validateLedgerInput(ledger: EscrowLedger): void {
  if (!Array.isArray(ledger.appliedEventIds)) {
    throw new TypeError('appliedEventIds must be an array');
  }
  if (typeof ledger.principalCents !== 'bigint' || ledger.principalCents <= 0n) {
    throw new RangeError('principalCents must be a positive bigint');
  }
}

function applyFreezeTransition(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger {
  if (event.amountCents !== 0n) {
    throw new RangeError('freeze and unfreeze require amountCents === 0n');
  }
  const expectedState: EscrowState = event.action === 'freeze' ? 'funded' : 'frozen';
  if (ledger.state !== expectedState) {
    throw new Error(`${event.action} requires ${expectedState} state`);
  }
  const nextState: EscrowState = event.action === 'freeze' ? 'frozen' : 'funded';
  return {
    ...ledger,
    state: nextState,
    appliedEventIds: [...ledger.appliedEventIds, event.eventId],
  };
}

function applyPayoutTransition(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger {
  if (ledger.state !== 'funded') {
    throw new Error(`${event.action} requires funded state`);
  }
  if (event.amountCents < 1n || event.amountCents > ledger.heldCents) {
    throw new RangeError('payout amountCents must satisfy 1n <= amountCents <= heldCents');
  }
  const nextHeld: bigint = ledger.heldCents - event.amountCents;
  const nextReleased: bigint = event.action === 'release' ? ledger.releasedCents + event.amountCents : ledger.releasedCents;
  const nextRefunded: bigint = event.action === 'refund' ? ledger.refundedCents + event.amountCents : ledger.refundedCents;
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
  validateLedgerInput(ledger);
  validateEventInput(event);
  if (ledger.appliedEventIds.includes(event.eventId)) {
    return ledger;
  }
  if (event.action === 'freeze' || event.action === 'unfreeze') {
    return applyFreezeTransition(ledger, event);
  }
  if (event.action === 'release' || event.action === 'refund') {
    return applyPayoutTransition(ledger, event);
  }
  throw new RangeError(`unsupported action: ${String(event.action)}`);
}
