"""Steam"""
from stores.base import BaseStore


class SteamStore(BaseStore):
    slug = "steam"
    name = "Steam"
    match_titles = ("Steam",)
