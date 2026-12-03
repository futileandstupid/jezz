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

function validateEvent(event: EscrowEvent): void {
  if (event.eventId.trim().length === 0 || event.eventId.length > 128) {
    throw new RangeError('eventId must be 1..128 non-whitespace chars');
  }
  if (typeof event.amountCents !== 'bigint') {
    throw new TypeError('amountCents must be a bigint');
  }
}

function applyFreezeTransition(
  ledger: EscrowLedger,
  event: EscrowEvent,
  targetState: 'frozen' | 'funded',
  requiredState: 'funded' | 'frozen',
): EscrowLedger {
  if (event.amountCents !== 0n) {
    throw new RangeError(`${event.action} requires amountCents === 0n`);
  }
  if (ledger.state !== requiredState) {
    throw new Error(`${event.action} requires ${requiredState} state`);
  }
  return {
    principalCents: ledger.principalCents,
    heldCents: ledger.heldCents,
    releasedCents: ledger.releasedCents,
    refundedCents: ledger.refundedCents,
    state: targetState,
    appliedEventIds: [...ledger.appliedEventIds, event.eventId],
  };
}

function applyPayoutTransition(
  ledger: EscrowLedger,
  event: EscrowEvent,
): EscrowLedger {
  if (ledger.state !== 'funded') {
    throw new Error(`${event.action} requires funded state`);
  }
  if (event.amountCents < 1n || event.amountCents > ledger.heldCents) {
    throw new RangeError('amountCents must be between 1n and heldCents');
  }
  const nextHeld: bigint = ledger.heldCents - event.amountCents;
  const nextState: EscrowState = nextHeld === 0n ? 'closed' : 'funded';
  const isRelease: boolean = event.action === 'release';
  return {
    principalCents: ledger.principalCents,
    heldCents: nextHeld,
    releasedCents: isRelease
      ? ledger.releasedCents + event.amountCents
      : ledger.releasedCents,
    refundedCents: isRelease
      ? ledger.refundedCents
      : ledger.refundedCents + event.amountCents,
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
  if (!Array.isArray(ledger.appliedEventIds)) {
    throw new TypeError('appliedEventIds must be an array');
  }
  validateEvent(event);
  if (ledger.appliedEventIds.includes(event.eventId)) {
    return ledger;
  }
  switch (event.action) {
    case 'freeze':
      return applyFreezeTransition(ledger, event, 'frozen', 'funded');
    case 'unfreeze':
      return applyFreezeTransition(ledger, event, 'funded', 'frozen');
    case 'release':
    case 'refund':
      return applyPayoutTransition(ledger, event);
    default:
      throw new RangeError('unsupported escrow action');
  }
}
