"""
Unit tests for the database layer. Run with: python -m unittest -v

mongomock stands in for MongoDB. It does not support $geoNear, roles, or
$jsonSchema, so those parts are tested through the pipeline builder and
through TestClient, a small stand-in that answers the connection commands.
"""
import unittest
from unittest import mock

import mongomock
from pymongo.errors import ServerSelectionTimeoutError, WriteError

import animal_shelter as shelter_module
from animal_shelter import (AnimalShelter, ShelterConnectionError, ShelterPermissionError,
                            ShelterValidationError, build_rescue_pipeline, profile_match)
from db_config import ConfigError, Settings, load_settings
from db_setup import RESCUE_PROFILES

SETTINGS = Settings(uri="mongodb://unused", database="aac", collection="animals", timeout_ms=100)


class TestDatabase:
    """Wraps a mongomock database and answers connectionStatus with fixed roles."""

    def __init__(self, inner, roles):
        self._inner, self._roles = inner, roles

    def command(self, name, *args, **kwargs):
        if name == "connectionStatus":
            return {"authInfo": {"authenticatedUserRoles": [{"role": r, "db": "aac"}
                                                            for r in self._roles]}}
        raise NotImplementedError(name)

    def __getitem__(self, name):
        return self._inner[name]


class TestClient:
    def __init__(self, roles, reachable=True):
        self._inner = mongomock.MongoClient()
        self._roles = roles
        self.admin = mock.Mock()
        if not reachable:
            self.admin.command.side_effect = ServerSelectionTimeoutError("no server")

    def __getitem__(self, name):
        return TestDatabase(self._inner[name], self._roles)


def make_shelter(roles=("shelterAdmin",), seed=True):
    client = TestClient(list(roles))
    shelter = AnimalShelter(settings=SETTINGS, client=client)
    if seed:
        shelter.profiles.insert_many([dict(p) for p in RESCUE_PROFILES])
        shelter.animals.insert_many([
            {"animal_id": "A1", "animal_type": "Dog", "breed": "Newfoundland",
             "sex_upon_outcome": "Intact Female", "age_upon_outcome_in_weeks": 52, "name": "Wave"},
            {"animal_id": "A2", "animal_type": "Dog", "breed": "Newfoundland",
             "sex_upon_outcome": "Intact Female", "age_upon_outcome_in_weeks": 30, "name": "Tide"},
            {"animal_id": "A3", "animal_type": "Dog", "breed": "Chesapeake Bay Retriever",
             "sex_upon_outcome": "Intact Female", "age_upon_outcome_in_weeks": 100, "name": "Bay"},
            {"animal_id": "A4", "animal_type": "Dog", "breed": "Newfoundland",
             "sex_upon_outcome": "Intact Male", "age_upon_outcome_in_weeks": 52, "name": "Rex"},
            {"animal_id": "A5", "animal_type": "Cat", "breed": "Domestic Shorthair",
             "sex_upon_outcome": "Spayed Female", "age_upon_outcome_in_weeks": 10, "name": "Kit"},
        ])
    return shelter


class ConfigTests(unittest.TestCase):
    def test_missing_credentials_raise(self):
        with self.assertRaises(ConfigError):
            load_settings({})

    def test_password_is_escaped_and_hidden(self):
        settings = load_settings({"AAC_DB_USER": "aacuser", "AAC_DB_PASSWORD": "p@ss:w/rd"})
        self.assertIn("p%40ss%3Aw%2Frd", settings.uri)
        self.assertIn("authSource=aac", settings.uri)
        self.assertNotIn("p%40ss", repr(settings))

    def test_full_uri_wins(self):
        settings = load_settings({"AAC_MONGO_URI": "mongodb://example/x"})
        self.assertEqual(settings.uri, "mongodb://example/x")


class ConnectionTests(unittest.TestCase):
    def test_unreachable_server_raises_connection_error(self):
        with self.assertRaises(ShelterConnectionError):
            AnimalShelter(settings=SETTINGS, client=TestClient(["dashboardReader"], reachable=False))

    def test_user_without_role_is_refused(self):
        with self.assertRaises(ShelterPermissionError):
            AnimalShelter(settings=SETTINGS, client=TestClient([]))


