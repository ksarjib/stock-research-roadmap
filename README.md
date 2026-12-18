# Stock Research Roadmap

Educational web app that guides you through researching a stock with a fixed sequence of essential questions in a zigzag roadmap of colored bubbles.

## Deploy to Vercel

1. Import this repo in Vercel
2. Framework preset: Other
3. Root directory: /
4. Build command: (leave empty or `echo "no build"`)
5. Output directory: public
6. Install command: `pip install -r requirements.txt`

The API is a Python serverless function at `/api/stock`.

## Local development

```bash
pip install -r requirements.txt
python -m http.server 8000 --directory public &
# Then use a simple proxy or just test API separately
```

Data powered by yfinance (Yahoo Finance). Not financial advice.
