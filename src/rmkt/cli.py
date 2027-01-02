"""Perintah: rmkt <run|auth|generate|publish|scan|status|dashboard|brand|musik|video>."""
from __future__ import annotations

import argparse
import json
import logging
from datetime import date

from .config import get_settings
from .db import DB


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="rmkt", description="Mesin pemasaran Rutinvestasi")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("run", help="jalankan semua jadwal (dipakai systemd)")
    a = sub.add_parser("auth", help="login sekali ke platform (OAuth resmi)")
    a.add_argument("platform", choices=["x", "tiktok", "threads", "meta", "facebook", "instagram", "youtube"],
                   help="facebook/instagram = meta: satu login untuk Facebook Page dan Instagram")
    g = sub.add_parser("generate", help="buat konten untuk satu hari sekarang")
    g.add_argument("--day", type=date.fromisoformat)
    pb = sub.add_parser("publish", help="terbitkan konten berstatus approved")
    pb.add_argument("--day", type=date.fromisoformat)
    sc = sub.add_parser("scan", help="jalankan lead hunter sekali")
    sc.add_argument("what", choices=["mentions", "search"])
    st = sub.add_parser("status", help="lihat status konten hari ini")
    st.add_argument("--day", type=date.fromisoformat)
    dsh = sub.add_parser("dashboard", help="jalankan dashboard web + API")
    dsh.add_argument("--host", default="127.0.0.1")
    dsh.add_argument("--port", type=int, default=8081)
    sub.add_parser("brand", help="unduh/cek aset brand (warna, logo, font Poppins)")
    sub.add_parser("musik", help="unduh lagu latar video (FreePD, CC0)")
    sub.add_parser("foto", help="unduh foto latar video (Pixabay) ke server")
    v = sub.add_parser("video", help="render ulang video dari konten tiktok")
    v.add_argument("--day", type=date.fromisoformat)
    args = p.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # jangan log URL bertoken
    # Job Telegram jalan tiap 10 detik: catatan "job berjalan" memenuhi log. Error tetap tercatat.
    logging.getLogger("apscheduler.executors").setLevel(logging.WARNING)
    s = get_settings()
    db = DB(s.db_path)

    if args.cmd == "run":
        from .scheduler import main as run
        run()
    elif args.cmd == "auth":
        from .publish import oauth
        oauth.login_interactive(db, args.platform)
    elif args.cmd == "generate":
        from .pipeline import run_generate
        run_generate(db, args.day)
    elif args.cmd == "publish":
        from .pipeline import run_publish
        run_publish(db, args.day)
    elif args.cmd == "scan":
        from .leads import hunter
        (hunter.scan_mentions if args.what == "mentions" else hunter.scan_search)(db)
    elif args.cmd == "status":
        from .pipeline import today
        day = (args.day or today()).isoformat()
        for r in db.content_for_day(day):
            print(f"{r['channel']:9} {r['status']:10} {r['topic']}  {r['external_id'] or ''} {r['error'] or ''}")
            for i in json.loads(r["issues"]):
                print(f"          - {i}")
    elif args.cmd == "dashboard":
        from .web.api import serve
        serve(args.host, args.port)
    elif args.cmd == "brand":
        from .brand import get_brand
        b = get_brand()
        print(f"{b.name}: primary {b.primary}, aksen {b.accent}, gradien {b.primary_deep}->{b.primary}")
        print(f"logo: {b.logo_png or 'TIDAK ADA'}")
        for w in ("regular", "medium", "semibold", "bold"):
            print(f"font {w}: {b.font(w)}")
    elif args.cmd == "musik":
        from .video import mood, music
        failed = music.sync()
        for name in mood.MOODS:
            print(f"{name}: {len(music.tracks(name))} lagu")
        if failed:
            raise SystemExit(f"gagal: {', '.join(failed)}. Jalankan lagi untuk mencoba ulang.")
    elif args.cmd == "foto":
        from .video import photos
        if failed := photos.sync():
            raise SystemExit(f"{len(failed)} foto gagal: {failed}. Jalankan lagi untuk mencoba ulang.")
        print("semua foto latar tersimpan")
    elif args.cmd == "video":
        from .pipeline import today, video_path
        from .video.render import render_day
        day = (args.day or today()).isoformat()
        rows = [r for r in db.content_for_day(day) if r["channel"] == "tiktok"]
        if not rows:
            raise SystemExit("tidak ada konten tiktok untuk hari itu")
        out = video_path(day)
        out.parent.mkdir(parents=True, exist_ok=True)
        print(render_day(json.loads(rows[0]["payload"]), day, out))


if __name__ == "__main__":
    main()
