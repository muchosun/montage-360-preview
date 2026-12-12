import json
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from backend.max_intake import NotAccepted, ORIGIN, handle, send_max


class MaxIntakeTests(unittest.TestCase):
    def setUp(self):
        self.payload = {
            'request_id': str(uuid4()), 'venue': 'СИНТЕТИЧЕСКАЯ площадка',
            'activity': 'karting', 'contact_type': 'email', 'contact': 'qa@example.test',
            'comment': 'Синтетика', 'consent': True, 'consent_version': 'qa-v1',
        }
        self.headers = {'Origin': ORIGIN, 'Content-Type': 'application/json'}
        self.config = {
            'FORM_ENABLED': 'true', 'CONSENT_VERSION': 'qa-v1',
            'MAX_OWNER_USER_ID': '42', 'MAX_BOT_TOKEN': 'X' * 32,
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
        self.assertEqual(json.loads(result['body']), {'error': 'messenger_rejected'})
        self.send.assert_called_once()

    def test_only_message_id_for_configured_private_dialog_counts(self):
        with patch('backend.max_intake.http.client.HTTPSConnection') as transport:
            connection = transport.return_value
            reply = connection.getresponse.return_value
            reply.status = 200
            token = self.config['MAX_BOT_TOKEN']
            for destination, msg_id in (
                ({'user_id': 42, 'chat_type': 'chat'}, 'mid.3'),
                ({'user_id': 18, 'chat_type': 'dialog'}, 'mid.3'),
                ({'user_id': 42, 'chat_type': 'dialog'}, ''),
                ({'user_id': 42, 'chat_type': 'dialog'}, True),
            ):
                answer = {'message': {'recipient': destination, 'body': {'mid': msg_id}}}
                reply.read.return_value = json.dumps(answer).encode()
                self.assertFalse(send_max(token, 42, 'СИНТЕТИКА'))
            reply.read.return_value = b'{"message":{"recipient":{"chat_type":"dialog","user_id":42},"body":{"mid":"mid.3"}}}'
            self.assertTrue(send_max(token, 42, 'СИНТЕТИКА'))
            method, path, payload, headers = connection.request.call_args.args
            self.assertEqual(method, 'POST')
            self.assertEqual(path, '/messages?user_id=42&disable_link_preview=true')
            self.assertEqual(headers['Authorization'], token)
            self.assertEqual(json.loads(payload), {'text': 'СИНТЕТИКА'})
            self.assertEqual(connection.close.call_count, 5)
