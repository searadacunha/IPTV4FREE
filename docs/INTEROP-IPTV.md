# Interopérabilité IPTV et contrôle des dépendances

Revue documentaire du 24 décembre 2026. **42 projets** ont été retenus pour leur intérêt pratique. Les liens renvoient à leur documentation. Aucun de ces projets n’a été installé ni exécuté dans le cadre de cette revue.

## Choisir le bon test

Le [module Android](../hub/build.gradle.kts) déclare Media3, ExoPlayer et les modules HLS et DASH. Le [projet](../README.md) comporte également une chaîne de lecture Kodi. Pour ces deux environnements, trois contrôles indépendants permettent de localiser une panne.

| Étape | Question | Preuve attendue |
| --- | --- | --- |
| Catalogue et guide | La chaîne est-elle importée et associée au bon programme ? | Import local d’une entrée M3U, correspondance non ambiguë avec le guide XMLTV et horaire attendu en UTC. |
| Transport | Le manifeste décrit-il des médias disponibles ? | Manifeste valide, variante sélectionnée, segment d’initialisation si nécessaire et segments média lisibles. Pour le direct, relever aussi la progression sur plusieurs mises à jour. |
| Lecture | L’appareil restitue-t-il effectivement le programme ? | Première image, progression de l’horloge, décodage des pistes attendues et stabilité sur une durée mesurée. Préciser le modèle, la version, le lecteur et le réseau. |

Une réponse HTTP réussie à la première requête ne démontre ni le décodage ni la disponibilité durable. Un test sur ordinateur ne valide pas une TV. L’accès à un événement gratuit, la présence d’un compte et le droit de réutiliser une adresse de diffusion doivent être documentés séparément.

### Distinguer les formats et les autorisations

