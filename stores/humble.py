"""Humble Store"""
from stores.base import BaseStore


class HumbleStore(BaseStore):
    slug = "humble"
    name = "Humble Store"
    match_titles = ("Humble Store", "Humble Bundle Store")
