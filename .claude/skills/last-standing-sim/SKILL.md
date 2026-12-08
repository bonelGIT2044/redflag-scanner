---
name: last-standing-sim
description: >
  Génère une vidéo verticale 9:16 (MP4 avec effets sonores) de "simulation de jeu" virale façon
  "Last Club Standing" : des bulles (logos ou photos) reliées au bord d'une arène circulaire par des
  cordes rebondissent ; chaque contact d'une bulle avec la corde d'une autre la coupe ; le dernier
  avec des cordes gagne. À utiliser dès que l'utilisateur donne un duel, un tournoi ou une liste
  ("Messi vs Ronaldo", "Real vs Barça", marques de voitures, pays, jeux vidéo...) ou demande une
  simulation / challenge "last standing", "who will win", "comment who will win", "bubble battle
  with ropes" pour TikTok / Reels / Shorts, avec choix du vainqueur et durée 30–60 s.
---

# Last Standing — simulation de jeu à cordes (TikTok/Reels/Shorts)

Reproduit le format observé sur les réseaux : arène circulaire, bulles-logos tenues par des
« cordes », coupes, élimination, duel final tendu, victoire avec confettis ou bulle géante.
Tout est généré par code (simulation → rendu → son → MP4). Détails de l'analyse du format :
`references/analysis.md` (lis-le si tu dois modifier les règles ou le style).

## Déclenchement

Dès que l'utilisateur écrit « X vs Y », « X face à Y », « fais une simulation avec A, B, C » ou
« last standing… », **lance tout le workflow sans redemander** ; ne pose une question que si
une info bloque (ex. aucune idée du vainqueur voulu → laisse la physique décider et dis-le).

## Workflow

1. **Cadrer** : 2 à 8 combattants (idéal : 2 pour le duel 100 cordes, 4–6 pour un tournoi),
   vainqueur voulu (`winner`) ou libre, durée visée (défaut 32–55 s de jeu + ~6 s de victoire),
   titre/bandeau/signature.