- **M3U et XMLTV.** Dans un catalogue IPTV, `#EXTINF` peut décrire une chaîne. Comparer son `tvg-id` à l’attribut `id` de `channel`, puis à l’attribut `channel` de `programme` dans le guide. Signaler les identifiants absents, ambigus ou sans programme. Conserver les entrées originales en cas de collision. Voir la [DTD XMLTV](https://github.com/XMLTV/xmltv/blob/master/xmltv.dtd) et les options de [Kodi IPTV Simple](https://github.com/kodi-pvr/pvr.iptvsimple/blob/Q/README.md).
- **HLS.** Dans une liste média HLS, `#EXTINF` indique la durée d’un segment. Distinguer la liste maître, les listes média et un simple catalogue par leur structure. L’extension du fichier seule ne suffit pas. Voir la [RFC 8216, section 4](https://www.rfc-editor.org/rfc/rfc8216#section-4) et les [recommandations Apple](https://developer.apple.com/streaming/hls-authoring-specification-for-apple-devices.html).
- **DASH.** Examiner les périodes, groupes d’adaptation et représentations du manifeste MPD, puis la chronologie et les segments. Les [profils DASH-IF](https://dashif.org/guidelines/iop-v5/) aident à choisir les contraintes à vérifier. Un conteneur CMAF peut être commun à deux modes de diffusion sans garantir leur lecture sur le même appareil.
- **Xtream Codes.** Les lecteurs cités documentent une connexion à un fournisseur avec les paramètres de compte qu’il délivre. La compatibilité d’un lecteur ne prouve ni l’existence de cette interface chez NOX ni la possibilité d’exporter un abonnement. Utiliser uniquement une fonction documentée et autorisée par le fournisseur. Garder hors de Git les listes personnelles, les adresses intégrales, les secrets et les journaux bruts.
- **Plateformes.** Les [formats pris en charge par Media3](https://developer.android.com/media/media3/exoplayer/supported-formats) dépendent aussi des décodeurs de l’appareil. Sur une TV LG qui exécute elle-même l’application, identifier la [génération du moteur web](https://webostv.developer.lge.com/develop/specifications/web-api-and-web-engine) et les [limites de diffusion webOS](https://webostv.developer.lge.com/develop/specifications/streaming-protocol-drm). Le [prototype webOS d’IPTVnator](https://github.com/4gray/iptvnator/blob/master/docs/architecture/tv-application.md) cite une cible LG sous webOS 5.x. Cela ne démontre aucune compatibilité avec une autre génération. Si un boîtier HDMI exécute le lecteur, vérifier en priorité le modèle et la version de ce boîtier.

## Inventaire GitHub

La dernière colonne donne les 12 premiers caractères de l’identifiant Git du fichier README consulté. Les liens pointent vers des branches qui peuvent évoluer. L’empreinte porte sur le fichier documentaire, sans garantir la version d’un binaire. Les usages proposés n’impliquent aucune intégration de code. Vérifier les licences sur la révision retenue avant réutilisation.

### Catalogues, guides et comptes Xtream

| Dépôt et documentation | Usage proposé | Empreinte du README |
| --- | --- | --- |
| [4gray/iptvnator](https://github.com/4gray/iptvnator/blob/master/README.md) | Catalogue local ou distant, compte Xtream, guide TV. Le client webOS reste expérimental. | `da70a592cb4c` |
| [Amitk2108/tiviate](https://github.com/Amitk2108/tiviate/blob/main/README.md) | Comparer sur Android TV les parcours M3U, Xtream et guide XMLTV. | `24b58af509bc` |
| [kodi-pvr/pvr.iptvsimple](https://github.com/kodi-pvr/pvr.iptvsimple/blob/Q/README.md) | Vérifier les associations entre chaînes et programmes, les réglages de casse et la prise en charge de comptes Xtream sur la branche Q. | `24ae34140bc5` |
| [Beer4Ever83/ipytv](https://github.com/Beer4Ever83/ipytv/blob/main/README.md) | Analyser le M3U Plus en Python et comparer les attributs avant et après normalisation. | `06c5a32c2f3a` |
| [XMLTV/xmltv](https://github.com/XMLTV/xmltv/blob/master/README.md) | Contrôler la structure des horaires et les références aux chaînes du guide. | `4d2debcd7550` |
| [tunarrtv/m3u](https://github.com/tunarrtv/m3u/blob/main/README.md) | Tester la conservation des attributs M3U personnalisés à la lecture et à la réécriture. | `be7d527b1ee1` |
| [ektotv/xmltv](https://github.com/ektotv/xmltv/blob/main/README.md) | Faire un aller-retour XMLTV en JavaScript sur un guide synthétique. | `6c9c67e77758` |
| [zeze89/iptv-player-test-kit](https://github.com/zeze89/iptv-player-test-kit/blob/main/README.md) | Isoler les effets du codec, des ruptures de séquence et du fuseau horaire avec des mires synthétiques. Le dépôt ne contient pas les vidéos. | `3b54a75848db` |
| [zeuscms/m3u-epg-checker](https://github.com/zeuscms/m3u-epg-checker/blob/main/README.md) | Comparer localement les doublons et la couverture exacte des identifiants de guide. Laisser les sondes réseau désactivées. | `bf8412161a60` |
| [0xYugen/zapline](https://github.com/0xYugen/zapline/blob/main/README.md) | Étudier la séparation du catalogue et du lecteur, les guides et la simulation locale d’un service compatible Xtream. | `186351914c36` |

### HLS

| Dépôt et documentation | Usage proposé | Empreinte du README |
| --- | --- | --- |
| [globocom/m3u8](https://github.com/globocom/m3u8/blob/master/README.md) | Analyser en Python le texte d’une liste maître ou média déjà disponible. | `6590e9f70b76` |
| [Eyevinn/hls-m3u8](https://github.com/Eyevinn/hls-m3u8/blob/main/README.md) | Lire puis régénérer en Go des listes HLS et comparer variantes et segments. | `55451ba92b4a` |
| [videojs/m3u8-parser](https://github.com/videojs/m3u8-parser/blob/main/README.md) | Obtenir une seconde interprétation des balises et des durées avec le parseur JavaScript. | `0f6d68d1cc25` |
| [video-dev/hls.js](https://github.com/video-dev/hls.js/blob/master/README.md) | Comparer la lecture HLS dans un navigateur compatible Media Source Extensions (MSE). | `697fe8c76c70` |
| [Comcast/mamba](https://github.com/Comcast/mamba/blob/develop/README.md) | Contrôler des listes HLS avec les règles du validateur Swift. | `d3dd956a5b2d` |
| [bluenviron/gohlslib](https://github.com/bluenviron/gohlslib/blob/main/README.md) | Créer des sorties HLS de test à partir de médias de laboratoire avec le multiplexeur Go. | `4dd06ffad21d` |

### DASH et CMAF

| Dépôt et documentation | Usage proposé | Empreinte du README |
| --- | --- | --- |
| [Dash-Industry-Forum/DASH-IF-Conformance](https://github.com/Dash-Industry-Forum/DASH-IF-Conformance/blob/development/README.md) | Contrôler localement la conformité du manifeste et des segments au profil sélectionné. | `82bd14f25b8f` |
| [Dash-Industry-Forum/livesim2](https://github.com/Dash-Industry-Forum/livesim2/blob/main/README.md) | Simuler l’évolution d’un direct à partir de contenus de test locaux. | `3b5663279d7b` |
| [Dash-Industry-Forum/dash.js](https://github.com/Dash-Industry-Forum/dash.js/blob/development/README.md) | Comparer le comportement d’un lecteur DASH dans un navigateur compatible. | `27b5d67ffdce` |
| [videojs/mpd-parser](https://github.com/videojs/mpd-parser/blob/main/README.md) | Analyser en JavaScript les représentations et leurs références aux segments. | `1d13cefd46d8` |
| [Eyevinn/dash-mpd](https://github.com/Eyevinn/dash-mpd/blob/main/README.md) | Vérifier la représentation en Go de la structure XML du MPD. | `0159fdee42b9` |
| [sangwonl/python-mpegdash](https://github.com/sangwonl/python-mpegdash/blob/master/README.md) | Analyser en Python un MPD de référence conservé localement. | `4ce238353ca6` |
| [Dash-Industry-Forum/CMAF-Conformance](https://github.com/Dash-Industry-Forum/CMAF-Conformance/blob/development/README.md) | Vérifier les profils CMAF avec le sous-module de conformité du DASH-IF. | `508c197931af` |

### Lecteurs et compatibilité

| Dépôt et documentation | Usage proposé | Empreinte du README |
| --- | --- | --- |
| [shaka-project/shaka-player](https://github.com/shaka-project/shaka-player/blob/main/README.md) | Comparer le même contenu HLS et DASH dans un second lecteur web. | `460b22f6841f` |
| [androidx/media](https://github.com/androidx/media/blob/release/README.md) | Faire du lecteur ExoPlayer de la version Android cible le test de référence pour le hub. | `8d056c17f195` |
| [videojs/http-streaming](https://github.com/videojs/http-streaming/blob/main/README.md) | Comparer HLS et DASH dans le lecteur Video.js. | `564c431957b6` |
| [mpv-player/mpv](https://github.com/mpv-player/mpv/blob/master/README.md) | Observer la lecture locale, la sélection des pistes et les ruptures de lecture sur ordinateur. | `0d8caf101928` |
| [videolan/vlc](https://github.com/videolan/vlc/blob/master/README.md) | Utiliser un autre moteur pour reproduire une anomalie sur un échantillon local. | `e05738085b75` |
| [rdkcentral/MVT](https://github.com/rdkcentral/MVT/blob/main/README.md) | Identifier les capacités de lecture du navigateur cible sur des cas de test choisis. | `84479ade05fb` |
| [xbmc/xbmc](https://github.com/xbmc/xbmc/blob/master/README.md) | Vérifier le parcours complet du lecteur Kodi avec son extension PVR. | `d016e00e8813` |
| [xbmc/inputstream.adaptive](https://github.com/xbmc/inputstream.adaptive/blob/Q/README.md) | Vérifier le démultiplexage HLS et DASH, séparément de la gestion du guide. | `1051c3e02cc2` |

### Analyse de fichiers et préparation des essais

| Dépôt et documentation | Usage proposé | Empreinte du README |
| --- | --- | --- |
| [FFmpeg/FFmpeg](https://github.com/FFmpeg/FFmpeg/blob/master/README.md) | Identifier codec et conteneur avec [ffprobe](https://ffmpeg.org/ffprobe.html), puis contrôler le décodage avec FFmpeg. | `969e9ae2ae0a` |
| [gpac/gpac](https://github.com/gpac/gpac/blob/master/README.md) | Inspecter l’organisation d’un conteneur MP4 et ses pistes avec MP4Box. | `15f7aa5b1780` |
| [tsduck/tsduck](https://github.com/tsduck/tsduck/blob/master/README.md) | Examiner la signalisation et la continuité d’un échantillon MPEG-TS local. | `4770c2a5386d` |
| [MediaArea/MediaInfo](https://github.com/MediaArea/MediaInfo/blob/master/README.md) | Comparer les métadonnées des pistes audio et vidéo. | `a4b0deec25c7` |
| [Eyevinn/mp4ff](https://github.com/Eyevinn/mp4ff/blob/master/README.md) | Examiner les structures internes et la chronologie d’un MP4 fragmenté. | `558aed466de1` |
| [shaka-project/shaka-packager](https://github.com/shaka-project/shaka-packager/blob/main/README.md) | Produire des jeux HLS et DASH en clair à partir du même média de test. | `1d7476d17d6e` |

### Sécurité des dépendances

| Dépôt et documentation | Usage proposé | Empreinte du README |
| --- | --- | --- |
| [CycloneDX/cyclonedx-gradle-plugin](https://github.com/CycloneDX/cyclonedx-gradle-plugin/blob/master/README.md) | Établir la nomenclature logicielle (SBOM) du graphe Gradle résolu pour chaque variante. | `a1549bce6f99` |
| [google/osv-scanner](https://github.com/google/osv-scanner/blob/main/README.md) | Recouper localement les dépendances identifiées avec les avis publics de la base OSV. | `10e7a8d62ff7` |
| [dependency-check/DependencyCheck](https://github.com/dependency-check/DependencyCheck/blob/main/README.md) | Obtenir une seconde liste de correspondances et vérifier manuellement les identifiants des composants. | `c84268cb0d07` |
| [anchore/syft](https://github.com/anchore/syft/blob/main/README.md) | Inventorier les paquets des images ou du système de fichiers du banc d’essai. | `9ffd2affa3b0` |
| [actions/dependency-review-action](https://github.com/actions/dependency-review-action/blob/main/README.md) | Examiner les dépendances ajoutées et leur licence dans les demandes de fusion, si le graphe GitHub couvre la construction. | `df8c5604bbcf` |

## Plan de validation locale

1. Préparer un catalogue fictif avec un nom accentué, une virgule dans un attribut, deux noms identiques portant des identifiants différents et un identifiant sans guide. Vérifier la conservation des libellés, les correspondances et le nombre d’entrées après import. Tester un changement de date en UTC.
2. Servir sur une machine isolée des mires que l’on peut redistribuer. Comparer le même contenu disponible en HLS et DASH, en variant un seul facteur à la fois, par exemple le conteneur, le codec ou une discontinuité. Le [kit de mires](https://github.com/zeze89/iptv-player-test-kit/blob/main/README.md) déclare les vecteurs sous [CC0](https://github.com/zeze89/iptv-player-test-kit/blob/main/LICENSE). Les lecteurs de référence et les validateurs en ligne peuvent contacter des tiers. Réserver les tests aux ressources de laboratoire prévues à cet effet.
3. Distinguer les résultats de l’analyse syntaxique, du décodage local et du test matériel. N’enregistrer que les identifiants de cas, versions, durées et catégories d’erreur. Quand le lecteur demande une authentification, un abonnement ou une licence, consigner le statut et laisser la gestion de l’accès au service officiel.
4. Pour chaque variante Android, inventorier les dépendances effectivement résolues, y compris les dépendances transitives. Comparer leurs coordonnées et versions aux avis de l’éditeur. Qualifier chaque correspondance selon la version affectée, la fonction utilisée et le correctif disponible. Consulter le [verrouillage des versions Gradle](https://docs.gradle.org/current/userguide/dependency_locking.html) pour faciliter la comparaison avant et après mise à jour. Aucune vulnérabilité spécifique à NOX ne découle de cet inventaire.

## Méthode et limites de la recherche

La recherche publique de dépôts GitHub a renvoyé **3 409 occurrences** pour les 21 requêtes ci-dessous. Le dédoublonnage par nom complet `propriétaire/dépôt`, sans tenir compte de la casse, donne **2 865 noms distincts**. Ce décompte inclut des copies et des résultats sans rapport avec l’IPTV. Il ne mesure ni le nombre de projets pertinents ni celui de leurs mainteneurs.

Les pages ont été parcourues par lots de 100, jusqu’à une page incomplète ou à la dixième page. La requête HLS et M3U8 a atteint cette limite. Des recherches web ciblées sur GitHub et la consultation directe de projets de référence ont complété ces résultats. Les 42 fiches retenues proviennent de ces deux méthodes réunies. Les critères de sélection sont la disponibilité d’une documentation publique et un usage identifiable pour les contrôles ci-dessus. Les listes de chaînes, les répertoires d’accès et les outils de contournement sont exclus de la sélection. Les résultats varient avec l’index et le classement. Cette revue ne prétend pas couvrir tous les dépôts GitHub.

| Requête GitHub | Occurrences publiques |
| --- | ---: |
| `"M3U" "playlist" "parser"` | 809 |
| `"XMLTV" "parser"` | 85 |
| `"HLS" "m3u8" "parser"` | 1000 |
| `"DASH" "MPD" parser` | 155 |
| `"Xtream Codes" "player" "EPG"` | 289 |
| `"DASH" conformance` | 107 |
| `"HLS" validator` | 353 |
| `"MPEG" "transport stream" "analyzer"` | 13 |
| `"IPTV" "XMLTV" "M3U" "Xtream" Android` | 108 |
| `"Gradle" "SBOM" "CycloneDX"` | 118 |
| `"CMAF" "conformance"` | 40 |
| `"IPTV" "parser" "XMLTV" m3u` | 5 |
| `"HLS" "DASH" "player" "MSE"` | 99 |
| `"IPTV" "test" "player" "fixtures"` | 0 |
| `"media3" "HLS" "DASH" AndroidTV` | 0 |
| `"MPEG DASH" "test" player` | 2 |
| `"HLS" "test" "playback"` | 21 |
| `"HLS" "conformance"` | 5 |
| `"XMLTV" "validator"` | 8 |
| `"OSV" "SBOM" "dependency"` | 153 |
| `"IPTV" "M3U" "privacy"` | 39 |
