"""Bot da terminale che riassume l'andamento delle criptovalute.

Con la variabile d'ambiente CMC_API_KEY usa CoinMarketCap; senza chiave usa i dati pubblici di CoinGecko.
"""
import datetime
import json
import os
import time

import requests

MIN_VOLUME = 76_000_000
REPORT_FILE = 'Project.json'

INFO = f"""You choose the number of crypto to analyze.
I print these parameters:
- Cryptocurrency with the greatest volume in the last 24 hours
- Best and worst cryptocurrencies by % change in the last 24 hours (max 10)
- Price of the top 20 (or fewer) crypto, and the cost of one coin of each
- Crypto with a 24h volume higher than {MIN_VOLUME:,}, and their total volume
- Gain or loss if you had bought one coin of each top 20 crypto 24 hours ago"""


class ApiError(Exception):
    """Errore da mostrare all'utente, senza traceback."""


class Source:
    """Parte comune alle due fonti: una richiesta, e solo errori leggibili."""
    name = api = ''
    max_coins = 5000

    def __init__(self, session=None):
        self.session = session or requests.Session()
        self.session.headers.update({'Accept': 'application/json'})

    def _get(self, path, params):
        try:
            response = self.session.get(f'{self.api}/{path}', params=params, timeout=15)
            body = response.json()
        except requests.exceptions.JSONDecodeError:
            raise ApiError(f'{self.name} answered with an unreadable page (HTTP {response.status_code}).')
        except requests.exceptions.RequestException as error:
            raise ApiError(f'{self.name} is not reachable: {error.__class__.__name__}.')
        if response.status_code == 429:
            raise ApiError(f'{self.name}: too many requests, try again in a minute.')
        if response.status_code != 200:
            raise ApiError(f'{self.name} error {response.status_code}: {self._message(body)}')
        return body

    @staticmethod
    def _message(body):
        if not isinstance(body, dict):
            return 'unknown error'
        status = body.get('status')
        return (status.get('error_message') if isinstance(status, dict) else body.get('error')) or 'unknown error'


class CoinMarketCap(Source):
    name = 'CoinMarketCap'
    api = 'https://pro-api.coinmarketcap.com/v1/cryptocurrency'

    def __init__(self, api_key, session=None):
        super().__init__(session)
        self.session.headers['X-CMC_PRO_API_KEY'] = api_key

    def _data(self, path, params):
        body = self._get(path, params)
        if not isinstance(body, dict):
            raise ApiError('CoinMarketCap answered with unexpected data.')
        if not body.get('data'):
            raise ApiError('CoinMarketCap returned no data for this request.')
        return body['data']

    def listings(self, limit, fiat, sort='market_cap', sort_dir='desc'):
        data = self._data('listings/latest', {
            'start': 1, 'limit': limit, 'convert': fiat, 'sort': sort, 'sort_dir': sort_dir})
        return [{'name': coin['name'], **coin['quote'][fiat]} for coin in data]

    def quote(self, symbol, fiat):
        coin = self._data('quotes/latest', {'symbol': symbol, 'convert': fiat}).get(symbol)
        if not coin:
            raise ApiError(f'CoinMarketCap does not know {symbol}.')
        return {'name': coin['name'], **coin['quote'][fiat]}