2. **Récupérer les images** (une par combattant, de préférence PNG transparent ou carré) :
   * `python3 scripts/lcs_assets.py wiki "Lionel Messi" assets/messi.png` (image principale de
     l'article Wikipédia : portrait d'une personne, écusson d'un club…). Pour un club,
     `wiki "FC Barcelona"` renvoie en général l'écusson.
   * Sinon : WebSearch/WebFetch → URL directe → `lcs_assets.py url <url> <fichier>`, ou les images
     fournies par l'utilisateur (chemins joints au message).
   * Hôtes à autoriser dans l'environnement pour Wikipédia : `en.wikipedia.org`,
     `upload.wikimedia.org`, `commons.wikimedia.org` (`thumb.wikimedia.org` n'est pas nécessaire :
     le script télécharge l'original, le réduit à 1600 px et réessaie seul sur 429/503).
   * **Si le réseau bloque (proxy 403)** : dis-le, propose à l'utilisateur d'envoyer les images ou
     d'autoriser ces hôtes (`update_environment`, attendre ~30 s la propagation) ; en attendant,
     utilise un **emblème monogramme original** (`lcs_assets.py placeholder "Nom" "#couleur" out.png`
     ou simplement omets `image` : le moteur en génère un). Ne dessine jamais un logo/personnage
     protégé à la main.
   * Vérifie chaque image (Read) : sujet bien centré, pas de filigrane, bon recadrage.
     `kind`: `photo` (portrait → recadrage plein cercle), `logo` (écusson entier visible), `auto`.
     Pour une photo en pied (hauteur > 1,1 × largeur), le recadrage vise le visage par défaut
     (`focus` = `[0.5, 0.24, 0.62]`). Si le visage est mal cadré, règle `"focus": [x, y, zoom]` sur le
     combattant (x, y = centre du carré en fraction de l'image, zoom = taille du carré / côté court).
3. **Écrire la config JSON** (voir `examples/` et la table ci-dessous). Couleurs : `color`
   (couleur du club/personne : anneau, textes), `rope_colors` (1 couleur ou 2 alternées ; en duel,
   utiliser 2 couleurs façon Barça `#E4264F`/`#3A7BE0`), `short` (nom affiché, 2 lignes si long).
4. **Prévisualiser** avant le rendu long :
   `python3 scripts/make_video.py cfg.json --preview 0,200,600,-1 -o prev/` puis regarde les PNG
   (Read) : textes lisibles, images propres, couleurs de cordes distinctes, rien ne déborde.
5. **Rendre** : `python3 scripts/make_video.py cfg.json -o out.mp4` (≈ 3–5 min pour 50 s en 720p
   sur 4 cœurs ; `--res 1080` pour la HD). La commande choisit la graine (voir plus bas), rend les
   images en parallèle, synthétise l'audio et encode (H.264 + AAC).
6. **Contrôler le résultat** : `ffprobe` (durée, 720×1280, audio présent), extraire 4–5 images avec
   ffmpeg et les regarder (début / duel / élimination / victoire), vérifier que le vainqueur affiché
   est celui demandé (le JSON `out.json` donne seed, vainqueur, statistiques).
7. **Livrer** : chemin du MP4, vainqueur, durée, graine ; proposer variantes (autre vainqueur,
   autre durée, 1080p, autre sujet) et une légende/hashtags si utile.

## Config (JSON)

```json
{
  "title": "LAST CLUB STANDING",          // titre sous le bandeau (ex. "GOAT BATTLE")
  "banner": "COMMENT WHO WILL WIN?",       // pilule du haut (appel à commenter)
  "handle": "@yourhandle",                 // signature du bas — mettre le compte de l'utilisateur
  "counter_label": "LINES LEFT",
  "win_suffix": "WINS!",
  "winner": "Barcelona",                   // nom exact d'un combattant, ou null
  "duration": [32, 55],                    // fenêtre de durée du jeu visée (s)
  "ropes": null,                           // cordes par combattant (auto : 100 si 2, sinon 25)
  "finish": "auto",                        // "wheel" (confettis + roue) | "grow" (bulle géante)
  "final_duel": "auto", "speed_label": "auto",   // auto = actifs pour 2 combattants
  "res": 720, "seed": null,
  "fighters": [
    {"name": "Real Madrid", "short": "Real Madrid", "image": "assets/rm.png", "kind": "logo",
     "color": "#C9A21A", "rope_colors": ["#F7CB5A", "#E5E2DA"], "label_color": "#C9A21A"},
    {"name": "Barcelona", "image": "assets/barca.png", "color": "#A5173C",
     "rope_colors": ["#E4264F", "#3A7BE0"]}
  ]
}
```
Les chemins d'images sont relatifs au fichier de config. Réglages avancés (`base_speed`,
`speed_ramp`, `wall_gain_hi/lo`, `bubble_radius`, `final_duel_total`, `ghost`, `win_hold`…) :
voir `DEFAULTS` dans `scripts/lcs_sim.py`.

## Contrôle du vainqueur (honnête)

La physique n'est pas truquée : `find_seed` simule jusqu'à 700 parties naturelles (0,05–0,2 s
chacune) et retient celle où le vainqueur demandé gagne dans la fenêtre de durée, en préférant les
parties à suspense (changements de leader, long duel). Avec 6 combattants il faut plus d'essais ;
si rien ne convient : élargir `duration`, baisser `ropes`, ou augmenter `max_tries`.
`--seed N` rejoue exactement une partie.

## Structure du format (à respecter si tu modifies le moteur)

* Bandeau « COMMENT WHO WILL WIN? » + titre + (duel) libellé `SPEED x.x` qui monte de 0,1×/s.
* Arène crème, bord doré ; cordes droites bulle → bord ; compteurs « LINES LEFT » en bas avec
  « pop » à chaque changement ; combattant éliminé grisé.
* Duel final (2 restants, ≤ 30 cordes au total) : bord rouge, fond rosé, arène agrandie, libellé rouge.
* Fin : flash, onde + particules, puis roue de 48 rayons + confettis (duel) ou bulle gagnante
  géante (tournoi), texte `X WINS!`, maintien ≈ 3 s.
* Audio : tics de coupe (hauteur par combattant), boop de rebond, glissando+souffle d'élimination,
  montée de tension + battement en duel, arpège + accord de victoire. Pas de musique.

## Dépannage

| Symptôme | Cause / remède |
|---|---|
| `FAILED ... 403` dans `lcs_assets.py` | réseau du conteneur : hôte non autorisé → images utilisateur, autre hôte, ou placeholder |
| « no seed found » | fenêtre de durée trop stricte pour ce nombre de combattants → élargir `duration` |
| Texte trop long | `short` plus court ; le moteur réduit la police et passe à 2 lignes |
| Image avec fond blanc/coins | recadrer / détourer avant ; `kind: "logo"` pour garder l'écusson entier |
| `ffmpeg` absent | `apt-get install ffmpeg` (ou `pip install imageio-ffmpeg` et pointer dessus) |
| Rendu lent | `--jobs N`, `--res 720` ; 1080p ≈ 2,3× plus lent |

## Limites connues

* Pas de musique de fond (aucune dans les références) : ajouter à la main si souhaité.
* Les images doivent être fournies ou téléchargeables ; vérifier les droits avant publication.
* Le moteur ne publie rien : la mise en ligne reste une décision de l'utilisateur.
