import streamlit as st
import requests
import json
import time
import re

# =========================
#  STYLE
# =========================

APP_NAME = "SeoPilot AI"
BRAND_COLOR = "#2D6CDF"  # Blue SaaS

def inject_global_styles():
    st.markdown(
        f"""
        <style>
        .stApp {{
            background-color: #0B1220;
        }}
        .metric-card {{
            background: #0F172A;
            border-radius: 14px;
            padding: 1rem 1.25rem;
            border: 1px solid rgba(148,163,184,0.25);
        }}
        .brand-gradient {{
            background: linear-gradient(90deg, {BRAND_COLOR}, #38bdf8);
            -webkit-background-clip: text;
            -webkit-text-fill-color: transparent;
        }}
        .stTextInput > div > div > input,
        .stTextArea textarea {{
            background-color: #020617;
            color: white;
        }}
        </style>
        """,
        unsafe_allow_html=True,
    )

# =========================
# CONFIG
# =========================

GEMINI_MODEL_NAME = "gemini-2.5-flash-preview-09-2025"
GEMINI_API_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models/"

CRAWLER_API_ENDPOINT = "http://api.scraperapi.com/"
SERPAPI_ENDPOINT = "https://serpapi.com/search"


# =========================
# HELPERS
# =========================

def exponential_backoff_fetch(url, payload, api_key, max_retries=5):
    headers = {"Content-Type": "application/json"}

    for attempt in range(max_retries):
        try:
            full_url = f"{url}?key={api_key}"
            response = requests.post(full_url, headers=headers, data=json.dumps(payload), timeout=120)
            response.raise_for_status()
            return response.json()

        except requests.exceptions.RequestException:
            if attempt < max_retries - 1:
                time.sleep(2 ** attempt)
            else:
                st.error("AI request failed. Try again later.")
                st.stop()
    return None


def _clean_html_to_text(html: str) -> str:
    html = re.sub(r"<script.*?>.*?</script>", " ", html, flags=re.DOTALL)
    html = re.sub(r"<style.*?>.*?</style>", " ", html, flags=re.DOTALL)

    body_match = re.search(r"<body.*?>(.*?)</body>", html, flags=re.DOTALL)
    body_html = body_match.group(1) if body_match else html

    for tag in ["nav", "header", "footer", "aside"]:
        body_html = re.sub(rf"<{tag}.*?>.*?</{tag}>", " ", body_html, flags=re.DOTALL)

    text = re.sub(r"<[^>]+>", " ", body_html)
    text = re.sub(r"\s+", " ", text).strip()

    return text


def fetch_url_content(url, crawler_key):
    with st.spinner("Fetching & cleaning content..."):
        params = {"api_key": crawler_key, "url": url, "render": "false", "country_code": "us"}

        try:
            resp = requests.get(CRAWLER_API_ENDPOINT, params=params, timeout=40)
            resp.raise_for_status()
            cleaned = _clean_html_to_text(resp.text)

            if len(cleaned) < 100:
                st.error("Content too short to audit.")
                return None

            return cleaned

        except Exception:
            st.error("Failed to fetch URL content.")
            return None


# =========================
# AI LOGIC
# =========================

def discover_seo_topic(content, api_key):
    prompt = f"""
Extract a single long-tail SEO keyword from this article.
Ignore words like wordpress.com, login, menu, category, etc.
Return ONLY the keyword.

Content:
{content[:1500]}
"""

    payload = {"contents": [{"parts": [{"text": prompt}]}]}
    data = exponential_backoff_fetch(f"{GEMINI_API_BASE_URL}{GEMINI_MODEL_NAME}:generateContent", payload, api_key)

    if data:
        t = data["candidates"][0]["content"]["parts"][0]["text"].strip()
        return t.replace('"', "")
    return None


def fetch_serp_data(query, serp_key):
    params = {
        "api_key": serp_key,
        "engine": "google",
        "q": query,
        "gl": "us",
        "hl": "en",
    }

    try:
        resp = requests.get(SERPAPI_ENDPOINT, params=params, timeout=10)
        data = resp.json()
        organic = data.get("organic_results", [])[:5]

        md = "### 🥇 Top 5 Competitors\n"
        for i, r in enumerate(organic):
            md += f"**{i+1}. [{r.get('title')}]({r.get('link')})**\n"
            md += f"{r.get('snippet','')}\n\n"

        return md

    except Exception:
        return "_SERP fetch failed._"


def run_url_audit(url, topic, api_key, content, serp_key):
    serp_md = fetch_serp_data(topic, serp_key)

    prompt = f"""
Create an SEO audit for this article targeting '{topic}'.

Use this structure:

# SEO Audit for {topic}

## Verdict (Choose one)
Rewrite / Refresh / Retire / Replicate

## Strengths
3–5 points

## Weaknesses
3–5 points

## Action Plan
5–7 steps

CONTENT:
{content[:3000]}
"""

    payload = {"contents": [{"parts": [{"text": prompt}]}], "tools": [{"google_search": {}}]}
    data = exponential_backoff_fetch(f"{GEMINI_API_BASE_URL}{GEMINI_MODEL_NAME}:generateContent", payload, api_key)

    if not data:
        return "Audit failed."

    report = data["candidates"][0]["content"]["parts"][0]["text"]
    return report + "\n\n---\n" + serp_md


