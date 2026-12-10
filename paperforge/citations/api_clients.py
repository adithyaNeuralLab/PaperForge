"""REST clients for Crossref, Semantic Scholar, OpenAlex, PubMed, and arXiv APIs."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import Any, Optional

import httpx
from pydantic import BaseModel, Field

from paperforge.models import BibliographyEntry, OriginType, ProvenanceRecord
from paperforge.utils.logger import get_logger

logger = get_logger(__name__)


class ScholarlyRecord(BaseModel):
    """Normalized scholarly publication record retrieved from external academic APIs."""

    source_api: str
    title: str
    authors: list[str] = Field(default_factory=list)
    year: str = ""
    venue: str = ""
    volume: str = ""
    issue: str = ""
    pages: str = ""
    doi: str = ""
    url: str = ""
    abstract: str = ""
    is_retracted: bool = False
    citation_count: Optional[int] = None

    def to_bibliography_entry(self, key: Optional[str] = None, number: Optional[int] = None) -> BibliographyEntry:
        surname = "ref"
        if self.authors:
            surname = "".join(ch for ch in self.authors[0].split()[-1] if ch.isalnum()).lower() or "ref"
        gen_key = key or f"{surname}{self.year or '0000'}"
        return BibliographyEntry(
            key=gen_key,
            raw_text=f"{', '.join(self.authors)}, \"{self.title},\" {self.venue}, {self.year}.",
            entry_type="inproceedings" if "proc" in self.venue.lower() or "conf" in self.venue.lower() else "article",
            authors=self.authors,
            title=self.title,
            venue=self.venue,
            year=self.year,
            volume=self.volume,
            issue=self.issue,
            pages=self.pages,
            doi=self.doi,
            url=self.url,
            number=number,
            is_retracted=self.is_retracted,
            verification_status="retracted" if self.is_retracted else "verified",
            provenance=ProvenanceRecord(
                item_id=gen_key,
                item_kind="citation",
                origin=OriginType.VERIFIED_API,
                tool_or_model=self.source_api,
            ),
        )


class ScholarlySearchClient:
    """Unified multi-provider client for scholarly search and DOI/retraction verification."""

    def __init__(self, timeout_seconds: float = 10.0) -> None:
        self.timeout = timeout_seconds

    def search_crossref(self, query: str, limit: int = 5) -> list[ScholarlyRecord]:
        url = "https://api.crossref.org/works"
        try:
            with httpx.Client(timeout=self.timeout) as client:
                r = client.get(url, params={"query": query, "rows": limit})
                r.raise_for_status()
                items = r.json().get("message", {}).get("items", [])
                return [self._parse_crossref_item(it) for it in items]
        except Exception as exc:
            logger.debug("Crossref search unavailable: %s", exc)
            return []

    def lookup_doi_crossref(self, doi: str) -> Optional[ScholarlyRecord]:
        clean = doi.strip().lstrip("https://doi.org/").lstrip("http://dx.doi.org/")
        url = f"https://api.crossref.org/works/{clean}"
        try:
            with httpx.Client(timeout=self.timeout) as client:
                r = client.get(url)
                if r.status_code != 200:
                    return None
                return self._parse_crossref_item(r.json().get("message", {}))
        except Exception as exc:
            logger.debug("Crossref DOI lookup unavailable: %s", exc)
            return None

    def _parse_crossref_item(self, it: dict[str, Any]) -> ScholarlyRecord:
        titles = it.get("title") or [""]
        authors = [
            f"{a.get('given', '')} {a.get('family', '')}".strip()
            for a in it.get("author", [])
        ]
        year = ""
        issued = it.get("issued", {}).get("date-parts", [[]])
        if issued and issued[0]:
            year = str(issued[0][0])
        venues = it.get("container-title") or [""]
        update_to = it.get("update-to") or []
        is_retracted = any(str(u.get("type", "")).lower() == "retraction" for u in update_to) or (
            "retract" in str(it.get("type", "")).lower()
        )
        return ScholarlyRecord(
            source_api="crossref",
            title=str(titles[0]),
            authors=[a for a in authors if a],
            year=year,
            venue=str(venues[0]),
            volume=str(it.get("volume", "")),
            issue=str(it.get("issue", "")),
            pages=str(it.get("page", "")),
            doi=str(it.get("DOI", "")),
            url=str(it.get("URL", "")),
            is_retracted=is_retracted,
        )

    def search_semantic_scholar(self, query: str, limit: int = 5) -> list[ScholarlyRecord]:
        url = "https://api.semanticscholar.org/graph/v1/paper/search"
        params = {
            "query": query,
            "limit": limit,
            "fields": "title,authors,year,venue,externalIds,abstract,citationCount,url",
        }
        try:
            with httpx.Client(timeout=self.timeout) as client:
                r = client.get(url, params=params)
                r.raise_for_status()
                results: list[ScholarlyRecord] = []
                for p in r.json().get("data", []):
                    ext = p.get("externalIds") or {}
                    results.append(
                        ScholarlyRecord(
                            source_api="semantic_scholar",
                            title=p.get("title", ""),
                            authors=[a.get("name", "") for a in p.get("authors", []) if a.get("name")],
                            year=str(p.get("year") or ""),
                            venue=p.get("venue") or "",
                            doi=ext.get("DOI") or "",
                            url=p.get("url") or "",
                            abstract=p.get("abstract") or "",
                            citation_count=p.get("citationCount"),
                        )
                    )
                return results
        except Exception as exc:
            logger.debug("Semantic Scholar search unavailable: %s", exc)
            return []

    def search_openalex(self, query: str, limit: int = 5) -> list[ScholarlyRecord]:
        url = "https://api.openalex.org/works"
        try:
            with httpx.Client(timeout=self.timeout) as client:
                r = client.get(url, params={"search": query, "per-page": limit})
                r.raise_for_status()
                results: list[ScholarlyRecord] = []
                for w in r.json().get("results", []):
                    auths = [
                        a.get("author", {}).get("display_name", "")
                        for a in w.get("authorships", [])
                    ]
                    loc = w.get("primary_location") or {}
                    src = loc.get("source") or {}
                    doi = (w.get("doi") or "").replace("https://doi.org/", "")
                    results.append(
                        ScholarlyRecord(
                            source_api="openalex",
                            title=w.get("title") or "",
                            authors=[a for a in auths if a],
                            year=str(w.get("publication_year") or ""),
                            venue=src.get("display_name") or "",
                            doi=doi,
                            url=w.get("id") or "",
                            is_retracted=bool(w.get("is_retracted", False)),
                            citation_count=w.get("cited_by_count"),
                        )
                    )
                return results
        except Exception as exc:
            logger.debug("OpenAlex search unavailable: %s", exc)
            return []

    def search_arxiv(self, query: str, limit: int = 5) -> list[ScholarlyRecord]:
        url = "http://export.arxiv.org/api/query"
        try:
            with httpx.Client(timeout=self.timeout) as client:
                r = client.get(url, params={"search_query": f"all:{query}", "start": 0, "max_results": limit})
                r.raise_for_status()
                root = ET.fromstring(r.text)
                ns = {"atom": "http://www.w3.org/2005/Atom"}
                results: list[ScholarlyRecord] = []
                for entry in root.findall("atom:entry", ns):
                    title = (entry.findtext("atom:title", "", ns) or "").strip()
                    summary = (entry.findtext("atom:summary", "", ns) or "").strip()
                    pub = (entry.findtext("atom:published", "", ns) or "")[:4]
                    link = (entry.findtext("atom:id", "", ns) or "").strip()
                    auths = [
                        a.findtext("atom:name", "", ns) or ""
                        for a in entry.findall("atom:author", ns)
                    ]
                    results.append(
                        ScholarlyRecord(
                            source_api="arxiv",
                            title=" ".join(title.split()),
                            authors=[a for a in auths if a],
                            year=pub,
                            venue="arXiv preprint",
                            url=link,
                            abstract=" ".join(summary.split()),
                        )
                    )
                return results
        except Exception as exc:
            logger.debug("arXiv search unavailable: %s", exc)
            return []

    def search_pubmed(self, query: str, limit: int = 5) -> list[ScholarlyRecord]:
        esearch = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi"
        esummary = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi"
        try:
            with httpx.Client(timeout=self.timeout) as client:
                r1 = client.get(esearch, params={"db": "pubmed", "term": query, "retmax": limit, "retmode": "json"})
                r1.raise_for_status()
                ids = r1.json().get("esearchresult", {}).get("idlist", [])
                if not ids:
                    return []
                r2 = client.get(esummary, params={"db": "pubmed", "id": ",".join(ids), "retmode": "json"})
                r2.raise_for_status()
                res_obj = r2.json().get("result", {})
                results: list[ScholarlyRecord] = []
                for pid in ids:
                    item = res_obj.get(pid)
                    if not isinstance(item, dict):
                        continue
                    auths = [a.get("name", "") for a in item.get("authors", []) if a.get("name")]
                    results.append(
                        ScholarlyRecord(
                            source_api="pubmed",
                            title=item.get("title", ""),
                            authors=auths,
                            year=str(item.get("pubdate", ""))[:4],
                            venue=item.get("fulljournalname") or item.get("source") or "",
                            volume=item.get("volume") or "",
                            issue=item.get("issue") or "",
                            pages=item.get("pages") or "",
                            url=f"https://pubmed.ncbi.nlm.nih.gov/{pid}/",
                        )
                    )
                return results
        except Exception as exc:
            logger.debug("PubMed search unavailable: %s", exc)
            return []

    def search_all(self, query: str, limit_per_provider: int = 3) -> list[ScholarlyRecord]:
        """Query Crossref, Semantic Scholar, OpenAlex, arXiv, and PubMed, deduplicating by DOI/title."""
        combined: list[ScholarlyRecord] = []
        for fn in (
            self.search_crossref,
            self.search_semantic_scholar,
            self.search_openalex,
            self.search_arxiv,
            self.search_pubmed,
        ):
            combined.extend(fn(query, limit=limit_per_provider))

        deduped: list[ScholarlyRecord] = []
        seen: set[str] = set()
        for rec in combined:
            sig = rec.doi.lower().strip() or "".join(ch for ch in rec.title.lower() if ch.isalnum())[:60]
            if sig and sig not in seen:
                seen.add(sig)
                deduped.append(rec)
        return deduped
