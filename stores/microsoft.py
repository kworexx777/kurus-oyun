"""Microsoft Store / Xbox"""
from stores.base import BaseStore


class MicrosoftStore(BaseStore):
    slug = "microsoft"
    name = "Microsoft Store"
    match_titles = ("Microsoft Store", "Xbox Store")
