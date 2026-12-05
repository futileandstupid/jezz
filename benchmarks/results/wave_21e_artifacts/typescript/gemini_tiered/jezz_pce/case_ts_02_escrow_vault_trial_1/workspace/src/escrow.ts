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

const MAX_EVENT_ID_LENGTH = 128;

function validateEvent(event: EscrowEvent): void {
  if (typeof event.eventId !== 'string' || event.eventId.trim().length === 0 || event.eventId.length > MAX_EVENT_ID_LENGTH) {
    throw new RangeError('eventId must be a non-empty string up to 128 characters');
  }
  if (typeof event.amountCents !== 'bigint' || event.amountCents < 0n) {
    throw new RangeError('amountCents must be a non-negative bigint');
  }
}

function validateLedger(ledger: EscrowLedger): void {
  if (typeof ledger.principalCents !== 'bigint' || ledger.principalCents <= 0n) {
    throw new RangeError('principalCents must be a positive bigint');
  }
  if (ledger.heldCents < 0n || ledger.releasedCents < 0n || ledger.refundedCents < 0n) {
    throw new RangeError('ledger balances must be non-negative');
  }
  if (ledger.heldCents + ledger.releasedCents + ledger.refundedCents !== ledger.principalCents) {
    throw new Error('ledger does not conserve principalCents');
  }
  if ((ledger.state === 'closed') !== (ledger.heldCents === 0n)) {
    throw new Error('closed state must match zero heldCents');
  }
  if (!Array.isArray(ledger.appliedEventIds)) {
    throw new TypeError('appliedEventIds must be an array');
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
    throw new Error(`payout action '${event.action}' requires funded state`);
  }
  if (event.amountCents < 1n || event.amountCents > ledger.heldCents) {
    throw new RangeError('payout amountCents must satisfy 1n <= amountCents <= heldCents');
  }
  const nextHeld: bigint = ledger.heldCents - event.amountCents;
  const nextState: EscrowState = nextHeld === 0n ? 'closed' : 'funded';
  const nextReleased: bigint = event.action === 'release' ? ledger.releasedCents + event.amountCents : ledger.releasedCents;
  const nextRefunded: bigint = event.action === 'refund' ? ledger.refundedCents + event.amountCents : ledger.refundedCents;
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
      const exhaustive: never = event.action;
      throw new RangeError(`unsupported action: ${String(exhaustive)}`);
    }
  }
}
