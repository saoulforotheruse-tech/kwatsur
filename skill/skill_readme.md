# Skill Agensi : kwatsur-housing-match

Version « skill » de la logique de Kwatsur, destinée à la marketplace Agensi.io : extraction
des critères, mémoire, filtres, classement expliqué et signaux à vérifier. Elle ne contient
aucune annonce ni aucune donnée de la base : l'utilisateur colle les annonces qu'il a trouvées,
telles quelles, et c'est l'agent qui les transforme en JSON pour le script.

La skill fonctionne pour le Cameroun et les États-Unis (dollars, salles de bain, animaux,
charges comprises) et partout ailleurs. Il n'y a plus de liste de villes ni de quartiers : le
lieu est retrouvé automatiquement par OpenStreetMap Nominatim (gratuit, sans clé, une requête
par seconde au plus, réponses en cache dans `.kwatsur/geocache.json`). Si le service ne
répond pas, ou avec `--offline`, le lieu reste inconnu : rien n'est deviné. Un nom présent à
plusieurs endroits (« Brooklyn ») renvoie `location_candidates` et l'agent pose la question.

Publication : un propriétaire peut publier son logement en discutant avec son agent. La
commande `publish` envoie l'annonce complète à `POST /api/submissions` du serveur Kwatsur
(`KWATSUR_API_URL`, https), puis les photos ; l'annonce attend la validation d'un
administrateur comme celles du chat. `status` suit la décision. Sans serveur configuré, la
skill le dit et ne fait rien.

La skill est bilingue (français par défaut, anglais) : l'extraction indique la langue de
l'utilisateur, `merge` l'enregistre avec les critères et `rank` produit ses explications dans
cette langue (option `--lang fr|en` pour la forcer). Les messages sont dans le catalogue
`MESSAGES` du script ; toute nouvelle phrase doit y être ajoutée dans les deux langues.

| Chemin | Rôle |
| --- | --- |
| `kwatsur-housing-match/` | La skill elle-même (c'est ce dossier qui part dans le zip). |
| `kwatsur-housing-match/scripts/kwatsur_match.py` | Portage sans dépendance de `criteria_service`, `search_service` (filtres), `ranking_service` et `risk_service`. |
| `kwatsur-housing-match/references/` | Règles reprises de `app/prompts/`, adaptées à tous les pays. |
| `tests/` | Tests hors ligne, annonces fictives, faux service de localisation. |
| `build_zip.py` | Construit `dist/kwatsur-housing-match.zip` (ignoré par git). |

## Commandes

```sh
python -m pytest skill/tests      # tests hors ligne
python skill/build_zip.py         # zip prêt à envoyer sur agensi.io/dashboard/submit
```

## À garder synchronisé

Si les règles de l'application changent (prompts, poids du classement), reporter
le changement dans la skill. Les deux copies sont volontairement séparées : la skill ne doit
dépendre ni de FastAPI, ni de SQLAlchemy, ni de Pydantic.

## Règles Agensi respectées

- Un seul dossier racine `kwatsur-housing-match/`, `SKILL.md` à sa racine, `name` identique.
- Fichiers texte uniquement, aucun lien symbolique, aucun secret.
- Appels réseau : `nominatim.openstreetmap.org` (localisation) et le serveur Kwatsur choisi
  par l'utilisateur pour publier, déclarés dans les permissions de la fiche.
- Aucun lien vers un site externe (GitHub compris) dans les textes destinés aux acheteurs.
