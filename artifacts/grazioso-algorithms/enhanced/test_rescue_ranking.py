"""Unit tests for rescue_ranking. Run with: python -m unittest -v"""

import unittest

from rescue_ranking import (PROFILES, RescueRanker, age_score, breed_score,
                            distance_km, top_n)

AUSTIN = (30.75, -97.48)
WATER = PROFILES["water"]


def make_dog(name, breed="Newfoundland", sex="Intact Female", weeks=52,
             lat=30.75, lon=-97.48):
    return {"name": name, "animal_type": "Dog", "breed": breed,
            "sex_upon_outcome": sex, "age_upon_outcome_in_weeks": weeks,
            "location_lat": lat, "location_long": lon}


class TestShelter:
    """Stand in for AnimalShelter that counts database reads."""

    def __init__(self, dogs):
        self.dogs = dogs
        self.reads = 0

    def read(self, query):
        self.reads += 1
        return list(self.dogs)


class ScoringTests(unittest.TestCase):

    def test_breed_exact_mix_and_miss(self):
        self.assertEqual(breed_score("Newfoundland", WATER), 1.0)
        self.assertEqual(breed_score("Newfoundland Mix", WATER), 0.5)
        self.assertEqual(breed_score("Beagle", WATER), 0.0)

    def test_age_inside_and_outside_range(self):
        self.assertEqual(age_score(100, WATER), 1.0)
        self.assertAlmostEqual(age_score(13, WATER), 0.5)
        self.assertEqual(age_score(500, WATER), 0.0)

    def test_distance_known_value(self):
        # Austin to San Antonio is about 118 km
        km = distance_km(30.2672, -97.7431, 29.4241, -98.4936)
        self.assertAlmostEqual(km, 118, delta=3)


class TopNTests(unittest.TestCase):

    def test_best_match_ranks_first(self):
        dogs = [make_dog("Partial", sex="Neutered Male"),
                make_dog("Best"),
                make_dog("Far", lat=31.5, lon=-98.5)]
        results = top_n(dogs, WATER, AUSTIN, 3)
        self.assertEqual([d["name"] for d in results], ["Best", "Far", "Partial"])
        self.assertEqual(results[0]["rank"], 1)

    def test_heap_matches_full_sort(self):
        dogs = [make_dog(str(i), weeks=10 + i * 7, lat=30.0 + i * 0.05)
                for i in range(50)]
        heap_names = [d["name"] for d in top_n(dogs, WATER, AUSTIN, 5)]
        full = top_n(dogs, WATER, AUSTIN, 50)
        self.assertEqual(heap_names, [d["name"] for d in full[:5]])

    def test_missing_fields_do_not_crash(self):
        results = top_n([{"name": "Unknown"}], WATER, AUSTIN, 1)
        self.assertEqual(results[0]["score"], 0.0)
        self.assertIsNone(results[0]["distance_km"])


class RankerTests(unittest.TestCase):

    def test_cache_skips_second_read(self):
        shelter = TestShelter([make_dog("A")])
        ranker = RescueRanker(shelter)
        ranker.rank("water", AUSTIN)
        ranker.rank("water", AUSTIN)
        self.assertEqual(shelter.reads, 1)

    def test_clear_cache_forces_new_read(self):
        shelter = TestShelter([make_dog("A")])
        ranker = RescueRanker(shelter)
        ranker.rank("water", AUSTIN)
        ranker.clear_cache()
        ranker.rank("water", AUSTIN)
        self.assertEqual(shelter.reads, 2)

    def test_cache_evicts_oldest(self):
        shelter = TestShelter([make_dog("A")])
        ranker = RescueRanker(shelter, cache_size=1)
        ranker.rank("water", AUSTIN)
        ranker.rank("mountain", AUSTIN)
        ranker.rank("water", AUSTIN)
        self.assertEqual(shelter.reads, 3)

    def test_rejects_bad_input(self):
        ranker = RescueRanker(TestShelter([]))
        with self.assertRaises(ValueError):
            ranker.rank("space", AUSTIN)
        with self.assertRaises(ValueError):
            ranker.rank("water", (200, 0))


if __name__ == "__main__":
    unittest.main()
