from pathlib import Path
import json
import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.mission import providers
from app.mission.models import Plan

PLAN = {
    'reply': 'Which industries should we focus on?',
    'draft': {'name': 'IT service clients', 'goal': 'Find buyers for software services', 'audience': 'Retail businesses', 'location': '',
              'source': 'Web research', 'minimum_value': None, 'currency': 'INR', 'exclusions': '', 'instructions': ''},
    'opportunities': [{'service': 'Booking integration', 'reason': 'An offered service worth investigating', 'evidence_to_check': 'Check whether they take appointments manually'}],
    'research': [{'source': 'Web research', 'why': 'Review service fit', 'query': 'retail businesses'}], 'questions': [],
}


class Adapters(unittest.TestCase):
    def test_each_provider_payload_and_validated_response(self):
        for provider in providers.PROVIDERS:
            _, key, model = providers.PROVIDERS[provider]
            with self.subTest(provider=provider), patch.dict(os.environ, {key: 'test-not-a-real-key', model: 'test-model'}):
                response = {
                    'gemini': {'candidates': [{'finishReason': 'STOP', 'content': {'parts': [{'text': json.dumps(PLAN)}]}}]},
                    'openai': {'status': 'completed', 'output': [{'content': [{'type': 'output_text', 'text': json.dumps(PLAN)}]}]},
                    'claude': {'stop_reason': 'end_turn', 'content': [{'type': 'text', 'text': json.dumps(PLAN)}]},
                }[provider]
                with patch.object(providers, 'post', return_value=response) as post:
                    plan, actual_model = providers.generate(provider, [{'role': 'user', 'content': 'Find clients'}], {'business': {}}, 10)
                self.assertEqual(plan.draft.audience, 'Retail businesses')
                self.assertEqual(actual_model, 'test-model')
                url, payload, headers, timeout = post.call_args.args
                self.assertTrue(url.startswith('https://'))
                self.assertEqual(timeout, 10)
                self.assertNotIn('test-not-a-real-key', json.dumps(payload))
                self.assertTrue('schema' in json.dumps(payload).lower())
                if provider == 'gemini':
                    self.assertEqual(headers['x-goog-api-key'], 'test-not-a-real-key')
                if provider == 'openai':
                    self.assertFalse(payload['store'])

    def test_fallback_and_no_refusal_bypass(self):
        plan = Plan.model_validate(PLAN)
        with patch.object(providers, 'configured', return_value=True), patch.object(providers, 'order', return_value=['gemini', 'openai', 'claude']):
            with patch.object(providers, 'generate', side_effect=[TimeoutError(), (plan, 'test-model')]) as generate:
                _, provider, _ = providers.answer([], {})
                self.assertEqual(provider, 'openai')
                self.assertEqual(generate.call_count, 2)
            with patch.object(providers, 'generate', side_effect=providers.ModelRefusal) as generate:
                with self.assertRaises(providers.ModelRefusal): providers.answer([], {})
                self.assertEqual(generate.call_count, 1)

    def test_invalid_and_incomplete_responses(self):
        with patch.dict(os.environ, {'GEMINI_API_KEY': 'test-key', 'GEMINI_MODEL': 'test-model'}):
            with patch.object(providers, 'post', return_value={'candidates': [{'finishReason': 'MAX_TOKENS'}]}):
                with self.assertRaises(ValueError): providers.generate('gemini', [], {}, 10)
            invalid = {**PLAN, 'draft': {**PLAN['draft'], 'minimum_value': -1}}
            with patch.object(providers, 'post', return_value={'candidates': [{'finishReason': 'STOP', 'content': {'parts': [{'text': json.dumps(invalid)}]}}]}):
                with self.assertRaises(ValueError): providers.generate('gemini', [], {}, 10)

    def test_missing_keys_fail_without_network_call(self):
        with patch.object(providers, 'configured', return_value=False), patch.object(providers, 'post') as post:
            with self.assertRaises(providers.ModelUnavailable): providers.answer([], {})
            post.assert_not_called()


if __name__ == '__main__':
    unittest.main()
