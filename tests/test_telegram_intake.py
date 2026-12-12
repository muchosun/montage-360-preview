import json
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from backend.telegram_intake import NotAccepted, ORIGIN, handle, send_telegram


class TelegramIntakeTests(unittest.TestCase):
    def setUp(self):
        self.payload = {
            'request_id': str(uuid4()), 'venue': 'СИНТЕТИЧЕСКАЯ площадка',
            'activity': 'karting', 'contact_type': 'email', 'contact': 'qa@example.test',
            'comment': 'Синтетика', 'consent': True, 'consent_version': 'qa-v1',
        }
        self.headers = {'Origin': ORIGIN, 'Content-Type': 'application/json'}
        self.config = {
            'FORM_ENABLED': 'true', 'CONSENT_VERSION': 'qa-v1',
            'TELEGRAM_CHAT_ID': '42', 'TELEGRAM_BOT_TOKEN': '123:' + 'X' * 32,
        }
        self.send = Mock(return_value=True)

    def call(self, **overrides):
        event = {'httpMethod': 'POST', 'headers': self.headers, 'body': json.dumps(self.payload)}
        return handle({**event, **overrides}, self.config, self.send)

    def test_confirmed_message_never_returns_contact(self):
        result = self.call()
        self.assertEqual(result['statusCode'], 200)
        self.assertEqual(json.loads(result['body']), {'confirmed': True, 'id': self.payload['request_id']})
        self.send.assert_called_once()
        token, chat, message = self.send.call_args.args
        self.assertEqual(chat, 42)
        self.assertIn(self.payload['contact'], message)
        self.assertIn(self.payload['consent_version'], message)
        self.assertNotIn(token, result['body'])

    def test_wrong_origin_consent_payload_and_disabled_do_not_send(self):
        self.assertEqual(self.call(headers={**self.headers, 'Origin': 'https://other.example.test'})['statusCode'], 403)
        self.assertEqual(self.call(body='x' * 12000)['statusCode'], 413)
        self.assertEqual(self.call(body=json.dumps({**self.payload, 'chat_id': 9}))['statusCode'], 422)
        self.assertEqual(self.call(body=json.dumps({**self.payload, 'consent': False}))['statusCode'], 422)
        self.config['FORM_ENABLED'] = 'false'
        self.assertEqual(self.call()['statusCode'], 503)
        self.send.assert_not_called()

    def test_unknown_delivery_has_no_auto_retry(self):
        for outcome in (TimeoutError(), False):
            with self.subTest(outcome=type(outcome)):
                self.send.reset_mock()
                self.send.side_effect = [outcome]
                result = self.call()
                self.assertEqual(result['statusCode'], 503)
                self.assertEqual(json.loads(result['body']), {'error': 'unconfirmed'})
                self.send.assert_called_once()

    def test_explicit_rejection_has_no_auto_retry(self):
        self.send.side_effect = NotAccepted('synthetic marker')
        result = self.call()
        self.assertEqual(result['statusCode'], 502)
        self.assertEqual(json.loads(result['body']), {'error': 'telegram_rejected'})
        self.send.assert_called_once()

    def test_only_positive_message_id_for_configured_private_chat_counts(self):
        with patch('backend.telegram_intake.http.client.HTTPSConnection') as transport:
            connection = transport.return_value
            reply = connection.getresponse.return_value
            reply.status = 200
            token = self.config['TELEGRAM_BOT_TOKEN']
            for chat, msg_id in (({'id': 42, 'type': 'group'}, 3), ({'id': 18, 'type': 'private'}, 3),
                                 ({'id': 42, 'type': 'private'}, 0), ({'id': 42, 'type': 'private'}, True)):
                reply.read.return_value = json.dumps({'ok': True, 'result': {'chat': chat, 'message_id': msg_id}}).encode()
                self.assertFalse(send_telegram(token, 42, 'СИНТЕТИКА'))
            reply.read.return_value = b'{"ok":true,"result":{"chat":{"id":42,"type":"private"},"message_id":3}}'
            self.assertTrue(send_telegram(token, 42, 'СИНТЕТИКА'))
            method, _, payload, _ = connection.request.call_args.args
            self.assertEqual(method, 'POST')
            self.assertEqual(json.loads(payload)['link_preview_options'], {'is_disabled': True})
            self.assertEqual(connection.close.call_count, 5)
