import re
import pandas as pd
import requests
from bs4 import BeautifulSoup
import streamlit as st

st.set_page_config(page_title="HKJC Strong Finish & Card Analyzer", page_icon="🏇", layout="centered")
st.title("🏇 HKJC Strong Finish & Card Analyzer")

# Initialize session state across tabs
if "racecard_df" not in st.session_state:
    st.session_state.racecard_df = pd.DataFrame()

if "sectionals_df" not in st.session_state:
    st.session_state.sectionals_df = pd.DataFrame()


# ==========================================
# 1. YOUR ORIGINAL SCORING & SCRAPING HELPERS
# ==========================================
def parse_lengths_behind(lb_str: str) -> float:
    lb_str = str(lb_str).strip().upper()
    if lb_str in ["-", "", "NAN", "NONE"]:
        return 0.0
    special = {"NOSE": 0.05, "N": 0.05, "SH": 0.1, "HD": 0.2, "NK": 0.3}
    if lb_str in special:
        return special[lb_str]
    total = 0.0
    for part in lb_str.split("-"):
        if "/" in part:
            num, den = part.split("/")
            total += float(num) / float(den)
        else:
            try:
                total += float(part)
            except ValueError:
                pass
    return round(total, 2)


def score_hkjc_df(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df
    df["400m_Diff"] = (df["Last_400m"].mean() - df["Last_400m"]).round(2)
    df["200m_Diff"] = (df["Last_200m"].mean() - df["Last_200m"]).round(2)
    lb_col = df["Lengths_Behind"] if "Lengths_Behind" in df.columns else 0.0
    df["Strong_Finish_Score"] = (
        (df["400m_Diff"] * 1.5) + (df["200m_Diff"] * 2.0) - (lb_col * 0.15)
    ).round(2)
    return df.sort_values(by="Strong_Finish_Score", ascending=False).reset_index(drop=True)


def score_momentum(runners: list) -> pd.DataFrame:
    if not runners:
        return pd.DataFrame()
    df = pd.DataFrame(runners).drop_duplicates(subset=["Horse"])
    def calc_pos(last_6):
        nums = [int(x) for x in str(last_6).split("/") if x.isdigit()]
        return nums[-1] if nums else 7

    df["Last_Pos"] = df["Last_6_Runs"].apply(calc_pos)
    df["Momentum_Score"] = (
        15.0
        - (df["Last_Pos"].clip(upper=12) * 1.1)
        + df["Last_6_Runs"].apply(
            lambda x: str(x).count("1") * 3.0 + str(x).count("2") * 1.8 + str(x).count("3") * 1.0
        )
    ).round(2)
    return df.sort_values(by="Momentum_Score", ascending=False).reset_index(drop=True)


def extract_rows_from_soup(soup: BeautifulSoup) -> pd.DataFrame:
    rows = []
    for table in soup.find_all("table"):
        for tr in table.find_all("tr"):
            cols = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
            if len(cols) < 5 or not re.match(r"^\d{1,2}$", cols[0]) or not re.match(r"^\d{1,2}$", cols[1]):
                continue
            splits = [
                float(re.findall(r"\b\d{2}\.\d{2}\b", c)[-1])
                for c in cols[3:-1]
                if re.findall(r"\b\d{2}\.\d{2}\b", c)
            ]
            if len(splits) >= 2:
                rows.append({
                    "Pos": cols[0],
                    "No": cols[1],
                    "Horse": re.sub(r"\s*\([A-Z0-9]+\)", "", cols[2]).strip().upper(),
                    "Last_400m": round(splits[-2] + splits[-1], 2),
                    "Last_200m": splits[-1],
                    "Final_Time": cols[-1],
                })
    return pd.DataFrame(rows)


@st.cache_data(ttl=3600)
def scrape_hkjc_race(race_date: str, venue: str, race_no: int) -> pd.DataFrame:
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Accept-Language": "en-US,en;q=0.9",
    }
    p_en = "https://hkjc.com"
    p_old = "https://hkjc.com"
    urls = [
        f"{p_en}/displaysectionaltime?racedate={race_date}&RaceNo={race_no}",
        f"{p_en}/archive/displaysectionaltime?racedate={race_date}&RaceNo={race_no}",
        f"{p_old}/DisplaySectionalTime.aspx?RaceDate={race_date}&Racecourse={venue}&RaceNo={race_no}",
    ]
    df = pd.DataFrame()
    for url in urls:
        try:
            resp = requests.get(url, headers=headers, timeout=15)
            if resp.status_code == 200:
                df = extract_rows_from_soup(BeautifulSoup(resp.text, "lxml"))
                if not df.empty:
                    break
        except Exception:
            continue
    if df.empty:
        return df

    for r_url in [
        f"{p_en}/localresults?racedate={race_date}&Racecourse={venue}&RaceNo={race_no}",
        f"{p_old}/LocalResults.aspx?RaceDate={race_date}&Racecourse={venue}&RaceNo={race_no}",
    ]:
        try:
            r_resp = requests.get(r_url, headers=headers, timeout=15)
            if r_resp.status_code == 200:
                lb_map = {}
                for tr in BeautifulSoup(r_resp.text, "lxml").find_all("tr"):
                    tds = [td.get_text(strip=True) for td in tr.find_all("td")]
                    if len(tds) >= 9 and re.match(r"^\d{1,2}$", tds[0]) and re.match(r"^\d{1,2}$", tds[1]):
                        lb_map[tds[1]] = parse_lengths_behind(tds[8])
                if lb_map:
                    df["Lengths_Behind"] = df["No"].map(lb_map).fillna(0.0)
                    break
        except Exception:
            continue
    return score_hkjc_df(df)


