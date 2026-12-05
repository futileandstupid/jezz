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

function validateLedgerInvariants(ledger: EscrowLedger): void {
  if (
    ledger.principalCents <= 0n ||
    ledger.heldCents < 0n ||
    ledger.releasedCents < 0n ||
    ledger.refundedCents < 0n
  ) {
    throw new RangeError('ledger balances must be non-negative with positive principal');
  }
  const total: bigint = ledger.heldCents + ledger.releasedCents + ledger.refundedCents;
  if (total !== ledger.principalCents) {
    throw new RangeError('ledger balances must conserve principalCents');
  }
  if ((ledger.state === 'closed') !== (ledger.heldCents === 0n)) {
    throw new RangeError('closed state must match zero heldCents');
  }
}

function validateEventInput(event: EscrowEvent): void {
  if (event.eventId.trim().length === 0 || event.eventId.length > 128) {
    throw new RangeError('eventId must be 1..128 non-whitespace chars');
  }
  if (event.amountCents < 0n) {
    throw new RangeError('amountCents must be non-negative');
  }
}

function applyFreezeTransition(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger {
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

function applyUnfreezeTransition(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger {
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

function applyPayoutTransition(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger {
  if (ledger.state !== 'funded') {
    throw new Error('payout requires funded state');
  }
  if (event.amountCents < 1n || event.amountCents > ledger.heldCents) {
    throw new RangeError('payout amountCents must be within 1n..heldCents');
  }
  const nextHeldCents: bigint = ledger.heldCents - event.amountCents;
  const nextState: EscrowState = nextHeldCents === 0n ? 'closed' : 'funded';
  const releasedCents: bigint =
    event.action === 'release' ? ledger.releasedCents + event.amountCents : ledger.releasedCents;
  const refundedCents: bigint =
    event.action === 'refund' ? ledger.refundedCents + event.amountCents : ledger.refundedCents;
  return {
    principalCents: ledger.principalCents,
    heldCents: nextHeldCents,
    releasedCents,
    refundedCents,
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
  validateLedgerInvariants(ledger);
  validateEventInput(event);
  if (ledger.appliedEventIds.includes(event.eventId)) {
    return ledger;
  }
  switch (event.action) {
    case 'freeze':
      return applyFreezeTransition(ledger, event);
    case 'unfreeze':
      return applyUnfreezeTransition(ledger, event);
    case 'release':
    case 'refund':
      return applyPayoutTransition(ledger, event);
  }
}
