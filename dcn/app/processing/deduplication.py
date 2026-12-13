import hashlib
import time
from math import radians, cos, sin, asin, sqrt
from typing import Dict, List, Optional, Tuple


def generate_packet_hash(sender_id: str, timestamp: float, content: str) -> str:
    raw_key = f"{sender_id}:{timestamp}:{content}"
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def haversine_meters(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371000
    dlat, dlon = radians(lat2 - lat1), radians(lon2 - lon1)
    a = sin(dlat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(dlon / 2) ** 2
    return 2 * r * asin(sqrt(a))


class PacketDeduplicator:
    def __init__(self, cache_ttl_seconds: int = 300, distance_threshold_meters: float = 20.0):
        self.cache_ttl = cache_ttl_seconds
        self.distance_threshold = distance_threshold_meters
        self.seen_hashes: Dict[str, float] = {}
        self.spatial_cache: List[Tuple[float, float, float, str]] = []

    def _generate_packet_hash(self, sender_id: str, timestamp: float, content: str) -> str:
        return generate_packet_hash(sender_id, timestamp, content)

    @staticmethod
    def _haversine_meters(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
        return haversine_meters(lat1, lon1, lat2, lon2)

    def cleanup_expired(self):
        current_time = time.time()
        self.seen_hashes = {h: ts for h, ts in self.seen_hashes.items() if current_time - ts < self.cache_ttl}
        self.spatial_cache = [entry for entry in self.spatial_cache if current_time - entry[2] < self.cache_ttl]

    def reset(self):
        self.seen_hashes.clear()
        self.spatial_cache.clear()

    def find_duplicate(
        self,
        sender_id: str,
        timestamp: float,
        content: str,
        lat: Optional[float] = None,
        lon: Optional[float] = None,
    ) -> Tuple[bool, str]:
        self.cleanup_expired()
        packet_hash = self._generate_packet_hash(sender_id, timestamp, content)
        if packet_hash in self.seen_hashes:
            return True, "EXACT_HASH_MATCH"

        if lat is not None and lon is not None:
            for c_lat, c_lon, _c_ts, c_content in self.spatial_cache:
                if c_content == content:
                    dist = self._haversine_meters(lat, lon, c_lat, c_lon)
                    if dist <= self.distance_threshold:
                        return True, f"SPATIAL_CLUSTER_MATCH_{int(dist)}M"

        return False, "UNIQUE_PACKET"

    def remember(
        self,
        sender_id: str,
        timestamp: float,
        content: str,
        lat: Optional[float] = None,
        lon: Optional[float] = None,
    ):
        packet_hash = self._generate_packet_hash(sender_id, timestamp, content)
        self.seen_hashes[packet_hash] = time.time()
        if lat is not None and lon is not None:
            self.spatial_cache.append((lat, lon, time.time(), content))

    def is_duplicate(
        self,
        sender_id: str,
        timestamp: float,
        content: str,
        lat: float = None,
        lon: float = None,
    ) -> Tuple[bool, str]:
        is_dup, reason = self.find_duplicate(sender_id, timestamp, content, lat, lon)
        if is_dup:
            return True, reason
        self.remember(sender_id, timestamp, content, lat, lon)
        return False, "UNIQUE_PACKET"