class PermissionTests(unittest.TestCase):
    def setUp(self):
        self.admin = make_shelter()
        self.reader = AnimalShelter(settings=SETTINGS, client=self.admin.client)
        self.reader.roles = {"dashboardReader"}

    def test_reader_can_read_without_internal_ids(self):
        rows = self.reader.read({"name": "Wave"})
        self.assertEqual(len(rows), 1)
        self.assertNotIn("_id", rows[0])

    def test_reader_cannot_write(self):
        with self.assertRaises(ShelterPermissionError):
            self.reader.create({"animal_id": "A9"})
        with self.assertRaises(ShelterPermissionError):
            self.reader.update({"animal_id": "A1"}, {"$set": {"name": "X"}})
        with self.assertRaises(ShelterPermissionError):
            self.reader.delete({"animal_id": "A1"})
        self.assertEqual(self.admin.animals.count_documents({}), 5)


class WriteGuardTests(unittest.TestCase):
    def setUp(self):
        self.shelter = make_shelter()

    def test_admin_create_update_delete(self):
        new_id = self.shelter.create({"animal_id": "A6", "animal_type": "Dog", "breed": "Bloodhound",
                                      "sex_upon_outcome": "Intact Male",
                                      "age_upon_outcome_in_weeks": 40})
        self.assertTrue(new_id)
        self.assertEqual(self.shelter.update({"animal_id": "A6"}, {"$set": {"name": "Scout"}}), 1)
        self.assertEqual(self.shelter.delete({"animal_id": "A6"}), 1)

    def test_empty_filter_is_rejected(self):
        with self.assertRaises(ShelterValidationError):
            self.shelter.delete({})
        with self.assertRaises(ShelterValidationError):
            self.shelter.update({}, {"$set": {"name": "X"}})
        self.assertEqual(self.shelter.animals.count_documents({}), 5)

    def test_replacement_and_unknown_operators_are_rejected(self):
        for bad in ({"name": "X"}, {"$rename": {"name": "n"}}, {}):
            with self.assertRaises(ShelterValidationError):
                self.shelter.update({"animal_id": "A1"}, bad)

    def test_schema_failure_is_logged_and_raised(self):
        error = WriteError("Document failed validation", code=121)
        with mock.patch.object(self.shelter.animals, "insert_one", side_effect=error):
            with self.assertLogs("animal_shelter", level="WARNING") as logs:
                with self.assertRaises(ShelterValidationError):
                    self.shelter.create({"animal_id": "bad"})
        self.assertIn("schema validation", logs.output[0])


class PipelineTests(unittest.TestCase):
    def test_profile_match_uses_profile_fields(self):
        match = profile_match(RESCUE_PROFILES[0])
        self.assertEqual(match["sex_upon_outcome"], "Intact Female")
        self.assertEqual(match["age_upon_outcome_in_weeks"], {"$gte": 26, "$lte": 156})
        self.assertEqual(profile_match(None), {})

    def test_geo_search_starts_with_geonear(self):
        pipeline = build_rescue_pipeline({"animal_type": "Dog"}, center=(30.75, -97.48),
                                         radius_miles=10, limit=25)
        geo = pipeline[0]["$geoNear"]
        self.assertEqual(geo["near"]["coordinates"], [-97.48, 30.75])  # GeoJSON is [long, lat]
        self.assertEqual(geo["query"], {"animal_type": "Dog"})
        self.assertAlmostEqual(geo["maxDistance"], 16093.44)
        facet = pipeline[-1]["$facet"]
        self.assertEqual(facet["animals"], [{"$sort": {"distance_m": 1}}, {"$limit": 25}])
        self.assertIn("breed_counts", facet)

    def test_search_without_center_starts_with_match(self):
        pipeline = build_rescue_pipeline({"breed": "X"})
        self.assertEqual(pipeline[0], {"$match": {"breed": "X"}})
        self.assertNotIn("$geoNear", str(pipeline))


class RescueSearchTests(unittest.TestCase):
    def setUp(self):
        self.shelter = make_shelter()

    def test_water_profile_results_counts_and_total(self):
        result = self.shelter.rescue_search("water")
        self.assertEqual(result["total"], 3)
        self.assertEqual([a["name"] for a in result["animals"]], ["Tide", "Wave", "Bay"])
        self.assertEqual(result["breed_counts"][0], {"breed": "Newfoundland", "count": 2})
        self.assertNotIn("_id", result["animals"][0])

    def test_limit_caps_rows_but_not_total(self):
        result = self.shelter.rescue_search(None, limit=2)
        self.assertEqual(len(result["animals"]), 2)
        self.assertEqual(result["total"], 5)

    def test_unknown_profile_raises(self):
        with self.assertRaises(shelter_module.ShelterError):
            self.shelter.rescue_search("arctic")


if __name__ == "__main__":
    unittest.main()
