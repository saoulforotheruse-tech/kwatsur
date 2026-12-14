# Skill Agensi : kwatsur-housing-match

Version « skill » de la logique de Kwatsur, destinée à la marketplace Agensi.io : extraction
des critères, mémoire, filtres, classement expliqué et signaux à vérifier. Elle ne contient
aucune annonce ni aucune donnée de la base : l'utilisateur fournit ses annonces.

La skill est bilingue (français par défaut, anglais) : l'extraction indique la langue de
l'utilisateur, `merge` l'enregistre avec les critères et `rank` produit ses explications dans
cette langue (option `--lang fr|en` pour la forcer). Les messages sont dans le catalogue
`MESSAGES` du script ; toute nouvelle phrase doit y être ajoutée dans les deux langues.

| Chemin | Rôle |
| --- | --- |
| `kwatsur-housing-match/` | La skill elle-même (c'est ce dossier qui part dans le zip). |
| `kwatsur-housing-match/scripts/kwatsur_match.py` | Portage sans dépendance de `criteria_service`, `search_service` (filtres), `ranking_service` et `risk_service`. |
| `kwatsur-housing-match/references/` | Règles reprises de `app/prompts/` et liste des quartiers de `app/schemas/criteria.py`. |
| `tests/` | Tests hors ligne, annonces fictives. |
| `build_zip.py` | Construit `dist/kwatsur-housing-match.zip` (ignoré par git). |

## Commandes

```sh
python -m pytest skill/tests      # tests hors ligne
python skill/build_zip.py         # zip prêt à envoyer sur agensi.io/dashboard/submit
```

## À garder synchronisé

Si les règles de l'application changent (prompts, quartiers, poids du classement), reporter
le changement dans la skill. Les deux copies sont volontairement séparées : la skill ne doit
dépendre ni de FastAPI, ni de SQLAlchemy, ni de Pydantic.

## Règles Agensi respectées

- Un seul dossier racine `kwatsur-housing-match/`, `SKILL.md` à sa racine, `name` identique.
- Fichiers texte uniquement, aucun lien symbolique, aucun secret, aucun appel réseau.
- Aucun lien vers un site externe (GitHub compris) dans les textes destinés aux acheteurs.
