# -*- coding: utf-8 -*-
"""트레이 아이콘. 앰버(주황) 아이콘이 있으면 켜짐, 회색이면 끄는 중, 없으면 꺼짐."""
import os
import pystray
from PIL import Image, ImageDraw

ON, CLOSING = (245, 158, 11), (120, 124, 132)   # 0.1.3 구분용 앰버 (0.1.0 파랑, 0.1.1 에메랄드, 0.1.2 바이올렛과 구분)


def image(color, size=64):
    im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((2, 2, size - 2, size - 2), 14, fill=color)
    d.line([(16, 47), (16, 18), (32, 36), (48, 18), (48, 47)], fill=(255, 255, 255), width=8, joint="curve")
    return im


class Tray:
    def __init__(self, app, version, url, root):
        self.app, self.name = app, f"Mstudio {version}"
        self.state = "켜짐"
        item = pystray.MenuItem
        menu = pystray.Menu(
            item(lambda i: f"{self.name} · {self.state}", None, enabled=False),
            pystray.Menu.SEPARATOR,
            item(f"{self.name} 열기", lambda: os.startfile(url), default=True),
            item("폴더 열기", lambda: os.startfile(str(root))),
            item("다시 시작", lambda: app.restart()),
            pystray.Menu.SEPARATOR,
            item("종료", lambda: app.quit()))
        self.icon = pystray.Icon(f"Mstudio-{version}", image(ON), f"{self.name} - 켜짐", menu)

    def run(self):
        self.icon.run(setup=self._setup)

    def _setup(self, icon):
        icon.visible = True
        self.app.started()
        if self.app.show:                # 사용자가 켰을 때만 알린다. 뒤에서 켜면 조용히 켜진다
            icon.notify("켜졌어요. 이 아이콘이 있는 동안 켜져 있는 거예요.", "Mstudio")

    def closing(self):
        self.state = "끄는 중"
        self.icon.icon = image(CLOSING)
        self.icon.title = f"{self.name} - 끄는 중"
        self.icon.update_menu()

    def stop(self):
        self.icon.stop()
