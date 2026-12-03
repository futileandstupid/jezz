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
  if (typeof eventId !== 'string' || eventId.trim().length === 0 || eventId.length > 128) {
    throw new RangeError('eventId must be 1..128 non-whitespace chars');
  }
}

function applyFreezeAction(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger {
  if (event.amountCents !== 0n) {
    throw new RangeError('freeze/unfreeze require amountCents === 0n');
  }
  if (ledger.state === 'closed') {
    throw new Error('cannot freeze or unfreeze a closed escrow');
  }
  const nextState: EscrowState = event.action === 'freeze' ? 'frozen' : 'funded';
  return {
    principalCents: ledger.principalCents,
    heldCents: ledger.heldCents,
    releasedCents: ledger.releasedCents,
    refundedCents: ledger.refundedCents,
    state: nextState,
    appliedEventIds: [...ledger.appliedEventIds, event.eventId],
  };
}

function applyPayoutAction(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger {
  if (ledger.state !== 'funded') {
    throw new Error('release/refund require funded state');
  }
  if (event.amountCents < 1n || event.amountCents > ledger.heldCents) {
    throw new RangeError('amountCents must be between 1n and heldCents');
  }
  const nextHeld: bigint = ledger.heldCents - event.amountCents;
  const nextReleased: bigint = event.action === 'release'
    ? ledger.releasedCents + event.amountCents
    : ledger.releasedCents;
  const nextRefunded: bigint = event.action === 'refund'
    ? ledger.refundedCents + event.amountCents
    : ledger.refundedCents;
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
  validateEventId(event.eventId);
  if (ledger.appliedEventIds.includes(event.eventId)) {
    return ledger;
  }
  if (event.action === 'freeze' || event.action === 'unfreeze') {
    return applyFreezeAction(ledger, event);
  }
  if (event.action === 'release' || event.action === 'refund') {
    return applyPayoutAction(ledger, event);
  }
  throw new RangeError('unsupported escrow action');
}
