# Investment Research Copilot

A local dashboard for researching U.S.-listed stocks and recording decisions. It collects source data, computes checks and historical results in Python, and allows specialist agents to select existing evidence for review. Decisions and outcomes are entered by you.

## Run the demo

Requires Python 3.11 or later. From the project directory:

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[test]'
python -m streamlit run app.py --server.address 127.0.0.1
```

Open the local URL printed by Streamlit, leave **Use offline demo** enabled, and select **Run research**. Open **Report** to inspect the checks and save a decision. Open **Journal** to append an outcome. SQLite stores the history in `.local/research.sqlite3` by default.

## Use live data

Copy `.env.example` to `.env`. Fill in `OPENAI_API_KEY`, `ALPHA_VANTAGE_API_KEY`, and `SEC_USER_AGENT` with a real SEC contact email. Alpha Vantage access must include full adjusted daily history. Disable the demo toggle and enter a ticker and thesis.

Keep the app on localhost. The thesis, horizon, selected public evidence, and check settings are sent to OpenAI in live mode. Journal entries and API keys stay out of model inputs. If you change models, set the input and output rates for that model in USD per million tokens. Costs shown are estimates based on recorded usage.

The report preserves its original data snapshot. **Resume or retry specialist review** retries unfinished model stages against that snapshot. Start another research run to retrieve fresh data or recover from a provider failure during collection. The historical simulation uses up to 756 daily bars and checks session continuity against the NYSE calendar. The default data and strategy choices, including thresholds, lookbacks, and fees, are visible in the dashboard.

## Evidence rules

- Numeric check verdicts come from source values or deterministic calculations. When eligible values disagree for the same reporting period, all are shown and the check is marked **Conflicting evidence**.
- Each specialist can select only IDs from the records supplied to that role. A selection can reference a check only when the ID is already known to support that check. The report renders stored values and SEC excerpts instead of model-generated prose.
- Stale, missing, or malformed data can make a check **Insufficient evidence**. Qualitative excerpts are presented for your review. The dashboard checks provenance and comparability, and source records can still contain errors or later be revised.
- Backtest figures describe the specified simulation. Adjusted opens come from scaling the reported open by the same-day close adjustment factor. Trading costs apply to each simulated fill, and an open position is marked at the final close.

## Verify

```sh
python -m pytest -q
```
