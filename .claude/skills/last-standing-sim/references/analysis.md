# Analyse détaillée du style « Last Club Standing »

Source : deux vidéos de référence (720×1280, 30 fps, AAC stéréo 44,1 kHz) :

| | Vidéo 1 | Vidéo 2 |
|---|---|---|
| Durée | 47,7 s (jeu 40,2 s + écran de victoire 7,4 s) | 40,4 s (jeu 36,9 s + victoire 3,5 s) |
| Combattants | 2 (Real Madrid / Barcelone) | 6 (Barça, Man United, PSG, Real, Atlético, Man City) |
| Cordes au départ | 100 chacun | 25 chacun |
| Particularités | libellé `SPEED x.x`, mode « FINAL DUEL », confettis, roue de victoire | pas de libellé de vitesse, légende à 6 colonnes, bulle gagnante géante |

Méthode : extraction image par image (ffmpeg), OCR des compteurs par clustering de glyphes,
suivi des bulles (détection de cercles), détection d'événements audio (spectrogrammes), échantillonnage des couleurs.

## 1. Principe du jeu

* Chaque combattant = **une bulle** (logo/photo dans un disque blanc à anneau) reliée au **bord de l'arène circulaire** par N **cordes** (segments droits bulle → ancrage sur le bord).
* Au départ le bord est divisé en **arcs contigus** (un arc par combattant, ordre mélangé) ; chaque combattant a N ancrages régulièrement espacés dans son arc (2π / (N×n)). Sa bulle démarre à 40–62 % du rayon, dans la direction du centre de son arc, avec une direction aléatoire.
* Les bulles dérivent à **vitesse constante** et **rebondissent** sur le bord. Elles se **traversent** sans collision.
* **Coupe** : quand le disque d'une bulle touche la corde d'un *autre* combattant, cette corde est coupée : elle vire au gris puis s'efface (~0,4 s), le compteur de son propriétaire fait −1. Le coupeur ne gagne rien.
* **Contact avec le bord** : la bulle attache de **nouvelles cordes** au point de contact (+1 ; +3 dans la vidéo 2 tant que le combattant a ≥ 15 cordes) avec une onde circulaire à la couleur du combattant.
* **Élimination** à 0 corde : onde expansive + particules + flash teinté, la bulle devient fantôme gris (vidéo 2) ou disparaît (vidéo 1), la légende se grise.
* **Dernier combattant en vie = vainqueur.**

## 2. Chiffres mesurés

* Vitesse des bulles : ≈ **2,1 px/image à 1,0×** (≈ 63 px/s en 720 px de large), mesurée sur 5 plages entre 2,4× et 5×. Proportionnelle au multiplicateur (précision ±3 %).
* **Multiplicateur de vitesse** = 1,0 + 0,1 × t(s) (libellé `SPEED 2.4x` à t = 14 s, `5.0x` à t = 40 s). Il garantit que la partie se termine.
* Rayon de bulle ≈ 24 px (2 combattants) / ≈ 27 px (6). Arène : centre (360, 610), rayon 320 px (337 px en duel final).
* Débit des coupes en phase de masse (vidéo 1, 5–12 s) : ≈ 13,5 cordes/s par camp ; 100 → 1 corde en 7,4 s.
* Phase de duel (vidéo 1, 12,4 → 40,2 s) : 1 à 4 cordes par camp, ≈ 20 contacts avec le bord (+1) et ≈ 18 coupes ; le compteur oscille 1 → 2 → 3 → 2…
* Déclenchement du mode **FINAL DUEL** : à 11,6 s, quand il reste 2 combattants et ~29 cordes au total (seuil retenu : ≤ 30). Transition ≈ 0,6 s : bord doré → rouge `#C0392B`, fond crème → rosé, arène 320 → 337 px, libellé rouge `FINAL DUEL` + `SPEED x.x` (rouge), léger flash blanc.
* Légende : compteurs « pop » (×1,2 pendant ~6 images, teinte sombre ~4 images) à chaque changement.

## 3. Chronologie type

Vidéo 1 (duel, 47,7 s)
| t | événement |
|---|---|
| 0–5 s | les bulles dérivent loin l'une de l'autre, aucune coupe ; quelques +1 au contact du bord (2,27 s, 5,0 s) |
| 5–12,4 s | **phase de masse** : les bulles se croisent, les éventails de cordes sont fauchés (100 → 1), pluie de tics |
| 11,6 s | bascule **FINAL DUEL** |
| 12,4–40,2 s | **duel** : 1–4 cordes, tension montante (ton + battement), vitesse 2,5× → 5× |
| 40,2 s | dernière corde de Real Madrid coupée : explosion, flash doré, onde + particules, compteur → 0, logo grisé |
| 40,6–41,0 s | flash fond doré ; la bulle gagnante glisse au centre |
| 41–43 s | **roue** : 48 rayons alternant les deux couleurs du gagnant jaillissent un à un, confettis aux couleurs du gagnant ; bord → couleur du gagnant ; texte `BARCELONA WINS!` (Inter Black, contour sombre, rebond « back-out ») |
| 43–47,7 s | maintien (≈ 3–4 s) |

