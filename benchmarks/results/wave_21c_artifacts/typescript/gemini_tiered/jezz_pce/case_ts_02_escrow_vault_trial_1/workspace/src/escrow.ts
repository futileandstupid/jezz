/**
 * Immutable escrow ledger state machine type contracts and transitions.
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

function validateEventId(eventId: string): void {
  if (eventId.trim().length === 0 || eventId.length > 128) {
    throw new RangeError('eventId must be 1..128 non-whitespace chars');
  }
}

function validateLedgerInvariants(ledger: EscrowLedger): void {
  if (
    ledger.principalCents <= 0n ||
    ledger.heldCents < 0n ||
    ledger.releasedCents < 0n ||
    ledger.refundedCents < 0n
  ) {
    throw new RangeError('ledger cent balances must be valid');
  }
  if (ledger.heldCents + ledger.releasedCents + ledger.refundedCents !== ledger.principalCents) {
    throw new Error('ledger conservation invariant violated');
  }
  if ((ledger.state === 'closed') !== (ledger.heldCents === 0n)) {
    throw new Error('ledger closed state invariant violated');
  }
}

function applyFreezeTransition(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger {
  if (event.amountCents !== 0n) {
    throw new RangeError('freeze and unfreeze events require amountCents === 0n');
  }
  const expectedState: EscrowState = event.action === 'freeze' ? 'funded' : 'frozen';
  if (ledger.state !== expectedState) {
    throw new Error(`cannot ${event.action} escrow in state '${ledger.state}'`);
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
    throw new Error(`cannot ${event.action} escrow in state '${ledger.state}'`);
  }
  if (event.amountCents < 1n || event.amountCents > ledger.heldCents) {
    throw new RangeError('payout amountCents must be between 1n and heldCents');
  }
  const nextHeldCents: bigint = ledger.heldCents - event.amountCents;
  const nextReleasedCents: bigint =
    event.action === 'release' ? ledger.releasedCents + event.amountCents : ledger.releasedCents;
  const nextRefundedCents: bigint =
    event.action === 'refund' ? ledger.refundedCents + event.amountCents : ledger.refundedCents;
  const nextState: EscrowState = nextHeldCents === 0n ? 'closed' : 'funded';
  return {
    principalCents: ledger.principalCents,
    heldCents: nextHeldCents,
    releasedCents: nextReleasedCents,
    refundedCents: nextRefundedCents,
    state: nextState,
    appliedEventIds: [...ledger.appliedEventIds, event.eventId],
  };
}

export function openEscrow(principalCents: bigint): EscrowLedger {
  if (principalCents <= 0n) {
    throw new RangeError('principalCents must be positive');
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
  validateEventId(event.eventId);
  if (ledger.appliedEventIds.includes(event.eventId)) {
    return ledger;
  }
  switch (event.action) {
    case 'freeze':
    case 'unfreeze':
      return applyFreezeTransition(ledger, event);
    case 'release':
    case 'refund':
      return applyPayoutTransition(ledger, event);
  }
}
