import streamlit as st
import requests
import json
import time
import re

# --- Configuration ---
GEMINI_MODEL_NAME = "gemini-2.5-flash-preview-09-2025"
GEMINI_API_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models/"

# --- PRODUCTION ENDPOINTS ---
# Endpoints for external crawling and SERP data
CRAWLER_API_ENDPOINT = "http://api.scraperapi.com/" 
SERPAPI_ENDPOINT = "https://serpapi.com/search"

# --- Utility Functions ---

def exponential_backoff_fetch(url, payload, api_key, max_retries=5):
    """
    Handles API requests with exponential backoff for Gemini.
    """
    headers = {'Content-Type': 'application/json'}
    
    for attempt in range(max_retries):
        try:
            full_url = f"{url}?key={api_key}"
            response = requests.post(full_url, headers=headers, data=json.dumps(payload), timeout=120) 
            response.raise_for_status() 
            return response.json()

        except requests.exceptions.RequestException as e:
            if attempt < max_retries - 1 and (response.status_code >= 500 or response.status_code == 429):
                # Only retry on 5xx or rate limit (429) errors
                wait_time = 2 ** attempt
                time.sleep(wait_time)
            else:
                st.exception(e)
                return None
    return None

def fetch_url_content(url, crawler_api_key):
    """
    Fetches the raw text content of the provided URL using ScraperAPI.
    """
    st.info(f"Attempting to crawl URL to fetch content using ScraperAPI...")
    params = {"api_key": crawler_api_key, "url": url, "render": "false", "country_code": "us"}
    
    try:
        crawler_response = requests.get(CRAWLER_API_ENDPOINT, params=params, timeout=45)
        crawler_response.raise_for_status()
        fetched_content = crawler_response.text 
        
        if fetched_content and len(fetched_content) > 100:
            # Simple way to clean up the content: extract text within <body> tags
            clean_content_match = re.search(r'<body.*?>(.*?)</body>', fetched_content, re.DOTALL | re.IGNORECASE)
            clean_content = clean_content_match.group(1) if clean_content_match else fetched_content
            
            # The LLM will perform the final cleaning, we just need the raw text block
            st.success(f"Successfully fetched ~{len(clean_content)} characters from URL via ScraperAPI.")
            return clean_content
        else:
            st.error("ScraperAPI returned empty or short content. Cannot proceed with audit.")
            return None
            
    except requests.exceptions.RequestException as e:
        st.error(f"ScraperAPI call failed. Check the API key and URL. Error: {e}")
        return None

def discover_seo_topic(crawled_content, api_key):
    """
    Uses Gemini to find the primary SEO keyword from the content.
    """
    st.info("Step 1: Analyzing content to discover primary SEO topic...")
    
    prompt = f"""
    Analyze the following article content. Your sole task is to determine and output the single, most specific, long-tail primary SEO keyword or topic phrase the article is clearly trying to rank for.
    
    Do NOT include any extra text, headings, or explanations. Only output the topic phrase.
    
    Article Content (first 1500 chars):
    ---
    {crawled_content[:1500]}
    ---
    """
    
    payload = {"contents": [{"parts": [{"text": prompt}]}]}

    response_json = exponential_backoff_fetch(f"{GEMINI_API_BASE_URL}{GEMINI_MODEL_NAME}:generateContent", payload, api_key)

    if response_json and response_json.get('candidates'):
        topic = response_json['candidates'][0].get('content', {}).get('parts', [{}])[0].get('text', 'Failed to discover topic.')
        topic = topic.strip().replace('"', '').replace("'", "") # Clean up output
        st.success(f"Discovered Primary Topic: **{topic}**")
        return topic
    
    return None

