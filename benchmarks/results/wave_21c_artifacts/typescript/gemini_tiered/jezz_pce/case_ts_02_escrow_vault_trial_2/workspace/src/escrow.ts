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

function validateEscrowEvent(event: EscrowEvent): void {
  if (
    typeof event.eventId !== 'string' ||
    event.eventId.trim().length === 0 ||
    event.eventId.length > 128
  ) {
    throw new RangeError('eventId must be 1..128 non-whitespace chars');
  }
  if (typeof event.amountCents !== 'bigint' || event.amountCents < 0n) {
    throw new RangeError('amountCents must be a non-negative bigint');
  }
}

function applyFreezeOrUnfreeze(
  ledger: EscrowLedger,
  event: EscrowEvent,
): EscrowLedger {
  if (event.amountCents !== 0n) {
    throw new RangeError('freeze and unfreeze require amountCents === 0n');
  }
  if (ledger.state === 'closed') {
    throw new Error('cannot freeze or unfreeze a closed escrow');
  }
  const nextState: EscrowState =
    event.action === 'freeze' ? 'frozen' : 'funded';
  return {
    ...ledger,
    state: nextState,
    appliedEventIds: [...ledger.appliedEventIds, event.eventId],
  };
}

function applyPayout(
  ledger: EscrowLedger,
  event: EscrowEvent,
): EscrowLedger {
  if (ledger.state !== 'funded') {
    throw new Error(`cannot ${event.action} in ${ledger.state} state`);
  }
  if (event.amountCents < 1n || event.amountCents > ledger.heldCents) {
    throw new RangeError('amountCents must satisfy 1n <= amountCents <= heldCents');
  }
  const nextHeldCents: bigint = ledger.heldCents - event.amountCents;
  const nextReleasedCents: bigint =
    event.action === 'release'
      ? ledger.releasedCents + event.amountCents
      : ledger.releasedCents;
  const nextRefundedCents: bigint =
    event.action === 'refund'
      ? ledger.refundedCents + event.amountCents
      : ledger.refundedCents;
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

export function applyEscrowEvent(
  ledger: EscrowLedger,
  event: EscrowEvent,
): EscrowLedger {
  validateEscrowEvent(event);
  if (ledger.appliedEventIds.includes(event.eventId)) {
    return ledger;
  }
  switch (event.action) {
    case 'freeze':
    case 'unfreeze':
      return applyFreezeOrUnfreeze(ledger, event);
    case 'release':
    case 'refund':
      return applyPayout(ledger, event);
    default:
      throw new RangeError('unsupported escrow action');
  }
}
