"""EA App / Origin"""
from stores.base import BaseStore


class EaStore(BaseStore):
    slug = "ea"
    name = "EA App"
    match_titles = ("EA Store", "EA App", "EA Games", "Origin")
