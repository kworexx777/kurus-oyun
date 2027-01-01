"""Tarama sonrası durum dosyası (data/status.json): hangi mağaza çalıştı, hangisi bozuldu.

Site sahibi için erken uyarı: bir mağazanın çekicisi bozulursa (0 fiyat veya önceki taramaya göre %60'tan fazla düşüş) `uyarilar`
listesine yazılır. Dosya statik hosting'e de çıkar; tarayıcı tarafı kullanmaz, sadece izleme içindir.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional


def _read(path: Path) -> Dict[str, Any]:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def write_status(path: Path, report: Any, *, next_run: Optional[str] = None) -> Dict[str, Any]:
    path = Path(path)
    prev = _read(path).get("saglayicilar", {})
    d = report.to_dict() if hasattr(report, "to_dict") else dict(report)
    providers: Dict[str, Any] = {}
    warnings: List[str] = []
    for slug, info in (d.get("providers") or {}).items():
        got = int(info.get("alinan", 0) or 0)
        err = info.get("hata") or ""
        providers[slug] = {"alinan": got, "fiyat": int(info.get("fiyat", 0) or 0), "tamamlandi": bool(info.get("tamamlandi")), "hata": err}
        if info.get("not"):
            providers[slug]["not"] = str(info["not"])
        before = int((prev.get(slug) or {}).get("alinan", 0) or 0)
        same_mode = (prev.get(slug) or {}).get("mod", d.get("mode")) == d.get("mode")
        providers[slug]["mod"] = d.get("mode", "tam")
        if err:
            warnings.append(f"{slug}: {err}")
        elif not info.get("tamamlandi") and not d.get("interrupted") and not info.get("not"):
            warnings.append(f"{slug}: yarım kaldı ({got} fiyat; site hata/429 verdi)")
        elif got == 0:
            warnings.append(f"{slug}: hiç fiyat alınamadı (çekici bozulmuş veya site engellemiş olabilir)")
        elif same_mode and before >= 100 and got < before * 0.4:
            warnings.append(f"{slug}: fiyat sayısı {before} -> {got} düştü")
    status = {"son_tarama": d.get("finished"), "mod": d.get("mode", "tam"), "oyun": d.get("games"),
              "disa_aktarilan": d.get("exported_games"), "yarim_kaldi": bool(d.get("interrupted")),
              "sonraki_tarama": next_run, "saglayicilar": providers, "uyarilar": warnings}
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(status, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)
    return status


def set_next_run(path: Path, next_run: str) -> None:
    data = _read(path)
    if not data:
        return
    data["sonraki_tarama"] = next_run
    tmp = Path(path).with_suffix(".tmp")
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        pass