# ----------- GENERATOR -----------

def generate_draft(topic, wc, api_key):
    prompt = f"""
Write a {wc}-word SEO article on:
{topic}

Use:
- H1, H2, H3
- Markdown only
- Human tone
"""

    payload = {"contents": [{"parts": [{"text": prompt}]}]}
    data = exponential_backoff_fetch(f"{GEMINI_API_BASE_URL}{GEMINI_MODEL_NAME}:generateContent", payload, api_key)

    return data["candidates"][0]["content"]["parts"][0]["text"]


def optimize_draft(md, topic, api_key):
    prompt = f"""
Analyze this SEO article and return JSON with:

critique_markdown
title_tag
meta_description
recommended_h1
suggested_h2s
suggested_keywords
faqs
internal_link_anchor_suggestions

ARTICLE:
{md}
"""

    payload = {"contents": [{"parts": [{"text": prompt}]}]}
    data = exponential_backoff_fetch(f"{GEMINI_API_BASE_URL}{GEMINI_MODEL_NAME}:generateContent", payload, api_key)

    raw = data["candidates"][0]["content"]["parts"][0]["text"]

    try:
        return json.loads(raw)
    except:
        return {"critique_markdown": raw}


def generate_cluster_ideas(topic, api_key):
    prompt = f"""
Generate 10 SEO topic cluster ideas for:
{topic}

Numbered list only.
"""
    payload = {"contents": [{"parts": [{"text": prompt}]}]}
    data = exponential_backoff_fetch(f"{GEMINI_API_BASE_URL}{GEMINI_MODEL_NAME}:generateContent", payload, api_key)

    return data["candidates"][0]["content"]["parts"][0]["text"]


# =========================
# UI
# =========================

def app():
    st.set_page_config(APP_NAME, "📈", layout="wide")
    inject_global_styles()

    # Load keys
    try:
        gem = st.secrets["GEMINI_API_KEY"]
        crawl = st.secrets["SCRAPERAPI_KEY"]
        serp = st.secrets["SERPAPI_KEY"]
    except:
        st.error("Missing API keys in secrets.")
        return

    # Header
    st.markdown("""
        <h1 class="brand-gradient" style="font-size:2.4rem;">SeoPilot AI</h1>
        <p style="color:#9CA3AF;">AI SEO content generator & auditor</p>
    """, unsafe_allow_html=True)

    tab1, tab2 = st.tabs(["✍️ Generate SEO Content", "🔍 Audit URL"])

    # ---- TAB 1 ----
    with tab1:
        st.subheader("Generate & Optimize Content")
        st.caption("Enter a topic, get a draft and SEO improvements.")

        col1, col2 = st.columns([2, 1])
        topic = col1.text_input("Topic", "")
        wc = col2.slider("Word Count", 500, 2500, 1200, 100)

        if st.button("🚀 Generate Draft"):
            if topic.strip() == "":
                st.error("Enter a topic.")
            else:

                with st.spinner("✍️ Generating draft..."):
                    time.sleep(0.3)
                    draft = generate_draft(topic, wc, gem)

                st.markdown("### Draft")
                st.markdown(f'<div class="metric-card">{draft}</div>', unsafe_allow_html=True)

                with st.spinner("🧠 Optimizing for SEO..."):
                    time.sleep(0.3)
                    opt = optimize_draft(draft, topic, gem)

                st.markdown("### SEO Critique")
                st.markdown(f'<div class="metric-card">{opt.get("critique_markdown","")}</div>', unsafe_allow_html=True)

                with st.spinner("🌐 Generating topic clusters..."):
                    time.sleep(0.3)
                    clusters = generate_cluster_ideas(topic, gem)

                st.markdown("### Topic Cluster Ideas")
                st.markdown(f'<div class="metric-card">{clusters}</div>', unsafe_allow_html=True)


    # ---- TAB 2 ----
    with tab2:
        st.subheader("Audit Existing Content")

        url = st.text_input("Enter URL")

        if st.button("🔍 Run Audit"):

            with st.spinner("🌐 Fetching content..."):
                time.sleep(0.3)
                content = fetch_url_content(url, crawl)
            if not content:
                st.stop()

            with st.spinner("🎯 Detecting topic..."):
                time.sleep(0.3)
                topic = discover_seo_topic(content, gem)

            st.markdown(f"### Detected Topic: **{topic}**")

            with st.spinner("📊 Running audit..."):
                time.sleep(0.3)
                report = run_url_audit(url, topic, gem, content, serp)

            st.markdown("### Audit Report")
            st.markdown(f'<div class="metric-card">{report}</div>', unsafe_allow_html=True)



if __name__ == "__main__":
    app()
