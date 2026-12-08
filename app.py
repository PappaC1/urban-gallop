import re
import pandas as pd
import streamlit as st

st.set_page_config(page_title="HKJC Strong Finish & Card Analyzer", page_icon="🏇", layout="centered")

st.title("🏇 HKJC Strong Finish & Card Analyzer")

# Initialize session state to store data across tabs
if "racecard_df" not in st.session_state:
    st.session_state.racecard_df = pd.DataFrame()

if "sectionals_df" not in st.session_state:
    st.session_state.sectionals_df = pd.DataFrame()


# --- PARSER 1: HKJC RACECARD ---
def parse_racecard(raw_text: str) -> pd.DataFrame:
    lines = [line.strip() for line in raw_text.splitlines() if line.strip()]
    runners = []

    # Matches HKJC Racecard rows: Horse No, Last 6 Runs (e.g. 7/3/3/12/5/3), Horse Name
    row_pattern = re.compile(r"^(\d{1,2})\s+([\d/A-Z-]+)\s+([A-Z][A-Z\s'-]+?)(?:\s+[A-Z0-9]{4})?$")

    for i, line in enumerate(lines):
        m = row_pattern.match(line)
        if m:
            no = int(m.group(1))
            last_6 = m.group(2)
            horse = m.group(3).strip()

            # Score Last 6 Runs (lower finishing positions = higher score)
            runs = [int(x) for x in last_6.split("/") if x.isdigit()]
            if runs:
                # Weight recent runs slightly higher
                weights = [1.5, 1.3, 1.1, 1.0, 0.9, 0.8][: len(runs)]
                score = sum((15 - min(r, 14)) * w for r, w in zip(runs, weights)) / len(runs)
            else:
                score = 0.0

            runners.append({
                "No": no,
                "Horse": horse,
                "Last_6_Runs": last_6,
                "Card_Score": round(score, 1),
            })

    # Fallback flexible parser if mobile copy splits columns onto separate lines
    if not runners:
        for i in range(len(lines) - 2):
            if lines[i].isdigit() and 1 <= int(lines[i]) <= 14:
                if "/" in lines[i + 1]:
                    no = int(lines[i])
                    last_6 = lines[i + 1]
                    horse = re.sub(r"\s+[A-Z]\d{3}$", "", lines[i + 2]).strip()
                    if horse.isupper() and len(horse) > 2:
                        runs = [int(x) for x in last_6.split("/") if x.isdigit()]
                        weights = [1.5, 1.3, 1.1, 1.0, 0.9, 0.8][: len(runs)]
                        score = (
                            sum((15 - min(r, 14)) * w for r, w in zip(runs, weights)) / len(runs)
                            if runs
                            else 0.0
                        )
                        runners.append({
                            "No": no,
                            "Horse": horse,
                            "Last_6_Runs": last_6,
                            "Card_Score": round(score, 1),
                        })

    df = pd.DataFrame(runners).drop_duplicates(subset=["Horse"])
    if not df.empty:
        df = df.sort_values(by="Card_Score", ascending=False).reset_index(drop=True)
    return df


# --- PARSER 2: HKJC SECTIONAL TIMES ---
def parse_sectionals(raw_text: str) -> pd.DataFrame:
    lines = [line.strip() for line in raw_text.splitlines() if line.strip()]
    records = []

    # Detect horse names followed by sectional times (e.g. 23.25 / 11.77)
    horse_header = re.compile(r"^(?:\d+\s+)?([A-Z][A-Z\s'-]{2,})(?:\([A-Z0-9]+\))?$")
    split_pattern = re.compile(r"\b(2[1-6]\.\d{2})\b")
    last200_pattern = re.compile(r"\b(1[0-4]\.\d{2})\b")

    current_horse = None
    buffer_lines = []

    for line in lines:
        # Skip common HKJC footer/header noise
        if any(skip in line for skip in ["Copyright", "FAQ", "Jockey Club", "Sectional Time"]):
            continue

        m = horse_header.match(line)
        if m and len(m.group(1).strip()) >= 3 and not any(ch.isdigit() for ch in m.group(1)):
            if current_horse and buffer_lines:
                block = " ".join(buffer_lines)
                s400 = [float(x) for x in split_pattern.findall(block)]
                s200 = [float(x) for x in last200_pattern.findall(block)]
                if s400:
                    last_400 = s400[-1]
                    last_200 = s200[-1] if s200 else round(last_400 / 2, 2)
                    # Strong finish score: faster than 23.50s yields higher points
                    sec_score = max(0.0, round((24.00 - last_400) * 1.5 + (12.00 - last_200), 2))
                    records.append({
                        "Horse": current_horse,
                        "Sec_Score": sec_score,
                        "Last_400m": last_400,
                        "Last_200m": last_200,
                    })
            current_horse = m.group(1).strip()
            buffer_lines = []
        elif current_horse:
            buffer_lines.append(line)

    # Flush last horse
    if current_horse and buffer_lines:
        block = " ".join(buffer_lines)
        s400 = [float(x) for x in split_pattern.findall(block)]
        s200 = [float(x) for x in last200_pattern.findall(block)]
        if s400:
            last_400 = s400[-1]
            last_200 = s200[-1] if s200 else round(last_400 / 2, 2)
            sec_score = max(0.0, round((24.00 - last_400) * 1.5 + (12.00 - last_200), 2))
            records.append({
                "Horse": current_horse,
                "Sec_Score": sec_score,
                "Last_400m": last_400,
                "Last_200m": last_200,
            })

    return pd.DataFrame(records)


