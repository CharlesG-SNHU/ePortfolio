"""
One time setup for the Grazioso Salvare database. Run by an administrator.

    python db_setup.py

Steps (all safe to run again):
  1. Add a GeoJSON location field built from location_lat and location_long.
  2. Apply $jsonSchema validation to the animals collection and report any
     existing documents that do not pass it.
  3. Create the indexes the dashboard searches use.
  4. Seed the rescue_profiles collection.
  5. Create the dashboardReader and shelterAdmin roles and their users.

Admin connection: AAC_ADMIN_URI. New user passwords: AAC_DB_PASSWORD for the
dashboard user and AAC_ADMIN_PASSWORD for the shelter admin user. If a password
is not set, the script asks for it.
"""
import getpass
import os
import sys

from pymongo import ASCENDING, GEOSPHERE, MongoClient
from pymongo.errors import OperationFailure

from db_config import load_env_file

ANIMAL_TYPES = ["Dog", "Cat", "Bird", "Livestock", "Other"]
SEX_VALUES = ["Intact Male", "Intact Female", "Neutered Male", "Spayed Female", "Unknown"]

ANIMAL_SCHEMA = {
    "bsonType": "object",
    "required": ["animal_id", "animal_type", "breed", "sex_upon_outcome",
                 "age_upon_outcome_in_weeks"],
    "properties": {
        "animal_id": {"bsonType": "string", "minLength": 1},
        "animal_type": {"enum": ANIMAL_TYPES},
        "breed": {"bsonType": "string", "minLength": 1},
        "sex_upon_outcome": {"enum": SEX_VALUES},
        "age_upon_outcome_in_weeks": {"bsonType": ["double", "int", "long"], "minimum": 0},
        "name": {"bsonType": "string"},
        "location_lat": {"bsonType": ["double", "int"], "minimum": -90, "maximum": 90},
        "location_long": {"bsonType": ["double", "int"], "minimum": -180, "maximum": 180},
        "location": {
            "bsonType": "object",
            "required": ["type", "coordinates"],
            "properties": {
                "type": {"enum": ["Point"]},
                "coordinates": {
                    "bsonType": "array", "minItems": 2, "maxItems": 2,
                    "items": [
                        {"bsonType": ["double", "int"], "minimum": -180, "maximum": 180},
                        {"bsonType": ["double", "int"], "minimum": -90, "maximum": 90},
                    ],
                },
            },
        },
    },
}

PROFILE_SCHEMA = {
    "bsonType": "object",
    "required": ["_id", "label", "animal_type", "sex", "breeds", "min_age_weeks", "max_age_weeks"],
    "properties": {
        "_id": {"bsonType": "string"},
        "label": {"bsonType": "string"},
        "animal_type": {"enum": ANIMAL_TYPES},
        "sex": {"enum": SEX_VALUES},
        "breeds": {"bsonType": "array", "minItems": 1, "items": {"bsonType": "string"}},
        "min_age_weeks": {"bsonType": ["double", "int"], "minimum": 0},
        "max_age_weeks": {"bsonType": ["double", "int"], "minimum": 0},
    },
}

RESCUE_PROFILES = [
    {"_id": "water", "label": "Water Rescue", "animal_type": "Dog", "sex": "Intact Female",
     "breeds": ["Labrador Retriever Mix", "Chesapeake Bay Retriever", "Newfoundland"],
     "min_age_weeks": 26, "max_age_weeks": 156},
    {"_id": "mountain", "label": "Mountain or Wilderness Rescue", "animal_type": "Dog",
     "sex": "Intact Male",
     "breeds": ["German Shepherd", "Alaskan Malamute", "Old English Sheepdog",
                "Siberian Husky", "Rottweiler"],
     "min_age_weeks": 26, "max_age_weeks": 156},
    {"_id": "disaster", "label": "Disaster or Individual Tracking", "animal_type": "Dog",
     "sex": "Intact Male",
     "breeds": ["Doberman Pinscher", "German Shepherd", "Golden Retriever", "Bloodhound",
                "Rottweiler"],
     "min_age_weeks": 20, "max_age_weeks": 300},
]

