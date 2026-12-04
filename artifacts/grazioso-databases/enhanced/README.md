# Grazioso Salvare Dashboard: CS 499 Databases Enhancement

## What changed
- `db_config.py` (new): reads credentials from environment variables or a local `.env` file. Passwords are URL escaped and kept out of logs.
- `animal_shelter.py` (rebuilt): checks the connection and the user's MongoDB roles at startup, blocks writes for read only users, rejects empty filters and replacement updates, logs schema validation failures, and runs rescue searches as one aggregation pipeline (`$geoNear` or `$match`, then `$facet` for rows, breed counts, and a total).
- `db_setup.py` (new, run once by an admin): adds GeoJSON points, applies `$jsonSchema` validation, builds the compound and 2dsphere indexes, stores rescue profiles in a `rescue_profiles` collection, and creates the `dashboardReader` and `shelterAdmin` roles and users.
- `ProjectTwoDashboard.ipynb`: no hardcoded password, no full collection load at startup, search location and radius inputs, a distance column, a match count, and a plain error message if the database is unreachable.
- `test_animal_shelter.py` (new): 17 unit tests.

## Run it
1. `pip install pymongo` (and `mongomock` for the tests)
2. Copy `.env.example` to `.env` and fill it in
3. `python db_setup.py` once, with an admin connection in `AAC_ADMIN_URI`
4. Open `ProjectTwoDashboard.ipynb` and run the cell
5. Tests: `python -m unittest -v`