# --- TABS ---
tab1, tab2, tab3 = st.tabs([
    "🔮 Rank HKJC Racecard",
    "⚡ Analyze Sectionals",
    "🏆 Combined Final Picks",
])

# === TAB 1: RACECARD ===
with tab1:
    st.markdown("**Step 1:** Open HKJC Racecard on Android → **Select All & Copy** → Paste below:")
    card_text = st.text_area("Paste HKJC Racecard here:", height=160, key="card_input")

    if st.button("⚡ Rank Racecard Runners", type="primary", use_container_width=True):
        if card_text.strip():
            df_card = parse_racecard(card_text)
            if not df_card.empty:
                st.session_state.racecard_df = df_card
                st.success(f"Loaded {len(df_card)} runners from today's Racecard!")
            else:
                st.error("Could not detect runners. Make sure you copied the full HKJC Racecard page.")

    if not st.session_state.racecard_df.empty:
        st.dataframe(st.session_state.racecard_df, use_container_width=True, hide_index=True)

# === TAB 2: SECTIONALS ===
with tab2:
    st.markdown("**Step 2:** Open past HKJC Sectional Time page → **Select All & Copy** → Paste below:")
    st.caption("💡 Tip: You can paste multiple past races one by one—the app keeps and matches all runners from Step 1.")

    sec_text = st.text_area("Paste HKJC Sectional Table here:", height=160, key="sec_input")

    col1, col2 = st.columns([3, 1])
    with col1:
        add_btn = st.button("🧨 Add & Rank Strong Finishers", type="primary", use_container_width=True)
    with col2:
        clear_btn = st.button("🗑️ Clear", use_container_width=True)

    if clear_btn:
        st.session_state.sectionals_df = pd.DataFrame()
        st.rerun()

    if add_btn and sec_text.strip():
        new_sec = parse_sectionals(sec_text)
        if not new_sec.empty:
            combined_sec = pd.concat([st.session_state.sectionals_df, new_sec], ignore_index=True)
            # Keep each horse's fastest Last_400m split if pasted across multiple races
            combined_sec = (
                combined_sec.sort_values(by="Last_400m", ascending=True)
                .drop_duplicates(subset=["Horse"], keep="first")
                .reset_index(drop=True)
            )
            st.session_state.sectionals_df = combined_sec
            st.success(f"Added sectional data! Total unique horses stored: {len(combined_sec)}")
        else:
            st.error("No sectional splits found in pasted text.")

    if not st.session_state.sectionals_df.empty:
        only_todays = st.checkbox(
            "Show ONLY horses running in Step 1 Racecard",
            value=not st.session_state.racecard_df.empty,
        )
        display_sec = st.session_state.sectionals_df.copy()

        if only_todays and not st.session_state.racecard_df.empty:
            todays_horses = set(st.session_state.racecard_df["Horse"].str.upper())
            display_sec = display_sec[display_sec["Horse"].str.upper().isin(todays_horses)]

        display_sec = display_sec.sort_values(by="Sec_Score", ascending=False).reset_index(drop=True)
        st.dataframe(display_sec, use_container_width=True, hide_index=True)

# === TAB 3: COMBINED RANKINGS ===
with tab3:
    st.subheader("🏆 Combined Racecard + Sectional Selections")

    if st.session_state.racecard_df.empty:
        st.info("Paste tomorrow's Racecard in **Step 1** first.")
    else:
        final_df = st.session_state.racecard_df.copy()

        if not st.session_state.sectionals_df.empty:
            final_df = pd.merge(
                final_df,
                st.session_state.sectionals_df[["Horse", "Sec_Score", "Last_400m", "Last_200m"]],
                on="Horse",
                how="left",
            )
            final_df["Sec_Score"] = final_df["Sec_Score"].fillna(0.0)
            # Combined Score = Card Form Score + (Sectional Score * 2)
            final_df["Total_Score"] = (final_df["Card_Score"] + final_df["Sec_Score"] * 2).round(2)
            final_df = final_df.sort_values(by="Total_Score", ascending=False).reset_index(drop=True)
        else:
            st.warning("No sectionals added yet in Step 2—showing Racecard rankings only.")

        st.dataframe(final_df, use_container_width=True, hide_index=True)
