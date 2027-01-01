"""Ubisoft Store"""
from stores.base import BaseStore


class UbisoftStore(BaseStore):
    slug = "ubisoft"
    name = "Ubisoft Store"
    match_titles = ("Ubisoft Store", "Ubisoft Connect", "Uplay")