def fetch_serp_data(query, serp_api_key):
    """
    Fetches raw, structured SERP data using SerpAPI.
    """
    st.info("Step 2: Fetching raw SERP data using SerpAPI...")
    params = {"api_key": serp_api_key, "engine": "google", "q": query, "location": "United States", "gl": "us", "hl": "en"}
    try:
        response = requests.get(SERPAPI_ENDPOINT, params=params, timeout=15)
        response.raise_for_status()
        data = response.json()
        
        organic_results = data.get('organic_results', [])[:5]
        serp_markdown = "### 🥇 Top 5 Ranking Competitors (SerpAPI Data)\n"
        if not organic_results:
            serp_markdown += "*No organic results found.*\n"
            return serp_markdown
            
        for i, result in enumerate(organic_results):
            serp_markdown += f"**{i+1}.** [{result.get('title', 'N/A')}]({result.get('link', '#')})\n"
            serp_markdown += f"   *Snippet:* {result.get('snippet', 'N/A')}\n\n"
        
        if data.get('related_questions'):
            paa_questions = [q['question'] for q in data['related_questions'][:3]]
            serp_markdown += "### 💡 People Also Ask (PAA) Insights\n"
            serp_markdown += "*Use these questions as H3/FAQ topics to increase topical coverage.*\n"
            serp_markdown += "\n".join([f"- {q}" for q in paa_questions]) + "\n"

        return serp_markdown
        
    except requests.exceptions.RequestException as e:
        st.error(f"SerpAPI call failed. Proceeding without competitor data. Error: {e}")
        return "*SerpAPI data fetch failed. Report will rely on Gemini's internal Google Search grounding only.*"

def run_url_audit(url, target_topic, api_key, crawled_content, serp_api_key):
    """
    Content Auditor: Generates a comprehensive Markdown audit report.
    """
    
    # 1. Fetch SerpAPI Data
    serp_data_markdown = fetch_serp_data(target_topic, serp_api_key)
        
    # 2. Construct the Master Audit Prompt for Gemini
    content_to_analyze = f"\n\n--- ARTICLE TEXT START ---\n{crawled_content[:3000]}...\n--- ARTICLE TEXT END ---\n"
    
    audit_prompt = f"""
    You are a Content Auditor and SEO Strategist. Your goal is to generate a comprehensive, actionable audit report for the article at URL: {url} targeting the discovered primary keyword: '{target_topic}'.
    
    **CRITICAL INSTRUCTION:** Perform the audit by **critically reviewing the provided ARTICLE TEXT** and comparing its coverage against the current top-ranking SERP competition (which you must research using the Google Search tool).
    
    **Task:** Generate a single, highly readable **Markdown Report** summarizing the findings.
    
    # 🔍 SEO Content Audit Report: {target_topic}
    
    ## 🎯 Overall Strategic Verdict (The 4 R's)
    Based on your analysis of the provided article text and competitor SERP data, provide a definitive action: **[REWRITE | REFRESH | RETIRE/CONSOLIDATE | REPLICATE]**
    
    ## ✅ Strengths (What's Already Good)
    * List 3 key elements that demonstrate strong SEO or content quality found in the article text (e.g., strong H1, clear formatting, good E-E-A-T signals).
    
    ## ❌ Weaknesses & Gaps (What Needs to Be Changed)
    * List 3 critical information gaps or structural deficiencies found by comparing the article text to top-ranking competitors in your SERP research.
    
    ## 📝 Priority Action Plan
    * Provide a numbered list of 3-5 immediate, actionable steps to implement the verdict and close the identified gaps.

    {content_to_analyze}
    """
    
    payload = {"contents": [{"parts": [{"text": audit_prompt}]}], "tools": [{"google_search": {}}]}

    st.info(f"Step 3: AI Auditor is performing comparative analysis for '{target_topic}'...")
    response_json = exponential_backoff_fetch(f"{GEMINI_API_BASE_URL}{GEMINI_MODEL_NAME}:generateContent", payload, api_key)
    
    if response_json and response_json.get('candidates'):
        report = response_json['candidates'][0].get('content', {}).get('parts', [{}])[0].get('text', 'Failed to generate audit report.')
        final_report = report + "\n\n---\n" + serp_data_markdown
        return final_report
    return "Failed to generate audit report. Please check the API key."

# --- Streamlit UI and Main App ---

