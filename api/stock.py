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
    if de < 50:
        return "green", f"Low debt-to-equity of {de:.1f}"
    elif de < 100:
        return "orange", f"Moderate debt-to-equity of {de:.1f}"
    else:
        return "red", f"High debt-to-equity of {de:.1f}"

def rate_pe(pe, forward_pe=None):
    if pe is None:
        return "orange", "PE data unavailable"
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
    rec = (rec or "hold").lower()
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

def get_stock_data(ticker):
    t = yf.Ticker(ticker)
    info = t.info
    if not info or (info.get("regularMarketPrice") is None and info.get("currentPrice") is None):
        return {"error": "Ticker not found or no data"}, 404

    name = info.get("longName") or info.get("shortName") or ticker
    summary = info.get("longBusinessSummary") or "No business summary available."
    sentences = re.split(r'(?<=[.!?])\s+', summary)
    short_summary = " ".join(sentences[:3])

    growth = info.get("revenueGrowth")
    profit_margin = info.get("profitMargins") or info.get("operatingMargins")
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
        raw_news = t.news or []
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
    n_reason = "Recent news available — review for catalysts and risks"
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

    colors = [b_color, g_color, m_color, d_color, v_color, a_color, n_color]
    o_color, o_reason = aggregate_rating(colors)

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
            "answer": f"Recent year-over-year revenue growth: {growth*100:.1f}%" if growth else "Revenue growth data not available.",
            "reason": g_reason,
            "details": "Look for consistent multi-year growth. High growth can justify higher valuation."
        },
        {
            "id": 3,
            "question": "Is the company profitable?",
            "title": "Profitability & Margins",
            "color": m_color,
            "answer": f"Profit margin: {profit_margin*100:.1f}%" if profit_margin else "Margin data not available.",
            "reason": m_reason,
            "details": f"Gross margin: {gross_margin*100:.1f}%" if gross_margin else "Gross margin N/A. Strong margins indicate pricing power and efficiency."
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
            "question": "Overall buy signal?",
            "title": "Investment Roadmap Summary",
            "color": o_color,
            "answer": o_reason + "\n\nReview each step above. Green bubbles indicate strengths, orange mixed or neutral, red areas of concern. This is educational research support, not financial advice.",
            "reason": "Based on the combination of the previous factors.",
            "details": f"Factor colors: Business {b_color}, Growth {g_color}, Margins {m_color}, Balance Sheet {d_color}, Valuation {v_color}, Analysts {a_color}, News {n_color}."
        }
    ]

    return {
        "ticker": ticker,
        "name": name,
        "price": price,
        "bubbles": bubbles
    }, 200

class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        query = urllib.parse.parse_qs(parsed.query)
        ticker = query.get("ticker", [""])[0].strip().upper()
        if not ticker:
            self.send_response(400)
            self.send_header("Content-type", "application/json")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(json.dumps({"error": "Ticker required"}).encode())
            return

        try:
            data, status = get_stock_data(ticker)
            self.send_response(status)
            self.send_header("Content-type", "application/json")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(json.dumps(data).encode())
        except Exception as e:
            self.send_response(500)
            self.send_header("Content-type", "application/json")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(json.dumps({"error": str(e)}).encode())
