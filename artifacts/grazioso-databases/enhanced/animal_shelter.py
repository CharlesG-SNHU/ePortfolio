"""
Data access layer for the Grazioso Salvare animals collection.

Changes from the CS 340 version:
  * Credentials come from the environment (db_config), not from the notebook.
  * The connection is verified at startup and the user's MongoDB roles are read,
    so a read only dashboard account cannot write even if the code tries.
  * Writes are guarded: no empty filters, only whitelisted update operators,
    and schema validation failures are logged and raised as clear errors.
  * Rescue searches run as one aggregation pipeline ($geoNear or $match, then
    $facet) so filtering, distance, and breed counts happen in the database.
"""
import logging

from pymongo import MongoClient
from pymongo.errors import ConnectionFailure, OperationFailure, PyMongoError, WriteError

from db_config import load_settings

log = logging.getLogger("animal_shelter")
log.addHandler(logging.NullHandler())

PROFILES_COLLECTION = "rescue_profiles"
WRITE_ROLES = {"shelterAdmin", "readWrite", "dbOwner", "root"}
ALLOWED_UPDATE_OPERATORS = {"$set", "$unset", "$inc"}
SCHEMA_VALIDATION_FAILED = 121
METERS_PER_MILE = 1609.344
DEFAULT_ROW_LIMIT = 1000


class ShelterError(Exception):
    """Base class for database layer errors."""


class ShelterConnectionError(ShelterError):
    """The server could not be reached or the login failed."""


class ShelterPermissionError(ShelterError):
    """The connected user does not have the role this operation needs."""


class ShelterValidationError(ShelterError):
    """A write was rejected by the guards or by the collection's schema."""


def profile_match(profile):
    """Turn a rescue profile document into a MongoDB match filter."""
    if profile is None:
        return {}
    return {
        "animal_type": profile["animal_type"],
        "sex_upon_outcome": profile["sex"],
        "breed": {"$in": list(profile["breeds"])},
        "age_upon_outcome_in_weeks": {"$gte": profile["min_age_weeks"],
                                      "$lte": profile["max_age_weeks"]},
    }


def build_rescue_pipeline(match, center=None, radius_miles=None, limit=DEFAULT_ROW_LIMIT):
    """Build the aggregation pipeline for a rescue search.

    center is (latitude, longitude). When it is given, $geoNear runs first on the
    2dsphere index, applies the profile filter, and adds the distance. Otherwise a
    plain $match runs against the compound rescue index.
    """
    pipeline = []
    if center is not None:
        lat, lon = center
        geo = {
            "near": {"type": "Point", "coordinates": [float(lon), float(lat)]},
            "distanceField": "distance_m",
            "key": "location",
            "spherical": True,
            "query": match,
        }
        if radius_miles:
            geo["maxDistance"] = float(radius_miles) * METERS_PER_MILE
        pipeline.append({"$geoNear": geo})
        pipeline.append({"$set": {"distance_mi": {
            "$round": [{"$divide": ["$distance_m", METERS_PER_MILE]}, 1]}}})
        sort = {"distance_m": 1}
    else:
        pipeline.append({"$match": match})
        sort = {"age_upon_outcome_in_weeks": 1, "animal_id": 1}

    pipeline.append({"$project": {"_id": 0, "location": 0}})
    pipeline.append({"$facet": {
        "animals": [{"$sort": sort}, {"$limit": int(limit)}],
        "breed_counts": [{"$group": {"_id": "$breed", "count": {"$sum": 1}}},
                         {"$sort": {"count": -1, "_id": 1}}],
        "total": [{"$count": "n"}],
    }})
    return pipeline


