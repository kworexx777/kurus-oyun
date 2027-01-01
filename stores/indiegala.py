"""IndieGala"""
from stores.base import BaseStore


class IndieGalaStore(BaseStore):
    slug = "indiegala"
    name = "IndieGala"
    match_prefixes = ("IndieGala",)
