"""Slice C: unit bernomor seri, status, pemeriksaan retur."""
from app.assets.service import AssetService
from app.core.ports import ports

ports.assets = AssetService()
