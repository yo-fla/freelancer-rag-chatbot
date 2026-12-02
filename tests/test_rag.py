import json
import os
import unittest
from unittest.mock import Mock, patch

from rag import UNKNOWN, answer_question, parse_answer
from lambda_function import lambda_handler


class RagTest(unittest.TestCase):
    def test_invalid_base64_is_a_bad_request(self):
        event = {'rawPath': '/chat', 'body': 'not-base64', 'isBase64Encoded': True,
                 'requestContext': {'http': {'method': 'POST'}}}
        self.assertEqual(lambda_handler(event, None)['statusCode'], 400)

    def test_unknown_answer_has_no_sources(self):
        result = parse_answer(json.dumps({'answer': '추측', 'supported': False,
                                         'source_ids': ['D1']}), [{'id': 'D1'}])
        self.assertEqual(result, {'answer': UNKNOWN, 'sources': [], 'grounded': False})

    def test_invented_source_is_rejected(self):
        with self.assertRaises(ValueError):
            parse_answer('{"answer":"설명", "supported":true, "source_ids":["D99"]}',
                         [{'id': 'D1'}])

    @patch.dict(os.environ, {'KNOWLEDGE_BASE_ID': 'test'})
    def test_retrieval_schedule_and_model_are_connected(self):
        retrieval = Mock()
        retrieval.retrieve.return_value = {'retrievalResults': [
            {'content': {'text': '웹페이지 제작'},
             'location': {'s3Location': {'uri': 's3://test/documents/profile.txt'}}}]}
        model = Mock()
        model.converse.return_value = {'output': {'message': {'content': [{'text':
            '{"answer":"가상 일정: 12월 7일", "supported":true, "source_ids":["S1"]}'}]}}}
        schedule = Mock(return_value={'nextAvailableDate': '2026-12-07',
                                      'canAcceptNewRequests': False,
                                      'bookedUntil': '2026-12-04',
                                      'updatedAt': '2026-11-25T10:00:00+09:00',
                                      'observedAt': '2026-12-02T10:00:00+09:00'})
        result = answer_question('언제 시작하나요?', retrieval, model, schedule)
        self.assertTrue(result['grounded'])
        self.assertEqual(result['sources'][0]['id'], 'S1')
        schedule.assert_called_once()
        self.assertIn('D1', model.converse.call_args.kwargs['messages'][0]['content'][0]['text'])

    @patch.dict(os.environ, {'KNOWLEDGE_BASE_ID': 'test'})
    def test_no_documents_skips_generation(self):
        retrieval, model = Mock(), Mock()
        retrieval.retrieve.return_value = {'retrievalResults': []}
        self.assertEqual(answer_question('환불 비율?', retrieval, model, Mock())['answer'], UNKNOWN)
        model.converse.assert_not_called()

    @patch('lambda_function.jobs_table')
    def test_bad_questions_do_not_create_jobs(self, table):
        for body in ['bad json', '[]', '{}', '{"question":""}',
                     json.dumps({'question': '가' * 601})]:
            event = {'rawPath': '/chat', 'body': body,
                     'requestContext': {'http': {'method': 'POST'}}}
            self.assertEqual(lambda_handler(event, None)['statusCode'], 400)
        table.assert_not_called()

    @patch('lambda_function.jobs_table')
    @patch('lambda_function.client')
    @patch.dict(os.environ, {'AWS_LAMBDA_FUNCTION_NAME': 'test'})
    def test_submission_queues_worker_without_question_count_limit(self, client, table):
        event = {'rawPath': '/chat', 'body': '{"question":"견적은?"}',
                 'requestContext': {'http': {'method': 'POST'}}}
        result = lambda_handler(event, None)
        self.assertEqual(result['statusCode'], 202)
        client.return_value.invoke.assert_called_once()
        self.assertEqual(client.return_value.invoke.call_args.kwargs['InvocationType'], 'Event')
        self.assertEqual(table.return_value.put_item.call_args.kwargs['Item']['question'], '견적은?')


if __name__ == '__main__':
    unittest.main()
