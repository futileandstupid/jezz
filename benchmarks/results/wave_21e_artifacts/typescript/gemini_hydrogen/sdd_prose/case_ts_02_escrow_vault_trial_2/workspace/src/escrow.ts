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

/**
 * Opens a new funded escrow ledger with a strictly positive bigint principal in cents.
 */
export function openEscrow(principalCents: bigint): EscrowLedger {
  if (principalCents <= 0n) {
    throw new Error('Principal must be greater than 0n cents');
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

function applyDisbursement(
  ledger: EscrowLedger,
  event: EscrowEvent,
  target: 'releasedCents' | 'refundedCents',
): EscrowLedger {
  if (ledger.state !== 'funded') {
    throw new Error(
      `Cannot ${event.action} in state '${ledger.state}'; escrow must be 'funded'`,
    );
  }

  if (event.amountCents < 1n || event.amountCents > ledger.heldCents) {
    throw new Error(
      `Invalid ${event.action} amount ${event.amountCents}n; must be between 1n and ${ledger.heldCents}n`,
    );
  }

  const nextHeldCents = ledger.heldCents - event.amountCents;
  const nextState: EscrowState = nextHeldCents === 0n ? 'closed' : 'funded';

  return {
    ...ledger,
    heldCents: nextHeldCents,
    [target]: ledger[target] + event.amountCents,
    state: nextState,
    appliedEventIds: [...ledger.appliedEventIds, event.eventId],
  };
}

function applyStateControl(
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
      `Cannot ${event.action} in state '${ledger.state}'; expected '${expectedState}'`,
    );
  }

  return {
    ...ledger,
    state: nextState,
    appliedEventIds: [...ledger.appliedEventIds, event.eventId],
  };
}

const ACTION_HANDLERS: Record<ActionKind, ActionHandler> = {
  release: (ledger, event) => applyDisbursement(ledger, event, 'releasedCents'),
  refund: (ledger, event) => applyDisbursement(ledger, event, 'refundedCents'),
  freeze: (ledger, event) => applyStateControl(ledger, event, 'funded', 'frozen'),
  unfreeze: (ledger, event) => applyStateControl(ledger, event, 'frozen', 'funded'),
};

/**
 * Applies an escrow event idempotently without mutating the input ledger.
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
