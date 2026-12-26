# -*- coding: utf-8 -*-
"""生成 app.ico（256x256）：蓝底圆角 + 白色 WP + 光标点。"""
import struct
import sys

from PySide6.QtCore import QBuffer, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import (QColor, QFont, QGuiApplication, QImage, QLinearGradient,
                           QPainter, QPainterPath, QPen)

app = QGuiApplication(sys.argv)

S = 256
img = QImage(S, S, QImage.Format_ARGB32)
img.fill(Qt.transparent)

p = QPainter(img)
p.setRenderHint(QPainter.Antialiasing)
# 圆角底板
path = QPainterPath()
path.addRoundedRect(QRectF(8, 8, S - 16, S - 16), 52, 52)
grad = QLinearGradient(QPointF(0, 8), QPointF(0, S - 8))
grad.setColorAt(0.0, QColor("#4a9bff"))
grad.setColorAt(1.0, QColor("#0b4ec4"))
p.fillPath(path, grad)
p.setPen(QPen(QColor(255, 255, 255, 40), 3))
p.setBrush(Qt.NoBrush)
p.drawPath(path)
# WP 字样
f = QFont("Segoe UI")
f.setPixelSize(104)
f.setBold(True)
p.setFont(f)
p.setPen(QColor("#ffffff"))
p.drawText(QRectF(0, 2, S, S - 24), Qt.AlignCenter, "WP")
# 光标点（视觉点击的隐喻）
p.setPen(QPen(QColor("#ffffff"), 7))
p.setBrush(QColor("#ff3b30"))
p.drawEllipse(QRectF(178, 178, 46, 46))
p.end()

buf = QBuffer()
buf.open(QIODevice.WriteOnly)
img.save(buf, "PNG")
png = bytes(buf.data())

# 手写 ICO 容器（单张 256x256 PNG，Vista+ 支持）
header = struct.pack("<HHH", 0, 1, 1)
entry = struct.pack("<BBBBHHII", 0, 0, 0, 0, 1, 32, len(png), 22)
with open("app.ico", "wb") as fh:
    fh.write(header + entry + png)
img.save("app.png")
print("app.ico", 22 + len(png), "bytes")
