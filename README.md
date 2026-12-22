# Bot crypto

Bot da terminale che riassume l'andamento delle criptovalute e salva il risultato in `Project.json`.

## Avvio

```bash
pip install -r requirements.txt
python main.py
```

Senza configurare nulla usa i dati pubblici di [CoinGecko](https://www.coingecko.com): fino a 1000 crypto e poche richieste al minuto.

Per usare CoinMarketCap (fino a 5000 crypto) crea una chiave gratuita su <https://pro.coinmarketcap.com> e impostala prima di avviare.
La chiave resta nel tuo terminale: non scriverla nel codice.

```bash
$env:CMC_API_KEY="la-tua-chiave"     # Windows (PowerShell)
export CMC_API_KEY=la-tua-chiave     # Linux e macOS
```

Comandi: `info`, `start` (report completo, subito o a un orario), `crypto` (dati di una moneta), `exit`.

## Test

```bash
python -m unittest
```

I test non usano Internet né la chiave: rispondono dei server finti in locale.
