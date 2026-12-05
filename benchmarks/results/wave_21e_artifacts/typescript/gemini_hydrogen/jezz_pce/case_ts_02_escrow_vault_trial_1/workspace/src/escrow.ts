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
    throw new RangeError('principalCents must be > 0n');
  }
  if (ledger.heldCents < 0n || ledger.releasedCents < 0n || ledger.refundedCents < 0n) {
    throw new RangeError('ledger balances must be non-negative');
  }
  const totalCents: bigint = ledger.heldCents + ledger.releasedCents + ledger.refundedCents;
  if (totalCents !== ledger.principalCents) {
    throw new Error('ledger does not conserve principalCents');
  }
  if ((ledger.state === 'closed') !== (ledger.heldCents === 0n)) {
    throw new Error('closed state must match zero heldCents');
  }
}

function assertValidEventId(eventId: string): void {
  if (eventId.trim().length === 0 || eventId.length > 256) {
    throw new RangeError('eventId must be 1..256 non-whitespace characters');
  }
}

function applyFreezeOrUnfreeze(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger {
  if (event.amountCents !== 0n) {
    throw new RangeError('freeze and unfreeze require amountCents === 0n');
  }
  if (event.action === 'freeze') {
    if (ledger.state !== 'funded') {
      throw new Error('freeze requires funded state');
    }
    return {
      ...ledger,
      state: 'frozen',
      appliedEventIds: [...ledger.appliedEventIds, event.eventId],
    };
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
    throw new Error('payout requires funded state');
  }
  if (event.amountCents < 1n || event.amountCents > ledger.heldCents) {
    throw new RangeError('payout amountCents must satisfy 1n <= amountCents <= heldCents');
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
  assertValidLedger(ledger);
  assertValidEventId(event.eventId);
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
  }
}
