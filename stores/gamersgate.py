"""GamersGate"""
from stores.base import BaseStore


class GamersGateStore(BaseStore):
    slug = "gamersgate"
    name = "GamersGate"
    match_prefixes = ("GamersGate",)
