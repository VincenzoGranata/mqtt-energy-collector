"""Payload parsers (Strategy pattern) and a registry for format detection."""

from __future__ import annotations

from energy_collector.models import Measurement
from energy_collector.parsers.base import MessageContext, ParseError, PayloadParser
from energy_collector.parsers.csv_line import CsvLineParser
from energy_collector.parsers.flat_kv import FlatKeyValueParser
from energy_collector.parsers.nested_json import NestedJsonParser

__all__ = [
    "CsvLineParser",
    "FlatKeyValueParser",
    "MessageContext",
    "NestedJsonParser",
    "ParseError",
    "ParserRegistry",
    "PayloadParser",
]


class ParserRegistry:
    """Selects the right parser either by explicit name or by sniffing."""

    def __init__(self, parsers: list[PayloadParser] | None = None) -> None:
        self._parsers: dict[str, PayloadParser] = {}
        for p in parsers or [NestedJsonParser(), FlatKeyValueParser(), CsvLineParser()]:
            self.register(p)

    def register(self, parser: PayloadParser) -> None:
        if not parser.name:
            raise ValueError("parser must define a name")
        self._parsers[parser.name] = parser

    def get(self, name: str) -> PayloadParser:
        try:
            return self._parsers[name]
        except KeyError:
            raise KeyError(f"unknown parser {name!r}; known: {sorted(self._parsers)}") from None

    def detect(self, payload: bytes) -> PayloadParser:
        for parser in self._parsers.values():
            if parser.can_parse(payload):
                return parser
        raise ParseError("no parser recognised the payload")

    def parse(
        self, payload: bytes, ctx: MessageContext, fmt: str | None = None
    ) -> list[Measurement]:
        parser = self.get(fmt) if fmt and fmt != "auto" else self.detect(payload)
        return parser.parse(payload, ctx)