def parse_racecard_soup(soup: BeautifulSoup) -> pd.DataFrame:
    runners = []
    for tr in soup.find_all("tr"):
        tds = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
        if len(tds) >= 6 and re.match(r"^\d{1,2}$", tds[0]):
            h_no = int(tds[0])
            h_name = ""
            last_6 = ""
            for idx in range(1, min(6, len(tds))):
                val = tds[idx]
                if re.match(r"^[\d\-/]+$", val) and "/" in val and not last_6:
                    last_6 = val
                elif re.search(r"[A-Z]{3,}", val) and not h_name:
                    h_name = re.sub(r"\s*\([A-Z0-9]+\)", "", val).strip().upper()
            if h_name and len(h_name) >= 3 and not h_name.isdigit():
                runners.append({"No": h_no, "Horse": h_name, "Last_6_Runs": last_6 if last_6 else "First"})
    return score_momentum(runners)


@st.cache_data(ttl=1800)
def get_upcoming_card(race_date: str, venue: str, race_no: int) -> pd.DataFrame:
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Accept-Language": "en-US,en;q=0.9",
    }
    parts = race_date.split("/")
    ymd = f"{parts[2]}/{parts[1]}/{parts[0]}" if len(parts) == 3 else race_date
    p_en = "https://hkjc.com"
    p_old = "https://hkjc.com"
    urls = [
        f"{p_en}/racecard?racedate={ymd}&Racecourse={venue}&RaceNo={race_no}",
        f"{p_old}/RaceCard.aspx?RaceDate={ymd}&Racecourse={venue}&RaceNo={race_no}",
    ]
    for url in urls:
        try:
            resp = requests.get(url, headers=headers, timeout=15)
            if resp.status_code == 200:
                df = parse_racecard_soup(BeautifulSoup(resp.text, "lxml"))
                if not df.empty:
                    return df
        except Exception:
            continue
    return pd.DataFrame()


# ==========================================
# 2. UPGRADED MOBILE COPY-PASTE PARSERS
# ==========================================
def parse_pasted_racecard(raw_text: str) -> pd.DataFrame:
    runners = []
    # Handles BOTH Android column layouts:
    # Layout A: "1  LOVELY MILES  1152  11843  4  1/8/4/12/11/7"
    # Layout B: "1  7/3/3/12/5/3  ALWAYS FLUKE"
    pat_a = re.compile(r"(?:^|\n)\s*(\d{1,2})\s+([A-Z][A-Z\s'-]{2,}?)\s+(?:[\d\s-]+?)\s+([\d/A-Z-]{3,})")
    pat_b = re.compile(r"(?:^|\n)\s*(\d{1,2})\s+([\d/A-Z-]{3,})\s+([A-Z][A-Z\s'-]{2,})")

    for m in pat_a.finditer(raw_text):
        no = int(m.group(1))
        horse = re.sub(r"\s*\([A-Z0-9]+\)", "", m.group(2)).strip().upper()
        last_6 = m.group(3).strip()
        if 1 <= no <= 14 and "/" in last_6 and len(horse) >= 3:
            runners.append({"No": no, "Horse": horse, "Last_6_Runs": last_6})

    if not runners:
        for m in pat_b.finditer(raw_text):
            no = int(m.group(1))
            last_6 = m.group(2).strip()
            horse = re.sub(r"\s*\([A-Z0-9]+\)", "", m.group(3)).strip().upper()
            if 1 <= no <= 14 and "/" in last_6 and len(horse) >= 3:
                runners.append({"No": no, "Horse": horse, "Last_6_Runs": last_6})

    return score_momentum(runners)


def parse_pasted_sectionals(raw_text: str) -> pd.DataFrame:
    rows = []

    # 1. Single-line format: "1 2 HORSE NAME (H123) ... 23.10 11.40 1:09.82"
    for line in raw_text.splitlines():
        m = re.match(r"^(\d{1,2})\s+(\d{1,2})\s+([A-Z][A-Z\s'\-]+?)\s*(?:\([A-Z0-9]+\))?\s+(.+)$", line.strip())
        if m:
            splits = [float(x) for x in re.findall(r"\b\d{2}\.\d{2}\b", m.group(4))]
            time_m = re.search(r"\b\d:\d{2}\.\d{2}\b", m.group(4))
            if len(splits) >= 2:
                # Check if splits are already 400m+200m or individual 200m sub-splits
                last_200 = splits[-1]
                last_400 = splits[-2] if splits[-2] > 20.0 else round(splits[-2] + splits[-1], 2)
                rows.append({
                    "Pos": m.group(1),
                    "No": m.group(2),
                    "Horse": m.group(3).strip().upper(),
                    "Last_400m": last_400,
                    "Last_200m": last_200,
                    "Final_Time": time_m.group(0) if time_m else "",
                })

    # 2. Multi-line Android copy format (splits stacked across lines under HORSE NAME (H123))
    if not rows:
        blocks = re.split(r"(?=\b\d{1,2}\s+\d{1,2}\s+[A-Z][A-Z\s'-]{2,}\s*\([A-Z0-9]+\))", raw_text)
        for blk in blocks:
