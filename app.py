import re
import pandas as pd
import requests
from bs4 import BeautifulSoup
import streamlit as st

st.set_page_config(page_title="HKJC Strong Finish & Card Analyzer", page_icon="🏇", layout="centered")
st.title("🏇 HKJC Strong Finish & Card Analyzer")

if "racecard_df" not in st.session_state:
    st.session_state.racecard_df = pd.DataFrame()

if "sectionals_df" not in st.session_state:
    st.session_state.sectionals_df = pd.DataFrame()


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
        return nums[0] if nums else 7

    def calc_score(row):
        runs = str(row["Last_6_Runs"]).split("/")
        base = 15.0 - (min(row["Last_Pos"], 12) * 1.1)
        bonus = runs.count("1") * 3.0 + runs.count("2") * 1.8 + runs.count("3") * 1.0
        return round(base + bonus, 2)

    df["Last_Pos"] = df["Last_6_Runs"].apply(calc_pos)
    df["Momentum_Score"] = df.apply(calc_score, axis=1)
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
    p_en = "https://racing.hkjc.com/en-us/local/information"
    p_old = "https://racing.hkjc.com/racing/information/English/Racing"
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
    p_en = "https://racing.hkjc.com/en-us/local/information"
    p_old = "https://racing.hkjc.com/racing/information/English/Racing"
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


def parse_pasted_racecard(raw_text: str) -> pd.DataFrame:
    runners = []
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

    for line in raw_text.splitlines():
        m = re.match(r"^(\d{1,2})\s+(\d{1,2})\s+([A-Z][A-Z\s'\-]+?)\s*(?:\([A-Z0-9]+\))?\s+(.+)$", line.strip())
        if m:
            splits = [float(x) for x in re.findall(r"\b\d{2}\.\d{2}\b", m.group(4))]
            time_m = re.search(r"\b\d:\d{2}\.\d{2}\b", m.group(4))
            if len(splits) >= 2:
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

    if not rows:
        blocks = re.split(r"(?=\b\d{1,2}\s+\d{1,2}\s+[A-Z][A-Z\s'-]{2,}\s*\([A-Z0-9]+\))", raw_text)
        for blk in blocks:
            hdr = re.search(r"\b(\d{1,2})\s+(\d{1,2})\s+([A-Z][A-Z\s'-]{2,}?)\s*\([A-Z0-9]+\)", blk)
            if hdr:
                pos = hdr.group(1)
                no = hdr.group(2)
                horse = hdr.group(3).strip().upper()

                sub200 = [float(x) for x in re.findall(r"\b(1[0-4]\.\d{2})\b", blk)]
                sub400 = [float(x) for x in re.findall(r"\b(2[1-6]\.\d{2})\b", blk)]
                time_m = re.search(r"\b\d:\d{2}\.\d{2}\b", blk)

                if len(sub200) >= 2:
                    last_200 = sub200[-1]
                    last_400 = round(sub200[-2] + sub200[-1], 2)
                elif sub400:
                    last_400 = sub400[-1]
                    last_200 = sub200[-1] if sub200 else round(last_400 / 2, 2)
                else:
                    continue

                rows.append({
                    "Pos": pos,
                    "No": no,
                    "Horse": horse,
                    "Last_400m": last_400,
                    "Last_200m": last_200,
                    "Final_Time": time_m.group(0) if time_m else "",
                })

    if not rows:
        return pd.DataFrame()
    return score_hkjc_df(pd.DataFrame(rows))


tab1, tab2, tab3 = st.tabs([
    "🔮 Step 1: Racecard",
    "⚡ Step 2: Sectionals",
    "🏆 Combined Final Picks",
])

