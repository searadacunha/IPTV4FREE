# Audit des sources et de la lecture IPTV

**24 décembre 2026** · [Base 4.1, d7ba6786](https://github.com/searadacunha/IPTV4FREE/tree/d7ba6786a3502df5608851c52b29deb586b46ce6) · [Inventaire des 42 projets](INTEROP-IPTV.md) · [Import privé](LINEUP.md)

## Ce que mesure le catalogue

L’audit rapproche les adresses principales et les secours explicites de chaque entrée de [catalog.json](../hub/src/main/assets/catalog.json) des résultats antérieurs de [health-home.json](../hub/src/main/assets/health-home.json). La date du relevé agrégé au Portugal est le 24 décembre à 11 h 24 UTC. La routine `health()` de [repair.py](../tools/repair.py) peut conserver les observations de la semaine. Chaque résultat décrit une observation passée. Le fichier ne fournit ni l’heure du dernier essai individuel ni une garantie de lecture actuelle.

| Périmètre | Entrées | Au moins un PLAYS | UNSTABLE | DECODES | Autres |
| --- | ---: | ---: | ---: | ---: | ---: |
| Catalogue 4.1 | 2 538 | 2 506 | 19 | 9 | 4 |
| Dont sport | 266 | 262 | 2 | 1 | 1 |

Sur 3 140 emplacements d’adresse, 164 n’ont aucune mesure correspondante. Une chaîne peut avoir une lecture correcte et des secours sans mesure. Les sources principales ont 2 503 statuts `PLAYS`. ARTV, Astrahan.Ru Sport et NHRA TV atteignent ce niveau grâce à un secours. La colonne « Autres » comprend un cas de chaque type `MISSING`, `CARD`, `ENDED` et `EMPTY`.

- `PLAYS` désigne la lecture rapportée par la mesure. La durée individuelle n’est pas disponible dans ce fichier.
- `UNSTABLE` peut signaler une interruption ou un échec isolé en attente de recontrôle. `DECODES` atteste seulement le décodage d’un échantillon. `MISSING` indique l’absence de mesure.
- Dans la rubrique sport, MLB et Pluto TV Deportes sont instables, ORF Sport+ a un décodage partiel et TRACE SPORT IN n’a pas de mesure. Ce sont les quatre contrôles à refaire en priorité sur le réseau de lecture.
- Le [rapport GitHub Actions de 11 h 39 UTC](https://github.com/searadacunha/IPTV4FREE/blob/14872060333a004bb8a65ee90cd892cdffeb3a5c/report.md) porte sur les 907 chaînes de la version 3.0. Son contrôle léger en compte 885 avec secours. Il ne valide pas les 2 538 chaînes de la branche 4.1.

## Refaire le rapprochement hors ligne

Depuis la racine du dépôt, ces commandes utilisent uniquement les fichiers du projet ou un rapport local déjà produit par [lineup.py](../tools/lineup.py).

```sh
python3 tools/review_lineup.py
python3 tools/review_lineup.py --label reference
python3 tools/review_lineup.py --file /chemin/prive/report.csv
```

La première commande suffit pour le catalogue. La deuxième lit le fichier `matches.json` du profil local choisi. La troisième accepte le CSV à séparateur point-virgule de `lineup.py` ou son JSON. Chaque exécution crée un nouveau rapport privé dans `~/.local/state/iptv4free/lineup/reviews/`, ou dans le répertoire d’état configuré. Aucune adresse de lecture ni aucun nom privé de la liste de référence n’est exporté. Les lignes sont numérotées à partir de 1, hors en-tête, avant le tri.

Le rapprochement conserve le statut initial et utilise les identifiants publics. `ID_MATCH` signale un candidat unique compatible avec le territoire fourni. `OTHER_FEED`, `AMBIGUOUS`, `ABSENT`, `NO_ID` et `SLOT` demandent un traitement distinct. Les correspondances ne modifient ni les droits ni le catalogue. Le test de volume utilise des lignes fictives.

## SPORT TV, DAZN et beIN SPORTS

Les 66 variantes des trois groupes du [registre](../hub/src/main/assets/registry.json) comprennent 47 variantes marquées sur abonnement, 12 sans source, une avec intégration indisponible, une avec source non autorisée et 5 au catalogue. Ce registre est une sélection et ses statuts peuvent évoluer.

| Offre | Vérification | Traitement |
| --- | --- | --- |
| SPORT TV, Portugal | La [FAQ](https://www.sporttv.pt/perguntas-frequentes/) distingue les canaux 1 à 7 sur abonnement et SPORT.TV+ en clair. Le [lecteur officiel](https://www.sporttv.pt/live/) demande une connexion. | Conserver le parcours officiel. Aucun flux direct ajouté. |
| DAZN Portugal | [Certains événements](https://www.dazn.com/pt-PT/help/articles/16738769256733-gratuito-para-ver-na-dazn-tudo-o-que-precisa-de-saber) sont gratuits, parfois avec un compte. Les matchs à la carte restent distincts. | Vérifier le statut de chaque événement dans le programme officiel. DAZN Combat, Darts x Pluto TV et Heldinnen x Pluto TV figurent déjà dans le catalogue. |
| beIN SPORTS | [XTRA aux États-Unis](https://www.beinsports.com/en-us/soccer/articles-video/how-can-i-watch-bein-sports-if-i-don-t-have-a-cable-tv-subscription-in-the-u-s-2024-12-10) et [XTRA en Australie](https://www.beinsports.com/en-au/bein-xtra) ont des offres propres. [En France](https://sabonner.beinsports.com/faq), les chaînes premium sont commercialisées séparément. | Les variantes XTRA américaine et hispanophone du catalogue sont distinctes de la version australienne et des chaînes MAX. |
| Canal 11 | La [FPF](https://play.google.com/store/apps/details?id=pt.fpf.onze) indique qu’au Portugal le programme intégral en direct passe par un opérateur. | Le rapprochement classe Canal 11 Internacional comme variante lorsqu’on demande Canal 11. |

Les cinq entrées sportives citées pour DAZN et beIN portent déjà la mesure `PLAYS` dans le relevé portugais. Leur existence ne confère aucun droit de redistribution. Cette modification ajoute **28 comptes de chaînes et fédérations** aux 116 comptes YouTube existants. L’application consulte leurs annonces publiques et ouvre les directs admissibles dans YouTube. Les comptes sont référencés dans [youtube.json](../hub/src/main/assets/youtube.json) avec preuve par lien institutionnel ou badge. Aucun compte n’est comptabilisé comme une nouvelle chaîne linéaire.

La [veille sportive](SPORT-WATCH.md) réserve la moitié de chaque lot de comptes arrivés à échéance aux trois marques et à LiveModeTV. Les places restantes vont aux comptes les plus en retard. Les contrôles de pays, d’accès et de programmation restent appliqués. La priorité s’étend au classement des listes et aux contrôles approfondis admissibles.

### Exemples annoncés au Portugal, heure de Lisbonne

| Date | Programme | Accès annoncé |
| --- | --- | --- |
| 26 au 30 décembre 2026 | 20 matchs de Premier League | [DAZN Portugal](https://dazngroup.com/press-room/boxing-week-dazn-oferece-os-20-jogos-da-premier-league-como-prenda-de-natal-incluindo-o-boxing-day/) avec compte gratuit, [horaires de la ligue](https://www.premierleague.com/en/news/4675097/all-380-fixtures-for-2026-27) |
| 26 décembre à 17 h 30 | Hull City – Liverpool | [LiveModeTV](https://www.youtube.com/watch?v=ptbtuz1gIlE) dans le cadre du [partenariat avec DAZN](https://dazngroup.com/press-room/dazn-e-livemodetv-anunciam-parceria-para-levar-a-emocao-da-premier-league-e-da-uefa-champions-league-a-mais-fas-em-portugal/) |
| 30 décembre à 19 h 30 | [Sporting CP – SL Benfica](https://www.fpb.pt/evento/sporting-cp-vs-sl-benfica/), basket | Accès attendu selon [l’accord de la FPB](https://www.fpb.pt/noticia/dazn-e-a-nova-casa-do-basquetebol-portugues/) pour 2026/27 |
| 3 janvier 2027 à 15 h | Braga – Benfica, volley féminin | [Programme RTP](https://media.rtp.pt/rtpdesporto/voleibol/liga-solverde-feminina/) |
| 13 janvier à 16 h 30 puis 17 h | Serbie – Uruguay et Italie – Arabie saoudite, handball | [RTP Desporto 1 et 2](https://media.rtp.pt/rtpdesporto/andebol/ihf-campeonato-do-mundo-masculino-2027/) |

Les horaires et droits peuvent évoluer. Les événements futurs n’ont pas fait l’objet d’un essai de lecture. Dans un navigateur distant, le lecteur de RTP2 et une rediffusion d’athlétisme sur RTP ont affiché une erreur de lecture. Une interview sur beIN SPORTS USA est restée à la première seconde. Les pages de RTP Desporto 1 et 2 annonçaient une programmation à venir. Ces observations ne permettent pas de conclure à une panne chez le diffuseur.

## Architecture, périmètre et sécurité

Le [module Android](../hub/build.gradle.kts) déclare Android API 23 minimum, Media3 1.11.1 avec ExoPlayer HLS et DASH, Coil 2.7.0 et RecyclerView 1.3.2. La version publique embarque les catalogues. La variante de laboratoire ajoute des ressources locales externes. Le lecteur Android garde l’historique de lecture du téléviseur et compare les résultats aux relevés externes. La consultation de programmes, l’authentification, les droits de l’abonnement et la lecture du média sont des étapes indépendantes.

Un téléviseur relié par HDMI ne révèle pas le logiciel exécuté sur le boîtier. La marque NOX ne suffit pas pour déterminer un paquet, une version ou un protocole. Pour une Fire TV, [identifier le modèle et le système](https://www.developer.amazon.com/docs/device-specs/identify-fire-tv-devices) avant de conclure à la compatibilité avec un APK. Fire OS et Vega OS demandent des vérifications différentes. Si l’appareil redémarre, [Amazon recommande](https://digprjsurvey.amazon.com/csad/help/node/GYFBX6H2ZQLQ2XRJ) de vérifier l’alimentation et la connexion HDMI. La perte du signal HDMI seule ne prouve pas un redémarrage système.

Une liste M3U décrit des entrées. Le guide XMLTV décrit la grille. Une interface de compte compatible Xtream peut fournir les catégories et métadonnées. HLS ou DASH décrivent les segments à lire. La capacité à importer un format ne prouve ni la présence de cette interface chez un fournisseur ni l’autorisation d’exporter sa liste. Aucune interface privée NOX n’a été interrogée.

| Point défensif | Conséquence possible | Mesure et preuve de régression |
| --- | --- | --- |
| Transport des métadonnées de compte | Une URL en clair pourrait exposer des données privées en transit. | [Import de compte](../tools/lineup.py) limité à HTTPS direct sur adresses publiques. Aucune redirection ni reprise d’adresse dans les messages d’erreur. Tests locaux de refus et de taille dans [test_lineup.py](../tools/tests/test_lineup.py). |
| Rapport de correspondances | Des métadonnées peuvent identifier un compte ou être interprétées comme une formule par un tableur. | Écriture atomique du CSV avec autorisations 600 sous POSIX et protection des cellules concernées. Le JSON source reste privé. Voir [OWASP](https://owasp.org/www-community/attacks/CSV_Injection). |
| Versions régionales et titres identiques | Le succès d’une autre langue pouvait masquer un échec. La sélection par titre pouvait choisir le dernier homonyme. | Les secours suivent la fonction d’identité du projet et le contrôle de liste conserve l’identifiant complet. Les anciens titres ambigus restent en attente. Tests dans [test_check_streams.py](../tools/tests/test_check_streams.py) et [test_review_lineup.py](../tools/tests/test_review_lineup.py). |
| Transport vidéo historique | Le [manifeste](../hub/src/main/AndroidManifest.xml) autorise encore HTTP. Le catalogue contient 17 adresses en clair. | Ce changement ne modifie pas ces flux existants. Chercher des remplacements HTTPS officiels puis restreindre le trafic en clair. Voir [Android](https://developer.android.com/privacy-and-security/risks/cleartext-communications). |

La consultation des notes de [Media3](https://developer.android.com/jetpack/androidx/releases/media3), de [RecyclerView](https://developer.android.com/jetpack/androidx/releases/recyclerview) et des [avis Coil](https://github.com/coil-kt/coil/security/advisories) n’a pas permis d’attribuer avec certitude une CVE aux versions déclarées. Les dépendances transitives et le binaire installé restent à inventorier. Aucun exploit n’a été exécuté. Les tests portent sur le comportement attendu du projet.

### Vérification locale

```sh
python3 -m unittest discover -s tools/tests -p 'test_*.py'
python3 -m unittest tools.tests.test_fixtures tools.tests.test_review_lineup -v
```

Le laboratoire sert sur la boucle locale deux manifestes et des segments de test présents dans le dépôt. Le nouveau test interroge HLS et DASH en parallèle. Le test FFmpeg mesure aussi le décodage de segments DASH. Cela ne mesure pas un direct de deux minutes sur une télévision. Aucun flux privé, secret ou nouveau manifeste de diffusion n’est livré.
