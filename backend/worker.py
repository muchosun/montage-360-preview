"""Private scheduled worker. Telegram receives request type and ID only."""
import http.client
import json
import os
import re
import time


def deliver(repository, send, now=None):
    now = int(time.time() if now is None else now)
    sent = failed = 0
    for lead_id in repository.due(now):
        job = repository.claim(lead_id, now)
        if not job: continue
        success = False
        try:
            send('Новая заявка: расчёт для площадки.\nID: ' + job['id'])
            success = True
        except Exception:
            failed += 1  # No URL, token, response text or personal fields enter logs.
        repository.finish(job, now, success)
        if success: sent += 1
    return {'sent': sent, 'pending_retry': failed}


def telegram_sender(text):
    token = os.environ['TELEGRAM_BOT_TOKEN']
    chat = os.environ['TELEGRAM_CHAT_ID']
    if not re.fullmatch(r'[0-9]+:[A-Za-z0-9_-]{20,128}', token) or not re.fullmatch(r'[1-9][0-9]{0,15}', chat):
        raise RuntimeError('notification_not_configured')
    chat_id = int(chat)
    if chat_id >= 2**52:
        raise RuntimeError('notification_not_configured')
    body = json.dumps({'chat_id': chat_id, 'text': text})
    connection = http.client.HTTPSConnection('api.telegram.org', timeout=5)
    try:
        connection.request('POST', '/bot' + token + '/sendMessage', body, {'Content-Type': 'application/json'})
        response = connection.getresponse()
        payload = response.read(8193)
        if response.status != 200 or len(payload) > 8192:
            raise RuntimeError('delivery_not_confirmed')
        result = json.loads(payload)
        message = result.get('result') if isinstance(result, dict) and result.get('ok') is True else None
        message_id = message.get('message_id') if isinstance(message, dict) else None
        destination = message.get('chat') if isinstance(message, dict) else None
        if (type(message_id) is not int or message_id <= 0 or not isinstance(destination, dict)
                or destination.get('type') != 'private' or destination.get('id') != chat_id):
            raise RuntimeError('delivery_not_confirmed')
    finally:
        connection.close()


_repository = None


def handler(event, context):
    global _repository
    if os.getenv('NOTIFICATIONS_ENABLED') != 'true': return {'enabled': False}
    try:
        try: from .repository import YdbRepository
        except ImportError: from repository import YdbRepository
        if _repository is None: _repository = YdbRepository()
        result = deliver(_repository, telegram_sender)
        print(json.dumps(result))  # Aggregate counts only; no event body or client fields.
        return result
    except Exception:
        # Returning a failure allows the timer's retry policy; durable rows remain.
        raise RuntimeError('notification_worker_failed') from None
