"""Application Streamlit : collecte (Selenium), données brutes (Web Scraper),
tableau de bord et base SQL pour Dakar-Auto et Gaaraas."""
import re
import shutil
import sqlite3
import time
from contextlib import closing
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

BASE = Path(__file__).parent
DB = BASE / "dakar_vehicule.db"
DATA = BASE / "data"

LIEN_KOBO = "https://ee.kobotoolbox.org/x/zrTun8iT"
LIEN_GOOGLE = (
    "https://docs.google.com/forms/d/e/"
    "1FAIpQLSdxswzsXnUuweVOWs_T6xLXnCQLoy4Cke-lZl8YTTfr2D5crQ/viewform?usp=sharing"
)

COLS_DAKAR = ["brand", "model", "year", "condition", "price", "Mileage",
              "Transmission", "Fuel_type", "Owner", "url_image", "vehicule_category"]
COLS_GAARAAS = ["brand", "model", "year", "price", "Mileage", "gearbox_type", "region"]

SOURCES = {
    "Dakar-Auto": {
        "table": "Dakar_auto",
        "cols": COLS_DAKAR,
        "url": "https://dakar-auto.com/senegal/voitures-4?&page={page}",
        "raw": BASE / "data" / "dakar_auto_WebScraper.csv",
    },
    "Gaaraas": {
        "table": "Gaaraas_Dakar",
        "cols": COLS_GAARAAS,
        "url": "https://www.gaaraas.com/fr/users/dakar-auto?page={page}",
        "raw": BASE / "data" / "gaaraas_WebScraper.csv",
    },
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS Dakar_auto(
    brand TEXT, model TEXT, year INTEGER, condition TEXT, price INTEGER,
    Mileage INTEGER, Transmission TEXT, Fuel_type TEXT, Owner TEXT,
    url_image TEXT, vehicule_category TEXT);
CREATE TABLE IF NOT EXISTS Gaaraas_Dakar(
    brand TEXT, model TEXT, year INTEGER, price INTEGER, Mileage INTEGER,
    gearbox_type TEXT, region TEXT);
"""


# --------------------------------------------------------------- base SQL
def init_db():
    with closing(sqlite3.connect(DB)) as con, con:
        con.executescript(SCHEMA)


def save(table, df):
    """Ajoute les nouvelles lignes à la table (sans doublons). Renvoie le nombre ajouté."""
    init_db()
    with closing(sqlite3.connect(DB)) as con, con:
        old = pd.read_sql(f"SELECT * FROM {table}", con)
        merged = pd.concat([old, df], ignore_index=True).drop_duplicates()
        con.execute(f"DELETE FROM {table}")
        merged.to_sql(table, con, if_exists="append", index=False)
    return len(merged) - len(old)


# --------------------------------------------------------------- nettoyage
def to_int(text):
    """'9 500 000 F CFA' -> 9500000 ; texte sans chiffre -> 0 (valeur manquante)."""
    digits = re.sub(r"\D", "", str(text or ""))
    return int(digits) if digits else 0


TWO_WORD_BRANDS = {"Land Rover", "Alfa Romeo", "Great Wall"}


def clean_dakar(raw):
    tokens = raw["title"].split()
    has_year = bool(tokens) and re.fullmatch(r"\d{4}", tokens[-1]) is not None
    words = tokens[:-1] if has_year else tokens
    n = 2 if " ".join(words[:2]) in TWO_WORD_BRANDS else 1
    return {
        "brand": " ".join(words[:n]) or None,
        "model": " ".join(words[n:]),
        "year": int(tokens[-1]) if has_year else 0,
        "condition": raw["condition"].strip(),
        "price": to_int(raw["price"]),
        "Mileage": to_int(raw["mileage"]) if "km" in raw["mileage"].lower() else 0,
        "Transmission": raw["transmission"].strip(),
        "Fuel_type": raw["fuel"].strip(),
        "Owner": raw["owner"].strip().removeprefix("Par ").strip(),
        "url_image": raw["img"],
        "vehicule_category": " ".join(raw["category"].split()),
    }



def clean_gaaraas(raw):
    tokens = raw["title"].split()
    has_year = bool(tokens) and re.fullmatch(r"\d{4}", tokens[0]) is not None
    rest = tokens[1:] if has_year else tokens
    n = 2 if " ".join(rest[:2]) in TWO_WORD_BRANDS else 1
    return {
        "brand": " ".join(rest[:n]) or None,
        "model": " ".join(rest[n:]),
        "year": int(tokens[0]) if has_year else 0,
        "price": to_int(raw["price"]),
        "Mileage": to_int(raw["mileage"]),
        "gearbox_type": raw["gearbox"].strip(),
        "region": raw["region"].strip(),
    }


# --------------------------------------------------------------- scraping
def make_driver():
    from selenium import webdriver
    from selenium.webdriver.chrome.service import Service

    options = webdriver.ChromeOptions()
    for arg in ("--headless=new", "--no-sandbox", "--disable-dev-shm-usage",
                "--window-size=1366,900"):
        options.add_argument(arg)
    chromium = shutil.which("chromium") or shutil.which("chromium-browser")
    if chromium:
        options.binary_location = chromium
    chromedriver = shutil.which("chromedriver")
    service = Service(chromedriver) if chromedriver else Service()
    return webdriver.Chrome(service=service, options=options)


def extract_dakar(card):
    from selenium.webdriver.common.by import By

    css = lambda sel: card.find_element(By.CSS_SELECTOR, sel)
    attrs = card.find_elements(By.CSS_SELECTOR, "li.listing-card__attribute")
    return {
        "title": css("h2.listing-card__header__title").text,
        "condition": css("small.badge.badge-pill.badge-primary").text,
        "price": css("h3.listing-card__header__price").text,
        "mileage": card.find_elements(By.TAG_NAME, "li")[1].text,
        "transmission": attrs[-2].text,
        "fuel": attrs[-1].text,
        "owner": css("p.time-author").text,
        "img": css("img.img-fluid").get_attribute("src"),
        "category": css("h4.listing-card__header__category").text,
    }


def extract_gaaraas(card):
    from selenium.webdriver.common.by import By

    css = lambda sel: card.find_element(By.CSS_SELECTOR, sel)
    return {
        "title": css("div.specification-section h4").text,
        "price": css("span.price").text,
        "mileage": css("div.ad-vehicle-mileage").text,
        "gearbox": css("div.transmission span").text,
        "region": css("div.location").text,
    }


PARSERS = {
    "Dakar-Auto": ("[class='listing-card']", extract_dakar, clean_dakar),
    "Gaaraas": ("[class='common-ad-card ']", extract_gaaraas, clean_gaaraas),
}


def scrape(source, first_page, last_page, on_progress):
    from selenium.webdriver.common.by import By

    selector, extract, clean = PARSERS[source]
    cfg = SOURCES[source]
    rows, empty_pages = [], []
    driver = make_driver()
    try:
        total = last_page - first_page + 1
        for i, page in enumerate(range(first_page, last_page + 1), start=1):
            driver.get(cfg["url"].format(page=page))
            time.sleep(2)
            cards = driver.find_elements(By.CSS_SELECTOR, selector)
            if not cards:
                empty_pages.append(page)
            for card in cards:
                try:
                    rows.append(clean(extract(card)))
                except Exception:      # annonce incomplète : on l'ignore
                    continue
            on_progress(i / total, f"Page {page} : {len(cards)} annonces")
    finally:
        driver.quit()
    df = pd.DataFrame(rows, columns=cfg["cols"]).drop_duplicates()
    return df, empty_pages


# --------------------------------------------------------------- données
@st.cache_data
def load_table(table, db_version):
    with closing(sqlite3.connect(DB)) as con:
        df = pd.read_sql(f"SELECT * FROM {table}", con)
    # marques en deux mots coupées par le premier scraping (Land Rover, Alfa Romeo)
    land = (df["brand"].isin(["Land", "Range"]) & df["model"].fillna("").str.startswith("Rover")) \
        | df["brand"].eq("Rover")
    df.loc[land, "brand"] = "Land Rover"
    df.loc[df["brand"].eq("Alfa"), "brand"] = "Alfa Romeo"
    # 0 = valeur manquante dans la base : on le traduit pour les calculs
    df["price"] = df["price"].where(df["price"] > 0)
    df["year"] = df["year"].where(df["year"].between(1980, 2027))
    neuf = df["condition"].eq("Neuf") if "condition" in df else False
    df["Mileage"] = df["Mileage"].where((df["Mileage"] > 0) | neuf)
    return df.drop_duplicates()


@st.cache_data
def load_raw(path):
    return pd.read_csv(path, encoding="utf-8-sig")


def db_version():
    return DB.stat().st_mtime if DB.exists() else 0


# --------------------------------------------------------------- graphiques
def bar(series, title):
    d = series.rename_axis("label").reset_index(name="n")
    chart = (alt.Chart(d).mark_bar()
             .encode(x=alt.X("n:Q", title=None),
                     y=alt.Y("label:N", sort="-x", title=None,
                             axis=alt.Axis(labelOverlap=False, labelLimit=200)),
                     tooltip=["label", "n"])
             .properties(title=title, height=max(120, 26 * len(d))))
    st.altair_chart(chart, width="stretch")


def dashboard_for(source):
    cfg = SOURCES[source]
    df = load_table(cfg["table"], db_version())
    if df.empty:
        st.info("Aucune donnée : lance un scraping ou ajoute des lignes dans la base.")
        return
    gear = "Transmission" if "Transmission" in df else "gearbox_type"

    c1, c2 = st.columns(2)
    marques = c1.multiselect("Marques", sorted(df["brand"].dropna().unique()))
    annees = df["year"].dropna()
    if annees.nunique() > 1:
        lo, hi = int(annees.min()), int(annees.max())
        plage = c2.slider("Année", lo, hi, (lo, hi))
        df = df[df["year"].isna() | df["year"].between(*plage)]
    if marques:
        df = df[df["brand"].isin(marques)]
    if df.empty:
        st.warning("Aucune annonce avec ces filtres.")
        return

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Annonces", f"{len(df):,}".replace(",", " "))
    k2.metric("Prix médian (FCFA)", f"{df['price'].median() / 1e6:.1f} M".replace(".", ","))
    k3.metric("Km médian", f"{df['Mileage'].median():,.0f}".replace(",", " "))
    k4.metric("Année médiane", f"{df['year'].median():.0f}")

    a, b = st.columns(2)
    with a:
        bar(df["brand"].value_counts().head(10), "10 marques les plus fréquentes")
    with b:
        par_marque = df.groupby("brand")["price"].agg(["median", "size"])
        top = par_marque[par_marque["size"] >= 5]["median"].nlargest(10)
        if top.empty:
            st.caption("Pas assez d'annonces par marque (minimum 5) pour le prix médian.")
        else:
            bar(top.round(), "Prix médian par marque (au moins 5 annonces)")

    prix = df["price"].dropna()
    prix = prix[prix <= prix.quantile(0.99)]
    hist = (alt.Chart(prix.to_frame()).mark_bar()
            .encode(alt.X("price:Q", bin=alt.Bin(maxbins=30), title="Prix (FCFA)"),
                    alt.Y("count()", title="Annonces"))
            .properties(title="Distribution des prix (1 % les plus chers exclus)", height=260))
    c, d = st.columns(2)
    c.altair_chart(hist, width="stretch")
    with d:
        bar(df[gear].value_counts(), "Transmission")

    e, f = st.columns(2)
    with e:
        if "Fuel_type" in df:
            bar(df["Fuel_type"].value_counts(), "Carburant")
        else:
            bar(df["region"].value_counts(), "Région de vente")
    with f:
        if "vehicule_category" in df:
            bar(df["vehicule_category"].value_counts().head(8), "Catégories")

    nuage = df.dropna(subset=["price", "Mileage"])
    nuage = nuage[(nuage["price"] <= nuage["price"].quantile(0.99))
                  & (nuage["Mileage"] <= nuage["Mileage"].quantile(0.99))]
    if not nuage.empty:
        sc = (alt.Chart(nuage).mark_circle(opacity=0.4, size=30)
              .encode(x=alt.X("Mileage:Q", title="Kilométrage"),
                      y=alt.Y("price:Q", title="Prix (FCFA)"),
                      color=alt.Color(f"{gear}:N", title="Transmission"),
                      tooltip=["brand", "model", "year", "price", "Mileage"])
              .properties(title="Prix selon le kilométrage", height=320))
        st.altair_chart(sc, width="stretch")
    st.caption("Les valeurs manquantes (prix, année ou kilométrage à 0 dans la base) "
               "sont ignorées dans les calculs.")


# --------------------------------------------------------------- pages
st.set_page_config(page_title="Voitures à Dakar", page_icon="🚗", layout="wide")
init_db()

PAGES = ["Scraping", "Données brutes", "Tableau de bord", "Base de données", "Évaluation"]
page = st.sidebar.radio("Menu", PAGES)
st.title(page)

if page == "Scraping":
    st.write("Collecte des annonces avec Selenium sur plusieurs pages ; les données "
             "nettoyées sont enregistrées dans la base SQL.")
    source = st.selectbox("Source", list(SOURCES))
    c1, c2 = st.columns(2)
    debut = c1.number_input("Première page", 1, 500, 1)
    fin = c2.number_input("Dernière page", 1, 500, 3)
    if fin < debut:
        st.error("La dernière page doit être supérieure ou égale à la première.")
    elif fin - debut + 1 > 30:
        st.warning("Chaque page prend environ 2 à 3 secondes : "
                   "garde 30 pages au plus par lancement.")
    elif st.button("Lancer le scraping", type="primary"):
        barre = st.progress(0.0, text="Démarrage du navigateur...")
        try:
            df, vides = scrape(source, int(debut), int(fin),
                               lambda p, t: barre.progress(p, text=t))
        except Exception as err:
            barre.empty()
            st.error(f"Le scraping a échoué : {err}")
        else:
            barre.empty()
            if df.empty:
                st.warning("Aucune annonce récupérée : le site a peut-être changé "
                           "ou bloque le navigateur automatique.")
            else:
                ajoutees = save(SOURCES[source]["table"], df)
                st.success(f"{len(df)} annonces récupérées, {ajoutees} nouvelles "
                           f"ajoutées à la table {SOURCES[source]['table']}.")
                st.dataframe(df, width="stretch")
            if vides:
                st.caption(f"Pages sans annonces : {vides}")

elif page == "Données brutes":
    st.write("Données brutes (non nettoyées) obtenues avec l'outil no-code Web Scraper.")
    for nom, cfg in SOURCES.items():
        st.subheader(nom)
        fichier = cfg["raw"]
        if not fichier.exists():
            st.info(f"Fichier introuvable : {fichier.name}")
            continue
        brut = load_raw(fichier)
        st.caption(f"{len(brut):,} lignes · {fichier.stat().st_size / 1e6:.1f} Mo".replace(",", " "))
        st.dataframe(brut.head(200), width="stretch")
        st.download_button(f"Télécharger {fichier.name}", fichier.read_bytes(),
                           fichier.name, "text/csv", key=nom)

elif page == "Tableau de bord":
    st.write("Données nettoyées collectées avec Selenium et stockées dans la base SQL.")
    tabs = st.tabs(list(SOURCES))
    for tab, nom in zip(tabs, SOURCES):
        with tab:
            dashboard_for(nom)

elif page == "Base de données":
    st.write("Base SQLite `dakar_vehicule.db` : une table par source de données.")
    with closing(sqlite3.connect(DB)) as con:
        for cfg in SOURCES.values():
            n = con.execute(f"SELECT COUNT(*) FROM {cfg['table']}").fetchone()[0]
            st.markdown(f"**{cfg['table']}** : {n} lignes · colonnes : "
                        + ", ".join(f"`{c}`" for c in cfg["cols"]))
    requete = st.text_area(
        "Requête SQL (SELECT uniquement)",
        "SELECT brand, COUNT(*) AS annonces, ROUND(AVG(price)) AS prix_moyen\n"
        "FROM Dakar_auto WHERE price > 0\nGROUP BY brand ORDER BY annonces DESC LIMIT 10",
        height=120)
    if st.button("Exécuter"):
        if not requete.strip().lower().startswith("select"):
            st.error("Seules les requêtes SELECT sont autorisées.")
        else:
            try:
                with closing(sqlite3.connect(DB.resolve().as_uri() + "?mode=ro",
                                             uri=True)) as con:
                    st.dataframe(pd.read_sql(requete, con), width="stretch")
            except Exception as err:
                st.error(f"Requête invalide : {err}")
    st.download_button("Télécharger la base (.db)", DB.read_bytes(), DB.name,
                       "application/octet-stream")

else:
    st.write("Aide-nous à améliorer l'application en répondant à l'un des deux formulaires.")
    st.link_button("Formulaire Kobo", LIEN_KOBO)
    st.link_button("Formulaire Google Forms", LIEN_GOOGLE)
