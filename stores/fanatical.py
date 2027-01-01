"""Fanatical"""
from stores.base import BaseStore


class FanaticalStore(BaseStore):
    slug = "fanatical"
    name = "Fanatical"
    match_titles = ("Fanatical", "Bundle Stars")
