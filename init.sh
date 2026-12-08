#!/usr/bin/env bash
# Initialise l'environnement du projet (Python 3.12 + dbt + DuckDB + SQLFluff + Elementary).
# Usage : bash init.sh   (depuis la racine du dépôt)
set -euo pipefail

cd "$(dirname "$0")"

# 1. Installation de uv (seulement s'il est absent)
if ! command -v uv >/dev/null 2>&1; then
  curl -LsSf https://astral.sh/uv/install.sh | sh
  export PATH="$HOME/.local/bin:$PATH"
fi

# 2. Environnement virtuel en Python 3.12
#    (dbt-core / elementary ne s'installent pas correctement en 3.13+)
uv venv --python 3.12 --allow-existing

# 3. Dépendances du projet
uv pip install -r requirements.txt
uv pip install -r docs-requirements.txt

# 4. Packages dbt et vérification de la connexion
cd real_estate_analysis
uv run dbt deps --profiles-dir .
uv run dbt debug --profiles-dir .

# 5. Installation de duckdb
curl https://install.duckdb.org | bash

# 6. Installation Elementary

echo
echo "Environnement prêt. Active-le avec : source .venv/bin/activate"