Vidéo 2 (6 combattants, 40,4 s)
| t | événement |
|---|---|
| 1,4–2,8 s | Man United (2,27 s) et Real Madrid (2,83 s) éliminés en cascade (≈ 15 coupes/s) |
| 3,4–4,2 s | PSG tombe de 25 à 1 |
| 6,0–7,3 s | Atlético éliminé (7,33 s) |
| 9–18 s | **phase calme** : 3 survivants, sparse ticks + gains (+1) |
| 18–19 s | Barcelone chute 13 → 1 puis remonte |
| 27,4–33 s | Man City éliminé (≈ 33 s) |
| 36,9 s | PSG éliminé → dernier survivant : Barcelone (5 cordes) |
| 37–38,5 s | la bulle gagnante **grossit** jusqu’à ≈ 66 % du rayon de l’arène et glisse au centre ; `BARCELONA WINS!` entre en fondu (rose → couleur du club) à droite sous la légende |
| 38,5–40,4 s | maintien |

## 4. Spécifications visuelles (repère 720×1280)

| Élément | Valeur |
|---|---|
| Fond | dégradé vertical `#EFECDC` → `#E3DEC9` ; duel : `#DDCDBE` → `#D5C2B2` + vignette chaude |
| Bandeau | pilule `#564A2E` (90,30)–(630,93), texte `COMMENT WHO WILL WIN?` Inter ExtraBold ≈ 29 px, couleur `#FBF2D7` |
| Titre | `LAST CLUB STANDING` Inter ExtraBold ≈ 46 px, `#564A2E`, y = 135 |
| Libellé vitesse (2 combattants) | `SPEED 1.0x`, 26 px, `#80744F`, y = 190 ; en duel : `FINAL DUEL` (30 px `#8B1A1A`, y 178) + `SPEED` (rouge `#C0392B`, y 215) |
| Arène | disque dégradé radial `#F6F5EA` → `#ECE6D4`, ombre douce, bord 7 px doré `#B09A5C` (rouge `#C0392B` en duel) ; petites encoches = extrémités des cordes |
| Cordes | 3,4 px ; vidéo 1 : 2 couleurs alternées par club (Real : `#F7CB5A`/`#E5E2DA`, Barça : `#E4264F`/`#3A7BE0`) ; vidéo 2 : 1 couleur par club |
| Bulle | disque blanc, anneau (couleur du club en 6 clubs, gris doux en duel), ombre portée, logo détouré |
| `LINES LEFT` | 24 px `#958A69`, y = 985 (duel) / 972 (6 clubs) |
| Légende duel | logos Ø 90 px à x = 190 et 530, y = 1050 ; nom ExtraBold 26 px y = 1122 ; nombre ExtraBold 66 px y = 1183 |
| Légende 6 clubs | colonnes de 108 px (x = 90…630), logo Ø 32 px, nom 2 lignes 17 px, nombre 36 px |
| Signature | `@handle` Inter Bold 27–29 px `#716645`, y = 1243 |
| Texte victoire (roue) | Inter Black ≈ 62 px, remplissage couleur du club, contour sombre 5 px, centré y ≈ 972 |
| Texte victoire (bulle géante) | Inter ExtraBold ≈ 50 px, aligné à droite x = 688, y = 1172 |

Police : Inter (les vidéos utilisent clairement Inter Bold/ExtraBold/Black).

## 5. Design sonore (aucune musique de fond dans les références)

| Événement | Son observé | Synthèse retenue |
|---|---|---|
| Coupe de corde | tic bref : sinusoïde 1,1–1,6 kHz + partiel inharmonique ~2,8× (4,35 kHz), clic de 2 ms ; vidéo 2 : deux hauteurs (~1,4 kHz et ~0,7 kHz) selon le camp | « bell » 0,16 s, hauteur par combattant (gamme pentatonique), panoramique selon la position, compensation de gain en cascade |
| Contact avec le bord | « boop » ~400 Hz + harmoniques, 0,3 s | sinus à glissando −7 %, harmoniques 2 et 3 |
| Élimination | explosion de bruit large bande ~0,8 s + glissando descendant 1,5 kHz → 200 Hz (vidéo 2) + sub-boom | bruit filtré + sweep descendant + boom 95→42 Hz ; version plus grosse pour le dernier adversaire |
| Duel final | ton montant 250 Hz (×2,7) → 1 kHz (×5) ; battements graves ~65 Hz | ton `250·(m/2.7)^2.2` avec vibrato 5,5 Hz + battement de cœur dont le rythme suit la vitesse + riser au déclenchement |
| Victoire | boum + arpège ascendant + accord majeur tenu ~2,5 s (partiels 0,5–3,2 kHz) + pétillement | arpège Do majeur sur 6 notes, accord tenu, confettis (bruit passe-haut) + étincelles aiguës |

## 6. Ce qui n'est PAS reproduit à l'identique (choix assumés)

* Pas de téléchargement de musique ni de samples : tous les sons sont synthétisés.
* La signature `@IntrovertAnimator` des références est remplacée par `@yourhandle` (à régler dans la config).
* Logos de clubs : ils ne sont jamais dessinés par le code. Soit l'utilisateur fournit les images, soit la skill utilise des **emblèmes monogramme originaux** (initiales dans un disque coloré).
* La physique de rebond des références n'est pas parfaitement spéculaire (angles perturbés) : le moteur applique un rebond spéculaire + jitter de ±7°.