# Least privilege: the dashboard can only read. Only the admin role can write,
# and neither role can drop collections, change indexes, or manage users.
ROLES = {
    "dashboardReader": [
        {"resource": {"db": "{db}", "collection": "animals"}, "actions": ["find"]},
        {"resource": {"db": "{db}", "collection": "rescue_profiles"}, "actions": ["find"]},
    ],
    "shelterAdmin": [
        {"resource": {"db": "{db}", "collection": "animals"},
         "actions": ["find", "insert", "update", "remove"]},
        {"resource": {"db": "{db}", "collection": "rescue_profiles"},
         "actions": ["find", "insert", "update"]},
    ],
}


def migrate_locations(animals):
    """Copy lat and long into a GeoJSON point so a 2dsphere index can use them."""
    result = animals.update_many(
        {"location_lat": {"$type": "number"}, "location_long": {"$type": "number"},
         "location": {"$exists": False}},
        [{"$set": {"location": {"type": "Point",
                                "coordinates": ["$location_long", "$location_lat"]}}}],
    )
    print(f"Locations: added GeoJSON points to {result.modified_count} documents")


def apply_validation(db, name, schema):
    """Attach a $jsonSchema validator. 'moderate' checks inserts and updates to valid
    documents, so legacy rows that already fail are reported instead of blocking setup."""
    if name not in db.list_collection_names():
        db.create_collection(name)
    db.command("collMod", name, validator={"$jsonSchema": schema},
               validationLevel="moderate", validationAction="error")
    invalid = db[name].count_documents({"$nor": [{"$jsonSchema": schema}]})
    print(f"Validation: {name} schema applied, {invalid} existing documents do not pass")


def create_indexes(animals):
    # Equality fields first, then the range field (equality, sort, range rule).
    animals.create_index([("animal_type", ASCENDING), ("sex_upon_outcome", ASCENDING),
                          ("breed", ASCENDING), ("age_upon_outcome_in_weeks", ASCENDING)],
                         name="rescue_filter")
    animals.create_index([("location", GEOSPHERE), ("animal_type", ASCENDING),
                          ("sex_upon_outcome", ASCENDING)], name="rescue_geo")
    animals.create_index([("animal_id", ASCENDING)], name="animal_id")
    print("Indexes:", ", ".join(sorted(animals.index_information())))


def seed_profiles(profiles):
    for profile in RESCUE_PROFILES:
        profiles.replace_one({"_id": profile["_id"]}, profile, upsert=True)
    print(f"Profiles: {len(RESCUE_PROFILES)} rescue profiles saved")


def ensure_role(db, role, privileges):
    privileges = [{"resource": {**p["resource"], "db": db.name}, "actions": p["actions"]}
                  for p in privileges]
    try:
        db.command("createRole", role, privileges=privileges, roles=[])
        print(f"Roles: created {role}")
    except OperationFailure as err:
        if err.code != 51002:  # role already exists
            raise
        db.command("updateRole", role, privileges=privileges, roles=[])
        print(f"Roles: updated {role}")


def ensure_user(db, user, password, role):
    try:
        db.command("createUser", user, pwd=password, roles=[role])
        print(f"Users: created {user} with {role}")
    except OperationFailure as err:
        if err.code != 51003:  # user already exists
            raise
        db.command("updateUser", user, pwd=password, roles=[role])
        print(f"Users: updated {user} with {role}")


def secret(var, prompt):
    return os.environ.get(var) or getpass.getpass(prompt)


def main():
    load_env_file()
    admin_uri = os.environ.get("AAC_ADMIN_URI")
    if not admin_uri:
        sys.exit("Set AAC_ADMIN_URI to an administrator connection string.")
    db_name = os.environ.get("AAC_DB_NAME", "aac")

    client = MongoClient(admin_uri, serverSelectionTimeoutMS=5000)
    db = client[db_name]
    animals, profiles = db["animals"], db["rescue_profiles"]

    migrate_locations(animals)
    apply_validation(db, "animals", ANIMAL_SCHEMA)
    apply_validation(db, "rescue_profiles", PROFILE_SCHEMA)
    create_indexes(animals)
    seed_profiles(profiles)

    for role, privileges in ROLES.items():
        ensure_role(db, role, privileges)
    ensure_user(db, os.environ.get("AAC_DB_USER", "aacuser"),
                secret("AAC_DB_PASSWORD", "Password for the dashboard user: "), "dashboardReader")
    ensure_user(db, os.environ.get("AAC_ADMIN_USER", "shelteradmin"),
                secret("AAC_ADMIN_PASSWORD", "Password for the shelter admin user: "),
                "shelterAdmin")
    print("Setup complete")


if __name__ == "__main__":
    main()