with tab1:
    st.markdown("**Option A: Auto-Pull HKJC Racecard**")
    c1, c2, c3 = st.columns([2, 1, 1])
    with c1:
        up_date = st.text_input("Date (DD/MM/YYYY)", value="09/12/2026", key="up_date")
    with c2:
        up_venue = st.selectbox("Track", options=["HV", "ST"], index=0, key="up_venue")
    with c3:
        up_race = st.number_input("Race", min_value=1, max_value=11, value=1, key="up_race")

    if st.button("🔮 Auto-Pull Racecard", use_container_width=True):
        up_df = get_upcoming_card(up_date, up_venue, up_race)
        if up_df.empty:
            st.warning("HKJC blocked direct scrape — use Option B below to paste the copied Racecard.")
        else:
            st.session_state.racecard_df = up_df
            st.success(f"Loaded {len(up_df)} runners!")

    st.divider()
    st.markdown("**Option B: Paste Copied HKJC Racecard (Android Select All -> Copy)**")
    card_paste = st.text_area("Paste HKJC Racecard here:", height=150, key="card_paste")
    if st.button("⚡ Rank Racecard Runners", type="primary", use_container_width=True):
        if card_paste.strip():
            df_card = parse_pasted_racecard(card_paste)
            if not df_card.empty:
                st.session_state.racecard_df = df_card
                st.success(f"Loaded {len(df_card)} runners from pasted Racecard!")
            else:
                st.error("Could not detect runners. Make sure you copied the Racecard table.")

    if not st.session_state.racecard_df.empty:
        st.dataframe(st.session_state.racecard_df, use_container_width=True, hide_index=True)

with tab2:
    st.markdown("**Option A: Auto-Pull Past Race Sectionals**")
    sc1, sc2, sc3 = st.columns([2, 1, 1])
    with sc1:
        date_input = st.text_input("Past Race Date (DD/MM/YYYY)", value="09/12/2026", key="sec_date")
    with sc2:
        venue_input = st.selectbox("Track", options=["HV", "ST"], index=0, key="sec_venue")
    with sc3:
        race_number = st.number_input("Race", min_value=1, max_value=11, value=1, key="sec_race")

    p1, p2 = st.columns(2)
    with p1:
        pull_single = st.button("🚀 Pull Single Race", use_container_width=True)
    with p2:
        pull_full = st.button("⚡ Pull Full Meeting (R1-10)", type="primary", use_container_width=True)

    if pull_single:
        pulled_sec = scrape_hkjc_race(date_input, venue_input, race_number)
        if pulled_sec.empty:
            st.warning("No sectional data returned — check the date/track or use Option B below.")
        else:
            pulled_sec["Race_Date"] = date_input
            combined = pd.concat([st.session_state.sectionals_df, pulled_sec], ignore_index=True)
            st.session_state.sectionals_df = (
                combined.sort_values(by="Strong_Finish_Score", ascending=False)
                .drop_duplicates(subset=["Horse"], keep="first")
                .reset_index(drop=True)
            )
            st.success(f"Added {len(pulled_sec)} runners from {date_input} R{race_number}!")

    if pull_full:
        progress = st.progress(0, text=f"Pulling {date_input} ({venue_input}) Races 1 to 10...")
        all_races = []
        races_found = 0
        for r in range(1, 11):
            progress.progress(r * 10, text=f"Fetching Race {r} of 10...")
            df_r = scrape_hkjc_race(date_input, venue_input, r)
            if not df_r.empty:
                df_r["Race_Date"] = date_input
                all_races.append(df_r)
                races_found += 1
        progress.empty()

        if not all_races:
            st.warning(f"No sectional data found for {date_input} ({venue_input}). Verify Track (HV vs ST) and Date.")
        else:
            meeting_df = pd.concat(all_races, ignore_index=True)
            combined = pd.concat([st.session_state.sectionals_df, meeting_df], ignore_index=True)
            st.session_state.sectionals_df = (
                combined.sort_values(by="Strong_Finish_Score", ascending=False)
                .drop_duplicates(subset=["Horse"], keep="first")
                .reset_index(drop=True)
            )
            st.success(
                f"Loaded {races_found} races ({len(meeting_df)} runners) from {date_input}! "
                f"Total unique horses stored: {len(st.session_state.sectionals_df)}"
            )

    st.divider()
    st.markdown("**Option B: Paste Copied HKJC Sectional Table (Supports Multiple Races)**")
    hk_paste = st.text_area("Paste HKJC Sectional Table here:", height=150, key="sec_paste")

    b1, b2 = st.columns([3, 1])
    with b1:
        add_paste = st.button("🧨 Add & Rank Strong Finishers", use_container_width=True)
    with b2:
        clear_sec = st.button("🗑️ Clear", use_container_width=True)

    if clear_sec:
        st.session_state.sectionals_df = pd.DataFrame()
        st.rerun()

    if add_paste and hk_paste.strip():
        df_pasted = parse_pasted_sectionals(hk_paste)
        if df_pasted.empty:
            st.warning("No sectional rows detected. Make sure horse names and splits are included.")
        else:
            df_pasted["Race_Date"] = "Pasted"
            combined = pd.concat([st.session_state.sectionals_df, df_pasted], ignore_index=True)
            st.session_state.sectionals_df = (
                combined.sort_values(by="Strong_Finish_Score", ascending=False)
                .drop_duplicates(subset=["Horse"], keep="first")
                .reset_index(drop=True)
            )
            st.success(f"Added {len(df_pasted)} horses! Total stored: {len(st.session_state.sectionals_df)}")

    if not st.session_state.sectionals_df.empty:
        only_card = st.checkbox(
            "Filter to ONLY horses in Step 1 Racecard",
            value=not st.session_state.racecard_df.empty,
        )
        show_sec = st.session_state.sectionals_df.copy()
        if only_card and not st.session_state.racecard_df.empty:
            card_names = set(st.session_state.racecard_df["Horse"].str.upper())
            show_sec = show_sec[show_sec["Horse"].str.upper().isin(card_names)]
        st.dataframe(show_sec, use_container_width=True, hide_index=True)


