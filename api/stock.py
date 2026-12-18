from http.server import BaseHTTPRequestHandler
import json
import urllib.parse
import yfinance as yf
import re

def rate_growth(growth):
    if growth is None:
        return "orange", "Growth data unavailable"
    g = growth * 100
    if g >= 10:
        return "green", f"Strong growth of {g:.1f}%"
    elif g >= 0:
        return "orange", f"Modest growth of {g:.1f}%"
    else:
        return "red", f"Declining revenue ({g:.1f}%)"

def rate_margins(margin):
    if margin is None:
        return "orange", "Margin data unavailable"
    m = margin * 100
    if m >= 20:
        return "green", f"Healthy margins of {m:.1f}%"
    elif m >= 10:
        return "orange", f"Average margins of {m:.1f}%"
    else:
        return "red", f"Low margins of {m:.1f}%"

def rate_debt(de):
    if de is None:
        return "orange", "Debt data unavailable"
    if de < 0:
        return "orange", "Negative ratio requires equity review"
    if de < 50:
        return "green", f"Low debt-to-equity of {de:.1f}"
    elif de < 100:
        return "orange", f"Moderate debt-to-equity of {de:.1f}"
    else:
        return "red", f"High debt-to-equity of {de:.1f}"

def rate_pe(pe, forward_pe=None):
    if pe is None:
        return "orange", "PE data unavailable"
    if pe <= 0:
        return "orange", "Nonpositive P/E cannot indicate cheapness"
    if pe < 20:
        color = "green"
        reason = f"Attractive trailing PE of {pe:.1f}"
    elif pe < 35:
        color = "orange"
        reason = f"Fair trailing PE of {pe:.1f}"
    else:
        color = "red"
        reason = f"Elevated trailing PE of {pe:.1f}"
    if forward_pe and forward_pe < pe:
        reason += f" (forward PE {forward_pe:.1f} suggests improvement)"
    return color, reason

def rate_analyst(rec, current, target):
    if not rec or rec == "none":
        return "orange", "Analyst data unavailable"
    rec = rec.lower()
    upside = None
    if current and target:
        upside = (target - current) / current * 100
    if rec in ["strong_buy", "buy"]:
        base = "green"
        reason = f"Analysts rate it a {rec.replace('_', ' ')}"
    elif rec == "hold":
        base = "orange"
        reason = "Analysts rate it a hold"
    else:
        base = "red"
        reason = f"Analysts rate it a {rec}"
    if upside is not None:
        reason += f". Average target implies {upside:+.1f}% upside"
        if upside > 15 and base != "red":
            base = "green"
        elif upside < -10:
            base = "red"
    return base, reason

def aggregate_rating(colors):
    scores = {"green": 2, "orange": 1, "red": 0}
    vals = [scores.get(c, 1) for c in colors if c]
    if not vals:
        return "orange", "Insufficient data for overall signal"
    avg = sum(vals) / len(vals)
    if avg >= 1.5:
        return "green", "Majority of factors are positive — constructive outlook"
    elif avg >= 0.8:
        return "orange", "Mixed signals — proceed with caution and further research"
    else:
        return "red", "Several concerns flagged — higher risk"

import os
import time
from datetime import date, timedelta
from functools import lru_cache
from threading import Lock
from concurrent.futures import ThreadPoolExecutor
import requests

# Bounded per-instance cache. Never include credentials in URLs or cache keys.
locks = [Lock() for _ in range(32)]
cooldown = 0

@lru_cache(maxsize=512)
def cached(path, ticker, window):
    global cooldown
    params = {"symbol": ticker}
    if path == "stock/metric":
        params.update(metric="all")
    if path == "company-news":
        today = date.today()
        params.update({"from": str(today - timedelta(days=7)), "to": str(today)})
    if time.monotonic() < cooldown:
        raise RuntimeError("Provider cooling down")
    response = requests.get("https://finnhub.io/api/v1/" + path,
        headers={"X-Finnhub-Token": os.environ["FINNHUB_API_KEY"]},
        params=params, timeout=4, allow_redirects=False)
    if response.status_code == 429:
        cooldown = time.monotonic() + 60
    response.raise_for_status()
    data = response.json()
    if not data or (isinstance(data, dict) and data.get("error")):
        raise ValueError("No data")
    if path == "company-news":
        return data[:5]
    return data

