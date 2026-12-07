"""The pre-extraction gate (spec §6.2).

Decides, before any external call, whether a document's bytes may go to the external
extractor. It reads only deployment settings, the document's channel and the *local*
classification — never model output or anything the document itself says.
"""
from dataclasses import dataclass, asdict


@dataclass(frozen=True)
class Route:
    external: bool
    reason: str

    def as_dict(self) -> dict:
        return asdict(self)


# Every reason `decide_route` can give, in the order it checks them (the run rows and the
# "בקרה ולמידה" screen use these codes; frontend/src/lib/codes.ts has a Hebrew line for each).
ROUTE_REASONS = ('external_not_configured', 'channel_not_allowed', 'whatsapp_restricted', 'identity_document',
                 'unclassified_not_allowed', 'local_sufficient', 'allowed')


def provider_configured(settings) -> bool:
    """Rule 1: an extractor, key and model are configured and privacy is approved."""
    return (settings.external_extractor != 'none'
            and bool(settings.anthropic_api_key)
            and bool(settings.claude_model)
            and settings.provider_privacy_approved == 'yes')


def decide_route(document, local, settings, sufficient=False) -> Route:
    """`sufficient` is the judge's verdict on the local reading alone (`judge.sufficient`, computed
    from the local result and the database, never from a model or the document's text). In
    `fallback` mode a sufficient local reading is not sent (`local_sufficient`); in `verify` mode
    it is. Every earlier refusal still comes first."""
    if not provider_configured(settings):
        return Route(False, 'external_not_configured')
    channel = document.channel or ''
    if channel not in settings.external_channels:
        return Route(False, 'channel_not_allowed')
    kind = local.kind if local is not None else None
    if channel == 'whatsapp' and (kind is None or kind in settings.whatsapp_restricted_kinds):
        return Route(False, 'whatsapp_restricted')
    if kind == 'id':
        return Route(False, 'identity_document')
    if kind is None and not getattr(settings, 'external_allow_unclassified', False):
        # Unrecognised locally (it could be an ID card the reader missed): stays local unless the
        # owner opted in with TIK_EXTERNAL_ALLOW_UNCLASSIFIED=yes.
        return Route(False, 'unclassified_not_allowed')
    if getattr(settings, 'external_mode', 'fallback') == 'fallback' and sufficient:
        return Route(False, 'local_sufficient')
    return Route(True, 'allowed')
