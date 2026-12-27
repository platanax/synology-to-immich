#!/usr/bin/env python3
"""Recreate Synology Photos albums in Immich, for one or several accounts.

Inputs:
  - a JSON export of the synofoto database (see export_synology.sh / .sql);
  - a spaces settings file (see espaces.exemple.json) telling, for each
    Synology owner, which Immich account and which folder (as mounted inside
    the Immich container) correspond to it.

By default the script only SIMULATES; add --apply to actually create albums.
"""
import argparse
import getpass
import json
import sys
import unicodedata
import urllib.error
import urllib.request


def charger_espaces(chemin):
    """Read the settings file -> {Synology space: (Immich account, folder)}"""
    try:
        with open(chemin, encoding="utf-8-sig") as f:
            brut = json.load(f)["espaces"]
        espaces = {nom: (v["compte_immich"], v["dossier"].rstrip("/"))
                   for nom, v in brut.items()}
    except FileNotFoundError:
        sys.exit(f"Settings file not found: {chemin} "
                 f"(copy espaces.exemple.json and adapt it)")
    except (KeyError, TypeError, ValueError, AttributeError) as e:
        sys.exit(f"Invalid settings file ({chemin}): {e!r}")
    if not espaces:
        sys.exit("The settings file contains no space.")
    return espaces


def nfc(texte):
    return unicodedata.normalize("NFC", texte)


class Immich:
    def __init__(self, url, compte, cle):
        self.url = url.rstrip("/") + "/api"
        self.compte = compte
        self.entetes = {"x-api-key": cle, "Content-Type": "application/json",
                        "Accept": "application/json"}
        self._index = None

    def appel(self, method, chemin, corps=None):
        data = json.dumps(corps).encode() if corps is not None else None
        req = urllib.request.Request(self.url + chemin, data=data,
                                     headers=self.entetes, method=method)
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            sys.exit(f"[{self.compte}] error {e.code} on {method} {chemin}: "
                     f"{e.read().decode(errors='replace')[:300]}")
        except urllib.error.URLError as e:
            sys.exit(f"Cannot connect to Immich: {e.reason}")

    def index(self):
        """full path -> asset id, for the files visible to this account"""
        if self._index is None:
            self._index, page = {}, 1
            while page:
                assets = self.appel("POST", "/search/metadata",
                                    {"page": int(page), "size": 1000})["assets"]
                for a in assets["items"]:
                    self._index[nfc(a["originalPath"])] = a["id"]
                page = assets.get("nextPage")
            print(f"  [{self.compte}] {len(self._index)} files read")
        return self._index


def main():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("export", help="JSON export of the Synology Photos database")
    p.add_argument("--config", default="espaces.json",
                   help="spaces settings file (default: espaces.json)")
    p.add_argument("--immich", required=True, help="e.g. http://192.168.1.10:2283")
    p.add_argument("--album", help="only process albums with this name")
    p.add_argument("--apply", action="store_true", help="actually create the albums")
    args = p.parse_args()
    ESPACES = charger_espaces(args.config)

    with open(args.export, encoding="utf-8-sig") as f:
        lignes = json.load(f)
    if args.album:
        lignes = [l for l in lignes if nfc(l["album"]) == nfc(args.album)]
    if not lignes:
        sys.exit("No album to process.")

    albums = {}
    for l in lignes:
        albums.setdefault((l["album_id"], l["album"], l["proprietaire"]), []).append(l)

    comptes = {}

    def compte(nom):
        """Immich account, or None if no API key was provided."""
        if nom not in comptes:
            cle = getpass.getpass(f"Immich API key for {nom} (Enter = skip this account): ").strip()
            comptes[nom] = Immich(args.immich, nom, cle) if cle else None
        return comptes[nom]

    # Accounts needed: the album owner, plus the owners of the files contained
    # in their albums (photos of another user or of the shared space).
    necessaires = {}
    for (_, _, proprio), photos in albums.items():
        if proprio in ESPACES:
            necessaires.setdefault(ESPACES[proprio][0], set()).add("album owner")
        for ph in photos:
            if ph["espace"] in ESPACES and ESPACES[ph["espace"]][0] != ESPACES.get(proprio, ("",))[0]:
                necessaires.setdefault(ESPACES[ph["espace"]][0], set()).add(
                    f"files of space {ph['espace']}")
    print("Immich accounts needed:")
    for nom, raisons in sorted(necessaires.items()):
        print(f"  - {nom}: {', '.join(sorted(raisons))}")
    print()
    for nom in sorted(necessaires):
        compte(nom)
    print()

    problemes = []
    for (_, nom, proprio), photos in sorted(albums.items(), key=lambda x: (x[0][2], x[0][1])):
        nom = nfc(nom)
        if proprio not in ESPACES:
            print(f"SKIPPED {nom}: unknown owner ({proprio})")
            continue
        owner = compte(ESPACES[proprio][0])
        if owner is None:
            sys.exit(f"The API key of {ESPACES[proprio][0]} is required.")

        par_compte, trouvees = {}, 0
        for ph in photos:
            if ph["espace"] not in ESPACES:
                problemes.append(f"{nom}\t{ph['fichier']}\tunknown space: {ph['espace']}")
                continue
            nom_compte, racine = ESPACES[ph["espace"]]
            chemin = nfc(f"{racine}{ph['dossier'].rstrip('/')}/{ph['fichier']}")
            cible = compte(nom_compte)
            if cible is None:
                problemes.append(f"{nom}\t{chemin}\taccount {nom_compte} skipped (no key)")
                continue
            identifiant = cible.index().get(chemin)
            if identifiant:
                par_compte.setdefault(nom_compte, []).append(identifiant)
                trouvees += 1
            else:
                problemes.append(f"{nom}\t{chemin}\tnot found")

        autres = sorted(set(par_compte) - {owner.compte})
        partage = f" (will be shared with {', '.join(autres)})" if autres else ""
        print(f"{owner.compte} / {nom}: {trouvees}/{len(photos)}{partage}")

        if not args.apply or not trouvees:
            continue

        existants = {nfc(a["albumName"]): a["id"]
                     for a in owner.appel("GET", "/albums?isOwned=true")}
        album_id = existants.get(nom) or owner.appel("POST", "/albums", {"albumName": nom})["id"]

        if autres:
            membres = {u["user"]["id"]
                       for u in owner.appel("GET", f"/albums/{album_id}")["albumUsers"]}
            for autre in autres:
                uid = compte(autre).appel("GET", "/users/me")["id"]
                if uid not in membres:
                    owner.appel("PUT", f"/albums/{album_id}/users",
                                {"albumUsers": [{"userId": uid, "role": "editor"}]})

        for nom_compte, ids in par_compte.items():
            for d in range(0, len(ids), 500):
                res = compte(nom_compte).appel("PUT", f"/albums/{album_id}/assets",
                                               {"ids": ids[d:d + 500]})
                for r in res:
                    if not r.get("success") and r.get("error") != "duplicate":
                        problemes.append(f"{nom}\t{r.get('id')}\trejected: {r.get('error')}")

    if problemes:
        with open("photos_non_associees.txt", "w", encoding="utf-8") as f:
            f.write("\n".join(problemes) + "\n")
        print(f"\n{len(problemes)} problems, see photos_non_associees.txt")
    if not args.apply:
        print("\nSimulation finished. Run again with --apply to create the albums.")


if __name__ == "__main__":
    main()
