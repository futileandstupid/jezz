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

function applyStateToggle(
  ledger: EscrowLedger,
  event: EscrowEvent,
  requiredState: EscrowState,
  targetState: EscrowState,
  nextEventIds: readonly string[],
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
    appliedEventIds: nextEventIds,
  };
}

function applyPayout(
  ledger: EscrowLedger,
  event: EscrowEvent,
  nextEventIds: readonly string[],
): EscrowLedger {
  if (ledger.state !== 'funded') {
    throw new Error(`Cannot ${event.action} in state ${ledger.state}`);
  }
  if (event.amountCents < 1n || event.amountCents > ledger.heldCents) {
    throw new RangeError('amountCents must be between 1n and heldCents');
  }
  const nextHeld: bigint = ledger.heldCents - event.amountCents;
  const nextState: EscrowState = nextHeld === 0n ? 'closed' : 'funded';
  const nextReleased: bigint =
    event.action === 'release' ? ledger.releasedCents + event.amountCents : ledger.releasedCents;
  const nextRefunded: bigint =
    event.action === 'refund' ? ledger.refundedCents + event.amountCents : ledger.refundedCents;
  return {
    principalCents: ledger.principalCents,
    heldCents: nextHeld,
    releasedCents: nextReleased,
    refundedCents: nextRefunded,
    state: nextState,
    appliedEventIds: nextEventIds,
  };
}

export function applyEscrowEvent(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger {
  if (event.eventId.trim().length === 0 || event.eventId.length > 128) {
    throw new RangeError('eventId must be 1..128 non-whitespace chars');
  }
  if (ledger.appliedEventIds.includes(event.eventId)) {
    return ledger;
  }
  const nextEventIds: readonly string[] = [...ledger.appliedEventIds, event.eventId];
  switch (event.action) {
    case 'freeze':
      return applyStateToggle(ledger, event, 'funded', 'frozen', nextEventIds);
    case 'unfreeze':
      return applyStateToggle(ledger, event, 'frozen', 'funded', nextEventIds);
    case 'release':
    case 'refund':
      return applyPayout(ledger, event, nextEventIds);
  }
}
