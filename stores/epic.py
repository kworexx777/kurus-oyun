"""Epic Games Store"""
from stores.base import BaseStore


class EpicStore(BaseStore):
    slug = "epic"
    name = "Epic Games Store"
    match_titles = ("Epic Game Store", "Epic Games Store", "Epic Store")