def fetch(path, symbol, ttl):
    with locks[hash((path, symbol)) % len(locks)]:
        try:
            return cached(path, symbol, int(time.time() // ttl))
        except (requests.RequestException, ValueError, RuntimeError, TypeError):
            return None

def finnhub(symbol):
    quote = fetch("quote", symbol, 30)
    if not quote or not quote.get("c"):
        return None
    with ThreadPoolExecutor(max_workers=3) as pool:
        profile, metrics, stories = list(pool.map(
            lambda pair: fetch(pair[0], symbol, pair[1]),
            [("stock/profile2", 86400), ("stock/metric", 21600), ("company-news", 900)]))
    profile = profile or {}
    m = (metrics or {}).get("metric") or {}
    def pct(key):
        return m[key] / 100 if isinstance(m.get(key), (float, int)) else None
    return {
        "currentPrice": quote["c"], "timestamp": quote.get("t"),
        "longName": profile.get("name"), "industry": profile.get("finnhubIndustry"),
        "revenueGrowth": pct("revenueGrowthTTMYoy"),
        "profitMargins": pct("netProfitMarginTTM"),
        "grossMargins": pct("grossMarginTTM"),
        "currentRatio": m.get("currentRatioQuarterly"), "trailingPE": m.get("peTTM"),
        # Leave debt unscored until the provider ratio units are verified.
        "stories": [{"title": s.get("headline"), "content": {"summary": s.get("summary")}}
                    for s in stories or [] if isinstance(s, dict)]
    }

def get_stock_data(ticker):
    info = None
    if os.getenv("FINNHUB_API_KEY") and os.getenv("VERCEL_ENV") == "preview":
        info = finnhub(ticker)
    source = "Finnhub" if info else "Yahoo Finance"
    if not info:
        t = yf.Ticker(ticker)
        info = t.info
    if not info or (info.get("regularMarketPrice") is None and info.get("currentPrice") is None):
        return {"error": "Ticker not found or no data"}, 404

    name = info.get("longName") or info.get("shortName") or ticker
    summary = info.get("longBusinessSummary") or "No business summary available."
    sentences = re.split(r'(?<=[.!?])\s+', summary)
    short_summary = " ".join(sentences[:3])

    growth = info.get("revenueGrowth")
    profit_margin = info.get("profitMargins")
    gross_margin = info.get("grossMargins")
    debt = info.get("debtToEquity")
    current_ratio = info.get("currentRatio")
    pe = info.get("trailingPE")
    forward_pe = info.get("forwardPE")
    peg = info.get("pegRatio")
    price = info.get("currentPrice") or info.get("regularMarketPrice")
    target = info.get("targetMeanPrice")
    rec = info.get("recommendationKey")
    sector = info.get("sector")
    industry = info.get("industry")

    news_items = []
    try:
        raw_news = info["stories"] if source == "Finnhub" else (t.news or [])
        for item in raw_news[:5]:
            content = item.get("content", {}) if isinstance(item, dict) else {}
            title = content.get("title") or item.get("title")
            summary_n = content.get("summary") or ""
            if title:
                news_items.append({"title": title, "summary": summary_n[:200]})
    except Exception:
        pass

    g_color, g_reason = rate_growth(growth)
    m_color, m_reason = rate_margins(profit_margin)
    d_color, d_reason = rate_debt(debt)
    if current_ratio:
        d_reason += f". Current ratio: {current_ratio:.2f}"
    v_color, v_reason = rate_pe(pe, forward_pe)
    if peg:
        v_reason += f". PEG: {peg:.2f}"
    a_color, a_reason = rate_analyst(rec, price, target)

    b_color = "green" if len(short_summary) > 50 else "orange"
    b_reason = "Clear business description available" if b_color == "green" else "Limited business information"

    n_color = "orange"
    n_reason = "Review recent news for catalysts and risks"
    if news_items:
        positive_words = ["rally", "gain", "upgrade", "beat", "growth", "positive", "strong"]
        negative_words = ["decline", "loss", "downgrade", "miss", "lawsuit", "risk", "fall"]
        text = " ".join([n["title"].lower() + " " + n["summary"].lower() for n in news_items])
        pos = sum(1 for w in positive_words if w in text)
        neg = sum(1 for w in negative_words if w in text)
        if pos > neg + 1:
            n_color = "green"
            n_reason = "Recent news leans positive"
        elif neg > pos + 1:
            n_color = "red"
            n_reason = "Recent news contains concerning items"

    if not news_items:
        n_reason = "News unavailable"
    colors = [color for color, value in zip(
        [g_color, m_color, d_color, v_color],
        [growth, profit_margin, debt if debt is not None and debt >= 0 else None,
         pe if pe and pe > 0 else None]) if value is not None]
    o_color, o_reason = aggregate_rating(colors if len(colors) >= 3 else [])

    bubbles = [
        {
            "id": 1,
            "question": "What does the company do?",
            "title": "Business Model & Overview",
            "color": b_color,
            "answer": f"{name} operates in the {sector or 'N/A'} sector ({industry or 'N/A'}).\n\n{short_summary}",
            "reason": b_reason,
            "details": f"Full summary length: {len(summary)} characters. Sector: {sector}, Industry: {industry}."
        },
        {
            "id": 2,
            "question": "Is the company growing?",
            "title": "Revenue & Growth",
            "color": g_color,
            "answer": f"Recent year-over-year revenue growth: {growth*100:.1f}%" if growth is not None else "Revenue growth data not available.",
            "reason": g_reason,
            "details": "Look for consistent multi-year growth. High growth can justify higher valuation."
        },
        {
            "id": 3,
            "question": "Is the company profitable?",
            "title": "Profitability & Margins",
            "color": m_color,
            "answer": f"Profit margin: {profit_margin*100:.1f}%" if profit_margin is not None else "Margin data not available.",
            "reason": m_reason,
            "details": f"Gross margin: {gross_margin*100:.1f}%" if gross_margin is not None else "Gross margin N/A. Strong margins indicate pricing power and efficiency."
        },
        {
            "id": 4,
            "question": "Is the balance sheet healthy?",
            "title": "Financial Strength",
            "color": d_color,
            "answer": f"Debt-to-equity: {debt:.1f}" if debt is not None else "Debt data not available.",
            "reason": d_reason,
            "details": "Lower debt and higher liquidity reduce risk during downturns. Current ratio >1 is generally preferred."
        },
        {
            "id": 5,
            "question": "Is the stock reasonably valued?",
            "title": "Valuation",
            "color": v_color,
            "answer": f"Trailing PE: {pe:.1f}" + (f", Forward PE: {forward_pe:.1f}" if forward_pe else "") if pe else "Valuation metrics not available.",
            "reason": v_reason,
            "details": "Compare PE to historical averages and peers. PEG near or below 1 can indicate reasonable valuation relative to growth."
        },
        {
            "id": 6,
            "question": "What do analysts think?",
            "title": "Analyst Sentiment",
            "color": a_color,
            "answer": f"Recommendation: {(rec or 'N/A').replace('_', ' ').title()}. Current price: ${price:.2f}" + (f", Mean target: ${target:.2f}" if target else "") if price else "Analyst data limited.",
            "reason": a_reason,
            "details": "Analyst ratings and targets are opinions, not guarantees. Use as one input among many."
        },
        {
            "id": 7,
            "question": "What is the recent news?",
            "title": "News & Catalysts",
            "color": n_color,
            "answer": "\n\n".join([f"• {n['title']}" for n in news_items]) if news_items else "No recent news retrieved.",
            "reason": n_reason,
            "details": "Scan for earnings, product launches, regulatory issues, or competitive threats."
        },
        {
            "id": 8,
            "question": "What do the fundamentals suggest?",
            "title": "Investment Roadmap Summary",
            "color": o_color,
            "answer": o_reason + "\n\nReview each step above. Green bubbles indicate strengths, orange mixed or neutral, red areas of concern. This is educational research support, not financial advice.",
            "reason": "Uses available growth, net margin, debt and P/E. At least three are required.",
            "details": f"Factor colors: Business {b_color}, Growth {g_color}, Margins {m_color}, Balance Sheet {d_color}, Valuation {v_color}, Analysts {a_color}, News {n_color}."
        }
    ]

    return {
        "ticker": ticker, "source": source, "asOf": info.get("timestamp") or info.get("regularMarketTime"),
        "name": name,
        "price": price,
        "bubbles": bubbles
    }, 200

class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        query = urllib.parse.parse_qs(parsed.query)
        ticker = query.get("ticker", [""])[0].strip().upper()
        if not re.fullmatch(r"[A-Z][A-Z0-9.-]{0,14}", ticker):
            self.send_response(400)
            self.send_header("Content-type", "application/json")
            self.send_header("Cache-Control", "private, no-store")
            self.end_headers()
            self.wfile.write(json.dumps({"error": "Enter a valid ticker"}).encode())
            return

        try:
            data, status = get_stock_data(ticker)
            self.send_response(status)
            self.send_header("Content-type", "application/json")
            self.send_header("Cache-Control", "private, no-store")
            self.end_headers()
            self.wfile.write(json.dumps(data).encode())
        except Exception:
            self.send_response(503)
            self.send_header("Retry-After", "60")
            self.send_header("Content-type", "application/json")
            self.send_header("Cache-Control", "private, no-store")
            self.end_headers()
            self.wfile.write(json.dumps({"error": "Stock data temporarily unavailable. Try again in a minute."}).encode())
