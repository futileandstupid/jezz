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

export function openEscrow(principalCents: bigint): EscrowLedger {
  if (principalCents <= 0n) {
    throw new RangeError(
      `Invalid principalCents: expected > 0n, received ${principalCents.toString()}n`,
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
  kind: 'release' | 'refund',
): EscrowLedger {
  if (ledger.state !== 'funded') {
    throw new Error(
      `Cannot ${kind} when escrow state is '${ledger.state}'; expected 'funded'`,
    );
  }

  if (event.amountCents < 1n || event.amountCents > ledger.heldCents) {
    throw new RangeError(
      `Invalid ${kind} amountCents ${event.amountCents.toString()}n: must be between 1n and heldCents (${ledger.heldCents.toString()}n)`,
    );
  }

  const nextHeldCents: bigint = ledger.heldCents - event.amountCents;
  const nextState: EscrowState = nextHeldCents === 0n ? 'closed' : 'funded';

  return {
    ...ledger,
    heldCents: nextHeldCents,
    releasedCents:
      kind === 'release' ? ledger.releasedCents + event.amountCents : ledger.releasedCents,
    refundedCents:
      kind === 'refund' ? ledger.refundedCents + event.amountCents : ledger.refundedCents,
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
    throw new RangeError(
      `Invalid ${event.action} amountCents ${event.amountCents.toString()}n: expected 0n`,
    );
  }

  if (ledger.state !== expectedState) {
    throw new Error(
      `Cannot ${event.action} when escrow state is '${ledger.state}'; expected '${expectedState}'`,
    );
  }

  return {
    ...ledger,
    state: nextState,
    appliedEventIds: [...ledger.appliedEventIds, event.eventId],
  };
}

const ACTION_HANDLERS: Record<ActionKind, ActionHandler> = {
  release: (ledger: EscrowLedger, event: EscrowEvent): EscrowLedger =>
    applyDisbursement(ledger, event, 'release'),
  refund: (ledger: EscrowLedger, event: EscrowEvent): EscrowLedger =>
    applyDisbursement(ledger, event, 'refund'),
  freeze: (ledger: EscrowLedger, event: EscrowEvent): EscrowLedger =>
    applyStateToggle(ledger, event, 'funded', 'frozen'),
  unfreeze: (ledger: EscrowLedger, event: EscrowEvent): EscrowLedger =>
    applyStateToggle(ledger, event, 'frozen', 'funded'),
};

export function applyEscrowEvent(
  ledger: EscrowLedger,
  event: EscrowEvent,
): EscrowLedger {
  if (ledger.appliedEventIds.includes(event.eventId)) {
    return ledger;
  }

  if (!Object.hasOwn(ACTION_HANDLERS, event.action)) {
    throw new Error(`Unknown escrow action: ${String(event.action)}`);
  }

  return ACTION_HANDLERS[event.action](ledger, event);
}
