"""One synchronous Telegram delivery. The handler keeps no lead data."""

import base64
import http.client
import json
import os
import re
from uuid import UUID

if __package__:
    from .api import Invalid, ORIGIN, response, validate
else:
    from api import Invalid, ORIGIN, response, validate

MAX_BODY = 8192
FORM_FIELDS = {'venue', 'activity', 'contact_type', 'contact', 'comment',
               'consent', 'consent_version', 'request_id'}
ACTIVITY_NAMES = {
    'karting': 'Картинг', 'tubing': 'Тюбинг', 'quad': 'Квадротуры',
    'rafting': 'Рафтинг', 'attraction': 'Аттракционы', 'other': 'Другое',
}
CONTACT_NAMES = {'phone': 'Телефон', 'email': 'Почта', 'telegram': 'Telegram'}


class NotAccepted(Exception):
    """Telegram explicitly rejected the request."""


def send_telegram(token, chat_id, text):
    connection = http.client.HTTPSConnection('api.telegram.org', timeout=5)
    body = json.dumps({
        'chat_id': chat_id, 'text': text,
        'link_preview_options': {'is_disabled': True},
    })
    try:
        connection.request('POST', '/bot' + token + '/sendMessage', body,
                           {'Content-Type': 'application/json'})
        reply = connection.getresponse()
        payload = reply.read(8193)
        if len(payload) > 8192:
            return False
        answer = json.loads(payload)
        if not isinstance(answer, dict):
            return False
        if 400 <= reply.status < 500 and answer.get('ok') is False and answer.get('error_code') == reply.status:
            raise NotAccepted()
        message = answer.get('result')
        if reply.status != 200 or answer.get('ok') is not True or not isinstance(message, dict):
            return False
        message_id, destination = message.get('message_id'), message.get('chat')
        return (type(message_id) is int and message_id > 0 and isinstance(destination, dict)
                and destination.get('type') == 'private' and destination.get('id') == chat_id)
    finally:
        connection.close()


def handle(event, config, send=send_telegram):
    headers = {str(key).lower(): str(value) for key, value in (event.get('headers') or {}).items()}
    origin = headers.get('origin')
    if origin != ORIGIN:
        return response(403, {'error': 'origin'}, origin)
    if event.get('httpMethod') != 'POST':
        return response(405, {'error': 'method'}, origin)

    token = config.get('TELEGRAM_BOT_TOKEN', '')
    chat = config.get('TELEGRAM_CHAT_ID', '')
    version = config.get('CONSENT_VERSION', '')
    if (config.get('FORM_ENABLED') != 'true' or not re.fullmatch(r'[A-Za-z0-9._-]{1,48}', version)
            or not re.fullmatch(r'[0-9]+:[A-Za-z0-9_-]{20,128}', token)
            or not re.fullmatch(r'[1-9][0-9]{0,15}', chat) or int(chat) >= 2**52):
        return response(503, {'error': 'disabled'}, origin)
    if headers.get('content-type', '').partition(';')[0].strip().lower() != 'application/json':
        return response(415, {'error': 'content_type'}, origin)

    raw = event.get('body')
    if not isinstance(raw, str) or len(raw) > 4 * ((MAX_BODY + 2) // 3):
        return response(413, {'error': 'size'}, origin)
    try:
        body = base64.b64decode(raw, validate=True) if event.get('isBase64Encoded') else raw.encode()
        if len(body) > MAX_BODY:
            return response(413, {'error': 'size'}, origin)
        data = json.loads(body)
        if not isinstance(data, dict) or set(data) - FORM_FIELDS:
            raise ValueError()
        request_id = data.pop('request_id', None)
        if not isinstance(request_id, str):
            raise ValueError()
        reference = UUID(request_id)
        if reference.version != 4 or str(reference) != request_id:
            raise ValueError()
        lead = validate(data, version)
    except Invalid as error:
        return response(422, {'error': 'validation', 'errors': error.fields}, origin)
    except (ValueError, RecursionError):
        return response(422, {'error': 'validation'}, origin)

    message = '\n'.join((
        'Новая заявка · Монтаж 360°',
        f'Номер: {request_id}',
        f'Площадка: {lead["venue"]}',
        f'Активность: {ACTIVITY_NAMES[lead["activity"]]}',
        f'{CONTACT_NAMES[lead["contact_type"]]}: {lead["contact"]}',
        f'Комментарий: {lead["comment"]}' if lead['comment'] else '',
        f'Согласие на обработку данных: {version}',
    ))
    try:
        if send(token, int(chat), message):
            return response(200, {'confirmed': True, 'id': request_id}, origin)
    except NotAccepted:
        return response(502, {'error': 'telegram_rejected'}, origin)
    except (OSError, ValueError, http.client.HTTPException, RecursionError):
        pass
    return response(503, {'error': 'unconfirmed'}, origin)


def handler(event, context):
    return handle(event, os.environ)
