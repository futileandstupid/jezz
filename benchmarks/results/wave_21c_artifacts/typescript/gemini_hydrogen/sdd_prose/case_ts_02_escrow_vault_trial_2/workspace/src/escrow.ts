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

function applyStateToggle(
  ledger: EscrowLedger,
  event: EscrowEvent,
  expectedState: EscrowState,
  nextState: EscrowState,
): EscrowLedger {
  if (ledger.state !== expectedState) {
    throw new Error(
      `Action '${event.action}' requires state '${expectedState}', got '${ledger.state}'`,
    );
  }
  if (event.amountCents !== 0n) {
    throw new Error(
      `Action '${event.action}' requires amountCents === 0n, got ${event.amountCents}n`,
    );
  }
  return {
    ...ledger,
    state: nextState,
    appliedEventIds: [...ledger.appliedEventIds, event.eventId],
  };
}

function applyDisbursement(
  ledger: EscrowLedger,
  event: EscrowEvent,
  targetField: 'releasedCents' | 'refundedCents',
): EscrowLedger {
  if (ledger.state !== 'funded') {
    throw new Error(
      `Action '${event.action}' requires state 'funded', got '${ledger.state}'`,
    );
  }
  if (event.amountCents < 1n || event.amountCents > ledger.heldCents) {
    throw new Error(
      `Action '${event.action}' amountCents must be between 1n and ${ledger.heldCents}n, got ${event.amountCents}n`,
    );
  }
  const nextHeldCents = ledger.heldCents - event.amountCents;
  const nextState: EscrowState = nextHeldCents === 0n ? 'closed' : 'funded';
  return {
    ...ledger,
    heldCents: nextHeldCents,
    [targetField]: ledger[targetField] + event.amountCents,
    state: nextState,
    appliedEventIds: [...ledger.appliedEventIds, event.eventId],
  };
}

const ACTION_HANDLERS: Record<ActionKind, ActionHandler> = {
  freeze: (ledger: EscrowLedger, event: EscrowEvent): EscrowLedger =>
    applyStateToggle(ledger, event, 'funded', 'frozen'),
  unfreeze: (ledger: EscrowLedger, event: EscrowEvent): EscrowLedger =>
    applyStateToggle(ledger, event, 'frozen', 'funded'),
  release: (ledger: EscrowLedger, event: EscrowEvent): EscrowLedger =>
    applyDisbursement(ledger, event, 'releasedCents'),
  refund: (ledger: EscrowLedger, event: EscrowEvent): EscrowLedger =>
    applyDisbursement(ledger, event, 'refundedCents'),
};

export function openEscrow(principalCents: bigint): EscrowLedger {
  if (principalCents <= 0n) {
    throw new Error(
      `Principal cents must be greater than 0n, got ${principalCents}n`,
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

export function applyEscrowEvent(
  ledger: EscrowLedger,
  event: EscrowEvent,
): EscrowLedger {
  if (event.eventId.length === 0) {
    throw new Error('Event ID must be non-empty');
  }
  if (ledger.appliedEventIds.includes(event.eventId)) {
    return ledger;
  }
  return ACTION_HANDLERS[event.action](ledger, event);
}
