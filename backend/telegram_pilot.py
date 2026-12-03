"""One synchronous Telegram call for a gated, synthetic-only pilot."""

import base64
import binascii
import hmac
import http.client
import json
import os
import re
from uuid import UUID

ORIGIN = 'https://montazh360.ru'
MAX_BODY = 256
TOKEN_PATTERN = re.compile(r'[0-9]+:[A-Za-z0-9_-]{20,128}')
KEY_PATTERN = re.compile(r'[A-Za-z0-9_-]{32,96}')


def reply(status, origin, **payload):
    headers = {
        'Content-Type': 'application/json; charset=utf-8',
        'Cache-Control': 'no-store',
        'Vary': 'Origin',
    }
    if origin == ORIGIN:
        headers.update({
            'Access-Control-Allow-Origin': ORIGIN,
            'Access-Control-Allow-Methods': 'POST, OPTIONS',
            'Access-Control-Allow-Headers': 'Content-Type, Authorization',
        })
    return {
        'statusCode': status,
        'headers': headers,
        'isBase64Encoded': False,
        'body': '' if status == 204 else json.dumps(payload),
    }


def send_telegram(token, chat_id, reference):
    connection = http.client.HTTPSConnection('api.telegram.org', timeout=4)
    try:
        body = json.dumps({
            'chat_id': chat_id,
            'text': 'Тест формы «Монтаж 360°»\nКод: ' + reference,
        })
        connection.request('POST', '/bot' + token + '/sendMessage', body,
                           {'Content-Type': 'application/json'})
        response = connection.getresponse()
        result = response.read(8193)
        if len(result) > 8192:
            return None
        return response.status, json.loads(result)
    finally:
        connection.close()


def handle(event, config, send=send_telegram):
    headers = {str(key).lower(): value for key, value in (event.get('headers') or {}).items()}
    origin = headers.get('origin')
    if origin != ORIGIN:
        return reply(403, origin, code='origin')
    method = event.get('httpMethod')
    if method == 'OPTIONS':
        return reply(204, origin)
    if method != 'POST':
        return reply(405, origin, code='method')
    token = config.get('TELEGRAM_BOT_TOKEN', '')
    access_key = config.get('TELEGRAM_PILOT_ACCESS_KEY', '')
    chat = config.get('TELEGRAM_OWNER_CHAT_ID', '')
    if (config.get('TELEGRAM_PILOT_ENABLED') != 'true' or not TOKEN_PATTERN.fullmatch(token)
            or not KEY_PATTERN.fullmatch(access_key) or not re.fullmatch(r'[1-9][0-9]{0,15}', chat)
            or int(chat) >= 2**52):
        return reply(503, origin, code='disabled')
    authorization = headers.get('authorization', '')
    if (not isinstance(authorization, str) or not authorization.isascii() or len(authorization) > 103
            or not hmac.compare_digest(authorization, 'Bearer ' + access_key)):
        return reply(401, origin, code='access')
    content_type = headers.get('content-type', '')
    if not isinstance(content_type, str) or content_type.partition(';')[0].strip().lower() != 'application/json':
        return reply(415, origin, code='content_type')

    raw = event.get('body', '')
    if not isinstance(raw, str) or len(raw) > 4 * ((MAX_BODY + 2) // 3):
        return reply(413, origin, code='size')
    try:
        data_bytes = base64.b64decode(raw, validate=True) if event.get('isBase64Encoded') else raw.encode()
        if len(data_bytes) > MAX_BODY:
            return reply(413, origin, code='size')
        data = json.loads(data_bytes.decode('utf-8'))
        if not isinstance(data, dict) or set(data) != {'test_id'} or not isinstance(data['test_id'], str):
            raise ValueError()
        reference = UUID(data['test_id'])
        if reference.version != 4 or str(reference) != data['test_id']:
            raise ValueError()
    except (ValueError, UnicodeError, binascii.Error, RecursionError):
        return reply(422, origin, code='synthetic_only')

    try:
        response = send(token, int(chat), str(reference))
    except (OSError, http.client.HTTPException, ValueError, RecursionError):
        return reply(503, origin, code='unconfirmed')
    if response is not None:
        status, answer = response
        if isinstance(answer, dict):
            if 400 <= status < 500 and answer.get('ok') is False and answer.get('error_code') == status:
                return reply(502, origin, code='telegram_rejected')
            message = answer.get('result')
            if status == 200 and answer.get('ok') is True and isinstance(message, dict):
                message_id = message.get('message_id')
                destination = message.get('chat')
                if (type(message_id) is int and message_id > 0 and isinstance(destination, dict)
                        and destination.get('type') == 'private' and destination.get('id') == int(chat)):
                    return reply(200, origin, confirmed=True, reference=str(reference))
    return reply(503, origin, code='unconfirmed')


def handler(event, context):
    return handle(event, os.environ)