class CoinGecko(Source):
    """Dati pubblici, senza chiave: poche richieste al minuto, quindi l'elenco si scarica una volta per report."""
    name = 'CoinGecko'
    api = 'https://api.coingecko.com/api/v3'
    max_coins = 1000
    PAGE = 250

    def __init__(self, session=None):
        super().__init__(session)
        self.coins = []

    def _markets(self, fiat, **params):
        body = self._get('coins/markets', {
            'vs_currency': fiat.lower(), 'price_change_percentage': '1h,24h,7d,30d', **params})
        if not isinstance(body, list) or not all(isinstance(coin, dict) and coin.get('name') for coin in body):
            raise ApiError('CoinGecko answered with unexpected data.')
        return [{
            'name': coin['name'], 'price': coin.get('current_price'), 'market_cap': coin.get('market_cap'),
            'volume_24h': coin.get('total_volume'),
            **{f'percent_change_{t}': coin.get(f'price_change_percentage_{t}_in_currency')
               for t in ('1h', '24h', '7d', '30d')},
        } for coin in body]

    def load(self, count, fiat):
        """Scarica le prime `count` monete per capitalizzazione."""
        coins = []
        for page in range(1, (count - 1) // self.PAGE + 2):
            found = self._markets(fiat, order='market_cap_desc', per_page=self.PAGE, page=page)
            coins += found
            if len(found) < self.PAGE:
                break
        if not coins:
            raise ApiError('CoinGecko returned no data for this request.')
        self.coins = coins[:count]

    def listings(self, limit, fiat, sort='market_cap', sort_dir='desc'):
        known = [coin for coin in self.coins if coin[sort] is not None]
        return sorted(known, key=lambda coin: coin[sort], reverse=sort_dir == 'desc')[:limit]

    def quote(self, symbol, fiat):
        found = self._markets(fiat, symbols=symbol.lower())
        if not found:
            raise ApiError(f'CoinGecko does not know {symbol}.')
        return max(found, key=lambda coin: coin['market_cap'] or 0)


def profit_loss(coins):
    """Guadagno o perdita comprando ieri una moneta di ogni crypto.

    La variazione è calcolata sul prezzo di ieri, quindi ieri = oggi / (1 + variazione).
    """
    today = yesterday = 0.0
    for coin in coins:
        price, change = coin['price'], coin['percent_change_24h']
        if price is None or change is None or change <= -100:
            continue  # dato mancante: la moneta non entra nel confronto
        today += price
        yesterday += price / (1 + change / 100)
    percent = (today - yesterday) / yesterday * 100 if yesterday else 0.0
    return {'yesterday': yesterday, 'today': today, 'percent': percent}


def build_report(client, count, fiat):
    if isinstance(client, CoinGecko):
        client.load(count, fiat)
    top = client.listings(min(count, 20), fiat)
    everything = client.listings(count, fiat)
    ranking = min(count, 10)

    def changes(sort_dir):
        coins = client.listings(ranking, fiat, 'percent_change_24h', sort_dir)
        return [{'name': c['name'], 'percent_change_24h': c['percent_change_24h']} for c in coins]

    leaders = client.listings(1, fiat, 'volume_24h')
    leader = leaders[0] if leaders else {'name': '-', 'volume_24h': None}
    high_volume = [{'name': c['name'], 'volume_24h': c['volume_24h']}
                   for c in everything if (c['volume_24h'] or 0) > MIN_VOLUME]
    return {
        'date': datetime.datetime.now().isoformat(timespec='seconds'),
        'source': client.name,
        'fiat': fiat,
        'crypto_analyzed': count,
        'greatest_volume_24h': {'name': leader['name'], 'volume_24h': leader['volume_24h']},
        'best_24h': changes('desc'),
        'worst_24h': changes('asc'),
        'top_prices': [{'name': c['name'], 'price': c['price']} for c in top],
        'cost_of_one_coin_each': sum(c['price'] or 0 for c in top),
        'high_volume': high_volume,
        'high_volume_total': sum(c['volume_24h'] for c in high_volume),
        'profit_loss_24h': profit_loss(top),
    }


def show(value, style):
    """Un numero formattato, oppure un trattino se la fonte non lo fornisce."""
    return '-' if value is None else format(value, style)


def print_report(report):
    fiat = report['fiat']
    leader = report['greatest_volume_24h']
    print(f"\nReport of {report['date']} - crypto analyzed: {report['crypto_analyzed']} - source: {report['source']}")
    print(f"\nGreatest volume in 24h: {leader['name']} ({show(leader['volume_24h'], ',.0f')} {fiat})")
    for title, key in (('Best 24h', 'best_24h'), ('Worst 24h', 'worst_24h')):
        print(f'\n{title}')
        for coin in report[key]:
            print(f"  {coin['name']:<25} {show(coin['percent_change_24h'], '.2f'):>10} %")
    print('\nTop prices')
    for coin in report['top_prices']:
        print(f"  {coin['name']:<25} {show(coin['price'], ',.6f'):>18} {fiat}")
    print(f"  One coin of each costs {report['cost_of_one_coin_each']:,.2f} {fiat}")
    print(f'\nVolume above {MIN_VOLUME:,} {fiat}')
    for coin in report['high_volume']:
        print(f"  {coin['name']:<25} {coin['volume_24h']:>22,.0f} {fiat}")
    print(f"  Total volume: {report['high_volume_total']:,.0f} {fiat}")
    result = report['profit_loss_24h']
    print(f"\nTop crypto bought yesterday for {result['yesterday']:,.2f} {fiat} are worth "
          f"{result['today']:,.2f} {fiat} today ({result['percent']:+.2f} %)")


def ask_int(question, low, high):
    while True:
        answer = input(question).strip()
        if answer.isdecimal() and low <= int(answer) <= high:
            return int(answer)
        print(f'Write a number between {low} and {high}')


def ask_yes_no(question):
    while True:
        answer = input(question).strip().lower()
        if answer in ('yes', 'no'):
            return answer == 'yes'
        print('Tell me yes or no')


def ask_symbol(question):
    while True:
        answer = input(question).strip().upper()
        if answer.isalnum():
            return answer
        print('Write a symbol such as BTC or EUR')


def seconds_until(hour, minute, second, now):
    target = now.replace(hour=hour, minute=minute, second=second, microsecond=0)
    if target <= now:
        target += datetime.timedelta(days=1)
    return (target - now).total_seconds()


def run_report(client):
    most = client.max_coins
    count = ask_int(f'Write number of crypto to analyze (1-{most}): ', 1, most)
    fiat = ask_symbol('Choose a fiat currency for the conversion (USD, EUR...): ')
    if not ask_yes_no('You want me to activate now? Say me yes or no: '):
        hour = ask_int('Write hour: ', 0, 23)
        minute = ask_int('Write minutes: ', 0, 59)
        second = ask_int('Write seconds: ', 0, 59)
        print(f'I activate at {hour:02}:{minute:02}:{second:02}')
        time.sleep(seconds_until(hour, minute, second, datetime.datetime.now()))
    report = build_report(client, count, fiat)
    with open(REPORT_FILE, 'w', encoding='utf-8') as file:
        json.dump(report, file, indent=4, ensure_ascii=False)
    print_report(report)
    print(f'\nReport saved in {REPORT_FILE}')


def show_crypto(client):
    symbol = ask_symbol('Write symbol of the crypto: ')
    fiat = ask_symbol('Choose a fiat currency for the conversion: ')
    coin = client.quote(symbol, fiat)
    print(f"Name: {coin['name']}")
    for label, key, unit in (
            ('Price', 'price', fiat), ('Volume 24h', 'volume_24h', fiat),
            ('Change 1h', 'percent_change_1h', '%'), ('Change 24h', 'percent_change_24h', '%'),
            ('Change 7d', 'percent_change_7d', '%'), ('Change 30d', 'percent_change_30d', '%'),
            ('Market cap', 'market_cap', fiat)):
        value = coin.get(key)
        print(f'{label}: ' + ('not available' if value is None else f'{value:,.6g} {unit}'
                              if unit == '%' else f'{value:,.6f} {unit}'))
    if (coin.get('percent_change_7d') or 0) > 200:
        print("Up more than 200% in a week: it's probably a very risky coin")


def main():
    api_key = os.environ.get('CMC_API_KEY')
    client = CoinMarketCap(api_key) if api_key else CoinGecko()
    print(f'Welcome to my bot!\nTakes care of reporting data from {client.name}')
    if not api_key:
        print('Best and worst are chosen among the crypto you analyze. '
              'Set CMC_API_KEY to use CoinMarketCap instead.')
    actions = {'start': run_report, 'crypto': show_crypto}
    while True:
        print("\n- 'info': what the bot does\n- 'start': full report\n"
              "- 'crypto': data about one crypto\n- 'exit': close")
        answer = input('Write: ').strip().lower()
        if answer == 'exit':
            print('Goodbye')
            return
        if answer == 'info':
            print(INFO)
        elif answer in actions:
            try:
                actions[answer](client)
            except ApiError as error:
                print(error)
        else:
            print('You misspelled')


if __name__ == '__main__':
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print('\nGoodbye')
