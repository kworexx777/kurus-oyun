"""WinGameStore"""
from stores.base import BaseStore


class WinGameStoreStore(BaseStore):
    slug = "wingamestore"
    name = "WinGameStore"
    match_titles = ("WinGameStore",)
