"""One synchronous MAX delivery. The handler keeps no lead data."""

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
    """MAX explicitly rejected the request."""


def send_max(token, user_id, text):
    connection = http.client.HTTPSConnection('platform-api2.max.ru', timeout=5)
    body = json.dumps({'text': text})
    try:
        connection.request('POST', f'/messages?user_id={user_id}&disable_link_preview=true', body,
                           {'Content-Type': 'application/json', 'Authorization': token})
        reply = connection.getresponse()
        payload = reply.read(8193)
        if len(payload) > 8192:
            return False
        answer = json.loads(payload)
        if not isinstance(answer, dict):
            return False
        if reply.status in (400, 401, 403, 429) and isinstance(answer.get('code'), str):
            raise NotAccepted()
        message = answer.get('message')
        if reply.status != 200 or not isinstance(message, dict):
            return False
        content, destination = message.get('body'), message.get('recipient')
        message_id = content.get('mid') if isinstance(content, dict) else None
        return (isinstance(message_id, str) and bool(message_id.strip()) and isinstance(destination, dict)
                and destination.get('chat_type') == 'dialog' and destination.get('user_id') == user_id)
    finally:
        connection.close()


def handle(event, config, send=send_max):
    headers = {str(key).lower(): str(value) for key, value in (event.get('headers') or {}).items()}
    origin = headers.get('origin')
    if origin != ORIGIN:
        return response(403, {'error': 'origin'}, origin)
    if event.get('httpMethod') != 'POST':
        return response(405, {'error': 'method'}, origin)

    token = config.get('MAX_BOT_TOKEN', '')
    recipient = config.get('MAX_OWNER_USER_ID', '')
    version = config.get('CONSENT_VERSION', '')
    if (config.get('FORM_ENABLED') != 'true' or not re.fullmatch(r'[A-Za-z0-9._-]{1,48}', version)
            or not re.fullmatch(r'[!-~]{20,512}', token)
            or not re.fullmatch(r'[1-9][0-9]{0,18}', recipient) or int(recipient) >= 2**63):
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
        if send(token, int(recipient), message):
            return response(200, {'confirmed': True, 'id': request_id}, origin)
    except NotAccepted:
        return response(502, {'error': 'messenger_rejected'}, origin)
    except (OSError, ValueError, http.client.HTTPException, RecursionError):
        pass
    return response(503, {'error': 'unconfirmed'}, origin)


def handler(event, context):
    return handle(event, os.environ)
