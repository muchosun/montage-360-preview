import base64
import contextlib
import io
import json
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from backend.telegram_pilot import ORIGIN, handle, handler, send_telegram


class TelegramPilotTests(unittest.TestCase):
    def setUp(self):
        self.chat_id = 42
        self.reference = str(uuid4())
        self.config = {
            'TELEGRAM_PILOT_ENABLED': 'true',
            'TELEGRAM_BOT_TOKEN': '123:' + 'x' * 32,
            'TELEGRAM_OWNER_CHAT_ID': str(self.chat_id),
            'TELEGRAM_PILOT_ACCESS_KEY': 'k' * 32,
        }
        self.event = {
            'httpMethod': 'POST',
            'headers': {
                'Origin': ORIGIN,
                'Authorization': 'Bearer ' + self.config['TELEGRAM_PILOT_ACCESS_KEY'],
                'Content-Type': 'application/json',
            },
            'body': json.dumps({'test_id': self.reference}),
        }
        self.result = {
            'ok': True,
            'result': {'message_id': 128, 'chat': {'type': 'private', 'id': self.chat_id}},
        }
        self.send = Mock(return_value=(200, self.result))

    def request(self, **overrides):
        return handle({**self.event, **overrides}, self.config, self.send)

    def test_requires_enabled_config_and_positive_chat_id(self):
        with patch.dict('os.environ', {}, clear=True):
            self.assertEqual(handler(self.event, None)['statusCode'], 503)
        self.config['TELEGRAM_OWNER_CHAT_ID'] = '-100123456'
        self.assertEqual(self.request()['statusCode'], 503)
        self.send.assert_not_called()

    def test_origin_cors_and_method(self):
        result = self.request(headers={'Origin': 'https://www.montazh360.ru'})
        self.assertEqual(result['statusCode'], 403)
        self.assertNotIn('Access-Control-Allow-Origin', result['headers'])
        self.assertEqual(self.request(httpMethod='OPTIONS')['statusCode'], 204)
        self.assertEqual(self.request(httpMethod='GET')['statusCode'], 405)
        self.send.assert_not_called()

    def test_test_key_and_content_type(self):
        headers = self.event['headers']
        self.assertEqual(self.request(headers={**headers, 'Authorization': 'Bearer неверно'})['statusCode'], 401)
        self.assertEqual(self.request(headers={**headers, 'Content-Type': 'text/plain'})['statusCode'], 415)
        self.send.assert_not_called()

    def test_rejects_contact_text_external_destinations_and_large_payload(self):
        for field in ('contact', 'name', 'comment', 'chat_id', 'url'):
            with self.subTest(field=field):
                body = json.dumps({'test_id': self.reference, field: 'QA marker'})
                self.assertEqual(self.request(body=body)['statusCode'], 422)
        self.assertEqual(self.request(body='x' * 400)['statusCode'], 413)
        self.assertEqual(self.request(body='!', isBase64Encoded=True)['statusCode'], 422)
        self.assertEqual(self.request(body=json.dumps({'test_id': 'QA marker'}))['statusCode'], 422)
        self.send.assert_not_called()

    def test_success_confirms_one_private_send_without_forwarding_provider_response(self):
        encoded = base64.b64encode(self.event['body'].encode()).decode()
        result = self.request(body=encoded, isBase64Encoded=True)
        self.assertEqual(result['statusCode'], 200)
        self.assertEqual(json.loads(result['body']), {'confirmed': True, 'reference': self.reference})
        self.send.assert_called_once_with(self.config['TELEGRAM_BOT_TOKEN'], self.chat_id, self.reference)

    def test_wrong_chat_missing_or_zero_message_id_is_not_confirmation(self):
        for message in ({}, {'message_id': 0, 'chat': self.result['result']['chat']},
                        {'message_id': 1, 'chat': {'type': 'group', 'id': self.chat_id}},
                        {'message_id': 1, 'chat': {'type': 'private', 'id': 100}},
                        {'message_id': True, 'chat': self.result['result']['chat']}):
            with self.subTest(message=message):
                self.send.return_value = (200, {'ok': True, 'result': message})
                self.assertEqual(self.request()['statusCode'], 503)

    def test_definite_telegram_rejection_is_distinct_from_lost_reply(self):
        self.send.return_value = (429, {'ok': False, 'error_code': 429, 'description': 'QA marker'})
        result = self.request()
        self.assertEqual(result['statusCode'], 502)
        self.assertEqual(json.loads(result['body']), {'code': 'telegram_rejected'})
        self.send.assert_called_once()

        self.send.reset_mock()
        self.send.side_effect = TimeoutError('SECRET MARKER')
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            result = self.request()
        self.send.assert_called_once()
        self.assertEqual(json.loads(result['body']), {'code': 'unconfirmed'})
        self.assertEqual(stdout.getvalue() + stderr.getvalue(), '')

    def test_transport_uses_one_tls_post_to_fixed_provider_and_no_redirect(self):
        with patch('http.client.HTTPSConnection') as transport:
            connection = transport.return_value
            connection.getresponse.return_value.status = 307
            connection.getresponse.return_value.read.return_value = b'{"ok":false}'
            status, _ = send_telegram(self.config['TELEGRAM_BOT_TOKEN'], self.chat_id, self.reference)
            self.assertEqual(status, 307)
            transport.assert_called_once_with('api.telegram.org', timeout=4)
            connection.request.assert_called_once()
            method, path, body, headers = connection.request.call_args.args
            self.assertEqual(method, 'POST')
            self.assertTrue(path.endswith('/sendMessage'))
            self.assertEqual(headers, {'Content-Type': 'application/json'})
            self.assertEqual(json.loads(body), {'chat_id': self.chat_id, 'text': 'Тест формы «Монтаж 360°»\nКод: ' + self.reference})
            connection.close.assert_called_once()
