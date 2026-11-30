"""Plex API: library sections, shows and episodes with file paths, labels, library
refresh, playlists and collections, and the calls Doblarr makes (section_items, leaves,
image, find, items_with_label, add_label, remove_label, refresh_item).

The token goes in a header so it stays out of URLs and logs.
"""

from __future__ import annotations

from typing import Any

from ..errors import ClientError
from .base import BaseClient


class PlexClient(BaseClient):
    service = "Plex"
    # Empty-body writes, so strict_json can be a class default. Creating a collection
    # (PUT /library/collections) or a playlist (POST /playlists) still returns JSON.
    expect_for = {
        ("PUT", "/library/metadata/"): "none",
        ("PUT", "/library/sections/"): "none",
        ("POST", "/library/metadata/"): "none",
        ("PUT", "/playlists/"): "none",
        ("PUT", "/library/collections/"): "none",
    }

    def __init__(self, base_url: str, token: str, timeout: float = 30, *, network: Any = None,
                 **kw: Any):
        super().__init__(
            base_url, timeout, {"X-Plex-Token": token, "Accept": "application/json"},
            network=network, **kw,
        )

    def identity(self) -> dict[str, Any]:
        return self._get("/")["MediaContainer"]

    def clean_art_path(self, rating_key: str, kind: str = "poster") -> str | None:
        """The item's own agent art (TMDB/TVDB), skipping uploads: tools like Kometa
        upload a copy with ratings and badges drawn on, and select it. None = no list."""
        try:
            which = "posters" if kind == "poster" else "arts"
            data = self._get(f"/library/metadata/{rating_key}/{which}")
        except ClientError:
            return None
        for p in (data.get("MediaContainer") or {}).get("Metadata", []):
            key = str(p.get("key", ""))
            if key and p.get("provider") not in ("upload", "local") and "upload" not in key:
                return key
        return None

    def artwork(self, rating_key: str, kind: str = "poster", width: int = 500,
                path: str | None = None) -> bytes | None:
        """An item's poster (thumb) or backdrop (art), resized by Plex's photo transcoder.
        `path` is the thumb/art path from the listing, when known."""
        field = "thumb" if kind == "poster" else "art"
        height = width * 3 // 2 if kind == "poster" else width * 9 // 16
        return self.get_image("/photo/:/transcode", {
            "url": path or f"/library/metadata/{rating_key}/{field}", "width": width,
            "height": height,
            "minSize": 1, "upscale": 1})

    def sections(self) -> list[dict[str, Any]]:
        data = self._get("/library/sections")["MediaContainer"].get("Directory", [])
        return [{"key": str(s["key"]), "type": s["type"], "title": s["title"]} for s in data]

    def shows(self, section_key: str) -> list[dict[str, Any]]:
        return self._get(f"/library/sections/{section_key}/all",
                         {"type": 2, "includeGuids": 1})["MediaContainer"].get(
            "Metadata", []
        )

    def episodes(self, show_rating_key: str) -> list[dict[str, Any]]:
        return self._get(f"/library/metadata/{show_rating_key}/allLeaves")["MediaContainer"].get(
            "Metadata", []
        )

    def movies(self, section_key: str) -> list[dict[str, Any]]:
        return self._get(f"/library/sections/{section_key}/all",
                         {"type": 1, "includeGuids": 1})["MediaContainer"].get(
            "Metadata", []
        )

    def refresh_section(self, key: str) -> None:
        """Ask Plex to rescan a library section (no reply body)."""
        self.request("PUT", f"/library/sections/{key}/refresh", expect="none", retry=False)

    def metadata(self, rating_key: str) -> dict[str, Any]:
        """One item with its roles, guids, labels and media parts."""
        items = self._get(f"/library/metadata/{rating_key}", {"includeGuids": 1})[
            "MediaContainer"].get("Metadata") or [{}]
        return items[0]

    def section_count(self, section_key: str) -> int | None:
        data = self._get(f"/library/sections/{section_key}/all",
                         {"X-Plex-Container-Start": 0, "X-Plex-Container-Size": 0})
        size = data["MediaContainer"].get("totalSize", data["MediaContainer"].get("size"))
        return int(size) if size is not None else None

    def set_labels(self, rating_key: str, type_id: int, add: list[str], remove: list[str]
                   ) -> None:
        """Add and remove labels on an item, leaving its other labels alone.
        type_id is Plex's metadata type (1 movie, 2 show, 4 episode)."""
        params: dict[str, Any] = {"type": type_id, "id": rating_key, "includeExternalMedia": 1}
        for i, label in enumerate(add):
            params[f"label[{i}].tag.tag"] = label
        if remove:
            params["label[].tag.tag-"] = ",".join(remove)
        self._request("PUT", f"/library/metadata/{rating_key}", params)

    def find_in_section(self, section_key: str, title: str) -> dict[str, Any] | None:
        """The item in a section with exactly this title (Plex's filter also matches
        titles that merely contain it, so the reply is checked)."""
        data = self._get(f"/library/sections/{section_key}/all", {"title": title})
        items = data["MediaContainer"].get("Metadata", [])
        want = title.casefold()
        return next((i for i in items if str(i.get("title", "")).casefold() == want), None)

    def _item_uri(self, rating_key: str) -> str:
        machine = self.identity()["machineIdentifier"]
        # requests urlencodes params once; do not pre-quote
        return f"library://{machine}/item//library/metadata/{rating_key}"

    def create_playlist(self, title: str, rating_keys: list[str]) -> str:
        """A video playlist of the given items, in order. Returns the playlist id."""
        if not rating_keys:
            raise ClientError("a playlist needs at least one item")
        created = self._request("POST", "/playlists", {
            "type": "video", "title": title, "smart": 0,
            "uri": self._item_uri(rating_keys[0])})
        pid = str(created["MediaContainer"]["Metadata"][0]["ratingKey"])
        for key in rating_keys[1:]:
            self._request("PUT", f"/playlists/{pid}/items", {"uri": self._item_uri(key)})
        return pid

    def collection_id(self, section_key: str, title: str,
                      first_key: str | None = None) -> str:
        """The collection's id, creating it if needed."""
        data = self._get(f"/library/sections/{section_key}/collections", {"title": title})
        items = data["MediaContainer"].get("Metadata", [])
        if items:
            return str(items[0]["ratingKey"])
        if not first_key:
            raise ClientError(f"cannot create collection {title!r} without an item")
        created = self._request("PUT", "/library/collections", {
            "type": 18, "title": title, "smart": 0, "sectionId": section_key,
            "uri": self._item_uri(first_key)})
        return str(created["MediaContainer"]["Metadata"][0]["ratingKey"])

    def add_to_collection(self, collection_id: str, rating_key: str) -> None:
        self._request("PUT", f"/library/collections/{collection_id}/items",
                      {"uri": self._item_uri(rating_key)})

    def _request(self, method: str, path: str, params: dict[str, Any] | None = None,
                 timeout: float | None = None, **kw: Any) -> Any:
        """A call whose reply may be empty, kept for older callers; see request().

        expect= comes from expect_for (empty-body PUTs are "none") unless passed here."""
        return self.request(method, path, params=params, timeout=timeout, **kw)

    # -- what Doblarr reads and writes ------------------------------------------------
    def section_items(self, section_key: str, timeout: float | None = 120) -> list[dict[str, Any]]:
        """Every movie or show in a section, with its external ids (guids)."""
        return self._get(f"/library/sections/{section_key}/all", {"includeGuids": 1},
                         timeout=timeout)["MediaContainer"].get("Metadata", [])

    def leaves(self, rating_key: str, timeout: float | None = 60) -> list[dict[str, Any]]:
        """A show's episodes (or a movie itself), each with its media parts and file."""
        return self._get(f"/library/metadata/{rating_key}/allLeaves",
                         timeout=timeout)["MediaContainer"].get("Metadata", [])

    def image(self, path: str, timeout: float | None = None) -> tuple[bytes, str]:
        """An artwork path (a thumb or art URL from a listing) as bytes and its media type.
        Raises ClientError (RemoteNotFoundError when Plex has none); see artwork() for a
        resized poster that returns None instead."""
        resp = self.request("GET", path, headers={"Accept": "image/*"}, timeout=timeout,
                            expect="response")
        return resp.content, resp.headers.get("Content-Type", "image/jpeg")

    @staticmethod
    def external_ids(item: dict[str, Any]) -> dict[str, int]:
        """{"tvdb": 81234, "tmdb": 40404} from an item's Guid list (imdb ids are not numbers
        and are left out)."""
        ids: dict[str, int] = {}
        for guid in item.get("Guid") or []:
            scheme, _, value = str(guid.get("id", "")).partition("://")
            if scheme in ("tvdb", "tmdb") and value.isdigit():
                ids[scheme] = int(value)
        return ids

    @staticmethod
    def audio_languages(item: dict[str, Any]) -> list[str]:
        """ISO 639-2 codes of every audio stream, in stream order; "und" when untagged."""
        codes = []
        for media in item.get("Media") or []:
            for part in media.get("Part") or []:
                for stream in part.get("Stream") or []:
                    if stream.get("streamType") == 2:
                        codes.append(str(stream.get("languageCode") or "und").lower())
        return codes

    @staticmethod
    def labels_of(item: dict[str, Any]) -> list[str]:
        return [str(lbl.get("tag", "")) for lbl in item.get("Label") or []]

    def find(self, section_key: str, type_num: int, title: str,
             year: int | None = None) -> dict[str, Any] | None:
        """The best match by title (exact, ignoring case, when there is one), preferring
        the given year: {"ratingKey", "title", "year", "labels"}, or None."""
        data = self._get(f"/library/sections/{section_key}/all",
                         {"type": type_num, "title": title})
        found = data["MediaContainer"].get("Metadata", [])
        want = title.strip().casefold()
        pool = [m for m in found if str(m.get("title", "")).strip().casefold() == want] or found
        pick = next((m for m in pool if m.get("year") == year), None) if year is not None else None
        pick = pick or (pool[0] if pool else None)
        if not pick:
            return None
        return {"ratingKey": pick["ratingKey"], "title": pick.get("title"),
                "year": pick.get("year"), "labels": self.labels_of(pick)}

    def items_with_label(self, section_key: str, type_num: int,
                         label: str) -> list[dict[str, Any]]:
        data = self._get(f"/library/sections/{section_key}/all",
                         {"type": type_num, "label": label})
        return [{"ratingKey": m["ratingKey"], "title": m.get("title"), "year": m.get("year")}
                for m in data["MediaContainer"].get("Metadata", [])]

    def add_label(self, section_key: str, type_num: int, rating_key: str, label: str) -> None:
        """Add one label, keeping the item's others (Kometa's too), and lock labels so a
        metadata refresh keeps it."""
        self.request("PUT", f"/library/sections/{section_key}/all", params={
            "type": type_num, "id": rating_key, "label[0].tag.tag": label,
            "label.locked": 1}, expect="none")

    def remove_label(self, section_key: str, type_num: int, rating_key: str,
                     label: str) -> None:
        """Remove just this label."""
        self.request("PUT", f"/library/sections/{section_key}/all", params={
            "type": type_num, "id": rating_key, "label[].tag.tag-": label,
            "label.locked": 1}, expect="none")

    def refresh_item(self, rating_key: str) -> None:
        """Refresh one item's metadata (picks up newly muxed audio tracks). Documented as
        PUT; older Plex versions only take POST, so a 404 or 405 falls back to it."""
        path = f"/library/metadata/{rating_key}/refresh"
        try:
            self.request("PUT", path, expect="none")
        except ClientError as exc:
            if exc.status not in (404, 405):
                raise
            self.request("POST", path, expect="none")
