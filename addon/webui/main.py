# -*- coding: utf-8 -*-
"""SynapseAgent Web UI 插件入口。

主程序按 addon/config.json 的 enabled 列表查找 addon/<名>/main.py 并拉起本进程，
本文件即该固定入口：完成 sys.path 与工作目录设置后转交 server.py 的 main()。
"""
import os
import sys

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)
os.chdir(BASE_DIR)

from server import main  # noqa: E402

if __name__ == '__main__':
    main()