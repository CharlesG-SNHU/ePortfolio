"""
Rescue candidate ranking for the Grazioso Salvare dashboard.

CS 499 Milestone Three enhancement (algorithms and data structures).

The original dashboard used three fixed MongoDB filters. A dog either matched
every condition or it was hidden. This module replaces that all or nothing
filter with a weighted score, so staff see the best candidates first, including
close matches the old filter would have dropped.

Data structures used:
    frozenset      breed lookups in O(1) average time
    heapq          min heap that keeps only the top N scores, O(n log N)
    OrderedDict    small least recently used (LRU) cache of ranked results
"""

import heapq
import math
from collections import OrderedDict
from dataclasses import dataclass


@dataclass(frozen=True)
class RescueProfile:
    """Training requirements for one rescue type."""
    name: str
    breeds: frozenset
    sex: str
    min_weeks: float
    max_weeks: float


# Same breed, sex, and age rules as the original CS 340 queries,
# stored as data instead of hardcoded MongoDB filters.
PROFILES = {
    "water": RescueProfile(
        name="Water Rescue",
        breeds=frozenset({"Labrador Retriever Mix", "Chesapeake Bay Retriever", "Newfoundland"}),
        sex="Intact Female",
        min_weeks=26,
        max_weeks=156,
    ),
    "mountain": RescueProfile(
        name="Mountain or Wilderness Rescue",
        breeds=frozenset({"German Shepherd", "Alaskan Malamute", "Old English Sheepdog",
                          "Siberian Husky", "Rottweiler"}),
        sex="Intact Male",
        min_weeks=26,
        max_weeks=156,
    ),
    "disaster": RescueProfile(
        name="Disaster or Individual Tracking",
        breeds=frozenset({"Doberman Pinscher", "German Shepherd", "Golden Retriever",
                          "Bloodhound", "Rottweiler"}),
        sex="Intact Male",
        min_weeks=20,
        max_weeks=300,
    ),
}

# Weights add up to 1.0, so every score falls between 0 and 1.
WEIGHTS = {"breed": 0.40, "age": 0.25, "sex": 0.20, "distance": 0.15}

# Dogs this far outside the age range (in weeks) earn no age points.
AGE_GRACE_WEEKS = 26

# Distance at which the distance score drops to one half.
DISTANCE_HALF_KM = 10.0

EARTH_RADIUS_KM = 6371.0


def breed_score(breed, profile):
    """1.0 for an exact breed match, 0.5 for a mix or cross that contains a
    preferred breed, otherwise 0.0. The exact match is a set lookup."""
    if not breed:
        return 0.0
    if breed in profile.breeds:
        return 1.0
    for part in breed.replace(" Mix", "").split("/"):
        if part.strip() in profile.breeds:
            return 0.5
    return 0.0


def age_score(weeks, profile):
    """1.0 inside the training age range, falling to 0.0 at the grace limit."""
    if weeks is None:
        return 0.0
    if profile.min_weeks <= weeks <= profile.max_weeks:
        return 1.0
    gap = profile.min_weeks - weeks if weeks < profile.min_weeks else weeks - profile.max_weeks
    return max(0.0, 1.0 - gap / AGE_GRACE_WEEKS)


def sex_score(sex, profile):
    """1.0 when sex and intact status match the profile, otherwise 0.0."""
    return 1.0 if sex == profile.sex else 0.0


def distance_km(lat1, lon1, lat2, lon2):
    """Great circle distance using the haversine formula."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))


def distance_score(km):
    """1.0 at zero distance, 0.5 at DISTANCE_HALF_KM, approaching 0 far away."""
    if km is None:
        return 0.0
    return DISTANCE_HALF_KM / (DISTANCE_HALF_KM + km)


def score_dog(dog, profile, origin):
    """Return (score, km) for one dog record. origin is (lat, lon)."""
    km = None
    lat, lon = dog.get("location_lat"), dog.get("location_long")
    if lat is not None and lon is not None:
        km = distance_km(origin[0], origin[1], lat, lon)

    score = (WEIGHTS["breed"] * breed_score(dog.get("breed"), profile)
             + WEIGHTS["age"] * age_score(dog.get("age_upon_outcome_in_weeks"), profile)
             + WEIGHTS["sex"] * sex_score(dog.get("sex_upon_outcome"), profile)
             + WEIGHTS["distance"] * distance_score(km))
    return score, km


def top_n(dogs, profile, origin, n):
    """Score every dog and keep the best n using a min heap.

    The heap never holds more than n items. Its root is the weakest of the
    current top n, so each new dog is compared against the root in O(1) and
    only replaces it in O(log n). Total cost is O(m log n) for m dogs, compared
    with O(m log m) for sorting the whole list.
    """
    if n <= 0:
        return []

    heap = []
    for index, dog in enumerate(dogs):
        score, km = score_dog(dog, profile, origin)
        # index breaks ties so dicts are never compared
        item = (score, -index, dog, km)
        if len(heap) < n:
            heapq.heappush(heap, item)
        elif score > heap[0][0]:
            heapq.heapreplace(heap, item)

    ranked = sorted(heap, key=lambda item: (item[0], item[1]), reverse=True)
    results = []
    for rank, (score, _, dog, km) in enumerate(ranked, start=1):
        row = dict(dog)
        row["rank"] = rank
        row["score"] = round(score * 100, 1)
        row["distance_km"] = None if km is None else round(km, 1)
        results.append(row)
    return results


def candidate_query(profile):
    """MongoDB query for dogs worth scoring.

    Breed and sex are left to the score so close matches still appear. The
    age range is widened by the grace period, since dogs past it score 0 for age.
    """
    return {
        "animal_type": "Dog",
        "age_upon_outcome_in_weeks": {
            "$gte": max(0, profile.min_weeks - AGE_GRACE_WEEKS),
            "$lte": profile.max_weeks + AGE_GRACE_WEEKS,
        },
    }


class RescueRanker:
    """Ranks rescue candidates and caches the results.

    shelter is any object with a read(query) method that returns a list of
    dicts, such as the AnimalShelter CRUD module.
    """

    def __init__(self, shelter, cache_size=32):
        self.shelter = shelter
        self.cache_size = cache_size
        self._cache = OrderedDict()

    def rank(self, rescue_type, origin, n=10):
        """Return the top n candidates for rescue_type near origin (lat, lon)."""
        if rescue_type not in PROFILES:
            raise ValueError("Unknown rescue type: %s" % rescue_type)
        if n <= 0:
            return []
        lat, lon = float(origin[0]), float(origin[1])
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise ValueError("Location is out of range")

        # Round to about 1 km so small map movements reuse the cache.
        key = (rescue_type, round(lat, 2), round(lon, 2), n)
        if key in self._cache:
            self._cache.move_to_end(key)
            return self._cache[key]

        profile = PROFILES[rescue_type]
        dogs = self.shelter.read(candidate_query(profile))
        results = top_n(dogs, profile, (lat, lon), n)

        self._cache[key] = results
        if len(self._cache) > self.cache_size:
            self._cache.popitem(last=False)
        return results

    def clear_cache(self):
        """Call after any create, update, or delete so results stay current."""
        self._cache.clear()