class AnimalShelter:
    """CRUD and search operations for the animals collection."""

    def __init__(self, settings=None, client=None):
        self.settings = settings or load_settings()
        self.client = client or MongoClient(self.settings.uri,
                                            serverSelectionTimeoutMS=self.settings.timeout_ms)
        self.database = self.client[self.settings.database]
        self.animals = self.database[self.settings.collection]
        self.profiles = self.database[PROFILES_COLLECTION]
        self.roles = self._check_connection()

    # Connection and roles

    def _check_connection(self):
        try:
            self.client.admin.command("ping")
            status = self.database.command("connectionStatus")
        except (ConnectionFailure, OperationFailure) as err:
            log.error("Database connection failed: %s", type(err).__name__)
            raise ShelterConnectionError("Could not connect to the database. "
                                         "Check the server and the credentials.") from err

        roles = {r["role"] for r in status.get("authInfo", {}).get("authenticatedUserRoles", [])}
        if not roles:
            raise ShelterPermissionError("Connected, but the user has no assigned role.")
        log.info("Connected to %s with roles %s", self.settings.database, sorted(roles))
        return roles

    @property
    def can_write(self):
        return bool(self.roles & WRITE_ROLES)

    def _require_write(self, operation):
        if not self.can_write:
            log.warning("Rejected %s: user roles %s do not allow writes", operation, sorted(self.roles))
            raise ShelterPermissionError(f"{operation} requires an admin role.")

    @staticmethod
    def _require_filter(lookup, operation):
        if not isinstance(lookup, dict) or not lookup:
            log.warning("Rejected %s: empty or invalid filter", operation)
            raise ShelterValidationError(f"{operation} needs a non empty filter.")

    @staticmethod
    def _schema_error(err, operation):
        if getattr(err, "code", None) == SCHEMA_VALIDATION_FAILED:
            log.warning("Rejected %s: document failed schema validation", operation)
            return ShelterValidationError(f"{operation} failed schema validation.")
        log.error("%s failed: %s", operation, type(err).__name__)
        return ShelterError(f"{operation} failed.")

    # CRUD

    def create(self, data):
        """Insert one animal document. Returns the new id as a string."""
        self._require_write("create")
        if not isinstance(data, dict) or not data:
            raise ShelterValidationError("create needs a non empty document.")
        try:
            result = self.animals.insert_one(dict(data))
        except WriteError as err:
            raise self._schema_error(err, "create") from err
        log.info("Created animal document %s", result.inserted_id)
        return str(result.inserted_id)

    def read(self, query, limit=0):
        """Return matching documents without the internal _id field."""
        if not isinstance(query, dict):
            raise ShelterValidationError("read needs a query dictionary.")
        try:
            cursor = self.animals.find(query, {"_id": False, "location": False}).limit(int(limit))
            return list(cursor)
        except PyMongoError as err:
            log.error("read failed: %s", type(err).__name__)
            raise ShelterError("read failed.") from err

    def update(self, lookup, update_data):
        """Update matching documents. Returns the number modified."""
        self._require_write("update")
        self._require_filter(lookup, "update")
        if (not isinstance(update_data, dict) or not update_data
                or not set(update_data) <= ALLOWED_UPDATE_OPERATORS):
            log.warning("Rejected update: operators %s not allowed", list(update_data or {}))
            raise ShelterValidationError("update only allows $set, $unset, and $inc.")
        try:
            result = self.animals.update_many(lookup, update_data)
        except WriteError as err:
            raise self._schema_error(err, "update") from err
        log.info("Updated %d animal documents", result.modified_count)
        return result.modified_count

    def delete(self, lookup):
        """Delete matching documents. Returns the number deleted."""
        self._require_write("delete")
        self._require_filter(lookup, "delete")
        result = self.animals.delete_many(lookup)
        log.info("Deleted %d animal documents", result.deleted_count)
        return result.deleted_count

    # Rescue search

    def get_profile(self, name):
        """Load a rescue profile by id (water, mountain, disaster)."""
        profile = self.profiles.find_one({"_id": name})
        if profile is None:
            raise ShelterError(f"Rescue profile {name!r} was not found.")
        return profile

    def rescue_search(self, profile_name=None, center=None, radius_miles=None,
                      limit=DEFAULT_ROW_LIMIT):
        """Run a rescue search in one aggregation.

        Returns a dict with the matching animals (up to limit), breed counts for
        every match, and the total match count.
        """
        profile = self.get_profile(profile_name) if profile_name else None
        pipeline = build_rescue_pipeline(profile_match(profile), center, radius_miles, limit)
        try:
            result = next(self.animals.aggregate(pipeline), None) or {}
        except PyMongoError as err:
            log.error("rescue_search failed: %s", type(err).__name__)
            raise ShelterError("Rescue search failed.") from err

        total = result.get("total") or [{"n": 0}]
        return {
            "animals": result.get("animals", []),
            "breed_counts": [{"breed": b["_id"], "count": b["count"]}
                             for b in result.get("breed_counts", [])],
            "total": total[0]["n"],
        }
