# Streamlit Application: Cars in Dakar

- `app.py`: The Streamlit application (5 pages: Scraping, Raw Data, Dashboard, Database, and Evaluation).
- `dakar_vehicule.db`: SQLite database (tables: `Dakar_auto` and `Gaaraas_Dakar`).
- `data/`: Raw CSV files collected using the Web Scraper tool.
- `requirements.txt`: Python dependencies.
- `packages.txt`: Chromium installation for Streamlit Community Cloud.

### Run Locally

Install the required Python libraries:

```bash
pip install -r requirements.txt
```

Then launch the application:

```bash
streamlit run app.py
```

**Note:** Google Chrome is required to run the scraping functionality locally.
