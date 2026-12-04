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

type ActionHandler = (
  ledger: EscrowLedger,
  event: EscrowEvent,
) => EscrowLedger;

/**
 * Opens a new escrow ledger with a strictly positive bigint principal in cents.
 */
export function openEscrow(principalCents: bigint): EscrowLedger {
  if (principalCents <= 0n) {
    throw new Error(
      `Invalid principalCents ${principalCents}n: principal must be greater than 0n`,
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

function applyDisbursement(
  ledger: EscrowLedger,
  event: EscrowEvent,
  target: 'releasedCents' | 'refundedCents',
): EscrowLedger {
  if (ledger.state !== 'funded') {
    throw new Error(
      `Cannot ${event.action} funds when escrow state is '${ledger.state}'`,
    );
  }
  if (event.amountCents < 1n || event.amountCents > ledger.heldCents) {
    throw new Error(
      `Invalid ${event.action} amount ${event.amountCents}n: must be between 1n and ${ledger.heldCents}n`,
    );
  }

  const nextHeldCents: bigint = ledger.heldCents - event.amountCents;
  const nextState: EscrowState = nextHeldCents === 0n ? 'closed' : 'funded';

  return {
    ...ledger,
    heldCents: nextHeldCents,
    releasedCents:
      target === 'releasedCents'
        ? ledger.releasedCents + event.amountCents
        : ledger.releasedCents,
    refundedCents:
      target === 'refundedCents'
        ? ledger.refundedCents + event.amountCents
        : ledger.refundedCents,
    state: nextState,
    appliedEventIds: [...ledger.appliedEventIds, event.eventId],
  };
}

function applyStateToggle(
  ledger: EscrowLedger,
  event: EscrowEvent,
  expectedState: EscrowState,
  nextState: EscrowState,
): EscrowLedger {
  if (event.amountCents !== 0n) {
    throw new Error(
      `Invalid ${event.action} amount ${event.amountCents}n: must be 0n`,
    );
  }
  if (ledger.state !== expectedState) {
    throw new Error(
      `Cannot ${event.action} escrow when state is '${ledger.state}' (expected '${expectedState}')`,
    );
  }

  return {
    ...ledger,
    state: nextState,
    appliedEventIds: [...ledger.appliedEventIds, event.eventId],
  };
}

const ACTION_HANDLERS: Readonly<Record<ActionKind, ActionHandler>> = {
  release: (ledger: EscrowLedger, event: EscrowEvent): EscrowLedger =>
    applyDisbursement(ledger, event, 'releasedCents'),
  refund: (ledger: EscrowLedger, event: EscrowEvent): EscrowLedger =>
    applyDisbursement(ledger, event, 'refundedCents'),
  freeze: (ledger: EscrowLedger, event: EscrowEvent): EscrowLedger =>
    applyStateToggle(ledger, event, 'funded', 'frozen'),
  unfreeze: (ledger: EscrowLedger, event: EscrowEvent): EscrowLedger =>
    applyStateToggle(ledger, event, 'frozen', 'funded'),
};

/**
 * Applies an escrow event deterministically and idempotently, returning a new EscrowLedger.
 */
export function applyEscrowEvent(
  ledger: EscrowLedger,
  event: EscrowEvent,
): EscrowLedger {
  if (ledger.appliedEventIds.includes(event.eventId)) {
    return ledger;
  }

  const handler: ActionHandler = ACTION_HANDLERS[event.action];
  return handler(ledger, event);
}
