"""WhatsApp Business media retrieval (spec §8.2). First version: interfaces only.

The webhook already records `awaiting_media` intakes (app/api/whatsapp.py). The WhatsApp
package implements the Graph API media download here.
"""
from ..db import ConnectorState

STATE_KEY = 'whatsapp'


def configured(settings) -> bool:
    return bool(settings.whatsapp_access_token and settings.whatsapp_graph_version)


def fetch_pending(factory, settings, client=None) -> bool:
    """Download one due `awaiting_media` intake. Returns True when one was handled."""
    if not configured(settings):
        return False
    raise NotImplementedError('WhatsApp media download is not implemented yet')


def status(db, settings) -> dict:
    """The `whatsapp` entry of /api/connections, without secrets."""
    if not configured(settings):
        return {'state': 'manual_only', 'detail': 'לא מחובר. אפשר להעלות מסמכים שהגיעו בוואטסאפ ידנית.',
                'last_success_at': None, 'last_error': None, 'counts': {}}
    row = db.get(ConnectorState, STATE_KEY)
    value = row.value if row else {}
    return {'state': 'error' if value.get('last_error') else 'connected',
            'detail': 'מספר וואטסאפ עסקי',
            'last_success_at': value.get('last_event_at'), 'last_error': value.get('last_error'),
            'counts': {}}
