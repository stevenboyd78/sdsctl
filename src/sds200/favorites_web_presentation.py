"""Explicit JSON-safe presentation for future Favorites web routes.

The workspace owner deliberately returns typed path-free DTOs.  This module is
the only field-by-field conversion intended for a future HTTP adapter; it does
not accept arbitrary dataclasses, internal editor objects, or ``repr`` output.
"""

from __future__ import annotations

from .favorites_web_workspace import (
    FavoritesProfileEdit,
    FavoritesWebNode,
    FavoritesWebWorkspaceReview,
    FavoritesWebWorkspaceSummary,
)


def present_favorites_web_summary(
    summary: FavoritesWebWorkspaceSummary,
) -> dict[str, object]:
    """Return one path-free workspace summary made only of JSON primitives."""

    if not isinstance(summary, FavoritesWebWorkspaceSummary):
        raise TypeError("Favorites web presentation requires a workspace summary.")
    return {
        "workspace_id": summary.workspace_id,
        "source_label": summary.source_label,
        "source_revision": summary.source_revision,
        "read_only": summary.read_only,
        "revision": summary.revision,
        "dirty": summary.dirty,
        "undo_count": summary.undo_count,
        "mutation_count": summary.mutation_count,
        "document_count": summary.document_count,
        "record_count": summary.record_count,
        "snapshot_bytes": summary.snapshot_bytes,
        "diagnostic_count": summary.diagnostic_count,
        "error_count": summary.error_count,
        "created_at": summary.created_at,
        "idle_expires_at": summary.idle_expires_at,
        "absolute_expires_at": summary.absolute_expires_at,
    }


def present_favorites_web_node(node: FavoritesWebNode) -> dict[str, object]:
    """Return one opaque renderer node without internal source provenance."""

    if not isinstance(node, FavoritesWebNode):
        raise TypeError("Favorites web presentation requires a renderer node.")
    return {
        "node_id": node.node_id,
        "parent_node_id": node.parent_node_id,
        "kind": node.kind.value,
        "name": node.name,
        "child_count": node.child_count,
        **({"list_file": node.list_file} if node.list_file is not None else {}),
        **({"channel_value": node.channel_value} if node.channel_value is not None else {}),
        **(
            {"channel_qualifier": list(node.channel_qualifier)}
            if node.channel_qualifier is not None else {}
        ),
        **({"channel_avoid": node.channel_avoid} if node.channel_avoid is not None else {}),
        **(
            {"channel_attenuation": node.channel_attenuation}
            if node.channel_attenuation is not None else {}
        ),
        **({"channel_delay": node.channel_delay} if node.channel_delay is not None else {}),
        **(
            {"channel_priority": node.channel_priority} if node.channel_priority is not None else {}
        ),
        **(
            {"channel_audio_option": node.channel_audio_option}
            if node.channel_audio_option is not None else {}
        ),
        **(
            {"channel_modulation": node.channel_modulation}
            if node.channel_modulation is not None else {}
        ),
        **(
            {"channel_volume_offset": node.channel_volume_offset}
            if node.channel_volume_offset is not None else {}
        ),
        **(
            {"channel_alert_tone": node.channel_alert_tone}
            if node.channel_alert_tone is not None else {}
        ),
        **(
            {"channel_alert_volume": node.channel_alert_volume}
            if node.channel_alert_volume is not None else {}
        ),
        **(
            {"channel_alert_color": node.channel_alert_color}
            if node.channel_alert_color is not None else {}
        ),
        **(
            {"channel_alert_pattern": node.channel_alert_pattern}
            if node.channel_alert_pattern is not None else {}
        ),
        **(
            {"channel_number_tag": node.channel_number_tag}
            if node.channel_number_tag is not None else {}
        ),
        **(
            {"channel_tdma_slot": node.channel_tdma_slot}
            if node.channel_tdma_slot is not None else {}
        ),
        **(
            {"channel_service_type": node.channel_service_type}
            if node.channel_service_type is not None else {}
        ),
        **(
            {"channel_saved_settings": dict(node.channel_saved_settings)}
            if node.channel_saved_settings else {}
        ),
        **({"can_supply_channel_copy": True} if node.can_supply_channel_copy else {}),
        **({"can_receive_channel_copy": True} if node.can_receive_channel_copy else {}),
        **({"can_create_channel": True} if node.can_create_channel else {}),
        "operations": {
            "rename": node.can_rename,
            "duplicate": node.can_duplicate,
            "delete": node.can_delete,
        },
    }


def present_favorites_web_nodes(
    nodes: tuple[FavoritesWebNode, ...],
) -> dict[str, object]:
    """Return one deterministic bounded node collection."""

    if type(nodes) is not tuple or any(not isinstance(node, FavoritesWebNode) for node in nodes):
        raise TypeError("Favorites web presentation requires an exact node tuple.")
    return {"nodes": [present_favorites_web_node(node) for node in nodes]}


def present_favorites_profile_edit(edit: FavoritesProfileEdit) -> dict[str, object]:
    """Present a draft edit and its applicable channel settings."""

    result: dict[str, object] = {
        "operation": edit.operation,
        "kind": edit.kind.value,
        "parents": list(edit.parents),
        "before": edit.before,
        "after": edit.after,
    }
    if edit.entry is not None:
        result["entry"] = edit.entry
    if edit.channel_copy is not None:
        result["channel_copy"] = {
            "source_parents": list(edit.channel_copy.source_parents),
            "channel_value": edit.channel_copy.channel_value,
            "inherited": [
                {"name": name, "value": value} for name, value in edit.channel_copy.inherited
            ],
        }
    if edit.channel_creation is not None:
        result["channel_creation"] = {
            "channel_value": edit.channel_creation.channel_value,
            "settings": [
                {"name": name, "value": value} for name, value in edit.channel_creation.settings
            ],
        }
    if edit.destination_list_file is not None:
        result["destination_list_file"] = edit.destination_list_file
    if edit.department_occurrence is not None:
        result["department_occurrence"] = list(edit.department_occurrence)
    if edit.system_occurrence is not None:
        result["system_occurrence"] = list(edit.system_occurrence)
    if edit.channel_qualifier is not None:
        result["channel_qualifier"] = list(edit.channel_qualifier)
    return result


def present_favorites_web_review(
    review: FavoritesWebWorkspaceReview,
) -> dict[str, object]:
    """Return a safe aggregate review plus its separate confirmation token."""

    if not isinstance(review, FavoritesWebWorkspaceReview):
        raise TypeError("Favorites web presentation requires a workspace review.")
    return {
        "workspace_id": review.workspace_id,
        "revision": review.revision,
        "confirmation_token": review.confirmation_token,
        "blocked": review.blocked,
        "blockers": [blocker.value for blocker in review.blockers],
        "changed_source_count": review.changed_source_count,
        "ambiguity_count": review.ambiguity_count,
        "changes": [
            {"kind": change.kind.value, "count": change.count} for change in review.changes
        ],
        "diagnostics": [
            {
                "rule": diagnostic.rule.value,
                "severity": diagnostic.severity.value,
                "count": diagnostic.count,
            }
            for diagnostic in review.diagnostics
        ],
    }


__all__ = [
    "present_favorites_profile_edit",
    "present_favorites_web_node",
    "present_favorites_web_nodes",
    "present_favorites_web_review",
    "present_favorites_web_summary",
]
