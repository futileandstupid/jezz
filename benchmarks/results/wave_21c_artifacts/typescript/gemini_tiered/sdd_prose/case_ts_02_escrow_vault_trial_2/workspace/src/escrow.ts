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

type DisbursementKind = 'release' | 'refund';

function freezeLedger(
  ledger: EscrowLedger,
  appliedEventIds: readonly string[],
): EscrowLedger {
  return Object.freeze({
    ...ledger,
    appliedEventIds: Object.freeze(appliedEventIds),
  });
}

export function openEscrow(principalCents: bigint): EscrowLedger {
  if (principalCents <= 0n) {
    throw new RangeError(
      `Escrow principalCents must be greater than 0n, received ${principalCents.toString()}n`,
    );
  }

  const emptyEvents: readonly string[] = Object.freeze([] as readonly string[]);
  return Object.freeze({
    principalCents,
    heldCents: principalCents,
    releasedCents: 0n,
    refundedCents: 0n,
    state: 'funded',
    appliedEventIds: emptyEvents,
  });
}

function handleFreeze(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger {
  if (event.amountCents !== 0n) {
    throw new RangeError(
      `Freeze action requires amountCents === 0n, received ${event.amountCents.toString()}n`,
    );
  }
  if (ledger.state !== 'funded') {
    throw new Error(
      `Cannot freeze escrow in '${ledger.state}' state; expected 'funded'`,
    );
  }

  return freezeLedger(
    {
      ...ledger,
      state: 'frozen',
    },
    [...ledger.appliedEventIds, event.eventId],
  );
}

function handleUnfreeze(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger {
  if (event.amountCents !== 0n) {
    throw new RangeError(
      `Unfreeze action requires amountCents === 0n, received ${event.amountCents.toString()}n`,
    );
  }
  if (ledger.state !== 'frozen') {
    throw new Error(
      `Cannot unfreeze escrow in '${ledger.state}' state; expected 'frozen'`,
    );
  }

  return freezeLedger(
    {
      ...ledger,
      state: 'funded',
    },
    [...ledger.appliedEventIds, event.eventId],
  );
}

function handleDisbursement(
  ledger: EscrowLedger,
  event: EscrowEvent,
  kind: DisbursementKind,
): EscrowLedger {
  if (ledger.state !== 'funded') {
    throw new Error(
      `Cannot ${kind} funds while escrow is in '${ledger.state}' state; expected 'funded'`,
    );
  }
  if (event.amountCents < 1n || event.amountCents > ledger.heldCents) {
    throw new RangeError(
      `${kind} amountCents must be between 1n and ${ledger.heldCents.toString()}n, received ${event.amountCents.toString()}n`,
    );
  }

  const nextHeldCents: bigint = ledger.heldCents - event.amountCents;
  const nextReleasedCents: bigint =
    kind === 'release' ? ledger.releasedCents + event.amountCents : ledger.releasedCents;
  const nextRefundedCents: bigint =
    kind === 'refund' ? ledger.refundedCents + event.amountCents : ledger.refundedCents;
  const nextState: EscrowState = nextHeldCents === 0n ? 'closed' : 'funded';

  if (nextHeldCents + nextReleasedCents + nextRefundedCents !== ledger.principalCents) {
    throw new Error('Escrow conservation invariant violated');
  }

  return freezeLedger(
    {
      ...ledger,
      heldCents: nextHeldCents,
      releasedCents: nextReleasedCents,
      refundedCents: nextRefundedCents,
      state: nextState,
    },
    [...ledger.appliedEventIds, event.eventId],
  );
}

const ACTION_HANDLERS: Readonly<Record<ActionKind, ActionHandler>> = {
  freeze: handleFreeze,
  unfreeze: handleUnfreeze,
  release: (ledger: EscrowLedger, event: EscrowEvent): EscrowLedger =>
    handleDisbursement(ledger, event, 'release'),
  refund: (ledger: EscrowLedger, event: EscrowEvent): EscrowLedger =>
    handleDisbursement(ledger, event, 'refund'),
};

export function applyEscrowEvent(
  ledger: EscrowLedger,
  event: EscrowEvent,
): EscrowLedger {
  if (event.eventId.trim().length === 0) {
    throw new Error('Escrow eventId must be a non-empty, non-whitespace string');
  }

  if (ledger.appliedEventIds.includes(event.eventId)) {
    return ledger;
  }

  const handler: ActionHandler | undefined = ACTION_HANDLERS[event.action];
  if (handler === undefined) {
    throw new Error(`Unsupported escrow action: ${String(event.action)}`);
  }

  return handler(ledger, event);
}
