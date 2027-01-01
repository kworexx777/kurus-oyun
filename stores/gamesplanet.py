"""Gamesplanet (DE / FR / UK / US bölgesel varyantlar tek dosyada)

Her bölge ITAD'de ayrı mağaza id'sidir; aynı oyun birden fazla Gamesplanet satırı olabilir.
Sadece bir bölge isterseniz match_prefixes yerine match_titles = ("Gamesplanet UK",) yazın.
"""
from stores.base import BaseStore


class GamesplanetStore(BaseStore):
    slug = "gamesplanet"
    name = "Gamesplanet"
    match_prefixes = ("Gamesplanet",)
