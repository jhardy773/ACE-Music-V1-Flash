"""Opt-in release metadata and cover-art tagging for exported audio files.

All exports remain 100% tag-free unless explicitly requested via `--tag` / `tag=True`.
"""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Any


def _guess_mime(cover_path: Path, data: bytes) -> str:
    if data.startswith(b"\x89PNG\r\n\x1a\n") or cover_path.suffix.lower() == ".png":
        return "image/png"
    return "image/jpeg"


def _clean(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _clean_bpm(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        bpm = float(value)
    except (TypeError, ValueError):
        return None
    return max(1, int(round(bpm))) if bpm > 0 else None


def apply_tags(path: str | Path, tags: dict[str, Any]) -> None:
    """Write standard release tags (Title, Artist, Album, BPM, Key, Lyrics, Cover) to an audio file."""
    try:
        import mutagen
        from mutagen.flac import FLAC, Picture
        from mutagen.id3 import APIC, COMM, ID3, TALB, TBPM, TIT2, TKEY, TPE1, USLT, ID3NoHeaderError
        from mutagen.mp4 import MP4, MP4Cover
        from mutagen.oggopus import OggOpus
        from mutagen.oggvorbis import OggVorbis
        from mutagen.wave import WAVE
    except ImportError as exc:
        raise RuntimeError(
            "Audio tagging requires `mutagen` (run `uv sync` or `pip install mutagen`)"
        ) from exc

    target = Path(path)
    ext = target.suffix.lower().lstrip(".")
    title = _clean(tags.get("title"))
    artist = _clean(tags.get("artist"))
    album = _clean(tags.get("album"))
    bpm = _clean_bpm(tags.get("bpm"))
    key = _clean(tags.get("key") or tags.get("keyscale"))
    lyrics = _clean(tags.get("lyrics"))
    comment = _clean(tags.get("comment"))
    cover_raw = tags.get("cover_path")
    cover_path = Path(cover_raw) if cover_raw else None
    cover_bytes = cover_path.read_bytes() if cover_path and cover_path.is_file() else None
    cover_mime = _guess_mime(cover_path, cover_bytes) if cover_path and cover_bytes else None

    if ext == "flac":
        audio = FLAC(str(target))
        if title:
            audio["TITLE"] = [title]
        if artist:
            audio["ARTIST"] = [artist]
        if album:
            audio["ALBUM"] = [album]
        if bpm:
            audio["BPM"] = [str(bpm)]
        if key:
            audio["INITIALKEY"] = [key]
        if lyrics:
            audio["LYRICS"] = [lyrics]
        if comment:
            audio["COMMENT"] = [comment]
        if cover_bytes and cover_mime:
            pic = Picture()
            pic.type = 3  # Front cover
            pic.mime = cover_mime
            pic.data = cover_bytes
            audio.clear_pictures()
            audio.add_picture(pic)
        audio.save()
        return

    if ext == "mp3":
        try:
            id3 = ID3(str(target))
        except ID3NoHeaderError:
            id3 = ID3()
        _populate_id3(id3, title, artist, album, bpm, key, lyrics, comment, cover_bytes, cover_mime)
        id3.save(str(target), v2_version=4)
        return

    if ext == "wav":
        audio = WAVE(str(target))
        if audio.tags is None:
            audio.add_tags()
        _populate_id3(audio.tags, title, artist, album, bpm, key, lyrics, comment, cover_bytes, cover_mime)
        audio.save()
        return

    if ext in ("m4a", "mp4", "aac"):
        audio = MP4(str(target))
        if audio.tags is None:
            audio.add_tags()
        if title:
            audio.tags["\xa9nam"] = [title]
        if artist:
            audio.tags["\xa9ART"] = [artist]
        if album:
            audio.tags["\xa9alb"] = [album]
        if bpm:
            audio.tags["tmpo"] = [bpm]
        if key:
            audio.tags["----:com.apple.iTunes:initialkey"] = [key.encode("utf-8")]
        if lyrics:
            audio.tags["\xa9lyr"] = [lyrics]
        if comment:
            audio.tags["\xa9cmt"] = [comment]
        if cover_bytes and cover_mime:
            fmt = MP4Cover.FORMAT_PNG if cover_mime == "image/png" else MP4Cover.FORMAT_JPEG
            audio.tags["covr"] = [MP4Cover(cover_bytes, imageformat=fmt)]
        audio.save()
        return

    if ext in ("ogg", "opus"):
        audio = OggOpus(str(target)) if ext == "opus" else OggVorbis(str(target))
        if title:
            audio["TITLE"] = [title]
        if artist:
            audio["ARTIST"] = [artist]
        if album:
            audio["ALBUM"] = [album]
        if bpm:
            audio["BPM"] = [str(bpm)]
        if key:
            audio["INITIALKEY"] = [key]
        if lyrics:
            audio["LYRICS"] = [lyrics]
        if comment:
            audio["COMMENT"] = [comment]
        if cover_bytes and cover_mime:
            pic = Picture()
            pic.type = 3
            pic.mime = cover_mime
            pic.data = cover_bytes
            audio["METADATA_BLOCK_PICTURE"] = [base64.b64encode(pic.write()).decode("ascii")]
        audio.save()
        return

    # Fallback via generic mutagen
    audio = mutagen.File(str(target), easy=True)
    if audio is not None:
        if title:
            audio["title"] = title
        if artist:
            audio["artist"] = artist
        if album:
            audio["album"] = album
        audio.save()


def _populate_id3(id3, title, artist, album, bpm, key, lyrics, comment, cover_bytes, cover_mime):
    from mutagen.id3 import APIC, COMM, TALB, TBPM, TIT2, TKEY, TPE1, USLT

    if title:
        id3.add(TIT2(encoding=3, text=title))
    if artist:
        id3.add(TPE1(encoding=3, text=artist))
    if album:
        id3.add(TALB(encoding=3, text=album))
    if bpm:
        id3.add(TBPM(encoding=3, text=str(bpm)))
    if key:
        id3.add(TKEY(encoding=3, text=key))
    if lyrics:
        id3.add(USLT(encoding=3, lang="eng", desc="", text=lyrics))
    if comment:
        id3.add(COMM(encoding=3, lang="eng", desc="", text=comment))
    if cover_bytes and cover_mime:
        id3.add(APIC(encoding=3, mime=cover_mime, type=3, desc="Cover", data=cover_bytes))
