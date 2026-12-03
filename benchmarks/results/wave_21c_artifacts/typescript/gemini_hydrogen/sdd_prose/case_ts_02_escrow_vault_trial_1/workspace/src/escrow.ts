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

type ActionHandler = (ledger: EscrowLedger, event: EscrowEvent) => EscrowLedger;

const ACTION_HANDLERS: Record<ActionKind, ActionHandler> = {
  freeze: (ledger: EscrowLedger, event: EscrowEvent): EscrowLedger =>
    applyStateTransition(ledger, event, 'funded', 'frozen'),
  unfreeze: (ledger: EscrowLedger, event: EscrowEvent): EscrowLedger =>
    applyStateTransition(ledger, event, 'frozen', 'funded'),
  release: (ledger: EscrowLedger, event: EscrowEvent): EscrowLedger =>
    applySettlement(ledger, event, 'release'),
  refund: (ledger: EscrowLedger, event: EscrowEvent): EscrowLedger =>
    applySettlement(ledger, event, 'refund'),
};

/**
 * Initializes a new funded escrow ledger with a strictly positive bigint principal in cents.
 */
export function openEscrow(principalCents: bigint): EscrowLedger {
  if (principalCents <= 0n) {
    throw new Error(
      `Principal must be greater than 0n, received ${principalCents}n`,
    );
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

/**
 * Applies an escrow event immutably and idempotently, conserving principalCents.
 */
export function applyEscrowEvent(
  ledger: EscrowLedger,
  event: EscrowEvent,
): EscrowLedger {
  if (ledger.appliedEventIds.includes(event.eventId)) {
    return ledger;
  }

  const handler = ACTION_HANDLERS[event.action];
  return handler(ledger, event);
}

function applyStateTransition(
  ledger: EscrowLedger,
  event: EscrowEvent,
  expectedState: EscrowState,
  nextState: EscrowState,
): EscrowLedger {
  if (event.amountCents !== 0n) {
    throw new Error(
      `Action '${event.action}' requires amountCents === 0n, received ${event.amountCents}n`,
    );
  }

  if (ledger.state !== expectedState) {
    throw new Error(
      `Cannot ${event.action} ledger in state '${ledger.state}' (expected '${expectedState}')`,
    );
  }

  return {
    ...ledger,
    state: nextState,
    appliedEventIds: [...ledger.appliedEventIds, event.eventId],
  };
}

function applySettlement(
  ledger: EscrowLedger,
  event: EscrowEvent,
  kind: 'release' | 'refund',
): EscrowLedger {
  if (ledger.state !== 'funded') {
    throw new Error(
      `Cannot ${kind} ledger in state '${ledger.state}' (expected 'funded')`,
    );
  }

  if (event.amountCents < 1n) {
    throw new Error(
      `Settlement ${kind} amountCents must be at least 1n, received ${event.amountCents}n`,
    );
  }

  if (event.amountCents > ledger.heldCents) {
    throw new Error(
      `Settlement ${kind} amountCents (${event.amountCents}n) exceeds heldCents (${ledger.heldCents}n)`,
    );
  }

  const nextHeldCents = ledger.heldCents - event.amountCents;
  const nextState: EscrowState = nextHeldCents === 0n ? 'closed' : 'funded';
  const releasedCents =
    kind === 'release'
      ? ledger.releasedCents + event.amountCents
      : ledger.releasedCents;
  const refundedCents =
    kind === 'refund'
      ? ledger.refundedCents + event.amountCents
      : ledger.refundedCents;

  return {
    ...ledger,
    heldCents: nextHeldCents,
    releasedCents,
    refundedCents,
    state: nextState,
    appliedEventIds: [...ledger.appliedEventIds, event.eventId],
  };
}
