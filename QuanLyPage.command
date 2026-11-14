#!/bin/bash
# Nhấp đúp để mở mini tool Quản lý Page
cd "$(dirname "$0")"
exec python3 page_manager/server.py