# Placeholder functions for Tab 1 (Generator) logic (as they are not the focus)
def generate_draft(topic, word_count, api_key): return f"# AI Draft: {topic}\n\n[Placeholder content.]", []
def optimize_draft(draft, topic, api_key): return {"critique": "Placeholder", "seo_elements": {"title_tag": f"Optimized {topic}", "meta_description": "Optimized description.", "internal_links": []}}, {}
def generate_cluster_ideas(topic, api_key): return "1. Idea One\n2. Idea Two"

def app():
    st.set_page_config(layout="wide", page_title="Full AI SEO Pipeline")
    
    st.title("🤖 Full AI SEO Content Pipeline")
    
    # 🔑 NEW: Load API Keys from Streamlit Secrets
    try:
        gemini_api_key = st.secrets["GEMINI_API_KEY"]
        crawler_api_key = st.secrets["SCRAPERAPI_KEY"]
        serp_api_key = st.secrets["SERPAPI_KEY"]
    except KeyError as e:
        st.error(f"FATAL ERROR: Missing required API key in Streamlit Secrets: {e}. Please configure `.streamlit/secrets.toml` in your app settings.")
        # Display a simplified sidebar message for clarity
        with st.sidebar:
            st.header("🔒 API Configuration")
            st.warning("Keys are missing. Check Streamlit app secrets.")
        return # Stop execution if keys are missing

    # Sidebar for API Keys - Simplified
    with st.sidebar:
        st.header("🔒 API Configuration")
        st.success("API Keys loaded securely from Streamlit Secrets.")
        st.markdown("---")
        st.info("The application requires three API keys: Gemini, ScraperAPI, and SerpAPI.")


    tab1, tab2 = st.tabs(["📝 Content Generator (Draft & Optimize)", "🔍 Content Auditor (Auto-Discovery)"])

    # --- TAB 1 (Generator Placeholder) ---
    with tab1:
        st.header("Step 1: AI Content Generation (Draft & Optimization)")
        st.info("This tab uses placeholder functions. Input your topic and click 'Run'.")
        
        col1, col2 = st.columns([2, 1])
        with col1:
            topic = st.text_input("SEO Topic / Pillar Title", placeholder="e.g., The Impact of Quantum Computing on Data Security in 2025", key="generator_topic")
        with col2:
            word_count = st.slider("Target Word Count (Approx.)", min_value=500, max_value=2500, step=100, value=1200, key="generator_word_count")

        if st.button("Run Full Generation Pipeline", type="primary", key="tab1_run"):
            if not topic: st.error("Please provide a topic."); return
            # Execution logic using placeholder functions...
            st.success("Generator Placeholder Ran.")

    # --- TAB 2 (Content Auditor) ---
    with tab2:
        st.header("🔍 Step 2: Full Content Audit (Auto-Discovery)")
        st.error("🚨 All necessary keys are loaded from secrets, but the URL is REQUIRED.")
        
        url_to_audit = st.text_input(
            "URL of Existing Content", 
            placeholder="e.g., https://yourwebsite.com/article-to-audit",
            key="audit_url"
        )

        if st.button("Run Full Content Audit", key="run_audit_btn"):
            if not url_to_audit:
                st.error("Please enter the URL of the content to audit.")
                return

            # --- AUDIT EXECUTION ---
            
            # Stage 0: Crawl the URL
            crawled_content = fetch_url_content(url_to_audit, crawler_api_key)
            if not crawled_content: return # Stop if crawl fails

            # Stage 1: Auto-Discover Topic
            target_topic = discover_seo_topic(crawled_content, gemini_api_key)
            if target_topic is None or target_topic == 'Failed to discover topic.': 
                st.error("Failed to automatically determine the SEO topic from the content."); return
            
            # Stage 2 & 3: Run Audit with Discovered Topic
            audit_report = run_url_audit(url_to_audit, target_topic, gemini_api_key, crawled_content, serp_api_key)

            if audit_report:
                st.success("✅ Comprehensive Audit Report Generated.")
                st.markdown("---")
                st.markdown(audit_report)
                st.text_area("Raw Audit Report", audit_report, height=500)

if __name__ == "__main__":
    app()