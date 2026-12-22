import datetime
import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock
from urllib.parse import parse_qs, urlparse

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


def gecko(n, symbol='x'):
    """Una moneta come la descrive CoinGecko: n decide prezzo, volume e variazione."""
    return {'name': f'Moneta {n}', 'symbol': symbol, 'current_price': 1000 - n, 'market_cap': 10**9 - n, 'total_volume': n * 10**6,
            'price_change_percentage_1h_in_currency': 0.1, 'price_change_percentage_24h_in_currency': None if n == 7 else n - 150,
            'price_change_percentage_7d_in_currency': 250, 'price_change_percentage_30d_in_currency': None}


class FakeCoinGecko(BaseHTTPRequestHandler):
    seen = []

    def do_GET(self):
        query = {key: value[0] for key, value in parse_qs(urlparse(self.path).query).items()}
        self.seen.append(query)
        if 'symbols' in query:
            body = [gecko(1, 'btc'), {**gecko(2, 'btc'), 'market_cap': None}] if query['symbols'] == 'btc' else []
        else:
            page, size = int(query['page']), int(query['per_page'])
            body = [gecko(n) for n in range(1, 301)][(page - 1) * size:page * size]
        self.send_response(429 if query['vs_currency'] == 'zzz' else 200)
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())

    def log_message(self, *args):
        pass


class CoinGeckoTest(unittest.TestCase):
    """Il programma intero, senza chiave, contro un server locale che risponde come CoinGecko."""

    def setUp(self):
        server = HTTPServer(('127.0.0.1', 0), FakeCoinGecko)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        FakeCoinGecko.seen.clear()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.report = os.path.join(folder.name, 'Project.json')
        for patch in (mock.patch.object(main.CoinGecko, 'api', f'http://127.0.0.1:{server.server_port}'),
                      mock.patch.object(main, 'REPORT_FILE', self.report),
                      mock.patch.dict(os.environ, {'CMC_API_KEY': '', 'NO_PROXY': '127.0.0.1'})):
            patch.start()
            self.addCleanup(patch.stop)

    def run_bot(self, *answers):
        with mock.patch('builtins.input', side_effect=[*answers, 'exit']), mock.patch('builtins.print') as output:
            main.main()
        return '\n'.join(str(call.args[0]) for call in output.call_args_list if call.args)

    def test_full_report(self):
        text = self.run_bot('info', 'boh', 'start', '280', 'eur', 'yes')
        self.assertIn('source: CoinGecko', text)
        with open(self.report, encoding='utf-8') as file:
            report = json.load(file)
        self.assertEqual([query['page'] for query in FakeCoinGecko.seen], ['1', '2'])  # due richieste in tutto
        self.assertEqual(report['greatest_volume_24h']['name'], 'Moneta 280')
        self.assertEqual([coin['name'] for coin in report['best_24h'][:2]], ['Moneta 280', 'Moneta 279'])
        self.assertEqual(report['worst_24h'][0]['name'], 'Moneta 1')
        self.assertNotIn('Moneta 7', [coin['name'] for coin in report['worst_24h']])  # variazione mancante
        self.assertEqual((len(report['top_prices']), len(report['high_volume'])), (20, 280 - 76))
        self.assertEqual(report['cost_of_one_coin_each'], sum(1000 - n for n in range(1, 21)))

    def test_one_crypto(self):
        text = self.run_bot('crypto', 'btc', 'eur', 'crypto', 'nonesiste', 'eur')
        self.assertIn('Name: Moneta 1', text)
        self.assertIn('Change 30d: not available', text)
        self.assertIn('very risky coin', text)
        self.assertIn('CoinGecko does not know NONESISTE', text)

    def test_too_many_requests(self):
        self.assertIn('try again in a minute', self.run_bot('start', '5', 'zzz', 'yes'))
        self.assertFalse(os.path.exists(self.report))

    def test_odd_answers_never_crash(self):
        for body in ({}, None, 'x', [1], [{}], [{'name': None}], []):
            client = main.CoinGecko(FakeSession(body=body))
            for action in (lambda: main.build_report(client, 5, 'EUR'), lambda: client.quote('BTC', 'EUR')):
                with self.assertRaises(main.ApiError, msg=body):
                    action()


if __name__ == '__main__':
    unittest.main()
