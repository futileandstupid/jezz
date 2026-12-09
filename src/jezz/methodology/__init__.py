"""Pillar 3 public API: Permit-and-Contract Engineering (PCE) mandates and dossier gates."""

from typing import TYPE_CHECKING, Final

from jezz.methodology.mandate import (
    METHODOLOGY_ACRONYM,
    METHODOLOGY_NAME,
    ConsultTargetStr,
    DependencyRequirement,
    DependencyScope,
    DomainInvariant,
    EngineeringMandate,
    ModuleWriteScope,
    PcePhase,
    compute_scope_execution_waves,
    validate_engineering_prose,
)

if TYPE_CHECKING:
    from jezz.methodology.charter import (
        AUTHORIZED_URI_SCHEMES,
        REQUIRED_ELICITATION_AXES,
        AxisQuestion,
        AxisResolution,
        CharterIntakeSession,
        CharterSealInput,
        ElicitationAxis,
        HazardMutationPolicy,
        MandateDependency,
        MutationPosture,
        ProjectCharter,
        RealityProbeEvidence,
        compile_phased_mandate_queue,
        compute_charter_seal,
        detect_vision_triggers,
        probe_workspace_reality,
        seal_project_charter,
        start_charter_intake,
        topologically_order_mandates,
    )
    from jezz.methodology.dossier import (
        DossierAuditReport,
        DossierViolation,
        DossierViolationCode,
        EngineeringDossier,
        audit_pce_dossier,
        extract_compiled_symbols,
    )
    from jezz.methodology.lot_line import (
        LotLineAssessment,
        LotLineDisposition,
        assess_mandate_lot_line,
    )

_CHARTER_EXPORTS: Final[frozenset[str]] = frozenset(
    {
        "AUTHORIZED_URI_SCHEMES",
        "REQUIRED_ELICITATION_AXES",
        "AxisQuestion",
        "AxisResolution",
        "CharterIntakeSession",
        "CharterSealInput",
        "ElicitationAxis",
        "HazardMutationPolicy",
        "MandateDependency",
        "MutationPosture",
        "ProjectCharter",
        "RealityProbeEvidence",
        "compile_phased_mandate_queue",
        "compute_charter_seal",
        "detect_vision_triggers",
        "probe_workspace_reality",
        "seal_project_charter",
        "start_charter_intake",
        "topologically_order_mandates",
    }
)
_DOSSIER_EXPORTS: Final[frozenset[str]] = frozenset(
    {
        "DossierAuditReport",
        "DossierViolation",
        "DossierViolationCode",
        "EngineeringDossier",
        "audit_pce_dossier",
        "extract_compiled_symbols",
    }
)
_LOT_LINE_EXPORTS: Final[frozenset[str]] = frozenset(
    {
        "LotLineAssessment",
        "LotLineDisposition",
        "assess_mandate_lot_line",
    }
)


def __getattr__(name: str) -> object:
    if name in _CHARTER_EXPORTS:
        from jezz.methodology import charter

        return getattr(charter, name)
    if name in _DOSSIER_EXPORTS:
        from jezz.methodology import dossier

        return getattr(dossier, name)
    if name in _LOT_LINE_EXPORTS:
        from jezz.methodology import lot_line

        return getattr(lot_line, name)
    msg = f"module {__name__!r} has no attribute {name!r}"
    raise AttributeError(msg)


__all__ = [
    "AUTHORIZED_URI_SCHEMES",
    "METHODOLOGY_ACRONYM",
    "METHODOLOGY_NAME",
    "REQUIRED_ELICITATION_AXES",
    "AxisQuestion",
    "AxisResolution",
    "CharterIntakeSession",
    "CharterSealInput",
    "ConsultTargetStr",
    "DependencyRequirement",
    "DependencyScope",
    "DomainInvariant",
    "DossierAuditReport",
    "DossierViolation",
    "DossierViolationCode",
    "ElicitationAxis",
    "EngineeringDossier",
    "EngineeringMandate",
    "HazardMutationPolicy",
    "LotLineAssessment",
    "LotLineDisposition",
    "MandateDependency",
    "ModuleWriteScope",
    "MutationPosture",
    "PcePhase",
    "ProjectCharter",
    "RealityProbeEvidence",
    "assess_mandate_lot_line",
    "audit_pce_dossier",
    "compile_phased_mandate_queue",
    "compute_charter_seal",
    "compute_scope_execution_waves",
    "detect_vision_triggers",
    "extract_compiled_symbols",
    "probe_workspace_reality",
    "seal_project_charter",
    "start_charter_intake",
    "topologically_order_mandates",
    "validate_engineering_prose",
]