with tab3:
    st.subheader("🏆 Combined Final Picks")
    if st.session_state.racecard_df.empty:
        st.info("Load or paste today's Racecard in **Step 1** first.")
    else:
        final_df = st.session_state.racecard_df.copy()
        if not st.session_state.sectionals_df.empty:
            sec_cols = ["Horse", "Strong_Finish_Score", "Last_400m", "Last_200m"]
            final_df = pd.merge(final_df, st.session_state.sectionals_df[sec_cols], on="Horse", how="left")
            final_df["Strong_Finish_Score"] = final_df["Strong_Finish_Score"].fillna(0.0)
            final_df["Combined_Score"] = (
                final_df["Momentum_Score"] + (final_df["Strong_Finish_Score"] * 1.5)
            ).round(2)
            final_df = final_df.sort_values(by="Combined_Score", ascending=False).reset_index(drop=True)

            # Put key columns first for mobile screen
            front_cols = ["No", "Horse", "Combined_Score", "Last_400m", "Strong_Finish_Score", "Momentum_Score", "Last_6_Runs"]
            final_df = final_df[[c for c in front_cols if c in final_df.columns]]
        else:
            st.warning("No sectionals loaded in Step 2 yet — showing Racecard Momentum rankings only.")
            final_df["Combined_Score"] = final_df["Momentum_Score"]
            front_cols = ["No", "Horse", "Combined_Score", "Last_6_Runs", "Last_Pos"]
            final_df = final_df[[c for c in front_cols if c in final_df.columns]]

        # Show Top 3 Picks summary banner
        top3 = final_df.head(3)
        picks_text = " | ".join([f"**#{int(r['No'])} {r['Horse']}** ({r['Combined_Score']})" for _, r in top3.iterrows()])
        st.success(f"🎯 **Top 3 Selections:** {picks_text}")

        st.dataframe(final_df, use_container_width=True, hide_index=True)
