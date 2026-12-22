import datetime
import unittest
from unittest import mock

import requests

import main


def coin(name, price, change, volume):
    return {'name': name, 'quote': {'EUR': {'price': price, 'percent_change_24h': change, 'volume_24h': volume}}}


class FakeSession:
    def __init__(self, status=200, body=None, error=None):
        self.headers, self.status, self.body, self.error = {}, status, body, error
        self.calls = []

    def get(self, url, params, timeout):
        self.calls.append(params)
        if self.error:
            raise self.error
        return mock.Mock(status_code=self.status, json=lambda: self.body)


class BotTest(unittest.TestCase):
    def test_yesterday_price(self):
        # 110 dopo +10% valeva 100, 50 dopo -50% valeva 100
        result = main.profit_loss([{'price': 110, 'percent_change_24h': 10}, {'price': 50, 'percent_change_24h': -50}])
        self.assertAlmostEqual(result['yesterday'], 200)
        self.assertAlmostEqual(result['percent'], -20)

    def test_missing_data_is_ignored(self):
        self.assertEqual(main.profit_loss([{'price': 1, 'percent_change_24h': None}])['percent'], 0)

    def test_report(self):
        session = FakeSession(body={'data': [coin('A', 10, 0, 80_000_000), coin('B', 5, 0, 1)]})
        report = main.build_report(main.CoinMarketCap('k', session), 50, 'EUR')
        self.assertEqual(report['cost_of_one_coin_each'], 15)
        self.assertEqual([c['name'] for c in report['high_volume']], ['A'])
        self.assertEqual({c['limit'] for c in session.calls}, {20, 50, 1, 10})
        main.print_report(report)

    def test_api_errors_are_readable(self):
        denied = FakeSession(401, {'status': {'error_message': 'This API Key is invalid.'}})
        with self.assertRaisesRegex(main.ApiError, '401.*invalid'):
            main.CoinMarketCap('k', denied).listings(1, 'EUR')
        with self.assertRaisesRegex(main.ApiError, 'not reachable'):
            main.CoinMarketCap('k', FakeSession(error=requests.ConnectionError())).quote('BTC', 'EUR')

    def test_odd_answers_never_crash(self):
        for body in ({}, [], None, 'x', {'data': None}, {'data': []}, {'data': {}}):
            client = main.CoinMarketCap('k', FakeSession(body=body))
            for action in (lambda: main.build_report(client, 5, 'EUR'), lambda: client.quote('BTC', 'EUR')):
                with self.assertRaises(main.ApiError, msg=body):
                    action()
        with self.assertRaisesRegex(main.ApiError, 'does not know XYZ'):
            main.CoinMarketCap('k', FakeSession(body={'data': {'BTC': {}}})).quote('XYZ', 'EUR')

    def test_report_with_missing_numbers(self):
        client = main.CoinMarketCap('k', FakeSession(body={'data': [coin('A', None, None, None)]}))
        with mock.patch('builtins.print') as output:
            main.print_report(main.build_report(client, 5, 'EUR'))
        self.assertIn('-', ' '.join(str(call.args[0]) for call in output.call_args_list if call.args))

    def test_scheduled_time_already_passed_means_tomorrow(self):
        now = datetime.datetime(2024, 1, 1, 10, 0, 0)
        self.assertEqual(main.seconds_until(10, 0, 5, now), 5)
        self.assertEqual(main.seconds_until(9, 0, 0, now), 23 * 3600)

    def test_wrong_input_is_asked_again(self):
        with mock.patch('builtins.input', side_effect=['abc', '0', '7']):
            self.assertEqual(main.ask_int('?', 1, 10), 7)


if __name__ == '__main__':
    unittest.main()
