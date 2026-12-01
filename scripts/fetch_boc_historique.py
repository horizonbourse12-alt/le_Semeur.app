#!/usr/bin/env python3
"""Historique long des cours : lit les anciens BOC (bfin.brvm.org/boc/BOC_JOUR/BOC_AAAAMMJJ.pdf), séance après séance,
et range les cours de clôture dans data/histo/AAAA.json  ->  { "jj/mm/aaaa": { "SYMBOLE": [clôture, volume], … } }.
Les PDF ne sont PAS conservés (seulement les chiffres). Le script reprend là où il s'est arrêté (dates déjà lues ignorées).
data/histo/journal.json garde, par année, les dates absentes du site (jours fériés ou BOC non publié) et les BOC illisibles,
pour contrôler la couverture avant d'activer les boutons 5 ans / 10 ans dans l'application.

Usage : python3 scripts/fetch_boc_historique.py --annee 2024 [--pause 0.6] [--minutes 300] [--sonde]
        python3 scripts/fetch_boc_historique.py --fichier BOC.pdf          (essai de lecture locale, n'écrit rien)
Nécessite pdftotext (poppler-utils). Stdlib uniquement.
"""
import argparse, datetime as dt, json, os, subprocess, sys, tempfile, time, urllib.error, urllib.request

ICI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ICI)
from fetch_boc import lire_actions, pdf_vers_texte  # noqa: E402

RACINE = os.path.dirname(ICI)
DOSSIER = os.path.join(RACINE, "data", "histo")
URL_PDF = "https://bfin.brvm.org/boc/BOC_JOUR/BOC_{}.pdf"
UA = {"User-Agent": "Mozilla/5.0 (compatible; HBI-histo/1.0; +https://horizonbourse12-alt.github.io/le_Semeur.app/)"}
MIN_TITRES = 25   # en dessous, le BOC est jugé illisible (format différent) et signalé


def telecharger(url):
    """(statut, octets) ; statut : 'ok', 'absent' (404/403) ou 'erreur'."""
    err = None
    for i in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=90) as r:
                return "ok", r.read()
        except urllib.error.HTTPError as e:
            if e.code in (403, 404):
                return "absent", b""
            err = e
        except Exception as e:  # noqa: BLE001
            err = e
        time.sleep(3 + 4 * i)
    print("  erreur réseau :", err)
    return "erreur", b""


def lire_pdf(octets):
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
        f.write(octets)
        chemin = f.name
    try:
        actions = lire_actions(pdf_vers_texte(chemin))
    finally:
        os.remove(chemin)
    # clôture = dernier cours si le titre a été échangé, sinon cours précédent (cours de référence maintenu)
    return {s: [a["dernier"] if a["volume"] else a["veille"], a["volume"]] for s, a in actions.items()}


def charger(chemin, defaut):
    return json.load(open(chemin, encoding="utf-8")) if os.path.exists(chemin) else defaut


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--annee", type=int)
    ap.add_argument("--pause", type=float, default=0.6)
    ap.add_argument("--minutes", type=float, default=300)
    ap.add_argument("--sonde", action="store_true", help="teste seulement quelques dates de l'année (disponibilité des BOC)")
    ap.add_argument("--fichier")
    a = ap.parse_args()
    if a.fichier:
        r = lire_pdf(open(a.fichier, "rb").read())
        print(len(r), "titres lus", list(r.items())[:5])
        return
    os.makedirs(DOSSIER, exist_ok=True)
    chemin = os.path.join(DOSSIER, f"{a.annee}.json")
    data = charger(chemin, {})
    jpath = os.path.join(DOSSIER, "journal.json")
    journal = charger(jpath, {})
    j = journal.setdefault(str(a.annee), {"absents": [], "illisibles": []})
    deja = set(data) | set(j["absents"]) | set(j["illisibles"])
    d, fin = dt.date(a.annee, 1, 1), dt.date(a.annee, 12, 31)
    aujourdhui = dt.datetime.now(dt.timezone.utc).date()
    debut_exec = time.time()
    jours = []
    while d <= min(fin, aujourdhui):
        if d.weekday() < 5:
            jours.append(d)
        d += dt.timedelta(days=1)
    if a.sonde:
        pas = max(1, len(jours) // 6)
        jours = jours[::pas][:6]
    nb_ok = nb_abs = nb_ill = 0
    for d in jours:
        cle = d.strftime("%d/%m/%Y")
        if cle in deja:
            continue
        if time.time() - debut_exec > a.minutes * 60:
            print("Temps imparti atteint : on reprendra à la prochaine exécution.")
            break
        statut, octets = telecharger(URL_PDF.format(d.strftime("%Y%m%d")))
        if statut == "erreur":
            continue   # sera retenté à la prochaine exécution
        if statut == "absent" or not octets.startswith(b"%PDF"):
            j["absents"].append(cle); nb_abs += 1
            continue
        try:
            cours = lire_pdf(octets)
        except Exception as e:  # noqa: BLE001
            print(f"  {cle} : lecture impossible ({e})")
            cours = {}
        if len(cours) < MIN_TITRES:
            j["illisibles"].append(cle); nb_ill += 1
            print(f"  {cle} : {len(cours)} titres lus -> illisible")
        else:
            data[cle] = cours; nb_ok += 1
        if (nb_ok + nb_ill) % 20 == 0:
            json.dump(data, open(chemin, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
        time.sleep(a.pause)
    if not a.sonde:
        data = dict(sorted(data.items(), key=lambda kv: kv[0][6:] + kv[0][3:5] + kv[0][:2]))
        json.dump(data, open(chemin, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    j["absents"] = sorted(set(j["absents"]), key=lambda x: x[6:] + x[3:5] + x[:2])
    j["illisibles"] = sorted(set(j["illisibles"]), key=lambda x: x[6:] + x[3:5] + x[:2])
    if not a.sonde:
        json.dump(journal, open(jpath, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"{a.annee} : {nb_ok} séances lues, {nb_abs} absentes, {nb_ill} illisibles ; total {len(data)} séances enregistrées")
    if a.sonde:
        print("SONDE :", "BOC disponibles" if nb_ok else "aucun BOC lisible", f"({nb_ok} lus / {nb_abs} absents / {nb_ill} illisibles)")


if __name__ == "__main__":
    main()
