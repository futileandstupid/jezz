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

function assertState(
  ledger: EscrowLedger,
  expectedState: EscrowState,
  action: ActionKind,
): void {
  if (ledger.state !== expectedState) {
    throw new Error(
      `Cannot apply "${action}" while escrow is in "${ledger.state}" state; expected "${expectedState}".`,
    );
  }
}

function assertZeroAmount(amountCents: bigint, action: ActionKind): void {
  if (amountCents !== 0n) {
    throw new RangeError(
      `Action "${action}" requires amountCents === 0n; received ${amountCents}n.`,
    );
  }
}

function assertDisbursementAmount(
  ledger: EscrowLedger,
  amountCents: bigint,
  action: ActionKind,
): void {
  if (amountCents < 1n || amountCents > ledger.heldCents) {
    throw new RangeError(
      `Action "${action}" requires 1n <= amountCents <= ${ledger.heldCents}n; received ${amountCents}n.`,
    );
  }
}

function applyDisbursement(
  ledger: EscrowLedger,
  event: EscrowEvent,
  action: 'release' | 'refund',
): EscrowLedger {
  assertState(ledger, 'funded', action);
  assertDisbursementAmount(ledger, event.amountCents, action);

  const nextHeldCents: bigint = ledger.heldCents - event.amountCents;
  const nextState: EscrowState = nextHeldCents === 0n ? 'closed' : 'funded';
  const nextReleasedCents: bigint =
    action === 'release' ? ledger.releasedCents + event.amountCents : ledger.releasedCents;
  const nextRefundedCents: bigint =
    action === 'refund' ? ledger.refundedCents + event.amountCents : ledger.refundedCents;

  return {
    principalCents: ledger.principalCents,
    heldCents: nextHeldCents,
    releasedCents: nextReleasedCents,
    refundedCents: nextRefundedCents,
    state: nextState,
    appliedEventIds: [...ledger.appliedEventIds, event.eventId],
  };
}

function handleRelease(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger {
  return applyDisbursement(ledger, event, 'release');
}

function handleRefund(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger {
  return applyDisbursement(ledger, event, 'refund');
}

function handleFreeze(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger {
  assertZeroAmount(event.amountCents, 'freeze');
  assertState(ledger, 'funded', 'freeze');

  return {
    ...ledger,
    state: 'frozen',
    appliedEventIds: [...ledger.appliedEventIds, event.eventId],
  };
}

function handleUnfreeze(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger {
  assertZeroAmount(event.amountCents, 'unfreeze');
  assertState(ledger, 'frozen', 'unfreeze');

  return {
    ...ledger,
    state: 'funded',
    appliedEventIds: [...ledger.appliedEventIds, event.eventId],
  };
}

const ACTION_HANDLERS: Readonly<Record<ActionKind, ActionHandler>> = {
  release: handleRelease,
  refund: handleRefund,
  freeze: handleFreeze,
  unfreeze: handleUnfreeze,
};

export function openEscrow(principalCents: bigint): EscrowLedger {
  if (principalCents <= 0n) {
    throw new RangeError(
      `Principal must be greater than 0n cents; received ${principalCents}n.`,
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
  if (ledger.appliedEventIds.includes(event.eventId)) {
    return ledger;
  }

  if (!Object.hasOwn(ACTION_HANDLERS, event.action)) {
    throw new RangeError(
      `Unsupported escrow action: "${String(event.action)}".`,
    );
  }

  return ACTION_HANDLERS[event.action](ledger, event);
}
