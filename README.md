# Bot CoinMarketCap

Bot da terminale che riassume l'andamento delle criptovalute e salva il risultato in `Project.json`.

## Avvio

1. Crea una chiave gratuita su <https://pro.coinmarketcap.com>.
2. Installa e avvia:

```bash
pip install -r requirements.txt
$env:CMC_API_KEY="la-tua-chiave"     # Windows (PowerShell)
export CMC_API_KEY=la-tua-chiave     # Linux e macOS
python main.py
```

Comandi: `info`, `start` (report completo, subito o a un orario), `crypto` (dati di una moneta), `exit`.

## Test

```bash
python -m unittest
```

I test non usano la rete né la chiave.
